"""Tests for the background tasks page."""

from threading import Event

import pytest
from PySide6.QtCore import Qt

from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskBatchRegistered, TaskDetailChanged, TaskWorkerReleased
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.shared.tasks.batches import TaskSubmission
from xenon.shared.tasks.scheduling import TaskCategory
from tests.infrastructure.tasks.test_task_scheduler import gated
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

def submit_batch(manager, *operations, name="Convert files"):
    return manager.submit_batch(name, tuple(
        TaskSubmission(label, action, category=TaskCategory.CONVERSION)
        for label, action in operations
    ))


def select_batch(page, batch):
    page._tree.setCurrentItem(page._batch_items[batch.id])


def test_batch_groups_members_and_preserves_individual_progress(tasks_page, monkeypatch):
    page, manager = tasks_page
    standalone = create_task(manager, "Standalone")
    run, entered, release = gated()
    batch = submit_batch(manager, ("first.mp4", run), ("second.mp4", lambda context: None))
    first, second = (manager.get(task_id) for task_id in batch.task_ids)
    try:
        assert entered.wait(2)
        group = page._batch_items[batch.id]
        first_item, second_item = (page._items[task_id] for task_id in batch.task_ids)
        assert page._tree.topLevelItemCount() == 2
        assert page._tree.topLevelItem(0) is group
        assert page._items[standalone.id].parent() is None
        assert group.childCount() == 2
        assert (group.child(0), group.child(1)) == (first_item, second_item)
        assert group.isExpanded()
        assert group.text(1) == "Running"
        assert group.text(2) == "0 / 2 finished"
        assert second_item.text(1) == "Queued"
        assert page._summary.text() == "3 active · 0 finished"
        select_batch(page, batch)
        assert page.selected_batch is batch
        assert page.selected_task is None
        assert page._cancel_button.text() == "Cancel batch"
        assert page._detail_label.text() == "1 queued · 1 running"
        assert page._selected_progress.maximum() == 2
        assert page._selected_progress.value() == 0
        with monkeypatch.context() as patch:
            # The event bus logs subscriber exceptions, so track calls explicitly.
            calls = []
            patch.setattr(manager, "batch_summary", lambda *args: calls.append("summary"))
            patch.setattr(page, "_update_controls", lambda: calls.append("controls"))
            manager.set_progress(first.id, 50)
            assert calls == []
        assert first_item.text(2) == "50%"
        assert group.text(2) == "0 / 2 finished"
        assert page._selected_progress.value() == 0
        select_task(page, first)
        assert page.selected_task is first
        assert page.selected_batch is None
        assert page._cancel_button.text() == "Cancel task"
        assert page._selected_progress.maximum() == 1000
        assert page._selected_progress.value() == 500
        group.setExpanded(False)
        assert page.selected_task is None
        # Selection/expansion is not rebuilt by state progress or a refresh.
        select_batch(page, batch)
        page.refresh()
        assert page.selected_batch is batch
        assert not group.isExpanded()
        assert page._batch_items[batch.id] is group
        assert page._items[first.id] is first_item
        group.setExpanded(True)
        select_task(page, second)
        assert page.selected_task is second
    finally:
        manager.cancel_batch(batch.id)
        release.set()


def test_cancel_member_then_entire_batch(tasks_page, qtbot):
    page, manager = tasks_page
    standalone = create_task(manager, "Other task")
    run, entered, release = gated()
    called = Event()
    batch = submit_batch(manager, ("running", run), ("queued one", lambda context: called.set()),
                         ("queued two", lambda context: called.set()))
    first, second, third = (manager.get(task_id) for task_id in batch.task_ids)
    try:
        assert entered.wait(2)
        select_task(page, second)
        page._cancel_button.click()
        assert second.status is TaskStatus.CANCELLED
        assert third.status is TaskStatus.QUEUED
        assert first.status is TaskStatus.RUNNING
        select_batch(page, batch)
        assert page._selected_progress.value() == 1
        assert page._cancel_button.isEnabled()
        page._cancel_button.click()
        assert third.status is TaskStatus.CANCELLED
        assert not page._cancel_button.isEnabled()
        qtbot.waitUntil(lambda: manager.can_remove(first.id), timeout=5000)
        assert not called.is_set()
        assert first.status is TaskStatus.CANCELLED
        assert standalone.status is TaskStatus.RUNNING
        assert page._batch_items[batch.id].text(1) == "Cancelled"
        assert page._selected_progress.value() == page._selected_progress.maximum() == 3
        assert page._remove_button.text() == "Remove batch records"
        assert page._remove_button.isEnabled()
    finally:
        release.set()


