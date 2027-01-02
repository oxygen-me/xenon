"""Remote media download workspace."""

from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSignalBlocker, QStandardPaths, QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QComboBox,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QAbstractItemView,
    QFormLayout,
    QHeaderView,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
)

from xenon.shared.media.compatibility import CONTAINER_COMPATIBILITY
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, committed_media_can_edit
from xenon.features.downloads.domain.models import DownloadMode, DownloadRequest, DownloadResult
from xenon.features.downloads.validation.execution import (
    resolve_download_destination,
    validate_download_destination,
)
from xenon.shared.files.validation import validate_local_path
from xenon.features.downloads.domain.selection import (
    DownloadSelection,
    resolve_download_selection,
)
from xenon.features.downloads.validation.request import (
    validate_download_url,
    validate_download_request,
)
from xenon.shared.errors import FileOperationError, ValidationError
from xenon.application.dependencies.availability import ToolAvailabilityStatus
from xenon.shared.events.types import FFmpegAvailabilityChanged, YtDlpAvailabilityChanged
from xenon.application.dependencies.ffmpeg_availability import FFmpegAvailabilityService
from xenon.application.dependencies.ytdlp_availability import YtDlpAvailabilityService
from xenon.shared.events.bus import EventBus
from xenon.features.downloads.domain.remote_media import (
    RemoteFormat,
    RemoteFormatType,
    RemoteMediaInfo,
)
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.types import (
    TaskFinished, TaskProgressChanged, TaskStateChanged,
)
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.presentation.direct_panel import DirectDownloadPanel
from xenon.features.downloads.presentation.media_batch_panel import MediaBatchPanel
from xenon.features.downloads.presentation.extraction_controller import (
    RemoteExtractionController,
)
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.features.downloads.presentation.formatting import (
    describe_format, describe_selection, format_bytes,
)
from xenon.features.downloads.execution.extraction_service import (
    RemoteExtractionService,
)


