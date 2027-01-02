"""Bounded, sequential composition of a single-source clip timeline.

Each non-contiguous source interval is decoded into a local FFV1/PCM
intermediate. An explicit-duration concat manifest positions those intervals
and deliberate gaps; the output is encoded only once to the selected profile.
"""

from dataclasses import dataclass
from pathlib import Path

from xenon.features.editing.domain.models import EditPlan, SequenceEditRequest, TrimRange
from xenon.features.editing.domain.composition import plan_timeline
from xenon.features.editing.domain.multitrack import EditTimeline
from xenon.features.editing.execution.command import _adjustment_filters, _base_command, _precise_encoders, _seconds
from xenon.shared.errors import FFmpegVerificationError, FileOperationError, ValidationError
from xenon.shared.media.models import AudioStream, MediaInfo, VideoStream


@dataclass(frozen=True)
class RenderInterval:
    start_ms: int
    duration_ms: int
    source_range: TrimRange | None


def render_intervals(timeline: EditTimeline) -> tuple[RenderInterval, ...]:
    """Bridge the new planner to the existing synchronized renderer.

    The old combined-stream renderer cannot safely consume independent
    lanes. Reject them explicitly rather than silently falling back to
    the video or audio arrangement.
    """
    if timeline.equivalent_single_track() is None:
        raise ValidationError("Independent stream arrangements require separate-lane rendering.")
    plan = plan_timeline(timeline)
    # For an equivalent legacy track every retained lane has exactly the
    # same continuous ranges and gaps, so they share one input/seek schedule.
    return tuple(RenderInterval(
        item.start_ms, item.duration_ms, item.source.source_range if item.source is not None else None,
    ) for item in plan.lanes[0].intervals)


def _maps(indices) -> list[str]:
    return [part for index in indices for part in ("-map", f"0:{index}")]


def _audio_filter(duration_ms: int, *, silence=False) -> str:
    duration = _seconds(duration_ms)
    prefix = "volume=0," if silence else "aresample=async=1:first_pts=0,"
    return f"{prefix}apad=whole_dur={duration},atrim=duration={duration}"


def build_interval_command(
    executable: Path, plan: EditPlan, interval: RenderInterval, destination: Path,
    *, template: Path | None = None,
) -> list[str]:
    """One source input at a time, fixed intermediate codecs."""
    request = plan.request
    if not isinstance(request, SequenceEditRequest):
        raise TypeError("Interval rendering requires an arranged edit.")
    is_gap = interval.source_range is None
    duration = _seconds(interval.duration_ms)
    args = _base_command(executable)
    if not is_gap:
        args += ["-seek_timestamp", "0", "-ss", _seconds(interval.source_range.start_ms), "-accurate_seek"]
    elif template is None:
        raise ValueError("A gap needs an existing interval as its stream template.")
    args += ["-protocol_whitelist", "file", "-i", str(template if is_gap else request.source.path),
             "-t", duration]
    indices = (range(len(request.source.retained_tracks)) if is_gap
               else (track.index for track in request.source.retained_tracks))
    args += _maps(indices) + ["-map_metadata", "0", "-map_chapters", "-1"]
    if request.source.video_track is not None:
        if is_gap:
            # One black frame at the start of a VFR gap holds until the
            # next segment's first frame. Use the real decoded geometry,
            # orientation, pixel format and aspect ratio as the template.
            args += ["-vf", "trim=end_frame=1,setpts=PTS-STARTPTS,drawbox=color=black:t=fill"]
        args += ["-c:v", "ffv1", "-fps_mode", "passthrough", "-enc_time_base:v", "1:1000"]
    if request.source.audio_tracks:
        args += ["-c:a", "pcm_s32le", "-af", _audio_filter(interval.duration_ms, silence=is_gap)]
    return args + ["-f", "nut", str(destination)]


def build_concat_command(executable: Path, plan: EditPlan, manifest: Path, destination: Path) -> list[str]:
    request = plan.request
    if not isinstance(request, SequenceEditRequest):
        raise TypeError("Concat rendering requires an arranged edit.")
    command = _base_command(executable) + [
        "-protocol_whitelist", "file", "-f", "concat", "-safe", "1", "-i", str(manifest),
        "-t", _seconds(request.duration_ms),
    ]
    command += _maps(range(len(request.source.retained_tracks)))
    command += ["-map_metadata", "0", "-map_chapters", "-1"]
    command += _adjustment_filters(plan, audio_base=_audio_filter(request.duration_ms)
                                    if request.source.audio_tracks else None)
    command += _precise_encoders(plan, composed=True)
    return command + ["-f", plan.muxer, str(destination)]