def test_batch_filters_and_removed_outcomes(tasks_page, qtbot):
    page, manager = tasks_page
    run, entered, release = gated()

    def fail(context):
        raise RuntimeError("example failure")

    batch = submit_batch(manager, ("failed", fail), ("completed", lambda context: None), ("active", run))
    failed, completed, active = (manager.get(task_id) for task_id in batch.task_ids)
    try:
        qtbot.waitUntil(lambda: entered.is_set() and manager.can_remove(completed.id), timeout=5000)
        group = page._batch_items[batch.id]
        assert group.text(2) == "2 / 3 finished"
        page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FAILED))
        assert not group.isHidden()
        assert not page._items[failed.id].isHidden()
        assert page._items[completed.id].isHidden()
        assert page._items[active.id].isHidden()
        select_batch(page, batch)
        assert page._cancel_button.isEnabled()
        assert page._detail_label.text() == "1 running · 1 completed · 1 failed"
        assert page._selected_progress.maximum() == 3
        assert page._selected_progress.value() == 2
        select_task(page, failed)
        assert page._error_label.text() == "example failure"
        page._filter.setCurrentIndex(page._filter.findData(TaskFilter.ACTIVE))
        assert page.selected_task is None
        assert not group.isHidden()
        assert not page._items[active.id].isHidden()
        assert page._items[failed.id].isHidden()
        page.clear_finished()
        assert manager.get(failed.id) is None
        assert manager.get(completed.id) is None
        assert group.childCount() == 1
        assert group.text(2) == "2 / 3 finished"
        assert page._summary.text() == "1 active · 0 finished"
        select_batch(page, batch)
        assert "1 of 3 records retained" in page._detail_label.text()
        page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FAILED))
        assert group.isHidden()
        assert page.selected_batch is None
        assert page._empty_state.text() == "No failed tasks."
        page._filter.setCurrentIndex(page._filter.findData(TaskFilter.ALL))
        select_batch(page, batch)
        release.set()
        qtbot.waitUntil(lambda: manager.can_remove(active.id), timeout=5000)
        assert group.text(1) == "Finished with errors"
        assert group.text(2) == "3 / 3 finished"
        assert page._selected_progress.value() == 3
        assert "2 completed · 1 failed" in page._detail_label.text()
        page.remove_selected()
        assert batch.id not in page._batch_items
        assert manager.get_batch(batch.id) is None
        assert page._tree.topLevelItemCount() == 0
        assert page._selected_section.isHidden()
    finally:
        release.set()


def test_remove_finished_batch_waits_for_all_workers_and_includes_hidden_records(
    tasks_page, qtbot, monkeypatch
):
    page, manager = tasks_page
    standalone = create_task(manager, "Other task")
    manager.complete(standalone.id)
    def fail(context):
        raise RuntimeError("failed")
    batch = submit_batch(manager, ("successful", lambda context: None), ("failed", fail))
    qtbot.waitUntil(lambda: all(manager.can_remove(task_id) for task_id in batch.task_ids), timeout=5000)
    first, second = batch.task_ids
    page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FAILED))
    select_batch(page, batch)
    assert page._items[first].isHidden()
    assert not page._items[second].isHidden()
    assert page._remove_button.isEnabled()
    can_remove = manager.can_remove
    monkeypatch.setattr(manager, "can_remove", lambda task_id: task_id != first and can_remove(task_id))
    manager._event_bus.publish(TaskWorkerReleased(second))
    assert not page._remove_button.isEnabled()
    assert not page._worker_notice.isHidden()
    page.remove_selected()
    assert all(manager.get(task_id) for task_id in batch.task_ids)
    monkeypatch.setattr(manager, "can_remove", can_remove)
    manager._event_bus.publish(TaskWorkerReleased(first))
    assert page._remove_button.isEnabled()
    page._remove_button.click()
    assert manager.get_batch(batch.id) is None
    assert batch.id not in page._batch_items
    assert all(manager.get(task_id) is None for task_id in batch.task_ids)
    assert manager.get(standalone.id) is standalone


