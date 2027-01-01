"""Tests for the background tasks page."""

import pytest
from PySide6.QtCore import Qt

from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskDetailChanged, TaskWorkerReleased
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.features.tasks.presentation.page import TasksPage
from xenon.features.tasks.presentation.formatting import TaskFilter


@pytest.fixture
def tasks_page(qt_app):
    event_bus = EventBus()
    manager = TaskManager(event_bus)

    page = TasksPage(
        event_bus=event_bus,
        task_manager=manager,
    )

    yield page, manager

    page.dispose()
    page.close()
    page.deleteLater()

    manager.shutdown()


def create_task(manager, name="example"):
    task = Task(name=name)

    manager.register(task)
    manager.start(task.id)

    return task


def select_task(page, task):
    page._tree.setCurrentItem(
        page._items[task.id]
    )


def test_initial_state(tasks_page):
    page, _ = tasks_page

    assert page._tree.topLevelItemCount() == 0

    assert page._summary.text() == (
        "0 active · 0 finished"
    )

    assert not page._cancel_button.isEnabled()
    assert not page._remove_button.isEnabled()
    assert not page._clear_button.isEnabled()
    assert page._tree.isHidden()
    assert not page._empty_state.isHidden()
    assert page._selected_section.isHidden()


def test_started_task_appears(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    assert page._tree.topLevelItemCount() == 1
    assert not page._tree.isHidden()
    assert page._empty_state.isHidden()

    item = page._items[task.id]

    assert item.text(0) == "example"
    assert item.text(1) == "Running"

    assert page._summary.text() == (
        "1 active · 0 finished"
    )


def test_progress_updates(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.set_progress(task.id, 65)

    assert page._items[task.id].text(2) == "65%"


def test_completion_updates(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.complete(task.id)

    item = page._items[task.id]

    assert item.text(1) == "Completed"
    assert item.text(2) == "100%"

    assert page._summary.text() == (
        "0 active · 1 finished"
    )


def test_failure_updates(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.fail(task.id, "operation failed")

    assert page._items[task.id].text(1) == "Failed"


def test_selected_failure_displays_error(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.fail(task.id, "operation failed")

    select_task(page, task)

    assert page._error_label.text() == (
        "operation failed"
    )

    assert not page._error_label.isHidden()


def test_running_task_controls(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    select_task(page, task)

    assert page._cancel_button.isEnabled()
    assert not page._remove_button.isEnabled()


def test_completed_task_controls(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.complete(task.id)

    select_task(page, task)

    assert not page._cancel_button.isEnabled()
    assert page._remove_button.isEnabled()
    assert page._clear_button.isEnabled()


def test_cancel_selected(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    select_task(page, task)

    page.cancel_selected()

    assert task.status == TaskStatus.CANCELLING
    assert not page._cancel_button.isEnabled()


def test_remove_selected(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.complete(task.id)

    select_task(page, task)

    page.remove_selected()

    assert manager.get(task.id) is None
    assert task.id not in page._items

    assert page._tree.topLevelItemCount() == 0


def test_clear_finished(tasks_page):
    page, manager = tasks_page

    running = create_task(manager, "running")
    completed = create_task(manager, "completed")
    failed = create_task(manager, "failed")

    manager.complete(completed.id)
    manager.fail(failed.id, "error")

    page.clear_finished()

    assert manager.get(running.id) is running
    assert manager.get(completed.id) is None
    assert manager.get(failed.id) is None

    assert page._tree.topLevelItemCount() == 1


def test_progress_preserves_item(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    original = page._items[task.id]

    manager.set_progress(task.id, 50)

    assert page._items[task.id] is original


def test_progress_preserves_selection(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    select_task(page, task)

    manager.set_progress(task.id, 50)

    assert page.selected_task is task


def test_refresh_removes_stale_items(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.complete(task.id)
    manager.remove(task.id)

    page.refresh()

    assert task.id not in page._items


def test_existing_tasks_are_loaded(qt_app):
    event_bus = EventBus()
    manager = TaskManager(event_bus)

    task = create_task(manager)

    page = TasksPage(
        event_bus=event_bus,
        task_manager=manager,
    )

    try:
        assert task.id in page._items
        assert page._tree.topLevelItemCount() == 1

    finally:
        page.dispose()
        page.close()
        page.deleteLater()
        manager.shutdown()


def test_dispose(tasks_page):
    page, _ = tasks_page

    page.dispose()

    assert all(
        not subscription.active
        for subscription in page._subscriptions
    )


def test_registered_pending_task_appears(tasks_page):
    page, manager = tasks_page

    task = Task(name="pending example")
    manager.register(task)

    assert task.id in page._items

    assert page._items[task.id].text(1) == (
        "Pending"
    )

    assert page._summary.text() == (
        "1 active · 0 finished"
    )


def test_external_removal_updates_page(tasks_page):
    page, manager = tasks_page

    task = create_task(manager)

    manager.complete(task.id)
    manager.remove(task.id)

    assert task.id not in page._items

    assert page._tree.topLevelItemCount() == 0

    assert page._summary.text() == (
        "0 active · 0 finished"
    )


def test_progress_does_not_recalculate_controls(
    tasks_page,
    monkeypatch,
):
    page, manager = tasks_page

    task = create_task(manager)

    calls = []

    monkeypatch.setattr(
        page,
        "_update_controls",
        lambda: calls.append(True),
    )

    manager.set_progress(task.id, 50)

    assert calls == []
    assert page._items[task.id].text(2) == "50%"


def test_task_filters_preserve_rows_and_clear_hidden_selection(tasks_page):
    page, manager = tasks_page
    running = create_task(manager, "running")
    completed = create_task(manager, "completed")
    failed = create_task(manager, "failed")
    manager.complete(completed.id)
    manager.fail(failed.id, "failed")
    completed_item = page._items[completed.id]
    select_task(page, completed)
    page._filter.setCurrentIndex(page._filter.findData(TaskFilter.ACTIVE))
    assert page._items[completed.id] is completed_item
    assert completed_item.isHidden()
    assert page._items[failed.id].isHidden()
    assert not page._items[running.id].isHidden()
    assert page.selected_task is None
    assert page._selected_section.isHidden()
    page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FAILED))
    assert not page._items[failed.id].isHidden()
    assert page._items[running.id].isHidden()
    assert page._failure_summary.text() == "1 failed"
    select_task(page, failed)
    page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FINISHED))
    assert page.selected_task is failed
    assert not completed_item.isHidden()
    assert page._summary.text() == "1 active · 2 finished"


def test_status_transition_respects_active_filter(tasks_page):
    page, manager = tasks_page
    task = create_task(manager)
    page._filter.setCurrentIndex(page._filter.findData(TaskFilter.ACTIVE))
    select_task(page, task)
    manager.complete(task.id)
    assert page._items[task.id].isHidden()
    assert page._empty_state.text() == "No active tasks."
    assert not page._empty_state.isHidden()
    assert page.selected_task is None
    assert page._clear_button.isEnabled()
    page.clear_finished()
    assert manager.get(task.id) is None


def test_selected_progress_and_detail_updates(tasks_page):
    page, manager = tasks_page
    task = create_task(manager)
    other = create_task(manager, "other")
    select_task(page, task)
    assert page._selected_progress.minimum() == page._selected_progress.maximum() == 0
    assert page._progress_label.text() == "Progress not reported yet."
    manager.set_progress(task.id, 42.5)
    assert page._selected_progress.value() == 425
    assert page._progress_label.text() == "42.5% complete"
    manager._event_bus.publish(TaskDetailChanged(other.id, "Other detail"))
    assert page._detail_label.isHidden()
    manager._event_bus.publish(TaskDetailChanged(task.id, "<b>Verifying</b>"))
    assert page._detail_label.text() == "<b>Verifying</b>"
    assert page._detail_label.textFormat() == Qt.TextFormat.PlainText
    assert not page._detail_label.isHidden()
    manager.set_progress(other.id, 100)
    assert page._selected_progress.value() == 425
    select_task(page, other)
    assert page._detail_label.text() == "Other detail"
    select_task(page, task)
    page.cancel_selected()
    assert page._detail_label.isHidden()
    assert "Cancellation requested" in page._status_label.text()
    manager.mark_cancelled(task.id)
    assert page._selected_progress.isHidden()
    assert page._detail_label.isHidden()
    assert task.id not in page._details


def test_removal_waits_for_worker_release(tasks_page, monkeypatch):
    page, manager = tasks_page
    task = create_task(manager)
    select_task(page, task)
    real_can_remove = manager.can_remove
    monkeypatch.setattr(manager, "can_remove", lambda task_id: False)
    manager.complete(task.id)
    assert not page._remove_button.isEnabled()
    assert not page._remove_button.isHidden()
    assert not page._clear_button.isEnabled()
    assert not page._worker_notice.isHidden()
    assert page._selected_progress.isHidden()
    page.remove_selected()
    assert manager.get(task.id) is task
    monkeypatch.setattr(manager, "can_remove", real_can_remove)
    manager._event_bus.publish(TaskWorkerReleased(task.id))
    assert page._remove_button.isEnabled()
    assert page._clear_button.isEnabled()
    assert page._worker_notice.isHidden()


def test_real_queued_task_can_be_cancelled_from_tasks_page(tasks_page):
    from threading import Event
    from xenon.shared.tasks.scheduling import TaskCategory

    page, manager = tasks_page
    entered = Event()

    def work(context):
        entered.set()
        while not context._cancellation_event.wait(0.01):
            pass
        context.raise_if_cancelled()

    active = manager.submit("First", work, category=TaskCategory.CONVERSION)
    assert entered.wait(2)
    waiting = manager.submit("Second", lambda context: None, category=TaskCategory.CONVERSION)
    assert waiting.status is TaskStatus.QUEUED
    select_task(page, waiting)
    assert page._items[waiting.id].text(1) == "Queued"
    assert page._cancel_button.isEnabled()
    page._cancel_button.click()
    assert waiting.status is TaskStatus.CANCELLED
    assert waiting.started_at is None
    manager.request_cancellation(active.id)
