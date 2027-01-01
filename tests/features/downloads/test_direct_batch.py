"""Non-network review and consent rules for direct file batches."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.features.downloads.validation.direct_batch import parse_batch_links, review_batch
from xenon.shared.errors import ValidationError
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import DestinationClaim, DestinationReservations


class TestDirectBatch(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()

    def test_parse_preserves_line_order_and_does_not_expose_query(self):
        entries = parse_batch_links("\n https://example.invalid/a%20b.txt?secret=123 \n\ninvalid\n")
        self.assertEqual([e.line for e in entries], [2, 4])
        self.assertEqual(entries[0].filename, "a b.txt")
        self.assertNotIn("secret", entries[0].source_label + repr(entries[0]))
        self.assertEqual(entries[1].filename, "")
        reviewed = review_batch(entries, self.root)
        self.assertIsNotNone(reviewed[0].request)
        self.assertIsNone(reviewed[1].request)

    def test_limits(self):
        for text in ("  \n\n", "https://example.invalid/a\n" * (MAX_BATCH_SIZE + 1), "x" * 256001):
            with self.assertRaises(ValidationError):
                parse_batch_links(text)

    def test_duplicates_are_case_insensitive_and_exclusion_resolves(self):
        entries = parse_batch_links("https://example.invalid/a.txt\nhttps://other.invalid/A.txt")
        reviewed = review_batch(entries, self.root)
        self.assertTrue(all("Duplicate" in row.status for row in reviewed))
        self.assertTrue(all(row.request is None for row in reviewed))
        reviewed = review_batch((entries[0], replace(entries[1], included=False)), self.root)
        self.assertIsNotNone(reviewed[0].request)
        self.assertEqual(reviewed[1].status, "Excluded")

    def test_http_only_with_explicit_permission(self):
        (entry,) = parse_batch_links("http://example.invalid/a.txt")
        (review,) = review_batch((entry,), self.root)
        self.assertTrue(review.needs_http)
        self.assertIsNone(review.request)
        (review,) = review_batch((replace(entry, allow_http=True),), self.root)
        self.assertTrue(review.request.allow_insecure_http)
        self.assertFalse(review.request.overwrite)
        self.assertFalse(review.request.resume)

    def test_existing_file_consent_invalidated_on_change(self):
        (entry,) = parse_batch_links("https://example.invalid/a.txt")
        target = self.root / entry.filename
        target.write_bytes(b"existing")
        (review,) = review_batch((entry,), self.root)
        self.assertTrue(review.needs_replace)
        self.assertIsNone(review.request)
        confirmed = replace(entry, replacement=review.claim)
        (review,) = review_batch((confirmed,), self.root)
        self.assertTrue(review.request.overwrite)
        target.write_bytes(b"external modification with different size")
        (review,) = review_batch((confirmed,), self.root)
        self.assertIsNone(review.entry.replacement)
        self.assertIsNone(review.request)

    def test_retained_and_reserved_destinations_block_submission(self):
        (entry,) = parse_batch_links("https://example.invalid/a.txt")
        target = self.root / entry.filename
        (review,) = review_batch((entry,), self.root, retained=(target,))
        self.assertIn("Retained partial", review.status)
        reservations = DestinationReservations()
        claim = DestinationClaim.capture(target)
        reservations.reserve_many({"busy": claim})
        (review,) = review_batch((entry,), self.root, is_reserved=reservations.conflicts_with_output)
        self.assertIn("reserved", review.status)
        self.assertIsNone(review.request)
        reservations.release("busy")
        (review,) = review_batch((entry,), self.root, is_reserved=reservations.conflicts_with_output)
        self.assertIsNotNone(review.request)

    def test_invalid_filename_directory_and_directory_as_file(self):
        (entry,) = parse_batch_links("https://example.invalid/a.txt")
        (self.root / "folder").mkdir()
        for filename in ("../escape", "NUL.txt", "folder"):
            (review,) = review_batch((replace(entry, filename=filename),), self.root)
            self.assertIsNone(review.request)
        (review,) = review_batch((entry,), Path("relative"))
        self.assertIsNone(review.request)
