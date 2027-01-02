"""Reviewed direct-download batches using the shared task scheduler."""

from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHeaderView, QHBoxLayout, QLineEdit,
    QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.validation.direct_batch import parse_batch_links, review_batch
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import XenonError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import (
    TaskFinished, TaskProgressChanged, TaskRemoved, TaskStateChanged,
)
from xenon.shared.tasks.models import TaskStatus


class DirectBatchPanel(QWidget):
    USE, SOURCE, NAME, REPLACE, HTTP, STATUS = range(6)
    finished = Signal()

    def __init__(self, event_bus: EventBus, manager: TaskManager,
                 service: DirectDownloadService, parent=None, *, default_directory: Path | None = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self._service = service
        self._default_directory = default_directory
        self._entries = ()
        self._reviews = ()
        self._retained = ()
        self._batch_id = None
        self._task_rows = {}
        self._active = False
        self._submitting = False
        self._disposed = False
        self._build()
        self._subscriptions = tuple(
            event_bus.subscribe(kind, self._on_task_event)
            for kind in (TaskFinished, TaskProgressChanged, TaskStateChanged, TaskRemoved)
        )

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.XL)

        sources = WorkspaceSection("Batch sources", framed=True)
        self._links = QPlainTextEdit()
        self._links.setAccessibleName("Direct batch URLs")
        self._links.setPlaceholderText("One HTTP(S) URL per line")
        self._links.setFixedHeight(112)
        sources.body.addWidget(self._links)
        directory = QHBoxLayout()
        directory.addWidget(workspace_label("Folder", "body"))
        self._directory_field = QLineEdit(
            str(self._default_directory) if self._default_directory is not None else
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self._directory_field.setAccessibleName("Batch output folder")
        directory.addWidget(self._directory_field, 1)
        self._browse_button = QPushButton("Choose folder…")
        self._browse_button.clicked.connect(self._browse)
        directory.addWidget(self._browse_button)
        sources.body.addLayout(directory)
        self._review_button = QPushButton("Review links")
        self._review_button.clicked.connect(self.review_links)
        sources.header.addWidget(self._review_button)
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.hide()
        sources.body.addWidget(self._feedback)
        layout.addWidget(sources)

        self._review_section = WorkspaceSection("Batch review", framed=True)
        self._start_button = QPushButton("Download batch")
        self._start_button.setProperty("primaryAction", True)
        self._start_button.clicked.connect(self.start_batch)
        self._cancel_button = QPushButton("Cancel batch")
        self._cancel_button.clicked.connect(self.cancel_batch)
        self._cancel_button.hide()
        self._review_section.header.addWidget(self._start_button)
        self._review_section.header.addWidget(self._cancel_button)

        self._summary = workspace_label("", "secondary")
        self._review_section.body.addWidget(self._summary)
        self._table = QTableWidget(0, 6)
        self._table.setAccessibleName("Review batch transfers")
        self._table.setHorizontalHeaderLabels(["Use", "Source", "File name", "Replace", "HTTP", "Status"])
        self._table.horizontalHeaderItem(self.REPLACE).setToolTip("Allow replacement of the existing file for this entry.")
        self._table.horizontalHeaderItem(self.HTTP).setToolTip("Allow an unencrypted HTTP connection for this entry.")
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(Dimensions.CONTROL_HEIGHT)
        self._table.setWordWrap(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self._table.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        header = self._table.horizontalHeader()
        for column in (self.USE, self.REPLACE, self.HTTP):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for column in (self.SOURCE, self.NAME, self.STATUS):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self._table.setMinimumHeight(140)
        self._table.setMaximumHeight(320)
        self._table.itemChanged.connect(self._item_changed)
        self._review_section.body.addWidget(self._table)
        self._review_hint = workspace_label(
            "Double-click file names to edit them, or uncheck entries to exclude them.", "secondary",
        )
        self._review_section.body.addWidget(self._review_hint)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Batch completion")
        self._progress.hide()
        self._review_section.body.addWidget(self._progress)
        self._review_section.hide()
        layout.addWidget(self._review_section)

        for control in (self._directory_field, self._browse_button, self._review_button,
                        self._start_button, self._cancel_button):
            control.setFixedHeight(Dimensions.CONTROL_HEIGHT)
        self._links.textChanged.connect(self._invalidate)
        self._directory_field.textChanged.connect(self._invalidate)

    def _message(self, message: str, tone=FeedbackTone.NEUTRAL) -> None:
        self._feedback.set_feedback(message, tone)
        self._feedback.setVisible(bool(message))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose output folder", self._directory_field.text())
        if path:
            self._directory_field.setText(path)

    def _invalidate(self) -> None:
        if self._active or self._submitting or self._disposed:
            return
        self._entries = self._reviews = ()
        self._task_rows = {}
        self._batch_id = None
        self._table.setRowCount(0)
        self._review_section.hide()
        self._progress.hide()
        self._review_button.setText("Review links")
        self._message("")

    def _load_retained(self) -> bool:
        try:
            self._retained = tuple(record.destination for record in self._service.list_retained())
        except (XenonError, OSError, ValueError):
            self._message("Unable to check retained downloads. Review again before submitting.", FeedbackTone.ERROR)
            self._start_button.setEnabled(False)
            return False
        return True

    def review_links(self) -> None:
        if self._active or self._submitting or self._disposed:
            return
        if not self._entries or self._batch_id is not None:
            self._invalidate()
            try:
                self._entries = parse_batch_links(self._links.toPlainText())
            except XenonError as error:
                self._message(str(error), FeedbackTone.ERROR)
                return
        if not self._load_retained():
            return
        self._review_hint.show()
        self._render_review()
        self._review_section.show()
        self._review_button.setText("Refresh review")

    def _render_review(self) -> None:
        self._reviews = review_batch(
            self._entries, Path(self._directory_field.text().strip()),
            retained=self._retained, is_reserved=self._manager.is_destination_reserved,
        )
        self._entries = tuple(review.entry for review in self._reviews)
        with QSignalBlocker(self._table):
            self._table.setRowCount(len(self._reviews))
            self._table.setColumnHidden(self.HTTP, not any(r.needs_http for r in self._reviews))
            self._table.setColumnHidden(self.REPLACE, not any(r.needs_replace for r in self._reviews))
            for row, review in enumerate(self._reviews):
                entry = review.entry
                self._set_check(row, self.USE, entry.included)
                self._set_text(row, self.SOURCE, entry.source_label)
                self._set_text(row, self.NAME, entry.filename, editable=entry.included)
                self._set_check(row, self.REPLACE, entry.replacement is not None, enabled=review.needs_replace)
                self._set_check(row, self.HTTP, entry.allow_http and review.needs_http, enabled=review.needs_http)
                self._set_text(row, self.STATUS, review.status)
        included = sum(entry.included for entry in self._entries)
        ready = sum(review.request is not None for review in self._reviews)
        self._summary.setText(f"{included} selected · {ready} ready")
        hints = ["Double-click file names to edit them, or uncheck entries to exclude them."]
        if any(r.needs_replace for r in self._reviews):
            hints.append("Replace permits overwriting an existing file.")
        if any(r.needs_http for r in self._reviews):
            hints.append("HTTP permits an unencrypted transfer.")
        self._review_hint.setText(" ".join(hints))
        self._start_button.setEnabled(included > 0 and included == ready)
        self._message("")

    def _item(self, row: int, column: int) -> QTableWidgetItem:
        item = self._table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            self._table.setItem(row, column, item)
        return item

    def _set_text(self, row: int, column: int, value: str, *, editable=False) -> None:
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if editable:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        item.setText(value)
        item.setToolTip(f"<qt>{escape(value)}</qt>" if value else "")

    def _set_check(self, row: int, column: int, checked: bool, *, enabled=True) -> None:
        item = self._item(row, column)
        flags = Qt.ItemFlag.ItemIsUserCheckable
        if enabled:
            flags |= Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._active or self._submitting or self._batch_id is not None or self._disposed:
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
        elif column == self.HTTP:
            entry = replace(entry, allow_http=checked and review.needs_http)
        else:
            return
        self._entries = self._entries[:row] + (entry,) + self._entries[row + 1:]
        if self._load_retained():
            self._render_review()

    def start_batch(self) -> None:
        if self._active or self._submitting or self._disposed or self._batch_id is not None or not self._entries:
            return
        if not self._load_retained():
            return
        self._render_review()
        selected = [(row, review) for row, review in enumerate(self._reviews) if review.entry.included]
        if not selected or any(review.request is None for _, review in selected):
            self._message("Resolve all selected entries before starting the batch.", FeedbackTone.ERROR)
            return
        self._submitting = True
        self._start_button.setEnabled(False)
        try:
            batch = self._service.submit_batch(
                tuple(review.request for _, review in selected),
                reviewed_destinations=tuple(review.claim for _, review in selected),
            )
        except (XenonError, OSError, RuntimeError, ValueError) as error:
            self._start_button.setEnabled(True)
            self._message(str(error), FeedbackTone.ERROR)
            return
        finally:
            self._submitting = False
        if self._disposed:
            self._manager.cancel_batch(batch.id)
            return
        self._batch_id = batch.id
        self._task_rows = dict(zip(batch.task_ids, (row for row, _ in selected)))
        self._active = True
        with QSignalBlocker(self._table):
            for row in range(self._table.rowCount()):
                for column in range(self._table.columnCount()):
                    item = self._table.item(row, column)
                    item.setFlags(item.flags() & ~(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsUserCheckable))
        self._review_hint.hide()
        self._progress.show()
        self._sync_batch()

    def _on_task_event(self, event) -> None:
        if not self._disposed and event.task_id in self._task_rows:
            self._sync_batch(event.task_id)

    def _sync_batch(self, task_id=None) -> None:
        if self._batch_id is None:
            return
        was_active = self._active
        with QSignalBlocker(self._table):
            for identifier in self._task_rows if task_id is None else (task_id,):
                task = self._manager.get(identifier)
                if task is None:
                    continue
                status = task.status.name.capitalize()
                if task.status == TaskStatus.RUNNING and task.progress is not None:
                    status += f" · {int(task.progress)}%"
                self._set_text(self._task_rows[identifier], self.STATUS,
                               f"{status}: {task.error}" if task.error else status)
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
            self._cancel_button.setEnabled(bool(summary.queued or summary.running))
        else:
            self._active = False
        for control in (self._links, self._directory_field, self._browse_button, self._review_button):
            control.setEnabled(not self._active)
        self._start_button.setEnabled(False)
        self._cancel_button.setVisible(self._active)
        if was_active and not self._active:
            self._review_button.setText("Review links")
            if not self._disposed:
                self.finished.emit()

    def cancel_batch(self) -> None:
        if self._batch_id is not None and self._active:
            self._manager.cancel_batch(self._batch_id)
            self._sync_batch()

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        for subscription in self._subscriptions:
            subscription.cancel()
        self.cancel_batch()
