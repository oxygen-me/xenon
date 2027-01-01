"""Trim command, output transaction, and worker regressions."""

from contextlib import nullcontext
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from xenon.features.editing.domain.models import EditExportMode, EditRequest, TrimRange
from xenon.features.editing.execution.command import build_trim_command
from xenon.features.editing.execution.engine import EditEngine
from xenon.features.editing.execution.service import EditService
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.features.editing.execution.transaction import EditOutputTransaction
from xenon.features.editing.execution.verification import verify_trim_output
from xenon.features.editing.validation.export import resolve_edit_plan
from xenon.features.editing.validation.source import capture_source_identity, build_edit_source
from xenon.features.library.application.scanning import discover_files
from xenon.infrastructure.media.ffmpeg.progress import FFmpegProgress
from xenon.shared.errors import (
    ValidationError, FileOperationError, FFmpegVerificationError, OperationCancelledError,
)
from xenon.shared.files.validation import validate_absolute_local_path
from xenon.shared.media.capabilities import (
    FFmpegCapabilities, FormatCapability, CodecCapability, CodecType,
)
from xenon.shared.media.models import AudioStream, VideoStream, MediaInfo, MediaFormat


class TestEditExecution(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        if os.name != "nt":
            for target in ("xenon.shared.files.validation.validate_local_path",
                           "xenon.features.library.application.scanning.validate_local_path"):
                patcher = patch(target)
                patcher.start()
                self.addCleanup(patcher.stop)
        self.input = self.root / "source.mkv"
        self.input.write_bytes(b"original")
        self.output = self.root / "export.mkv"
        self.streams = (
            VideoStream(2, "video", "h264", frame_rate=30),
            AudioStream(4, "audio", "aac"),
            AudioStream(7, "audio", "aac"),
        )
        self.media = MediaInfo(MediaFormat(str(self.input), "matroska", duration=6, start_time=2.5), self.streams)
        source = build_edit_source(capture_source_identity(self.input), self.media)
        self.request = EditRequest(source, TrimRange(1111, 3444), self.output)
        self.capabilities = FFmpegCapabilities(
            encoders=(CodecCapability("libx264", CodecType.VIDEO, "", ""),
                      CodecCapability("aac", CodecType.AUDIO, "", "")),
            muxers=(FormatCapability(("matroska",), ""),),
        )

    def test_command_precise_and_copy(self):
        for mode in EditExportMode:
            with self.subTest(mode=mode):
                request = replace(self.request, mode=mode)
                plan = resolve_edit_plan(request, self.capabilities)
                args = build_trim_command(Path("ffmpeg"), plan, self.output)
                self.assertLess(args.index("-ss"), args.index("-i"))
                self.assertEqual(args[args.index("-ss") + 1], "1.111")
                self.assertEqual(args[args.index("-t") + 1], "2.333")
                self.assertEqual([args[i+1] for i, value in enumerate(args) if value == "-map"],
                                 ["0:2", "0:4", "0:7"])
                self.assertIn("-n", args)
                self.assertNotIn("-y", args)
                self.assertEqual(args[args.index("-map_chapters")+1], "-1")
                if mode is EditExportMode.PRECISE:
                    self.assertIn("-accurate_seek", args)
                    self.assertIn("passthrough", args)
                    self.assertIn("libx264", args)
                else:
                    self.assertIn("copy", args)
                    self.assertNotIn("libx264", args)

    def test_stage_hidden_and_commit(self):
        with EditOutputTransaction(self.request) as transaction:
            transaction.check_ready()
            transaction.path.write_bytes(b"complete")
            with self.assertRaises(ValidationError):
                validate_absolute_local_path(transaction.path)
            files = list(discover_files([self.root], check_cancelled=lambda: None,
                                       on_error=lambda *args: self.fail(str(args)), include_non_media=True))
            self.assertEqual(files, [self.input])
            transaction.commit(transaction.capture_output())
        self.assertEqual(self.output.read_bytes(), b"complete")
        self.assertEqual(self.input.read_bytes(), b"original")
        self.assertFalse(transaction.path.parent.exists())

    def test_modified_or_new_destination_never_replaced(self):
        for existed in (False, True):
            with self.subTest(existed=existed):
                self.output.unlink(missing_ok=True)
                if existed:
                    self.output.write_bytes(b"prior")
                request = replace(self.request, overwrite=existed)
                with EditOutputTransaction(request) as transaction:
                    transaction.path.write_bytes(b"complete")
                    verified = transaction.capture_output()
                    self.output.write_bytes(b"changed during export")
                    with self.assertRaises((FileOperationError, ValidationError)):
                        transaction.commit(verified)
                self.assertEqual(self.output.read_bytes(), b"changed during export")
                self.assertFalse(transaction.path.parent.exists())

    def test_confirmed_destination_changed_before_worker_start(self):
        self.output.write_bytes(b"confirmed")
        info = self.output.stat()
        identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        request = replace(self.request, overwrite=True, expected_destination_identity=identity)
        self.output.write_bytes(b"changed after confirmation")
        with self.assertRaises((FileOperationError, ValidationError)):
            with EditOutputTransaction(request):
                self.fail("A different destination must not be replaced.")
        self.assertEqual(self.output.read_bytes(), b"changed after confirmation")

    def test_cancel_modified_stage_and_source(self):
        self.output.write_bytes(b"existing")
        request = replace(self.request, overwrite=True)
        with EditOutputTransaction(request) as transaction:
            transaction.path.write_bytes(b"complete")
            verified = transaction.capture_output()
            with self.assertRaises(OperationCancelledError):
                transaction.commit(verified, is_cancelled=lambda: True)
            transaction.path.write_bytes(b"modified staged output")
            with self.assertRaises(FileOperationError):
                transaction.commit(verified)
            verified = transaction.capture_output()
            self.input.write_bytes(b"changed source")
            with self.assertRaises(ValidationError):
                transaction.commit(verified)
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertFalse(transaction.path.parent.exists())

    def test_empty_stage_rejected_and_cleaned(self):
        with EditOutputTransaction(self.request) as transaction:
            transaction.path.touch()
            with self.assertRaises(FileOperationError):
                transaction.capture_output()
        self.assertFalse(self.output.exists())
        self.assertFalse(transaction.path.parent.exists())

    def test_output_verification(self):
        plan = resolve_edit_plan(self.request, self.capabilities)
        output = MediaInfo(MediaFormat(str(self.output), "matroska,webm", duration=2.35), self.streams)
        self.assertEqual(verify_trim_output(plan, self.media, output), 2350)
        for streams, format_name, duration in (
            (self.streams[:-1], "matroska", 2.35),
            (self.streams, "wav", 2.35),
            (self.streams, "matroska", 0),
            (self.streams, "matroska", 5),
            ((replace(self.streams[0], codec_name="vp9"), *self.streams[1:]), "matroska", 2.35),
        ):
            with self.subTest(format=format_name, duration=duration, streams=streams):
                with self.assertRaises(FFmpegVerificationError):
                    verify_trim_output(plan, self.media, MediaInfo(
                        MediaFormat(str(self.output), format_name, duration=duration), streams))
        copy = resolve_edit_plan(replace(self.request, mode=EditExportMode.STREAM_COPY), self.capabilities)
        self.assertEqual(verify_trim_output(copy, self.media, replace(
            output, format=replace(output.format, duration=3.55))), 3550)

    def test_engine_only_publishes_after_probe(self):
        locator, discovery, probe, runner = Mock(), Mock(), Mock(), Mock()
        locator.locate.return_value = SimpleNamespace(ffmpeg_path=Path("ffmpeg"), ffprobe_path=Path("ffprobe"))
        discovery.discover_executable.return_value = self.capabilities
        discovery.discover_muxers_executable.return_value = self.capabilities
        def execute(args, **kwargs):
            self.assertFalse(self.output.exists())
            Path(args[-1]).write_bytes(b"verified output")
            kwargs["on_progress"](FFmpegProgress(output_time=99))
        runner.run.side_effect = execute
        def inspect(executable, path, **kwargs):
            if path == self.input:
                return self.media
            self.assertFalse(self.output.exists())
            return MediaInfo(MediaFormat(str(path), "matroska", duration=2.34), self.streams)
        probe.probe_executable.side_effect = inspect
        engine = EditEngine(locator, discovery=discovery, probe_engine=probe, process_runner=runner)
        progress, details = [], []
        result = engine.export(self.request, on_progress=progress.append, on_detail=details.append)
        self.assertEqual(result.output_duration_ms, 2340)
        self.assertEqual(result.output_size, len(b"verified output"))
        self.assertEqual(progress, [95.0])
        self.assertEqual(details[-1], "Verifying export...")
        self.assertEqual(self.output.read_bytes(), b"verified output")
        self.assertEqual(self.input.read_bytes(), b"original")
        # A failed verification does not replace an output.
        probe.probe_executable.side_effect = [self.media, MediaInfo(
            MediaFormat(str(self.output), "matroska", duration=2.34), ())]
        runner.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"bad")
        with self.assertRaises(FFmpegVerificationError):
            engine.export(replace(self.request, overwrite=True))
        self.assertEqual(self.output.read_bytes(), b"verified output")
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_service_submits_shared_task(self):
        engine, manager = Mock(), Mock()
        service = EditService(engine, manager)
        service.submit(self.request)
        manager.submit.assert_called_once_with("Edit source.mkv", service._execute, self.request,
                                                    category=TaskCategory.EDITOR_EXPORT,
                                                    destination=self.request.output_path,
                                                    sources=(self.request.source.path,))
        context = Mock(is_cancelled=False)
        service._execute(context, self.request)
        args, kwargs = engine.export.call_args
        self.assertEqual(args, (self.request,))
        self.assertFalse(kwargs["is_cancelled"]())
        self.assertEqual(kwargs["on_progress"], context.report_progress)
        self.assertEqual(kwargs["on_detail"], context.report_detail)
