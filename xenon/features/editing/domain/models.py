"""Immutable contracts for non-destructive edits."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from xenon.features.editing.domain.adjustments import EditAdjustments, VideoGeometry

if TYPE_CHECKING:
    from xenon.features.editing.domain.timeline import ClipTrack
    from xenon.features.editing.domain.multitrack import EditTimeline


# Qt Multimedia and the editor timeline use signed 64-bit milliseconds.
MAX_DURATION_MS = (1 << 63) - 1


class EditExportMode(StrEnum):
    PRECISE = "precise"
    STREAM_COPY = "stream_copy"


@dataclass(frozen=True)
class SourceIdentity:
    """Filesystem fingerprint captured before inspection.

    Used to detect changes across inspection and export; not a content hash.
    """

    path: Path
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int


@dataclass(frozen=True)
class EditTrack:
    """Immutable stream identity from the authoritative source inspection."""

    index: int
    kind: str
    codec: str | None


@dataclass(frozen=True)
class EditSource:
    identity: SourceIdentity
    duration_ms: int
    start_time_seconds: float | None
    video_track: EditTrack | None
    audio_tracks: tuple[EditTrack, ...]
    omitted_tracks: tuple[EditTrack, ...]
    video_geometry: VideoGeometry | None = None

    @property
    def path(self) -> Path:
        return self.identity.path

    @property
    def retained_tracks(self) -> tuple[EditTrack, ...]:
        video = (self.video_track,) if self.video_track is not None else ()
        return video + self.audio_tracks


@dataclass(frozen=True)
class TrimRange:
    """Source-relative half-open interval [start_ms, end_ms)."""

    start_ms: int
    end_ms: int

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True)
class EditRequest:
    source: EditSource
    trim: TrimRange
    output_path: Path
    mode: EditExportMode = EditExportMode.PRECISE
    overwrite: bool = False
    acknowledge_omitted_tracks: bool = False
    # Fingerprint of an existing destination explicitly confirmed by the UI.
    expected_destination_identity: tuple[int, int, int, int, int] | None = None
    adjustments: EditAdjustments = EditAdjustments()

    @property
    def duration_ms(self) -> int:
        return self.trim.duration_ms


@dataclass(frozen=True)
class SequenceEditRequest:
    """Snapshot of the complete immutable edited timeline at submission."""

    source: EditSource
    track: "ClipTrack"
    output_path: Path
    mode: EditExportMode = EditExportMode.PRECISE
    overwrite: bool = False
    acknowledge_omitted_tracks: bool = False
    # Fingerprint of an existing destination explicitly confirmed by the UI.
    expected_destination_identity: tuple[int, int, int, int, int] | None = None
    adjustments: EditAdjustments = EditAdjustments()

    @property
    def duration_ms(self) -> int:
        return self.track.duration_ms


@dataclass(frozen=True)
class TimelineEditRequest:
    """A complete source-aware timeline, bound to its inspected local source.

    The current renderer accepts one inventory member. The explicit source
    also preserves the existing source reservation/identity contract.
    """

    source: EditSource
    timeline: "EditTimeline"
    output_path: Path
    mode: EditExportMode = EditExportMode.PRECISE
    overwrite: bool = False
    acknowledge_omitted_tracks: bool = False
    expected_destination_identity: tuple[int, int, int, int, int] | None = None
    adjustments: EditAdjustments = EditAdjustments()

    @property
    def duration_ms(self) -> int:
        return self.timeline.duration_ms


ExportRequest = EditRequest | SequenceEditRequest | TimelineEditRequest


@dataclass(frozen=True)
class EditPlan:
    """Resolved, capability-checked output policy; not a process command."""

    request: ExportRequest
    muxer: str
    video_encoder: str | None
    audio_encoder: str | None

    @property
    def is_approximate(self) -> bool:
        return self.request.mode is EditExportMode.STREAM_COPY


@dataclass(frozen=True)
class EditResult:
    """Description of a verified and committed export."""

    input_path: Path
    output_path: Path
    output_size: int
    elapsed_time: float
    mode: EditExportMode
    requested_range: TrimRange | None
    output_duration_ms: int
    requested_track: "ClipTrack | None" = None
    requested_timeline: "EditTimeline | None" = None
    requested_adjustments: EditAdjustments = EditAdjustments()
