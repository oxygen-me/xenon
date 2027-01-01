"""Batch registry and filesystem reservations through the Qt scheduler."""

from threading import Event

import pytest

from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import ValidationError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskBatchRegistered, TaskBatchRemoved, TaskFinished, TaskRegistered
from xenon.shared.tasks.batches import TaskSubmission, MAX_BATCH_SIZE
from xenon.shared.tasks.models import TaskStatus
from xenon.shared.tasks.scheduling import TaskCategory as Category

from tests.infrastructure.tasks.test_task_scheduler import gated


@pytest.fixture
def manager(qt_app):
    bus = EventBus()
    manager = TaskManager(bus, max_thread_count=1)
    yield manager, bus
    assert manager.shutdown(timeout=5000)
    qt_app.processEvents()


def submit(name, path=None, action=None, sources=(), allow_existing=None):
    return TaskSubmission(name, action or (lambda context: name),
                          category=Category.CONVERSION, destination=path,
                          sources=sources, allow_existing=allow_existing)


def test_batch_registers_every_member_before_admission(manager, qtbot, tmp_path):
    tasks, bus = manager
    observations = []
    registered = []
    bus.subscribe(TaskBatchRegistered, lambda event: observations.append(
        (tasks.get_batch(event.batch_id), tuple(task.status for task in tasks.get_all()))
    ))
    bus.subscribe(TaskRegistered, lambda event: registered.append(event.task_id))
    run, entered, release = gated()
    batch = tasks.submit_batch("Convert files", (
        submit("one", tmp_path / "one", run), submit("two", tmp_path / "two"),
    ))
    assert observations == [(batch, (TaskStatus.QUEUED, TaskStatus.QUEUED))]
    assert registered == list(batch.task_ids)
    assert all(tasks.get(task_id).batch_id == batch.id for task_id in batch.task_ids)
    assert entered.wait(2)
    assert tasks.batch_summary(batch.id).running == 1
    assert tasks.batch_summary(batch.id).queued == 1
    release.set()
    qtbot.waitUntil(lambda: tasks.batch_summary(batch.id).is_finished, timeout=5000)
    assert tasks.batch_summary(batch.id).completed == 2


def test_atomic_conflict_no_registration_and_no_reservation_leak(manager, qtbot, tmp_path):
    tasks, bus = manager
    observed = []
    bus.subscribe(TaskRegistered, observed.append)
    bus.subscribe(TaskBatchRegistered, observed.append)
    with pytest.raises(ValidationError):
        tasks.submit_batch("duplicate", (
            submit("other", tmp_path / "other.mp4"),
            submit("one", tmp_path / "same.mp4"),
            submit("two", tmp_path / "SAME.mp4"),
        ))
    assert tasks.get_all() == tasks.get_all_batches() == ()
    assert not observed
    batch = tasks.submit_batch("valid", (submit("other", tmp_path / "other.mp4"),))
    qtbot.waitUntil(lambda: tasks.can_remove(batch.task_ids[0]), timeout=5000)


def test_existing_reservation_rejects_entire_batch_and_cancel_releases(manager, qtbot, tmp_path):
    tasks, _ = manager
    run, entered, release = gated()
    blocker = tasks.submit("block", run)
    assert entered.wait(2)
    path = tmp_path / "output.mp4"
    existing = tasks.submit("existing", lambda context: None, destination=path,
                            category=Category.DIRECT_DOWNLOAD)
    assert existing.status is TaskStatus.QUEUED
    with pytest.raises(ValidationError):
        tasks.submit_batch("conflict", (submit("unique", tmp_path / "unique"), submit("same", path)))
    assert len(tasks.get_all()) == 2
    assert not tasks.get_all_batches()
    tasks.request_cancellation(existing.id)
    batch = tasks.submit_batch("replacement", (submit("unique", tmp_path / "unique"), submit("same", path)))
    release.set()
    qtbot.waitUntil(lambda: tasks.can_remove(batch.task_ids[-1]), timeout=5000)
    assert blocker.status is TaskStatus.COMPLETED


