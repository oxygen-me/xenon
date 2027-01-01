"""Pure media-batch review and compatibility checks."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.features.downloads.domain.models import DownloadMode
from xenon.features.downloads.domain.remote_media import RemoteFormat, RemoteMediaInfo
from xenon.features.downloads.validation.media_batch import (
    apply_output_extension, available_extensions, parse_media_batch, review_media_batch,
    suggest_media_filename, with_media,
)
from xenon.shared.errors import ValidationError
from xenon.shared.tasks.destinations import DestinationClaim, DestinationReservations


def media(url, title="Example", formats=None):
    return RemoteMediaInfo(
        url=url, media_id="test", title=title,
        formats=formats if formats is not None else (
            RemoteFormat("combined", "mp4", video_codec="avc1", audio_codec="mp4a.40.2", height=720),
            RemoteFormat("video", "mp4", video_codec="avc1", audio_codec="none", height=1080),
            RemoteFormat("audio", "m4a", video_codec="none", audio_codec="mp4a.40.2"),
        ),
    )


class TestMediaBatch(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()

    def test_line_order_invalid_and_uninspected(self):
        entries = parse_media_batch("\nhttps://example.invalid/a?secret=private\n\ninvalid")
        self.assertEqual([e.line for e in entries], [2, 4])
        self.assertNotIn("secret", repr(entries) + entries[0].source_label)
        reviewed = review_media_batch(entries, self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertEqual([r.status for r in reviewed], ["Not inspected", "Invalid URL"])
        self.assertTrue(all(r.request is None for r in reviewed))

    def test_input_limits(self):
        for text in (" ", "https://example.invalid/a\n" * 257, "a" * 256001):
            with self.assertRaises(ValidationError):
                parse_media_batch(text)

    def test_explicit_selection_and_extension_override(self):
        (entry,) = parse_media_batch("https://example.invalid/a")
        entry = with_media(entry, media(entry.url), ".mp4")
        (review,) = review_media_batch((entry,), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertEqual(review.request.format_ids, ("video", "audio"))
        self.assertTrue(review.selection.requires_merge)
        self.assertEqual(review.request.output_path.name, "Example.mp4")
        entry = apply_output_extension(entry, ".mkv")
        (review,) = review_media_batch((entry,), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertEqual(review.request.output_path.suffix, ".mkv")
        self.assertEqual(review.request.format_ids, ("video", "audio"))
        entry = apply_output_extension(entry, ".webm")
        (review,) = review_media_batch((entry,), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertIsNone(review.request)
        self.assertIn("compatible", review.status)

    def test_audio_mode_only_selects_audio(self):
        (entry,) = parse_media_batch("https://example.invalid/a")
        entry = with_media(entry, media(entry.url), ".m4a")
        (review,) = review_media_batch((entry,), self.folder, DownloadMode.AUDIO_ONLY)
        self.assertEqual(review.request.format_ids, ("audio",))
        self.assertIn(".m4a", available_extensions(DownloadMode.AUDIO_ONLY))
        self.assertNotIn(".m4a", available_extensions(DownloadMode.VIDEO_AUDIO))

    def test_different_sources_resolve_separate_format_ids(self):
        first, second = parse_media_batch("https://example.invalid/a\nhttps://example.invalid/b")
        first = with_media(first, media(first.url, "First"), ".mp4")
        second = with_media(second, media(second.url, "Second", (
            RemoteFormat("only-combined", "mp4", video_codec="avc1", audio_codec="mp4a.40.2"),
        )), ".mp4")
        reviews = review_media_batch((first, second), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertEqual([review.request.format_ids for review in reviews],
                         [("video", "audio"), ("only-combined",)])

    def test_unsupported_drm_and_wrong_metadata_block(self):
        (entry,) = parse_media_batch("https://example.invalid/a")
        locked = replace(media(entry.url), formats=(
            RemoteFormat("locked", "mp4", video_codec="avc1", audio_codec="mp4a.40.2", has_drm=True),
        ))
        for result in (locked, replace(media(entry.url), is_live=True), media("https://example.invalid/wrong")):
            current = with_media(entry, result, ".mp4")
            (review,) = review_media_batch((current,), self.folder, DownloadMode.VIDEO_AUDIO)
            self.assertIsNone(review.request)

    def test_conflicts_and_overwrite_snapshot(self):
        first, second = parse_media_batch("https://example.invalid/a\nhttps://example.invalid/b")
        first = with_media(first, media(first.url, "Example"), ".mp4")
        second = with_media(second, media(second.url, "example"), ".mp4")
        reviews = review_media_batch((first, second), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertTrue(all("Duplicate" in r.status for r in reviews))
        target = self.folder / first.filename
        target.write_bytes(b"original")
        entries = (first, replace(second, included=False))
        reviews = review_media_batch(entries, self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertTrue(reviews[0].needs_replace)
        self.assertIsNone(reviews[0].request)
        first = replace(first, replacement=reviews[0].claim)
        (review,) = review_media_batch((first,), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertTrue(review.request.overwrite)
        target.write_bytes(b"external change")
        (review,) = review_media_batch((first,), self.folder, DownloadMode.VIDEO_AUDIO)
        self.assertIsNone(review.entry.replacement)
        self.assertIsNone(review.request)

    def test_reserved_output_and_staging_directory(self):
        (entry,) = parse_media_batch("https://example.invalid/a")
        entry = with_media(entry, media(entry.url), ".mp4")
        reservations = DestinationReservations()
        claim = DestinationClaim.capture(self.folder / entry.filename)
        reservations.reserve_many({"busy": claim})
        (review,) = review_media_batch((entry,), self.folder, DownloadMode.VIDEO_AUDIO,
                                       is_reserved=reservations.conflicts_with_output)
        self.assertIsNone(review.request)
        self.assertIn("reserved", review.status)
        staging = self.folder / ".xenon-direct-12345678"
        staging.mkdir()
        (review,) = review_media_batch((entry,), staging, DownloadMode.VIDEO_AUDIO)
        self.assertIsNone(review.request)

    def test_title_is_safe_single_component(self):
        self.assertEqual(suggest_media_filename("CON", ".mp4"), "media.mp4")
        self.assertEqual(suggest_media_filename("a/b: c", ".mp4"), "a_b_ c.mp4")
        self.assertLessEqual(len(suggest_media_filename("x" * 1000, ".mp4")), 255)
