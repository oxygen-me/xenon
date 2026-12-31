"""Direct staging ownership, interruption and publication checks."""

from pathlib import Path
import tempfile
import unittest

from xenon.features.downloads.execution.direct_partial import DirectPartialFile
from xenon.shared.errors import FileOperationError, OperationCancelledError


class TestDirectPartial(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.destination = self.directory / "README"

    def test_interrupted_append_can_be_resumed_and_published(self):
        partial = DirectPartialFile(self.destination)
        self.assertFalse(self.destination.exists())
        with self.assertRaises(OperationCancelledError):
            with partial.open_append() as stream:
                stream.write(b"first")
                raise OperationCancelledError("cancelled")
        self.assertEqual(partial.size, 5)
        with partial.open_append() as stream:
            stream.write(b"second")
        self.assertEqual(partial.size, 11)
        self.assertEqual(partial.publish(expected_size=11), self.destination)
        self.assertEqual(self.destination.read_bytes(), b"firstsecond")
        self.assertFalse(partial.staging_path.parent.exists())

    def test_empty_file_is_valid(self):
        partial = DirectPartialFile(self.destination)
        partial.publish(expected_size=0)
        self.assertEqual(self.destination.read_bytes(), b"")

    def test_existing_file_untouched_until_commit(self):
        self.destination.write_bytes(b"original")
        with self.assertRaises(FileOperationError):
            DirectPartialFile(self.destination)
        partial = DirectPartialFile(self.destination, overwrite=True)
        with partial.open_append() as stream:
            stream.write(b"replacement")
        self.assertEqual(self.destination.read_bytes(), b"original")
        with self.assertRaises(FileOperationError):
            partial.publish(expected_size=100)
        self.assertEqual(self.destination.read_bytes(), b"original")
        partial.publish(expected_size=11)
        self.assertEqual(self.destination.read_bytes(), b"replacement")

    def test_destination_created_or_changed_during_transfer(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    self.destination.write_bytes(b"old")
                partial = DirectPartialFile(self.destination, overwrite=existing)
                with partial.open_append() as stream:
                    stream.write(b"new")
                self.destination.write_bytes(b"unrelated file")
                with self.assertRaises(FileOperationError):
                    partial.publish(expected_size=3)
                self.assertEqual(self.destination.read_bytes(), b"unrelated file")
                partial.discard()
                self.destination.unlink()

    def test_discard_only_owned_partial(self):
        partial = DirectPartialFile(self.destination)
        with partial.open_append() as stream:
            stream.write(b"unfinished")
        sibling = partial.staging_path.parent / "unrelated"
        sibling.write_bytes(b"preserve")
        with self.assertRaises(FileOperationError):
            partial.discard()
        self.assertFalse(partial.staging_path.exists())
        self.assertEqual(sibling.read_bytes(), b"preserve")
        self.assertFalse(self.destination.exists())

    def test_external_changes_rejected(self):
        partial = DirectPartialFile(self.destination)
        partial.staging_path.write_bytes(b"not owned contents")
        with self.assertRaises(FileOperationError):
            with partial.open_append():
                self.fail("Modified partial was opened")
        with self.assertRaises(FileOperationError):
            partial.publish(expected_size=18)
        self.assertEqual(partial.staging_path.read_bytes(), b"not owned contents")

    def test_hardlinked_partial_rejected(self):
        import os
        partial = DirectPartialFile(self.destination)
        unrelated = self.directory / "unrelated"
        try:
            os.link(partial.staging_path, unrelated)
        except OSError:
            self.skipTest("Hard links unavailable on this filesystem")
        with self.assertRaises(FileOperationError):
            with partial.open_append():
                self.fail("Hardlinked partial was opened")
        self.assertEqual(unrelated.read_bytes(), b"")

    def test_symlink_destination_and_replaced_partial_rejected(self):
        unrelated = self.directory / "unrelated"
        unrelated.write_bytes(b"preserve")
        try:
            self.destination.symlink_to(unrelated)
        except OSError:
            self.skipTest("Symbolic links unavailable on this filesystem")
        with self.assertRaises(FileOperationError):
            DirectPartialFile(self.destination, overwrite=True)
        self.destination.unlink()
        partial = DirectPartialFile(self.destination)
        partial.staging_path.unlink()
        partial.staging_path.symlink_to(unrelated)
        with self.assertRaises(FileOperationError):
            with partial.open_append():
                self.fail("Symlink partial was opened")
        with self.assertRaises(FileOperationError):
            partial.discard()
        self.assertEqual(unrelated.read_bytes(), b"preserve")
