"""Plain terminal output; JSON reuses Xenon's shared media serialization."""

from xenon.cli.contracts import ConversionReport, DownloadReport, RemoteInspection
from xenon.shared.media.models import AudioStream, MediaInfo, VideoStream


def terminal_text(value: object) -> str:
    """Do not let media metadata or tool diagnostics inject terminal controls."""
    return "".join(
        character if character.isprintable() else " "
        for character in str(value)
    )


def _display(value: object | None) -> str:
    return "Unknown" if value is None or value == "" else terminal_text(value)


def format_inspection(media: MediaInfo) -> str:
    container = media.format
    lines = [
        f"File: {_display(container.filename)}",
        f"Format: {_display(container.format_name)}",
        "Duration: " + (f"{container.duration:.3f} s" if container.duration is not None else "Unknown"),
        "Size: " + (f"{container.size:,} bytes" if container.size is not None else "Unknown"),
        "Bit rate: " + (f"{container.bit_rate:,} bps" if container.bit_rate is not None else "Unknown"),
        "Streams:",
    ]
    for stream in media.streams:
        fields = [f"#{stream.index} {_display(stream.codec_type)}", _display(stream.codec_name)]
        if isinstance(stream, VideoStream):
            if stream.width is not None and stream.height is not None:
                fields.append(f"{stream.width}x{stream.height}")
            if stream.frame_rate is not None:
                fields.append(f"{stream.frame_rate:.3f}".rstrip("0").rstrip(".") + " fps")
        elif isinstance(stream, AudioStream):
            if stream.sample_rate is not None:
                fields.append(f"{stream.sample_rate:,} Hz")
            if stream.channels is not None:
                fields.append(f"{stream.channels} channels")
        lines.append("  " + " | ".join(fields))
    if not media.streams:
        lines.append("  None")
    return "\n".join(lines)


def format_conversion(report: ConversionReport) -> str:
    lines = []
    for item in report.results:
        line = f"{item.status.capitalize()}: {terminal_text(item.input_path)} -> {terminal_text(item.output_path)}"
        if item.status == "completed":
            line += f" ({item.output_size:,} bytes, {item.elapsed_time:.2f} s)"
        lines.append(line)
    completed = sum(item.status == "completed" for item in report.results)
    lines.append(f"{completed}/{len(report.results)} conversion(s) completed.")
    return "\n".join(lines)


def format_download(report: DownloadReport) -> str:
    lines = []
    for item in report.results:
        line = f"{item.index}. {item.status.capitalize()}: {terminal_text(item.output_path)}"
        if item.status == "completed":
            line += f" ({item.output_size:,} bytes, {item.elapsed_time:.2f} s)"
        elif item.retained:
            line += " (retained partial; use --resume)"
        elif item.retained is None:
            line += " (recovery state unavailable)"
        lines.append(line)
    completed = sum(item.status == "completed" for item in report.results)
    lines.append(f"{completed}/{len(report.results)} download(s) completed.")
    return "\n".join(lines)


def format_remote_inspection(report: RemoteInspection) -> str:
    lines = [
        f"Title: {_display(report.title)}",
        f"Duration: {report.duration:.3f} s" if report.duration is not None else "Duration: Unknown",
        "Available formats:",
    ]
    if report.is_live:
        lines.append("  Live media is not supported for download.")
    for item in report.formats:
        fields = [_display(item.format_id), _display(item.format_type), _display(item.extension)]
        if item.width is not None and item.height is not None:
            fields.append(f"{item.width}x{item.height}")
        if item.video_codec:
            fields.append(_display(item.video_codec))
        if item.audio_codec:
            fields.append(_display(item.audio_codec))
        if item.has_drm is True:
            fields.append("Protected")
        elif not item.selectable:
            fields.append("Unavailable")
        lines.append("  " + " | ".join(fields))
    if not report.formats:
        lines.append("  None")
    lines.append("Selection depends on the download mode and output container.")
    return "\n".join(lines)
