"""Headless tests for the task workspace's status summaries and filters."""

from datetime import datetime, timedelta, timezone
import unittest

from xenon.features.tasks.presentation.formatting import (
    TaskFilter, finished_runtime, task_matches_filter, task_status_message,
)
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


if __name__ == "__main__":
    unittest.main()
