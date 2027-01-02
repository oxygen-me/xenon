"""Arranged export planning, bounded commands, cancellation and safe publication."""

from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from xenon.features.editing.domain.models import EditExportMode, SequenceEditRequest, TrimRange
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.features.editing.execution.engine import EditEngine
from xenon.features.editing.execution.sequence import (
    RenderInterval, build_concat_command, build_interval_command, render_intervals,
)
from xenon.features.editing.execution.transaction import EditOutputTransaction
from xenon.features.editing.validation.export import resolve_edit_plan
from xenon.features.editing.validation.source import build_edit_source, capture_source_identity
from xenon.infrastructure.media.ffmpeg.progress import FFmpegProgress
from xenon.shared.errors import (
    FFmpegVerificationError, FileOperationError, OperationCancelledError, ValidationError,
)
from xenon.shared.media.capabilities import CodecCapability, CodecType, FFmpegCapabilities, FormatCapability
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream


def codec(name, kind):
    return CodecCapability(name, kind, "", "")


def fmt(name):
    return FormatCapability((name,), "")


class TestSequenceExport(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        if os.name != "nt":
            lexical = patch("xenon.shared.files.validation.validate_local_path")
            lexical.start()
            self.addCleanup(lexical.stop)
        self.input = self.root / "source clip.mkv"
        self.input.write_bytes(b"original")
        self.output = self.root / "arranged.mkv"
        self.streams = (
            VideoStream(2, "video", "h264", width=64, height=64, frame_rate=10),
            AudioStream(4, "audio", "aac", sample_rate=48000, channels=1),
            AudioStream(7, "audio", "aac", sample_rate=44100, channels=2),
        )
        self.media = MediaInfo(MediaFormat(str(self.input), "matroska", duration=6), self.streams)
        self.source = build_edit_source(capture_source_identity(self.input), self.media)
        self.track = ClipTrack(6000, (
            TimelineClip(TrimRange(4000, 6000), 500),
            TimelineClip(TrimRange(1000, 2000), 3000),
            TimelineClip(TrimRange(2000, 3000), 4000),
        ))
        self.request = SequenceEditRequest(self.source, self.track, self.output)
        intermediate_codecs = (codec("ffv1", CodecType.VIDEO), codec("pcm_s32le", CodecType.AUDIO))
        self.capabilities = FFmpegCapabilities(
            encoders=(codec("libx264", CodecType.VIDEO), codec("aac", CodecType.AUDIO), *intermediate_codecs),
            decoders=intermediate_codecs,
            muxers=(fmt("matroska"), fmt("nut")),
            demuxers=(fmt("nut"), fmt("concat")),
        )
        self.intermediate_streams = (
            VideoStream(0, "video", "ffv1", width=64, height=64, pixel_format="yuv420p", aspect_ratio="1:1"),
            AudioStream(1, "audio", "pcm_s32le", sample_rate=48000, channels=1, channel_layout="mono"),
            AudioStream(2, "audio", "pcm_s32le", sample_rate=44100, channels=2, channel_layout="stereo"),
        )

    def test_arrangement_is_coalesced_and_gaps_are_explicit(self):
        self.assertEqual(render_intervals(EditTimeline.from_source(self.source, self.track)), (
            RenderInterval(0, 500, None),
            RenderInterval(500, 2000, TrimRange(4000, 6000)),
            RenderInterval(2500, 500, None),
            RenderInterval(3000, 2000, TrimRange(1000, 3000)),
        ))
        self.assertEqual(self.request.duration_ms, 5000)

    def test_legacy_renderer_rejects_independent_arrangement(self):
        timeline = EditTimeline.from_source(self.source, self.track)
        selected = timeline.lane(LaneKind.AUDIO).clips[0]
        detached = timeline.unlink(selected.clip_id).move(selected.clip_id, 0)
        with self.assertRaisesRegex(ValidationError, "separate-lane rendering"):
            render_intervals(detached)

    def test_invalid_sequence_requests_and_missing_capabilities(self):
        for request in (
            replace(self.request, track=ClipTrack(6000, ())),
            replace(self.request, track=ClipTrack(7000, self.track.clips)),
            replace(self.request, mode=EditExportMode.STREAM_COPY),
            replace(self.request, output_path=self.input, overwrite=True),
        ):
            with self.subTest(request=request), self.assertRaises(ValidationError):
                resolve_edit_plan(request, self.capabilities)
        for capabilities in (
            replace(self.capabilities, demuxers=(fmt("nut"),)),
            replace(self.capabilities, muxers=(fmt("matroska"),)),
            replace(self.capabilities, decoders=()),
            replace(self.capabilities, encoders=self.capabilities.encoders[:-1]),
        ):
            with self.subTest(capabilities=capabilities), self.assertRaises(ValidationError):
                resolve_edit_plan(self.request, capabilities)

    def test_commands_have_fixed_maps_and_local_safe_inputs(self):
        plan = resolve_edit_plan(self.request, self.capabilities)
        gap, clip, *_ = render_intervals(EditTimeline.from_source(self.source, self.track))
        intermediate = self.root / "segment-00000001.nut"
        args = build_interval_command(Path("ffmpeg"), plan, clip, intermediate)
        self.assertEqual(args[args.index("-ss")+1], "4.000")
        self.assertEqual(args[args.index("-i")+1], str(self.input))
        self.assertEqual(args[args.index("-t")+1], "2.000")
        self.assertEqual([args[i+1] for i, arg in enumerate(args) if arg == "-map"], ["0:2", "0:4", "0:7"])
        self.assertIn("pcm_s32le", args)
        self.assertIn("ffv1", args)
        self.assertIn("-n", args)
        self.assertNotIn("-y", args)
        args = build_interval_command(Path("ffmpeg"), plan, gap, self.root / "gap.nut", template=intermediate)
        self.assertNotIn("-ss", args)
        self.assertEqual(args[args.index("-i")+1], str(intermediate))
        self.assertIn("drawbox=color=black", args[args.index("-vf")+1])
        self.assertIn("volume=0", args[args.index("-af")+1])
        manifest = self.root / "sequence.ffconcat"
        args = build_concat_command(Path("ffmpeg"), plan, manifest, self.output)
        self.assertEqual(args[args.index("-safe")+1], "1")
        self.assertEqual(args[args.index("-protocol_whitelist")+1], "file")
        self.assertEqual(args[args.index("-t")+1], "5.000")
        self.assertEqual([args[i+1] for i, arg in enumerate(args) if arg == "-map"], ["0:0", "0:1", "0:2"])
        self.assertIn("libx264", args)

    def fake_engine(self):
        locator, discovery, probe, runner = Mock(), Mock(), Mock(), Mock()
        locator.locate.return_value = SimpleNamespace(ffmpeg_path=Path("ffmpeg"), ffprobe_path=Path("ffprobe"))
        discovery.discover_executable.return_value = self.capabilities
        def inspect(executable, path, **kwargs):
            if path == self.input:
                return self.media
            if path.suffix == ".nut":
                return MediaInfo(MediaFormat(str(path), "nut", duration=1.0), self.intermediate_streams)
            return MediaInfo(MediaFormat(str(path), "matroska", duration=5), self.streams)
        probe.probe_executable.side_effect = inspect
        engine = EditEngine(locator, discovery=discovery, probe_engine=probe, process_runner=runner)
        return engine, runner, probe

    def test_staged_manifest_order_progress_and_publication(self):
        engine, runner, probe = self.fake_engine()
        self.output.write_bytes(b"previous")
        request = replace(self.request, overwrite=True)
        calls = []
        def run(args, **kwargs):
            self.assertEqual(self.output.read_bytes(), b"previous")
            stage = Path(args[-1])
            calls.append(stage.name)
            if stage.suffix == ".mkv":
                manifest = Path(args[args.index("-i")+1])
                self.assertEqual(manifest.read_text().splitlines(), [
                    "ffconcat version 1.0",
                    "file segment-00000000.nut", "duration 0.500",
                    "file segment-00000001.nut", "duration 2.000",
                    "file segment-00000002.nut", "duration 0.500",
                    "file segment-00000003.nut", "duration 2.000",
                ])
            stage.write_bytes(b"complete")
            kwargs["on_progress"](FFmpegProgress(output_time=999))
        runner.run.side_effect = run
        progress, details = [], []
        result = engine.export(request, on_progress=progress.append, on_detail=details.append)
        self.assertEqual(calls, ["segment-00000001.nut", "segment-00000003.nut",
                                 "segment-00000000.nut", "segment-00000002.nut", "output.mkv"])
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 95)
        self.assertEqual(details[-1], "Verifying export...")
        self.assertEqual(result.requested_track, self.track)
        self.assertIsNone(result.requested_range)
        self.assertEqual(result.output_duration_ms, 5000)
        self.assertEqual(self.output.read_bytes(), b"complete")
        self.assertEqual(self.input.read_bytes(), b"original")
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_contiguous_arrangement_uses_existing_precise_trim_without_intermediates(self):
        track = ClipTrack.from_trim(6000, TrimRange(1000, 6000)).split_at(1200).split_at(3500)
        request = replace(self.request, track=track)
        self.assertEqual(track.single_source_range(), TrimRange(1000, 6000))
        self.assertIsNone(self.track.single_source_range())
        capabilities = replace(self.capabilities, encoders=self.capabilities.encoders[:2],
                               decoders=(), muxers=(fmt("matroska"),), demuxers=())
        self.assertIs(resolve_edit_plan(request, capabilities).request, request)
        self.capabilities = capabilities
        engine, runner, _ = self.fake_engine()
        def run(args, **kwargs):
            self.assertEqual(args[args.index("-ss")+1], "1.000")
            self.assertEqual(args[args.index("-t")+1], "5.000")
            self.assertNotIn("ffv1", args)
            Path(args[-1]).write_bytes(b"complete")
        runner.run.side_effect = run
        result = engine.export(request)
        self.assertEqual(runner.run.call_count, 1)
        self.assertEqual(result.requested_track, track)
        self.assertIsNone(result.requested_range)
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_cancelled_interval_or_concat_keeps_previous_output(self):
        for cancel_on_concat in (False, True):
            with self.subTest(cancel_on_concat=cancel_on_concat):
                engine, runner, _ = self.fake_engine()
                self.output.write_bytes(b"previous")
                cancelled = False
                def run(args, **kwargs):
                    nonlocal cancelled
                    path = Path(args[-1])
                    path.write_bytes(b"partial")
                    if not cancel_on_concat or path.suffix == ".mkv":
                        cancelled = True
                runner.run.side_effect = run
                with self.assertRaises(OperationCancelledError):
                    engine.export(replace(self.request, overwrite=True), is_cancelled=lambda: cancelled)
                self.assertEqual(runner.run.call_count, 5 if cancel_on_concat else 1)
                self.assertEqual(self.output.read_bytes(), b"previous")
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_intermediate_parameter_change_or_final_failure_never_publishes(self):
        for changed_intermediate in (True, False):
            with self.subTest(changed_intermediate=changed_intermediate):
                engine, runner, probe = self.fake_engine()
                self.output.write_bytes(b"previous")
                runner.run.side_effect = lambda args, **kw: Path(args[-1]).write_bytes(b"bytes")
                original_inspect = probe.probe_executable.side_effect
                def inspect(executable, path, **kwargs):
                    media = original_inspect(executable, path, **kwargs)
                    if changed_intermediate and path.name == "segment-00000003.nut":
                        return replace(media, streams=(replace(media.streams[0], width=128), *media.streams[1:]))
                    if not changed_intermediate and path.name == "output.mkv":
                        return replace(media, streams=media.streams[:-1])
                    return media
                probe.probe_executable.side_effect = inspect
                with self.assertRaises(FFmpegVerificationError):
                    engine.export(replace(self.request, overwrite=True))
                self.assertEqual(self.output.read_bytes(), b"previous")
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_intermediate_replacement_is_detected_before_concat(self):
        engine, runner, _ = self.fake_engine()
        template = None
        def run(args, **kwargs):
            nonlocal template
            path = Path(args[-1])
            path.write_bytes(b"bytes")
            if template is None:
                template = path
            elif path.name == "segment-00000003.nut":
                template.write_bytes(b"changed")
        runner.run.side_effect = run
        with self.assertRaises(FileOperationError):
            engine.export(self.request)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_auxiliary_staging_checks_and_cleanup(self):
        with EditOutputTransaction(self.request) as transaction:
            path = transaction.reserve_auxiliary("segment-00000000.nut")
            path.write_bytes(b"segment")
            transaction.capture_auxiliary(path)
            for name in ("../escape", "C:escape", "sub/file", "sub\\file", path.name, transaction.path.name):
                with self.subTest(name=name), self.assertRaises(FileOperationError):
                    transaction.reserve_auxiliary(name)
        self.assertFalse(path.parent.exists())