def test_existing_batches_and_cancel_at_registration(qt_app):
    bus = EventBus()
    manager = TaskManager(bus)
    called = Event()
    # Simulate registration observers cancelling before any worker is admitted.
    subscription = bus.subscribe(TaskBatchRegistered, lambda event: manager.cancel_batch(event.batch_id))
    batch = submit_batch(manager, ("never", lambda context: called.set()), ("never", lambda context: called.set()))
    page = TasksPage(bus, manager)
    try:
        assert page._tree.topLevelItemCount() == 1
        assert page._batch_items[batch.id].text(2) == "2 / 2 finished"
        assert page._batch_items[batch.id].childCount() == 2
        later = submit_batch(manager, ("never", lambda context: called.set()), name=batch.name)
        assert page._tree.topLevelItemCount() == 2
        assert page._batch_items[later.id].text(1) == "Cancelled"
        assert page._batch_items[later.id].text(2) == "1 / 1 finished"
        select_batch(page, batch)
        assert page._remove_button.isEnabled()
        page.remove_selected()
        assert manager.get_batch(later.id) is later
        assert page._tree.topLevelItemCount() == 1
        assert not called.is_set()
    finally:
        subscription.cancel()
        page.dispose()
        page.close()
        page.deleteLater()
        assert manager.shutdown()

def test_batch_cancellation_applies_to_jobs_hidden_by_filter(tasks_page, qtbot):
    page, manager = tasks_page
    run, entered, release = gated()
    called = Event()

    def fail(context):
        raise RuntimeError("failed")

    batch = submit_batch(manager, ("failed", fail), ("still running", run),
                         ("still queued", lambda context: called.set()))
    failed, active, queued = (manager.get(task_id) for task_id in batch.task_ids)
    try:
        qtbot.waitUntil(lambda: entered.is_set(), timeout=5000)
        assert failed.status is TaskStatus.FAILED
        page._filter.setCurrentIndex(page._filter.findData(TaskFilter.FAILED))
        select_batch(page, batch)
        assert page._items[active.id].isHidden()
        assert page._items[queued.id].isHidden()
        assert page._cancel_button.isEnabled()
        page._cancel_button.click()
        qtbot.waitUntil(lambda: manager.can_remove(active.id), timeout=5000)
        assert active.status is queued.status is TaskStatus.CANCELLED
        assert not called.is_set()
        assert page.selected_batch is batch
        assert page._selected_progress.value() == 3
        assert page._batch_items[batch.id].text(1) == "Finished with errors"
    finally:
        release.set()


def test_out_of_order_registration_observer_preserves_batch_order(qt_app):
    bus = EventBus()
    manager = TaskManager(bus)
    called = Event()
    def cancel_in_reverse(event):
        batch = manager.get_batch(event.batch_id)
        for task_id in reversed(batch.task_ids):
            manager.request_cancellation(task_id)
    subscription = bus.subscribe(TaskBatchRegistered, cancel_in_reverse)
    page = TasksPage(bus, manager)
    try:
        batch = submit_batch(manager, *((str(i), lambda context: called.set()) for i in range(4)))
        group = page._batch_items[batch.id]
        assert tuple(group.child(i).data(0, page.TASK_ID_ROLE) for i in range(4)) == batch.task_ids
        assert group.text(1) == "Cancelled"
        assert not called.is_set()
    finally:
        subscription.cancel()
        page.dispose()
        page.close()
        page.deleteLater()
        assert manager.shutdown()
