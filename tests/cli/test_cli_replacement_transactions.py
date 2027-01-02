"""A consented destination cannot be silently exchanged before staging."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.features.conversion.domain.models import ConversionRequest
from xenon.features.conversion.execution.output_transaction import OutputTransaction
from xenon.features.downloads.execution.direct_partial import DirectPartialFile
from xenon.shared.errors import FileOperationError, ValidationError
from xenon.shared.tasks.destinations import DestinationClaim


class TestReviewedReplacement(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.source = self.folder / "input.mp4"
        self.source.write_bytes(b"source")
        self.output = self.folder / "output.mkv"
        self.output.write_bytes(b"approved")
        self.claim = DestinationClaim.capture(self.output)
        self.request = ConversionRequest(self.source, self.output, overwrite=True)

    def test_conversion_rejects_changed_file_before_staging(self):
        self.output.write_bytes(b"external modification")
        with self.assertRaisesRegex(ValidationError, "changed"):
            with OutputTransaction(self.request, reviewed_destination=self.claim):
                self.fail("Changed destination was accepted")
        self.assertEqual(self.output.read_bytes(), b"external modification")
        self.assertFalse(list(self.folder.glob(".xenon-*")))

    def test_conversion_rejects_change_during_encoding(self):
        with OutputTransaction(self.request, reviewed_destination=self.claim) as transaction:
            transaction.temporary_path.write_bytes(b"encoded data")
            self.output.write_bytes(b"external modification")
            with self.assertRaisesRegex(ValidationError, "changed"):
                transaction.commit()
        self.assertEqual(self.output.read_bytes(), b"external modification")

    def test_conversion_replaces_only_after_commit(self):
        with OutputTransaction(self.request, reviewed_destination=self.claim) as transaction:
            transaction.temporary_path.write_bytes(b"encoded data")
            self.assertEqual(self.output.read_bytes(), b"approved")
            transaction.commit()
        self.assertEqual(self.output.read_bytes(), b"encoded data")

    def test_direct_staging_refuses_changed_reviewed_file(self):
        self.output.write_bytes(b"external modification")
        with self.assertRaisesRegex(FileOperationError, "changed"):
            DirectPartialFile(self.output, overwrite=True, reviewed_destination=self.claim)
        self.assertEqual(self.output.read_bytes(), b"external modification")
        self.assertFalse(list(self.folder.glob(".xenon-*")))

    def test_direct_staging_replaces_only_on_publication(self):
        partial = DirectPartialFile(self.output, overwrite=True, reviewed_destination=self.claim)
        try:
            with partial.open_append() as stream:
                stream.write(b"replacement")
            self.assertEqual(self.output.read_bytes(), b"approved")
            partial.publish(expected_size=11)
            self.assertEqual(self.output.read_bytes(), b"replacement")
        finally:
            partial.discard()

    def test_media_staging_refuses_changed_reviewed_file(self):
        from xenon.features.downloads.domain.models import DownloadRequest
        from xenon.features.downloads.execution.output_transaction import DownloadOutputTransaction
        request = DownloadRequest("https://example.invalid/fixture", self.output, overwrite=True)
        self.output.write_bytes(b"external modification")
        with self.assertRaisesRegex(ValidationError, "changed"):
            with DownloadOutputTransaction(request, reviewed_destination=self.claim):
                self.fail("Changed destination was accepted")
        self.assertEqual(self.output.read_bytes(), b"external modification")
        self.assertFalse(list(self.folder.glob(".xenon-*")))
