"""Media inspection page."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QDragLeaveEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QWidget,
)

from xenon.shared.events.types import (
    TaskFinished,
    TaskStateChanged,
)
from xenon.shared.events.bus import EventBus
from xenon.shared.media.models import MediaInfo
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, inspected_can_convert, inspected_can_edit
from xenon.shared.media.serialization import (
    serialize_media_info,
)
from xenon.shared.tasks.models import TaskStatus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.gui.components.drop_overlay import DropOverlay
from xenon.gui.components.media_details import MediaDetails
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.features.inspection.presentation.overview import summarize_media
from xenon.gui.presentation.tree_text import serialize_tree
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.application.services.media_probe import MediaProbeService


class InspectPage(WorkspacePage):
    """Inspect local media files asynchronously."""

    handoff_requested = Signal(object)

    def __init__(
        self,
        event_bus: EventBus,
        task_manager: TaskManager,
        media_probe_service: MediaProbeService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Inspect a file", parent)

        self._task_manager = task_manager
        self._media_probe_service = media_probe_service
        self._media_info: MediaInfo | None = None

        self._selected_path: Path | None = None
        self._active_task_id: str | None = None

        self.setObjectName("inspectPage")
        self.setAcceptDrops(True)

        self._build_ui()

        self._subscriptions = (
            event_bus.subscribe(
                TaskFinished,
                self._on_task_finished,
            ),
            event_bus.subscribe(
                TaskStateChanged,
                self._on_task_state_changed,
            ),
        )

        self._update_controls()

    @property
    def selected_path(self) -> Path | None:
        return self._selected_path

    @property
    def is_inspecting(self) -> bool:
        return self._active_task_id is not None

    def _build_ui(self) -> None:
        source = WorkspaceSection("Media file", framed=True)
        self._path_field = QLineEdit()
        self._path_field.setReadOnly(True)
        self._path_field.setPlaceholderText("No file selected")
        self._path_field.setAccessibleName("Selected media file")
        self._path_field.setAcceptDrops(False)

        self._browse_button = QPushButton("Choose file…")
        self._browse_button.clicked.connect(self._browse)
        self._inspect_button = QPushButton("Inspect file")
        self._inspect_button.setProperty("primaryAction", True)
        self._inspect_button.clicked.connect(self.start_inspection)
        self._cancel_button = QPushButton("Cancel inspection")
        self._cancel_button.clicked.connect(self.cancel_inspection)

        for control in (
            self._path_field, self._browse_button, self._inspect_button, self._cancel_button,
        ):
            control.setMinimumHeight(Dimensions.CONTROL_HEIGHT)

        file_layout = QHBoxLayout()
        file_layout.setSpacing(Spacing.SM)
        file_layout.addWidget(self._path_field, 1)
        file_layout.addWidget(self._browse_button)
        source.body.addLayout(file_layout)

        self._message_label = FeedbackLabel(
            "Choose or drop a local file to get started.", FeedbackTone.NEUTRAL,
        )
        self._message_label.setWordWrap(True)
        self._message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        controls = QHBoxLayout()
        controls.setSpacing(Spacing.SM)
        controls.addWidget(self._message_label, 1)
        controls.addWidget(self._inspect_button)
        controls.addWidget(self._cancel_button)
        source.body.addLayout(controls)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 0)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(4)
        self._progress_bar.hide()
        source.body.addWidget(self._progress_bar)
        self.body.addWidget(source)

        self._build_results()
        self.body.addStretch()

        # Allow the page-level file drop target to work throughout the scrollable
        # workspace, not just the area around the file picker.
        self.scroll.setAcceptDrops(False)
        self.scroll.viewport().setAcceptDrops(False)
        self.content.setAcceptDrops(False)
        self._drop_overlay = DropOverlay(
            self,
            title="Drop media file",
            description="Release to select a file for inspection.",
            hint="One local file at a time",
            icon_name="inspect",
        )

    def _build_results(self) -> None:
        self._results = WorkspaceSection("File details", framed=True)
        self._convert_button = QPushButton("Convert file")
        self._convert_button.clicked.connect(self._request_conversion)
        self._edit_button = QPushButton("Edit file")
        self._edit_button.clicked.connect(self._request_edit)
        self._copy_button = QPushButton("Copy report")
        self._export_button = QPushButton("Export…")
        self._export_button.clicked.connect(self._export)
        for button in (self._convert_button, self._edit_button, self._copy_button, self._export_button):
            button.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
            self._results.header.addWidget(button)
        self._report_feedback = FeedbackLabel()
        self._report_feedback.setWordWrap(True)
        self._results.body.addWidget(self._report_feedback)
        self._report_feedback.hide()

        # Three core facts, followed by a short list of media tracks.
        facts = QGridLayout()
        facts.setHorizontalSpacing(Spacing.LG)
        facts.setVerticalSpacing(Spacing.XS)
        self._fact_labels = {}
        for column, name in enumerate(("Format", "Duration", "File size")):
            facts.setColumnStretch(column, 1)
            facts.addWidget(workspace_label(name, "secondary"), 0, column)
            value = workspace_label("", "subheading")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            facts.addWidget(value, 1, column)
            self._fact_labels[name] = value
        self._results.body.addLayout(facts)
        self._results.body.addWidget(workspace_label("Tracks", "subheading"))
        self._tracks = QGridLayout()
        self._tracks.setHorizontalSpacing(Spacing.LG)
        self._tracks.setVerticalSpacing(Spacing.SM)
        self._tracks.setColumnStretch(1, 1)
        self._results.body.addLayout(self._tracks)
        self._tracks_note = workspace_label("", "secondary")
        self._results.body.addWidget(self._tracks_note)

        self._details_button = QPushButton("Show technical details")
        self._details_button.setCheckable(True)
        self._results.body.addWidget(
            self._details_button, alignment=Qt.AlignmentFlag.AlignLeft,
        )
        self._details = MediaDetails()
        self._details.setAccessibleName("Technical media details")
        self._details.setAcceptDrops(False)
        self._details.viewport().setAcceptDrops(False)
        self._details.setMinimumHeight(320)
        self._details_button.toggled.connect(self._set_details_visible)
        self._copy_button.clicked.connect(self._copy_report)
        self._results.body.addWidget(self._details)
        self.body.addWidget(self._results)
        self._details.hide()
        self._results.hide()

    def _set_details_visible(self, visible: bool) -> None:
        self._details.setVisible(visible)
        self._details_button.setText(
            "Hide technical details" if visible else "Show technical details"
        )

    def _clear_results(self) -> None:
        self._media_info = None
        self._details.clear()
        self._details_button.setChecked(False)
        self._details.hide()
        for label in self._fact_labels.values():
            label.clear()
        self._clear_tracks()
        self._tracks_note.clear()
        self._tracks_note.hide()
        self._report_feedback.set_feedback("")
        self._report_feedback.hide()
        self._results.hide()

    def _clear_tracks(self) -> None:
        while self._tracks.count():
            item = self._tracks.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _show_results(self, media: MediaInfo) -> None:
        overview = summarize_media(media)
        self._details.set_media(media)
        self._fact_labels["Format"].setText(overview.format_name)
        self._fact_labels["Duration"].setText(overview.duration)
        self._fact_labels["File size"].setText(overview.file_size)

        self._clear_tracks()
        for row, track in enumerate(overview.tracks):
            title = workspace_label(track.title, "primary")
            description = workspace_label(track.description, "secondary")
            description.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._tracks.addWidget(title, row, 0)
            self._tracks.addWidget(description, row, 1)

        if overview.additional_tracks:
            count = overview.additional_tracks
            noun = "track" if count == 1 else "tracks"
            self._tracks_note.setText(f"{count} more {noun} in technical details.")
        elif not overview.tracks:
            self._tracks_note.setText("No tracks were reported.")
        else:
            self._tracks_note.clear()
        self._tracks_note.setVisible(bool(self._tracks_note.text()))
        self._results.show()

    def _copy_report(self) -> None:
        if self._media_info is not None and not self.is_inspecting:
            self._details.copy_all()
            self._set_report_feedback("Report copied.", FeedbackTone.SUCCESS)

    def _set_report_feedback(self, message: str, tone: FeedbackTone) -> None:
        self._report_feedback.set_feedback(message, tone)
        self._report_feedback.show()

    def _browse(self) -> None:
        if self.is_inspecting:
            return

        directory = (
            str(self._selected_path.parent)
            if self._selected_path is not None
            else ""
        )

        filename, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a media file",
            directory,
            "All files (*)",
        )

        if filename:
            self.select_file(Path(filename))

    def select_file(self, path: Path) -> None:
        if self.is_inspecting:
            return

        self._selected_path = path

        self._path_field.setText(str(path))
        self._path_field.setToolTip(f"<qt>{escape(str(path))}</qt>")

        self._clear_results()
        self._set_message("Ready to inspect.")

        self._update_controls()

    def start_inspection(self) -> None:
        if self.is_inspecting:
            return

        if self._selected_path is None:
            return

        self._clear_results()
        self._update_controls()

        try:
            task = self._media_probe_service.submit(
                self._selected_path
            )

        except Exception as error:
            self._set_message(
                f"Could not start inspection: {error}",
                tone=FeedbackTone.ERROR,
            )

            return

        self._active_task_id = task.id

        self._set_message("Inspection queued." if task.status is TaskStatus.QUEUED
                          else "Inspecting media…", tone=FeedbackTone.INFO)

        self._update_controls()

    def cancel_inspection(self) -> None:
        if self._active_task_id is None:
            return

        task = self._task_manager.get(
            self._active_task_id
        )

        if task is None:
            return

        if task.status not in (TaskStatus.QUEUED, TaskStatus.RUNNING):
            return

        self._task_manager.request_cancellation(
            task.id
        )

    def _on_task_finished(
        self,
        event: TaskFinished,
    ) -> None:
        if event.task_id != self._active_task_id:
            return

        task = self._task_manager.get(event.task_id)

        self._active_task_id = None

        if task is None:
            self._set_message(
                "Inspection result is unavailable.",
                tone=FeedbackTone.ERROR,
            )

        elif task.status == TaskStatus.COMPLETED:
            if isinstance(task.result, MediaInfo):
                self._media_info = task.result

                self._show_results(task.result)
                self._set_message("Inspection complete.", tone=FeedbackTone.SUCCESS)

            else:
                self._set_message(
                    "Inspection returned an invalid result.",
                    tone=FeedbackTone.ERROR,
                )

        elif task.status == TaskStatus.CANCELLED:
            self._set_message("Inspection cancelled.")

        elif task.status == TaskStatus.FAILED:
            self._set_message(
                task.error or "Inspection failed.",
                tone=FeedbackTone.ERROR,
            )

        else:
            self._set_message(
                "Unexpected inspection state.",
                tone=FeedbackTone.ERROR,
            )

        self._update_controls()

    def _update_controls(self) -> None:
        busy = self.is_inspecting
        if busy:
            self._drop_overlay.deactivate()

        self._browse_button.setEnabled(not busy)

        self._inspect_button.setEnabled(
            not busy and self._selected_path is not None
        )

        task = (
            self._task_manager.get(self._active_task_id)
            if self._active_task_id is not None
            else None
        )

        self._cancel_button.setEnabled(
            task is not None
            and task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING)
        )

        self._export_button.setEnabled(
            not busy and self._media_info is not None
        )

        self._copy_button.setEnabled(not busy and self._media_info is not None)
        can_convert = self._can_handoff_conversion()
        self._convert_button.setVisible(can_convert)
        self._convert_button.setEnabled(can_convert)
        can_edit = self._can_handoff_edit()
        self._edit_button.setVisible(can_edit)
        self._edit_button.setEnabled(can_edit)
        self._inspect_button.setVisible(not busy)
        self._cancel_button.setVisible(busy)
        self._progress_bar.setVisible(busy)

    def _can_handoff_conversion(self) -> bool:
        return (
            not self.is_inspecting and self._selected_path is not None
            and self._media_info is not None
            and inspected_can_convert(self._selected_path, self._media_info)
        )

    def _request_conversion(self) -> None:
        if self._can_handoff_conversion():
            self.handoff_requested.emit(MediaHandoff(self._selected_path, HandoffTarget.CONVERT))

    def _can_handoff_edit(self) -> bool:
        return (not self.is_inspecting and self._selected_path is not None
                and self._media_info is not None
                and inspected_can_edit(self._selected_path, self._media_info))

    def _request_edit(self) -> None:
        if self._can_handoff_edit():
            self.handoff_requested.emit(MediaHandoff(self._selected_path, HandoffTarget.EDIT))

    def set_handoff_error(self, message: str) -> None:
        self._set_report_feedback(message, FeedbackTone.ERROR)

    def _set_message(
        self, message: str, *, tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._message_label.set_feedback(message, tone)

    def dispose(self) -> None:
        """Release external event subscriptions."""

        for subscription in self._subscriptions:
            subscription.cancel()

    @staticmethod
    def _get_dropped_file(
            mime_data: QMimeData,
    ) -> Path | None:
        if not mime_data.hasUrls():
            return None

        urls = mime_data.urls()

        if len(urls) != 1:
            return None

        url = urls[0]

        if not url.isLocalFile():
            return None

        path = Path(url.toLocalFile())

        if not path.is_file():
            return None

        return path

    def dragEnterEvent(
            self,
            event: QDragEnterEvent,
    ) -> None:
        if (
                not self.is_inspecting
                and self._get_dropped_file(event.mimeData())
                is not None
        ):
            self._drop_overlay.activate()

            event.acceptProposedAction()
            return

        self._drop_overlay.deactivate()

        event.ignore()

    def dragLeaveEvent(
            self,
            event: QDragLeaveEvent,
    ) -> None:
        self._drop_overlay.deactivate()

        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_overlay.deactivate()

        if self.is_inspecting:
            event.ignore()
            return

        path = self._get_dropped_file(
            event.mimeData()
        )

        if path is None:
            event.ignore()
            return

        self.select_file(path)

        event.acceptProposedAction()

    def export_results(self, path: Path) -> None:
        """Write the current inspection result to a file."""

        if self._media_info is None:
            raise RuntimeError(
                "No inspection results are available."
            )

        if (
            self._selected_path is not None
            and path.resolve() == self._selected_path.resolve()
        ):
            raise ValueError(
                "Cannot overwrite the inspected media file."
            )

        suffix = path.suffix.lower()

        if suffix == ".json":
            content = serialize_media_info(
                self._media_info
            )

        elif suffix == ".txt":
            content = serialize_tree(
                self._details
            )

        else:
            raise ValueError(
                f"Unsupported export format: {suffix}"
            )

        path.write_text(
            content + "\n",
            encoding="utf-8",
        )

    def _export(self) -> None:
        if (
                self._media_info is None
                or self._selected_path is None
                or self.is_inspecting
        ):
            return

        suggested_path = (
                self._selected_path.parent
                / f"{self._selected_path.stem}.inspection.json"
        )

        filename, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export inspection results",
            str(suggested_path),
            "JSON (*.json);;Text (*.txt)",
        )

        if not filename:
            return

        path = Path(filename)

        if not path.suffix:
            suffix = (
                ".txt"
                if selected_filter == "Text (*.txt)"
                else ".json"
            )

            path = path.with_suffix(suffix)

        try:
            if path.resolve() == self._selected_path.resolve():
                raise ValueError(
                    "Cannot overwrite the inspected media file."
                )

            self.export_results(path)

        except (OSError, ValueError, RuntimeError) as error:
            self._set_report_feedback(f"Export failed: {error}", FeedbackTone.ERROR)
            return

        self._set_report_feedback(f"Results exported to {path.name}.", FeedbackTone.SUCCESS)

    def _on_task_state_changed(
            self,
            event: TaskStateChanged,
    ) -> None:
        if event.task_id != self._active_task_id:
            return

        task = self._task_manager.get(event.task_id)

        if task is None:
            return

        if task.status == TaskStatus.RUNNING:
            self._set_message("Inspecting media…", tone=FeedbackTone.INFO)
        elif task.status == TaskStatus.CANCELLING:
            self._set_message(
                "Cancelling inspection…", tone=FeedbackTone.INFO
            )

        self._update_controls()