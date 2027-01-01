"""Headless regressions for source identity, trim, and export planning."""

from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
import os
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from xenon.features.editing.domain.models import EditExportMode, EditRequest, EditTrack, TrimRange
from xenon.features.editing.validation.export import resolve_edit_plan
from xenon.features.editing.validation.request import validate_edit_request, validate_trim_range
from xenon.features.editing.validation.source import (
    build_edit_source, capture_source_identity, duration_milliseconds, verify_source_identity,
)
from xenon.shared.errors import ValidationError
from xenon.shared.media.capabilities import (
    CodecCapability, CodecType, FFmpegCapabilities, FormatCapability,
)
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, MediaStream, VideoStream
from xenon.infrastructure.media.ffprobe.parser import parse_media_info


def video(index=0, codec="h264", *, attached_pic=False):
    return VideoStream(index, "video", codec, attached_pic=attached_pic)


def audio(index=1, codec="aac"):
    return AudioStream(index, "audio", codec)


class TestTimeline(unittest.TestCase):
    def test_duration_floor_and_invalid(self):
        self.assertEqual(duration_milliseconds(1.001), 1001)
        self.assertEqual(duration_milliseconds(1.2349), 1234)
        self.assertEqual(duration_milliseconds(2), 2000)
        for duration in (None, False, 0, -1, 0.0009, float("nan"), float("inf"), 10**1000):
            with self.subTest(duration=duration), self.assertRaises(ValidationError):
                duration_milliseconds(duration)

    def test_trim_is_nonempty_and_source_relative(self):
        for start, end in ((0, 6000), (0, 1), (5999, 6000)):
            with self.subTest(start=start, end=end):
                trim = TrimRange(start, end)
                validate_trim_range(trim, 6000)
                self.assertEqual(trim.duration_ms, end - start)
        for start, end in ((-1, 10), (10, 10), (10, 9), (0, 6001),
                           (False, 100), (1.5, 100), (0, float("inf")), (0, None)):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                validate_trim_range(TrimRange(start, end), 6000)

    def test_start_time_preserved_by_parser(self):
        for value, expected in (("1.2345", 1.2345), ("-0.02", -0.02), ("N/A", None),
                                ("nan", None), (None, None)):
            with self.subTest(value=value):
                media = parse_media_info({
                    "format": {"filename": "clip.ts", "duration": "6.0", "start_time": value},
                    "streams": [],
                })
                self.assertEqual(media.format.start_time, expected)


