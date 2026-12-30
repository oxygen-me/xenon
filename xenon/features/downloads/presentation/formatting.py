"""Human-readable descriptions of already-resolved remote format choices."""

from xenon.features.downloads.domain.remote_media import RemoteFormat
from xenon.features.downloads.domain.selection import DownloadSelection


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        value /= 1024
        if value < 1024 or unit == "TiB":
            return f"{value:.2f} {unit}"
    raise AssertionError("Unreachable size unit.")


def describe_video(item: RemoteFormat) -> str:
    parts = []
    if item.width is not None and item.height is not None:
        parts.append(f"{item.width} × {item.height}")
    if item.frame_rate is not None:
        parts.append(f"{item.frame_rate:g} fps")
    return " · ".join(parts) or "Quality not reported"


def describe_audio(item: RemoteFormat) -> str:
    parts = []
    if item.audio_bit_rate is not None:
        parts.append(f"{item.audio_bit_rate:g} kb/s")
    if item.audio_channels is not None:
        count = item.audio_channels
        parts.append(f"{count} {'channel' if count == 1 else 'channels'}")
    if item.sample_rate is not None:
        parts.append(f"{item.sample_rate / 1000:g} kHz")
    return " · ".join(parts) or "Quality not reported"


def describe_format(item: RemoteFormat) -> str:
    """Display useful quality information while retaining the inventory ID."""
    parts = []
    if item.has_video:
        parts.append(describe_video(item))
    if item.has_audio:
        parts.append(describe_audio(item))
    parts.append(item.extension or "Unknown format")
    if item.estimated_size is not None:
        prefix = "~" if item.is_size_estimated else ""
        parts.append(prefix + format_bytes(item.estimated_size))
    parts.append(f"ID {item.format_id}")
    return " · ".join(parts)


def describe_selection(selection: DownloadSelection) -> str:
    """Explain the actual selected streams, source size and processing."""
    lines = []
    for item in selection.formats:
        if item.has_video:
            lines.append(f"Video: {describe_video(item)}")
        if item.has_audio:
            lines.append(f"Audio: {describe_audio(item)}")

    size = selection.estimated_size
    if size is None:
        lines.append("Source size not reported")
    else:
        label = "Estimated source size" if selection.is_size_estimated else "Source size"
        lines.append(f"{label}: {format_bytes(size)}")

    extension = selection.container.extension
    if selection.requires_merge:
        lines.append(f"Merge video and audio into {extension} without re-encoding.")
    elif selection.requires_remux:
        lines.append(f"Repackage into {extension} without re-encoding.")
    else:
        lines.append(f"Save directly in {extension}.")
    return "\n".join(lines)
