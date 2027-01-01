"""Qt scheduler lifecycle regression tests with deterministic gated workers."""

from dataclasses import replace
from threading import Event

import pytest

from xenon.features.settings.application.service import SettingsService
from xenon.features.settings.persistence.store import SettingsStore
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskFinished, TaskRegistered, TaskStarted, TaskWorkerReleased
from xenon.shared.tasks.models import TaskStatus
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.shared.tasks.scheduling import TaskCategory as Category


def gated():
    entered = Event()
    release = Event()

    def run(context):
        entered.set()
        while not release.wait(0.01):
            context.raise_if_cancelled()
        context.raise_if_cancelled()
        return "done"

    return run, entered, release


@pytest.fixture
def scheduler(qt_app):
    bus = EventBus()
    manager = TaskManager(bus)
    yield manager, bus
    assert manager.shutdown(timeout=5000)
    qt_app.processEvents()


def test_queued_task_changes_state_only_after_admission(scheduler, qtbot):
    manager, bus = scheduler
    started = []
    released = []
    bus.subscribe(TaskStarted, lambda event: started.append(event.task_id))
    bus.subscribe(TaskWorkerReleased, lambda event: released.append(event.task_id))
    run, entered, release = gated()
    first = manager.submit("first", run, category=Category.CONVERSION)
    assert entered.wait(2)
    second = manager.submit("second", lambda context: "second", category=Category.CONVERSION)
    third = manager.submit("third", lambda context: "third", category=Category.CONVERSION)
    assert second.status is TaskStatus.QUEUED
    assert third.status is TaskStatus.QUEUED
    assert second.started_at is None
    assert started == [first.id]
    release.set()
    qtbot.waitUntil(lambda: manager.can_remove(third.id), timeout=5000)
    assert started == [first.id, second.id, third.id]
    assert released == started
    assert third.result == "third"


def test_cancel_queued_job_without_running_or_leaking_ownership(scheduler, qtbot):
    manager, bus = scheduler
    finished, released = [], []
    bus.subscribe(TaskFinished, lambda event: finished.append(event.task_id))
    bus.subscribe(TaskWorkerReleased, lambda event: released.append(event.task_id))
    run, entered, release = gated()
    first = manager.submit("first", run, category=Category.CONVERSION)
    assert entered.wait(2)
    called = Event()
    second = manager.submit("never", lambda context: called.set(), category=Category.CONVERSION)
    assert second.status is TaskStatus.QUEUED
    manager.request_cancellation(second.id)
    assert second.status is TaskStatus.CANCELLED
    assert second.started_at is None
    assert manager.can_remove(second.id)
    assert second.id not in manager._queued
    assert second.id not in manager._cancellation_events
    assert finished == released == [second.id]
    manager.remove(second.id)
    release.set()
    qtbot.waitUntil(lambda: manager.can_remove(first.id), timeout=5000)
    assert not called.is_set()


def test_probe_and_direct_download_bypass_blocked_processing(scheduler, qtbot):
    manager, _ = scheduler
    run, entered, release = gated()
    media = manager.submit("media", run, category=Category.MEDIA_DOWNLOAD)
    assert entered.wait(2)
    conversion = manager.submit("convert", lambda context: "convert", category=Category.CONVERSION)
    assert conversion.status is TaskStatus.QUEUED
    probe = manager.submit("probe", lambda context: "probe", category=Category.PROBE)
    direct = manager.submit("direct", lambda context: "direct", category=Category.DIRECT_DOWNLOAD)
    qtbot.waitUntil(lambda: probe.is_finished and direct.is_finished, timeout=5000)
    assert conversion.status is TaskStatus.QUEUED
    release.set()
    qtbot.waitUntil(lambda: manager.can_remove(conversion.id), timeout=5000)
    assert media.status is TaskStatus.COMPLETED


def test_live_settings_raise_and_lower_limits(scheduler, qtbot, tmp_path):
    manager, bus = scheduler
    settings = SettingsService(SettingsStore(tmp_path / "settings.json"), event_bus=bus)
    base = settings.saved
    run1, entered1, release1 = gated()
    run2, entered2, release2 = gated()
    first = manager.submit("first", run1, category=Category.CONVERSION)
    second = manager.submit("second", run2, category=Category.CONVERSION)
    assert entered1.wait(2)
    assert second.status is TaskStatus.QUEUED
    settings.save(replace(base, scheduling=SchedulingPreferences(
        max_concurrent_processing=2, max_concurrent_conversions=2,
    )))
    assert entered2.wait(2)
    assert second.status is TaskStatus.RUNNING
    settings.save(base)
    third = manager.submit("third", lambda context: "done", category=Category.CONVERSION)
    assert third.status is TaskStatus.QUEUED
    assert first.status is second.status is TaskStatus.RUNNING
    release1.set()
    qtbot.waitUntil(lambda: manager.can_remove(first.id), timeout=5000)
    assert third.status is TaskStatus.QUEUED
    release2.set()
    qtbot.waitUntil(lambda: manager.can_remove(third.id), timeout=5000)


def test_shutdown_cancels_waiting_and_running_jobs(scheduler, qtbot):
    manager, _ = scheduler
    run, entered, _ = gated()
    first = manager.submit("running", run, category=Category.CONVERSION)
    assert entered.wait(2)
    called = Event()
    second = manager.submit("waiting", lambda context: called.set(), category=Category.CONVERSION)
    assert second.status is TaskStatus.QUEUED
    assert manager.shutdown(timeout=5000)
    qtbot.waitUntil(lambda: manager.can_remove(first.id), timeout=5000)
    assert first.status is second.status is TaskStatus.CANCELLED
    assert not called.is_set()
    assert not manager._queued
    assert not manager._workers
    with pytest.raises(RuntimeError):
        manager.submit("too late", lambda context: None)


def test_registration_subscriber_can_cancel_before_admission(scheduler):
    manager, bus = scheduler
    called = Event()
    bus.subscribe(TaskRegistered, lambda event: manager.request_cancellation(event.task_id))
    task = manager.submit("cancel immediately", lambda context: called.set())
    assert task.status is TaskStatus.CANCELLED
    assert not called.is_set()
    assert manager.can_remove(task.id)


def test_pool_saturation_queues_even_across_categories(qt_app, qtbot):
    manager = TaskManager(EventBus(), max_thread_count=1)
    run, entered, release = gated()
    try:
        first = manager.submit("first", run, category=Category.PROBE)
        assert entered.wait(2)
        second = manager.submit("second", lambda context: None, category=Category.CONVERSION)
        assert second.status is TaskStatus.QUEUED
        release.set()
        qtbot.waitUntil(lambda: manager.can_remove(second.id), timeout=5000)
        assert first.status is TaskStatus.COMPLETED
    finally:
        assert manager.shutdown(timeout=5000)
        qt_app.processEvents()


def test_failed_job_releases_processing_slot(scheduler, qtbot):
    manager, _ = scheduler
    entered = Event()
    release = Event()

    def fail(context):
        entered.set()
        while not release.wait(0.01):
            context.raise_if_cancelled()
        raise RuntimeError()

    first = manager.submit("failure", fail, category=Category.CONVERSION)
    assert entered.wait(2)
    second = manager.submit("next", lambda context: "ok", category=Category.CONVERSION)
    assert second.status is TaskStatus.QUEUED
    release.set()
    qtbot.waitUntil(lambda: manager.can_remove(second.id), timeout=5000)
    assert first.status is TaskStatus.FAILED
    assert first.error == "RuntimeError"
    assert second.status is TaskStatus.COMPLETED
