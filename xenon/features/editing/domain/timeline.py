"""Immutable single-source, single-track clip timeline.

A clip stores a source-relative range independently of its absolute placement
on the edit timeline. No operation touches the media file.
"""

from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from xenon.features.editing.domain.models import MAX_DURATION_MS, TrimRange
from xenon.shared.errors import ValidationError


def validate_trim_range(trim: TrimRange, duration_ms: int) -> None:
    if not isinstance(trim, TrimRange):
        raise ValidationError("Invalid trim range.")
    if type(duration_ms) is not int or not 1 <= duration_ms <= MAX_DURATION_MS:
        raise ValidationError("Invalid source timeline duration.")
    if type(trim.start_ms) is not int or type(trim.end_ms) is not int:
        raise ValidationError("Trim positions must be whole milliseconds.")
    if not 0 <= trim.start_ms < trim.end_ms <= duration_ms:
        raise ValidationError("The trim range must be inside the source duration and nonempty.")


def _validate_position(position_ms):
    if type(position_ms) is not int or not 0 <= position_ms <= MAX_DURATION_MS:
        raise ValidationError("The clip position must be a nonnegative whole millisecond.")


@dataclass(frozen=True)
class TimelineClip:
    """One nonempty source range placed on the timeline."""

    source_range: TrimRange
    start_ms: int
    clip_id: UUID = field(default_factory=uuid4)

    @property
    def duration_ms(self) -> int:
        return self.source_range.duration_ms

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


@dataclass(frozen=True)
class ClipPosition:
    clip_id: UUID
    source_ms: int


