"""Typed, local-file-only requests between media workspaces."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
import math
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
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


@dataclass(frozen=True)
class MediaBatchHandoff:
    """An ordered, explicit multi-file request to a batch-capable workspace."""

    paths: tuple[Path, ...]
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


def validate_batch_handoff(request: MediaBatchHandoff) -> None:
    """Recheck the complete selection; never pass through just a valid subset."""
    if not isinstance(request, MediaBatchHandoff) or request.target is not HandoffTarget.CONVERT:
        raise ValidationError("Only batch conversion is supported for a multi-file media action.")
    paths = request.paths
    if not isinstance(paths, tuple) or not 2 <= len(paths) <= MAX_BATCH_SIZE:
        raise ValidationError(f"Select between 2 and {MAX_BATCH_SIZE} files for batch conversion.")
    if any(not isinstance(path, Path) for path in paths):
        raise ValidationError("Expected local media file paths.")
    if len({str(path).casefold() for path in paths}) != len(paths):
        raise ValidationError("The batch selection contains duplicate file paths.")
    for path in paths:
        if path.suffix.casefold() in IMAGE_EXTENSIONS:
            raise ValidationError(f"Still-image conversion is not supported here: {path.name}")
        try:
            validate_handoff_file(path)
        except (OSError, ValidationError) as error:
            raise ValidationError(f"Unable to open batch input {path.name}: {error}") from error
