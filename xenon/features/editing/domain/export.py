"""A deliberately small export profile set; Convert owns advanced settings."""

from dataclasses import dataclass
from types import MappingProxyType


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
