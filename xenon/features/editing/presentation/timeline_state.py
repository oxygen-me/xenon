"""Integer-millisecond timeline state independent of Qt and the player."""

from dataclasses import dataclass
import re

from xenon.features.editing.domain.models import TrimRange
from xenon.features.editing.validation.request import validate_trim_range
from xenon.shared.errors import ValidationError


_TIMECODE = re.compile(r"([0-9]{1,13}):([0-5][0-9]):([0-5][0-9])\.([0-9]{3})")


def format_timecode(milliseconds: int) -> str:
    hours, remainder = divmod(milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, fraction = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:03d}"


def parse_timecode(text: str) -> int:
    match = _TIMECODE.fullmatch(text.strip())
    if match is None:
        raise ValidationError("Enter time as HH:MM:SS.mmm.")
    hours, minutes, seconds, fraction = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + fraction


@dataclass(frozen=True)
class TimelineState:
    duration_ms: int = 0
    start_ms: int = 0
    end_ms: int = 0
    position_ms: int = 0

    @classmethod
    def for_duration(cls, duration_ms: int):
        validate_trim_range(TrimRange(0, duration_ms), duration_ms)
        return cls(duration_ms, 0, duration_ms)

    @property
    def trim(self) -> TrimRange:
        return TrimRange(self.start_ms, self.end_ms)

    def seek(self, milliseconds: int):
        return TimelineState(
            self.duration_ms, self.start_ms, self.end_ms,
            max(0, min(milliseconds, self.duration_ms)),
        )

    def with_range(self, start_ms: int, end_ms: int):
        validate_trim_range(TrimRange(start_ms, end_ms), self.duration_ms)
        return TimelineState(self.duration_ms, start_ms, end_ms, self.position_ms)

    def drag_boundary(self, boundary: str, milliseconds: int):
        if boundary == "start":
            return self.with_range(max(0, min(milliseconds, self.end_ms - 1)), self.end_ms)
        if boundary == "end":
            return self.with_range(self.start_ms, max(self.start_ms + 1, min(milliseconds, self.duration_ms)))
        raise ValueError("Unknown trim boundary.")

    def reset_range(self):
        return self.with_range(0, self.duration_ms) if self.duration_ms else self
