"""Presentation helpers for background tasks."""

from enum import Enum, auto

from xenon.shared.tasks.batches import BatchSummary
from xenon.shared.tasks.models import Task, TaskStatus


def format_task_status(status: TaskStatus) -> str:
    return {
        TaskStatus.PENDING: "Pending",
        TaskStatus.QUEUED: "Queued",
        TaskStatus.RUNNING: "Running",
        TaskStatus.CANCELLING: "Cancelling",
        TaskStatus.COMPLETED: "Completed",
        TaskStatus.FAILED: "Failed",
        TaskStatus.CANCELLED: "Cancelled",
    }[status]


def format_task_progress(task: Task) -> str:
    if task.status == TaskStatus.COMPLETED:
        return "100%"

    if task.status in (TaskStatus.PENDING, TaskStatus.QUEUED):
        return "—"

    if task.progress is None:
        return "—"

    return f"{task.progress:.1f}".removesuffix(".0") + "%"


def can_cancel_task(task: Task) -> bool:
    return task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING)


class TaskFilter(Enum):
    ALL = auto()
    ACTIVE = auto()
    FINISHED = auto()
    FAILED = auto()


def task_matches_filter(task: Task, selection: TaskFilter) -> bool:
    return {
        TaskFilter.ALL: True,
        TaskFilter.ACTIVE: not task.is_finished,
        TaskFilter.FINISHED: task.is_finished,
        TaskFilter.FAILED: task.status is TaskStatus.FAILED,
    }[selection]


def task_status_message(task: Task) -> str:
    return {
        TaskStatus.PENDING: "Waiting to start.",
        TaskStatus.QUEUED: "Queued · waiting for an available worker.",
        TaskStatus.RUNNING: "Running.",
        TaskStatus.CANCELLING: "Cancellation requested. Waiting for the operation to stop.",
        TaskStatus.COMPLETED: "Task completed.",
        TaskStatus.FAILED: "Task failed.",
        TaskStatus.CANCELLED: "Task cancelled.",
    }[task.status]


def finished_runtime(task: Task) -> str:
    """Only report elapsed run time when both recorded timestamps exist."""
    if not task.is_finished or task.started_at is None or task.finished_at is None:
        return ""
    duration = (task.finished_at - task.started_at).total_seconds()
    if duration < 0:
        return ""
    if duration < 1:
        return "Run time: Less than 1 second"
    hours, remainder = divmod(int(duration), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        text = f"{hours}h {minutes:02d}m {seconds:02d}s"
    elif minutes:
        text = f"{minutes}m {seconds:02d}s"
    else:
        text = f"{seconds}s"
    return f"Run time: {text}"


def format_batch_status(summary: BatchSummary) -> str:
    """Describe the full batch without implying that failed jobs succeeded."""
    if summary.is_finished:
        if summary.failed:
            return "Finished with errors"
        if summary.cancelled:
            return "Cancelled" if summary.cancelled == summary.total else "Partly cancelled"
        return "Completed"
    if summary.running:
        return "Running"
    if summary.cancelling:
        return "Cancelling"
    return "Queued"


def format_batch_progress(summary: BatchSummary) -> str:
    return f"{summary.finished} / {summary.total} finished"


def format_batch_detail(summary: BatchSummary) -> str:
    return " · ".join(
        f"{count} {label}"
        for count, label in (
            (summary.queued, "queued"),
            (summary.running, "running"),
            (summary.cancelling, "cancelling"),
            (summary.completed, "completed"),
            (summary.failed, "failed"),
            (summary.cancelled, "cancelled"),
        )
        if count
    )
