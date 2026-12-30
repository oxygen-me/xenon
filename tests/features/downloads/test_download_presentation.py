"""Pure tests for remote download choice descriptions."""
import unittest

from xenon.features.downloads.domain.remote_media import RemoteFormat
from xenon.features.downloads.domain.selection import DownloadSelection
from xenon.features.downloads.presentation.formatting import (
    describe_format, describe_selection,
)
from xenon.shared.media.compatibility import CONTAINER_COMPATIBILITY


def selection(*formats, extension=".mp4"):
    return DownloadSelection(formats, CONTAINER_COMPATIBILITY[extension])


class DownloadPresentationTests(unittest.TestCase):
    def test_direct_download_describes_actual_quality(self):
        item = RemoteFormat(
            format_id="18", extension="mp4", video_codec="h264", audio_codec="aac",
            width=1920, height=1080, frame_rate=30, audio_bit_rate=128,
            audio_channels=2, file_size=1024**2,
        )
        description = describe_selection(selection(item))
        self.assertIn("Video: 1920 × 1080 · 30 fps", description)
        self.assertIn("Audio: 128 kb/s · 2 channels", description)
        self.assertIn("Source size: 1.00 MiB", description)
        self.assertIn("Save directly in .mp4.", description)

    def test_pair_keeps_size_estimate_and_processing(self):
        video = RemoteFormat(
            format_id="v", extension="mp4", video_codec="h264", audio_codec="none",
            width=1280, height=720, file_size=1024,
        )
        audio = RemoteFormat(
            format_id="a", extension="m4a", video_codec="none", audio_codec="aac",
            audio_bit_rate=96, file_size=1024,
        )
        description = describe_selection(selection(video, audio))
        self.assertIn("Video: 1280 × 720", description)
        self.assertIn("Audio: 96 kb/s", description)
        self.assertIn("Estimated source size: 2.00 KiB", description)
        self.assertIn("Merge video and audio into .mp4 without re-encoding.", description)

    def test_missing_fields_dont_invent_quality_or_size(self):
        item = RemoteFormat(
            format_id="a", extension="m4a", video_codec="none", audio_codec="aac",
        )
        description = describe_selection(selection(item, extension=".m4a"))
        self.assertIn("Audio: Quality not reported", description)
        self.assertIn("Source size not reported", description)
        self.assertNotIn("Video:", description)

    def test_remux_and_approximate_size(self):
        item = RemoteFormat(
            format_id="v", extension="mp4", video_codec="h264", audio_codec="none",
            approximate_file_size=2048,
        )
        description = describe_selection(selection(item, extension=".mkv"))
        self.assertIn("Repackage into .mkv without re-encoding.", description)
        self.assertIn("Estimated source size: 2.00 KiB", description)
        self.assertNotIn("Audio:", description)

    def test_manual_audio_description(self):
        item = RemoteFormat(
            format_id="a", extension="m4a", video_codec="none", audio_codec="aac",
            audio_bit_rate=128, audio_channels=1, sample_rate=44100,
            approximate_file_size=1024,
        )
        self.assertEqual(
            describe_format(item),
            "128 kb/s · 1 channel · 44.1 kHz · m4a · ~1.00 KiB · ID a",
        )


if __name__ == "__main__":
    unittest.main()
