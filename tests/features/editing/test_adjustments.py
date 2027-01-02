"""Media adjustments are immutable, bounded and applied only at final encoding."""

from dataclasses import replace
from pathlib import Path
import unittest

from xenon.features.editing.domain.adjustments import (
    AudioAdjustment, CropRect, EditAdjustments, VideoAdjustment, VideoGeometry,
    transformed_size, validate_adjustments,
)
from xenon.features.editing.domain.models import EditExportMode, EditPlan, EditRequest, EditSource, EditTrack, SourceIdentity, TrimRange
from xenon.features.editing.execution.command import build_trim_command
from xenon.features.editing.execution.verification import verify_edit_output
from xenon.infrastructure.media.ffprobe.parser import parse_media_info
from xenon.shared.errors import FFmpegVerificationError, ValidationError
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream


class TestAdjustments(unittest.TestCase):
    def setUp(self):
        self.source = EditSource(SourceIdentity(Path("source.mkv"), 0, 1, 2, 3, 4),
                                 2000, 0, EditTrack(2, "video", "h264"),
                                 (EditTrack(4, "audio", "aac"), EditTrack(7, "audio", "aac")),
                                 (), VideoGeometry(80, 48))
        self.adjustments = EditAdjustments(
            VideoAdjustment(CropRect(8, 4, 64, 40), 90, True, False),
            (AudioAdjustment(7, 50), AudioAdjustment(4, 100, True)),
        )

    def test_validation(self):
        validate_adjustments(self.source, self.adjustments, precise=True)
        self.assertEqual(transformed_size(self.source.video_geometry, self.adjustments.video), (40, 64))
        self.assertEqual(VideoGeometry(80, 48, 270).oriented_size, (48, 80))
        self.assertFalse(EditAdjustments().active)
        for source, adjustments, precise in (
            (self.source, self.adjustments, False),
            (replace(self.source, video_track=None), self.adjustments, True),
            (replace(self.source, video_geometry=None), self.adjustments, True),
            (replace(self.source, audio_tracks=()), self.adjustments, True),
            (self.source, EditAdjustments(VideoAdjustment(CropRect(30, 0, 64, 40))), True),
            (self.source, EditAdjustments(audio=(AudioAdjustment(99),)), True),
            (self.source, None, True),
        ):
            with self.subTest(source=source, adjustments=adjustments), self.assertRaises(ValidationError):
                validate_adjustments(source, adjustments, precise=precise)
        for create in (
            lambda: CropRect(1, 0, 10, 10),
            lambda: CropRect(0, 0, 0, 10),
            lambda: CropRect(0, 0, 10, -2),
            lambda: CropRect(False, 0, 10, 10),
            lambda: VideoAdjustment(rotation=45),
            lambda: VideoAdjustment(flip_horizontal=1),
            lambda: AudioAdjustment(-1),
            lambda: AudioAdjustment(4, True),
            lambda: AudioAdjustment(4, 201),
            lambda: EditAdjustments(audio=(AudioAdjustment(4), AudioAdjustment(4))),
        ):
            with self.subTest(create=create), self.assertRaises(ValidationError):
                create()

    def test_display_aspect_tracks_source_and_user_quarter_turns(self):
        geometry = VideoGeometry.from_inspection(720, 480, 90, "16:9")
        self.assertEqual(geometry.sample_aspect_ratio, (32, 27))
        self.assertAlmostEqual(geometry.output_sample_aspect(0), 27/32)
        self.assertAlmostEqual(geometry.output_sample_aspect(90), 32/27)
        self.assertEqual(VideoGeometry.from_inspection(720, 480, 0, "1e999999999").sample_aspect_ratio, (1, 1))

    def test_stream_indices_are_mapped_to_output_ordinals(self):
        request = EditRequest(self.source, TrimRange(0, 1000), Path("out.mkv"), adjustments=self.adjustments)
        plan = EditPlan(request, "matroska", "libx264", "aac")
        args = build_trim_command(Path("ffmpeg"), plan, Path("staged.mkv"))
        self.assertEqual(args[args.index("-vf")+1], "crop=64:40:8:4:exact=1,transpose=clock,hflip")
        self.assertEqual(args[args.index("-filter:a:0")+1], "volume=0/100")
        self.assertEqual(args[args.index("-filter:a:1")+1], "volume=50/100")
        self.assertNotIn("-af", args)
        self.assertEqual([args[i+1] for i, arg in enumerate(args) if arg == "-map"], ["0:2", "0:4", "0:7"])

    def test_geometry_verification_refuses_mismatched_output(self):
        request = EditRequest(self.source, TrimRange(0, 1000), Path("out.mkv"), adjustments=self.adjustments)
        plan = EditPlan(request, "matroska", "libx264", "aac")
        fmt = MediaFormat("out.mkv", "matroska", duration=1)
        tracks = (AudioStream(1, "audio", "aac"), AudioStream(2, "audio", "aac"))
        video = VideoStream(0, "video", "h264", width=40, height=64)
        output = MediaInfo(fmt, (video, *tracks))
        self.assertEqual(verify_edit_output(plan, output, output), 1000)
        for wrong in (replace(video, width=64), replace(video, rotation_degrees=90)):
            with self.assertRaises(FFmpegVerificationError):
                verify_edit_output(plan, output, MediaInfo(fmt, (wrong, *tracks)))

    def test_display_orientation_is_inspected_conservatively(self):
        for side_data, tags, rotation, size in (
            ([], {}, 0.0, (80, 48)),
            ([{"side_data_type": "Display Matrix", "rotation": -90}], {}, -90.0, (48, 80)),
            ([{"side_data_type": "Display Matrix", "rotation": 33}], {}, 33.0, None),
            ([{"side_data_type": "Display Matrix"}], {}, None, None),
            ([], {"rotate": "90"}, None, None),
        ):
            with self.subTest(side_data=side_data, tags=tags):
                info = parse_media_info({"format": {"filename": "source.mp4"}, "streams": [{
                    "index": 0, "codec_type": "video", "width": 80, "height": 48,
                    "side_data_list": side_data, "tags": tags,
                }]})
                stream = info.video_streams[0]
                self.assertEqual(stream.rotation_degrees, rotation)
                geometry = VideoGeometry.from_inspection(stream.width, stream.height, stream.rotation_degrees)
                self.assertEqual(geometry.oriented_size if geometry else None, size)
