"""Qt background task execution and lifecycle management."""

from collections.abc import Callable
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, QThreadPool, Qt, Slot, QThread, QTimer

from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import (
    SchedulingPreferencesChanged,
    TaskDetailChanged,
    TaskFinished,
    TaskProgressChanged,
    TaskStarted,
    TaskStateChanged,
    TaskRegistered,
    TaskRemoved,
    TaskWorkerReleased,
)
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.shared.tasks.scheduling import TaskAdmission, TaskCategory
from xenon.infrastructure.tasks.qt_worker import TaskWorker


class TaskManager(QObject):
    """Tracks and executes application tasks."""

    def __init__(
        self,
        event_bus: EventBus,
        max_thread_count: int | None = None,
        *,
        preferences: SchedulingPreferences = SchedulingPreferences(),
    ) -> None:
        super().__init__()

        self._event_bus = event_bus
        self._tasks: dict[str, Task] = {}
        self._workers: dict[str, TaskWorker] = {}
        self._cancellation_events: dict[str, Event] = {}

        self._admission = TaskAdmission(preferences, max_thread_count)
        self._queued: dict[str, tuple[TaskWorker, TaskCategory]] = {}
        self._closing = False
        self._draining = False
        self._thread_pool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(self._admission.thread_limit)
        self._retry_admission = QTimer(self)
        self._retry_admission.setSingleShot(True)
        self._retry_admission.setInterval(10)
        self._retry_admission.timeout.connect(self._drain_queue)
        self._preferences_subscription = event_bus.subscribe(
            SchedulingPreferencesChanged, self._on_preferences_changed
        )

    def register(self, task: Task) -> None:
        self._assert_thread()
        if task.id in self._tasks:
            raise ValueError(f"Task already registered: {task.id}")

        self._tasks[task.id] = task
        self._event_bus.publish(
            TaskRegistered(task_id=task.id)
        )

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def get_all(self) -> tuple[Task, ...]:
        return tuple(self._tasks.values())

    def remove(self, task_id: str) -> Task | None:
        self._assert_thread()
        task = self._tasks.get(task_id)

        if task is None:
            return None

        if not task.is_finished:
            raise RuntimeError("Cannot remove an unfinished task.")

        if task_id in self._workers:
            raise RuntimeError("Cannot remove a task while its worker is active.")

        removed = self._tasks.pop(task_id)

        self._event_bus.publish(
            TaskRemoved(task_id=task_id)
        )

        return removed

    def submit(
        self,
        name: str,
        function: Callable[..., Any],
        *args: Any,
        category: TaskCategory = TaskCategory.GENERAL,
        **kwargs: Any,
    ) -> Task:
        self._assert_thread()
        if self._closing:
            raise RuntimeError("Cannot submit work during task manager shutdown.")
        if not isinstance(category, TaskCategory):
            raise ValueError("Invalid task category.")
        task = Task(name=name)
        task.queue()
        cancellation_event = Event()

        worker = TaskWorker(
            task_id=task.id,
            function=function,
            args=args,
            kwargs=kwargs,
            cancellation_event=cancellation_event,
        )

        worker.signals.progress.connect(
            self._on_worker_progress,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.detail.connect(
            self._on_worker_detail,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.completed.connect(
            self._on_worker_completed,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.failed.connect(
            self._on_worker_failed,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.cancelled.connect(
            self._on_worker_cancelled,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.signals.finished.connect(
            self._on_worker_finished,
            Qt.ConnectionType.QueuedConnection,
        )

        # Populate ownership before publishing registration; subscribers may
        # cancel a queued task synchronously.
        self._queued[task.id] = (worker, category)
        self._cancellation_events[task.id] = cancellation_event
        self.register(task)
        self._drain_queue()
        return task

    def set_preferences(self, preferences: SchedulingPreferences) -> None:
        self._assert_thread()
        self._admission.set_preferences(preferences)
        self._thread_pool.setMaxThreadCount(self._admission.thread_limit)
        self._drain_queue()

    def _on_preferences_changed(self, event: SchedulingPreferencesChanged) -> None:
        self.set_preferences(event.preferences)

    def _drain_queue(self) -> None:
        self._assert_thread()
        if self._closing or self._draining:
            return
        self._draining = True
        self._retry_admission.stop()
        try:
            # Scan in insertion order; bypass jobs blocked by a different
            # resource so that probes and independent work can progress.
            while self._queued and not self._closing:
                candidate = next(
                    ((task_id, worker, category)
                     for task_id, (worker, category) in self._queued.items()
                     if self._admission.can_admit(category)),
                    None,
                )
                if candidate is None:
                    break
                task_id, worker, category = candidate
                # Unlike start(), tryStart() never silently queues inside Qt.
                # A released worker can still be returning from run(); retry
                # admission on the owner thread if the pool is not ready yet.
                if not self._thread_pool.tryStart(worker):
                    self._retry_admission.start()
                    break
                self._queued.pop(task_id)
                self._admission.admit(task_id, category)
                self._workers[task_id] = worker
                self.start(task_id)
        finally:
            self._draining = False

    def start(self, task_id: str) -> None:
        self._assert_thread()
        task = self._get_required(task_id)
        previous_status = task.status
        if task_id in self._queued:
            raise RuntimeError("Queued tasks must be admitted by the scheduler.")

        task.start()

        self._publish_state_change(task, previous_status)
        self._event_bus.publish(TaskStarted(task_id=task.id))

    def set_progress(self, task_id: str, percentage: float) -> None:
        self._assert_thread()
        task = self._get_required(task_id)
        task.set_progress(percentage)

        self._event_bus.publish(
            TaskProgressChanged(
                task_id=task.id,
                progress=percentage,
            )
        )

    def complete(self, task_id: str) -> None:
        self._assert_thread()
        self._finish(task_id, TaskStatus.COMPLETED)

    def fail(self, task_id: str, error: str) -> None:
        self._assert_thread()
        task = self._get_required(task_id)
        previous_status = task.status

        task.fail(error)

        self._publish_state_change(task, previous_status)
        self._publish_finished(task)

    def request_cancellation(self, task_id: str) -> None:
        self._assert_thread()
        task = self._get_required(task_id)
        previous_status = task.status

        task.request_cancellation()

        cancellation_event = self._cancellation_events.get(task_id)

        if cancellation_event is not None:
            cancellation_event.set()

        if previous_status is TaskStatus.QUEUED:
            self._queued.pop(task_id, None)
            self._cancellation_events.pop(task_id, None)

        self._publish_state_change(task, previous_status)

        if task.is_finished:
            self._publish_finished(task)
            if previous_status is TaskStatus.QUEUED:
                self._event_bus.publish(TaskWorkerReleased(task_id=task_id))
            self._drain_queue()

    def mark_cancelled(self, task_id: str) -> None:
        self._assert_thread()
        self._finish(task_id, TaskStatus.CANCELLED)

    def shutdown(self, timeout: int = -1) -> bool:
        """Request cancellation and wait for workers to finish.

        Args:
            timeout: Maximum wait in milliseconds.
                -1 means wait indefinitely.

        Returns:
            True if all workers have finished, otherwise False.
        """
        self._assert_thread()

        self._closing = True
        self._retry_admission.stop()
        self._preferences_subscription.cancel()

        for task_id, cancellation_event in tuple(
                self._cancellation_events.items()
        ):
            task = self._tasks.get(task_id)

            if task is None or task.is_finished:
                continue

            if task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                self.request_cancellation(task_id)

            cancellation_event.set()

        return self._thread_pool.waitForDone(timeout)

    def _finish(self, task_id: str, status: TaskStatus) -> None:
        task = self._get_required(task_id)
        previous_status = task.status

        if status == TaskStatus.COMPLETED:
            task.complete()
        elif status == TaskStatus.CANCELLED:
            task.mark_cancelled()
        else:
            raise ValueError(f"Unsupported finish status: {status}")

        self._publish_state_change(task, previous_status)
        self._publish_finished(task)

    def _publish_state_change(
        self,
        task: Task,
        previous_status: TaskStatus,
    ) -> None:
        self._event_bus.publish(
            TaskStateChanged(
                task_id=task.id,
                previous_status=previous_status.name,
                current_status=task.status.name,
            )
        )

    def _publish_finished(self, task: Task) -> None:
        self._event_bus.publish(
            TaskFinished(
                task_id=task.id,
                status=task.status.name,
                error=task.error,
            )
        )

    def _get_required(self, task_id: str) -> Task:
        task = self.get(task_id)

        if task is None:
            raise KeyError(f"Unknown task: {task_id}")

        return task

    def _assert_thread(self) -> None:
        if QThread.currentThread() != self.thread():
            raise RuntimeError(
                "TaskManager methods must be called from its owning thread."
            )

    def _cleanup_worker(self, task_id: str) -> None:
        worker = self._workers.pop(task_id, None)
        self._cancellation_events.pop(task_id, None)

        if worker is not None:
            self._admission.release(task_id)
            self._event_bus.publish(
                TaskWorkerReleased(task_id=task_id)
            )

    @Slot(str, float)
    def _on_worker_progress(
        self,
        task_id: str,
        percentage: float,
    ) -> None:
        task = self.get(task_id)

        if task is None or task.is_finished:
            return

        self.set_progress(task_id, percentage)

    @Slot(str, str)
    def _on_worker_detail(self, task_id: str, detail: str) -> None:
        task = self.get(task_id)
        if task is not None and not task.is_finished:
            self._event_bus.publish(TaskDetailChanged(task_id, detail))

    @Slot(str, object)
    def _on_worker_completed(
        self,
        task_id: str,
        result: Any,
    ) -> None:
        task = self.get(task_id)

        if task is None or task.is_finished:
            return

        task.result = result
        self.complete(task_id)

    @Slot(str, str)
    def _on_worker_failed(self, task_id: str, error: str) -> None:
        task = self.get(task_id)

        if task is None or task.is_finished:
            return

        self.fail(task_id, error)

    @Slot(str)
    def _on_worker_cancelled(self, task_id: str) -> None:
        task = self.get(task_id)

        if task is None or task.is_finished:
            return

        if task.status == TaskStatus.RUNNING:
            previous_status = task.status
            task.request_cancellation()
            self._publish_state_change(task, previous_status)

        self.mark_cancelled(task_id)

    @Slot(str)
    def _on_worker_finished(self, task_id: str) -> None:
        self._cleanup_worker(task_id)
        self._drain_queue()

    def can_remove(self, task_id: str) -> bool:
        """Return whether a task can safely be removed."""

        task = self.get(task_id)

        return (
                task is not None
                and task.is_finished
                and task_id not in self._workers
        )