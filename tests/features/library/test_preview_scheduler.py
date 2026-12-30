"""Bounded scheduling, stale result rejection and nonblocking closure."""

from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
import unittest

from xenon.features.library.application.preview_scheduler import PreviewScheduler
from xenon.features.library.domain.models import LibraryEntry
from xenon.features.library.domain.previews import PreviewTools, preview_key
from xenon.shared.errors import OperationCancelledError


def wait_for(predicate, *, seconds=3):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        if predicate():
            return
        sleep(0.01)
    raise AssertionError("Preview scheduler did not settle.")


def records(count):
    return tuple(LibraryEntry(Path(fr"C:\Media\file{i}.mp4"), 100, 1) for i in range(count))


class TestPreviewScheduler(unittest.TestCase):
    def test_concurrency_cancellation_and_stale_results(self):
        started = []
        cancelled = set()
        lock = Lock()
        release = Event()

        def generate(entry, key, tools, is_cancelled):
            with lock:
                started.append(entry.path)
            while not release.wait(0.01):
                if is_cancelled():
                    with lock:
                        cancelled.add(entry.path)
                    # Simulate a worker finishing during cancellation, which
                    # must not publish a result for a no-longer-visible entry.
                    return "stale"
            return key.path_key

        scheduler = PreviewScheduler(generate)
        self.addCleanup(lambda: wait_for(scheduler.shutdown))
        self.addCleanup(release.set)
        entries = records(10)
        scheduler.set_visible(entries, PreviewTools())
        scheduler.pump()
        wait_for(lambda: len(started) == 2)
        self.assertEqual(scheduler.pending, 2)
        scheduler.set_visible((entries[5],), PreviewTools())
        wait_for(lambda: len(cancelled) == 2)
        release.set()
        def current_ready():
            scheduler.pump()
            return preview_key(entries[5]) in scheduler.results
        wait_for(current_ready)
        self.assertEqual(set(scheduler.results), {preview_key(entries[5])})
        self.assertEqual(len(started), 3)
        scheduler.set_visible((), PreviewTools())
        self.assertFalse(scheduler.results)

    def test_failure_deduplication_and_retry_on_invalidation(self):
        calls = []
        def fail(entry, key, tools, is_cancelled):
            calls.append(key)
            return None
        scheduler = PreviewScheduler(fail)
        self.addCleanup(lambda: wait_for(scheduler.shutdown))
        entry, = records(1)
        def finish():
            scheduler.pump()
            return scheduler.pending == 0 and bool(calls)
        scheduler.set_visible((entry, entry), PreviewTools())
        wait_for(finish)
        self.assertEqual(len(calls), 1)
        scheduler.set_visible((), PreviewTools())
        scheduler.set_visible((entry,), PreviewTools())
        for _ in range(3):
            scheduler.pump()
        self.assertEqual(len(calls), 1)
        scheduler.set_visible((entry,), PreviewTools(Path("different-ffmpeg.exe")))
        wait_for(finish)
        self.assertEqual(len(calls), 2)
        scheduler.invalidate()
        scheduler.set_visible((entry,), PreviewTools(Path("different-ffmpeg.exe")))
        wait_for(finish)
        self.assertEqual(len(calls), 3)

    def test_shutdown_cancels_and_waits_without_blocking(self):
        entered = Event()
        cancelled = Event()
        release = Event()
        def generate(entry, key, tools, is_cancelled):
            entered.set()
            while not is_cancelled():
                sleep(0.01)
            cancelled.set()
            release.wait(2)
            raise OperationCancelledError("cancelled")
        scheduler = PreviewScheduler(generate)
        self.addCleanup(lambda: wait_for(scheduler.shutdown))
        self.addCleanup(release.set)
        scheduler.set_visible(records(1), PreviewTools())
        scheduler.pump()
        self.assertTrue(entered.wait(2))
        self.assertFalse(scheduler.shutdown())
        self.assertTrue(cancelled.wait(2))
        release.set()
        wait_for(scheduler.shutdown)
        self.assertFalse(scheduler.results)
