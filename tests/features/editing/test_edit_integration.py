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

from xenon.features.editing.domain.models import EditExportMode, EditRequest, TrimRange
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
            muxers=parse_formats(run([executable, "-hide_banner", "-muxers"]).decode()),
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
