"""A deliberately small export profile set; Convert owns advanced settings."""

from dataclasses import dataclass, replace
from types import MappingProxyType

from xenon.features.editing.domain.models import EditSource, ExportRequest, TimelineEditRequest
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.shared.errors import ValidationError


@dataclass(frozen=True)
class EditOutputProfile:
    extension: str
    video_encoder: str | None
    audio_encoder: str
    multiple_audio_tracks: bool = False


EDIT_OUTPUT_PROFILES = MappingProxyType({
    profile.extension: profile for profile in (
        EditOutputProfile(".mp4", "libx264", "aac", True),
        EditOutputProfile(".mkv", "libx264", "aac", True),
        EditOutputProfile(".webm", "libvpx-vp9", "libopus", True),
        EditOutputProfile(".mka", None, "flac", True),
        EditOutputProfile(".m4a", None, "aac"),
        EditOutputProfile(".mp3", None, "libmp3lame"),
        EditOutputProfile(".wav", None, "pcm_s16le"),
        EditOutputProfile(".flac", None, "flac"),
        EditOutputProfile(".opus", None, "libopus"),
    )
})


def timeline_output_source(timeline: EditTimeline) -> EditSource:
    """Describe retained output stream types, NOT a new inspected source.

    Removing a whole lane intentionally omits that stream set. All audio
    stream indices remain separate and in source order when audio is kept.
    Original identity and unsupported-stream acknowledgement are still
    validated against the complete inspected source.
    """
    if not isinstance(timeline, EditTimeline) or len(timeline.sources) != 1:
        raise ValidationError("Independent export currently accepts one inspected source.")
    video = timeline.lane(LaneKind.VIDEO)
    audio = timeline.lane(LaneKind.AUDIO)
    if not ((video and video.clips) or (audio and audio.clips)):
        raise ValidationError("Add or retain at least one clip before exporting.")
    source = timeline.sources[0].media
    return replace(source, video_track=source.video_track if video and video.clips else None,
                   audio_tracks=source.audio_tracks if audio and audio.clips else (),
                   video_geometry=source.video_geometry if video and video.clips else None)


def output_source(request: ExportRequest) -> EditSource:
    return timeline_output_source(request.timeline) if isinstance(request, TimelineEditRequest) else request.source
