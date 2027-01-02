"""Approximate native preview of independent lanes on a shared output clock.

Use the export planner's half-open intervals (including explicit gaps).
At a discontinuity pause both decoders, seek to the new lane positions,
and resume together only once every required endpoint is ready.
"""

from bisect import bisect_right
from dataclasses import dataclass

from xenon.features.editing.domain.composition import plan_timeline
from xenon.features.editing.domain.multitrack import LaneKind
from xenon.features.editing.presentation.sequence_playback import _clock_ms
from xenon.shared.errors import ValidationError


@dataclass(frozen=True)
class _Window:
    start: int
    end: int
    # Ordered video/audio source millisecond at the window start; None is gap.
    starts: tuple[int | None, int | None]


def _windows(timeline):
    plan = plan_timeline(timeline)
    lanes = {lane.kind: lane.intervals for lane in plan.lanes}
    boundaries = sorted({0, plan.duration_ms, *(point for intervals in lanes.values()
                        for interval in intervals for point in (interval.start_ms, interval.end_ms))})
    indices = {kind: 0 for kind in lanes}
    result = []
    for start, end in zip(boundaries, boundaries[1:]):
        positions = []
        for kind in LaneKind:
            intervals = lanes.get(kind)
            if intervals is None:
                positions.append(None)
                continue
            index = indices[kind]
            while intervals[index].end_ms <= start:
                index += 1
            indices[kind] = index
            interval = intervals[index]
            positions.append(None if interval.source is None else
                             interval.source.source_range.start_ms + start - interval.start_ms)
        result.append(_Window(start, end, tuple(positions)))
    return tuple(result)


