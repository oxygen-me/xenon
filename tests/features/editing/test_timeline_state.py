"""Timeline arithmetic must not depend on native media playback."""

import unittest

from xenon.features.editing.domain.models import TrimRange
from xenon.features.editing.presentation.timeline_state import TimelineState, format_timecode, parse_timecode
from xenon.features.editing.validation.source import MAX_DURATION_MS
from xenon.shared.errors import ValidationError


class TestTimelineState(unittest.TestCase):
    def test_timecodes_round_trip(self):
        for value in (0, 1, 999, 60001, 3600123, 30 * 86400000, MAX_DURATION_MS):
            with self.subTest(value=value):
                self.assertEqual(parse_timecode(format_timecode(value)), value)

    def test_invalid_timecodes(self):
        for value in ("", "-1:00:00.000", "00:60:00.000", "00:00:60.000",
                      "00:00:01", "00:00:00.0010", "00:0:00.000", "1e3"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_timecode(value)

    def test_playhead_and_range_independent(self):
        state = TimelineState.for_duration(6000).seek(1500).with_range(2500, 4500)
        self.assertEqual(state.position_ms, 1500)
        self.assertEqual(state.seek(7000).position_ms, 6000)
        self.assertEqual(state.seek(-1).position_ms, 0)
        self.assertEqual(state.seek(3000).trim, TrimRange(2500, 4500))
        self.assertEqual(state.reset_range().trim, TrimRange(0, 6000))
        self.assertEqual(state.reset_range().position_ms, 1500)

    def test_drag_clamps_nonempty_interval(self):
        state = TimelineState.for_duration(6000).with_range(1000, 4000)
        self.assertEqual(state.drag_boundary("start", 5000).trim, TrimRange(3999, 4000))
        self.assertEqual(state.drag_boundary("end", -5).trim, TrimRange(1000, 1001))
        self.assertEqual(state.drag_boundary("start", -5).start_ms, 0)
        self.assertEqual(state.drag_boundary("end", 8000).end_ms, 6000)
        for start, end in ((0, 0), (6000, 6000), (-1, 2000), (2000, 7000)):
            with self.assertRaises(ValidationError):
                state.with_range(start, end)
