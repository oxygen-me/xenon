"""Filesystem-level reservation policy tests without Qt."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.shared.errors import ValidationError
from xenon.shared.tasks.destinations import DestinationClaim, DestinationReservations, SourceClaim
from xenon.shared.tasks.batches import TaskSubmission


class TestDestinationReservations(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.reservations = DestinationReservations()

    def test_case_alias_conflict_and_atomic_rollback(self):
        a = DestinationClaim.capture(self.root / "Output.mp4")
        alias = DestinationClaim.capture(self.root / "OUTPUT.mp4")
        other = DestinationClaim.capture(self.root / "Other.mp4")
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many({"one": other, "two": a, "three": alias})
        self.reservations.reserve_many({"one": other, "two": a})
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many({"three": alias})
        self.reservations.release("two")
        self.reservations.reserve_many({"three": alias})
        self.assertFalse(list(self.root.iterdir()))

    def test_existing_hardlink_alias_conflict(self):
        first = self.root / "a.mp4"
        first.write_bytes(b"original")
        second = self.root / "b.mp4"
        try:
            os.link(first, second)
        except OSError:
            self.skipTest("Hard links are unavailable on this filesystem.")
        self.reservations.reserve_many({"one": DestinationClaim.capture(first)})
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many({"two": DestinationClaim.capture(second)})
        self.assertEqual(second.read_bytes(), b"original")

    def test_parent_alias_conflict(self):
        folder = self.root / "folder"
        folder.mkdir()
        alias = self.root / "alias"
        try:
            alias.symlink_to(folder, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symbolic links are unavailable.")
        self.reservations.reserve_many({"one": DestinationClaim.capture(folder / "a.mp4")})
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many({"two": DestinationClaim.capture(alias / "a.mp4")})

    def test_unexpected_destination_creation_or_change(self):
        output = self.root / "output.mp4"
        absent = DestinationClaim.capture(output)
        absent.verify()
        output.write_bytes(b"new")
        with self.assertRaises(ValidationError):
            absent.verify()
        existing = DestinationClaim.capture(output)
        existing.verify()
        output.write_bytes(b"changed")
        with self.assertRaises(ValidationError):
            existing.verify()
        self.assertEqual(output.read_bytes(), b"changed")

    def test_shared_readers_exclude_writers_until_all_release(self):
        source = self.root / "source.mp4"
        source.write_bytes(b"original")
        read = SourceClaim.capture(source)
        write = DestinationClaim.capture(source)
        self.reservations.reserve_many({}, {"a": (read,), "b": (read,)})
        for task_id in ("a", "b"):
            with self.assertRaises(ValidationError):
                self.reservations.reserve_many({"writer": write})
            self.reservations.release(task_id)
        self.reservations.reserve_many({"writer": write})
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many({}, {"reader": (read,)})

    def test_batch_cannot_target_its_own_source(self):
        source = self.root / "source.mp4"
        source.write_bytes(b"original")
        with self.assertRaises(ValidationError):
            self.reservations.reserve_many(
                {"writer": DestinationClaim.capture(source)},
                {"reader": (SourceClaim.capture(source),)},
            )
        self.reservations.reserve_many({"writer": DestinationClaim.capture(source)})

    def test_changed_source_detected(self):
        source = self.root / "source.mp4"
        source.write_bytes(b"original")
        claim = SourceClaim.capture(source)
        source.write_bytes(b"changed")
        with self.assertRaises(ValidationError):
            claim.verify()

    def test_invalid_output_not_reserved(self):
        for path in (self.root, self.root / "missing" / "output.mp4"):
            with self.assertRaises(ValidationError):
                DestinationClaim.capture(path)

    def test_submission_copies_arguments(self):
        kwargs = {"parameter": "original"}
        submission = TaskSubmission("test", lambda context: None, kwargs=kwargs)
        kwargs["parameter"] = "changed"
        self.assertEqual(submission.kwargs["parameter"], "original")
        with self.assertRaises(TypeError):
            submission.kwargs["parameter"] = "changed"
