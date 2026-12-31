"""Typed, local-file-only requests between media workspaces."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.staging import is_direct_staging_path
from xenon.shared.files.validation import validate_local_path
from xenon.shared.media.models import MediaInfo
from xenon.shared.media.extensions import (
    VIDEO_EXTENSIONS, AUDIO_EXTENSIONS, IMAGE_PROBE_EXTENSIONS,
    IMAGE_EXTENSIONS, AMBIGUOUS_MEDIA_EXTENSIONS,
)


class HandoffTarget(StrEnum):
    INSPECT = "inspect"
    CONVERT = "convert"
    EDIT = "edit"


@dataclass(frozen=True)
class MediaHandoff:
    path: Path
    target: HandoffTarget


_DIRECT_CONVERT_EXTENSIONS = (VIDEO_EXTENSIONS | AUDIO_EXTENSIONS) - AMBIGUOUS_MEDIA_EXTENSIONS


def direct_media_targets(path: Path) -> frozenset[HandoffTarget]:
    extension = path.suffix.casefold()
    if extension in _DIRECT_CONVERT_EXTENSIONS:
        return frozenset({HandoffTarget.INSPECT, HandoffTarget.CONVERT})
    if extension in IMAGE_PROBE_EXTENSIONS:
        return frozenset({HandoffTarget.INSPECT})
    return frozenset()


def inspected_can_convert(path: Path, media: MediaInfo) -> bool:
    return path.suffix.casefold() not in IMAGE_EXTENSIONS and bool(
        media.audio_streams or any(not stream.attached_pic for stream in media.video_streams)
    )


def validate_handoff_file(path: Path) -> None:
    """Recheck an ordinary, committed, absolute local file at dispatch time."""
    if not isinstance(path, Path):
        raise ValidationError("Expected a local file path.")
    validate_local_path(path)
    if not path.is_absolute() or ".." in path.parts or is_direct_staging_path(path):
        raise ValidationError("Expected a completed local file.")
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValidationError("Linked paths are not supported for media actions.")
    if not stat.S_ISREG(info.st_mode):
        raise ValidationError("Expected a regular file.")
