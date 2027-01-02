"""Composed playback ordering, native seek handling and silent gap clock."""

import unittest

from xenon.features.editing.domain.models import TrimRange
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.features.editing.presentation.sequence_playback import SequencePlayback


class FakePreview:
    def __init__(self):
        self.can_seek = True
        self.has_error = False
        self.position_ms = 0
        self.duration_ms = 6000
        self.at_end = False
        self.playing = False
        self.gap = False
        self.defer_seek = False
        self.seeks = []
        self.starts = 0

    def pause(self):
        self.playing = False

    def start_playback(self):
        self.playing = True
        self.starts += 1
        self.at_end = False

    def seek(self, position_ms):
        self.seeks.append(position_ms)
        if not self.defer_seek:
            self.position_ms = position_ms
            self.at_end = False

    def set_gap_preview(self, active):
        self.gap = active
        if active:
            self.pause()


class TestSequencePlayback(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.preview = FakePreview()
        self.transport = SequencePlayback(self.preview, clock_ms=lambda: self.now)
        self.track = ClipTrack.from_trim(6000, TrimRange(0, 6000)).split_at(2000).split_at(4000)
        self.first, self.second, self.third = self.track.clips

    def advance(self, elapsed, source=None, *, eof=False):
        self.now += elapsed
        if source is not None:
            self.preview.position_ms = source
        self.preview.at_end = eof
        self.transport.tick()

    def test_reordered_clips_follow_output_clock_and_stop(self):
        track = self.track.reorder(self.first.clip_id, 2)
        self.transport.set_track(track, 0)
        self.transport.play()
        self.assertTrue(self.transport.playing)
        self.assertEqual(self.preview.position_ms, 2000)
        self.advance(700, 2700)
        self.assertEqual(self.transport.position_ms, 700)
        seeks = len(self.preview.seeks)
        self.advance(1600, 4300)
        self.assertEqual(self.transport.position_ms, 2300)
        self.assertEqual(len(self.preview.seeks), seeks)  # contiguous source split
        self.advance(1700, 6000, eof=True)
        self.assertEqual(self.transport.position_ms, 4000)
        self.assertEqual(self.preview.seeks[-1], 0)
        self.assertTrue(self.preview.playing)
        self.advance(2000, 2000)
        self.assertEqual(self.transport.position_ms, 6000)
        self.assertFalse(self.transport.playing)
        self.assertFalse(self.preview.playing)
        self.assertTrue(self.preview.gap)
        self.transport.play()
        self.assertEqual(self.transport.position_ms, 0)
        self.assertEqual(self.preview.seeks[-1], 2000)

    def test_gap_clock_pause_resume_then_next_clip(self):
        track = self.track.move(self.second.clip_id, 7500)
        self.transport.set_track(track, 1500)
        self.transport.play()
        self.advance(500, 2000)
        self.assertTrue(self.transport.playing)
        self.assertTrue(self.preview.gap)
        self.assertFalse(self.preview.playing)
        self.advance(300)
        self.assertEqual(self.transport.position_ms, 2300)
        self.transport.pause()
        self.advance(9000, 6000)
        self.assertEqual(self.transport.position_ms, 2300)
        self.transport.play()
        self.advance(1700, 0)
        self.assertEqual(self.transport.position_ms, 4000)
        self.assertEqual(self.preview.seeks[-1], 4000)
        self.assertFalse(self.preview.gap)
        self.advance(2000, 6000, eof=True)
        self.assertEqual(self.transport.position_ms, 6000)
        self.assertTrue(self.preview.gap)
        self.advance(1500)
        self.assertEqual(self.transport.position_ms, 7500)
        self.assertEqual(self.preview.seeks[-1], 2000)
        self.advance(2000, 4000)
        self.assertEqual(self.transport.position_ms, 9500)
        self.assertFalse(self.transport.playing)

    def test_repeated_source_interval_has_independent_output_positions(self):
        track = ClipTrack(6000, (
            TimelineClip(TrimRange(1000, 2000), 0),
            TimelineClip(TrimRange(1000, 2000), 1000),
        ))
        self.transport.set_track(track, 0)
        self.transport.play()
        self.advance(1000, 2000)
        self.assertEqual(self.transport.position_ms, 1000)
        self.assertEqual(self.preview.seeks[-1], 1000)
        self.advance(500, 1500)
        self.assertEqual(self.transport.position_ms, 1500)
        self.advance(500, 2000)
        self.assertEqual(self.transport.position_ms, 2000)
        self.assertFalse(self.transport.playing)

    def test_leading_gap_and_empty_track(self):
        track = ClipTrack(6000, (TimelineClip(TrimRange(1200, 2400), 800),))
        self.transport.set_track(track, 0)
        self.transport.play()
        self.assertTrue(self.preview.gap)
        self.advance(800)
        self.assertTrue(self.preview.playing)
        self.assertEqual(self.preview.seeks[-1], 1200)
        self.transport.set_track(ClipTrack(6000, ()), 9000)
        self.transport.play()
        self.assertEqual(self.transport.position_ms, 0)
        self.assertFalse(self.transport.playing)
        self.assertTrue(self.preview.gap)

    def test_async_seek_does_not_play_stale_interval(self):
        track = self.track.reorder(self.third.clip_id, 0)
        self.transport.set_track(track, 0)
        self.preview.position_ms = 1000
        self.preview.defer_seek = True
        self.transport.play()
        self.assertTrue(self.transport.playing)
        self.assertFalse(self.preview.playing)
        self.advance(100, 6000)
        self.assertEqual(self.transport.position_ms, 0)
        self.assertFalse(self.preview.playing)
        self.advance(50, 4000)
        self.assertTrue(self.preview.playing)
        self.advance(250, 4250)
        self.assertEqual(self.transport.position_ms, 250)
        self.transport.seek(3000)
        self.assertFalse(self.transport.playing)
        self.advance(300, 4800)
        self.assertEqual(self.transport.position_ms, 3000)

    def test_seek_timeout_and_backend_error_stop_with_feedback(self):
        self.transport.set_track(self.track, 2000)
        self.preview.position_ms = 5000
        self.preview.defer_seek = True
        self.transport.play()
        self.advance(self.transport.SEEK_TIMEOUT_MS)
        self.assertFalse(self.transport.playing)
        self.assertIn("seek", self.transport.message)
        self.preview.defer_seek = False
        self.transport.play()
        self.assertTrue(self.preview.playing)
        self.preview.has_error = True
        self.advance(20)
        self.assertFalse(self.transport.playing)
        self.assertFalse(self.preview.playing)
        self.assertIn("backend", self.transport.message)

    def test_stale_position_and_stalled_native_clock(self):
        self.transport.set_track(self.track, 2000)
        self.transport.play()
        self.advance(50, 1000)
        self.assertEqual(self.transport.position_ms, 2000)
        self.advance(50, 5900)
        self.assertEqual(self.transport.position_ms, 2000)
        self.advance(100, 2200)
        self.assertEqual(self.transport.position_ms, 2200)
        self.advance(self.transport.STALL_TIMEOUT_MS, 2200)
        self.assertFalse(self.transport.playing)
        self.assertIn("responding", self.transport.message)

    def test_persistent_unrelated_position_stops_promptly(self):
        self.transport.set_track(self.track, 2000)
        self.transport.play()
        self.advance(20, 0)
        self.advance(self.transport.INVALID_CLOCK_TIMEOUT_MS, 0)
        self.assertFalse(self.preview.playing)
        self.assertFalse(self.transport.playing)
        self.assertIn("outside", self.transport.message)

    def test_early_native_eof_is_not_a_completed_clip(self):
        self.preview.duration_ms = 4000
        self.transport.set_track(self.track, 3000)
        self.transport.play()
        self.advance(1000, 4000, eof=True)
        # The first interval legitimately ended; the next source range is not
        # available. Do not start the player at EOF and accidentally rewind.
        self.assertFalse(self.transport.playing)
        self.assertFalse(self.preview.playing)
        self.assertIn("ended before", self.transport.message)

    def test_near_source_eof_rounding_is_tolerated(self):
        self.preview.duration_ms = 5970
        self.transport.set_track(self.track, 5000)
        self.transport.play()
        self.advance(970, 5970, eof=True)
        self.assertEqual(self.transport.position_ms, 6000)
        self.assertFalse(self.transport.playing)

    def test_clear_and_track_replacement_cancel_pending_play(self):
        self.transport.set_track(self.track, 0)
        self.transport.play()
        new = self.track.move(self.first.clip_id, 7000)
        self.transport.set_track(new, 0)
        self.assertFalse(self.transport.playing)
        self.assertTrue(self.preview.gap)
        self.transport.play()
        self.transport.clear()
        self.advance(20000)
        self.assertIsNone(self.transport.track)
        self.assertEqual(self.transport.position_ms, 0)
        self.assertFalse(self.preview.playing)

    def test_context_trim_blanks_leading_and_trailing_source_intervals(self):
        track = ClipTrack(6000, (TimelineClip(TrimRange(1000, 3500), 1000),))
        self.transport.set_track(track, 0, duration_ms=6000)
        self.assertTrue(self.preview.gap)
        self.transport.play()
        self.advance(1000)
        self.assertFalse(self.preview.gap)
        self.assertTrue(self.preview.playing)
        self.assertEqual(self.preview.position_ms, 1000)
        self.advance(2500, 3500)
        self.assertEqual(self.transport.position_ms, 3500)
        self.assertTrue(self.preview.gap)
        self.assertFalse(self.preview.playing)
        self.assertTrue(self.transport.playing)
        self.advance(2499)
        self.assertEqual(self.transport.position_ms, 5999)
        self.assertTrue(self.preview.gap)
        self.advance(1)
        self.assertFalse(self.transport.playing)
        self.assertTrue(self.preview.gap)
        self.transport.seek(3000)
        self.assertFalse(self.preview.gap)
        self.assertEqual(self.preview.position_ms, 3000)
        self.transport.seek(3500)
        self.assertTrue(self.preview.gap)