def test_claim_held_until_worker_release_even_on_failure(manager, qtbot, tmp_path):
    tasks, bus = manager
    output = tmp_path / "output"
    checked = []
    def fail(context):
        raise RuntimeError("failed operation")
    def try_during_finish(event):
        try:
            tasks.submit("conflict", lambda context: None, destination=output)
        except ValidationError:
            checked.append(True)
    subscription = bus.subscribe(TaskFinished, try_during_finish)
    failed = tasks.submit("failure", fail, destination=output)
    qtbot.waitUntil(lambda: tasks.can_remove(failed.id), timeout=5000)
    subscription.cancel()
    assert checked == [True]
    assert failed.status is TaskStatus.FAILED
    subsequent = tasks.submit("replacement", lambda context: "ok", destination=output)
    qtbot.waitUntil(lambda: tasks.can_remove(subsequent.id), timeout=5000)
    assert subsequent.status is TaskStatus.COMPLETED


def test_changed_destination_and_source_fail_before_operation(manager, qtbot, tmp_path):
    tasks, _ = manager
    run, entered, release = gated()
    tasks.submit("blocker", run)
    assert entered.wait(2)
    called = Event()
    output = tmp_path / "output"
    source = tmp_path / "source"
    source.write_bytes(b"original")
    batch = tasks.submit_batch("stale", (
        submit("write", output, lambda context: called.set()),
        submit("read", tmp_path / "other", lambda context: called.set(), sources=(source,)),
    ))
    output.write_bytes(b"external")
    source.write_bytes(b"changed")
    release.set()
    qtbot.waitUntil(lambda: tasks.can_remove(batch.task_ids[-1]), timeout=5000)
    assert tasks.batch_summary(batch.id).failed == 2
    assert not called.is_set()
    assert output.read_bytes() == b"external"


def test_batch_cancel_never_admits_remaining_members(manager, qtbot, tmp_path):
    tasks, _ = manager
    run, entered, _ = gated()
    called = Event()
    batch = tasks.submit_batch("cancel", (
        submit("running", tmp_path / "first", run),
        submit("waiting", tmp_path / "second", lambda context: called.set()),
        submit("waiting too", tmp_path / "third", lambda context: called.set()),
    ))
    assert entered.wait(2)
    tasks.cancel_batch(batch.id)
    tasks.cancel_batch(batch.id)
    qtbot.waitUntil(lambda: tasks.can_remove(batch.task_ids[0]), timeout=5000)
    assert tasks.batch_summary(batch.id).cancelled == 3
    assert not called.is_set()
    assert not tasks._queued
    replacement = tasks.submit("reuse", lambda context: None, destination=tmp_path / "second")
    qtbot.waitUntil(lambda: tasks.can_remove(replacement.id), timeout=5000)


def test_summary_retains_removed_outcomes_and_failure_isolated(manager, qtbot):
    tasks, bus = manager
    removed = []
    bus.subscribe(TaskBatchRemoved, lambda event: removed.append(event.batch_id))
    def fail(context):
        raise RuntimeError("one item failed")
    batch = tasks.submit_batch("mixed results", (submit("bad", action=fail), submit("good")))
    qtbot.waitUntil(lambda: tasks.can_remove(batch.task_ids[-1]), timeout=5000)
    summary = tasks.batch_summary(batch.id)
    assert (summary.total, summary.failed, summary.completed, summary.finished) == (2, 1, 1, 2)
    tasks.remove(batch.task_ids[0])
    assert tasks.batch_summary(batch.id) == summary
    tasks.remove(batch.task_ids[1])
    assert tasks.get_batch(batch.id) is None
    assert tasks.batch_summary(batch.id) is None
    assert removed == [batch.id]


def test_batch_overwrite_needs_explicit_consent(manager, tmp_path):
    tasks, _ = manager
    output = tmp_path / "existing"
    output.write_bytes(b"keep")
    with pytest.raises(ValidationError):
        tasks.submit_batch("no overwrite", (submit("no", output, allow_existing=False),))
    assert not tasks.get_all()
    assert output.read_bytes() == b"keep"


def test_batch_cancel_from_registration_callback(manager):
    tasks, bus = manager
    called = Event()
    bus.subscribe(TaskBatchRegistered, lambda event: tasks.cancel_batch(event.batch_id))
    batch = tasks.submit_batch("cancel on registration", (
        submit("one", action=lambda context: called.set()),
        submit("two", action=lambda context: called.set()),
    ))
    assert tasks.batch_summary(batch.id).cancelled == 2
    assert not called.is_set()


def test_empty_oversized_invalid_batch_refused(manager):
    tasks, _ = manager
    for submissions in ((), (object(),), (submit("one"),) * (MAX_BATCH_SIZE + 1)):
        with pytest.raises(ValueError):
            tasks.submit_batch("invalid", submissions)
    assert not tasks.get_all()
    assert not tasks.get_all_batches()