def stream_signature(retained, media: MediaInfo):
    """Check stream order/codecs and comparable geometry across all intervals."""
    if "nut" not in (media.format.format_name or "").split(","):
        raise FFmpegVerificationError("An editor intermediate is not a NUT stream.")
    if len(retained) != len(media.streams):
        raise FFmpegVerificationError("An editor interval did not retain all source streams.")
    signature = []
    for index, (expected, actual) in enumerate(zip(retained, media.streams)):
        if actual.index != index:
            raise FFmpegVerificationError("An editor interval has unexpected stream indices.")
        if (expected.kind == "video" and isinstance(actual, VideoStream)
                and actual.codec_name == "ffv1" and not actual.attached_pic
                and actual.width and actual.height and actual.pixel_format):
            signature.append(("video", actual.width, actual.height, actual.pixel_format, actual.aspect_ratio))
        elif (expected.kind == "audio" and isinstance(actual, AudioStream)
              and actual.codec_name == "pcm_s32le" and actual.sample_rate and actual.channels):
            signature.append(("audio", actual.sample_rate, actual.channels, actual.channel_layout))
        else:
            raise FFmpegVerificationError("An editor interval has unexpected stream parameters.")
    return tuple(signature)


def render_sequence(
    plan: EditPlan, transaction, installation, runner, probe, *,
    is_cancelled, check_cancelled, detail, on_progress,
):
    """Render generated files in a checked staging directory; never publish here."""
    request = plan.request
    intervals = render_intervals(EditTimeline.from_source(request.source, request.track))
    duration_ms = request.duration_ms
    executable = installation.ffmpeg_path
    if not intervals:
        raise ValueError("An arranged export requires a nonempty timeline.")
    files = []
    for index in range(len(intervals)):
        check_cancelled()
        files.append(transaction.reserve_auxiliary(f"segment-{index:08d}.nut"))
    # Real intervals first so even a leading gap gets a verified template.
    order = sorted(range(len(intervals)), key=lambda index: intervals[index].source_range is None)
    identities = {}
    template = None
    signature = None
    completed_ms = 0
    last_progress = 0.0

    def report(value):
        nonlocal last_progress
        value = max(last_progress, min(95.0, value))
        if value > last_progress:
            last_progress = value
            if on_progress is not None:
                on_progress(value)

    for number, index in enumerate(order, 1):
        check_cancelled()
        transaction.check_ready()
        interval, path = intervals[index], files[index]
        detail(f"Rendering {'gap' if interval.source_range is None else 'clip'} ({number}/{len(files)})...")
        if interval.source_range is None:
            if template is None or transaction.capture_auxiliary(template) != identities[template]:
                raise FileOperationError("The editor gap template changed.")
        def interval_progress(progress):
            percent = progress.percentage(interval.duration_ms / 1000)
            if percent is not None:
                report(50 * (completed_ms + interval.duration_ms * min(1, max(0, percent / 100))) / duration_ms)
        runner.run(build_interval_command(executable, plan, interval, path, template=template),
                   is_cancelled=is_cancelled, on_progress=interval_progress)
        check_cancelled()
        identity = transaction.capture_auxiliary(path)
        media = probe.probe_executable(installation.ffprobe_path, path, is_cancelled=is_cancelled)
        check_cancelled()
        parameters = stream_signature(plan.request.source.retained_tracks, media)
        if transaction.capture_auxiliary(path) != identity:
            raise FileOperationError("The editor interval changed during inspection.")
        identities[path] = identity
        if template is None:
            template, signature = path, parameters
        elif parameters != signature:
            raise FFmpegVerificationError("Stream geometry or audio parameters changed between editor intervals.")
        completed_ms += interval.duration_ms
        report(50 * completed_ms / duration_ms)

    # Use only generated ASCII basenames and exact integer-millisecond lengths;
    # no source path or metadata can become a concat directive.
    check_cancelled()
    manifest = transaction.reserve_auxiliary("sequence.ffconcat")
    with manifest.open("x", encoding="ascii", newline="\n") as output:
        output.write("ffconcat version 1.0\n")
        for interval, path in zip(intervals, files):
            check_cancelled()
            if transaction.capture_auxiliary(path) != identities[path]:
                raise FileOperationError("An editor interval changed before composition.")
            output.write(f"file {path.name}\nduration {_seconds(interval.duration_ms)}\n")
    manifest_identity = transaction.capture_auxiliary(manifest)
    transaction.check_ready()
    check_cancelled()
    if transaction.capture_auxiliary(manifest) != manifest_identity:
        raise FileOperationError("The editor sequence manifest changed.")
    detail("Encoding arranged timeline...")

    def concat_progress(progress):
        percent = progress.percentage(duration_ms / 1000)
        if percent is not None:
            report(50 + 45 * min(1, max(0, percent / 100)))

    runner.run(build_concat_command(executable, plan, manifest, transaction.path),
               is_cancelled=is_cancelled, on_progress=concat_progress)
    check_cancelled()
    # Check inputs again after FFmpeg has finished reading them.
    for path, identity in (*identities.items(), (manifest, manifest_identity)):
        check_cancelled()
        if transaction.capture_auxiliary(path) != identity:
            raise FileOperationError("An editor intermediate changed during composition.")
    report(95)
