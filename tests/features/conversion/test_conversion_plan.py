"""Platform-independent tests for summaries of effective conversion settings."""

import unittest

from xenon.features.conversion.domain.models import AudioOptions, StreamMode, SubtitleOptions, VideoOptions
from xenon.features.conversion.presentation.plan import summarize_conversion
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, MediaStream, SubtitleStream, VideoStream


class ConversionPlanTests(unittest.TestCase):
    def setUp(self):
        self.media = MediaInfo(
            MediaFormat(filename="source.mkv"),
            (
                VideoStream(index=0, codec_type="video"),
                AudioStream(index=1, codec_type="audio"),
                AudioStream(index=2, codec_type="audio"),
                SubtitleStream(index=3, codec_type="subtitle"),
            ),
        )

    def test_copy_keeps_reported_tracks(self):
        plan = summarize_conversion(self.media, VideoOptions(), AudioOptions(), SubtitleOptions(), True)
        self.assertEqual(plan.operations, (
            "Keep 1 video track without re-encoding.",
            "Keep 2 audio tracks without re-encoding.",
            "Keep 1 subtitle track without re-encoding.",
        ))
        self.assertEqual(plan.warnings, ())

    def test_audio_only_conversion_warns_about_actual_omissions(self):
        plan = summarize_conversion(
            self.media,
            VideoOptions(mode=StreamMode.DISCARD),
            AudioOptions(mode=StreamMode.ENCODE, encoder="libmp3lame", bit_rate=192000),
            SubtitleOptions(mode=StreamMode.DISCARD),
            False,
        )
        self.assertEqual(plan.operations, ("Re-encode 2 audio tracks as MP3 (192 kbps).",))
        self.assertEqual(plan.warnings, (
            "Omitted from output: 1 video track, 1 subtitle track.",
            "Source metadata will not be preserved.",
        ))

    def test_unavailable_encoder_does_not_promise_output(self):
        plan = summarize_conversion(self.media, VideoOptions(mode=StreamMode.ENCODE), AudioOptions(), SubtitleOptions(), True)
        self.assertIn("No compatible video encoder selected.", plan.warnings)
        self.assertFalse(any("video track" in item for item in plan.operations))

    def test_no_phantom_streams(self):
        media = MediaInfo(MediaFormat(filename="audio.wav"), (AudioStream(index=0, codec_type="audio"),))
        plan = summarize_conversion(
            media, VideoOptions(mode=StreamMode.DISCARD), AudioOptions(), SubtitleOptions(mode=StreamMode.DISCARD), True,
        )
        self.assertEqual(plan.operations, ("Keep 1 audio track without re-encoding.",))
        self.assertEqual(plan.warnings, ())

    def test_custom_settings_in_summary(self):
        plan = summarize_conversion(
            self.media,
            VideoOptions(mode=StreamMode.ENCODE, encoder="libx264", width=1280, height=720, frame_rate=24, quality=23),
            AudioOptions(mode=StreamMode.ENCODE, encoder="libopus", channels=1, sample_rate=48000),
            SubtitleOptions(),
            True,
        )
        self.assertEqual(plan.operations[0], "Re-encode 1 video track as H.264 (1280 × 720, 24 fps, quality 23).")
        self.assertEqual(plan.operations[1], "Re-encode 2 audio tracks as Opus (1 channel, 48,000 Hz).")

    def test_other_streams_not_mapped(self):
        media = MediaInfo(
            self.media.format,
            self.media.streams + (MediaStream(index=4, codec_type="attachment"),),
        )
        plan = summarize_conversion(media, VideoOptions(), AudioOptions(), SubtitleOptions(), True)
        self.assertEqual(plan.warnings, ("Omitted from output: 1 other stream.",))
