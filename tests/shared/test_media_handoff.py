"""Local-file handoff eligibility and filesystem checks."""

import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.shared.errors import ValidationError
from xenon.shared.media.handoff import (
    HandoffTarget, direct_media_targets, inspected_can_convert, inspected_can_edit,
    committed_media_can_edit, validate_handoff_file, MediaBatchHandoff, validate_batch_handoff,
)
from xenon.shared.media.models import MediaFormat, MediaInfo, AudioStream, VideoStream


class TestMediaHandoff(unittest.TestCase):
    def test_direct_media_targets(self):
        for name, targets in (
            ("video.MKV", {HandoffTarget.INSPECT, HandoffTarget.CONVERT, HandoffTarget.EDIT}),
            ("audio.flac", {HandoffTarget.INSPECT, HandoffTarget.CONVERT, HandoffTarget.EDIT}),
            ("cover.png", {HandoffTarget.INSPECT}),
            ("code.ts", set()),
            ("cover.svg", set()),
            ("app.exe", set()),
            ("file.zip", set()),
            ("archive.mp4.exe", set()),
            ("extensionless", set()),
        ):
            with self.subTest(name=name):
                self.assertEqual(direct_media_targets(Path(name)), targets)

    def test_inspected_media_streams(self):
        for name, streams, expected in (
            ("clip.ts", (VideoStream(0, "video"),), True),
            ("music.mp3", (AudioStream(0, "audio"),), True),
            ("cover.png", (VideoStream(0, "video"),), False),
            ("cover.heic", (VideoStream(0, "video"),), False),
            ("cover.mkv", (VideoStream(0, "video", attached_pic=True),), False),
            ("empty.mp4", (), False),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    inspected_can_convert(Path(name), MediaInfo(MediaFormat(name), streams)),
                    expected,
                )

    def test_edit_inspection_hints(self):
        video = VideoStream(0, "video", "h264")
        audio = AudioStream(1, "audio", "aac")
        cover = VideoStream(0, "video", "mjpeg", attached_pic=True)
        for name, format_name, duration, streams, expected in (
            ("clip.ts", "mpegts", 10, (video, audio), True),
            ("clip.mkv", "matroska", 10, (video, VideoStream(2, "video", "vp9")), False),
            ("audio.m4a", "mov", 10, (cover, audio), True),
            ("cover.png", "png_pipe", 10, (video,), False),
            ("cover.custom", "image2", 10, (video,), False),
            ("clip.mkv", "matroska", None, (video,), False),
            ("clip.mkv", "matroska", float("nan"), (video,), False),
            ("clip.mkv", "matroska", 0.0001, (video,), False),
            ("clip.mkv", "matroska", 10, (VideoStream(0, "video"),), False),
            ("clip.mkv", "matroska", 10, (cover,), False),
        ):
            with self.subTest(name=name, duration=duration, streams=streams):
                info = MediaInfo(MediaFormat(name, format_name, duration=duration), streams)
                self.assertEqual(inspected_can_edit(Path(name), info), expected)
        self.assertTrue(committed_media_can_edit(Path("converted.ts")))
        self.assertFalse(committed_media_can_edit(Path("cover.png")))

    def test_invalid_non_local_path(self):
        for value in ("https://example.invalid/file.mp4", Path("relative.mp4"), None):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate_handoff_file(value)

    def test_regular_file_missing_directory_and_partial(self):
        # Windows lexical syntax is separately covered by test_local_paths.
        # On other hosts exercise the actual filesystem guards independently.
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            file = root / "clip.mp4"
            file.touch()
            staging = root / ".xenon-direct-abcdefgh"
            staging.mkdir()
            partial = staging / "clip.mp4"
            partial.touch()

            from contextlib import nullcontext
            syntax = (nullcontext() if os.name == "nt"
                      else patch("xenon.shared.files.validation.validate_local_path"))
            with syntax:
                validate_handoff_file(file)
                with self.assertRaises(FileNotFoundError):
                    validate_handoff_file(root / "missing.mp4")
                with self.assertRaises(ValidationError):
                    validate_handoff_file(root)
                with self.assertRaises(ValidationError):
                    validate_handoff_file(partial)

    def test_reparse_ancestor_rejected(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            original_lstat = Path.lstat

            def lstat(path):
                if path == root:
                    from types import SimpleNamespace
                    return SimpleNamespace(
                        st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                    )
                return original_lstat(path)

            with patch("xenon.shared.files.validation.validate_local_path"), patch.object(Path, "lstat", lstat):
                with self.assertRaisesRegex(ValidationError, "Linked paths"):
                    validate_handoff_file(root / "clip.mp4")

    def test_batch_shape_is_validated_before_filesystem_access(self):
        from xenon.shared.tasks.batches import MAX_BATCH_SIZE
        a, b = Path("first.mp4"), Path("second.mp4")
        for paths, target in (
            ((a,), HandoffTarget.CONVERT),
            ((a, b), HandoffTarget.EDIT),
            ((a, Path("FIRST.MP4")), HandoffTarget.CONVERT),
            ((a, "second.mp4"), HandoffTarget.CONVERT),
            ([a, b], HandoffTarget.CONVERT),
            (tuple(Path(f"{i}.mp4") for i in range(MAX_BATCH_SIZE + 1)), HandoffTarget.CONVERT),
        ):
            with self.subTest(paths=paths, target=target), patch(
                "xenon.shared.media.handoff.validate_handoff_file"
            ) as validate, self.assertRaises(ValidationError):
                validate_batch_handoff(MediaBatchHandoff(paths, target))
            validate.assert_not_called()

    def test_batch_file_validation_rejects_any_invalid_member(self):
        from contextlib import nullcontext
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            first, second = root / "first.mp4", root / "second.flac"
            first.touch()
            second.touch()
            image = root / "cover.png"
            image.touch()
            staging = root / ".xenon-direct-abcdefgh"
            staging.mkdir()
            partial = staging / "clip.mp4"
            partial.touch()
            syntax = (nullcontext() if os.name == "nt"
                      else patch("xenon.shared.files.validation.validate_local_path"))
            with syntax:
                validate_batch_handoff(MediaBatchHandoff((first, second), HandoffTarget.CONVERT))
                for invalid in (root / "missing.mp4", root, image, partial):
                    with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                        validate_batch_handoff(MediaBatchHandoff((first, invalid), HandoffTarget.CONVERT))
