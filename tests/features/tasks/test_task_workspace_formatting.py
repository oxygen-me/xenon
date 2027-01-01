"""Headless tests for the task workspace's status summaries and filters."""

from datetime import datetime, timedelta, timezone
import unittest

from xenon.features.tasks.presentation.formatting import (
    TaskFilter,
    format_batch_status, format_batch_progress, format_batch_detail,
    finished_runtime, task_matches_filter, task_status_message,
)
from xenon.shared.tasks.batches import BatchSummary
from xenon.shared.tasks.models import Task


class TaskWorkspaceFormattingTests(unittest.TestCase):
    def test_active_includes_pending_and_cancelling(self):
        task = Task(name="example")
        self.assertTrue(task_matches_filter(task, TaskFilter.ACTIVE))
        task.start()
        self.assertTrue(task_matches_filter(task, TaskFilter.ACTIVE))
        task.request_cancellation()
        self.assertTrue(task_matches_filter(task, TaskFilter.ACTIVE))
        self.assertIn("Cancellation requested", task_status_message(task))
        task.mark_cancelled()
        self.assertFalse(task_matches_filter(task, TaskFilter.ACTIVE))
        self.assertTrue(task_matches_filter(task, TaskFilter.FINISHED))
        self.assertFalse(task_matches_filter(task, TaskFilter.FAILED))

    def test_failed_filter_is_specific(self):
        task = Task(name="example")
        task.start()
        task.fail("failed")
        self.assertTrue(task_matches_filter(task, TaskFilter.ALL))
        self.assertTrue(task_matches_filter(task, TaskFilter.FINISHED))
        self.assertTrue(task_matches_filter(task, TaskFilter.FAILED))
        self.assertEqual(task_status_message(task), "Task failed.")

    def test_pending_status_and_no_runtime(self):
        task = Task(name="example")
        self.assertEqual(task_status_message(task), "Waiting to start.")
        self.assertEqual(finished_runtime(task), "")
        task.request_cancellation()
        self.assertEqual(finished_runtime(task), "")

    def test_completed_runtime_uses_recorded_timestamps(self):
        task = Task(name="example")
        task.start()
        task.complete()
        task.started_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        task.finished_at = task.started_at + timedelta(seconds=3723)
        self.assertEqual(finished_runtime(task), "Run time: 1h 02m 03s")
        task.finished_at = task.started_at + timedelta(milliseconds=200)
        self.assertEqual(finished_runtime(task), "Run time: Less than 1 second")

    def test_no_runtime_before_terminal_state(self):
        task = Task(name="example")
        task.start()
        self.assertEqual(finished_runtime(task), "")


class TestBatchFormatting(unittest.TestCase):
    def test_batch_status_and_finished_count(self):
        for summary, status in (
            (BatchSummary(3, 0, 0, 0, 0, 0), "Queued"),
            (BatchSummary(1, 1, 0, 0, 1, 0), "Running"),
            (BatchSummary(0, 0, 1, 1, 0, 1), "Cancelling"),
            (BatchSummary(0, 0, 0, 3, 0, 0), "Completed"),
            (BatchSummary(0, 0, 0, 2, 1, 0), "Finished with errors"),
            (BatchSummary(0, 0, 0, 1, 0, 2), "Partly cancelled"),
            (BatchSummary(0, 0, 0, 0, 0, 3), "Cancelled"),
        ):
            with self.subTest(summary=summary):
                self.assertEqual(format_batch_status(summary), status)
                self.assertEqual(format_batch_progress(summary), f"{summary.finished} / 3 finished")

    def test_detail_omits_zero_counts(self):
        summary = BatchSummary(2, 1, 0, 0, 1, 0)
        self.assertEqual(format_batch_detail(summary), "2 queued · 1 running · 1 failed")


if __name__ == "__main__":
    unittest.main()
