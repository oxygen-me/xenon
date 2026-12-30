"""Readable library inventory summaries, without Qt dependencies."""

from xenon.features.library.domain.models import LibraryEntry, LibraryStatistics
from xenon.gui.presentation.formatting import format_file_size, format_resolution


def media_type_text(entry: LibraryEntry) -> str:
    # Match the existing library query's video/audio/unknown classification.
    if entry.video_codec or entry.width is not None or entry.height is not None:
        return "Video"
    if entry.audio_codec:
        return "Audio"
    return "Unknown"


def duration_text(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 1:
        return f"{seconds:.3f}".rstrip("0").rstrip(".") + " s"
    hours, remainder = divmod(int(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def entry_columns(entry: LibraryEntry) -> tuple[str, ...]:
    return (
        entry.path.name, media_type_text(entry), duration_text(entry.duration),
        format_file_size(entry.size), "Missing" if entry.missing else "Available",
        entry.video_codec or "—", entry.audio_codec or "—", str(entry.path),
    )


def technical_summary(entry: LibraryEntry) -> str:
    parts = []
    if entry.width is not None and entry.height is not None:
        parts.append(format_resolution(entry.width, entry.height))
    if entry.video_codec:
        parts.append(f"Video: {entry.video_codec}")
    if entry.audio_codec:
        parts.append(f"Audio: {entry.audio_codec}")
    return " · ".join(parts)


def inventory_summary(shown: int, stats: LibraryStatistics) -> str:
    label = f"{stats.total} {'file' if stats.total == 1 else 'files'}"
    if shown != stats.total:
        label = f"Showing {shown} of {label}"
    return f"{label} · {stats.missing} missing · {format_file_size(stats.total_bytes)} indexed"