class DownloadPage(WorkspacePage):
    """Configure remote media downloads."""

    handoff_requested = Signal(object)
    direct_handoff_requested = Signal(object)
    url_changed = Signal(str)
    media_changed = Signal(object)

    def __init__(
        self,
        event_bus: EventBus,
        task_manager: TaskManager,
        extraction_service: RemoteExtractionService,
        download_service: DownloadService,
        parent: QWidget | None = None,
        *,
        direct_download_service: DirectDownloadService | None = None,
        ffmpeg_availability_service: FFmpegAvailabilityService | None = None,
        ytdlp_availability_service: YtDlpAvailabilityService | None = None,
        default_directory: Path | None = None,
    ) -> None:
        super().__init__("Downloads" if direct_download_service is not None else "Download media", parent)

        self._disposed = False
        self._ffmpeg_availability_service = ffmpeg_availability_service
        self._ytdlp_availability_service = ytdlp_availability_service
        self._task_manager = task_manager
        self._download_service = download_service
        self._extraction_service = extraction_service
        self._event_bus = event_bus
        self._direct_download_service = direct_download_service
        self._default_directory = default_directory
        self._direct_panel: DirectDownloadPanel | None = None
        self._active_download: Task | None = None
        self._submitting_download = False
        self._download_result: DownloadResult | None = None
        self._selection: DownloadSelection | None = None

        self._extraction = RemoteExtractionController(
            event_bus=event_bus,
            task_manager=task_manager,
            extraction_service=extraction_service,
            parent=self,
        )

        self._media_info: RemoteMediaInfo | None = None

        self.setObjectName("downloadPage")

        self._build_ui()
        self._connect_signals()
        self._download_subscriptions = (
            event_bus.subscribe(TaskProgressChanged, self._on_download_event),
            event_bus.subscribe(TaskStateChanged, self._on_download_event),
            event_bus.subscribe(TaskFinished, self._on_download_event),
        )
        self._dependency_subscriptions = (
            event_bus.subscribe(FFmpegAvailabilityChanged, self._on_dependency_changed),
            event_bus.subscribe(YtDlpAvailabilityChanged, self._on_dependency_changed),
        )
        self._refresh_dependencies()
        self._refresh_extraction_state()

    @property
    def url(self) -> str:
        return self._url_field.text()

    @property
    def media_info(self) -> RemoteMediaInfo | None:
        return self._media_info

    @property
    def is_extracting(self) -> bool:
        return self._extraction.is_extracting

    @property
    def media_ready(self) -> bool:
        return (
            not self.is_extracting
            and self._media_info is not None
        )

    def _build_ui(self) -> None:
        media_body = self.body
        if self._direct_download_service is not None:
            modes = QHBoxLayout()
            modes.setSpacing(Spacing.SM)
            self._media_mode_button = QPushButton("Media download")
            self._direct_mode_button = QPushButton("Direct file")
            self._mode_buttons = QButtonGroup(self)
            for index, button in enumerate((self._media_mode_button, self._direct_mode_button)):
                button.setCheckable(True)
                button.setFixedHeight(Dimensions.CONTROL_HEIGHT)
                self._mode_buttons.addButton(button, index)
                modes.addWidget(button)
            self._media_mode_button.setChecked(True)
            self._mode_buttons.idClicked.connect(self._switch_download_mode)
            modes.addStretch()
            self.body.addLayout(modes)

            self._media_workspace = QWidget()
            media_body = QVBoxLayout(self._media_workspace)
            media_body.setContentsMargins(0, 0, 0, 0)
            media_body.setSpacing(Spacing.XL)
            self.body.addWidget(self._media_workspace)
            self._direct_panel = DirectDownloadPanel(
                self._event_bus, self._task_manager, self._direct_download_service,
                default_directory=self._default_directory,
            )
            self._direct_panel.handoff_requested.connect(self.direct_handoff_requested.emit)
            self.body.addWidget(self._direct_panel)
            self._direct_panel.hide()

        media_modes = QHBoxLayout()
        media_modes.setSpacing(Spacing.SM)
        self._media_single_button = QPushButton("Single media")
        self._media_batch_button = QPushButton("Batch")
        self._media_mode_group = QButtonGroup(self)
        for button in (self._media_single_button, self._media_batch_button):
            button.setCheckable(True)
            button.setFixedHeight(Dimensions.CONTROL_HEIGHT)
            self._media_mode_group.addButton(button)
            media_modes.addWidget(button)
        self._media_single_button.setChecked(True)
        media_modes.addStretch()
        media_body.addLayout(media_modes)
        self._media_single_workspace = QWidget()
        single_body = QVBoxLayout(self._media_single_workspace)
        single_body.setContentsMargins(0, 0, 0, 0)
        single_body.setSpacing(Spacing.XL)
        media_body.addWidget(self._media_single_workspace)
        self._media_batch_panel = MediaBatchPanel(
            self._event_bus, self._task_manager, self._extraction_service, self._download_service,
            ffmpeg_availability_service=self._ffmpeg_availability_service,
            ytdlp_availability_service=self._ytdlp_availability_service,
            default_directory=self._default_directory,
        )
        media_body.addWidget(self._media_batch_panel)
        self._media_batch_panel.hide()
        self._media_single_button.toggled.connect(self._switch_media_mode)

        single_body.addWidget(self._build_source_section())
        self._media_section = self._build_media_section()
        self._formats_section = self._build_formats_section()
        self._selection_section = self._build_selection_section()
        self._destination_section = self._build_destination_section()
        self._execution_section = self._build_execution_section()
        self._result_section = self._build_result_section()

        for section in (
            self._media_section, self._formats_section, self._selection_section,
            self._destination_section, self._execution_section, self._result_section,
        ):
            single_body.addWidget(section)
            section.hide()
        self._refresh_result_presentation()
        self.body.addStretch()

    def _switch_media_mode(self, single: bool) -> None:
        if not self._disposed:
            self._media_single_workspace.setVisible(single)
            self._media_batch_panel.setVisible(not single)

    def _switch_download_mode(self, mode: int) -> None:
        if self._disposed or self._direct_panel is None:
            return
        direct = mode == 1
        self._media_workspace.setVisible(not direct)
        self._direct_panel.setVisible(direct)
        if direct:
            self._direct_panel.refresh_retained()

    @staticmethod
    def _create_section(title: str) -> tuple[WorkspaceSection, QVBoxLayout]:
        section = WorkspaceSection(title, framed=True)
        return section, section.body

    @staticmethod
    def _feedback_label() -> FeedbackLabel:
        label = FeedbackLabel()
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def _dependency_services(self):
        return self._ytdlp_availability_service, self._ffmpeg_availability_service

    @property
    def extraction_dependencies_ready(self) -> bool:
        service = self._ytdlp_availability_service
        return service is None or service.availability.is_available

    @property
    def download_dependencies_ready(self) -> bool:
        service = self._ffmpeg_availability_service
        return self.extraction_dependencies_ready and (
            service is None or service.availability.is_available
        )

    def _refresh_dependencies(self) -> None:
        messages = []
        errors = []
        needs_setup = False
        for name, service in zip(("yt-dlp", "FFmpeg / FFprobe"), self._dependency_services()):
            if service is None:
                continue
            availability = service.availability
            if availability.is_available:
                continue
            if availability.status == ToolAvailabilityStatus.CHECKING:
                messages.append(f"Checking {name}…")
            elif availability.status == ToolAvailabilityStatus.UNCHECKED:
                messages.append(f"{name} has not been checked. Select Check tools.")
            else:
                needs_setup = True
                messages.append(f"{name} is unavailable. Install or repair it, then check tools.")
                if availability.error:
                    errors.append(f"{name}: {availability.error}")
        self._dependency_status.set_feedback(
            "\n".join(messages),
            FeedbackTone.WARNING if needs_setup else FeedbackTone.INFO,
        )
        self._dependency_status.setToolTip(
            "<qt>" + "<br>".join(escape(error) for error in errors) + "</qt>"
            if errors else ""
        )
        self._dependency_status.setVisible(bool(messages))
        self._recheck_dependencies_button.setVisible(any(self._dependency_services()))
        self._recheck_dependencies_button.setEnabled(
            not self._disposed and not self.is_downloading and not self.is_extracting
            and not any(service is not None and service.availability.status == ToolAvailabilityStatus.CHECKING
                        for service in self._dependency_services())
        )

    def _on_dependency_changed(self, event) -> None:
        if not self._disposed:
            self._update_controls()

    def _recheck_dependencies(self) -> None:
        if self._disposed or self.is_downloading or self.is_extracting:
            return
        for service in self._dependency_services():
            if service is not None:
                service.refresh()

    def _build_source_section(self) -> QWidget:
        section, layout = self._create_section("Media link")
        self._recheck_dependencies_button = QPushButton("Check tools")
        self._recheck_dependencies_button.clicked.connect(self._recheck_dependencies)
        section.header.addWidget(self._recheck_dependencies_button)
        self._url_field = QLineEdit()
        self._url_field.setPlaceholderText("Paste a supported media link")
        self._url_field.setAccessibleName("Remote media URL")
        self._url_field.setClearButtonEnabled(True)
        self._extract_button = QPushButton("Find media")
        self._extract_button.setProperty("primaryAction", True)
        self._cancel_extraction_button = QPushButton("Cancel lookup")
        for control in (self._url_field, self._extract_button, self._cancel_extraction_button):
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        row.addWidget(self._url_field, 1)
        row.addWidget(self._extract_button)
        row.addWidget(self._cancel_extraction_button)
        self._extraction_status = self._feedback_label()
        self._dependency_status = self._feedback_label()
        self._extraction_progress = QProgressBar()
        self._extraction_progress.setRange(0, 0)
        self._extraction_progress.setTextVisible(False)
        self._extraction_progress.setAccessibleName("Remote media extraction progress")
        self._extraction_progress.hide()
        layout.addLayout(row)
        layout.addWidget(self._extraction_status)
        layout.addWidget(self._extraction_progress)
        layout.addWidget(self._dependency_status)
        return section

    def _connect_signals(self) -> None:
        self._url_field.textChanged.connect(
            self._on_url_changed
        )

        self._url_field.returnPressed.connect(
            self.start_extraction
        )

        self._extract_button.clicked.connect(
            self.start_extraction
        )

        self._cancel_extraction_button.clicked.connect(
            self.cancel_extraction
        )

        self._extraction.changed.connect(
            self._refresh_extraction_state
        )

    def set_url(self, url: str) -> None:
        """Set the source URL without starting extraction."""

        if self._disposed or self.is_downloading:
            return

        self._url_field.setText(url)

    def _on_url_changed(self, url: str) -> None:
        if self._disposed:
            return

        self._clear_download_feedback()
        self._extraction.clear()

        self.url_changed.emit(url)

    def _url_error(self) -> str | None:
        try:
            validate_download_url(self.url)

        except ValidationError as error:
            return str(error)

        return None

    def start_extraction(self) -> None:
        """Extract information for the current source URL."""

        if self._disposed or self.is_extracting or self.is_downloading:
            return

        if not self.extraction_dependencies_ready:
            return

        error = self._url_error()

        if error is not None:
            self._set_extraction_status(
                error,
                error=True,
            )

            return

        self._clear_download_feedback()
        self._extraction.start(self.url)

    def cancel_extraction(self) -> None:
        """Cancel the current extraction operation."""

        if self._disposed:
            return

        self._extraction.cancel()

    def _refresh_extraction_state(self) -> None:
        if self._disposed:
            return

        previous = self._media_info

        self._media_info = self._extraction.media_info

        if self._extraction.is_cancelling:
            self._set_extraction_status(
                "Cancelling lookup…", tone=FeedbackTone.INFO
            )

        elif self._extraction.is_queued:
            self._set_extraction_status("Media lookup queued.", tone=FeedbackTone.INFO)

        elif self.is_extracting:
            self._set_extraction_status(
                "Finding available media…", tone=FeedbackTone.INFO
            )

        elif self._extraction.error is not None:
            error = self._extraction.error

            self._set_extraction_status(
                error,
                error=error != "Extraction cancelled.",
            )

        elif self._media_info is not None:
            count = len(self._media_info.formats)

            self._set_extraction_status(
                f"Media found: {count} {'format' if count == 1 else 'formats'} reported."
                if count else "No formats were reported.",
                tone=FeedbackTone.SUCCESS if count else FeedbackTone.WARNING,
            )

        elif not self.url:
            self._set_extraction_status(
                "Enter a media link to begin."
            )

        elif (error := self._url_error()) is not None:
            self._set_extraction_status(
                error,
                error=True,
            )

        else:
            self._set_extraction_status(
                "Ready to find media."
            )

        self._update_controls()

        if previous is not self._media_info:
            self._refresh_media_presentation()

            self.media_changed.emit(self._media_info)

    def _update_controls(self) -> None:
        busy = self.is_extracting
        downloading = self.is_downloading

        self._url_field.setEnabled(
            not self._disposed and not downloading
        )

        self._extract_button.setEnabled(
            not self._disposed
            and not busy
            and not downloading
            and self.extraction_dependencies_ready
            and self._url_error() is None
        )

        self._cancel_extraction_button.setEnabled(
            not self._disposed
            and busy
            and not self._extraction.is_cancelling
        )

        self._extract_button.setVisible(not busy)
        self._cancel_extraction_button.setVisible(busy)
        self._extraction_progress.setVisible(
            not self._disposed and busy
        )
        self._selection_section.setEnabled(not self._disposed and not downloading)
        self._destination_section.setEnabled(not self._disposed and not downloading)
        self._refresh_execution_controls()
        self._refresh_dependencies()

    def _set_extraction_status(
        self, message: str, *, error: bool = False,
        tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._extraction_status.set_feedback(
            message, FeedbackTone.ERROR if error else tone
        )

    def dispose(self) -> None:
        """Release the extraction lifecycle controller."""

        if self._disposed:
            return

        self._disposed = True
        self._media_batch_panel.dispose()
        if self._direct_panel is not None:
            self._direct_panel.dispose()
        self.cancel_download()
        self._active_download = None
        self._download_result = None
        self._refresh_result_presentation()
        for subscription in self._download_subscriptions + self._dependency_subscriptions:
            subscription.cancel()

        self._extraction.changed.disconnect(
            self._refresh_extraction_state
        )

        self._extraction.dispose()

        self._media_info = None

        self._refresh_media_presentation()
        self._update_controls()

    def _build_media_section(self) -> QWidget:
        section, layout = self._create_section("Media found")
        self._details_button = QPushButton("Show technical details")
        self._details_button.setCheckable(True)
        self._details_button.toggled.connect(self._toggle_details)
        section.header.addWidget(self._details_button)

        self._metadata_fields: dict[str, QLabel] = {}
        title = self._metadata_value("title", role="subheading")
        layout.addWidget(title)
        self._media_form = self._metadata_form()
        for key, label in (("uploader", "Uploader"), ("duration", "Duration")):
            self._media_form.addRow(label, self._metadata_value(key))
        layout.addLayout(self._media_form)
        return section

    def _toggle_details(self, expanded: bool) -> None:
        self._details_button.setText(
            "Hide technical details" if expanded else "Show technical details"
        )
        self._formats_section.setVisible(expanded and self.media_ready)

    @staticmethod
    def _metadata_form() -> QFormLayout:
        form = QFormLayout()
        form.setHorizontalSpacing(Spacing.LG)
        form.setVerticalSpacing(Spacing.SM)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        return form

    def _metadata_value(self, key: str, *, role: str = "body") -> QLabel:
        value = workspace_label("unknown", role)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._metadata_fields[key] = value
        return value

    @staticmethod
    def _format_duration(
        duration: float | None,
    ) -> str:
        if duration is None:
            return "unknown"

        seconds = int(duration)

        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)

        return (
            f"{hours:02d}:"
            f"{minutes:02d}:"
            f"{seconds:02d}"
        )

    @staticmethod
    def _format_live_status(
        media: RemoteMediaInfo,
    ) -> str:
        if media.live_status is not None:
            return media.live_status.replace("_", " ")

        if media.is_live is True:
            return "live"

        if media.is_live is False:
            return "not live"

        return "unknown"

    def _populate_metadata(
        self,
        media: RemoteMediaInfo,
    ) -> None:
        values = {
            "title": media.title,
            "uploader": media.uploader or "unknown",
            "duration": self._format_duration(
                media.duration
            ),
            "extractor": (
                media.extractor
                or media.extractor_key
                or "unknown"
            ),
            "media_id": media.media_id,
            "live_status": self._format_live_status(
                media
            ),
            "format_count": str(len(media.formats)),
        }

        for key, value in values.items():
            self._metadata_fields[key].setText(value)
        self._media_form.setRowVisible(self._metadata_fields["uploader"], bool(media.uploader))
        self._media_form.setRowVisible(self._metadata_fields["duration"], media.duration is not None)

    def _build_formats_section(self) -> QWidget:
        section, layout = self._create_section(
            "Technical details"
        )
        form = self._metadata_form()
        for key, label in (
            ("extractor", "Extractor"), ("media_id", "Media ID"),
            ("live_status", "Live status"), ("format_count", "Reported formats"),
        ):
            form.addRow(label, self._metadata_value(key))
        layout.addLayout(form)

        self._format_summary = QLabel()

        self._format_summary.setProperty(
            "textRole",
            "secondary",
        )

        self._format_summary.setWordWrap(True)

        self._formats_table = QTableWidget()

        self._formats_table.setObjectName(
            "remoteFormatsTable"
        )

        self._formats_table.setAccessibleName(
            "Available remote media formats"
        )

        headers = (
            "ID",
            "type",
            "extension",
            "video codec",
            "audio codec",
            "resolution",
            "FPS",
            "audio bitrate",
            "channels",
            "size",
            "DRM",
        )

        self._formats_table.setColumnCount(
            len(headers)
        )

        self._formats_table.setHorizontalHeaderLabels(
            headers
        )

        self._formats_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self._formats_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        self._formats_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self._formats_table.setAlternatingRowColors(True)
        self._formats_table.setSortingEnabled(False)
        self._formats_table.setWordWrap(False)

        self._formats_table.verticalHeader().hide()

        self._formats_table.verticalHeader().setDefaultSectionSize(
            Dimensions.CONTROL_HEIGHT
        )

        header = self._formats_table.horizontalHeader()

        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )

        header.setDefaultSectionSize(120)
        header.setStretchLastSection(False)

        self._formats_table.setMinimumHeight(280)

        layout.addWidget(self._format_summary)
        layout.addWidget(self._formats_table)

        return section

    @staticmethod
    def _format_stream_type(
        format_info: RemoteFormat,
    ) -> str:
        return {
            RemoteFormatType.VIDEO_AUDIO: "video + audio",
            RemoteFormatType.VIDEO_ONLY: "video only",
            RemoteFormatType.AUDIO_ONLY: "audio only",
            RemoteFormatType.UNKNOWN: "unknown",
        }[format_info.format_type]

    @staticmethod
    def _format_codec(codec: str | None) -> str:
        if codec is None:
            return "unknown"

        if codec == "none":
            return "—"

        return codec

    @staticmethod
    def _format_resolution(
        format_info: RemoteFormat,
    ) -> str:
        if format_info.format_type == RemoteFormatType.AUDIO_ONLY:
            return "—"

        if (
            format_info.width is None
            or format_info.height is None
        ):
            return "unknown"

        return (
            f"{format_info.width}"
            f" × {format_info.height}"
        )

    @staticmethod
    def _format_size(
        format_info: RemoteFormat,
    ) -> str:
        size = format_info.estimated_size

        if size is None:
            return "unknown"

        text = format_bytes(size)
        return f"~{text}" if format_info.is_size_estimated else text

    @staticmethod
    def _format_drm(
        format_info: RemoteFormat,
    ) -> str:
        if format_info.has_drm is True:
            return "reported"

        if format_info.has_drm is False:
            return "not reported"

        return "unknown"

    def _format_inventory_row(
        self,
        format_info: RemoteFormat,
    ) -> tuple[str, ...]:
        fps = format_info.frame_rate
        bitrate = format_info.audio_bit_rate
        channels = format_info.audio_channels

        video_absent = (
            format_info.video_codec == "none"
        )

        audio_absent = (
            format_info.audio_codec == "none"
        )

        return (
            format_info.format_id,
            self._format_stream_type(format_info),
            format_info.extension or "unknown",
            self._format_codec(
                format_info.video_codec
            ),
            self._format_codec(
                format_info.audio_codec
            ),
            self._format_resolution(format_info),
            (
                f"{fps:g}"
                if fps is not None
                else "—" if video_absent
                else "unknown"
            ),
            (
                f"{bitrate:g} kb/s"
                if bitrate is not None
                else "—" if audio_absent
                else "unknown"
            ),
            (
                str(channels)
                if channels is not None
                else "—" if audio_absent
                else "unknown"
            ),
            self._format_size(format_info),
            self._format_drm(format_info),
        )

    def _populate_formats(
        self,
        media: RemoteMediaInfo,
    ) -> None:
        table = self._formats_table

        table.setUpdatesEnabled(False)

        try:
            table.clearContents()

            table.setRowCount(
                len(media.formats)
            )

            for row, format_info in enumerate(
                media.formats
            ):
                values = self._format_inventory_row(
                    format_info
                )

                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)

                    item.setData(
                        Qt.ItemDataRole.UserRole,
                        format_info.format_id,
                    )

                    table.setItem(row, column, item)

            table.clearSelection()
            table.setCurrentItem(None)

        finally:
            table.setUpdatesEnabled(True)

        self._format_summary.setText(
            f"{len(media.combined_formats)} combined"
            f" · {len(media.video_only_formats)} video only"
            f" · {len(media.audio_only_formats)} audio only"
            f" · {len(media.unknown_formats)} unknown"
        )

    def _refresh_media_presentation(self) -> None:
        media = self._media_info

        if media is None:
            for field in self._metadata_fields.values():
                field.setText("unknown")

            self._formats_table.clearContents()
            self._formats_table.setRowCount(0)

            self._format_summary.clear()

            self._details_button.setChecked(False)
            self._media_section.hide()
            self._formats_section.hide()
            self._reset_destination(None)
            self._reset_selection()
            self._selection_section.hide()
            self._destination_section.hide()

            return

        self._populate_metadata(media)
        self._populate_formats(media)

        self._media_section.show()
        self._formats_section.setVisible(self._details_button.isChecked())
        self._reset_destination(media)
        self._reset_selection()
        self._selection_section.show()
        self._destination_section.show()

    @property
    def selection(self) -> DownloadSelection | None:
        return self._selection

    def _build_selection_section(self) -> QWidget:
        section, layout = self._create_section("Download options")
        form = QFormLayout()
        form.setHorizontalSpacing(Spacing.LG)
        form.setVerticalSpacing(Spacing.SM)
        self._mode_combo = QComboBox()
        for label, mode in (
            ("Video and audio", DownloadMode.VIDEO_AUDIO),
            ("Video only", DownloadMode.VIDEO_ONLY),
            ("Audio only", DownloadMode.AUDIO_ONLY),
        ):
            self._mode_combo.addItem(label, mode)
        self._container_combo = QComboBox()
        self._method_combo = QComboBox()
        for label, value in (("Automatic (recommended)", "auto"), ("Choose formats manually", "manual")):
            self._method_combo.addItem(label, value)
        self._composition_combo = QComboBox()
        self._composition_combo.addItem("Combined video and audio", "combined")
        self._composition_combo.addItem("Separate video and audio", "pair")
        self._primary_combo = QComboBox()
        self._audio_combo = QComboBox()
        for combo in (self._primary_combo, self._audio_combo):
            # A long format description should not force the entire page wider.
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(20)
        for label, control in (
            ("Content", self._mode_combo),
            ("Output format", self._container_combo),
            ("Format selection", self._method_combo),
            ("Stream configuration", self._composition_combo),
            ("Source format", self._primary_combo),
            ("Audio format", self._audio_combo),
        ):
            control.setAccessibleName(label)
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
            form.addRow(label, control)
        self._selection_form = form
        layout.addLayout(form)
        self._selection_summary = self._feedback_label()
        layout.addWidget(self._selection_summary)
        self._mode_combo.currentIndexChanged.connect(self._rebuild_containers)
        self._container_combo.currentIndexChanged.connect(self._refresh_selection)
        self._method_combo.currentIndexChanged.connect(self._rebuild_manual_formats)
        self._composition_combo.currentIndexChanged.connect(self._rebuild_manual_formats)
        self._primary_combo.currentIndexChanged.connect(self._refresh_selection)
        self._audio_combo.currentIndexChanged.connect(self._refresh_selection)
        return section

    def _reset_selection(self) -> None:
        with QSignalBlocker(self._mode_combo), QSignalBlocker(self._method_combo), QSignalBlocker(self._composition_combo):
            self._mode_combo.setCurrentIndex(0)
            self._method_combo.setCurrentIndex(0)
            self._composition_combo.setCurrentIndex(0)
        self._rebuild_containers()

    def _rebuild_containers(self) -> None:
        mode = self._mode_combo.currentData()
        previous = self._container_combo.currentData()
        with QSignalBlocker(self._container_combo):
            self._container_combo.clear()
            for extension, profile in CONTAINER_COMPATIBILITY.items():
                if mode != DownloadMode.AUDIO_ONLY and not profile.video.codecs:
                    continue
                if mode != DownloadMode.VIDEO_ONLY and not profile.audio.codecs:
                    continue
                self._container_combo.addItem(extension.lstrip(".").upper(), extension)
            preferred = previous if previous is not None else ".mp4"
            index = self._container_combo.findData(preferred)
            if index >= 0:
                self._container_combo.setCurrentIndex(index)
        self._rebuild_manual_formats()

    def _rebuild_manual_formats(self) -> None:
        mode = self._mode_combo.currentData()
        manual = self._method_combo.currentData() == "manual"
        combined_mode = mode == DownloadMode.VIDEO_AUDIO
        pair = combined_mode and self._composition_combo.currentData() == "pair"
        primary_type = (
            RemoteFormatType.AUDIO_ONLY if mode == DownloadMode.AUDIO_ONLY
            else RemoteFormatType.VIDEO_ONLY if pair or mode == DownloadMode.VIDEO_ONLY
            else RemoteFormatType.VIDEO_AUDIO
        )
        media = self._media_info
        formats = media.formats if media is not None else ()
        for combo, kind in ((self._primary_combo, primary_type), (self._audio_combo, RemoteFormatType.AUDIO_ONLY)):
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem("Select a format", None)
                for item in formats:
                    if item.format_type == kind:
                        combo.addItem(describe_format(item), item.format_id)
        self._composition_combo.setEnabled(manual and combined_mode)
        self._primary_combo.setEnabled(manual)
        self._audio_combo.setEnabled(manual and pair)
        self._selection_form.setRowVisible(self._composition_combo, manual and combined_mode)
        self._selection_form.setRowVisible(self._primary_combo, manual)
        self._selection_form.setRowVisible(self._audio_combo, manual and pair)
        self._refresh_selection()

    def _refresh_selection(self) -> None:
        for combo in (self._primary_combo, self._audio_combo):
            combo.setToolTip(f"<qt>{escape(combo.currentText())}</qt>" if combo.currentData() else "")
        self._resolve_selection()
        self._refresh_destination()

    def _resolve_selection(self) -> None:
        self._selection = None
        self._selection_summary.set_feedback("")
        media = self._media_info
        if self._disposed or media is None:
            return
        mode = self._mode_combo.currentData()
        extension = self._container_combo.currentData()
        ids = ()
        try:
            if self._method_combo.currentData() == "manual":
                primary = self._primary_combo.currentData()
                if primary is None:
                    raise ValidationError("Select a format.")
                ids = (primary,)
                if mode == DownloadMode.VIDEO_AUDIO and self._composition_combo.currentData() == "pair":
                    audio = self._audio_combo.currentData()
                    if audio is None:
                        raise ValidationError("Select an audio format.")
                    ids += (audio,)
            selection = resolve_download_selection(
                self.url, media, extension=extension, mode=mode, format_ids=ids,
            )
        except ValidationError as error:
            self._selection_summary.set_feedback(str(error), FeedbackTone.WARNING)
            return
        self._selection = selection
        self._selection_summary.set_feedback(describe_selection(selection))

    @staticmethod
    def _validate_filename(filename: str) -> None:
        if not filename or filename in {".", ".."}:
            raise ValidationError("A filename is required.")
        if any(character in filename for character in "/\\"):
            raise ValidationError("Enter a filename, not a path.")
        validate_local_path(Path(filename))

    @classmethod
    def _suggest_filename(cls, title: str) -> str:
        filename = "".join(
            "_" if character in '<>:"/\\|?*' or ord(character) < 32
            else character
            for character in title
        ).strip().rstrip(" .")
        # Leave room for the extension, including UTF-16 surrogate pairs.
        filename = filename.encode("utf-16-le", errors="replace")[:400].decode(
            "utf-16-le", errors="ignore"
        ).rstrip(" .")
        try:
            cls._validate_filename(filename)
        except ValidationError:
            filename = "media"
        return filename

    def _build_destination_section(self) -> QWidget:
        section, layout = self._create_section("Save as")
        form = QFormLayout()
        form.setHorizontalSpacing(Spacing.LG)
        form.setVerticalSpacing(Spacing.SM)
        self._directory_field = QLineEdit(
            str(self._default_directory) if self._default_directory is not None else
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self._directory_field.setAccessibleName("Output directory")
        self._browse_directory_button = QPushButton("Choose folder…")
        directory_row = QHBoxLayout()
        directory_row.addWidget(self._directory_field, 1)
        directory_row.addWidget(self._browse_directory_button)
        form.addRow("Folder", directory_row)
        self._filename_field = QLineEdit()
        self._filename_field.setAccessibleName("Output filename")
        self._extension_label = QLabel()
        filename_row = QHBoxLayout()
        filename_row.addWidget(self._filename_field, 1)
        filename_row.addWidget(self._extension_label)
        form.addRow("File name", filename_row)
        for control in (
            self._directory_field, self._browse_directory_button,
            self._filename_field,
        ):
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
        self._overwrite_checkbox = QCheckBox("Replace existing file")
        layout.addLayout(form)
        layout.addWidget(self._overwrite_checkbox)
        self._destination_status = self._feedback_label()
        self._output_path_label = workspace_label("", "secondary")
        for label in (self._output_path_label, self._destination_status):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            layout.addWidget(label)
        self._directory_field.textChanged.connect(self._refresh_destination)
        self._filename_field.textChanged.connect(self._refresh_destination)
        self._overwrite_checkbox.toggled.connect(self._refresh_destination)
        self._browse_directory_button.clicked.connect(self._browse_directory)
        return section

    def _browse_directory(self) -> None:
        if self._disposed:
            return
        directory = QFileDialog.getExistingDirectory(
            self, "Select output directory", self._directory_field.text()
        )
        if directory:
            self._directory_field.setText(directory)

    def _reset_destination(self, media: RemoteMediaInfo | None) -> None:
        with QSignalBlocker(self._filename_field), QSignalBlocker(self._overwrite_checkbox):
            self._filename_field.setText(
                self._suggest_filename(media.title) if media is not None else ""
            )
            self._overwrite_checkbox.setChecked(False)

    def _build_download_request(self) -> DownloadRequest:
        selection = self.selection
        if self._disposed or not self.media_ready or selection is None:
            raise ValidationError("Select compatible formats first.")
        filename = self._filename_field.text()
        self._validate_filename(filename)
        directory = self._directory_field.text()
        if not directory.strip():
            raise ValidationError("An output directory is required.")
        folder = Path(directory).expanduser()
        if not folder.is_absolute():
            raise ValidationError("The output directory must be absolute.")
        destination = resolve_download_destination(
            folder / (filename + selection.container.extension)
        )
        request = DownloadRequest(
            url=self.url,
            output_path=destination,
            mode=self._mode_combo.currentData(),
            format_ids=selection.format_ids,
            overwrite=self._overwrite_checkbox.isChecked(),
        )
        validate_download_request(request)
        validate_download_destination(destination, overwrite=request.overwrite)
        return request

    @property
    def download_request(self) -> DownloadRequest | None:
        """Return a freshly validated request, if configuration is ready."""
        try:
            return self._build_download_request()
        except (ValidationError, FileOperationError, OSError, RuntimeError, ValueError):
            return None

    @property
    def download_ready(self) -> bool:
        return (not self.is_downloading and self.download_dependencies_ready
                and self.download_request is not None)

    def _refresh_destination(self) -> None:
        self._update_destination_feedback()
        if hasattr(self, "_execution_section"):
            self._refresh_execution_controls()

    def _update_destination_feedback(self) -> None:
        self._output_path_label.clear()
        self._output_path_label.hide()
        self._destination_status.set_feedback("")
        self._destination_status.hide()
        self._extension_label.setText(
            self._container_combo.currentData() or "" if self.media_ready else ""
        )
        if self._disposed or self._media_info is None or self.selection is None:
            return
        try:
            request = self._build_download_request()
        except (ValidationError, FileOperationError, OSError, RuntimeError, ValueError) as error:
            self._destination_status.set_feedback(str(error), FeedbackTone.WARNING)
            self._destination_status.show()
            return
        self._output_path_label.setText(str(request.output_path))
        self._output_path_label.show()

    @property
    def is_downloading(self) -> bool:
        return self._submitting_download or self._active_download is not None

    @property
    def download_result(self) -> DownloadResult | None:
        return self._download_result

    def _build_execution_section(self) -> QWidget:
        section, layout = self._create_section("Download")
        self._download_button = QPushButton("Download file")
        self._download_button.setProperty("primaryAction", True)
        self._cancel_download_button = QPushButton("Cancel download")
        for button in (self._download_button, self._cancel_download_button):
            button.setFixedHeight(Dimensions.CONTROL_HEIGHT)
            section.header.addWidget(button)
        self._download_status = self._feedback_label()
        self._download_status.hide()
        layout.addWidget(self._download_status)
        self._download_progress = QProgressBar()
        self._download_progress.setAccessibleName("Download progress")
        self._download_progress.hide()
        layout.addWidget(self._download_progress)
        self._download_button.clicked.connect(self.start_download)
        self._cancel_download_button.clicked.connect(self.cancel_download)
        return section

    def _set_download_status(
        self, message: str, tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._download_status.set_feedback(message, tone)
        self._download_status.setVisible(bool(message))

    def _refresh_execution_controls(self) -> None:
        task = self._active_download
        self._execution_section.setVisible(not self._disposed and self.media_ready)
        self._download_button.setEnabled(not self._disposed and self.download_ready)
        self._download_button.setVisible(not self.is_downloading)
        self._cancel_download_button.setVisible(self.is_downloading)
        self._cancel_download_button.setEnabled(
            not self._disposed and task is not None and task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING)
        )

    def _clear_download_feedback(self) -> None:
        self._download_result = None
        self._refresh_result_presentation()
        self._set_download_status("")
        self._download_progress.hide()

    def start_download(self) -> None:
        if self._disposed or self.is_downloading or self.is_extracting:
            return
        if not self.download_dependencies_ready:
            return
        self._clear_download_feedback()
        request = self.download_request
        if request is None:
            self._refresh_destination()
            self._set_download_status("Configure a valid download first.", FeedbackTone.WARNING)
            return
        self._submitting_download = True
        self._set_download_status("Starting download…", FeedbackTone.INFO)
        self._download_progress.setRange(0, 0)
        self._download_progress.show()
        self._update_controls()
        try:
            task = self._download_service.submit(request)
            if self._disposed:
                if task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                    self._task_manager.request_cancellation(task.id)
                return
            self._active_download = task
        except Exception as error:
            self._set_download_status(str(error) or type(error).__name__, FeedbackTone.ERROR)
            self._download_progress.hide()
        finally:
            self._submitting_download = False
            self._update_controls()
        self._sync_download_task()

    def cancel_download(self) -> None:
        task = self._active_download
        if task is not None and task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
            self._task_manager.request_cancellation(task.id)

    def _on_download_event(
        self, event: TaskProgressChanged | TaskStateChanged | TaskFinished,
    ) -> None:
        task = self._active_download
        if self._disposed or task is None or event.task_id != task.id:
            return
        # Terminal state changes precede TaskFinished.
        if isinstance(event, TaskStateChanged) and task.is_finished:
            return
        self._sync_download_task()

    def _sync_download_task(self) -> None:
        task = self._active_download
        if self._disposed or task is None:
            return
        if task.progress is not None:
            self._download_progress.setRange(0, 100)
            self._download_progress.setValue(int(task.progress))
        if task.status == TaskStatus.CANCELLING:
            self._set_download_status("Cancelling download…", FeedbackTone.INFO)
        elif task.status == TaskStatus.QUEUED:
            self._set_download_status("Download queued.", FeedbackTone.INFO)
        elif task.status == TaskStatus.RUNNING:
            self._set_download_status("Downloading…", FeedbackTone.INFO)
        elif task.is_finished:
            self._active_download = None
            self._download_progress.hide()
            if task.status == TaskStatus.COMPLETED and isinstance(task.result, DownloadResult):
                self._download_result = task.result
                self._set_download_status("Download complete.", FeedbackTone.SUCCESS)
            elif task.status == TaskStatus.CANCELLED:
                self._set_download_status("Download cancelled.")
            else:
                self._set_download_status(task.error or "Invalid download result.", FeedbackTone.ERROR)
            self._refresh_result_presentation()
            self._refresh_destination()
        self._update_controls()

    def _build_result_section(self) -> QWidget:
        section, layout = self._create_section("Saved file")
        form = QFormLayout()
        self._result_fields: dict[str, QLabel] = {}

        for key, name in (
            ("filename", "File name"),
            ("size", "File size"),
            ("elapsed", "Elapsed time"),
            ("path", "File path"),
        ):
            label = QLabel(name)
            label.setProperty("textRole", "secondary")
            value = QLabel()
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            value.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )
            value.setSizePolicy(
                QSizePolicy.Policy.Ignored,
                QSizePolicy.Policy.Preferred,
            )
            self._result_fields[key] = value
            form.addRow(label, value)

        layout.addLayout(form)
        row = QHBoxLayout()
        self._open_output_button = QPushButton("Open file")
        self._reveal_output_button = QPushButton("Show in Explorer")
        self._inspect_output_button = QPushButton("Inspect")
        self._convert_output_button = QPushButton("Convert")
        self._edit_output_button = QPushButton("Edit")
        self._inspect_output_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.INSPECT))
        self._convert_output_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.CONVERT))
        self._edit_output_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.EDIT))
        for button in (self._inspect_output_button, self._convert_output_button, self._edit_output_button,
                       self._open_output_button, self._reveal_output_button):
            button.setFixedHeight(Dimensions.CONTROL_HEIGHT)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)

        self._result_message = self._feedback_label()
        layout.addWidget(self._result_message)

        self._open_output_button.clicked.connect(self._open_output)
        self._reveal_output_button.clicked.connect(self._reveal_output)
        return section

    @staticmethod
    def _format_result_size(size: int) -> str:
        return format_bytes(size)

    def _refresh_result_presentation(self) -> None:
        result = self._download_result
        available = result is not None and not self._disposed
        values = {}
        if result is not None and available:
            values = {
                "filename": result.output_path.name,
                "size": self._format_result_size(result.output_size),
                "elapsed": f"{result.elapsed_time:.2f} seconds",
                "path": str(result.output_path),
            }

        for key, field in self._result_fields.items():
            field.setText(values.get(key, ""))

        self._result_message.set_feedback("")
        self._result_message.hide()
        self._inspect_output_button.setEnabled(available)
        self._convert_output_button.setEnabled(available)
        can_edit = available and committed_media_can_edit(result.output_path)
        self._edit_output_button.setEnabled(can_edit)
        self._edit_output_button.setVisible(can_edit)
        self._open_output_button.setEnabled(available)
        self._reveal_output_button.setEnabled(available)
        self._result_section.setVisible(available)

    def _set_result_message(
        self, message: str, tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._result_message.set_feedback(message, tone)
        self._result_message.show()

    def _get_result_output(self) -> Path | None:
        result = self._download_result
        if self._disposed or self.is_downloading or result is None:
            return None

        path = result.output_path
        try:
            validate_local_path(path)
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise ValidationError(
                    "The downloaded output file is no longer available."
                )
        except (ValidationError, OSError) as error:
            self._set_result_message(str(error), FeedbackTone.ERROR)
            return None
        return path

    def _request_handoff(self, target: HandoffTarget) -> None:
        path = self._get_result_output()
        if path is not None and (target is not HandoffTarget.EDIT or committed_media_can_edit(path)):
            self.handoff_requested.emit(MediaHandoff(path, target))

    def set_handoff_error(self, message: str) -> None:
        self._set_result_message(message, FeedbackTone.ERROR)

    def set_direct_handoff_error(self, message: str) -> None:
        if self._direct_panel is not None:
            self._direct_panel.set_handoff_error(message)

    def _open_output(self) -> None:
        path = self._get_result_output()
        if path is None:
            return
        try:
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise OSError("Unable to open the downloaded file.")
        except OSError as error:
            self._set_result_message(str(error), FeedbackTone.ERROR)
            return
        self._set_result_message("File open requested.")

    def _reveal_output(self) -> None:
        path = self._get_result_output()
        if path is None:
            return
        try:
            started, _ = QProcess.startDetached(
                "explorer.exe", ["/select,", str(path)]
            )
            if not started:
                raise OSError("Unable to launch File Explorer.")
        except OSError as error:
            self._set_result_message(str(error), FeedbackTone.ERROR)
            return
        self._set_result_message("File location open requested.")
