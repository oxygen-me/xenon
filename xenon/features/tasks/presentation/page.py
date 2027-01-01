"""Centralized background task management page."""

from html import escape

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QHBoxLayout, QProgressBar,
    QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem, QWidget,
)

from xenon.shared.events.types import (
    TaskBatchRegistered,
    TaskBatchRemoved,
    TaskDetailChanged,
    TaskProgressChanged,
    TaskRegistered,
    TaskRemoved,
    TaskStateChanged,
    TaskWorkerReleased,
)
from xenon.shared.events.bus import EventBus
from xenon.shared.tasks.batches import BatchSummary, TaskBatch
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.gui.theme.tokens import Spacing
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.features.tasks.presentation.formatting import (
    TaskFilter,
    can_cancel_task,
    finished_runtime,
    format_batch_detail,
    format_batch_progress,
    format_batch_status,
    format_task_progress,
    format_task_status,
    task_matches_filter,
    task_status_message,
)


class TasksPage(WorkspacePage):
    """Observe and manage application background tasks."""

    TASK_ID_ROLE = Qt.ItemDataRole.UserRole
    BATCH_ID_ROLE = Qt.ItemDataRole.UserRole + 1

    def __init__(
        self,
        event_bus: EventBus,
        task_manager: TaskManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Tasks", parent)
        self._task_manager = task_manager
        self._disposed = False
        self._items: dict[str, QTreeWidgetItem] = {}
        self._batch_items: dict[str, QTreeWidgetItem] = {}
        self._details: dict[str, str] = {}
        self.setObjectName("tasksPage")

        self._build_ui()

        self._subscriptions = (
            event_bus.subscribe(TaskBatchRegistered, self._on_batch_event),
            event_bus.subscribe(TaskBatchRemoved, self._on_batch_event),
            event_bus.subscribe(TaskRegistered, self._on_task_event),
            event_bus.subscribe(TaskRemoved, self._on_task_event),
            event_bus.subscribe(TaskStateChanged, self._on_task_event),
            event_bus.subscribe(TaskWorkerReleased, self._on_task_event),
            event_bus.subscribe(TaskProgressChanged, self._on_task_progress),
            event_bus.subscribe(TaskDetailChanged, self._on_task_detail),
        )

        self.refresh()

    def _build_ui(self) -> None:
        self.body.removeWidget(self.title_label)
        heading = QHBoxLayout()
        heading.addWidget(self.title_label, 1)
        self._clear_button = QPushButton("Clear finished")
        self._clear_button.setToolTip("Remove finished task records, including those hidden by the filter. Output files are kept.")
        self._clear_button.clicked.connect(self.clear_finished)
        heading.addWidget(self._clear_button)
        self.body.insertLayout(0, heading)

        inventory = WorkspaceSection("Background tasks", framed=True)
        inventory.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._filter = QComboBox()
        self._filter.setAccessibleName("Filter tasks")
        for label, value in (
            ("All tasks", TaskFilter.ALL), ("Active", TaskFilter.ACTIVE),
            ("Finished", TaskFilter.FINISHED), ("Failed", TaskFilter.FAILED),
        ):
            self._filter.addItem(label, value)
        inventory.header.addWidget(self._filter)
        summary_row = QHBoxLayout()
        summary_row.setSpacing(Spacing.SM)
        self._summary = workspace_label("", "secondary")
        self._failure_summary = FeedbackLabel()
        summary_row.addWidget(self._summary)
        summary_row.addWidget(self._failure_summary)
        summary_row.addStretch()
        inventory.body.addLayout(summary_row)

        self._tree = QTreeWidget()
        self._tree.setObjectName("taskList")
        self._tree.setAccessibleName("Background tasks")
        self._tree.setHeaderLabels(["Task", "Status", "Progress"])
        self._tree.setRootIsDecorated(True)
        self._tree.setItemsExpandable(True)
        self._tree.setIndentation(20)
        self._tree.setAlternatingRowColors(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setMinimumHeight(144)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self._tree.setColumnWidth(1, 156)
        self._tree.setColumnWidth(2, 148)
        self._tree.itemSelectionChanged.connect(self._update_controls)
        self._tree.itemCollapsed.connect(self._on_item_collapsed)
        self._empty_state = workspace_label("No background tasks yet.", "secondary")
        self._empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory.body.addWidget(self._empty_state, 1)
        inventory.body.addWidget(self._tree, 1)
        self.body.addWidget(inventory, 1)

        self._selected_section = WorkspaceSection("Selection", framed=True)
        layout = self._selected_section.body
        self._selected_name = workspace_label("", "subheading")
        self._selected_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._selected_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self._selected_name)
        self._status_label = FeedbackLabel()
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)
        self._progress_label = workspace_label("", "secondary")
        self._selected_progress = QProgressBar()
        self._selected_progress.setAccessibleName("Selected task progress")
        self._selected_progress.setTextVisible(False)
        layout.addWidget(self._progress_label)
        layout.addWidget(self._selected_progress)
        self._detail_label = workspace_label("", "secondary")
        self._detail_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._detail_label)
        self._runtime_label = workspace_label("", "secondary")
        layout.addWidget(self._runtime_label)
        self._error_label = FeedbackLabel()
        self._error_label.setWordWrap(True)
        self._error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._error_label)
        self._worker_notice = FeedbackLabel()
        self._worker_notice.setWordWrap(True)
        layout.addWidget(self._worker_notice)

        actions = QHBoxLayout()
        self._cancel_button = QPushButton("Cancel task")
        self._remove_button = QPushButton("Remove record")
        self._remove_button.setToolTip("Remove this finished task record. Output files are kept.")
        self._cancel_button.clicked.connect(self.cancel_selected)
        self._remove_button.clicked.connect(self.remove_selected)
        actions.addWidget(self._cancel_button)
        actions.addWidget(self._remove_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.body.addWidget(self._selected_section)
        self._filter.currentIndexChanged.connect(self._filter_changed)

    @property
    def selected_task(self) -> Task | None:
        item = self._tree.currentItem()
        if item is None or item.isHidden() or not item.isSelected():
            return None
        task_id = item.data(0, self.TASK_ID_ROLE)
        if task_id is None:
            return None
        parent = item.parent()
        if parent is not None and (parent.isHidden() or not parent.isExpanded()):
            return None
        return self._task_manager.get(task_id)

    @property
    def selected_batch(self) -> TaskBatch | None:
        item = self._tree.currentItem()
        if item is None or item.isHidden() or not item.isSelected():
            return None
        batch_id = item.data(0, self.BATCH_ID_ROLE)
        return self._task_manager.get_batch(batch_id) if batch_id is not None else None

    def _on_item_collapsed(self, item: QTreeWidgetItem) -> None:
        if self._disposed:
            return
        current = self._tree.currentItem()
        if current is not None and current.parent() is item:
            self._tree.setCurrentItem(item)

    def refresh(self) -> None:
        if self._disposed:
            return
        tasks = self._task_manager.get_all()
        current_ids = {task.id for task in tasks}
        batches = self._task_manager.get_all_batches()
        current_batch_ids = {batch.id for batch in batches}
        with QSignalBlocker(self._tree):
            for task_id in tuple(self._items):
                if task_id not in current_ids:
                    self._remove_item(task_id)
            for batch_id in tuple(self._batch_items):
                if batch_id not in current_batch_ids:
                    self._remove_batch_item(batch_id)
            for task in tasks:
                self._upsert_task(task)
            for batch in batches:
                self._update_batch_item(batch.id)
        self._apply_filter()
        self._update_controls()

    def _upsert_task(self, task: Task) -> None:
        item = self._items.get(task.id)
        if item is None:
            item = QTreeWidgetItem()
            item.setData(0, self.TASK_ID_ROLE, task.id)
            self._items[task.id] = item
            batch = self._task_manager.get_batch(task.batch_id) if task.batch_id else None
            if batch is None:
                self._tree.insertTopLevelItem(0, item)
            else:
                parent = self._ensure_batch_item(batch)
                # A registration observer can cancel a member before the batch
                # registration reaches this page. Keep submission order even
                # if those state events arrive before the initial refresh.
                position = sum(task_id in self._items for task_id in batch.task_ids[:batch.task_ids.index(task.id)])
                parent.insertChild(position, item)
                if parent.childCount() == 1:
                    parent.setExpanded(True)

        item.setText(0, task.name)
        item.setText(1, format_task_status(task.status))
        item.setText(2, format_task_progress(task))
        item.setToolTip(0, f"<qt>{escape(task.name)}</qt>")
        item.setToolTip(1, f"<qt>{escape(task.error)}</qt>" if task.error else "")
        if task.is_finished:
            self._details.pop(task.id, None)

    def _ensure_batch_item(self, batch: TaskBatch) -> QTreeWidgetItem:
        item = self._batch_items.get(batch.id)
        if item is None:
            item = QTreeWidgetItem()
            item.setData(0, self.BATCH_ID_ROLE, batch.id)
            item.setText(0, batch.name)
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            item.setToolTip(0, f"<qt>{escape(batch.name)}</qt>")
            self._batch_items[batch.id] = item
            self._tree.insertTopLevelItem(0, item)
        return item

    def _update_batch_item(self, batch_id: str) -> None:
        item = self._batch_items.get(batch_id)
        if item is None:
            return
        summary = self._task_manager.batch_summary(batch_id)
        if summary is None:
            self._remove_batch_item(batch_id)
            return
        item.setText(1, format_batch_status(summary))
        item.setText(2, format_batch_progress(summary))
        item.setToolTip(1, format_batch_detail(summary))
        item.setToolTip(2, "Finished jobs in the entire batch, including removed records.")

    def _remove_batch_item(self, batch_id: str) -> None:
        item = self._batch_items.pop(batch_id, None)
        if item is not None:
            index = self._tree.indexOfTopLevelItem(item)
            if index >= 0:
                self._tree.takeTopLevelItem(index)

    def _remove_item(self, task_id: str) -> str | None:
        self._details.pop(task_id, None)
        item = self._items.pop(task_id, None)
        if item is None:
            return None
        parent = item.parent()
        if parent is not None:
            batch_id = parent.data(0, self.BATCH_ID_ROLE)
            parent.removeChild(item)
            return batch_id
        index = self._tree.indexOfTopLevelItem(item)
        if index >= 0:
            self._tree.takeTopLevelItem(index)
        return None

    def _set_item_visible(self, item: QTreeWidgetItem, visible: bool) -> None:
        if not visible and item.isSelected():
            item.setSelected(False)
        if not visible and self._tree.currentItem() is item:
            self._tree.setCurrentItem(None)
        if item.isHidden() != (not visible):
            item.setHidden(not visible)

    def _apply_filter(self) -> None:
        selection = self._filter.currentData()
        shown = 0
        visible_batches = set()
        with QSignalBlocker(self._tree):
            for task_id, item in self._items.items():
                task = self._task_manager.get(task_id)
                visible = task is not None and task_matches_filter(task, selection)
                self._set_item_visible(item, visible)
                shown += int(visible)
                if visible and item.parent() is not None:
                    visible_batches.add(item.parent().data(0, self.BATCH_ID_ROLE))
            for batch_id, item in self._batch_items.items():
                self._set_item_visible(item, batch_id in visible_batches)
        self._tree.setVisible(bool(shown))
        self._empty_state.setText({
            TaskFilter.ALL: "No background tasks yet.",
            TaskFilter.ACTIVE: "No active tasks.",
            TaskFilter.FINISHED: "No finished tasks.",
            TaskFilter.FAILED: "No failed tasks.",
        }[selection])
        self._empty_state.setVisible(not shown)

    def _filter_changed(self) -> None:
        if self._disposed:
            return
        self._apply_filter()
        self._update_controls()

    def _on_batch_event(self, event: TaskBatchRegistered | TaskBatchRemoved) -> None:
        if self._disposed:
            return
        if isinstance(event, TaskBatchRemoved) and event.batch_id not in self._batch_items:
            return
        # Registration publishes after every member is already in the manager.
        # Load the group once, preserving existing tree items and selection.
        self.refresh()

    def _on_task_event(
        self,
        event: TaskRegistered | TaskRemoved | TaskStateChanged | TaskWorkerReleased,
    ) -> None:
        if self._disposed:
            return
        task = self._task_manager.get(event.task_id)
        if isinstance(event, TaskRegistered) and task is not None and task.id in self._items:
            return
        with QSignalBlocker(self._tree):
            if task is None:
                batch_id = self._remove_item(event.task_id)
            else:
                self._upsert_task(task)
                batch_id = task.batch_id
            if batch_id is not None:
                self._update_batch_item(batch_id)
        self._apply_filter()
        self._update_controls()

    def _update_controls(self) -> None:
        if self._disposed:
            return
        task = self.selected_task
        tasks = self._task_manager.get_all()
        active = sum(not item.is_finished for item in tasks)
        finished = len(tasks) - active
        failures = sum(item.status is TaskStatus.FAILED for item in tasks)
        self._summary.setText(f"{active} active · {finished} finished")
        self._failure_summary.set_feedback(f"{failures} failed" if failures else "", FeedbackTone.WARNING)
        self._failure_summary.setVisible(bool(failures))

        self._clear_button.setEnabled(
            any(self._task_manager.can_remove(item.id) for item in tasks)
        )
        batch = self.selected_batch
        if batch is not None:
            summary = self._task_manager.batch_summary(batch.id)
            if summary is not None:
                self._update_batch_controls(batch, summary)
                return

        self._cancel_button.setText("Cancel task")
        self._cancel_button.setToolTip("")
        self._remove_button.setText("Remove record")
        self._remove_button.setToolTip("Remove this finished task record. Output files are kept.")
        self._progress_label.setToolTip("")
        self._selected_progress.setAccessibleName("Selected task progress")
        removable = task is not None and self._task_manager.can_remove(task.id)
        self._cancel_button.setVisible(
            task is not None and task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING, TaskStatus.CANCELLING)
        )
        self._cancel_button.setEnabled(task is not None and can_cancel_task(task))
        self._remove_button.setVisible(task is not None and task.is_finished)
        self._remove_button.setEnabled(removable)
        self._selected_section.setVisible(task is not None)
        self._selected_name.setText(task.name if task is not None else "")
        tone = FeedbackTone.NEUTRAL
        if task is not None:
            tone = {
                TaskStatus.PENDING: FeedbackTone.NEUTRAL,
                TaskStatus.QUEUED: FeedbackTone.NEUTRAL,
                TaskStatus.RUNNING: FeedbackTone.INFO,
                TaskStatus.CANCELLING: FeedbackTone.WARNING,
                TaskStatus.COMPLETED: FeedbackTone.SUCCESS,
                TaskStatus.FAILED: FeedbackTone.ERROR,
                TaskStatus.CANCELLED: FeedbackTone.NEUTRAL,
            }[task.status]
        self._status_label.set_feedback(task_status_message(task) if task else "", tone)
        self._update_selected_progress(task)
        self._update_selected_detail(task)
        runtime = finished_runtime(task) if task else ""
        self._runtime_label.setText(runtime)
        self._runtime_label.setVisible(bool(runtime))
        error = (task.error or "") if task else ""
        self._error_label.set_feedback(error, FeedbackTone.ERROR)
        self._error_label.setVisible(bool(error))
        notice = "Waiting for the background worker to finish cleanup." if task and task.is_finished and not removable else ""
        self._worker_notice.set_feedback(notice, FeedbackTone.INFO)
        self._worker_notice.setVisible(bool(notice))

    def _batch_member_ids(self, batch: TaskBatch) -> tuple[str, ...]:
        return tuple(task_id for task_id in batch.task_ids if self._task_manager.get(task_id) is not None)

    def _can_remove_batch(self, batch: TaskBatch, summary: BatchSummary) -> bool:
        members = self._batch_member_ids(batch)
        return summary.is_finished and bool(members) and all(
            self._task_manager.can_remove(task_id) for task_id in members
        )

    def _update_batch_controls(self, batch: TaskBatch, summary: BatchSummary) -> None:
        self._selected_section.show()
        self._selected_name.setText(batch.name)
        if summary.is_finished and summary.failed:
            tone = FeedbackTone.ERROR
        elif summary.cancelling:
            tone = FeedbackTone.WARNING
        elif summary.is_finished and not summary.cancelled:
            tone = FeedbackTone.SUCCESS
        elif not summary.is_finished:
            tone = FeedbackTone.INFO
        else:
            tone = FeedbackTone.NEUTRAL
        self._status_label.set_feedback(format_batch_status(summary), tone)
        self._progress_label.setText(format_batch_progress(summary))
        self._progress_label.setToolTip("Counts cover the entire batch, including removed records and jobs hidden by the filter.")
        self._progress_label.show()
        self._selected_progress.setAccessibleName("Finished jobs in selected batch")
        self._selected_progress.setRange(0, summary.total)
        self._selected_progress.setValue(summary.finished)
        self._selected_progress.show()
        detail = format_batch_detail(summary)
        retained = len(self._batch_member_ids(batch))
        if retained != summary.total:
            detail += f" · {retained} of {summary.total} records retained"
        self._detail_label.setText(detail)
        self._detail_label.show()
        self._runtime_label.hide()
        self._error_label.hide()

        removable = self._can_remove_batch(batch, summary)
        notice = "Waiting for background workers to finish cleanup." if summary.is_finished and not removable else ""
        self._worker_notice.set_feedback(notice, FeedbackTone.INFO)
        self._worker_notice.setVisible(bool(notice))
        self._cancel_button.setText("Cancel batch")
        self._cancel_button.setToolTip("Cancel every queued and running job in this batch, including jobs hidden by the filter.")
        self._cancel_button.setVisible(not summary.is_finished)
        self._cancel_button.setEnabled(bool(summary.queued or summary.running))
        self._remove_button.setText("Remove batch records")
        self._remove_button.setToolTip("Remove all finished records in this batch, including those hidden by the filter. Output files are kept.")
        self._remove_button.setVisible(summary.is_finished)
        self._remove_button.setEnabled(removable)

    def _update_selected_progress(self, task: Task | None) -> None:
        active = task is not None and task.status in (TaskStatus.RUNNING, TaskStatus.CANCELLING)
        self._selected_progress.setVisible(active)
        self._progress_label.setVisible(active)
        if not active:
            self._progress_label.clear()
            self._selected_progress.setRange(0, 1000)
            self._selected_progress.setValue(0)
        elif task.progress is None:
            self._progress_label.setText("Progress not reported yet.")
            self._selected_progress.setRange(0, 0)
        else:
            self._progress_label.setText(f"{format_task_progress(task)} complete")
            self._selected_progress.setRange(0, 1000)
            self._selected_progress.setValue(round(task.progress * 10))

    def _update_selected_detail(self, task: Task | None) -> None:
        detail = self._details.get(task.id, "") if task and task.status is TaskStatus.RUNNING else ""
        self._detail_label.setText(detail)
        self._detail_label.setVisible(bool(detail))

    def cancel_selected(self) -> None:
        if self._disposed:
            return
        batch = self.selected_batch
        if batch is not None:
            summary = self._task_manager.batch_summary(batch.id)
            if summary is not None and (summary.queued or summary.running):
                self._task_manager.cancel_batch(batch.id)
        else:
            task = self.selected_task
            if task is None or not can_cancel_task(task):
                return
            self._task_manager.request_cancellation(task.id)
        self._update_controls()

    def remove_selected(self) -> None:
        if self._disposed:
            return
        batch = self.selected_batch
        if batch is not None:
            summary = self._task_manager.batch_summary(batch.id)
            if summary is None or not self._can_remove_batch(batch, summary):
                return
            for task_id in self._batch_member_ids(batch):
                if self._task_manager.can_remove(task_id):
                    self._task_manager.remove(task_id)
        else:
            task = self.selected_task
            if task is not None and self._task_manager.can_remove(task.id):
                self._task_manager.remove(task.id)

    def clear_finished(self) -> None:
        if self._disposed:
            return
        for task in self._task_manager.get_all():
            if self._task_manager.can_remove(task.id):
                self._task_manager.remove(task.id)

    def dispose(self) -> None:
        """Release external event subscriptions."""
        if self._disposed:
            return
        self._disposed = True
        for subscription in self._subscriptions:
            subscription.cancel()
        self._details.clear()
        self._selected_progress.hide()
        self._filter.setEnabled(False)
        self._cancel_button.setEnabled(False)
        self._remove_button.setEnabled(False)
        self._clear_button.setEnabled(False)

    def _on_task_progress(self, event: TaskProgressChanged) -> None:
        if self._disposed:
            return
        task = self._task_manager.get(event.task_id)
        if task is None:
            return
        item = self._items.get(task.id)
        if item is None:
            self._upsert_task(task)
            if task.batch_id is not None:
                self._update_batch_item(task.batch_id)
            self._apply_filter()
            self._update_controls()
            return
        item.setText(2, format_task_progress(task))
        if self.selected_task is task:
            self._update_selected_progress(task)

    def _on_task_detail(self, event: TaskDetailChanged) -> None:
        if self._disposed:
            return
        task = self._task_manager.get(event.task_id)
        if task is None or task.is_finished:
            return
        if event.detail:
            self._details[task.id] = event.detail
        else:
            self._details.pop(task.id, None)
        if self.selected_task is task:
            self._update_selected_detail(task)