@dataclass(frozen=True)
class ClipTrack:
    """Ordered, non-overlapping clips. Gaps can be represented explicitly."""

    source_duration_ms: int
    clips: tuple[TimelineClip, ...]

    def __post_init__(self):
        if type(self.source_duration_ms) is not int or not 1 <= self.source_duration_ms <= MAX_DURATION_MS:
            raise ValidationError("Invalid source timeline duration.")
        if not isinstance(self.clips, tuple):
            raise ValidationError("The track must contain an immutable clip collection.")
        ids = set()
        previous_end = 0
        for clip in self.clips:
            if not isinstance(clip, TimelineClip) or not isinstance(clip.clip_id, UUID):
                raise ValidationError("Invalid timeline clip.")
            if clip.clip_id in ids:
                raise ValidationError("Duplicate timeline clip.")
            ids.add(clip.clip_id)
            validate_trim_range(clip.source_range, self.source_duration_ms)
            _validate_position(clip.start_ms)
            if clip.start_ms < previous_end:
                raise ValidationError("Clips cannot overlap or be out of order.")
            if clip.end_ms > MAX_DURATION_MS:
                raise ValidationError("The clip extends beyond the supported timeline.")
            previous_end = clip.end_ms

    @classmethod
    def from_trim(cls, source_duration_ms: int, trim: TrimRange):
        """Start a new track with the currently retained source range."""
        return cls(source_duration_ms, (TimelineClip(trim, 0),))

    @property
    def duration_ms(self) -> int:
        return self.clips[-1].end_ms if self.clips else 0

    @property
    def has_gaps(self) -> bool:
        end = 0
        for clip in self.clips:
            if clip.start_ms != end:
                return True
            end = clip.end_ms
        return False

    def _index(self, clip_id: UUID) -> int:
        for index, clip in enumerate(self.clips):
            if clip.clip_id == clip_id:
                return index
        raise ValidationError("The selected clip is no longer on the track.")

    def clip_at(self, position_ms: int) -> TimelineClip | None:
        """Resolve a half-open timeline interval; gaps and the end have no clip."""
        _validate_position(position_ms)
        for clip in self.clips:
            if position_ms < clip.start_ms:
                break
            if position_ms < clip.end_ms:
                return clip
        return None

    def source_at(self, position_ms: int) -> ClipPosition | None:
        clip = self.clip_at(position_ms)
        if clip is None:
            return None
        return ClipPosition(clip.clip_id, clip.source_range.start_ms + position_ms - clip.start_ms)

    def timeline_at(self, clip_id: UUID, source_ms: int) -> int:
        """Convert a player's source position using the particular active clip.

        Accept the exact end for playback-boundary handling, not for splitting.
        """
        clip = self.clips[self._index(clip_id)]
        if type(source_ms) is not int or not clip.source_range.start_ms <= source_ms <= clip.source_range.end_ms:
            raise ValidationError("The playback position is outside the selected clip.")
        return clip.start_ms + source_ms - clip.source_range.start_ms

    def split_at(self, position_ms: int):
        """Cut the clip under the playhead into two independently movable clips."""
        clip = self.clip_at(position_ms)
        if clip is None or position_ms == clip.start_ms:
            raise ValidationError("Place the playhead strictly inside a clip to split it.")
        index = self._index(clip.clip_id)
        source_ms = clip.source_range.start_ms + position_ms - clip.start_ms
        left = replace(clip, source_range=TrimRange(clip.source_range.start_ms, source_ms))
        right = TimelineClip(TrimRange(source_ms, clip.source_range.end_ms), position_ms)
        return ClipTrack(self.source_duration_ms, (*self.clips[:index], left, right, *self.clips[index + 1:]))

    def trim(self, clip_id: UUID, source_range: TrimRange):
        """Trim or extend one clip while preserving its retained output positions."""
        validate_trim_range(source_range, self.source_duration_ms)
        index = self._index(clip_id)
        clip = self.clips[index]
        trimmed = replace(clip, source_range=source_range,
                          start_ms=clip.start_ms + source_range.start_ms - clip.source_range.start_ms)
        return ClipTrack(self.source_duration_ms, (*self.clips[:index], trimmed, *self.clips[index + 1:]))

    def move(self, clip_id: UUID, start_ms: int):
        """Free placement: move only this clip, rejecting overlaps without deleting media."""
        _validate_position(start_ms)
        index = self._index(clip_id)
        clip = self.clips[index]
        if clip.start_ms == start_ms:
            return self
        moved = replace(clip, start_ms=start_ms)
        others = (*self.clips[:index], *self.clips[index + 1:], moved)
        return ClipTrack(self.source_duration_ms, tuple(sorted(others, key=lambda item: item.start_ms)))

    def reorder(self, clip_id: UUID, insertion_index: int):
        """Gapless insertion/reorder. Index is in the list after removing the clip.

        Reject tracks with existing gaps rather than implicitly removing them.
        """
        if self.has_gaps:
            raise ValidationError("Close gaps explicitly before using gapless reorder.")
        index = self._index(clip_id)
        if type(insertion_index) is not int or not 0 <= insertion_index < len(self.clips):
            raise ValidationError("Invalid clip insertion index.")
        clips = list(self.clips)
        clips.insert(insertion_index, clips.pop(index))
        return self._packed(clips)

    def close_gaps(self):
        """Explicitly compact the track without changing source ranges or clip order."""
        return self._packed(self.clips)

    def _packed(self, clips):
        result = []
        position = 0
        for clip in clips:
            result.append(replace(clip, start_ms=position))
            position += clip.duration_ms
        return ClipTrack(self.source_duration_ms, tuple(result))

    def remove(self, clip_id: UUID, *, ripple: bool):
        """Remove one timeline clip, optionally shifting later ones by its duration."""
        if type(ripple) is not bool:
            raise ValidationError("Choose whether to close the removed clip's space.")
        index = self._index(clip_id)
        removed = self.clips[index]
        later = self.clips[index + 1:]
        if ripple:
            later = tuple(replace(clip, start_ms=clip.start_ms - removed.duration_ms) for clip in later)
        return ClipTrack(self.source_duration_ms, (*self.clips[:index], *later))

    def single_source_range(self) -> TrimRange | None:
        """Return an equivalent trim if the arrangement has no actual seams."""
        if not self.clips or self.has_gaps:
            return None
        if any(left.source_range.end_ms != right.source_range.start_ms
               for left, right in zip(self.clips, self.clips[1:])):
            return None
        return TrimRange(self.clips[0].source_range.start_ms, self.clips[-1].source_range.end_ms)

    def contiguous_ranges(self) -> tuple[TrimRange, ...]:
        """Ordered source ranges for a future gapless export; never discard gaps silently."""
        if not self.clips:
            raise ValidationError("Add or retain at least one clip before exporting.")
        if self.has_gaps:
            raise ValidationError("This timeline contains gaps.")
        return tuple(clip.source_range for clip in self.clips)
