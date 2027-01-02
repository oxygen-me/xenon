"""Translate a validated edit plan into an explicit local FFmpeg command."""

from pathlib import Path

from xenon.features.editing.domain.export import output_source
from xenon.features.editing.domain.models import EditPlan, EditRequest


def _seconds(milliseconds: int) -> str:
    return f"{milliseconds // 1000}.{milliseconds % 1000:03d}"


def build_trim_command(executable: Path, plan: EditPlan, staging_path: Path) -> list[str]:
    """Seek relative to the source's start, preserving all retained streams."""
    request = plan.request
    if not isinstance(request, EditRequest):
        raise TypeError("A trim command requires a trim request.")
    command = [
        *_base_command(executable),
        "-seek_timestamp", "0", "-ss", _seconds(request.trim.start_ms),
        "-noaccurate_seek" if plan.is_approximate else "-accurate_seek",
        "-protocol_whitelist", "file", "-i", str(request.source.path),
        "-t", _seconds(request.trim.duration_ms),
    ]
    for track in request.source.retained_tracks:
        command.extend(("-map", f"0:{track.index}"))
    command.extend(("-map_metadata", "0", "-map_chapters", "-1"))

    if plan.is_approximate:
        command.extend(("-c", "copy", "-avoid_negative_ts", "make_zero"))
    else:
        command.extend(_adjustment_filters(plan))
        command.extend(_precise_encoders(plan))

    command.extend(("-f", plan.muxer, str(staging_path)))
    return command


def _base_command(executable: Path) -> list[str]:
    return [
        str(executable), "-hide_banner", "-loglevel", "error", "-nostdin",
        "-n", "-xerror", "-abort_on", "empty_output+empty_output_stream",
        "-progress", "pipe:1", "-nostats",
    ]


def _adjustment_filters(plan: EditPlan, *, audio_base: str | None = None) -> list[str]:
    """Apply user settings exactly once, at the final encode boundary."""
    adjustments = plan.request.adjustments
    video = adjustments.video
    filters = []
    if video.crop:
        crop = video.crop
        filters.append(f"crop={crop.width}:{crop.height}:{crop.left}:{crop.top}:exact=1")
    filters += {0: [], 90: ["transpose=clock"], 180: ["hflip", "vflip"],
                270: ["transpose=cclock"]}[video.rotation]
    if video.flip_horizontal:
        filters.append("hflip")
    if video.flip_vertical:
        filters.append("vflip")
    args = ["-vf", ",".join(filters)] if filters else []
    audio = {item.stream_index: item for item in adjustments.audio if item.active}
    if not audio:
        return args + (["-af", audio_base] if audio_base else [])
    for ordinal, track in enumerate(output_source(plan.request).audio_tracks):
        chain = [audio_base] if audio_base else []
        if (item := audio.get(track.index)) is not None:
            gain = 0 if item.muted else item.gain_percent
            chain.append(f"volume={gain}/100")
        if chain:
            args += [f"-filter:a:{ordinal}", ",".join(chain)]
    return args


def _precise_encoders(plan: EditPlan, *, composed=False) -> list[str]:
    command = []
    if plan.video_encoder:
        command.extend(("-c:v", plan.video_encoder, "-fps_mode", "passthrough"))
        if composed:
            # Preserve the millisecond seam timestamps rather than snapping
            # to the average frame rate reported by the first interval.
            command.extend(("-enc_time_base:v", "1:1000"))
        if plan.video_encoder == "libx264":
            command.extend(("-crf", "20", "-preset", "medium"))
        elif plan.video_encoder == "libvpx-vp9":
            command.extend(("-crf", "30", "-b:v", "0"))
    if plan.audio_encoder:
        command.extend(("-c:a", plan.audio_encoder))
    return command
