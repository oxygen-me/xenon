"""Independent native playback scheduling without a decoder or wall-clock sleep."""

import unittest

from xenon.features.editing.domain.models import TrimRange
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.features.editing.presentation.independent_playback import IndependentPlayback
from tests.features.editing.test_multitrack import source
from tests.features.editing.test_sequence_playback import FakePreview


class TestIndependentPlayback(unittest.TestCase):
    def setUp(self):
        self.video, self.audio = FakePreview(), FakePreview()
        self.now = 1000
        self.transport = IndependentPlayback(self.video, self.audio, clock_ms=lambda: self.now)
        self.timeline = EditTimeline.from_source(source())
        self.audio_id = self.timeline.lane(LaneKind.AUDIO).clips[0].clip_id
        self.video_id = self.timeline.lane(LaneKind.VIDEO).clips[0].clip_id
        self.timeline = self.timeline.unlink(self.audio_id)

    def advance(self, time, video=None, audio=None):
        self.now += time
        for endpoint, position in ((self.video, video), (self.audio, audio)):
            if position is not None:
                endpoint.position_ms = position
        self.transport.tick()

    def test_audio_offset_produces_leading_silence_and_trailing_black(self):
        timeline = self.timeline.move(self.audio_id, 1000)
        self.transport.set_timeline(timeline, 0)
        self.transport.play()
        self.assertTrue(self.video.playing)
        self.assertFalse(self.video.gap)
        self.assertTrue(self.audio.gap)
        self.assertFalse(self.audio.playing)
        self.advance(1000, video=1000)
        self.assertEqual(self.transport.position_ms, 1000)
        self.assertEqual(self.video.position_ms, 1000)
        self.assertEqual(self.audio.position_ms, 0)
        self.assertTrue(self.video.playing and self.audio.playing)
        self.advance(5000, video=6000, audio=5000)
        self.assertEqual(self.transport.position_ms, 6000)
        self.assertTrue(self.video.gap)
        self.assertFalse(self.video.playing)
        self.assertFalse(self.audio.gap)
        self.assertEqual(self.audio.position_ms, 5000)
        self.assertTrue(self.audio.playing)
        self.advance(1000, audio=6000)
        self.assertEqual(self.transport.position_ms, 7000)
        self.assertFalse(self.transport.playing or self.video.playing or self.audio.playing)
        self.assertTrue(self.video.gap and self.audio.gap)

    def test_internal_video_gap_and_scrub_positions(self):
        timeline = self.timeline.split_at(self.video_id, 3000)
        last = timeline.lane(LaneKind.VIDEO).clips[-1]
        timeline = timeline.move(last.clip_id, 4500)
        self.transport.set_timeline(timeline, 3500)
        self.assertTrue(self.video.gap)
        self.assertFalse(self.audio.gap)
        self.assertEqual(self.audio.position_ms, 3500)
        self.transport.play()
        self.assertTrue(self.audio.playing)
        self.advance(1000, audio=4500)
        self.assertEqual(self.video.position_ms, 3000)
        self.assertEqual(self.audio.position_ms, 4500)
        self.assertTrue(self.video.playing and self.audio.playing)
        self.transport.seek(5000)
        self.assertEqual(self.video.position_ms, 3500)
        self.assertEqual(self.audio.position_ms, 5000)
        self.assertFalse(self.video.playing or self.audio.playing)
        self.transport.seek(6500)
        self.assertFalse(self.video.gap)
        self.assertTrue(self.audio.gap)
        self.transport.seek(7500)
        self.assertTrue(self.video.gap and self.audio.gap)

    def test_omitted_lanes_do_not_require_missing_decoder(self):
        audio_only = self.timeline.remove(self.video_id, ripple=False)
        self.video.has_error = True
        self.video.can_seek = False
        self.transport.set_timeline(audio_only, 0)
        self.assertTrue(self.transport.can_play)
        self.transport.play()
        self.assertTrue(self.video.gap)
        self.assertTrue(self.audio.playing)
        video_only = self.timeline.remove(self.audio_id, ripple=False)
        self.video.can_seek = True
        self.video.has_error = False
        transport = IndependentPlayback(self.video, None, clock_ms=lambda: self.now)
        transport.set_timeline(video_only, 1000)
        self.assertTrue(transport.can_play)
        transport.play()
        self.assertTrue(self.video.playing)

    def test_both_seek_before_either_resumes_and_pause_cancels_wait(self):
        timeline = self.timeline.move(self.audio_id, 1000)
        self.transport.set_timeline(timeline, 1300)
        self.audio.position_ms = 1000
        self.audio.defer_seek = True
        self.transport.play()
        self.assertTrue(self.transport.playing)
        self.assertTrue(self.video.gap and self.audio.gap)
        self.assertFalse(self.video.playing or self.audio.playing)
        self.advance(100)
        self.assertEqual(self.transport.position_ms, 1300)
        self.audio.position_ms = 300
        self.advance(10)
        self.assertTrue(self.video.playing and self.audio.playing)
        self.transport.pause()
        self.transport.seek(1500)
        self.transport.play()
        self.transport.pause()
        self.audio.position_ms = 500
        self.advance(5000)
        self.assertFalse(self.video.playing or self.audio.playing)

    def test_seek_timeout_and_persistent_drift_fail_black_and_silent(self):
        timeline = self.timeline.move(self.audio_id, 1000)
        self.transport.set_timeline(timeline, 2000)
        self.audio.defer_seek = True
        self.audio.position_ms = 5000
        self.transport.play()
        self.advance(self.transport.SEEK_TIMEOUT_MS)
        self.assertIn("seek", self.transport.message)
        self.assertFalse(self.transport.playing)
        self.assertTrue(self.video.gap and self.audio.gap)
        self.audio.defer_seek = False
        self.transport.play()
        # Two sustained divergent samples trigger one bounded resync.
        self.advance(400, video=2400, audio=1000)
        self.advance(400, video=2800, audio=1000)
        self.assertTrue(self.transport.playing)
        self.assertEqual(self.audio.position_ms, 1800)
        self.advance(400, video=3200, audio=1800)
        self.advance(400, video=3600, audio=1800)
        self.assertFalse(self.transport.playing)
        self.assertIn("synchronized", self.transport.message)
        self.assertTrue(self.video.gap and self.audio.gap)

    def test_native_clock_ahead_never_plays_past_lane_interval(self):
        timeline = self.timeline.trim(self.video_id, TrimRange(0, 3000))
        self.transport.set_timeline(timeline, 2800)
        self.transport.play()
        self.advance(80, video=3000, audio=2880)
        self.assertTrue(self.video.gap)
        self.assertFalse(self.video.playing)
        self.assertTrue(self.audio.playing)
        self.advance(120, audio=3000)
        self.assertEqual(self.transport.position_ms, 3000)
        self.assertTrue(self.video.gap)
        self.assertTrue(self.audio.playing)
