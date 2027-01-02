"""Real FFmpeg timing regressions using generated frames and calibration tones.

Use managed processes on Windows. On other hosts only, substitute the process
and lexical Windows path boundaries; media parsing, planning and publishing
remain the production implementation.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from xenon.features.editing.domain.adjustments import AudioAdjustment, CropRect, EditAdjustments, VideoAdjustment
from xenon.features.editing.domain.models import EditExportMode, EditRequest, SequenceEditRequest, TimelineEditRequest, TrimRange
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.features.editing.execution.engine import EditEngine
from xenon.features.editing.validation.source import build_edit_source, capture_source_identity
from xenon.infrastructure.media.ffmpeg.capability_parser import parse_codecs, parse_formats
from xenon.infrastructure.media.ffprobe.parser import parse_media_info
from xenon.shared.media.capabilities import FFmpegCapabilities


def run(args):
    return subprocess.run([str(arg) for arg in args], capture_output=True, check=True, timeout=60).stdout


class _Probe:
    def probe_executable(self, executable, path, **kwargs):
        return parse_media_info(json.loads(run([
            executable, "-v", "error", "-show_format", "-show_streams", "-of", "json", path,
        ])))


class _Discovery:
    def discover_executable(self, executable, **kwargs):
        return FFmpegCapabilities(
            encoders=parse_codecs(run([executable, "-hide_banner", "-encoders"]).decode()),
            decoders=parse_codecs(run([executable, "-hide_banner", "-decoders"]).decode()),
            muxers=parse_formats(run([executable, "-hide_banner", "-muxers"]).decode()),
            demuxers=parse_formats(run([executable, "-hide_banner", "-demuxers"]).decode()),
        )

    def discover_muxers_executable(self, executable, **kwargs):
        return FFmpegCapabilities(
            muxers=parse_formats(run([executable, "-hide_banner", "-muxers"]).decode()),
        )


class _Runner:
    def run(self, command, **kwargs):
        run(command)


class TestActualTrim(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        if os.name == "nt":
            from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegLocator
            locator = FFmpegLocator(self.root / "managed")
            installation = locator.locate()
            if installation is None:
                self.skipTest("FFmpeg/FFprobe not available on PATH")
            self.engine = EditEngine(locator)
            self.probe = self.engine._probe
        else:
            ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
            if not ffmpeg or not ffprobe:
                self.skipTest("FFmpeg/FFprobe not available on PATH")
            lexical = patch("xenon.shared.files.validation.validate_local_path")
            lexical.start()
            self.addCleanup(lexical.stop)
            installation = SimpleNamespace(ffmpeg_path=Path(ffmpeg), ffprobe_path=Path(ffprobe))
            locator = SimpleNamespace(locate=lambda: installation)
            self.probe = _Probe()
            self.engine = EditEngine(locator, discovery=_Discovery(), probe_engine=self.probe, process_runner=_Runner())
        self.ffmpeg, self.ffprobe = installation.ffmpeg_path, installation.ffprobe_path
        encoders = run([self.ffmpeg, "-hide_banner", "-encoders"]).decode()
        if "libx264" not in encoders or " aac " not in encoders:
            self.skipTest("Fixture requires libx264 and AAC")

    def inspect(self, path):
        return self.probe.probe_executable(self.ffprobe, path)

    def generate(self, *, offset=False, vfr=False, two_audio=False):
        path = self.root / "source.mp4"
        args = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=64x64:r=10:d=6,geq=lum='16+N*3':cb=128:cr=128",
            "-f", "lavfi", "-i", "aevalsrc=if(between(t\\,2\\,2.2)\\,0.5*sin(2*PI*1000*t)\\,0):s=48000:d=6",
            "-map", "0:v", "-map", "1:a",
        ]
        if two_audio:
            args += ["-map", "1:a"]
        if vfr:
            args += ["-vf", "select='not(mod(n,2))+not(mod(n,5))'", "-fps_mode", "vfr"]
        args += ["-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", "-g", "20", "-c:a", "aac"]
        if offset:
            args += ["-output_ts_offset", "2.5"]
        run([*args, path])
        return path

    def generate_independent(self, *, offset=False, vfr=False):
        path = self.root / "independent.mp4"
        args = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "lavfi", "-i", "nullsrc=s=64x64:r=10:d=6,geq=lum='16+N*3':cb=128:cr=128",
            "-f", "lavfi", "-i", r"aevalsrc=if(between(t\,2\,2.2)\,0.5*sin(2*PI*1000*t)\,0):s=48000:d=6",
            "-f", "lavfi", "-i", r"aevalsrc=if(between(t\,4.3\,4.5)\,0.5*sin(2*PI*700*t)\,0):s=44100:d=6",
            "-map", "0:v", "-map", "1:a", "-map", "2:a",
        ]
        if vfr:
            args += ["-vf", "select='not(mod(n,2))+not(mod(n,5))'", "-fps_mode", "vfr"]
        args += ["-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", "-g", "20", "-c:a", "aac"]
        if offset:
            args += ["-output_ts_offset", "2.5"]
        run([*args, path])
        return path

    def detached_timeline(self, path):
        source = build_edit_source(capture_source_identity(path), self.inspect(path))
        track = ClipTrack.from_trim(source.duration_ms, TrimRange(0, min(6000, source.duration_ms)))
        timeline = EditTimeline.from_source(source, track)
        return source, timeline.unlink(timeline.lane(LaneKind.AUDIO).clips[0].clip_id)

    def test_independent_audio_reorder_keeps_video_and_distinct_audio_streams(self):
        self.require_sequence_tools()
        path = self.generate_independent(offset=True, vfr=True)
        source, timeline = self.detached_timeline(path)
        audio_id = timeline.lane(LaneKind.AUDIO).clips[0].clip_id
        timeline = timeline.split_at(audio_id, 3000).reorder(audio_id, 1)
        output = self.root / "independent-reorder.mp4"
        progress = []
        result = self.engine.export(TimelineEditRequest(source, timeline, output), on_progress=progress.append)
        self.assertEqual(result.requested_timeline, timeline)
        self.assertIsNone(result.requested_track)
        self.assertLessEqual(abs(result.output_duration_ms - 6000), 250)
        self.assertEqual(progress, sorted(progress))
        media = self.inspect(output)
        self.assertEqual([stream.sample_rate for stream in media.audio_streams], [48000, 44100])
        expected = self.lumas(path)
        actual = self.lumas(output)
        self.assertEqual(len(actual), len(expected))
        for got, wanted in zip(actual, expected):
            self.assertLessEqual(abs(got - wanted), 2)
        times = self.frame_times(output)
        self.assertGreater(len({round(b-a, 2) for a, b in zip(times, times[1:])}), 1)
        for index, expected_onset in ((0, 5.0), (1, 1.3)):
            pcm = self.pcm(output, index)
            onset = next(i for i, sample in enumerate(pcm) if abs(sample) > 4000) / 48000
            self.assertAlmostEqual(onset, expected_onset, delta=0.1)
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_independent_video_gaps_include_trailing_black_and_audio_stays_intact(self):
        self.require_sequence_tools()
        path = self.generate_independent()
        source, timeline = self.detached_timeline(path)
        video_id = timeline.lane(LaneKind.VIDEO).clips[0].clip_id
        timeline = timeline.trim(video_id, TrimRange(1000, 3000)).split_at(video_id, 2000)
        timeline = timeline.move(timeline.lane(LaneKind.VIDEO).clips[1].clip_id, 3000)
        output = self.root / "independent-gaps.mp4"
        result = self.engine.export(TimelineEditRequest(source, timeline, output))
        self.assertLessEqual(abs(result.output_duration_ms - 6000), 250)
        times, lumas = self.frame_times(output), self.lumas(output)
        self.assertEqual(len(times), len(lumas))
        self.assertGreaterEqual(times[-1], 5.7)
        for low, high in ((0.1, 0.9), (2.1, 2.9), (4.1, 5.7)):
            frames = [luma for time, luma in zip(times, lumas) if low <= time < high]
            self.assertTrue(frames, (low, high))
            self.assertTrue(all(luma <= 19 for luma in frames), frames)
        for low, high in ((1.1, 1.9), (3.1, 3.9)):
            frames = [luma for time, luma in zip(times, lumas) if low <= time < high]
            self.assertTrue(frames)
            self.assertTrue(all(luma > 35 for luma in frames), frames)
        for index, expected_onset in ((0, 2.0), (1, 4.3)):
            pcm = self.pcm(output, index)
            onset = next(i for i, sample in enumerate(pcm) if abs(sample) > 4000) / 48000
            self.assertAlmostEqual(onset, expected_onset, delta=0.1)
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def test_independent_audio_gaps_and_intentional_stream_omissions(self):
        self.require_sequence_tools()
        if " flac " not in run([self.ffmpeg, "-hide_banner", "-encoders"]).decode():
            self.skipTest("Fixture requires FLAC for multi-stream MKA export")
        path = self.generate_independent()
        original = path.read_bytes()
        source, timeline = self.detached_timeline(path)
        video_id = timeline.lane(LaneKind.VIDEO).clips[0].clip_id
        audio_id = timeline.lane(LaneKind.AUDIO).clips[0].clip_id
        timeline = timeline.trim(audio_id, TrimRange(1000, 5000)).move(audio_id, 500)
        timeline = timeline.split_at(audio_id, 2500)
        timeline = timeline.move(timeline.lane(LaneKind.AUDIO).clips[1].clip_id, 3500)
        output = self.root / "independent-silence.mp4"
        self.engine.export(TimelineEditRequest(source, timeline, output))
        for index, expected_onset in ((0, 1.5), (1, 4.8)):
            pcm = self.pcm(output, index)
            onset = next(i for i, sample in enumerate(pcm) if abs(sample) > 4000) / 48000
            self.assertAlmostEqual(onset, expected_onset, delta=0.1)
            for low, high in ((0.1, 0.4), (2.7, 3.3), (5.6, 5.9)):
                samples = pcm[int(low*48000):int(high*48000)]
                self.assertTrue(samples)
                self.assertLess(max(abs(sample) for sample in samples), 100)
        audio_only = timeline.remove(video_id, ripple=False)
        output = self.root / "independent-audio.mka"
        result = self.engine.export(TimelineEditRequest(source, audio_only, output))
        media = self.inspect(output)
        self.assertEqual(len(media.video_streams), 0)
        self.assertEqual([stream.sample_rate for stream in media.audio_streams], [48000, 44100])
        self.assertLessEqual(abs(result.output_duration_ms - 5500), 250)
        video_only = timeline
        for clip in timeline.lane(LaneKind.AUDIO).clips:
            video_only = video_only.remove(clip.clip_id, ripple=False)
        output = self.root / "independent-video.mp4"
        self.engine.export(TimelineEditRequest(source, video_only, output))
        self.assertEqual(len(self.inspect(output).audio_streams), 0)
        self.assertEqual(len(self.lumas(output)), len(self.lumas(path)))
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def make_request(self, path, output, mode=EditExportMode.PRECISE):
        source = build_edit_source(capture_source_identity(path), self.inspect(path))
        return EditRequest(source, TrimRange(1100, 3500), output, mode=mode)

    def lumas(self, path):
        raw = run([self.ffmpeg, "-v", "error", "-i", path, "-map", "0:v:0",
                   "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"])
        frame_size = 64 * 64 * 3 // 2
        self.assertEqual(len(raw) % frame_size, 0)
        return raw[::frame_size]

    def frame_times(self, path):
        result = json.loads(run([self.ffprobe, "-v", "error", "-select_streams", "v:0",
                                 "-show_frames", "-show_entries", "frame=best_effort_timestamp_time",
                                 "-of", "json", path]))
        return [float(frame["best_effort_timestamp_time"]) for frame in result["frames"]]

    def test_precise_frame_and_audio_boundaries(self):
        for offset, vfr in ((False, False), (True, False), (False, True)):
            with self.subTest(offset=offset, vfr=vfr):
                source = self.generate(offset=offset, vfr=vfr, two_audio=True)
                output = self.root / f"precise-{offset}-{vfr}.mkv"
                request = self.make_request(source, output)
                original = source.read_bytes()
                result = self.engine.export(request)
                self.assertLessEqual(abs(result.output_duration_ms - 2400), 250)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(len(self.inspect(output).audio_streams), 2)
                times = self.frame_times(source)
                lumas = self.lumas(source)
                origin = request.source.start_time_seconds or 0
                wanted = [luma for timestamp, luma in zip(times, lumas)
                          if 1.1 - 0.00001 <= timestamp - origin < 3.5 - 0.00001]
                actual = self.lumas(output)
                self.assertTrue(wanted and actual)
                self.assertEqual(len(actual), len(wanted))
                for got, expected in zip(actual, wanted):
                    self.assertLessEqual(abs(got - expected), 2)
                if vfr:
                    out_times = self.frame_times(output)
                    gaps = {round(b-a, 2) for a, b in zip(out_times, out_times[1:])}
                    self.assertGreater(len(gaps), 1)
                # Decode the first calibration track. Its tone started at
                # source t=2s: after cutting at 1.1s, onset is about 0.9s.
                import array
                pcm = array.array("h")
                pcm.frombytes(run([self.ffmpeg, "-v", "error", "-i", output,
                                   "-map", "0:a:0", "-ac", "1", "-ar", "48000",
                                   "-f", "s16le", "-"]))
                onset = next(i for i, sample in enumerate(pcm) if abs(sample) > 4000) / 48000
                self.assertAlmostEqual(onset, 0.9, delta=0.1)

    def test_copy_preserves_codecs_and_reports_actual_duration(self):
        source = self.generate()
        output = self.root / "copy.mp4"
        result = self.engine.export(self.make_request(source, output, EditExportMode.STREAM_COPY))
        self.assertEqual(result.mode, EditExportMode.STREAM_COPY)
        self.assertGreater(result.output_duration_ms, 2400)
        self.assertEqual([s.codec_name for s in self.inspect(output).streams], ["h264", "aac"])
        self.assertFalse(list(self.root.glob(".xenon-edit-*")))


    def sequence_request(self, path, output, clips):
        source = build_edit_source(capture_source_identity(path), self.inspect(path))
        track = ClipTrack(source.duration_ms, tuple(
            TimelineClip(TrimRange(start, end), placement) for start, end, placement in clips
        ))
        return SequenceEditRequest(source, track, output)

    def test_adjustments_match_pixels_and_audio_on_all_render_paths(self):
        self.require_sequence_tools()
        # Four different constant luma regions, two identical calibration
        # tones. A display-matrix rotation tests the crop coordinate contract.
        base = self.root / "quadrants.mp4"
        run([self.ffmpeg, "-v", "error", "-y",
             "-f", "lavfi", "-i", "nullsrc=s=80x48:r=10:d=2,geq=lum='40+60*gte(X,40)+100*gte(Y,24)':cb=128:cr=128",
             "-f", "lavfi", "-i", "aevalsrc=0.25*sin(2*PI*1000*t):s=48000:d=2",
             "-map", "0:v", "-map", "1:a", "-map", "1:a",
             "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", "-c:a", "aac", base])
        path = self.root / "rotated.mp4"
        # New FFmpeg uses an input display_rotation option; older builds
        # use the stream metadata option for the same display matrix.
        help_text = run([self.ffmpeg, "-hide_banner", "-h", "full"]).decode()
        rotation = ["-display_rotation:v:0", "90"] if "-display_rotation" in help_text else []
        metadata = [] if rotation else ["-metadata:s:v:0", "rotate=90"]
        run([self.ffmpeg, "-v", "error", *rotation, "-i", base, "-map", "0", "-c", "copy", *metadata, path])
        original = path.read_bytes()
        source = build_edit_source(capture_source_identity(path), self.inspect(path))
        self.assertEqual(source.video_geometry.oriented_size, (48, 80))
        adjustments = EditAdjustments(
            VideoAdjustment(CropRect(4, 8, 40, 64), 90, True),
            (AudioAdjustment(source.audio_tracks[0].index, muted=True),
             AudioAdjustment(source.audio_tracks[1].index, 50)),
        )
        # Compute reference pixels independently by indexing the displayed
        # source. Crop then clockwise rotate, then mirror horizontally.
        raw = run([self.ffmpeg, "-v", "error", "-i", path, "-map", "0:v:0",
                   "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        self.assertEqual(len(raw), 48*80)
        for name in ("trim", "linked", "sequence", "independent"):
            with self.subTest(renderer=name):
                output = self.root / f"adjusted-{name}.mp4"
                if name == "trim":
                    request = EditRequest(source, TrimRange(0, 1000), output, adjustments=adjustments)
                elif name == "linked":
                    request = TimelineEditRequest(source, EditTimeline.from_source(
                        source, ClipTrack.from_trim(source.duration_ms, TrimRange(0, 1000))),
                        output, adjustments=adjustments)
                elif name == "sequence":
                    track = ClipTrack(source.duration_ms, (
                        TimelineClip(TrimRange(1000, 1500), 0),
                        TimelineClip(TrimRange(0, 500), 500),
                    ))
                    request = SequenceEditRequest(source, track, output, adjustments=adjustments)
                else:
                    timeline = EditTimeline.from_source(source)
                    video_id = timeline.lane(LaneKind.VIDEO).clips[0].clip_id
                    audio_id = timeline.lane(LaneKind.AUDIO).clips[0].clip_id
                    timeline = timeline.unlink(audio_id).trim(video_id, TrimRange(0, 1000))
                    request = TimelineEditRequest(source, timeline, output, adjustments=adjustments)
                result = self.engine.export(request)
                self.assertEqual(result.requested_adjustments, adjustments)
                media = self.inspect(output)
                video = media.video_streams[0]
                self.assertEqual((video.width, video.height, video.rotation_degrees), (64, 40, 0))
                frame = run([self.ffmpeg, "-v", "error", "-i", output, "-map", "0:v:0",
                             "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
                self.assertEqual(len(frame), 64*40)
                for x, y in ((8, 8), (48, 8), (8, 30), (48, 30)):
                    expected = raw[(8+x)*48 + 4+y]
                    self.assertAlmostEqual(frame[y*64+x], expected, delta=8)
                muted, gain = self.pcm(output, 0), self.pcm(output, 1)
                self.assertLess(max(map(abs, muted)), 20)
                self.assertGreater(max(map(abs, gain)), 2000)
                original_gain = self.pcm(path, 1)
                def rms(samples):
                    chosen = samples[4800:19200]
                    return (sum(value*value for value in chosen)/len(chosen)) ** 0.5
                self.assertAlmostEqual(rms(gain)/rms(original_gain), 0.5, delta=0.06)
                if name == "independent":
                    gap = run([self.ffmpeg, "-v", "error", "-ss", "1.5", "-i", output,
                               "-map", "0:v:0", "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
                    self.assertEqual(len(gap), 64*40)
                    self.assertLessEqual(max(gap), 4)
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

    def require_sequence_tools(self):
        encoders = run([self.ffmpeg, "-hide_banner", "-encoders"]).decode()
        for name in ("ffv1", "pcm_s32le"):
            if name not in encoders:
                self.skipTest(f"Fixture requires {name}")

    def pcm(self, path, index=0):
        import array
        pcm = array.array("h")
        pcm.frombytes(run([self.ffmpeg, "-v", "error", "-i", path,
                           "-map", f"0:a:{index}", "-ac", "1", "-ar", "48000",
                           "-f", "s16le", "-"]))
        return pcm

    def test_sequence_reorder_gaps_vfr_and_distinct_audio_tracks(self):
        self.require_sequence_tools()
        for offset, vfr in ((False, False), (True, True)):
            with self.subTest(offset=offset, vfr=vfr):
                source = self.root / f"sequence-{offset}.mp4"
                args = [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    "-f", "lavfi", "-i", "nullsrc=s=64x64:r=10:d=6,geq=lum='16+N*3':cb=128:cr=128",
                    "-f", "lavfi", "-i", "aevalsrc=if(between(t\\,2\\,2.2)\\,0.5*sin(2*PI*1000*t)\\,0):s=48000:d=6",
                    "-f", "lavfi", "-i", "aevalsrc=if(between(t\\,4.3\\,4.5)\\,0.5*sin(2*PI*700*t)\\,0):s=44100:d=6",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a",
                ]
                if vfr:
                    args += ["-vf", "select='not(mod(n,2))+not(mod(n,5))'", "-fps_mode", "vfr"]
                args += ["-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", "-g", "20", "-c:a", "aac"]
                if offset:
                    args += ["-output_ts_offset", "2.5"]
                run([*args, source])
                output = self.root / f"arranged-{offset}.{'mkv' if offset else 'mp4'}"
                request = self.sequence_request(source, output, [(4000, 5500, 400), (500, 2500, 2300), (2800, 3500, 4300)])
                original = source.read_bytes()
                progress = []
                result = self.engine.export(request, on_progress=progress.append)
                self.assertEqual(result.requested_track, request.track)
                self.assertIsNone(result.requested_range)
                self.assertAlmostEqual(result.output_duration_ms, 5000, delta=250)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(len(self.inspect(output).audio_streams), 2)
                self.assertEqual(progress, sorted(progress))
                self.assertEqual(progress[-1], 95)
                self.assertFalse(list(self.root.glob(".xenon-edit-*")))

                times = self.frame_times(source)
                lumas = self.lumas(source)
                origin = request.source.start_time_seconds or 0
                expected_frames = []
                expected_times = []
                end = 0
                for clip in request.track.clips:
                    if clip.start_ms > end:
                        expected_frames.append(16)
                        expected_times.append(end / 1000)
                    for pts, luma in zip(times, lumas):
                        rel = pts - origin
                        if clip.source_range.start_ms / 1000 - 0.00001 <= rel < clip.source_range.end_ms / 1000 - 0.00001:
                            expected_frames.append(luma)
                            expected_times.append(clip.start_ms / 1000 + rel - clip.source_range.start_ms / 1000)
                    end = clip.end_ms
                actual_frames = self.lumas(output)
                actual_times = self.frame_times(output)
                self.assertEqual(len(actual_frames), len(expected_frames))
                for got, expected in zip(actual_frames, expected_frames):
                    self.assertAlmostEqual(got, expected, delta=3)
                for got, expected in zip(actual_times, expected_times):
                    self.assertAlmostEqual(got, expected, delta=0.13)

                for index, onset_expected in ((0, 3.8), (1, 0.7)):
                    samples = self.pcm(output, index)
                    onset = next(i for i, sample in enumerate(samples) if abs(sample) > 4000) / 48000
                    self.assertAlmostEqual(onset, onset_expected, delta=0.1)
                    # Silence well inside each deliberate gap in both tracks.
                    for start, end in ((0.08, 0.30), (2.0, 2.2)):
                        self.assertLess(max(abs(x) for x in samples[int(start*48000):int(end*48000)]), 500)

    def test_audio_only_sequence_has_exact_pcm_duration_and_silent_gaps(self):
        self.require_sequence_tools()
        source = self.root / "audio.wav"
        run([self.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
             "aevalsrc=if(between(t\\,0.6\\,0.9)+between(t\\,2.6\\,2.9)\\,0.5*sin(2*PI*1000*t)\\,0):s=48000:d=4",
             "-c:a", "pcm_s16le", source])
        output = self.root / "arranged.wav"
        request = self.sequence_request(source, output, [(2250, 3250, 250), (250, 1250, 2000)])
        result = self.engine.export(request)
        self.assertEqual(result.output_duration_ms, 3000)
        samples = self.pcm(output)
        self.assertEqual(len(samples), 144000)
        self.assertTrue(all(x == 0 for x in samples[:12000]))
        self.assertTrue(all(x == 0 for x in samples[60000:96000]))
        for t in (0.7, 2.45):
            part = samples[int(t*48000):int((t+0.1)*48000)]
            self.assertGreater(max(abs(x) for x in part), 12000)

    def test_video_only_leading_and_internal_black_gaps(self):
        self.require_sequence_tools()
        source = self.root / "video.mp4"
        run([self.ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
             "nullsrc=s=64x64:r=10:d=4,geq=lum='16+N*3':cb=128:cr=128",
             "-c:v", "libx264", "-crf", "0", "-pix_fmt", "yuv420p", source])
        output = self.root / "arranged-video.mkv"
        request = self.sequence_request(source, output, [(2000, 3000, 500), (500, 1500, 2000)])
        result = self.engine.export(request)
        self.assertAlmostEqual(result.output_duration_ms, 3000, delta=250)
        expected = [16, *range(76, 106, 3), 16, *range(31, 61, 3)]
        actual = self.lumas(output)
        self.assertEqual(len(actual), len(expected))
        for got, wanted in zip(actual, expected):
            self.assertAlmostEqual(got, wanted, delta=3)
        times = self.frame_times(output)
        self.assertAlmostEqual(times[0], 0, delta=0.02)
        self.assertAlmostEqual(times[1], 0.5, delta=0.02)
        self.assertAlmostEqual(times[11], 1.5, delta=0.02)
        self.assertAlmostEqual(times[12], 2, delta=0.02)
