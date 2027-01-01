"""Shared task reporting for direct downloads without a Qt dependency."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock

from xenon.features.downloads.domain.direct import (
    DirectDownloadRequest, DirectDownloadResult, DirectTransferProgress,
)
from xenon.features.downloads.execution.direct_service import DirectDownloadService, describe_transfer
from xenon.shared.tasks.context import TaskContext


class TestDirectDownloadService(unittest.TestCase):
    def test_submit_and_report_known_and_unknown_sizes(self):
        with TemporaryDirectory() as directory:
            request = DirectDownloadRequest(
                "https://example.invalid/file", Path(directory).resolve() / "file",
            )
            manager = Mock()
            engine = Mock()
            service = DirectDownloadService(engine, manager)
            result = DirectDownloadResult(request.output_path, 1024, 1.0)

            def download(_request, *, is_cancelled, on_progress):
                self.assertEqual(_request, request)
                self.assertFalse(is_cancelled())
                on_progress(DirectTransferProgress(256, None, 128))
                on_progress(DirectTransferProgress(512, 1024, 128))
                on_progress(DirectTransferProgress(1024, 1024, 128))
                return result

            engine.download.side_effect = download
            self.assertIs(service.submit(request), manager.submit.return_value)
            name, execute, submitted = manager.submit.call_args.args
            self.assertEqual(name, "Download file")
            percentages, details = [], []
            context = TaskContext(Event(), percentages.append, details.append)
            self.assertEqual(execute(context, submitted), result)
            self.assertEqual(percentages, [50.0, 99.0])
            self.assertIn("256 B received", details[1])
            self.assertIn("0:04 remaining", details[2])

    def test_unknown_total_and_rate_do_not_invent_eta(self):
        self.assertEqual(describe_transfer(DirectTransferProgress(0, None, None)), "0 B received")
        self.assertNotIn("remaining", describe_transfer(DirectTransferProgress(1, None, 1)))
        self.assertNotIn("remaining", describe_transfer(DirectTransferProgress(1, 10, None)))
