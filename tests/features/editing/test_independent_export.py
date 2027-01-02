"""Independent export policy, exact lane inputs and safe staged publication."""

from dataclasses import replace
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests.features.editing.test_sequence_export import codec, fmt
from xenon.features.editing.domain.models import EditExportMode, TimelineEditRequest, TrimRange
from xenon.features.editing.domain.composition import plan_timeline
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind, TimelineSource
from xenon.features.editing.execution.engine import EditEngine
from xenon.features.editing.execution.service import EditService
from xenon.features.editing.execution.independent import build_lane_concat_command, build_lane_interval_command
from xenon.features.editing.validation.export import available_timeline_formats, resolve_edit_plan
from xenon.features.editing.validation.source import build_edit_source, capture_source_identity
from xenon.infrastructure.media.ffmpeg.progress import FFmpegProgress
from xenon.shared.errors import FFmpegVerificationError, FileOperationError, OperationCancelledError, ValidationError
from xenon.shared.media.capabilities import CodecType, FFmpegCapabilities
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream
from xenon.shared.tasks.scheduling import TaskCategory

VIDEO, AUDIO = LaneKind.VIDEO, LaneKind.AUDIO


class TestIndependentExport(unittest.TestCase):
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
        self.output = self.root / "timeline.mkv"
        self.streams = (
            VideoStream(2, "video", "h264", width=64, height=64, frame_rate=10),
            AudioStream(4, "audio", "aac", sample_rate=48000, channels=1),
            AudioStream(7, "audio", "aac", sample_rate=44100, channels=2),
        )
        self.media = MediaInfo(MediaFormat(str(self.input), "matroska", duration=6), self.streams)
        self.source = build_edit_source(capture_source_identity(self.input), self.media)
        self.linked = EditTimeline.from_source(self.source)
        self.video_id = self.linked.lane(VIDEO).clips[0].clip_id
        self.audio_id = self.linked.lane(AUDIO).clips[0].clip_id
        self.timeline = self.linked.unlink(self.audio_id).move(self.audio_id, 500)
        self.request = TimelineEditRequest(self.source, self.timeline, self.output)
        intermediate = (codec("ffv1", CodecType.VIDEO), codec("pcm_s32le", CodecType.AUDIO))
        self.capabilities = FFmpegCapabilities(
            encoders=(codec("libx264", CodecType.VIDEO), codec("aac", CodecType.AUDIO),
                      codec("flac", CodecType.AUDIO), codec("pcm_s16le", CodecType.AUDIO), *intermediate),
            decoders=intermediate,
            muxers=(fmt("matroska"), fmt("nut"), fmt("wav"), fmt("mp4")),
            demuxers=(fmt("nut"), fmt("concat")),
        )
        self.video_intermediate = (
            VideoStream(0, "video", "ffv1", width=64, height=64, pixel_format="yuv420p", aspect_ratio="1:1"),
        )
        self.audio_intermediate = (
            AudioStream(0, "audio", "pcm_s32le", sample_rate=48000, channels=1, channel_layout="mono"),
            AudioStream(1, "audio", "pcm_s32le", sample_rate=44100, channels=2, channel_layout="stereo"),
        )

    def fake_engine(self, *, output_streams=None, duration=6.5):
        locator, discovery, probe, runner = Mock(), Mock(), Mock(), Mock()
        locator.locate.return_value = SimpleNamespace(ffmpeg_path=Path("ffmpeg"), ffprobe_path=Path("ffprobe"))
        discovery.discover_executable.return_value = self.capabilities
        def inspect(executable, path, **kwargs):
            if path == self.input:
                return self.media
            if path.suffix == ".nut":
                if path.name.startswith("video-"):
                    streams = self.video_intermediate
                elif path.name.startswith("audio-"):
                    streams = self.audio_intermediate
                else:
                    streams = self.video_intermediate + tuple(
                        replace(stream, index=stream.index + 1) for stream in self.audio_intermediate
                    )
                return MediaInfo(MediaFormat(str(path), "nut", duration=1.0), streams)
            streams = self.streams if output_streams is None else output_streams
            return MediaInfo(MediaFormat(str(path), "matroska", duration=duration), streams)
        probe.probe_executable.side_effect = inspect
        return EditEngine(locator, discovery=discovery, probe_engine=probe, process_runner=runner), runner, probe

    def test_output_policy_and_source_binding(self):
        plan = resolve_edit_plan(self.request, self.capabilities)
        self.assertIs(plan.request, self.request)
        self.assertEqual((plan.video_encoder, plan.audio_encoder), ("libx264", "aac"))
        self.assertEqual(self.request.duration_ms, 6500)
        audio_only = self.timeline.remove(self.video_id, ripple=False)
        video_only = self.timeline.remove(self.audio_id, ripple=False)
        plan = resolve_edit_plan(replace(self.request, timeline=audio_only, output_path=self.root / "audio.mka"),
                                 self.capabilities)
        self.assertEqual((plan.video_encoder, plan.audio_encoder), (None, "flac"))
        self.assertIn(".mka", available_timeline_formats(audio_only, self.capabilities))
        self.assertNotIn(".wav", available_timeline_formats(audio_only, self.capabilities))
        self.assertNotIn(".mp4", available_timeline_formats(audio_only, self.capabilities))
        plan = resolve_edit_plan(replace(self.request, timeline=video_only), self.capabilities)
        self.assertEqual((plan.video_encoder, plan.audio_encoder), ("libx264", None))

    def test_reject_unsupported_or_ambiguous_timeline_before_execution(self):
        other = TimelineSource(replace(self.source, identity=replace(self.source.identity, path=self.root / "other.mkv")))
        two_sources = replace(self.timeline, sources=self.timeline.sources + (other,))
        empty = self.timeline.remove(self.video_id, ripple=False).remove(self.audio_id, ripple=False)
        for request in (
            replace(self.request, source=replace(self.source, duration_ms=6001)),
            replace(self.request, timeline=two_sources),
            replace(self.request, timeline=empty),
            replace(self.request, mode=EditExportMode.STREAM_COPY),
            replace(self.request, output_path=self.input, overwrite=True),
            replace(self.request, timeline=self.timeline.remove(self.video_id, ripple=False), output_path=self.root / "out.wav"),
            replace(self.request, timeline=self.timeline.remove(self.audio_id, ripple=False), output_path=self.root / "out.mka"),
        ):
            with self.subTest(request=request), self.assertRaises(ValidationError):
                resolve_edit_plan(request, self.capabilities)
        for caps in (
            replace(self.capabilities, decoders=()),
            replace(self.capabilities, demuxers=(fmt("nut"),)),
            replace(self.capabilities, muxers=(fmt("matroska"),)),
        ):
            with self.subTest(caps=caps), self.assertRaises(ValidationError):
                resolve_edit_plan(self.request, caps)

    def test_each_lane_command_maps_only_its_own_streams(self):
        plan = resolve_edit_plan(self.request, self.capabilities)
        video, audio = plan_timeline(self.timeline).lanes
        executable = Path("ffmpeg")
        destination = self.root / "clip.nut"
        def maps(args):
            return [args[i+1] for i, item in enumerate(args) if item == "-map"]
        args = build_lane_interval_command(executable, plan, VIDEO, video.intervals[0], destination)
        self.assertEqual(maps(args), ["0:2"])
        self.assertIn("ffv1", args)
        self.assertNotIn("-c:a", args)
        self.assertEqual(args[args.index("-ss")+1], "0.000")
        args = build_lane_interval_command(executable, plan, AUDIO, audio.intervals[1], destination)
        self.assertEqual(maps(args), ["0:4", "0:7"])
        self.assertIn("pcm_s32le", args)
        self.assertNotIn("-c:v", args)
        self.assertEqual(args[args.index("-t")+1], "6.000")
        args = build_lane_interval_command(executable, plan, VIDEO, video.intervals[-1], destination,
                                           template=self.root / "video-template.nut")
        self.assertEqual(maps(args), ["0:0"])
        self.assertIn("drawbox=color=black", args[args.index("-vf")+1])
        self.assertIn("loop=loop=-1:size=1", args[args.index("-vf")+1])
        self.assertEqual(args[args.index("-t")+1], "0.500")
        self.assertNotIn("-ss", args)
        args = build_lane_interval_command(executable, plan, AUDIO, audio.intervals[0], destination,
                                           template=self.root / "audio-template.nut")
        self.assertEqual(maps(args), ["0:0", "0:1"])
        self.assertIn("volume=0", args[args.index("-af")+1])
        manifests = ((VIDEO, self.root / "video.ffconcat"), (AUDIO, self.root / "audio.ffconcat"))
        args = build_lane_concat_command(executable, plan, manifests, self.output)
        self.assertEqual(maps(args), ["0:0", "1:0", "1:1"])
        self.assertEqual(args.count("-safe"), 2)
        self.assertEqual(args.count("-protocol_whitelist"), 2)
        self.assertEqual(args[args.index("-t")+1], "6.500")
        self.assertIn("-n", args)
        self.assertNotIn("-y", args)
        self.assertNotIn("-shortest", args)
        with self.assertRaises(ValidationError):
            build_lane_concat_command(executable, plan, manifests[:1], self.output)

    def test_separate_manifests_output_order_and_result_snapshot(self):
        engine, runner, _ = self.fake_engine()
        self.output.write_bytes(b"previous")
        calls = []
        def run(args, **kwargs):
            self.assertEqual(self.output.read_bytes(), b"previous")
            path = Path(args[-1])
            calls.append(path.name)
            if path.suffix == ".mkv":
                manifests = [Path(args[i+1]) for i, item in enumerate(args) if item == "-i"]
                self.assertEqual([manifest.name for manifest in manifests], ["video.ffconcat", "audio.ffconcat"])
                self.assertEqual(manifests[0].read_text().splitlines(), [
                    "ffconcat version 1.0", "file video-segment-00000000.nut", "duration 6.000",
                    "file video-segment-00000001.nut", "duration 0.500",
                ])
                self.assertEqual(manifests[1].read_text().splitlines(), [
                    "ffconcat version 1.0", "file audio-segment-00000000.nut", "duration 0.500",
                    "file audio-segment-00000001.nut", "duration 6.000",
                ])
            path.write_bytes(b"rendered")
            kwargs["on_progress"](FFmpegProgress(output_time=999))
        runner.run.side_effect = run
        progress, details = [], []
        result = engine.export(replace(self.request, overwrite=True), on_progress=progress.append, on_detail=details.append)
        self.assertEqual(calls, ["video-segment-00000000.nut", "video-segment-00000001.nut",
                                 "audio-segment-00000001.nut", "audio-segment-00000000.nut", "output.mkv"])
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 95)
        self.assertEqual(details[-1], "Verifying export...")
        self.assertIs(result.requested_timeline, self.timeline)
        self.assertIsNone(result.requested_track)
        self.assertIsNone(result.requested_range)
        self.assertEqual(result.output_duration_ms, 6500)
        self.assertEqual(self.output.read_bytes(), b"rendered")
        self.assertEqual(self.input.read_bytes(), b"original")
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_cancel_or_tamper_keeps_original_output_and_cleans_stage(self):
        for cancel_at in (1, 3, 5, None):
            with self.subTest(cancel_at=cancel_at):
                engine, runner, _ = self.fake_engine()
                self.output.write_bytes(b"previous")
                cancelled = False
                count = 0
                def run(args, **kwargs):
                    nonlocal cancelled, count
                    count += 1
                    path = Path(args[-1])
                    path.write_bytes(b"rendered")
                    if count == cancel_at:
                        cancelled = True
                    if cancel_at is None and path.suffix == ".mkv":
                        (path.parent / "audio-segment-00000001.nut").write_bytes(b"altered during composition")
                runner.run.side_effect = run
                with self.assertRaises(OperationCancelledError if cancel_at is not None else FileOperationError):
                    engine.export(replace(self.request, overwrite=True), is_cancelled=lambda: cancelled)
                self.assertEqual(self.output.read_bytes(), b"previous")
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_short_or_missing_lane_cannot_publish(self):
        for streams in (
            self.streams[:-1],
            (self.streams[0], replace(self.streams[1], duration=2.0), self.streams[2]),
            (replace(self.streams[0], duration=2.0), *self.streams[1:]),
        ):
            with self.subTest(streams=streams):
                engine, runner, _ = self.fake_engine(output_streams=streams)
                runner.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"rendered")
                self.output.write_bytes(b"previous")
                with self.assertRaises(FFmpegVerificationError):
                    engine.export(replace(self.request, overwrite=True))
                self.assertEqual(self.output.read_bytes(), b"previous")
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_timeline_submission_reserves_original_source_and_destination(self):
        engine, manager = Mock(), Mock()
        service = EditService(engine, manager)
        self.assertIs(service.submit(self.request), manager.submit.return_value)
        call = manager.submit.call_args
        self.assertIs(call.args[2], self.request)
        self.assertEqual(call.kwargs["category"], TaskCategory.EDITOR_EXPORT)
        self.assertEqual(call.kwargs["sources"], (self.input,))
        self.assertEqual(call.kwargs["destination"], self.output)

    def test_equivalent_linked_trim_keeps_optimized_path_and_snapshot(self):
        timeline = self.linked.split_at(self.video_id, 1500)
        self.capabilities = replace(self.capabilities, muxers=(fmt("matroska"),),
                                    encoders=self.capabilities.encoders[:2], decoders=(), demuxers=())
        engine, runner, _ = self.fake_engine(duration=6)
        runner.run.side_effect = lambda args, **kwargs: Path(args[-1]).write_bytes(b"trim")
        result = engine.export(replace(self.request, timeline=timeline))
        self.assertEqual(runner.run.call_count, 1)
        self.assertNotIn("ffv1", runner.run.call_args.args[0])
        self.assertIs(result.requested_timeline, timeline)
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_equivalent_linked_reorder_uses_combined_renderer(self):
        timeline = self.linked.split_at(self.video_id, 1500).reorder(self.video_id, 1)
        engine, runner, _ = self.fake_engine(duration=6)
        calls = []
        def run(args, **kwargs):
            path = Path(args[-1])
            calls.append(path.name)
            path.write_bytes(b"rendered")
        runner.run.side_effect = run
        result = engine.export(replace(self.request, timeline=timeline))
        self.assertEqual(calls, ["segment-00000000.nut", "segment-00000001.nut", "output.mkv"])
        self.assertIs(result.requested_timeline, timeline)
        self.assertIsNone(result.requested_track)

    def test_changed_original_source_is_rejected_before_rendering(self):
        engine, runner, _ = self.fake_engine()
        self.input.write_bytes(b"externally changed source")
        with self.assertRaises(ValidationError):
            engine.export(self.request)
        runner.run.assert_not_called()
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))