class TestEditorSourceAndExport(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        # Production targets Windows. Other hosts exercise the actual
        # filesystem checks without the Windows lexical path restriction.
        syntax = (nullcontext() if os.name == "nt" else
                  patch("xenon.shared.files.validation.validate_local_path"))
        self.addCleanup(syntax.__exit__, None, None, None)
        syntax.__enter__()
        self.input = self.root / "clip.mkv"
        self.input.write_bytes(b"source")
        self.identity = capture_source_identity(self.input)
        self.capabilities = FFmpegCapabilities(
            encoders=tuple(CodecCapability(name, kind, "", "") for name, kind in (
                ("libx264", CodecType.VIDEO), ("aac", CodecType.AUDIO),
                ("libvpx-vp9", CodecType.VIDEO), ("libopus", CodecType.AUDIO),
                ("libmp3lame", CodecType.AUDIO), ("pcm_s16le", CodecType.AUDIO),
                ("flac", CodecType.AUDIO),
            )),
            muxers=tuple(FormatCapability((name,), "") for name in (
                "mp4", "matroska", "webm", "ipod", "mp3", "wav", "flac", "opus",
            )),
        )

    def media(self, *streams, duration=6.015, origin=1.4, filename=None):
        return MediaInfo(
            MediaFormat(
                filename=str(filename or self.identity.path), format_name="matroska",
                duration=duration, start_time=origin,
            ),
            streams,
        )

    def source(self, *streams):
        return build_edit_source(self.identity, self.media(*streams))

    def request(self, *streams, extension=".mp4", **options):
        return EditRequest(
            self.source(*streams), TrimRange(100, 4000),
            self.root / ("edited" + extension), **options,
        )

    def test_audio_video_mapping_and_omissions(self):
        source = self.source(
            audio(5), MediaStream(8, "subtitle", "ass"), video(3), audio(1, "opus"),
            video(7, "mjpeg", attached_pic=True), MediaStream(9, "attachment"),
        )
        self.assertEqual(source.duration_ms, 6015)
        self.assertEqual(source.start_time_seconds, 1.4)
        self.assertEqual(source.video_track, EditTrack(3, "video", "h264"))
        self.assertEqual([track.index for track in source.audio_tracks], [1, 5])
        self.assertEqual([track.index for track in source.omitted_tracks], [7, 8, 9])
        self.assertEqual([track.index for track in source.retained_tracks], [3, 1, 5])

    def test_uneditable_sources_rejected(self):
        for streams in (
            (), (video(1), video(2)), (video(0, attached_pic=True),),
            (video(), audio(0)), (video(-1),), (audio(1, None),),
            (MediaStream(0, "video", "h264"),),
        ):
            with self.subTest(streams=streams), self.assertRaises(ValidationError):
                self.source(*streams)
        with self.assertRaisesRegex(ValidationError, "known positive duration"):
            build_edit_source(self.identity, self.media(video(), duration=None))
        with self.assertRaisesRegex(ValidationError, "does not belong"):
            build_edit_source(self.identity, self.media(video(), filename=self.root / "other.mp4"))
        image = self.root / "cover.png"
        image.write_bytes(b"image")
        image_id = capture_source_identity(image)
        with self.assertRaisesRegex(ValidationError, "Still-image"):
            build_edit_source(image_id, self.media(video(), filename=image_id.path))

    def test_source_changes_before_probe_and_export(self):
        request = self.request(video(), audio())
        self.input.write_bytes(b"changed size and content")
        with self.assertRaisesRegex(ValidationError, "source changed"):
            build_edit_source(self.identity, self.media(video()))
        with self.assertRaisesRegex(ValidationError, "source changed"):
            validate_edit_request(request)

    def test_source_removed(self):
        self.input.unlink()
        with self.assertRaisesRegex(ValidationError, "no longer available"):
            verify_source_identity(self.identity)

    def test_source_replaced_same_length_and_timestamp(self):
        replacement = self.root / "new.mkv"
        replacement.write_bytes(b"switch")
        os.utime(replacement, ns=(self.identity.modified_ns, self.identity.modified_ns))
        replacement.replace(self.input)
        with self.assertRaisesRegex(ValidationError, "source changed"):
            verify_source_identity(self.identity)

    def test_rejects_incomplete_empty_linked_and_directory_sources(self):
        empty = self.root / "empty.mp4"
        empty.touch()
        stage = self.root / ".xenon-direct-abcdefgh"
        stage.mkdir()
        partial = stage / "file.mp4"
        partial.write_bytes(b"unfinished")
        for path in (empty, self.root, partial, Path("clip.mkv")):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                capture_source_identity(path)

        original_lstat = Path.lstat

        def lstat(path):
            if path == self.root:
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                )
            return original_lstat(path)

        with patch.object(Path, "lstat", lstat), self.assertRaisesRegex(ValidationError, "Linked paths"):
            capture_source_identity(self.input)

    def test_precise_preserves_all_audio_tracks(self):
        request = self.request(video(), audio(1), audio(2, "opus"))
        plan = resolve_edit_plan(request, self.capabilities)
        self.assertIs(plan.request, request)
        self.assertEqual((plan.muxer, plan.video_encoder, plan.audio_encoder),
                         ("mp4", "libx264", "aac"))
        self.assertFalse(plan.is_approximate)
        self.assertFalse(request.output_path.exists())
        self.assertEqual(self.input.read_bytes(), b"source")

    def test_copy_only_for_compatible_streams(self):
        request = self.request(video(), audio(), mode=EditExportMode.STREAM_COPY)
        plan = resolve_edit_plan(request, self.capabilities)
        self.assertEqual((plan.muxer, plan.video_encoder, plan.audio_encoder),
                         ("mp4", None, None))
        self.assertTrue(plan.is_approximate)

        request = self.request(video(), audio(1, "opus"), mode=EditExportMode.STREAM_COPY)
        with self.assertRaisesRegex(ValidationError, "Stream copy is incompatible"):
            resolve_edit_plan(request, self.capabilities)

    def test_precise_unavailable_no_silent_fallback(self):
        request = self.request(video(), audio())
        missing_encoder = replace(self.capabilities, encoders=tuple(
            encoder for encoder in self.capabilities.encoders if encoder.name != "libx264"
        ))
        with self.assertRaisesRegex(ValidationError, "'libx264' is unavailable"):
            resolve_edit_plan(request, missing_encoder)
        with self.assertRaisesRegex(ValidationError, "output format is unavailable"):
            resolve_edit_plan(request, replace(self.capabilities, muxers=()))

    def test_audio_only_and_format_limits(self):
        request = self.request(audio(0, "flac"), extension=".flac")
        plan = resolve_edit_plan(request, self.capabilities)
        self.assertEqual((plan.muxer, plan.video_encoder, plan.audio_encoder),
                         ("flac", None, "flac"))

        multi = self.request(audio(0, "aac"), audio(1, "opus"), extension=".mka")
        self.assertEqual(resolve_edit_plan(multi, self.capabilities).muxer, "matroska")
        for request in (
            self.request(audio(0), audio(1), extension=".mp3"),
            self.request(video(), audio(), extension=".wav"),
            self.request(audio(0), extension=".mp4"),
            self.request(video(), extension=".exe"),
        ):
            with self.subTest(request=request), self.assertRaises(ValidationError):
                resolve_edit_plan(request, self.capabilities)

    def test_omission_requires_explicit_permission(self):
        request = self.request(video(), audio(), MediaStream(2, "subtitle", "ass"))
        with self.assertRaisesRegex(ValidationError, "Confirm that unsupported streams"):
            resolve_edit_plan(request, self.capabilities)
        approved = replace(request, acknowledge_omitted_tracks=True)
        self.assertEqual(resolve_edit_plan(approved, self.capabilities).muxer, "mp4")

    def test_destination_validation_and_replacement(self):
        request = self.request(video(), audio())
        for destination in (self.input, self.root, self.root / "missing" / "x.mp4",
                            Path("x.mp4")):
            with self.subTest(destination=destination), self.assertRaises(ValidationError):
                validate_edit_request(replace(request, output_path=destination, overwrite=True))
        request.output_path.write_bytes(b"existing")
        with self.assertRaisesRegex(ValidationError, "already exists"):
            validate_edit_request(request)
        validate_edit_request(replace(request, overwrite=True))
        self.assertEqual(request.output_path.read_bytes(), b"existing")

    def test_staged_and_linked_destinations_rejected(self):
        request = self.request(video(), audio())
        stage = self.root / ".xenon-direct-abcdefgh"
        stage.mkdir()
        with self.assertRaisesRegex(ValidationError, "Incomplete downloads"):
            validate_edit_request(replace(request, output_path=stage / "clip.mp4"))

        other = self.root / "linked"
        other.mkdir()
        original_lstat = Path.lstat

        def lstat(path):
            if path == other:
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
                )
            return original_lstat(path)

        with patch.object(Path, "lstat", lstat), self.assertRaisesRegex(ValidationError, "Linked paths"):
            validate_edit_request(replace(request, output_path=other / "clip.mp4"))

    def test_hard_link_cannot_overwrite_source(self):
        request = self.request(video())
        try:
            os.link(self.input, request.output_path)
        except OSError:
            self.skipTest("Hard links unavailable in test filesystem")
        # Creating a hard link can change the source's ctime. Capture the
        # already-linked file to exercise alias rejection independently.
        self.identity = capture_source_identity(self.input)
        request = self.request(video())
        with self.assertRaisesRegex(ValidationError, "original file cannot be overwritten"):
            validate_edit_request(replace(request, overwrite=True))
        self.assertEqual(self.input.read_bytes(), b"source")

    def test_bad_track_and_mode_cannot_be_planned(self):
        request = self.request(video(), audio())
        invalid = replace(request.source, audio_tracks=(EditTrack(0, "audio", "aac"),))
        with self.assertRaisesRegex(ValidationError, "Duplicate source track"):
            resolve_edit_plan(replace(request, source=invalid), self.capabilities)
        with self.assertRaisesRegex(ValidationError, "Unknown editor export mode"):
            resolve_edit_plan(replace(request, mode="precise"), self.capabilities)
