"""Typed, local-file-only requests between media workspaces."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
import math
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path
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
        return frozenset({HandoffTarget.INSPECT, HandoffTarget.CONVERT, HandoffTarget.EDIT})
    if extension in IMAGE_PROBE_EXTENSIONS:
        return frozenset({HandoffTarget.INSPECT})
    return frozenset()


def committed_media_can_edit(path: Path) -> bool:
    """A known media workflow may produce an otherwise ambiguous suffix."""
    return path.suffix.casefold() in VIDEO_EXTENSIONS | AUDIO_EXTENSIONS


def inspected_can_convert(path: Path, media: MediaInfo) -> bool:
    return path.suffix.casefold() not in IMAGE_EXTENSIONS and bool(
        media.audio_streams or any(not stream.attached_pic for stream in media.video_streams)
    )


def inspected_can_edit(path: Path, media: MediaInfo) -> bool:
    """Offer Edit only for inspected timed audio or single-video sources."""
    if not inspected_can_convert(path, media):
        return False
    duration = media.format.duration
    if (type(duration) not in (int, float) or duration < 0.001
            or duration > ((1 << 63) - 1) / 1000 or not math.isfinite(duration)):
        return False
    format_name = media.format.format_name
    if format_name is not None and not isinstance(format_name, str):
        return False
    formats = (format_name or "").casefold().split(",")
    if any(name in {"image2", "image2pipe", "gif"} or name.endswith("_pipe") for name in formats):
        return False
    videos = tuple(stream for stream in media.video_streams if not stream.attached_pic)
    return len(videos) <= 1 and all(stream.codec_name for stream in (*videos, *media.audio_streams))


def validate_handoff_file(path: Path) -> None:
    """Recheck an ordinary, committed, absolute local file at dispatch time."""
    info = inspect_ordinary_local_path(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValidationError("Expected a regular file.")
