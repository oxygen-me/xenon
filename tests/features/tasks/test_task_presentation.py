"""Tests for task presentation helpers."""

from xenon.shared.tasks.models import Task, TaskStatus
from xenon.features.tasks.presentation.formatting import (
    can_cancel_task,
    format_task_progress,
    format_task_status,
)


def test_format_status():
    assert format_task_status(
        TaskStatus.CANCELLING
    ) == "Cancelling"


def test_pending_progress():
    task = Task(name="example")

    assert format_task_progress(task) == "—"


def test_unknown_progress():
    task = Task(name="example")
    task.start()

    assert format_task_progress(task) == "—"


def test_integer_progress():
    task = Task(name="example")
    task.start()
    task.set_progress(50)

    assert format_task_progress(task) == "50%"


def test_fractional_progress():
    task = Task(name="example")
    task.start()
    task.set_progress(42.5)

    assert format_task_progress(task) == "42.5%"


def test_completed_progress():
    task = Task(name="example")
    task.start()
    task.complete()

    assert format_task_progress(task) == "100%"


def test_running_task_can_be_cancelled():
    task = Task(name="example")
    task.start()

    assert can_cancel_task(task)


def test_pending_task_cannot_be_cancelled():
    task = Task(name="example")

    assert not can_cancel_task(task)


def test_explicit_zero_progress():
    task = Task(name="example")
    task.start()
    task.set_progress(0.0)

    assert format_task_progress(task) == "0%"

def test_queued_task_can_be_cancelled_and_has_no_progress():
    task = Task(name="waiting")
    task.queue()
    assert format_task_status(task.status) == "Queued"
    assert format_task_progress(task) == "—"
    assert can_cancel_task(task)
