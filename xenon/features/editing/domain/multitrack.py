"""Source-aware, immutable video/audio timeline snapshots.

There is at most one lane per media kind in the first editor milestone.
An audio lane represents the source's complete ordered audio stream set,
not a mix or an implicit selection of its first stream. Clip identities
and link groups are separate from source identities and output positions.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from uuid import UUID, uuid4

from xenon.features.editing.domain.models import (
    EditSource, EditTrack, MAX_DURATION_MS, SourceIdentity, TrimRange,
)
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip, validate_trim_range
from xenon.shared.errors import ValidationError


class LaneKind(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"


@dataclass(frozen=True)
class TimelineSource:
    """A stable reference to an inspected, immutable source description."""

    media: EditSource
    source_id: UUID = field(default_factory=uuid4)

    def __post_init__(self):
        if not isinstance(self.source_id, UUID) or not isinstance(self.media, EditSource):
            raise ValidationError("Invalid timeline source.")
        media = self.media
        if not isinstance(media.identity, SourceIdentity) or not isinstance(media.identity.path, Path):
            raise ValidationError("Invalid timeline source identity.")
        if type(media.duration_ms) is not int or not 1 <= media.duration_ms <= MAX_DURATION_MS:
            raise ValidationError("Invalid source timeline duration.")
        if not isinstance(media.audio_tracks, tuple):
            raise ValidationError("Invalid source audio streams.")
        tracks = ((media.video_track, LaneKind.VIDEO),) if media.video_track is not None else ()
        tracks += tuple((track, LaneKind.AUDIO) for track in media.audio_tracks)
        indices = set()
        for track, kind in tracks:
            if (not isinstance(track, EditTrack) or track.kind != kind.value
                    or type(track.index) is not int or track.index < 0
                    or track.index in indices or not isinstance(track.codec, str) or not track.codec):
                raise ValidationError("Invalid timeline source stream.")
            indices.add(track.index)
        if not tracks:
            raise ValidationError("The source has no editable streams.")

    def stream_indices(self, kind: LaneKind) -> tuple[int, ...]:
        if kind is LaneKind.VIDEO:
            return (self.media.video_track.index,) if self.media.video_track else ()
        if kind is LaneKind.AUDIO:
            return tuple(track.index for track in self.media.audio_tracks)
        raise ValidationError("Unknown timeline lane kind.")


@dataclass(frozen=True)
class SourceClip:
    """Source-relative interval and independent, half-open timeline placement."""

    source_id: UUID
    stream_indices: tuple[int, ...]
    source_range: TrimRange
    start_ms: int
    clip_id: UUID = field(default_factory=uuid4)
    link_id: UUID | None = None

    @property
    def duration_ms(self) -> int:
        return self.source_range.duration_ms

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


@dataclass(frozen=True)
class TimelineLane:
    kind: LaneKind
    clips: tuple[SourceClip, ...]

    def __post_init__(self):
        if not isinstance(self.kind, LaneKind) or not isinstance(self.clips, tuple):
            raise ValidationError("Invalid timeline lane.")
        previous_end = 0
        for clip in self.clips:
            if (not isinstance(clip, SourceClip) or not isinstance(clip.clip_id, UUID)
                    or not isinstance(clip.source_id, UUID)
                    or (clip.link_id is not None and not isinstance(clip.link_id, UUID))
                    or not isinstance(clip.stream_indices, tuple)
                    or not clip.stream_indices
                    or any(type(index) is not int or index < 0 for index in clip.stream_indices)):
                raise ValidationError("Invalid source clip reference.")
            validate_trim_range(clip.source_range, MAX_DURATION_MS)
            _validate_position(clip.start_ms)
            if clip.start_ms < previous_end:
                raise ValidationError("Clips cannot overlap or be out of order on a lane.")
            if clip.end_ms > MAX_DURATION_MS:
                raise ValidationError("The clip extends beyond the supported timeline.")
            previous_end = clip.end_ms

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

    def clip_at(self, position_ms: int) -> SourceClip | None:
        _validate_position(position_ms)
        for clip in self.clips:
            if position_ms < clip.start_ms:
                break
            if position_ms < clip.end_ms:
                return clip
        return None


@dataclass(frozen=True)
class SourcePosition:
    clip_id: UUID
    source_id: UUID
    stream_indices: tuple[int, ...]
    source_ms: int


def _validate_position(position_ms: int):
    if type(position_ms) is not int or not 0 <= position_ms <= MAX_DURATION_MS:
        raise ValidationError("The timeline position must be a nonnegative whole millisecond.")


def _pack(clips: tuple[SourceClip, ...]) -> tuple[SourceClip, ...]:
    result = []
    position = 0
    for clip in clips:
        result.append(replace(clip, start_ms=position))
        position += clip.duration_ms
    return tuple(result)


@dataclass(frozen=True)
class EditTimeline:
    """One shared output clock; separate non-overlapping, source-aware lanes.

    Linked clips must be a synchronized video/audio pair referencing the
    same source and interval. Every edit constructs a new validated snapshot;
    a rejected operation cannot partially alter either lane.
    """

    sources: tuple[TimelineSource, ...]
    lanes: tuple[TimelineLane, ...]

    def __post_init__(self):
        if (not isinstance(self.sources, tuple) or not self.sources
                or not isinstance(self.lanes, tuple) or not self.lanes):
            raise ValidationError("A timeline requires an immutable source inventory and lanes.")
        sources = {}
        paths = set()
        for source in self.sources:
            if not isinstance(source, TimelineSource) or source.source_id in sources:
                raise ValidationError("Invalid or duplicate timeline source.")
            path = str(source.media.path).casefold()
            if path in paths:
                raise ValidationError("The source already exists in the timeline inventory.")
            paths.add(path)
            sources[source.source_id] = source
        kinds = set()
        ids = set()
        links = {}
        for lane in self.lanes:
            if not isinstance(lane, TimelineLane) or lane.kind in kinds:
                raise ValidationError("A timeline supports at most one lane per stream type.")
            kinds.add(lane.kind)
            for clip in lane.clips:
                if clip.clip_id in ids:
                    raise ValidationError("Duplicate timeline clip identity.")
                ids.add(clip.clip_id)
                source = sources.get(clip.source_id)
                if source is None:
                    raise ValidationError("A timeline clip refers to an unknown source.")
                if clip.stream_indices != source.stream_indices(lane.kind):
                    raise ValidationError("A timeline clip must retain its source lane's stream set.")
                validate_trim_range(clip.source_range, source.media.duration_ms)
                if clip.link_id is not None:
                    links.setdefault(clip.link_id, []).append((lane.kind, clip))
        for members in links.values():
            if (len(members) != 2 or {kind for kind, _ in members} != {LaneKind.VIDEO, LaneKind.AUDIO}
                    or not _aligned(members[0][1], members[1][1])):
                raise ValidationError(
                    "Linked video and audio must stay synchronized. Unlink the affected clips first."
                )

    @classmethod
    def from_source(cls, source: EditSource, track: ClipTrack | None = None):
        """Adapt an existing trim/arrangement without losing placement or order."""
        entry = TimelineSource(source)
        if track is None:
            track = ClipTrack.from_trim(source.duration_ms, TrimRange(0, source.duration_ms))
        if not isinstance(track, ClipTrack) or track.source_duration_ms != source.duration_ms:
            raise ValidationError("The clip arrangement does not match the source.")
        kinds = tuple(kind for kind in LaneKind if entry.stream_indices(kind))
        lanes = {kind: [] for kind in kinds}
        for clip in track.clips:
            link_id = uuid4() if len(kinds) == 2 else None
            for number, kind in enumerate(kinds):
                lanes[kind].append(SourceClip(
                    entry.source_id, entry.stream_indices(kind), clip.source_range, clip.start_ms,
                    clip_id=clip.clip_id if number == 0 else uuid4(), link_id=link_id,
                ))
        return cls((entry,), tuple(TimelineLane(kind, tuple(lanes[kind])) for kind in kinds))

    @property
    def duration_ms(self) -> int:
        return max(lane.duration_ms for lane in self.lanes)

    def source(self, source_id: UUID) -> TimelineSource:
        for source in self.sources:
            if source.source_id == source_id:
                return source
        raise ValidationError("The referenced source is no longer in the timeline.")

    def lane(self, kind: LaneKind) -> TimelineLane | None:
        if not isinstance(kind, LaneKind):
            raise ValidationError("Unknown timeline lane kind.")
        return next((lane for lane in self.lanes if lane.kind is kind), None)

    def locate(self, clip_id: UUID) -> tuple[LaneKind, SourceClip]:
        for lane in self.lanes:
            for clip in lane.clips:
                if clip.clip_id == clip_id:
                    return lane.kind, clip
        raise ValidationError("The selected clip is no longer on the timeline.")

    def selection(self, clip_id: UUID) -> tuple[UUID, ...]:
        """Return clip identities affected by a linked selection."""
        _, clip = self.locate(clip_id)
        if clip.link_id is None:
            return (clip_id,)
        return tuple(item.clip_id for lane in self.lanes for item in lane.clips
                     if item.link_id == clip.link_id)

    def source_at(self, kind: LaneKind, position_ms: int) -> SourcePosition | None:
        _validate_position(position_ms)
        lane = self.lane(kind)
        clip = lane.clip_at(position_ms) if lane is not None else None
        if clip is None:
            return None
        return SourcePosition(clip.clip_id, clip.source_id, clip.stream_indices,
                              clip.source_range.start_ms + position_ms - clip.start_ms)

    def timeline_at(self, clip_id: UUID, source_ms: int) -> int:
        _, clip = self.locate(clip_id)
        # The exact end is useful for a playback boundary, but not a split.
        if type(source_ms) is not int or not clip.source_range.start_ms <= source_ms <= clip.source_range.end_ms:
            raise ValidationError("The playback position is outside the selected clip.")
        return clip.start_ms + source_ms - clip.source_range.start_ms

    def _with_lanes(self, lanes: dict[LaneKind, tuple[SourceClip, ...]]):
        return replace(self, lanes=tuple(
            TimelineLane(lane.kind, lanes[lane.kind]) if lane.kind in lanes else lane
            for lane in self.lanes
        ))

    def _replace_clips(self, replacements: dict[UUID, tuple[SourceClip, ...]], *, sort=False):
        lanes = {}
        for lane in self.lanes:
            if not any(clip.clip_id in replacements for clip in lane.clips):
                continue
            clips = tuple(item for clip in lane.clips
                          for item in replacements.get(clip.clip_id, (clip,)))
            lanes[lane.kind] = tuple(sorted(clips, key=lambda item: item.start_ms)) if sort else clips
        return self._with_lanes(lanes)

    def unlink(self, clip_id: UUID):
        """Detach both members; no timestamps or source ranges change."""
        members = self.selection(clip_id)
        if len(members) == 1:
            return self
        return self._replace_clips({
            member: (replace(self.locate(member)[1], link_id=None),) for member in members
        })

    def link(self, first_id: UUID, second_id: UUID):
        first_kind, first = self.locate(first_id)
        second_kind, second = self.locate(second_id)
        if (first_kind is second_kind or first.link_id is not None or second.link_id is not None
                or not _aligned(first, second)):
            raise ValidationError("Link only matching, synchronized, detached video and audio clips.")
        link_id = uuid4()
        return self._replace_clips({
            first_id: (replace(first, link_id=link_id),),
            second_id: (replace(second, link_id=link_id),),
        })

    def split_at(self, clip_id: UUID, position_ms: int):
        _validate_position(position_ms)
        _, selected = self.locate(clip_id)
        if not selected.start_ms < position_ms < selected.end_ms:
            raise ValidationError("Place the playhead strictly inside a clip to split it.")
        replacements = {}
        new_link = uuid4() if selected.link_id is not None else None
        for member in self.selection(clip_id):
            _, clip = self.locate(member)
            offset = clip.source_range.start_ms + position_ms - clip.start_ms
            left = replace(clip, source_range=TrimRange(clip.source_range.start_ms, offset))
            right = replace(clip, source_range=TrimRange(offset, clip.source_range.end_ms),
                            start_ms=position_ms, clip_id=uuid4(), link_id=new_link)
            replacements[member] = (left, right)
        return self._replace_clips(replacements)

    def trim(self, clip_id: UUID, source_range: TrimRange):
        """Trim/extend source edges in place; slipping the content is separate.

        Changing the left edge shifts its start by the same amount, so the
        retained frames remain at their old output positions. Other clips
        never shift; overlaps or positions before zero are rejected.
        """
        replacements = {}
        for member in self.selection(clip_id):
            _, clip = self.locate(member)
            validate_trim_range(source_range, self.source(clip.source_id).media.duration_ms)
            start = clip.start_ms + source_range.start_ms - clip.source_range.start_ms
            replacements[member] = (replace(clip, source_range=source_range, start_ms=start),)
        return self._replace_clips(replacements)

    def move(self, clip_id: UUID, start_ms: int):
        """Free placement, moving a linked partner only when one exists."""
        _validate_position(start_ms)
        return self._replace_clips({
            member: (replace(self.locate(member)[1], start_ms=start_ms),)
            for member in self.selection(clip_id)
        }, sort=True)

    def reorder(self, clip_id: UUID, insertion_index: int):
        """Gapless insertion on the selected lane(s), after removing the clip.

        If moving an unrelated linked clip on one lane would create drift,
        snapshot validation rejects the whole operation.
        """
        lanes = {}
        for member in self.selection(clip_id):
            kind, clip = self.locate(member)
            lane = self.lane(kind)
            if lane.has_gaps:
                raise ValidationError("Close gaps explicitly before using gapless reorder.")
            if type(insertion_index) is not int or not 0 <= insertion_index < len(lane.clips):
                raise ValidationError("Invalid clip insertion index.")
            others = [item for item in lane.clips if item.clip_id != member]
            others.insert(insertion_index, clip)
            lanes[kind] = _pack(tuple(others))
        return self._with_lanes(lanes)

    def remove(self, clip_id: UUID, *, ripple: bool):
        """Remove selected clip(s), optionally shifting later clips on those lanes."""
        if type(ripple) is not bool:
            raise ValidationError("Choose whether to close the removed clip's space.")
        lanes = {}
        for member in self.selection(clip_id):
            kind, removed = self.locate(member)
            lane = self.lane(kind)
            lanes[kind] = tuple(
                replace(clip, start_ms=clip.start_ms - removed.duration_ms)
                if ripple and clip.start_ms > removed.start_ms else clip
                for clip in lane.clips if clip.clip_id != member
            )
        return self._with_lanes(lanes)

    def close_gaps(self, *kinds: LaneKind):
        """Compact explicitly selected lanes; no silent cross-lane ripple."""
        if not kinds or any(self.lane(kind) is None for kind in kinds) or len(set(kinds)) != len(kinds):
            raise ValidationError("Choose existing, distinct lanes to close gaps.")
        return self._with_lanes({kind: _pack(self.lane(kind).clips) for kind in kinds})

    def equivalent_single_track(self) -> ClipTrack | None:
        """A compatibility bridge for the old renderer, never dropping a lane.

        Identically arranged lanes are equivalent even after unlinking.
        Independent edits, external sources or a removed stream set cannot
        accidentally take the legacy all-stream export path.
        """
        if len(self.sources) != 1:
            return None
        source = self.sources[0]
        expected = tuple(kind for kind in LaneKind if source.stream_indices(kind))
        if {lane.kind for lane in self.lanes} != set(expected):
            return None
        primary = self.lane(expected[0])
        reference = tuple((clip.source_range, clip.start_ms) for clip in primary.clips)
        if any(tuple((clip.source_range, clip.start_ms) for clip in self.lane(kind).clips) != reference
               for kind in expected):
            return None
        return ClipTrack(source.media.duration_ms, tuple(
            TimelineClip(clip.source_range, clip.start_ms, clip.clip_id) for clip in primary.clips
        ))


def _aligned(first: SourceClip, second: SourceClip) -> bool:
    return (first.source_id == second.source_id
            and first.source_range == second.source_range
            and first.start_ms == second.start_ms)
