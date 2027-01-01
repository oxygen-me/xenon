"""Translate a validated edit plan into an explicit local FFmpeg command."""

from pathlib import Path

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
        command.extend(_precise_encoders(plan))

    command.extend(("-f", plan.muxer, str(staging_path)))
    return command


def _base_command(executable: Path) -> list[str]:
    return [
        str(executable), "-hide_banner", "-loglevel", "error", "-nostdin",
        "-n", "-xerror", "-abort_on", "empty_output+empty_output_stream",
        "-progress", "pipe:1", "-nostats",
    ]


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
