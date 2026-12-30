"""Task context contracts do not require a Qt runtime."""

from threading import Event
import unittest
from unittest.mock import Mock

from xenon.shared.errors import OperationCancelledError
from xenon.shared.tasks.context import TaskContext


class TestTaskContext(unittest.TestCase):
    def test_progress_accepts_boundaries_and_preserves_value(self):
        progress = []
        context = TaskContext(Event(), progress.append)

        for value in (0.0, 42.5, 100.0):
            context.report_progress(value)

        self.assertEqual(progress, [0.0, 42.5, 100.0])

    def test_invalid_progress_is_not_forwarded(self):
        progress = Mock()
        context = TaskContext(Event(), progress)

        for value in (-1.0, 101.0, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    context.report_progress(value)

        progress.assert_not_called()

    def test_detail_is_forwarded(self):
        detail = []
        context = TaskContext(Event(), Mock(), detail.append)

        context.report_detail("Preparing")
        context.report_detail("Finishing")

        self.assertEqual(detail, ["Preparing", "Finishing"])

    def test_detail_callback_is_optional(self):
        progress = Mock()
        context = TaskContext(Event(), progress)

        context.report_detail("Preparing")

        progress.assert_not_called()

    def test_cancellation_is_observed_through_the_shared_event(self):
        cancellation = Event()
        context = TaskContext(cancellation, Mock())

        self.assertFalse(context.is_cancelled)
        context.raise_if_cancelled()

        cancellation.set()

        self.assertTrue(context.is_cancelled)
        with self.assertRaisesRegex(OperationCancelledError, "Task was cancelled"):
            context.raise_if_cancelled()
