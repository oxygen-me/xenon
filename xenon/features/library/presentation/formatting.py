"""Readable library inventory summaries, without Qt dependencies."""

from xenon.features.library.domain.models import LibraryEntry, LibraryStatistics
from xenon.features.library.domain.categories import LibraryMediaType
from xenon.gui.presentation.formatting import format_file_size, format_resolution


CATEGORY_LABELS = {
    LibraryMediaType.ALL: "All files",
    LibraryMediaType.VIDEO: "Video",
    LibraryMediaType.AUDIO: "Audio",
    LibraryMediaType.IMAGE: "Image",
    LibraryMediaType.SUBTITLE: "Subtitle",
    LibraryMediaType.DOCUMENT: "Document",
    LibraryMediaType.CODE: "Code",
    LibraryMediaType.ARCHIVE: "Archive",
    LibraryMediaType.BINARY: "Binary / system",
    LibraryMediaType.UNKNOWN: "Unknown",
}


def media_type_text(entry: LibraryEntry) -> str:
    return CATEGORY_LABELS[entry.category]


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
        (entry.video_codec or "—") if _show_video_metadata(entry) else "—",
        (entry.audio_codec or "—") if _show_audio_metadata(entry) else "—", str(entry.path),
    )


def _show_video_metadata(entry: LibraryEntry) -> bool:
    return entry.category in (LibraryMediaType.VIDEO, LibraryMediaType.IMAGE)


def _show_audio_metadata(entry: LibraryEntry) -> bool:
    return entry.category in (LibraryMediaType.VIDEO, LibraryMediaType.AUDIO)


def technical_summary(entry: LibraryEntry) -> str:
    parts = []
    show_video = _show_video_metadata(entry)
    if show_video and entry.width is not None and entry.height is not None:
        parts.append(format_resolution(entry.width, entry.height))
    if show_video and entry.video_codec:
        label = "Image" if entry.category is LibraryMediaType.IMAGE else "Video"
        parts.append(f"{label}: {entry.video_codec}")
    if _show_audio_metadata(entry) and entry.audio_codec:
        parts.append(f"Audio: {entry.audio_codec}")
    return " · ".join(parts)


def inventory_summary(shown: int, stats: LibraryStatistics) -> str:
    label = f"{stats.total} {'file' if stats.total == 1 else 'files'}"
    if shown != stats.total:
        label = f"Showing {shown} of {label}"
    return f"{label} · {stats.missing} missing · {format_file_size(stats.total_bytes)} indexed"
