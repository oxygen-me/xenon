"""Multi-file conversion review and scheduler-backed execution."""

from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHeaderView, QHBoxLayout,
    QLineEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from xenon.application.dependencies.ffmpeg_capabilities import FFmpegCapabilityService
from xenon.application.services.media_probe import MediaProbeService
from xenon.features.conversion.domain.models import ConversionRequest, StreamMode
from xenon.features.conversion.execution.service import ConversionService
from xenon.features.conversion.presentation.formatting import get_available_containers
from xenon.features.conversion.validation.batch import (
    ConversionBatchEntry, ConversionBatchPolicy, apply_batch_extension, capture_batch_source,
    compatible_encoders, review_conversion_batch, suggest_batch_filename,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import ValidationError, XenonError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import (
    FFmpegCapabilitiesChanged, TaskFinished, TaskProgressChanged, TaskRemoved,
    TaskStateChanged, TaskWorkerReleased,
)
from xenon.shared.media.capabilities import CodecType, FFmpegCapabilities
from xenon.shared.media.compatibility import get_container_compatibility, supports_stream
from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.models import TaskStatus


def describe_batch_plan(request: ConversionRequest, media: MediaInfo, *, compact: bool = False) -> str:
    parts = []
    for label, options, streams in (
        ("Video", request.video, media.video_streams),
        ("Audio", request.audio, media.audio_streams),
        ("Subtitles", request.subtitles, media.subtitle_streams),
    ):
        if not streams:
            continue
        action = ("copy" if options.mode == StreamMode.COPY else
                  "discard" if options.mode == StreamMode.DISCARD else options.encoder)
        parts.append(f"{label[0] if compact else label}: {action}")
    return " · ".join(parts)


class ConversionBatchPanel(QWidget):
    USE, INPUT, NAME, PLAN, REPLACE, STATUS = range(6)

    def __init__(
        self, event_bus: EventBus, manager: TaskManager, probe_service: MediaProbeService,
        conversion_service: ConversionService, capability_service: FFmpegCapabilityService,
        parent: QWidget | None = None, *, default_directory: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._manager = manager
        self._probe = probe_service
        self._service = conversion_service
        self._capability_service = capability_service
        self._default_directory = default_directory
        self._entries = ()
        self._reviews = ()
        self._inspection_id = None
        self._inspection_rows = {}
        self._inspection_total = 0
        self._batch_id = None
        self._task_rows = {}
        self._active = False
        self._submitting = False
        self._disposed = False
        self._capabilities_pending = False
        self._build()
        self._subscriptions = tuple(
            event_bus.subscribe(kind, self._on_task_event)
            for kind in (TaskFinished, TaskProgressChanged, TaskRemoved, TaskStateChanged)
        ) + (
            event_bus.subscribe(TaskWorkerReleased, self._on_worker_released),
            event_bus.subscribe(FFmpegCapabilitiesChanged, self._on_capabilities_changed),
        )
        self._apply_capabilities()
        self._refresh_controls()

    @property
    def is_busy(self) -> bool:
        return self._submitting or bool(self._inspection_rows) or self._active

    @property
    def can_add_files(self) -> bool:
        return not self.is_busy and not self._disposed

    @property
    def _capabilities(self) -> FFmpegCapabilities | None:
        availability = self._capability_service.availability
        return availability.capabilities if availability.is_available else None

    @property
    def _extension(self) -> str:
        return self._container_combo.currentData() or ".mp4"

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(Spacing.XL)
        options = WorkspaceSection("Batch options", framed=True)
        self._add_button = QPushButton("Add files…")
        self._add_button.clicked.connect(self._browse_files)
        self._inspect_button = QPushButton("Inspect files")
        self._inspect_button.clicked.connect(self.inspect_files)
        self._cancel_inspection = QPushButton("Cancel inspection")
        self._cancel_inspection.clicked.connect(self.cancel_inspection)
        for button in (self._add_button, self._inspect_button, self._cancel_inspection):
            options.header.addWidget(button)

        folder = QHBoxLayout()
        folder.setSpacing(Spacing.SM)
        self._location_combo = QComboBox()
        self._location_combo.addItem("Source folders", "source")
        self._location_combo.addItem("Shared folder", "shared")
        self._location_combo.setAccessibleName("Batch output location")
        self._directory_field = QLineEdit(str(self._default_directory or ""))
        if self._default_directory is not None:
            self._location_combo.setCurrentIndex(self._location_combo.findData("shared"))
        self._directory_field.setPlaceholderText("Choose output folder")
        self._directory_field.setAccessibleName("Shared conversion output folder")
        self._browse_button = QPushButton("Choose folder…")
        self._browse_button.clicked.connect(self._browse_folder)
        folder.addWidget(workspace_label("Save to", "body"))
        folder.addWidget(self._location_combo, 1)
        folder.addWidget(self._directory_field, 2)
        folder.addWidget(self._browse_button)
        options.body.addLayout(folder)

        container = QHBoxLayout()
        container.setSpacing(Spacing.SM)
        self._container_combo = QComboBox()
        self._container_combo.setAccessibleName("Batch conversion output format")
        self._preserve_metadata = QCheckBox("Preserve metadata")
        self._preserve_metadata.setChecked(True)
        container.addWidget(workspace_label("Output format", "body"))
        container.addWidget(self._container_combo, 1)
        container.addWidget(self._preserve_metadata)
        options.body.addLayout(container)

        streams = QGridLayout()
        streams.setHorizontalSpacing(Spacing.SM)
        streams.setVerticalSpacing(Spacing.XS)
        self._stream_combos = {}
        for column, (kind, title) in enumerate(((CodecType.VIDEO, "Video"), (CodecType.AUDIO, "Audio"),
                            (CodecType.SUBTITLE, "Subtitles"))):
            combo = QComboBox()
            combo.setAccessibleName(f"Batch {title.lower()} handling")
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(9)
            self._stream_combos[kind] = combo
            streams.addWidget(workspace_label(title, "body"), 0, column)
            streams.addWidget(combo, 1, column)
            streams.setColumnStretch(column, 1)
        options.body.addLayout(streams)
        self._policy_hint = workspace_label("Automatic copies compatible streams and encodes others. Discard removes that stream type.", "secondary")
        options.body.addWidget(self._policy_hint)

        tools = QHBoxLayout()
        self._tool_status = FeedbackLabel()
        self._tool_status.setWordWrap(True)
        self._check_tools = QPushButton("Check tools")
        self._check_tools.clicked.connect(self._refresh_tools)
        tools.addWidget(self._tool_status, 1)
        tools.addWidget(self._check_tools)
        options.body.addLayout(tools)
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.hide()
        options.body.addWidget(self._feedback)
        outer.addWidget(options)

        review = WorkspaceSection("Batch review", framed=True)
        self._clear_button = QPushButton("Clear list")
        self._clear_button.clicked.connect(self.clear)
        self._refresh_button = QPushButton("Refresh review")
        self._refresh_button.clicked.connect(self.refresh_review)
        self._start_button = QPushButton("Convert batch")
        self._start_button.setProperty("primaryAction", True)
        self._start_button.clicked.connect(self.start_batch)
        self._cancel_button = QPushButton("Cancel batch")
        self._cancel_button.clicked.connect(self.cancel_batch)
        for button in (self._clear_button, self._refresh_button, self._start_button, self._cancel_button):
            review.header.addWidget(button)

        self._summary = workspace_label("Add files to begin.", "secondary")
        review.body.addWidget(self._summary)
        self._table = QTableWidget(0, 6)
        self._table.setAccessibleName("Review conversion batch")
        self._table.setHorizontalHeaderLabels(["Use", "Input file", "Output file", "Stream plan", "Replace", "Status"])
        self._table.horizontalHeaderItem(self.REPLACE).setToolTip("Allow overwriting the existing output for this entry.")
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(Dimensions.CONTROL_HEIGHT)
        self._table.setWordWrap(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self._table.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        header = self._table.horizontalHeader()
        for column in (self.USE, self.REPLACE):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for column in (self.INPUT, self.NAME, self.PLAN, self.STATUS):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self._table.setMinimumHeight(140)
        self._table.setMaximumHeight(320)
        self._table.itemChanged.connect(self._item_changed)
        review.body.addWidget(self._table)
        self._hint = workspace_label(
            "Double-click output file names to edit them. Uncheck files to exclude them; hover for paths and stream plans.",
            "secondary",
        )
        review.body.addWidget(self._hint)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Conversion batch completion")
        self._progress.hide()
        review.body.addWidget(self._progress)
        outer.addWidget(review)
        self._table.setColumnHidden(self.REPLACE, True)
        for control in (self._add_button, self._inspect_button, self._cancel_inspection,
                        self._location_combo, self._directory_field, self._browse_button,
                        self._container_combo, self._check_tools, self._clear_button,
                        self._refresh_button, self._start_button, self._cancel_button,
                        *self._stream_combos.values()):
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
        self._location_combo.currentIndexChanged.connect(self._destination_changed)
        self._directory_field.textChanged.connect(self._destination_changed)
        self._container_combo.currentIndexChanged.connect(self._container_changed)
        self._preserve_metadata.toggled.connect(self.refresh_review)
        for combo in self._stream_combos.values():
            combo.currentIndexChanged.connect(self._stream_changed)

    def _message(self, text: str, tone=FeedbackTone.NEUTRAL) -> None:
        self._feedback.set_feedback(text, tone)
        self._feedback.setVisible(bool(text))

    def _refresh_tools(self) -> None:
        if self.can_add_files:
            self._capability_service.refresh()

    def _on_capabilities_changed(self, event) -> None:
        if self._disposed:
            return
        if self.is_busy:
            self._capabilities_pending = True
        else:
            self._apply_capabilities()

    def _apply_capabilities(self) -> None:
        self._capabilities_pending = False
        capabilities = self._capabilities
        previous = self._extension
        if capabilities is not None:
            had_container = self._container_combo.currentIndex() >= 0
            with QSignalBlocker(self._container_combo):
                self._container_combo.clear()
                for option in get_available_containers(capabilities):
                    self._container_combo.addItem(option.name, option.extension)
                index = self._container_combo.findData(previous)
                if index < 0 and had_container:
                    self._container_combo.addItem(f"{previous[1:].upper()} (unavailable)", previous)
                    index = self._container_combo.count() - 1
                if index >= 0:
                    self._container_combo.setCurrentIndex(index)
            if self._extension != previous and self._batch_id is None:
                self._entries = tuple(apply_batch_extension(entry, self._extension) for entry in self._entries)
            self._rebuild_stream_controls(preserve_unavailable=True)
        self.refresh_review()
        self._refresh_controls()

    def _rebuild_stream_controls(self, *, preserve_unavailable: bool = False) -> None:
        capabilities = self._capabilities
        profile = get_container_compatibility(self._extension) if capabilities is not None else None
        for kind, combo in self._stream_combos.items():
            previous = combo.currentData()
            previously_supported = combo.count() > 1
            with QSignalBlocker(combo):
                combo.clear()
                supported = profile is not None and supports_stream(profile, kind)
                if supported:
                    combo.addItem("Automatic", "auto")
                    combo.addItem("Copy", "copy")
                combo.addItem("Discard" if supported else "Discard (unsupported)", "discard")
                if supported:
                    for encoder in compatible_encoders(profile, kind, capabilities):
                        combo.addItem(encoder, f"encode:{encoder}")
                    index = combo.findData(previous)
                    # An unsupported-container forced Discard is not a policy
                    # choice carried into a container that supports the stream.
                    if index >= 0 and (previous != "discard" or previously_supported):
                        combo.setCurrentIndex(index)
                    elif preserve_unavailable and isinstance(previous, str) and previous.startswith("encode:"):
                        combo.addItem(f"{previous.removeprefix('encode:')} (unavailable)", previous)
                        combo.setCurrentIndex(combo.count() - 1)
            combo.setToolTip("Choose automatic, copy, discard, or an installed encoder.")

    def _policy(self) -> ConversionBatchPolicy:
        return ConversionBatchPolicy(
            self._extension,
            self._stream_combos[CodecType.VIDEO].currentData(),
            self._stream_combos[CodecType.AUDIO].currentData(),
            self._stream_combos[CodecType.SUBTITLE].currentData(),
            self._preserve_metadata.isChecked(),
        )

    def _directory(self) -> Path | None:
        return (None if self._location_combo.currentData() == "source"
                else Path(self._directory_field.text().strip()))

    def _refresh_controls(self) -> None:
        idle = self.can_add_files
        capabilities = self._capabilities
        profile = get_container_compatibility(self._extension)
        ready = capabilities is not None and profile is not None and capabilities.find_muxer(profile.muxer) is not None and self._container_combo.count() > 0
        self._add_button.setText("New batch…" if self._batch_id is not None else "Add files…")
        shared = self._location_combo.currentData() == "shared"
        self._directory_field.setVisible(shared)
        self._browse_button.setVisible(shared)
        for control in (self._add_button, self._location_combo, self._directory_field,
                        self._browse_button, self._preserve_metadata):
            control.setEnabled(idle)
        self._container_combo.setEnabled(idle and capabilities is not None and self._container_combo.count() > 0)
        for combo in self._stream_combos.values():
            combo.setEnabled(idle and ready and combo.count() > 1)
        checking = self._capability_service.availability.is_checking
        message = ("Checking FFmpeg tools…" if checking else
                   "Check or install FFmpeg to inspect and convert files." if capabilities is None else
                   "No supported output containers are installed." if not ready else "")
        self._tool_status.set_feedback(message, FeedbackTone.INFO)
        self._tool_status.setVisible(bool(message))
        self._check_tools.setVisible(bool(message))
        self._check_tools.setEnabled(idle and not checking)
        self._inspect_button.setText(
            "Inspect files" if not any(e.media for e in self._entries) else "Inspect unresolved"
        )
        self._inspect_button.setEnabled(
            idle and capabilities is not None and self._batch_id is None
            and any(e.included and e.media is None for e in self._entries)
        )
        self._cancel_inspection.setVisible(bool(self._inspection_rows))
        inspection = self._manager.batch_summary(self._inspection_id) if self._inspection_id else None
        self._cancel_inspection.setEnabled(bool(inspection and (inspection.queued or inspection.running)))
        self._clear_button.setEnabled(idle and bool(self._entries))
        self._refresh_button.setVisible(not self._active and not self._inspection_rows)
        self._refresh_button.setEnabled(idle and bool(self._entries) and self._batch_id is None)
        self._start_button.setVisible(not self._active)
        selected = [review for review in self._reviews if review.entry.included]
        self._start_button.setEnabled(
            idle and ready and self._batch_id is None and bool(selected)
            and all(review.request is not None for review in selected)
        )
        self._cancel_button.setVisible(self._active)
        batch = self._manager.batch_summary(self._batch_id) if self._batch_id else None
        self._cancel_button.setEnabled(bool(batch and (batch.queued or batch.running)))

    def _browse_files(self) -> None:
        if not self.can_add_files:
            return
        directory = str(self._entries[-1].path.parent) if self._entries else ""
        filenames, _ = QFileDialog.getOpenFileNames(self, "Choose media files", directory, "All files (*)")
        if filenames:
            self.add_files(tuple(Path(name) for name in filenames))

    def _browse_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose output folder", self._directory_field.text())
        if path:
            self._directory_field.setText(path)

    def add_files(self, paths: tuple[Path, ...], *, raise_on_error: bool = False) -> bool:
        """Append local inputs; optionally surface rejection to the calling workspace."""
        try:
            return self._append_files(paths)
        except ValidationError as error:
            if raise_on_error:
                raise
            self._message(str(error), FeedbackTone.ERROR)
            return False

    def _append_files(self, paths: tuple[Path, ...]) -> bool:
        if not self.can_add_files:
            raise ValidationError("A batch inspection or conversion is already active.")
        if not isinstance(paths, tuple) or not paths or any(
            not isinstance(path, Path) or not path.is_absolute() for path in paths
        ):
            raise ValidationError("Choose absolute local file paths.")
        existing = self._entries if self._batch_id is None else ()
        seen = {str(entry.path).casefold() for entry in existing}
        additions = []
        duplicates = 0
        for path in paths:
            key = str(path).casefold()
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            additions.append(ConversionBatchEntry(path, suggest_batch_filename(path, self._extension)))
        if len(existing) + len(additions) > MAX_BATCH_SIZE:
            raise ValidationError(f"Adding these files would exceed the {MAX_BATCH_SIZE}-file batch limit.")
        if self._batch_id is not None:
            self.clear()
        self._entries = existing + tuple(additions)
        self._render_review()
        self._message(f"{duplicates} already listed." if duplicates else "")
        return bool(additions or duplicates)

    def clear(self) -> None:
        if not self.can_add_files:
            return
        self._entries = self._reviews = ()
        self._batch_id = None
        self._task_rows = {}
        self._progress.hide()
        self._message("")
        self._render_review()

    def _container_changed(self) -> None:
        if not self.can_add_files:
            return
        self._rebuild_stream_controls()
        if self._batch_id is None:
            self._entries = tuple(apply_batch_extension(entry, self._extension) for entry in self._entries)
            self.refresh_review()

    def _destination_changed(self) -> None:
        if self.can_add_files and self._batch_id is None:
            self._entries = tuple(replace(entry, replacement=None) for entry in self._entries)
            self.refresh_review()
        self._refresh_controls()

    def _stream_changed(self) -> None:
        if self.can_add_files and self._batch_id is None:
            self._entries = tuple(replace(entry, replacement=None) for entry in self._entries)
            self.refresh_review()

    def refresh_review(self) -> None:
        if not self.can_add_files or self._batch_id is not None:
            return
        self._render_review()
        self._message("")

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self._table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            self._table.setItem(row, column, item)
        return item

    def _text(self, row, column, value, *, editable=False, tooltip=None) -> None:
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if editable:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        item.setText(value)
        item.setToolTip(f"<qt>{escape(tooltip if tooltip is not None else value)}</qt>")

    def _check(self, row, column, checked, *, enabled) -> None:
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsUserCheckable
        if enabled:
            flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _render_review(self) -> None:
        self._reviews = review_conversion_batch(
            self._entries, self._directory(), self._policy(), self._capabilities,
            is_reserved=self._manager.is_destination_reserved,
            source_reserved=self._manager.is_source_reserved,
        )
        self._entries = tuple(review.entry for review in self._reviews)
        editable = self.can_add_files and self._batch_id is None
        with QSignalBlocker(self._table):
            self._table.setRowCount(len(self._reviews))
            self._table.setColumnHidden(self.REPLACE, not any(r.needs_replace for r in self._reviews))
            for row, review in enumerate(self._reviews):
                entry = review.entry
                self._check(row, self.USE, entry.included, enabled=editable)
                self._text(row, self.INPUT, entry.path.name, tooltip=str(entry.path))
                folder = self._directory() if self._directory() is not None else entry.path.parent
                self._text(row, self.NAME, entry.filename, editable=editable and entry.included,
                           tooltip=str(folder / entry.filename))
                plan = describe_batch_plan(review.planned, entry.media) if review.planned is not None else ""
                concise = describe_batch_plan(review.planned, entry.media, compact=True) if plan else "—"
                self._text(row, self.PLAN, concise, tooltip=plan or concise)
                self._check(row, self.REPLACE, entry.replacement is not None,
                            enabled=editable and review.needs_replace and review.planned is not None)
                self._text(row, self.STATUS, review.status)
        count = sum(entry.included for entry in self._entries)
        ready = sum(review.request is not None for review in self._reviews)
        self._summary.setText(f"{count} selected · {ready} ready" if self._entries else "Add files to begin.")
        self._table.setVisible(bool(self._entries))
        self._table.setFixedHeight(min(320, max(140, self._table.horizontalHeader().sizeHint().height()
                                                  + len(self._entries) * Dimensions.CONTROL_HEIGHT + 4)))
        self._hint.setVisible(bool(self._entries))
        self._refresh_controls()

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if not self.can_add_files or self._batch_id is not None:
            return
        row, column = item.row(), item.column()
        if not 0 <= row < len(self._entries):
            return
        entry, review = self._entries[row], self._reviews[row]
        checked = item.checkState() == Qt.CheckState.Checked
        if column == self.USE:
            entry = replace(entry, included=checked, replacement=None)
        elif column == self.NAME:
            entry = replace(entry, filename=item.text(), replacement=None)
        elif column == self.REPLACE:
            entry = replace(entry, replacement=review.claim if checked and review.needs_replace
                            and review.planned is not None else None)
        else:
            return
        self._entries = self._entries[:row] + (entry,) + self._entries[row + 1:]
        self.refresh_review()

    def inspect_files(self) -> None:
        if not self.can_add_files or self._batch_id is not None or self._capabilities is None:
            return
        self._render_review()
        entries = list(self._entries)
        selected = []
        for row, entry in enumerate(entries):
            if not entry.included or entry.media is not None:
                continue
            try:
                claim = capture_batch_source(entry.path)
                if self._manager.is_source_reserved(claim):
                    raise ValidationError("Input reserved by another task.")
            except ValidationError as error:
                entries[row] = replace(entry, inspection_status=str(error))
            else:
                entries[row] = replace(entry, source=claim, inspection_status="Queued for inspection")
                selected.append((row, claim))
        self._entries = tuple(entries)
        self._render_review()
        if not selected:
            self._message("No selected files can be inspected. Resolve input issues and retry.", FeedbackTone.WARNING)
            return
        self._submitting = True
        self._refresh_controls()
        try:
            batch = self._probe.submit_batch(
                tuple(claim.requested for _, claim in selected),
                reviewed_sources=tuple(claim for _, claim in selected),
            )
        except (XenonError, OSError, RuntimeError, ValueError) as error:
            if self._disposed:
                self._release_subscriptions()
            else:
                entries = list(self._entries)
                for row, _ in selected:
                    entries[row] = replace(entries[row], source=None, inspection_status="Inspection not queued; retry.")
                self._entries = tuple(entries)
                self._submitting = False
                self._render_review()
                self._message(str(error), FeedbackTone.ERROR)
            return
        finally:
            self._submitting = False
        self._inspection_id = batch.id
        self._inspection_rows = dict(zip(batch.task_ids, (row for row, _ in selected)))
        self._inspection_total = len(selected)
        if self._disposed:
            self.cancel_inspection()
        else:
            self._render_review()
            self._message("")
            self._progress.show()
        for identifier in tuple(batch.task_ids):
            if self._manager.get(identifier) is None or self._manager.can_remove(identifier):
                self._finish_inspection(identifier)
            else:
                self._sync_inspection_row(identifier)
        self._sync_inspection_progress()

    def _sync_inspection_row(self, task_id) -> None:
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
        self._summary.setText(f"Inspecting files · {done} of {self._inspection_total} finished")
        self._progress.setRange(0, self._inspection_total)
        self._progress.setValue(done)
        self._progress.setFormat("%v of %m inspected")
        self._refresh_controls()

    def _finish_inspection(self, task_id: str) -> None:
        if task_id not in self._inspection_rows:
            return
        row = self._inspection_rows.pop(task_id)
        task = self._manager.get(task_id)
        if not self._disposed:
            entry = self._entries[row]
            if task is not None and task.status == TaskStatus.COMPLETED and isinstance(task.result, MediaInfo):
                try:
                    if entry.source != capture_batch_source(entry.path):
                        raise ValidationError("Input changed; inspect again.")
                except ValidationError as error:
                    entry = replace(entry, media=None, source=None, inspection_status=str(error))
                else:
                    entry = replace(entry, media=task.result, inspection_status="Inspected")
            else:
                status = ("Inspection cancelled" if task and task.status == TaskStatus.CANCELLED else
                          "Inspection failed; retry or exclude.")
                entry = replace(entry, media=None, source=None, inspection_status=status)
            self._entries = self._entries[:row] + (entry,) + self._entries[row + 1:]
            with QSignalBlocker(self._table):
                self._text(row, self.STATUS, entry.inspection_status)
        if self._manager.can_remove(task_id):
            self._manager.remove(task_id)
        if not self._inspection_rows:
            self._inspection_id = None
            if self._disposed:
                self._release_subscriptions()
            else:
                self._progress.hide()
                self._apply_pending_capabilities()
                self._render_review()
        else:
            self._sync_inspection_progress()

    def cancel_inspection(self) -> None:
        if self._inspection_id and self._manager.get_batch(self._inspection_id) is not None:
            self._manager.cancel_batch(self._inspection_id)

    def start_batch(self) -> None:
        if not self.can_add_files or self._batch_id is not None or self._capabilities is None:
            return
        self._render_review()
        selected = [(row, review) for row, review in enumerate(self._reviews) if review.entry.included]
        if not selected or any(review.request is None for _, review in selected):
            self._message("Resolve all selected files before converting the batch.", FeedbackTone.ERROR)
            return
        self._submitting = True
        self._refresh_controls()
        try:
            batch = self._service.submit_batch(
                tuple(review.request for _, review in selected),
                reviewed_destinations=tuple(review.claim for _, review in selected),
                reviewed_sources=tuple(review.entry.source for _, review in selected),
            )
        except (XenonError, OSError, RuntimeError, ValueError) as error:
            if self._disposed:
                self._release_subscriptions()
            else:
                self._submitting = False
                self._render_review()
                self._message(str(error), FeedbackTone.ERROR)
            return
        finally:
            self._submitting = False
        self._batch_id = batch.id
        self._task_rows = dict(zip(batch.task_ids, (row for row, _ in selected)))
        self._active = True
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
        self._sync_batch()

    def _apply_pending_capabilities(self) -> None:
        if self._capabilities_pending and not self.is_busy:
            self._apply_capabilities()

    def _sync_batch(self, task_id=None) -> None:
        if self._disposed or self._batch_id is None:
            return
        with QSignalBlocker(self._table):
            for identifier in self._task_rows if task_id is None else (task_id,):
                task = self._manager.get(identifier)
                if task is None:
                    continue
                status = task.status.name.capitalize()
                if task.status == TaskStatus.RUNNING and task.progress is not None:
                    status += f" · {int(task.progress)}%"
                self._text(self._task_rows[identifier], self.STATUS, status,
                           tooltip=task.error or status)
        summary = self._manager.batch_summary(self._batch_id)
        if summary is not None:
            self._summary.setText(" · ".join(
                f"{getattr(summary, name)} {name}"
                for name in ("queued", "running", "cancelling", "completed", "failed", "cancelled")
                if getattr(summary, name)
            ))
            self._progress.setRange(0, summary.total)
            self._progress.setValue(summary.finished)
            self._progress.setFormat("%v of %m finished")
            self._active = not summary.is_finished
        else:
            self._active = False
        self._apply_pending_capabilities()
        self._refresh_controls()

    def cancel_batch(self) -> None:
        if self._batch_id and self._manager.get_batch(self._batch_id) is not None:
            self._manager.cancel_batch(self._batch_id)
            self._sync_batch()

    def _on_task_event(self, event) -> None:
        if self._disposed:
            return
        if event.task_id in self._inspection_rows:
            self._sync_inspection_row(event.task_id)
        elif event.task_id in self._task_rows:
            self._sync_batch(event.task_id)

    def _on_worker_released(self, event) -> None:
        self._finish_inspection(event.task_id)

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
