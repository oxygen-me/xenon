"""Platform-independent tests of readable inspection summaries."""

import unittest

from xenon.features.inspection.presentation.overview import MAX_OVERVIEW_TRACKS, summarize_media
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, MediaStream, SubtitleStream, VideoStream


class InspectionOverviewTests(unittest.TestCase):
    def test_video_and_audio_overview(self):
        media = MediaInfo(
            format=MediaFormat(
                filename="example.mp4",
                format_name="mov,mp4,m4a,3gp,3g2,mj2",
                duration=95.25,
                size=1048576,
            ),
            streams=(
                VideoStream(index=0, codec_type="video", codec_name="h264", width=1920, height=1080, frame_rate=30),
                AudioStream(index=1, codec_type="audio", codec_name="aac", channels=2, sample_rate=48000),
            ),
        )
        result = summarize_media(media)
        self.assertEqual(result.format_name, "MP4 / MOV family")
        self.assertEqual(result.duration, "1:35")
        self.assertEqual(result.file_size, "1.00 MiB")
        self.assertEqual(result.additional_tracks, 0)
        self.assertEqual(result.tracks[0].title, "Video")
        self.assertEqual(result.tracks[0].description, "H.264 · 1920 × 1080 · 30 fps")
        self.assertEqual(result.tracks[1].title, "Audio")
        self.assertEqual(result.tracks[1].description, "AAC · 2 channels · 48,000 Hz")

    def test_unknown_values_remain_unknown(self):
        media = MediaInfo(
            format=MediaFormat(filename="unverified.mp4"),
            streams=(AudioStream(index=0, codec_type="audio"),),
        )
        result = summarize_media(media)
        self.assertEqual(result.format_name, "Not reported")
        self.assertEqual(result.duration, "Not reported")
        self.assertEqual(result.file_size, "Not reported")
        self.assertEqual(result.tracks[0].description, "Not reported")

    def test_short_and_long_duration(self):
        for value, expected in ((0.32, "0.32 s"), (0.0, "0 s"), (3662.0, "1:01:02")):
            with self.subTest(value=value):
                result = summarize_media(MediaInfo(MediaFormat(filename="sample", duration=value), ()))
                self.assertEqual(result.duration, expected)

    def test_do_not_infer_format_from_filename(self):
        media = MediaInfo(MediaFormat(filename="bad.mp4", format_name="wav"), ())
        self.assertEqual(summarize_media(media).format_name, "WAV")

    def test_limit_tracks_and_count_additional(self):
        tracks = tuple(AudioStream(index=i, codec_type="audio", channels=1) for i in range(8))
        result = summarize_media(MediaInfo(MediaFormat(filename="sample"), tracks))
        self.assertEqual(len(result.tracks), MAX_OVERVIEW_TRACKS)
        self.assertEqual(result.additional_tracks, 8 - MAX_OVERVIEW_TRACKS)
        self.assertEqual(result.tracks[0].title, "Audio 1")
        self.assertEqual(result.tracks[1].title, "Audio 2")
        self.assertEqual(result.tracks[0].description, "1 channel")

    def test_other_track_types_and_codec_fallback(self):
        media = MediaInfo(
            MediaFormat(filename="sample", format_long_name="Example format"),
            (
                SubtitleStream(index=4, codec_type="subtitle", codec_name="subrip", codec_long_name="SubRip subtitle"),
                MediaStream(index=6, codec_type="data", codec_name="bin_data"),
                MediaStream(index=7, codec_type="unknown"),
            ),
        )
        result = summarize_media(media)
        self.assertEqual(result.format_name, "Example format")
        self.assertEqual(result.tracks[0].title, "Subtitles")
        self.assertEqual(result.tracks[0].description, "SubRip subtitle")
        self.assertEqual(result.tracks[1].title, "Data")
        self.assertEqual(result.tracks[1].description, "bin_data")
        self.assertEqual(result.tracks[2].title, "Other track")
        self.assertEqual(result.tracks[2].description, "Not reported")
