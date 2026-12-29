"""Readable summaries of inspected media, independent of Qt widgets."""

from collections import Counter
from dataclasses import dataclass
import math

from xenon.gui.presentation.formatting import (
    format_file_size,
    format_frame_rate,
    format_resolution,
    format_sample_rate,
)
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, MediaStream, VideoStream


MAX_OVERVIEW_TRACKS = 4
_UNKNOWN = "Not reported"

_FORMAT_NAMES = {
    "matroska,webm": "Matroska / WebM",
    "matroska": "Matroska",
    "webm": "WebM",
    "mov,mp4,m4a,3gp,3g2,mj2": "MP4 / MOV family",
    "mp3": "MP3",
    "wav": "WAV",
    "flac": "FLAC",
    "ogg": "Ogg",
    "aac": "AAC",
    "avi": "AVI",
}

_CODEC_NAMES = {
    "h264": "H.264",
    "hevc": "H.265 / HEVC",
    "vp8": "VP8",
    "vp9": "VP9",
    "av1": "AV1",
    "mpeg4": "MPEG-4",
    "mpeg2video": "MPEG-2",
    "aac": "AAC",
    "mp3": "MP3",
    "flac": "FLAC",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "ac3": "AC-3",
    "eac3": "E-AC-3",
}

_TRACK_NAMES = {
    "video": "Video",
    "audio": "Audio",
    "subtitle": "Subtitles",
    "attachment": "Attachment",
    "data": "Data",
}


@dataclass(frozen=True)
class TrackOverview:
    title: str
    description: str


@dataclass(frozen=True)
class InspectionOverview:
    format_name: str
    duration: str
    file_size: str
    tracks: tuple[TrackOverview, ...]
    additional_tracks: int


def _format_name(container: MediaFormat) -> str:
    name = container.format_name or ""
    return (
        _FORMAT_NAMES.get(name.lower())
        or container.format_long_name
        or ", ".join(name.split(","))
        or _UNKNOWN
    )


def _duration(seconds: float | None) -> str:
    if seconds is None or not math.isfinite(seconds) or seconds < 0:
        return _UNKNOWN
    if seconds < 1:
        return f"{seconds:.3f}".rstrip("0").rstrip(".") + " s"
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def _track_kind(stream: MediaStream) -> str:
    return _TRACK_NAMES.get(stream.codec_type.lower(), "Other track")


def _track_description(stream: MediaStream) -> str:
    codec = stream.codec_name or ""
    parts = [_CODEC_NAMES.get(codec.lower()) or stream.codec_long_name or codec]
    if isinstance(stream, VideoStream):
        if stream.width and stream.height and stream.width > 0 and stream.height > 0:
            parts.append(format_resolution(stream.width, stream.height))
        if stream.frame_rate is not None and math.isfinite(stream.frame_rate) and stream.frame_rate > 0:
            parts.append(format_frame_rate(stream.frame_rate))
    elif isinstance(stream, AudioStream):
        if stream.channels is not None and stream.channels > 0:
            noun = "channel" if stream.channels == 1 else "channels"
            parts.append(f"{stream.channels} {noun}")
        if stream.sample_rate is not None and stream.sample_rate > 0:
            parts.append(format_sample_rate(stream.sample_rate))

    return " · ".join(part for part in parts if part) or _UNKNOWN


def summarize_media(media: MediaInfo) -> InspectionOverview:
    """Summarize reported values only; retain all streams in technical details."""
    total_by_kind = Counter(_track_kind(stream) for stream in media.streams)
    seen: Counter[str] = Counter()
    tracks = []
    for stream in media.streams[:MAX_OVERVIEW_TRACKS]:
        kind = _track_kind(stream)
        seen[kind] += 1
        title = f"{kind} {seen[kind]}" if total_by_kind[kind] > 1 else kind
        tracks.append(TrackOverview(title, _track_description(stream)))

    size = media.format.size
    return InspectionOverview(
        format_name=_format_name(media.format),
        duration=_duration(media.format.duration),
        file_size=format_file_size(size) if size is not None and size >= 0 else _UNKNOWN,
        tracks=tuple(tracks),
        additional_tracks=max(0, len(media.streams) - len(tracks)),
    )
