"""Preview an immutable arranged track using one local media player.

The player clock is authoritative only inside the active source interval.
Empty intervals use a monotonic clock. Native preview is not frame-exact
export timing; cuts that jump in the source require a decoder seek.
"""

from enum import Enum, auto
from time import monotonic_ns

from xenon.features.editing.domain.timeline import ClipTrack


class _Phase(Enum):
    IDLE = auto()
    SEEKING = auto()
    CLIP = auto()
    GAP = auto()


def _clock_ms():
    return monotonic_ns() // 1_000_000


class SequencePlayback:
    """Independent of Qt; a GUI timer calls tick while playback is requested."""

    SEEK_TIMEOUT_MS = 5000
    STALL_TIMEOUT_MS = 8000
    SEEK_TOLERANCE_MS = 20
    CLOCK_SLACK_MS = 250
    EOF_TOLERANCE_MS = 100
    INVALID_CLOCK_TIMEOUT_MS = 300

    def __init__(self, preview, *, clock_ms=_clock_ms):
        self._preview = preview
        self._clock_ms = clock_ms
        self.track: ClipTrack | None = None
        self.position_ms = 0
        self.duration_ms = 0
        self.message = ""
        self._phase = _Phase.IDLE
        self._index = 0
        self._target = 0
        self._deadline = 0
        self._last_source = 0
        self._last_progress = 0
        self._invalid_since = None
        self._gap_origin = 0
        self._gap_started = 0
        self._gap_end = 0

    @property
    def playing(self):
        # A seek or a silent gap is still part of the requested playback.
        return self._phase is not _Phase.IDLE

    @property
    def can_play(self):
        return (self.track is not None and bool(self.track.clips) and self._preview.can_seek
                and not self._preview.has_error)

    def set_track(self, track, position_ms, *, duration_ms=None):
        self.pause()
        self.track = track
        self.duration_ms = max(track.duration_ms, duration_ms or 0)
        self.position_ms = min(max(position_ms, 0), self.duration_ms)
        self.message = ""
        self.sync_preview()

    def clear(self):
        self.pause()
        self.track = None
        self.position_ms = 0
        self.duration_ms = 0
        self.message = ""

    def seek(self, position_ms):
        if self.track is not None:
            self.set_track(self.track, position_ms, duration_ms=self.duration_ms)

    def sync_preview(self):
        if self.track is None or self.playing:
            return
        location = self.track.source_at(self.position_ms)
        source_ms = location.source_ms if location is not None else None
        self._preview.set_gap_preview(source_ms is None)
        if source_ms is not None and self._preview.can_seek:
            if self._preview.position_ms != source_ms or self._preview.at_end:
                self._preview.seek(source_ms)

    def pause(self):
        # Set state before entering the native player (signals can be synchronous).
        self._phase = _Phase.IDLE
        self._preview.pause()

    def play(self):
        if self.playing or not self.can_play:
            return
        self.message = ""
        if self.position_ms >= self.duration_ms:
            self.position_ms = 0
        self._begin_interval()

    def _fail(self, message):
        self.message = message
        self.pause()
        self._preview.set_gap_preview(True)

    def _finish(self):
        self.position_ms = self.duration_ms
        self.pause()
        self.sync_preview()

    def _begin_interval(self):
        if self.position_ms >= self.duration_ms:
            self._finish()
            return
        for index, clip in enumerate(self.track.clips):
            if self.position_ms < clip.start_ms:
                self._begin_gap(clip.start_ms)
                return
            if self.position_ms < clip.end_ms:
                self._index = index
                self._target = clip.source_range.start_ms + self.position_ms - clip.start_ms
                self._deadline = self._clock_ms() + self.SEEK_TIMEOUT_MS
                self._phase = _Phase.SEEKING
                self._preview.set_gap_preview(True)
                self._preview.seek(self._target)
                self._poll_seek()
                return
        self._begin_gap(self.duration_ms)

    def _begin_gap(self, end):
        self._phase = _Phase.GAP
        self._gap_origin = self.position_ms
        self._gap_started = self._clock_ms()
        self._gap_end = end
        self._preview.set_gap_preview(True)

    def _poll_seek(self):
        if self._preview.can_seek:
            position = self._preview.position_ms
            clip = self.track.clips[self._index]
            native_duration = self._preview.duration_ms
            if native_duration > 0 and self._target >= native_duration:
                self._fail("The preview ended before the requested clip position.")
                return
            # A backend may round a seek slightly forward. Never start outside
            # this clip, at native EOF, or at an earlier source interval.
            if (self._target <= position <= self._target + self.SEEK_TOLERANCE_MS
                    and position < min(clip.source_range.end_ms, native_duration)):
                self._phase = _Phase.CLIP
                self._last_source = position
                self._last_progress = self._clock_ms()
                self._invalid_since = None
                self.position_ms = clip.start_ms + position - clip.source_range.start_ms
                self._preview.set_gap_preview(False)
                self._preview.start_playback()
                return
        if self._clock_ms() >= self._deadline:
            self._fail("Preview could not seek to the next clip. Try playing again or scrub to another position.")

    def _poll_clip(self):
        now = self._clock_ms()
        clip = self.track.clips[self._index]
        position = self._preview.position_ms
        # Some players reset the position on EOF. Only recognize that as a
        # completed interval if the native clock actually reached the end.
        native_duration = self._preview.duration_ms
        if self._preview.at_end and native_duration > 0:
            tolerance = min(self.EOF_TOLERANCE_MS, native_duration // 4)
            near_end = (position >= native_duration - tolerance
                        or native_duration - self._last_source <= now - self._last_progress + tolerance)
            if near_end:
                position = native_duration
                if position < clip.source_range.end_ms:
                    if (clip.source_range.end_ms == self.track.source_duration_ms
                            and clip.source_range.end_ms - position <= self.EOF_TOLERANCE_MS):
                        position = clip.source_range.end_ms
                    else:
                        self._fail("The preview ended before the current clip boundary.")
                        return
        # Read the current player's property, not queued position signals.
        # Reject backward or implausibly large forward jumps after a seek.
        if self._last_source <= position <= self._last_source + now - self._last_progress + self.CLOCK_SLACK_MS:
            self._invalid_since = None
            if position > self._last_source:
                self._last_source = position
                self._last_progress = now
            while position >= clip.source_range.end_ms:
                self.position_ms = clip.end_ms
                next_index = self._index + 1
                if next_index == len(self.track.clips):
                    self._begin_interval()
                    return
                following = self.track.clips[next_index]
                if (following.start_ms == clip.end_ms
                        and following.source_range.start_ms == clip.source_range.end_ms):
                    # A split with no source discontinuity needs no seek,
                    # unless the real decoder already reached a shorter EOF.
                    if self._preview.at_end and following.source_range.start_ms >= native_duration:
                        self._fail("The preview ended before the requested clip position.")
                        return
                    self._index = next_index
                    clip = following
                    continue
                self._begin_interval()
                return
            self.position_ms = clip.start_ms + position - clip.source_range.start_ms
        else:
            # A brief asynchronous correction can occur on a seek. Do not
            # let playback run indefinitely at an unrelated source position.
            if self._invalid_since is None:
                self._invalid_since = now
            elif now - self._invalid_since >= self.INVALID_CLOCK_TIMEOUT_MS:
                self._fail("The preview clock moved outside the active clip. Try playing again.")
                return
        if now - self._last_progress >= self.STALL_TIMEOUT_MS:
            self._fail("Sequence preview stopped responding. Try playing again or scrub to another position.")

    def tick(self):
        if not self.playing:
            return
        if self._preview.has_error:
            self._fail("The playback backend could not continue the sequence.")
        elif self._phase is _Phase.GAP:
            self.position_ms = min(
                self._gap_end, self._gap_origin + max(0, self._clock_ms() - self._gap_started),
            )
            if self.position_ms >= self._gap_end:
                self._begin_interval()
        elif self._phase is _Phase.SEEKING:
            self._poll_seek()
        elif self._phase is _Phase.CLIP:
            self._poll_clip()
