"""The shared output clock is planned without touching media or invoking FFmpeg."""

from dataclasses import replace
import unittest

from tests.features.editing.test_multitrack import source, VIDEO, AUDIO
from xenon.features.editing.domain.composition import LaneRenderInterval, SourceSpan, plan_timeline
from xenon.features.editing.domain.models import MAX_DURATION_MS, TrimRange
from xenon.features.editing.domain.multitrack import EditTimeline, TimelineLane, TimelineSource
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.shared.errors import ValidationError


class TestComposition(unittest.TestCase):
    def setUp(self):
        self.timeline = EditTimeline.from_source(source())
        self.video = self.timeline.lane(VIDEO).clips[0]
        self.audio = self.timeline.lane(AUDIO).clips[0]

    def test_aligned_lanes_coalesce_continuous_source_ranges(self):
        timeline = self.timeline.split_at(self.video.clip_id, 1500)
        plan = plan_timeline(timeline)
        self.assertIs(plan.timeline, timeline)
        self.assertEqual(plan.duration_ms, 6000)
        for lane, streams in zip(plan.lanes, ((2,), (4, 7))):
            self.assertEqual(lane.intervals, (LaneRenderInterval(
                0, 6000, SourceSpan(self.video.source_id, streams, TrimRange(0, 6000)),
            ),))

    def test_audible_seams_do_not_create_video_seams(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        split = detached.split_at(self.audio.clip_id, 2000)
        reordered = split.reorder(self.audio.clip_id, 1)
        plan = plan_timeline(reordered)
        video, audio = plan.lanes
        self.assertEqual(video.kind, VIDEO)
        self.assertEqual(audio.kind, AUDIO)
        self.assertEqual(len(video.intervals), 1)
        self.assertEqual([item.source.source_range for item in audio.intervals],
                         [TrimRange(2000, 6000), TrimRange(0, 2000)])
        self.assertEqual([item.start_ms for item in audio.intervals], [0, 4000])

    def test_explicit_leading_internal_and_trailing_gaps(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        trimmed = detached.trim(self.audio.clip_id, TrimRange(500, 2500))
        split = trimmed.split_at(self.audio.clip_id, 1500)
        last = split.lane(AUDIO).clips[-1]
        moved = split.move(last.clip_id, 3000)
        plan = plan_timeline(moved)
        video, audio = plan.lanes
        self.assertEqual(video.intervals[0].duration_ms, 6000)
        self.assertEqual(audio.intervals, (
            LaneRenderInterval(0, 500, None),
            LaneRenderInterval(500, 1000, SourceSpan(self.audio.source_id, (4, 7), TrimRange(500, 1500))),
            LaneRenderInterval(1500, 1500, None),
            LaneRenderInterval(3000, 1000, SourceSpan(self.audio.source_id, (4, 7), TrimRange(1500, 2500))),
            LaneRenderInterval(4000, 2000, None),
        ))
        for lane in plan.lanes:
            self.assertEqual(lane.intervals[0].start_ms, 0)
            self.assertEqual(lane.intervals[-1].end_ms, plan.duration_ms)
            self.assertTrue(all(left.end_ms == right.start_ms
                                for left, right in zip(lane.intervals, lane.intervals[1:])))

    def test_longer_audio_extends_output_with_video_tail_gap(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        moved = detached.move(self.audio.clip_id, 500)
        plan = plan_timeline(moved)
        self.assertEqual(plan.duration_ms, 6500)
        self.assertEqual(plan.lanes[0].intervals[-1], LaneRenderInterval(6000, 500, None))
        self.assertEqual(plan.lanes[1].intervals[0], LaneRenderInterval(0, 500, None))

    def test_empty_lane_does_not_generate_fabricated_track(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        audio_only = detached.remove(self.video.clip_id, ripple=False)
        plan = plan_timeline(audio_only)
        self.assertEqual(tuple(lane.kind for lane in plan.lanes), (AUDIO,))
        self.assertEqual(plan.lanes[0].intervals[0].source.stream_indices, (4, 7))
        with self.assertRaisesRegex(ValidationError, "at least one"):
            plan_timeline(audio_only.remove(self.audio.clip_id, ripple=False))

    def test_distinct_sources_do_not_coalesce_even_if_ranges_touch(self):
        entry = TimelineSource(source("second.mkv", video=False))
        detached = self.timeline.unlink(self.audio.clip_id).split_at(self.audio.clip_id, 2000)
        first, last = detached.lane(AUDIO).clips
        last = replace(last, source_id=entry.source_id)
        timeline = EditTimeline(detached.sources + (entry,), (
            detached.lane(VIDEO), TimelineLane(AUDIO, (first, last)),
        ))
        plan = plan_timeline(timeline)
        self.assertEqual([item.source.source_id for item in plan.lanes[1].intervals],
                         [self.audio.source_id, entry.source_id])

    def test_export_duration_is_bounded_before_rendering(self):
        track = ClipTrack(6000, (TimelineClip(TrimRange(0, 1), MAX_DURATION_MS - 1),))
        timeline = EditTimeline.from_source(source(), track)
        with self.assertRaisesRegex(ValidationError, "FFmpeg"):
            plan_timeline(timeline)
