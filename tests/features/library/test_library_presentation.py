"""Headless coverage for human-readable library inventory values."""

from pathlib import Path
import unittest

from xenon.features.library.domain.models import LibraryEntry, LibraryStatistics
from xenon.features.library.presentation.formatting import (
    duration_text, entry_columns, inventory_summary, media_type_text, technical_summary,
)


class LibraryPresentationTests(unittest.TestCase):
    def test_video_and_audio_classification_matches_filters(self):
        path = Path("sample")
        self.assertEqual(media_type_text(LibraryEntry(path, 0, 0, audio_codec="aac")), "Audio")
        self.assertEqual(media_type_text(LibraryEntry(path, 0, 0, width=1920)), "Video")
        self.assertEqual(media_type_text(LibraryEntry(path, 0, 0, video_codec="h264", audio_codec="aac")), "Video")
        self.assertEqual(media_type_text(LibraryEntry(path, 0, 0)), "Unknown")

    def test_duration_for_list(self):
        for value, expected in ((None, "—"), (0, "0 s"), (0.125, "0.125 s"),
                                (91.25, "1:31"), (3723.5, "1:02:03")):
            with self.subTest(value=value):
                self.assertEqual(duration_text(value), expected)

    def test_entry_columns_keep_technical_values(self):
        entry = LibraryEntry(Path("video.mp4"), 2048, 0, duration=90,
                             video_codec="h264", audio_codec="aac", missing=True)
        self.assertEqual(entry_columns(entry),
                         ("video.mp4", "Video", "1:30", "2.00 KiB", "Missing", "h264", "aac", "video.mp4"))

    def test_summary_does_not_invent_quality(self):
        entry = LibraryEntry(Path("unknown"), 0, 0, width=1920)
        self.assertEqual(technical_summary(entry), "")
        entry = LibraryEntry(Path("video.mp4"), 0, 0, width=1920, height=1080,
                             video_codec="h264", audio_codec="aac")
        self.assertEqual(technical_summary(entry), "1920 × 1080 · Video: h264 · Audio: aac")

    def test_legacy_audio_artwork_is_not_presented_as_video(self):
        entry = LibraryEntry(Path("song.mp3"), 100, 0, video_codec="mjpeg",
                             audio_codec="mp3", width=256, height=256)
        self.assertEqual(media_type_text(entry), "Audio")
        self.assertEqual(entry_columns(entry)[5:7], ("—", "mp3"))
        self.assertEqual(technical_summary(entry), "Audio: mp3")

    def test_inventory_summary_retains_indexed_total(self):
        self.assertEqual(inventory_summary(1, LibraryStatistics(2, 1, 2048)),
                         "Showing 1 of 2 files · 1 missing · 2.00 KiB indexed")
        self.assertEqual(inventory_summary(1, LibraryStatistics(1, 0, 100)),
                         "1 file · 0 missing · 100 B indexed")


if __name__ == "__main__":
    unittest.main()
