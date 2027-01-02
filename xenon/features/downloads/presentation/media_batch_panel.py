"""Independent, inspected batch workflow for remote media downloads."""

from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QStandardPaths, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHeaderView,
    QHBoxLayout, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from xenon.features.downloads.domain.models import DownloadMode
from xenon.features.downloads.domain.selection import DownloadSelection, normalize_remote_codec
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.execution.service import DownloadService
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
from xenon.shared.media.capabilities import CodecType
from xenon.features.downloads.presentation.formatting import describe_selection
from xenon.features.downloads.validation.media_batch import (
    apply_output_extension, available_extensions, parse_media_batch, review_media_batch, with_media,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.shared.errors import XenonError
from xenon.shared.events.types import (
    FFmpegAvailabilityChanged, YtDlpAvailabilityChanged, TaskProgressChanged,
    TaskStateChanged, TaskFinished, TaskRemoved, TaskWorkerReleased,
)
from xenon.shared.tasks.models import TaskStatus


def _selection_label(selection: DownloadSelection) -> str:
    parts = []
    for item in selection.formats:
        if item.has_video:
            codec = normalize_remote_codec(item.video_codec, CodecType.VIDEO)
            parts.append(f"{item.height}p" if item.height else (codec or "Video").upper())
        if item.has_audio:
            codec = normalize_remote_codec(item.audio_codec, CodecType.AUDIO)
            parts.append(f"{item.audio_bit_rate:g} kb/s" if item.audio_bit_rate else (codec or "Audio").upper())
    if selection.requires_merge:
        parts.append("Merge")
    elif selection.requires_remux:
        parts.append("Remux")
    return " · ".join(parts)


class MediaBatchPanel(QWidget):
    """Inspect links, review concrete requests, then submit one atomic batch."""

    USE, MEDIA, NAME, FORMATS, REPLACE, STATUS = range(6)

    def __init__(
        self, event_bus: EventBus, manager: TaskManager,
        extraction_service: RemoteExtractionService, download_service: DownloadService, *,
        ffmpeg_availability_service=None, ytdlp_availability_service=None,
        parent: QWidget | None = None, default_directory: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._manager = manager
        self._extraction_service = extraction_service
        self._download_service = download_service
        self._default_directory = default_directory
        self._ffmpeg = ffmpeg_availability_service
        self._ytdlp = ytdlp_availability_service
        self._entries = ()
        self._reviews = ()
        self._inspection_id = None
        self._inspection_rows = {}
        self._inspection_total = 0
        self._download_id = None
        self._download_rows = {}
        self._downloading = False
        self._submitting = False
        self._disposed = False
        self._build()
        self._subscriptions = tuple(
            event_bus.subscribe(kind, self._on_task_event)
            for kind in (TaskStateChanged, TaskFinished, TaskProgressChanged, TaskRemoved)
        ) + (
            event_bus.subscribe(TaskWorkerReleased, self._on_worker_released),
            event_bus.subscribe(FFmpegAvailabilityChanged, self._on_dependency_changed),
            event_bus.subscribe(YtDlpAvailabilityChanged, self._on_dependency_changed),
        )
        self._refresh_controls()

    @property
    def _busy(self) -> bool:
        return self._submitting or bool(self._inspection_rows) or self._downloading

    @property
    def _can_inspect(self) -> bool:
        return self._ytdlp is None or self._ytdlp.availability.is_available

    @property
    def _can_download(self) -> bool:
        return self._can_inspect and (self._ffmpeg is None or self._ffmpeg.availability.is_available)

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.XL)

        source = WorkspaceSection("Batch sources", framed=True)
        self._links = QPlainTextEdit()
        self._links.setAccessibleName("Media batch URLs")
        self._links.setPlaceholderText("One media URL per line")
        self._links.setFixedHeight(96)
        source.body.addWidget(self._links)
        self._inspect_button = QPushButton("Inspect links")
        self._inspect_button.clicked.connect(self.inspect_links)
        self._cancel_inspection_button = QPushButton("Cancel inspection")
        self._cancel_inspection_button.clicked.connect(self.cancel_inspection)
        source.header.addWidget(self._inspect_button)
        source.header.addWidget(self._cancel_inspection_button)
        self._check_tools = QPushButton("Check tools")
        self._check_tools.clicked.connect(self._check_dependencies)
        self._dependency_message = FeedbackLabel()
        self._dependency_message.setWordWrap(True)
        tools = QHBoxLayout()
        tools.addWidget(self._dependency_message, 1)
        tools.addWidget(self._check_tools)
        source.body.addLayout(tools)
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.hide()
        source.body.addWidget(self._feedback)
        self._mode_combo = QComboBox()
        for label, mode in (("Video and audio", DownloadMode.VIDEO_AUDIO),
                            ("Video only", DownloadMode.VIDEO_ONLY), ("Audio only", DownloadMode.AUDIO_ONLY)):
            self._mode_combo.addItem(label, mode)
        self._mode_combo.setAccessibleName("Batch content")
        self._container_combo = QComboBox()
        self._container_combo.setAccessibleName("Default batch output format")
        self._directory_field = QLineEdit(
            str(self._default_directory) if self._default_directory is not None else
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self._directory_field.setAccessibleName("Media batch output folder")
        self._browse_button = QPushButton("Choose folder…")
        self._browse_button.clicked.connect(self._browse)
        directory = QHBoxLayout()
        directory.addWidget(self._directory_field, 1)
        directory.addWidget(self._browse_button)
        policy = QHBoxLayout()
        policy.setSpacing(Spacing.SM)
        policy.addWidget(workspace_label("Content", "body"))
        policy.addWidget(self._mode_combo, 2)
        policy.addSpacing(Spacing.MD)
        policy.addWidget(workspace_label("Output format", "body"))
        policy.addWidget(self._container_combo, 1)
        source.body.addLayout(policy)
        directory.setSpacing(Spacing.SM)
        directory.insertWidget(0, workspace_label("Folder", "body"))
        source.body.addLayout(directory)
        layout.addWidget(source)

        self._review_section = WorkspaceSection("Batch review", framed=True)
        self._refresh_button = QPushButton("Refresh review")
        self._refresh_button.clicked.connect(self._refresh_review)
        self._start_button = QPushButton("Download batch")
        self._start_button.setProperty("primaryAction", True)
        self._start_button.clicked.connect(self.start_batch)
        self._cancel_button = QPushButton("Cancel batch")
        self._cancel_button.clicked.connect(self.cancel_batch)
        for button in (self._refresh_button, self._start_button, self._cancel_button):
            self._review_section.header.addWidget(button)
        self._summary = workspace_label("", "secondary")
        self._review_section.body.addWidget(self._summary)
        self._table = QTableWidget(0, 6)
        self._table.setAccessibleName("Review media batch")
        self._table.setHorizontalHeaderLabels(["Use", "Media", "File name", "Formats", "Replace", "Status"])
        self._table.horizontalHeaderItem(self.REPLACE).setToolTip("Allow replacement of the existing file for this entry.")
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(Dimensions.CONTROL_HEIGHT)
        self._table.setWordWrap(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self._table.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        header = self._table.horizontalHeader()
        for column in (self.USE, self.REPLACE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for column in (self.MEDIA, self.NAME, self.FORMATS, self.STATUS):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self._table.setMinimumHeight(140)
        self._table.setMaximumHeight(320)
        self._table.itemChanged.connect(self._item_changed)
        self._review_section.body.addWidget(self._table)
        self._hint = workspace_label(
            "Double-click a file name (including its extension) to edit it, or uncheck an entry to exclude it.",
            "secondary",
        )
        self._review_section.body.addWidget(self._hint)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Batch completion")
        self._progress.hide()
        self._review_section.body.addWidget(self._progress)
        self._review_section.hide()
        layout.addWidget(self._review_section)

        for control in (self._inspect_button, self._cancel_inspection_button,
                        self._check_tools, self._mode_combo, self._container_combo,
                        self._directory_field, self._browse_button, self._refresh_button,
                        self._start_button, self._cancel_button):
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
        self._rebuild_containers()
        self._links.textChanged.connect(self._invalidate)
        self._directory_field.textChanged.connect(self._directory_changed)
        self._mode_combo.currentIndexChanged.connect(self._mode_changed)
        self._container_combo.currentIndexChanged.connect(self._container_changed)

    def _message(self, text: str, tone=FeedbackTone.NEUTRAL) -> None:
        self._feedback.set_feedback(text, tone)
        self._feedback.setVisible(bool(text))

    def _check_dependencies(self) -> None:
        if self._busy or self._disposed:
            return
        for service in (self._ytdlp, self._ffmpeg):
            if service is not None and not service.availability.is_checking:
                service.refresh()
        self._refresh_controls()

    def _on_dependency_changed(self, event):
        if not self._disposed:
            self._refresh_controls()

    def _refresh_controls(self) -> None:
        idle = not self._busy and not self._disposed
        inspected = bool(self._entries) and self._download_id is None
        unresolved = any(entry.included and entry.valid_url and entry.media is None
                         for entry in self._entries)
        self._inspect_button.setText("Retry unresolved" if inspected else "Inspect links")
        self._inspect_button.setEnabled(idle and self._can_inspect and (not inspected or unresolved))
        self._cancel_inspection_button.setVisible(bool(self._inspection_rows))
        batch = self._manager.batch_summary(self._inspection_id) if self._inspection_id else None
        self._cancel_inspection_button.setEnabled(bool(batch and (batch.running or batch.queued)))
        for control in (self._links, self._mode_combo, self._container_combo,
                        self._directory_field, self._browse_button):
            control.setEnabled(idle)
        self._refresh_button.setVisible(self._download_id is None and not self._inspection_rows)
        self._refresh_button.setEnabled(idle and inspected)
        self._start_button.setVisible(not self._downloading)
        selected = [review for review in self._reviews if review.entry.included]
        self._start_button.setEnabled(
            idle and self._can_download and inspected and bool(selected)
            and all(review.request is not None for review in selected)
        )
        self._cancel_button.setVisible(self._downloading)
        summary = self._manager.batch_summary(self._download_id) if self._download_id else None
        self._cancel_button.setEnabled(bool(summary and (summary.queued or summary.running)))

        services = tuple(s for s in (self._ytdlp, self._ffmpeg) if s is not None)
        checking = any(s.availability.is_checking for s in services)
        message = ("Checking tools…" if checking else
                   "Check or install yt-dlp to inspect media." if not self._can_inspect else
                   "FFmpeg / FFprobe are required to download media." if not self._can_download else "")
        self._dependency_message.set_feedback(message, FeedbackTone.INFO)
        self._dependency_message.setVisible(bool(message))
        self._check_tools.setVisible(bool(message and services))
        self._check_tools.setEnabled(idle and not checking)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose output folder", self._directory_field.text())
        if path:
            self._directory_field.setText(path)

    def _invalidate(self) -> None:
        if self._busy or self._disposed:
            return
        self._entries = self._reviews = ()
        self._download_id = None
        self._download_rows = {}
        with QSignalBlocker(self._table):
            self._table.setRowCount(0)
        self._review_section.hide()
        self._progress.hide()
        self._message("")
        self._refresh_controls()

    def _rebuild_containers(self) -> None:
        mode = self._mode_combo.currentData()
        previous = self._container_combo.currentData()
        with QSignalBlocker(self._container_combo):
            self._container_combo.clear()
            for extension in available_extensions(mode):
                self._container_combo.addItem(extension[1:].upper(), extension)
            preferred = previous if previous is not None else ".mp4"
            index = self._container_combo.findData(preferred)
            if index >= 0:
                self._container_combo.setCurrentIndex(index)

    def _mode_changed(self) -> None:
        self._rebuild_containers()
        self._container_changed()

    def _container_changed(self) -> None:
        if self._busy or self._disposed or not self._entries or self._download_id is not None:
            return
        extension = self._container_combo.currentData()
        self._entries = tuple(apply_output_extension(entry, extension) for entry in self._entries)
        self._refresh_review()

    def _directory_changed(self) -> None:
        if self._busy or self._disposed or self._download_id is not None:
            return
        self._entries = tuple(replace(entry, replacement=None) for entry in self._entries)
        self._refresh_review()

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self._table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            self._table.setItem(row, column, item)
        return item

    def _text(self, row, column, text, *, editable=False, tooltip=None):
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if editable:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        item.setText(text)
        item.setToolTip(f"<qt>{escape(tooltip if tooltip is not None else text).replace(chr(10), '<br>')}</qt>")

    def _check(self, row, column, checked, *, enabled):
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsUserCheckable
        if enabled:
            flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _refresh_review(self) -> None:
        if self._busy or self._disposed or not self._entries or self._download_id is not None:
            return
        self._render_review()
        self._message("")

    def _render_review(self) -> None:
        self._reviews = review_media_batch(
            self._entries, Path(self._directory_field.text().strip()), self._mode_combo.currentData(),
            is_reserved=self._manager.is_destination_reserved,
        )
        self._entries = tuple(review.entry for review in self._reviews)
        editable = not self._busy and self._download_id is None
        with QSignalBlocker(self._table):
            self._table.setRowCount(len(self._reviews))
            self._table.setColumnHidden(self.REPLACE, not any(r.needs_replace for r in self._reviews))
            for row, review in enumerate(self._reviews):
                entry = review.entry
                self._check(row, self.USE, entry.included, enabled=editable)
                self._text(row, self.MEDIA, entry.source_label)
                self._text(row, self.NAME, entry.filename,
                           editable=editable and entry.included and entry.media is not None)
                selection = review.selection
                if selection is None:
                    self._text(row, self.FORMATS, "—")
                else:
                    detail = describe_selection(selection)
                    summary = " + ".join(selection.format_ids)
                    self._text(row, self.FORMATS, _selection_label(selection), tooltip=f"Format IDs: {summary}\n{detail}")
                self._check(row, self.REPLACE, entry.replacement is not None,
                            enabled=editable and review.needs_replace)
                self._text(row, self.STATUS, review.status)
        selected = sum(entry.included for entry in self._entries)
        ready = sum(review.request is not None for review in self._reviews)
        self._summary.setText(f"{selected} selected · {ready} ready")
        self._hint.show()
        self._review_section.show()
        self._refresh_controls()

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._busy or self._disposed or self._download_id is not None:
            return
        row, column = item.row(), item.column()
        if not 0 <= row < len(self._entries):
            return
        entry = self._entries[row]
        review = self._reviews[row]
        checked = item.checkState() == Qt.CheckState.Checked
        if column == self.USE:
            entry = replace(entry, included=checked, replacement=None)
        elif column == self.NAME:
            entry = replace(entry, filename=item.text(), replacement=None)
        elif column == self.REPLACE:
            entry = replace(entry, replacement=review.claim if checked and review.needs_replace else None)
        else:
            return
        self._entries = self._entries[:row] + (entry,) + self._entries[row + 1:]
        self._refresh_review()

    def inspect_links(self) -> None:
        if self._busy or self._disposed or not self._can_inspect:
            return
        self._message("")
        if not self._entries or self._download_id is not None:
            self._invalidate()
            try:
                self._entries = parse_media_batch(self._links.toPlainText())
            except XenonError as error:
                self._message(str(error), FeedbackTone.ERROR)
                return
        rows = [row for row, entry in enumerate(self._entries)
                if entry.included and entry.valid_url and entry.media is None]
        self._render_review()
        if not rows:
            return
        self._submitting = True
        self._refresh_controls()
        try:
            batch = self._extraction_service.submit_batch(tuple(self._entries[row].url for row in rows))
        except (XenonError, OSError, ValueError, RuntimeError):
            if self._disposed:
                self._release_subscriptions()
            else:
                self._message("Unable to queue media inspection. Retry after checking tools.", FeedbackTone.ERROR)
            return
        finally:
            self._submitting = False
            if not self._disposed:
                self._refresh_controls()
        self._inspection_id = batch.id
        self._inspection_rows = dict(zip(batch.task_ids, rows))
        self._inspection_total = len(rows)
        if self._disposed:
            self.cancel_inspection()
        else:
            self._render_review()
            self._progress.show()
        for task_id in tuple(batch.task_ids):
            if self._manager.get(task_id) is None or self._manager.can_remove(task_id):
                self._on_inspection_released(task_id)
            else:
                self._sync_inspection_row(task_id)
        if not self._disposed:
            self._sync_inspection_progress()

    def _sync_inspection_row(self, task_id):
        task = self._manager.get(task_id)
        if self._disposed or task is None or task_id not in self._inspection_rows:
            return
        status = {
            TaskStatus.QUEUED: "Queued for inspection",
            TaskStatus.RUNNING: "Inspecting…",
            TaskStatus.CANCELLING: "Cancelling inspection…",
        }.get(task.status, "Finishing inspection…")
        with QSignalBlocker(self._table):
            self._text(self._inspection_rows[task_id], self.STATUS, status)

    def _sync_inspection_progress(self) -> None:
        if self._disposed or not self._inspection_rows:
            return
        done = self._inspection_total - len(self._inspection_rows)
        self._summary.setText(f"Inspecting media · {done} of {self._inspection_total} finished")
        self._progress.setRange(0, self._inspection_total)
        self._progress.setValue(done)
        self._progress.setFormat("%v of %m inspected")
        self._refresh_controls()

    def _on_inspection_released(self, task_id):
        if task_id not in self._inspection_rows:
            return
        row = self._inspection_rows.pop(task_id)
        task = self._manager.get(task_id)
        if not self._disposed:
            entry = self._entries[row]
            if task is not None and task.status == TaskStatus.COMPLETED:
                entry = with_media(entry, task.result, self._container_combo.currentData())
            else:
                status = ("Inspection cancelled" if task and task.status == TaskStatus.CANCELLED
                          else "Inspection failed (retry or exclude)")
                entry = replace(entry, inspection_status=status)
            self._entries = self._entries[:row] + (entry,) + self._entries[row + 1:]
            with QSignalBlocker(self._table):
                self._text(row, self.MEDIA, entry.source_label)
                self._text(row, self.NAME, entry.filename)
                self._text(row, self.STATUS, entry.inspection_status)
        if self._manager.can_remove(task_id):
            self._manager.remove(task_id)
        if not self._inspection_rows:
            self._inspection_id = None
            if self._disposed:
                self._release_subscriptions()
            else:
                self._progress.hide()
                self._render_review()
        else:
            self._sync_inspection_progress()

    def cancel_inspection(self) -> None:
        if self._inspection_id is not None and self._manager.get_batch(self._inspection_id) is not None:
            self._manager.cancel_batch(self._inspection_id)

    def start_batch(self) -> None:
        if self._busy or self._disposed or not self._can_download or self._download_id is not None:
            return
        if not self._entries:
            return
        self._render_review()
        selected = [(row, review) for row, review in enumerate(self._reviews) if review.entry.included]
        if not selected or any(review.request is None for _, review in selected):
            self._message("Resolve all selected entries before starting the batch.", FeedbackTone.ERROR)
            return
        self._submitting = True
        self._refresh_controls()
        try:
            batch = self._download_service.submit_batch(
                tuple(review.request for _, review in selected),
                reviewed_destinations=tuple(review.claim for _, review in selected),
            )
        except (XenonError, OSError, ValueError, RuntimeError):
            if self._disposed:
                self._release_subscriptions()
            else:
                self._message("Unable to submit the batch. Refresh the review and check destinations.", FeedbackTone.ERROR)
            return
        finally:
            self._submitting = False
            if not self._disposed:
                self._refresh_controls()
        self._download_id = batch.id
        self._download_rows = dict(zip(batch.task_ids, (row for row, _ in selected)))
        self._downloading = True
        if self._disposed:
            self.cancel_batch()
            self._release_subscriptions()
            return
        with QSignalBlocker(self._table):
            for row in range(self._table.rowCount()):
                for column in range(self._table.columnCount()):
                    item = self._table.item(row, column)
                    item.setFlags(item.flags() & ~(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsUserCheckable))
        self._hint.hide()
        self._progress.show()
        self._message("")
        self._sync_download()

    def _sync_download(self, task_id=None):
        if self._disposed or self._download_id is None:
            return
        with QSignalBlocker(self._table):
            for identifier in self._download_rows if task_id is None else (task_id,):
                task = self._manager.get(identifier)
                if task is None:
                    continue
                status = task.status.name.capitalize()
                if task.status == TaskStatus.RUNNING and task.progress is not None:
                    status += f" · {int(task.progress)}%"
                self._text(self._download_rows[identifier], self.STATUS, status,
                           tooltip="Download failed. See Tasks for details." if task.status == TaskStatus.FAILED else status)
        summary = self._manager.batch_summary(self._download_id)
        if summary is not None:
            self._summary.setText(" · ".join(
                f"{getattr(summary, name)} {name}"
                for name in ("queued", "running", "cancelling", "completed", "failed", "cancelled")
                if getattr(summary, name)
            ))
            self._progress.setRange(0, summary.total)
            self._progress.setValue(summary.finished)
            self._progress.setFormat("%v of %m finished")
            self._downloading = not summary.is_finished
        else:
            self._downloading = False
        self._refresh_controls()

    def cancel_batch(self) -> None:
        if self._download_id is not None and self._manager.get_batch(self._download_id) is not None:
            self._manager.cancel_batch(self._download_id)
            self._sync_download()

    def _on_task_event(self, event):
        if self._disposed:
            return
        if event.task_id in self._inspection_rows:
            self._sync_inspection_row(event.task_id)
        elif event.task_id in self._download_rows:
            self._sync_download(event.task_id)

    def _on_worker_released(self, event):
        self._on_inspection_released(event.task_id)

    def _release_subscriptions(self) -> None:
        for subscription in self._subscriptions:
            subscription.cancel()
        self._subscriptions = ()

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self.cancel_inspection()
        self.cancel_batch()
        if not self._inspection_rows and not self._submitting:
            self._release_subscriptions()
