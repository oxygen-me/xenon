"""Qt background task execution and lifecycle management."""

from collections import Counter
from collections.abc import Callable
from threading import Event
from typing import Any
from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Qt, Slot, QThread, QTimer

from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import (
    SchedulingPreferencesChanged,
    TaskBatchRegistered,
    TaskBatchRemoved,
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
from xenon.shared.tasks.batches import BatchSummary, MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.tasks.destinations import DestinationClaim, DestinationReservations, SourceClaim
from xenon.shared.errors import ValidationError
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
        self._batches: dict[str, TaskBatch] = {}
        self._removed_batch_members: dict[str, dict[str, TaskStatus]] = {}
        self._reservations = DestinationReservations()
        self._retiring: set[str] = set()
        self._dispatch_suspended = 0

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

        if task_id in self._workers or task_id in self._retiring:
            raise RuntimeError("Cannot remove a task while its worker is active.")

        removed = self._tasks.pop(task_id)
        removed_batch = None
        if task.batch_id is not None and task.batch_id in self._batches:
            batch = self._batches[task.batch_id]
            statuses = self._removed_batch_members[batch.id]
            statuses[task_id] = task.status
            if len(statuses) == len(batch.task_ids):
                del self._batches[batch.id]
                del self._removed_batch_members[batch.id]
                removed_batch = batch.id

        self._event_bus.publish(TaskRemoved(task_id=task_id))
        if removed_batch is not None:
            self._event_bus.publish(TaskBatchRemoved(batch_id=removed_batch))
        return removed

    def submit(
        self,
        name: str,
        function: Callable[..., Any],
        *args: Any,
        category: TaskCategory = TaskCategory.GENERAL,
        destination: Path | None = None,
        sources: tuple[Path, ...] = (),
        **kwargs: Any,
    ) -> Task:
        submission = TaskSubmission(name, function, args, kwargs, category, destination, sources)
        tasks, _ = self._submit_many((submission,))
        return tasks[0]

    def is_destination_reserved(self, claim: DestinationClaim) -> bool:
        """Read-only preview; submission still checks all reservations atomically."""
        self._assert_thread()
        return self._reservations.conflicts_with_output(claim)

    def is_source_reserved(self, claim: SourceClaim) -> bool:
        """Read-only preview of a conflicting writer; readers may coexist."""
        self._assert_thread()
        return self._reservations.conflicts_with_source(claim)

    def submit_batch(self, name: str, submissions: tuple[TaskSubmission, ...]) -> TaskBatch:
        """Reserve and register a complete batch before admitting any member."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A batch name is required.")
        if not isinstance(submissions, tuple) or not 1 <= len(submissions) <= MAX_BATCH_SIZE:
            raise ValueError(f"Expected 1–{MAX_BATCH_SIZE} batch submissions.")
        _, batch = self._submit_many(submissions, batch_name=name)
        assert batch is not None
        return batch

    def get_batch(self, batch_id: str) -> TaskBatch | None:
        return self._batches.get(batch_id)

    def get_all_batches(self) -> tuple[TaskBatch, ...]:
        return tuple(self._batches.values())

    def batch_summary(self, batch_id: str) -> BatchSummary | None:
        batch = self.get_batch(batch_id)
        if batch is None:
            return None
        removed = self._removed_batch_members[batch_id]
        counts = Counter(
            removed[task_id] if task_id in removed else self._tasks[task_id].status
            for task_id in batch.task_ids
        )
        return BatchSummary(
            queued=counts[TaskStatus.QUEUED], running=counts[TaskStatus.RUNNING],
            cancelling=counts[TaskStatus.CANCELLING], completed=counts[TaskStatus.COMPLETED],
            failed=counts[TaskStatus.FAILED], cancelled=counts[TaskStatus.CANCELLED],
        )

    def cancel_batch(self, batch_id: str) -> None:
        self._assert_thread()
        batch = self.get_batch(batch_id)
        if batch is None:
            raise KeyError(f"Unknown task batch: {batch_id}")
        # Cancelling one queued member must not admit another member of the
        # same batch between cancellations.
        self._dispatch_suspended += 1
        try:
            for task_id in batch.task_ids:
                task = self.get(task_id)
                if task is not None and task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                    self.request_cancellation(task_id)
        finally:
            self._dispatch_suspended -= 1
            self._drain_queue()

    def _submit_many(self, submissions: tuple[TaskSubmission, ...],
                     batch_name: str | None = None) -> tuple[tuple[Task, ...], TaskBatch | None]:
        self._assert_thread()
        if self._closing:
            raise RuntimeError("Cannot submit work during task manager shutdown.")
        if any(not isinstance(submission, TaskSubmission) for submission in submissions):
            raise ValueError("Invalid task submission.")
        tasks = tuple(Task(name=submission.name) for submission in submissions)
        batch = TaskBatch(batch_name, tuple(task.id for task in tasks)) if batch_name is not None else None
        claims = {}
        sources = {}
        prepared = []
        for task, submission in zip(tasks, submissions):
            task.queue()
            if batch is not None:
                task.batch_id = batch.id
            claim = DestinationClaim.capture(submission.destination) if submission.destination is not None else None
            if submission.expected_destination is not None and claim != submission.expected_destination:
                raise ValidationError("An output destination changed. Review the batch again.")
            if claim is not None:
                if submission.allow_existing is False and claim.file_signature is not None:
                    raise ValidationError(f"Output already exists: {claim.canonical}")
                claims[task.id] = claim
            source_claims = tuple(SourceClaim.capture(path) for path in submission.sources)
            if submission.expected_sources is not None and source_claims != submission.expected_sources:
                raise ValidationError("An input source changed. Inspect the file again.")
            if source_claims:
                sources[task.id] = source_claims
            cancellation_event = Event()
            worker = self._prepare_worker(task, submission, cancellation_event, claim, source_claims)
            prepared.append((task, worker, submission.category, cancellation_event))

        # All fallible preparation is complete. Reserve the entire batch
        # before mutating the registry or notifying subscribers.
        self._reservations.reserve_many(claims, sources)
        for task, worker, category, cancellation_event in prepared:
            self._tasks[task.id] = task
            self._queued[task.id] = (worker, category)
            self._cancellation_events[task.id] = cancellation_event
        if batch is not None:
            self._batches[batch.id] = batch
            self._removed_batch_members[batch.id] = {}
        self._dispatch_suspended += 1
        try:
            if batch is not None:
                self._event_bus.publish(TaskBatchRegistered(batch.id))
            for task in tasks:
                if task.id in self._tasks:
                    self._event_bus.publish(TaskRegistered(task.id))
        finally:
            self._dispatch_suspended -= 1
        self._drain_queue()
        return tasks, batch

    def _prepare_worker(self, task: Task, submission: TaskSubmission,
                        cancellation_event: Event, claim: DestinationClaim | None,
                        sources: tuple[SourceClaim, ...]) -> TaskWorker:
        def verify_files() -> None:
            for source in sources:
                source.verify()
            if claim is not None:
                claim.verify()

        worker = TaskWorker(
            task_id=task.id,
            function=submission.function,
            args=submission.args,
            kwargs=dict(submission.kwargs),
            cancellation_event=cancellation_event,
            before_execute=verify_files if claim is not None or sources else None,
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

        return worker

    def set_preferences(self, preferences: SchedulingPreferences) -> None:
        self._assert_thread()
        self._admission.set_preferences(preferences)
        self._thread_pool.setMaxThreadCount(self._admission.thread_limit)
        self._drain_queue()

    def _on_preferences_changed(self, event: SchedulingPreferencesChanged) -> None:
        self.set_preferences(event.preferences)

    def _drain_queue(self) -> None:
        self._assert_thread()
        if self._closing or self._draining or self._dispatch_suspended:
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
            self._retiring.add(task_id)

        self._publish_state_change(task, previous_status)

        if task.is_finished:
            self._publish_finished(task)
            if previous_status is TaskStatus.QUEUED:
                self._reservations.release(task_id)
                self._retiring.discard(task_id)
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
            self._reservations.release(task_id)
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
                and task_id not in self._retiring
        )