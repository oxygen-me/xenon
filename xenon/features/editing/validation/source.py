"""Validate local source identity and construct the editor's timeline."""

from decimal import Decimal, ROUND_FLOOR
import math
from pathlib import Path
import stat

from xenon.features.editing.domain.adjustments import VideoGeometry
from xenon.features.editing.domain.models import MAX_DURATION_MS, EditSource, EditTrack, SourceIdentity
from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path
from xenon.shared.media.extensions import IMAGE_EXTENSIONS
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, MediaStream, VideoStream


def capture_source_identity(path: Path) -> SourceIdentity:
    """Capture an ordinary nonempty file without following linked paths."""
    try:
        before = inspect_ordinary_local_path(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0:
            raise ValidationError("Choose a nonempty regular media file.")
        resolved = path.resolve(strict=True)
        after = inspect_ordinary_local_path(resolved)
        first = _identity(resolved, before)
        if first != _identity(resolved, after):
            raise ValidationError("The source changed while opening. Try again.")
        return first
    except (OSError, RuntimeError) as error:
        raise ValidationError("Unable to access the selected media file.") from error


def _identity(path, info) -> SourceIdentity:
    return SourceIdentity(
        path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def verify_source_identity(expected: SourceIdentity) -> None:
    """Refuse a stale timeline if the original file has changed or disappeared."""
    if not isinstance(expected, SourceIdentity):
        raise ValidationError("Invalid editor source identity.")
    try:
        current = capture_source_identity(expected.path)
    except ValidationError as error:
        raise ValidationError("The source is no longer available. Reopen it.") from error
    if current != expected:
        raise ValidationError("The source changed. Reopen it before editing or exporting.")


def duration_milliseconds(duration: float | None) -> int:
    """Use only full milliseconds inside the finite inspected duration."""
    if (type(duration) not in (int, float)
            or (type(duration) is float and not math.isfinite(duration))
            or duration <= 0):
        raise ValidationError("The source must have a known positive duration.")
    if duration > MAX_DURATION_MS:
        raise ValidationError("The source duration is outside the supported timeline range.")
    value = (Decimal(str(duration)) * 1000).to_integral_value(rounding=ROUND_FLOOR)
    if not 1 <= value <= MAX_DURATION_MS:
        raise ValidationError("The source duration is outside the supported timeline range.")
    return int(value)


def build_edit_source(identity: SourceIdentity, media: MediaInfo) -> EditSource:
    """Bind a completed FFprobe result to the file captured before its submission."""
    verify_source_identity(identity)
    if (not isinstance(media, MediaInfo) or not isinstance(media.format, MediaFormat)
            or not isinstance(media.format.filename, str)
            or Path(media.format.filename) != identity.path):
        raise ValidationError("The inspection result does not belong to this source.")

    format_name = media.format.format_name
    if format_name is not None and not isinstance(format_name, str):
        raise ValidationError("Invalid source format description.")
    formats = set((format_name or "").casefold().split(","))
    if identity.path.suffix.casefold() in IMAGE_EXTENSIONS or any(
        name in {"image2", "image2pipe", "gif"} or name.endswith("_pipe") for name in formats
    ):
        raise ValidationError("Still-image editing is not supported.")

    duration = duration_milliseconds(media.format.duration)
    origin = media.format.start_time
    validate_timeline_origin(origin)

    if not isinstance(media.streams, tuple):
        raise ValidationError("Invalid source stream collection.")
    videos, audios, omitted = [], [], []
    indices = set()
    for stream in media.streams:
        if not isinstance(stream, MediaStream):
            raise ValidationError("Invalid source stream.")
        if type(stream.index) is not int or stream.index < 0 or stream.index in indices:
            raise ValidationError("Invalid or duplicate source stream index.")
        if not isinstance(stream.codec_type, str) or not stream.codec_type:
            raise ValidationError("Invalid source stream type.")
        if stream.codec_name is not None and not isinstance(stream.codec_name, str):
            raise ValidationError("Invalid source stream codec.")
        if ((stream.codec_type == "video" and not isinstance(stream, VideoStream))
                or (stream.codec_type == "audio" and not isinstance(stream, AudioStream))):
            raise ValidationError("Invalid audio or video stream description.")
        indices.add(stream.index)
        track = EditTrack(stream.index, stream.codec_type, stream.codec_name)
        is_video = isinstance(stream, VideoStream) and not stream.attached_pic
        is_audio = isinstance(stream, AudioStream)
        if is_video or is_audio:
            expected_kind = "video" if is_video else "audio"
            if track.kind != expected_kind or not isinstance(track.codec, str) or not track.codec:
                raise ValidationError("A retained stream has unknown media type or codec.")
            (videos if is_video else audios).append(track)
        else:
            omitted.append(track)

    if len(videos) > 1:
        raise ValidationError("The editor accepts one video stream per source.")
    if not videos and not audios:
        raise ValidationError("The source contains no editable audio or video streams.")

    geometry = None
    if videos:
        stream = next(item for item in media.video_streams if item.index == videos[0].index)
        geometry = VideoGeometry.from_inspection(stream.width, stream.height, stream.rotation_degrees,
                                                 stream.aspect_ratio)

    return EditSource(
        identity=identity,
        duration_ms=duration,
        start_time_seconds=origin,
        video_track=videos[0] if videos else None,
        audio_tracks=tuple(sorted(audios, key=lambda track: track.index)),
        omitted_tracks=tuple(sorted(omitted, key=lambda track: track.index)),
        video_geometry=geometry,
    )



def validate_timeline_origin(origin: float | None) -> None:
    if origin is not None and (
        type(origin) not in (int, float)
        or (type(origin) is float and not math.isfinite(origin))
        or abs(origin) > MAX_DURATION_MS / 1000
    ):
        raise ValidationError("Invalid source timeline origin.")
