"""Non-destructive clip splitting, insertion/reordering, placement and time mapping."""

from dataclasses import replace
import unittest

from xenon.features.editing.domain.models import MAX_DURATION_MS, TrimRange
from xenon.features.editing.domain.timeline import ClipPosition, ClipTrack, TimelineClip
from xenon.shared.errors import ValidationError


class TestClipTrack(unittest.TestCase):
    def setUp(self):
        self.original = ClipTrack.from_trim(10000, TrimRange(1000, 9000))
        self.track = self.original.split_at(2000).split_at(5000)
        self.first, self.middle, self.last = self.track.clips

    def test_split_preserves_range_position_and_identity(self):
        self.assertEqual(self.original.duration_ms, 8000)
        self.assertEqual(len(self.original.clips), 1)
        self.assertEqual(self.track.duration_ms, 8000)
        self.assertEqual(self.first.clip_id, self.original.clips[0].clip_id)
        self.assertEqual(len({clip.clip_id for clip in self.track.clips}), 3)
        self.assertEqual([(c.start_ms, c.end_ms, c.source_range) for c in self.track.clips], [
            (0, 2000, TrimRange(1000, 3000)),
            (2000, 5000, TrimRange(3000, 6000)),
            (5000, 8000, TrimRange(6000, 9000)),
        ])
        self.assertFalse(self.track.has_gaps)

    def test_split_at_existing_boundary_or_outside_rejected(self):
        for position in (0, 2000, 5000, 8000, 9000, -1, 2.5, False):
            with self.subTest(position=position), self.assertRaises(ValidationError):
                self.track.split_at(position)

    def test_reorder_preserves_clip_source_ranges_and_duration(self):
        moved = self.track.reorder(self.middle.clip_id, 0)
        self.assertEqual([c.clip_id for c in moved.clips],
                         [self.middle.clip_id, self.first.clip_id, self.last.clip_id])
        self.assertEqual([c.start_ms for c in moved.clips], [0, 3000, 5000])
        self.assertEqual(moved.duration_ms, self.track.duration_ms)
        self.assertEqual(moved.contiguous_ranges(), (
            TrimRange(3000, 6000), TrimRange(1000, 3000), TrimRange(6000, 9000),
        ))
        moved = moved.reorder(self.middle.clip_id, 2)
        self.assertEqual([c.start_ms for c in moved.clips], [0, 2000, 5000])
        self.assertEqual([c.clip_id for c in moved.clips],
                         [self.first.clip_id, self.last.clip_id, self.middle.clip_id])
        self.assertEqual(self.track.clips[1], self.middle)

    def test_reordered_playhead_maps_to_correct_source(self):
        moved = self.track.reorder(self.last.clip_id, 0)
        self.assertEqual(moved.source_at(0), ClipPosition(self.last.clip_id, 6000))
        self.assertEqual(moved.source_at(2999), ClipPosition(self.last.clip_id, 8999))
        self.assertEqual(moved.source_at(3000), ClipPosition(self.first.clip_id, 1000))
        self.assertEqual(moved.timeline_at(self.last.clip_id, 6500), 500)
        self.assertEqual(moved.timeline_at(self.last.clip_id, 9000), 3000)
        self.assertIsNone(moved.source_at(moved.duration_ms))
        with self.assertRaises(ValidationError):
            moved.timeline_at(self.first.clip_id, 7000)
        split = moved.split_at(1250)
        self.assertEqual(split.clips[0].source_range, TrimRange(6000, 7250))
        self.assertEqual(split.clips[1].source_range, TrimRange(7250, 9000))

    def test_free_move_only_changes_requested_clip_and_allows_gap(self):
        moved = self.track.move(self.middle.clip_id, 9000)
        self.assertEqual(moved.clips[:2], (self.first, self.last))
        self.assertEqual(moved.clips[-1], replace(self.middle, start_ms=9000))
        self.assertEqual(moved.duration_ms, 12000)
        self.assertTrue(moved.has_gaps)
        self.assertIsNone(moved.source_at(2200))
        self.assertIsNone(moved.source_at(8500))
        self.assertEqual(moved.source_at(9500), ClipPosition(self.middle.clip_id, 3500))
        with self.assertRaises(ValidationError):
            moved.split_at(2200)
        with self.assertRaises(ValidationError):
            moved.contiguous_ranges()
        with self.assertRaises(ValidationError):
            moved.reorder(self.middle.clip_id, 0)
        packed = moved.close_gaps()
        self.assertFalse(packed.has_gaps)
        self.assertEqual(packed.duration_ms, 8000)
        self.assertEqual(packed.contiguous_ranges(), (
            self.first.source_range, self.last.source_range, self.middle.source_range,
        ))

    def test_trim_preserves_unrelated_clips_and_retained_output_positions(self):
        trimmed = self.track.trim(self.middle.clip_id, TrimRange(3500, 5500))
        self.assertEqual(trimmed.clips[0], self.first)
        self.assertEqual(trimmed.clips[2], self.last)
        self.assertEqual(trimmed.clips[1].clip_id, self.middle.clip_id)
        self.assertEqual(trimmed.clips[1].start_ms, 2500)
        self.assertEqual(trimmed.clips[1].end_ms, 4500)
        self.assertTrue(trimmed.has_gaps)
        self.assertEqual(trimmed.trim(self.middle.clip_id, self.middle.source_range), self.track)

    def test_trim_rejects_overlap_negative_placement_and_source_overflow(self):
        for clip, trim in ((self.middle, TrimRange(2500, 6000)),
                           (self.first, TrimRange(0, 3000)),
                           (self.last, TrimRange(6000, 10001))):
            with self.subTest(trim=trim), self.assertRaises(ValidationError):
                self.track.trim(clip.clip_id, trim)

    def test_move_cannot_overlap_or_overflow(self):
        for position in (1, 1999, 2001, 4999, -1, False, 1.5, MAX_DURATION_MS):
            with self.subTest(position=position), self.assertRaises(ValidationError):
                self.track.move(self.middle.clip_id, position)
        self.assertIs(self.track.move(self.middle.clip_id, self.middle.start_ms), self.track)

    def test_remove_ripple_or_preserve_gap(self):
        nonripple = self.track.remove(self.middle.clip_id, ripple=False)
        self.assertEqual(nonripple.clips, (self.first, self.last))
        self.assertTrue(nonripple.has_gaps)
        ripple = self.track.remove(self.middle.clip_id, ripple=True)
        self.assertEqual(ripple.clips, (self.first, replace(self.last, start_ms=2000)))
        self.assertFalse(ripple.has_gaps)
        self.assertEqual(ripple.duration_ms, 5000)
        empty = self.original.remove(self.original.clips[0].clip_id, ripple=True)
        self.assertEqual(empty.duration_ms, 0)
        with self.assertRaises(ValidationError):
            empty.contiguous_ranges()

    def test_invalid_track_and_missing_clip(self):
        for clips in (
            (self.first, self.first),
            (self.middle, self.first),
            (TimelineClip(TrimRange(0, 0), 0),),
            (TimelineClip(TrimRange(0, 10001), 0),),
            (TimelineClip(TrimRange(0, 1000), -1),),
            (TimelineClip(TrimRange(0, 1000), MAX_DURATION_MS),),
        ):
            with self.subTest(clips=clips), self.assertRaises(ValidationError):
                ClipTrack(10000, clips)
        for index in (-1, 3, False, 1.5):
            with self.subTest(index=index), self.assertRaises(ValidationError):
                self.track.reorder(self.first.clip_id, index)
        missing = TimelineClip(TrimRange(0, 1), 0).clip_id
        for operation in (
            lambda: self.track.move(missing, 0),
            lambda: self.track.reorder(missing, 0),
            lambda: self.track.remove(missing, ripple=True),
        ):
            with self.assertRaises(ValidationError):
                operation()
