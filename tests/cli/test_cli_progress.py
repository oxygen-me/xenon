"""Progress snapshots are throttled, honest and isolated from stdout."""

from contextlib import redirect_stdout
from io import StringIO
import unittest

from xenon.cli.progress import ConsoleProgress
from xenon.shared.tasks.models import Task


class TestConsoleProgress(unittest.TestCase):
    def test_running_queued_and_unchanged_progress_heartbeat(self):
        now = [100.0]
        stream, stdout = StringIO(), StringIO()
        progress = ConsoleProgress(("clip\x1b.mp4", "second.mp4"), stream, clock=lambda: now[0])
        first, second = Task("first"), Task("second")
        first.queue()
        first.start()
        second.queue()
        with redirect_stdout(stdout):
            progress((first, second))
            self.assertIn("0/2 finished, 1 queued", stream.getvalue())
            self.assertIn("clip .mp4: waiting for progress", stream.getvalue())
            first.set_progress(23.5)
            now[0] += 1
            progress((first, second))
            self.assertEqual(len(stream.getvalue().splitlines()), 1)
            now[0] += 1
            progress((first, second))
            self.assertIn("[00:00:02]", stream.getvalue())
            self.assertIn("23.5%", stream.getvalue())
            now[0] += 2
            progress((first, second))
            self.assertEqual(stream.getvalue().count("23.5%"), 2)
            first.complete()
            second.start()
            now[0] += 2
            progress((first, second))
            self.assertIn("1/2 finished, 0 queued | second.mp4: waiting for progress", stream.getvalue())
            second.request_cancellation()
            now[0] += 2
            progress((first, second))
            self.assertIn("second.mp4: cancelling", stream.getvalue())
            second.mark_cancelled()
            previous = stream.getvalue()
            now[0] += 2
            progress((first, second))
            self.assertEqual(stream.getvalue(), previous)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("\x1b", stream.getvalue())

    def test_closed_diagnostic_stream_does_not_break_waiting(self):
        stream = StringIO()
        progress = ConsoleProgress(("clip.mp4",), stream)
        task = Task("clip")
        task.start()
        stream.close()
        progress((task,))
        progress((task,))

    def test_no_known_length_can_still_report_measured_bytes(self):
        stream = StringIO()
        task = Task("download")
        task.start()
        progress = ConsoleProgress(("file.bin",), stream, detail=lambda _: "256 B received · 1 KiB/s", interval=0)
        progress((task,))
        self.assertIn("256 B received", stream.getvalue())
        self.assertNotIn("%", stream.getvalue())
        task.set_progress(25)
        progress((task,))
        self.assertIn("25.0% · 256 B received", stream.getvalue())
