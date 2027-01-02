"""Plan independent lane rendering against one immutable output clock.

Rendering video and audio separately avoids introducing video cut points
when only audio is edited (and vice versa). Padding is explicit, including
the tail of a shorter lane. Empty lanes are intentional omissions, not
tracks full of fabricated media.
"""

from dataclasses import dataclass
from uuid import UUID

from xenon.features.editing.domain.models import MAX_DURATION_MS, TrimRange
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind, TimelineLane
from xenon.shared.errors import ValidationError


@dataclass(frozen=True)
class SourceSpan:
    source_id: UUID
    stream_indices: tuple[int, ...]
    source_range: TrimRange


@dataclass(frozen=True)
class LaneRenderInterval:
    start_ms: int
    duration_ms: int
    source: SourceSpan | None

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


@dataclass(frozen=True)
class LaneRenderPlan:
    kind: LaneKind
    intervals: tuple[LaneRenderInterval, ...]


@dataclass(frozen=True)
class TimelineRenderPlan:
    timeline: EditTimeline
    lanes: tuple[LaneRenderPlan, ...]

    @property
    def duration_ms(self) -> int:
        return self.timeline.duration_ms


def plan_timeline(timeline: EditTimeline) -> TimelineRenderPlan:
    """Retain all nonempty lanes and represent every output millisecond.

    The plan is metadata-only. Actual capabilities, file fingerprints,
    stream geometry and sample/timestamp behavior are execution checks.
    """
    if not isinstance(timeline, EditTimeline) or not timeline.duration_ms:
        raise ValidationError("Add or retain at least one clip before exporting.")
    if timeline.duration_ms > MAX_DURATION_MS // 1000:
        raise ValidationError("The arranged timeline exceeds FFmpeg's supported duration.")
    lanes = tuple(
        LaneRenderPlan(kind, _intervals(lane, timeline.duration_ms))
        for kind in LaneKind
        if (lane := timeline.lane(kind)) is not None and lane.clips
    )
    return TimelineRenderPlan(timeline, lanes)


def _intervals(lane: TimelineLane, duration_ms: int) -> tuple[LaneRenderInterval, ...]:
    result = []
    end = 0
    for clip in lane.clips:
        if clip.start_ms > end:
            result.append(LaneRenderInterval(end, clip.start_ms - end, None))
        previous = result[-1] if result else None
        span = SourceSpan(clip.source_id, clip.stream_indices, clip.source_range)
        if (previous is not None and previous.source is not None and clip.start_ms == end
                and previous.source.source_id == span.source_id
                and previous.source.stream_indices == span.stream_indices
                and previous.source.source_range.end_ms == span.source_range.start_ms):
            merged = SourceSpan(span.source_id, span.stream_indices,
                                TrimRange(previous.source.source_range.start_ms, span.source_range.end_ms))
            result[-1] = LaneRenderInterval(previous.start_ms, previous.duration_ms + clip.duration_ms, merged)
        else:
            result.append(LaneRenderInterval(clip.start_ms, clip.duration_ms, span))
        end = clip.end_ms
    if end < duration_ms:
        result.append(LaneRenderInterval(end, duration_ms - end, None))
    return tuple(result)