class IndependentPlayback:
    SEEK_TIMEOUT_MS = 5000
    SEEK_TOLERANCE_MS = 40
    DRIFT_TOLERANCE_MS = 250
    DRIFT_GRACE_MS = 300
    EOF_TOLERANCE_MS = 100

    def __init__(self, video, audio, *, clock_ms=_clock_ms):
        self._endpoints = (video, audio)
        self._clock_ms = clock_ms
        self.position_ms = self.duration_ms = 0
        self.message = ""
        self._windows = ()
        self._starts = ()
        self._required = (False, False)
        self._phase = "idle"
        self._window = None
        self._origin = self._started = self._deadline = 0
        self._targets = (None, None)
        self._drift_since = None
        self._retried = False
        self._ended = set()
        self._seek_sent = set()

    @property
    def playing(self):
        return self._phase != "idle"

    @property
    def can_play(self):
        return bool(self._windows) and all(
            endpoint is not None and endpoint.can_seek and not endpoint.has_error
            for endpoint, required in zip(self._endpoints, self._required) if required
        )

    @property
    def status(self):
        for endpoint, required in zip(self._endpoints, self._required):
            if required and (endpoint is None or not endpoint.can_seek):
                return getattr(endpoint, "status", "") or "Loading independent track preview…"
        return ""

    def set_timeline(self, timeline, position_ms):
        self.pause()
        self.message = ""
        self.duration_ms = timeline.duration_ms
        self.position_ms = min(max(0, position_ms), self.duration_ms)
        try:
            self._windows = _windows(timeline) if self.duration_ms else ()
        except ValidationError as error:
            self._windows = ()
            self.message = str(error)
        self._starts = tuple(window.start for window in self._windows)
        self._required = tuple(any(window.starts[index] is not None for window in self._windows)
                               for index in range(2))
        self.sync_preview()

    def _window_at(self):
        if not self._windows or self.position_ms >= self.duration_ms:
            return None
        return self._windows[bisect_right(self._starts, self.position_ms) - 1]

    def _positions(self, window):
        if window is None:
            return None, None
        return tuple(None if start is None else start + self.position_ms - window.start
                     for start in window.starts)

    def _blank(self):
        for endpoint in self._endpoints:
            if endpoint is not None:
                endpoint.set_gap_preview(True)
                endpoint.pause()

    def sync_preview(self):
        """Scrub without playing either lane; an absent video is always black."""
        if self.playing:
            return
        self._blank()
        for endpoint, target in zip(self._endpoints, self._positions(self._window_at())):
            if endpoint is not None and target is not None and endpoint.can_seek and not endpoint.has_error:
                if target < endpoint.duration_ms:
                    endpoint.seek(target)
                    endpoint.set_gap_preview(False)

    def seek(self, position_ms):
        self.pause()
        self.position_ms = min(max(0, position_ms), self.duration_ms)
        self.message = ""
        self.sync_preview()

    def pause(self):
        self._phase = "idle"
        for endpoint in self._endpoints:
            if endpoint is not None:
                endpoint.pause()

    def clear(self):
        self.pause()
        self._blank()
        self._windows = self._starts = ()
        self.position_ms = self.duration_ms = 0
        self.message = ""

    def play(self):
        if self.playing or not self.can_play:
            return
        self.message = ""
        if self.position_ms >= self.duration_ms:
            self.position_ms = 0
        self._begin_window()

    def _fail(self, message):
        self.message = message
        self.pause()
        self._blank()

    def _finish(self):
        self.position_ms = self.duration_ms
        self.pause()
        self._blank()

    def _begin_window(self, *, retry=False):
        window = self._window_at()
        if window is None:
            self._finish()
            return
        self._window = window
        self._retried = retry
        self._phase = "seeking"
        self._targets = self._positions(window)
        self._deadline = self._clock_ms() + self.SEEK_TIMEOUT_MS
        self._ended.clear()
        self._seek_sent.clear()
        self._blank()
        for index, (endpoint, target) in enumerate(zip(self._endpoints, self._targets)):
            if target is None:
                continue
            if endpoint is None or endpoint.has_error or (endpoint.can_seek and target >= endpoint.duration_ms):
                self._fail("A preview decoder ended before the requested clip position.")
                return
            if endpoint.can_seek:
                self._seek_sent.add(index)
                endpoint.seek(target)
        self._poll_seek()

    def _poll_seek(self):
        ready = True
        for index, (endpoint, target) in enumerate(zip(self._endpoints, self._targets)):
            if target is None:
                continue
            if endpoint is None or endpoint.has_error:
                self._fail("A preview decoder could not open the requested clip.")
                return
            if endpoint.can_seek and index not in self._seek_sent:
                self._seek_sent.add(index)
                endpoint.seek(target)
            source_end = target + self._window.end - self.position_ms
            if not (endpoint.can_seek and target <= endpoint.position_ms <= target + self.SEEK_TOLERANCE_MS
                    and endpoint.position_ms < min(source_end, endpoint.duration_ms)):
                ready = False
        if not ready:
            if self._clock_ms() >= self._deadline:
                self._fail("Independent preview could not seek both tracks. Try playing again.")
            return
        self._phase = "running"
        self._origin = self.position_ms
        self._started = self._clock_ms()
        self._drift_since = None
        for endpoint, target in zip(self._endpoints, self._targets):
            if target is not None:
                endpoint.set_gap_preview(False)
                endpoint.start_playback()

    def tick(self):
        if not self.playing:
            return
        if self._phase == "seeking":
            self._poll_seek()
            return
        now = self._clock_ms()
        position = min(self._window.end, self._origin + max(0, now - self._started))
        drift = False
        for index, (endpoint, source_start) in enumerate(zip(self._endpoints, self._window.starts)):
            if source_start is None:
                continue
            if endpoint.has_error:
                self._fail("A preview decoder could not continue the edited track.")
                return
            source_end = source_start + self._window.end - self._window.start
            expected = source_start + position - self._window.start
            actual = endpoint.position_ms
            if endpoint.at_end:
                actual = endpoint.duration_ms
                if source_end - actual > self.EOF_TOLERANCE_MS:
                    self._fail("A preview decoder ended before the edited track boundary.")
                    return
            if actual >= source_end or endpoint.at_end:
                # Native clocks can run slightly ahead. Never let a decoder
                # play beyond its source interval while the other lane runs.
                if index not in self._ended:
                    endpoint.set_gap_preview(True)
                    self._ended.add(index)
                drift |= source_end - expected > self.DRIFT_TOLERANCE_MS
            elif abs(actual - expected) > self.DRIFT_TOLERANCE_MS:
                drift = True
        self.position_ms = position
        if position >= self._window.end:
            self._begin_window()
            return
        if not drift:
            self._drift_since = None
        elif self._drift_since is None:
            self._drift_since = now
        elif now - self._drift_since >= self.DRIFT_GRACE_MS:
            if self._retried:
                self._fail("The preview decoders could not stay synchronized. Try playing again.")
            else:
                self._begin_window(retry=True)
