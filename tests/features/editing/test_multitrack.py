"""Independent stream lanes, source identity, and atomic linked operations."""

from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import unittest
from uuid import uuid4

from xenon.features.editing.domain.models import EditSource, EditTrack, MAX_DURATION_MS, SourceIdentity, TrimRange
from xenon.features.editing.domain.multitrack import (
    EditTimeline, LaneKind, SourceClip, TimelineLane, TimelineSource,
)
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.shared.errors import ValidationError


VIDEO = LaneKind.VIDEO
AUDIO = LaneKind.AUDIO


def source(name="one.mkv", *, duration=6000, video=True, audio=True):
    return EditSource(
        SourceIdentity(Path(name), 1, 2, 1000, 1, 1), duration, None,
        EditTrack(2, "video", "h264") if video else None,
        (EditTrack(4, "audio", "aac"), EditTrack(7, "audio", "aac")) if audio else (),
        (),
    )


class TestMultitrack(unittest.TestCase):
    def setUp(self):
        self.source = source()
        self.timeline = EditTimeline.from_source(self.source)
        self.video = self.timeline.lane(VIDEO).clips[0]
        self.audio = self.timeline.lane(AUDIO).clips[0]

    def test_default_linked_and_whole_audio_stream_set(self):
        self.assertEqual(self.timeline.duration_ms, 6000)
        self.assertEqual(self.video.stream_indices, (2,))
        self.assertEqual(self.audio.stream_indices, (4, 7))
        self.assertNotEqual(self.video.clip_id, self.audio.clip_id)
        self.assertIsNotNone(self.video.link_id)
        self.assertEqual(self.video.link_id, self.audio.link_id)
        self.assertEqual(self.timeline.selection(self.audio.clip_id), (self.video.clip_id, self.audio.clip_id))
        self.assertEqual(self.timeline.source(self.video.source_id).media, self.source)
        with self.assertRaises(FrozenInstanceError):
            self.video.start_ms = 1

    def test_legacy_snapshot_preserves_clip_identity_and_gaps(self):
        track = ClipTrack(6000, (
            TimelineClip(TrimRange(4000, 6000), 500),
            TimelineClip(TrimRange(1000, 2000), 3000),
        ))
        timeline = EditTimeline.from_source(self.source, track)
        self.assertEqual(timeline.equivalent_single_track(), track)
        self.assertEqual(timeline.duration_ms, track.duration_ms)
        self.assertTrue(timeline.lane(VIDEO).has_gaps)
        self.assertEqual(len(timeline.lane(AUDIO).clips), 2)
        self.assertNotEqual(timeline.lane(AUDIO).clips[0].link_id, timeline.lane(AUDIO).clips[1].link_id)
        self.assertEqual(timeline.lane(VIDEO).clips[1].clip_id, track.clips[1].clip_id)

    def test_audio_only_and_video_only_keep_single_lane(self):
        for kind in (AUDIO, VIDEO):
            with self.subTest(kind=kind):
                media = source(video=kind is VIDEO, audio=kind is AUDIO)
                timeline = EditTimeline.from_source(media)
                self.assertEqual(tuple(lane.kind for lane in timeline.lanes), (kind,))
                clip = timeline.lane(kind).clips[0]
                self.assertIsNone(clip.link_id)
                self.assertEqual(timeline.selection(clip.clip_id), (clip.clip_id,))
                self.assertEqual(timeline.equivalent_single_track().duration_ms, 6000)

    def test_linked_split_retains_left_ids_and_creates_new_shared_group(self):
        result = self.timeline.split_at(self.audio.clip_id, 2300)
        video_left, video_right = result.lane(VIDEO).clips
        audio_left, audio_right = result.lane(AUDIO).clips
        self.assertEqual(video_left.clip_id, self.video.clip_id)
        self.assertEqual(audio_left.clip_id, self.audio.clip_id)
        self.assertEqual(video_left.link_id, audio_left.link_id)
        self.assertEqual(video_right.link_id, audio_right.link_id)
        self.assertNotEqual(video_left.link_id, video_right.link_id)
        self.assertEqual(video_left.source_range, TrimRange(0, 2300))
        self.assertEqual(audio_right.source_range, TrimRange(2300, 6000))
        self.assertEqual(self.timeline.duration_ms, result.duration_ms)
        self.assertEqual(len(self.timeline.lane(VIDEO).clips), 1)
        for invalid in (0, 6000, -1, 1.2, True):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                self.timeline.split_at(self.audio.clip_id, invalid)

    def test_unlink_move_trim_split_audio_does_not_touch_video(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        self.assertIsNone(detached.lane(VIDEO).clips[0].link_id)
        self.assertIsNone(detached.lane(AUDIO).clips[0].link_id)
        baseline = detached.lane(VIDEO)
        moved = detached.move(self.audio.clip_id, 1000)
        trimmed = moved.trim(self.audio.clip_id, TrimRange(500, 3500))
        self.assertEqual(trimmed.lane(AUDIO).clips[0].start_ms, 1500)
        split = trimmed.split_at(self.audio.clip_id, 3200)
        self.assertIs(split.lane(VIDEO), baseline)
        self.assertEqual(split.lane(AUDIO).clips[1].source_range, TrimRange(2200, 3500))
        self.assertIsNone(split.equivalent_single_track())
        self.assertEqual(split.duration_ms, 6000)
        self.assertEqual(split.source_at(VIDEO, 3200).source_ms, 3200)
        self.assertEqual(split.source_at(AUDIO, 3200).source_ms, 2200)
        self.assertIsNone(split.source_at(AUDIO, 1499))
        self.assertIsNone(split.source_at(AUDIO, 4500))
        self.assertEqual(split.timeline_at(self.audio.clip_id, 2200), 3200)

    def test_linked_free_placement_and_trim_apply_atomically(self):
        moved = self.timeline.move(self.audio.clip_id, 1000)
        result = moved.trim(self.video.clip_id, TrimRange(1000, 5000))
        for kind in (VIDEO, AUDIO):
            clip = result.lane(kind).clips[0]
            self.assertEqual((clip.start_ms, clip.end_ms, clip.source_range), (2000, 6000, TrimRange(1000, 5000)))
            self.assertIsNotNone(clip.link_id)
        with self.assertRaises(ValidationError):
            result.trim(self.audio.clip_id, TrimRange(0, 6001))
        self.assertEqual(result.duration_ms, 6000)

    def test_relink_only_exact_synchronized_detached_pair(self):
        detached = self.timeline.unlink(self.video.clip_id)
        linked = detached.link(self.video.clip_id, self.audio.clip_id)
        self.assertEqual(len(linked.selection(self.video.clip_id)), 2)
        self.assertEqual(linked.equivalent_single_track(), self.timeline.equivalent_single_track())
        moved = detached.move(self.video.clip_id, 50)
        with self.assertRaisesRegex(ValidationError, "synchronized"):
            moved.link(self.video.clip_id, self.audio.clip_id)
        with self.assertRaises(ValidationError):
            linked.link(self.video.clip_id, self.audio.clip_id)

    def test_linked_gapless_reorder_and_remove(self):
        split = self.timeline.split_at(self.video.clip_id, 2000)
        reordered = split.reorder(self.video.clip_id, 1)
        for kind in (VIDEO, AUDIO):
            clips = reordered.lane(kind).clips
            self.assertEqual([clip.source_range for clip in clips], [TrimRange(2000, 6000), TrimRange(0, 2000)])
            self.assertEqual([clip.start_ms for clip in clips], [0, 4000])
        removed = reordered.remove(reordered.lane(AUDIO).clips[0].clip_id, ripple=True)
        self.assertEqual(removed.duration_ms, 2000)
        for kind in (VIDEO, AUDIO):
            self.assertEqual(removed.lane(kind).clips[0].start_ms, 0)

    def test_gapless_mode_never_silently_compacts_gaps(self):
        shifted = self.timeline.move(self.video.clip_id, 300)
        with self.assertRaisesRegex(ValidationError, "Close gaps"):
            shifted.reorder(self.audio.clip_id, 0)
        with self.assertRaisesRegex(ValidationError, "Unlink"):
            shifted.close_gaps(AUDIO)
        packed = shifted.close_gaps(VIDEO, AUDIO)
        self.assertEqual(packed.equivalent_single_track(), self.timeline.equivalent_single_track())

    def test_detached_ripple_does_not_shift_linked_neighbor(self):
        split = self.timeline.split_at(self.video.clip_id, 2000)
        first_detached = split.unlink(self.audio.clip_id)
        with self.assertRaisesRegex(ValidationError, "Unlink"):
            first_detached.remove(self.audio.clip_id, ripple=True)
        with self.assertRaisesRegex(ValidationError, "Unlink"):
            first_detached.reorder(self.audio.clip_id, 1)
        removed = first_detached.remove(self.audio.clip_id, ripple=False)
        self.assertEqual(removed.lane(AUDIO).clips[0].start_ms, 2000)
        self.assertEqual(removed.lane(VIDEO), first_detached.lane(VIDEO))
        neighbor = first_detached.lane(AUDIO).clips[1].clip_id
        all_detached = first_detached.unlink(neighbor)
        compacted = all_detached.remove(self.audio.clip_id, ripple=True)
        self.assertEqual(compacted.lane(AUDIO).clips[0].start_ms, 0)
        self.assertEqual(compacted.lane(VIDEO), all_detached.lane(VIDEO))

    def test_overlap_rejected_and_independent_lanes_can_overlap(self):
        split = self.timeline.split_at(self.video.clip_id, 2000)
        with self.assertRaisesRegex(ValidationError, "overlap"):
            split.move(self.video.clip_id, 1500)
        detached = split.unlink(self.video.clip_id)
        removed = detached.remove(self.video.clip_id, ripple=False)
        self.assertIsNotNone(removed.source_at(AUDIO, 1000))
        self.assertIsNone(removed.source_at(VIDEO, 1000))
        self.assertEqual(split.duration_ms, 6000)

    def test_remove_entire_lane_is_intentional_not_legacy_trim(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        audio_only = detached.remove(self.video.clip_id, ripple=False)
        self.assertEqual(audio_only.lane(VIDEO).clips, ())
        self.assertEqual(audio_only.duration_ms, 6000)
        self.assertIsNone(audio_only.equivalent_single_track())

    def test_source_aware_clips_can_reference_distinct_inventory_members(self):
        second = TimelineSource(source("two.mkv", duration=8000, video=False))
        detached = self.timeline.unlink(self.audio.clip_id)
        audio = replace(detached.lane(AUDIO).clips[0], source_id=second.source_id,
                        stream_indices=(4, 7), source_range=TrimRange(6000, 8000), start_ms=3000)
        timeline = EditTimeline(detached.sources + (second,), (
            detached.lane(VIDEO), TimelineLane(AUDIO, (audio,)),
        ))
        self.assertEqual(timeline.source_at(AUDIO, 3500).source_id, second.source_id)
        self.assertEqual(timeline.source_at(AUDIO, 3500).source_ms, 6500)
        self.assertEqual(timeline.source_at(VIDEO, 3500).source_id, detached.sources[0].source_id)
        self.assertIsNone(timeline.equivalent_single_track())
        with self.assertRaises(ValidationError):
            timeline.link(self.video.clip_id, self.audio.clip_id)

    def test_snapshot_rejects_invalid_references_and_drift(self):
        detached = self.timeline.unlink(self.audio.clip_id)
        audio = detached.lane(AUDIO).clips[0]
        for changed in (
            replace(audio, source_id=uuid4()),
            replace(audio, stream_indices=(4,)),
            replace(audio, stream_indices=(7, 4)),
            replace(audio, source_range=TrimRange(0, 6001)),
            replace(audio, clip_id=self.video.clip_id),
            replace(audio, link_id=uuid4()),
        ):
            with self.subTest(changed=changed), self.assertRaises(ValidationError):
                replace(detached, lanes=(detached.lane(VIDEO), TimelineLane(AUDIO, (changed,))))
        with self.assertRaises(ValidationError):
            replace(self.timeline, lanes=(self.timeline.lane(VIDEO), TimelineLane(
                AUDIO, (replace(self.audio, start_ms=10),))))
        with self.assertRaises(ValidationError):
            TimelineLane(AUDIO, (replace(audio, start_ms=MAX_DURATION_MS),))
        with self.assertRaises(ValidationError):
            replace(detached, lanes=(detached.lane(AUDIO), detached.lane(AUDIO)))
        with self.assertRaises(ValidationError):
            replace(detached, sources=(detached.sources[0], TimelineSource(self.source)))
