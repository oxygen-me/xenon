"""Render each active lane on its own clock schedule, then encode/mux once.

A lane's local NUT intervals retain the original decoded stream geometry.
Explicit concat durations establish the common timeline without cutting
video at audio-only seams (or re-seeking audio at video-only seams).
"""

from pathlib import Path

from xenon.features.editing.domain.composition import LaneRenderInterval, plan_timeline
from xenon.features.editing.domain.export import output_source
from xenon.features.editing.domain.models import EditPlan, TimelineEditRequest
from xenon.features.editing.domain.multitrack import LaneKind
from xenon.features.editing.execution.command import _adjustment_filters, _base_command, _precise_encoders, _seconds
from xenon.features.editing.execution.sequence import _audio_filter, stream_signature
from xenon.shared.errors import FFmpegVerificationError, FileOperationError, ValidationError


def _lane_tracks(plan: EditPlan, kind: LaneKind):
    source = output_source(plan.request)
    if kind is LaneKind.VIDEO and source.video_track is not None:
        return (source.video_track,)
    if kind is LaneKind.AUDIO and source.audio_tracks:
        return source.audio_tracks
    raise ValidationError("The selected lane has no retained output streams.")


def build_lane_interval_command(
    executable: Path, plan: EditPlan, kind: LaneKind, interval: LaneRenderInterval,
    destination: Path, *, template: Path | None = None,
) -> list[str]:
    """Decode only the requested lane, including all of its audio streams."""
    request = plan.request
    if not isinstance(request, TimelineEditRequest):
        raise TypeError("Independent rendering requires a timeline snapshot.")
    tracks = _lane_tracks(plan, kind)
    duration = _seconds(interval.duration_ms)
    args = _base_command(executable)
    gap = interval.source is None
    if gap:
        if template is None:
            raise ValueError("A lane gap requires a verified stream template.")
        path = template
        indices = range(len(tracks))
    else:
        span = interval.source
        source = request.timeline.source(span.source_id).media
        if source != request.source or span.stream_indices != tuple(track.index for track in tracks):
            raise ValidationError("The render interval does not match the inspected source lane.")
        path = source.path
        indices = span.stream_indices
        args += ["-seek_timestamp", "0", "-ss", _seconds(span.source_range.start_ms), "-accurate_seek"]
    args += ["-protocol_whitelist", "file", "-i", str(path), "-t", duration]
    args += [part for index in indices for part in ("-map", f"0:{index}")]
    args += ["-map_metadata", "0", "-map_chapters", "-1"]
    if kind is LaneKind.VIDEO:
        if gap:
            # Independent video can end before audio. Materialize black
            # frames for the whole gap, including trailing gaps; relying
            # on the next segment's first frame is not enough at EOF.
            # A fixed sparse frame cadence avoids relying on the template's
            # possibly unknown/VFR nominal rate. The output -t bounds the
            # repeated frame; the concat manifest sets the exact seam.
            args += ["-vf", "trim=end_frame=1,drawbox=color=black:t=fill,"
                     "loop=loop=-1:size=1:start=0,setpts=N/(10*TB)"]
        args += ["-c:v", "ffv1", "-fps_mode", "passthrough", "-enc_time_base:v", "1:1000"]
    else:
        args += ["-c:a", "pcm_s32le", "-af", _audio_filter(interval.duration_ms, silence=gap)]
    return args + ["-f", "nut", str(destination)]


def build_lane_concat_command(
    executable: Path, plan: EditPlan, manifests: tuple[tuple[LaneKind, Path], ...], destination: Path,
) -> list[str]:
    """Use a separate local concat input for each retained lane, no mixing."""
    if not isinstance(plan.request, TimelineEditRequest):
        raise TypeError("Independent composition requires a timeline snapshot.")
    source = output_source(plan.request)
    expected = tuple(kind for kind, retained in (
        (LaneKind.VIDEO, bool(source.video_track)), (LaneKind.AUDIO, bool(source.audio_tracks)),
    ) if retained)
    if tuple(kind for kind, _ in manifests) != expected:
        raise ValidationError("The rendered lane set does not match the output plan.")
    args = _base_command(executable)
    for _, path in manifests:
        args += ["-protocol_whitelist", "file", "-f", "concat", "-safe", "1", "-i", str(path)]
    args += ["-t", _seconds(plan.request.duration_ms)]
    for input_index, (kind, _) in enumerate(manifests):
        args += [part for index in range(len(_lane_tracks(plan, kind)))
                 for part in ("-map", f"{input_index}:{index}")]
    args += ["-map_metadata", "0", "-map_chapters", "-1"]
    args += _adjustment_filters(plan, audio_base=_audio_filter(plan.request.duration_ms)
                                    if source.audio_tracks else None)
    args += _precise_encoders(plan, composed=True)
    return args + ["-f", plan.muxer, str(destination)]


def render_independent(
    plan: EditPlan, transaction, installation, runner, probe, *,
    is_cancelled, check_cancelled, detail, on_progress,
):
    """Stage, inspect and compose lane intervals; publication stays with EditEngine."""
    if not isinstance(plan.request, TimelineEditRequest):
        raise TypeError("Independent rendering requires a timeline snapshot.")
    composition = plan_timeline(plan.request.timeline)
    duration_ms = composition.duration_ms
    work_ms = duration_ms * len(composition.lanes)
    executable = installation.ffmpeg_path
    completed_ms = 0
    last_progress = 0.0
    identities = {}
    manifests = []

    def report(value):
        nonlocal last_progress
        value = max(last_progress, min(95.0, value))
        if value > last_progress:
            last_progress = value
            if on_progress is not None:
                on_progress(value)

    def verify_files():
        for path, identity in identities.items():
            check_cancelled()
            if transaction.capture_auxiliary(path) != identity:
                raise FileOperationError("An editor lane intermediate changed during composition.")

    for lane in composition.lanes:
        check_cancelled()
        kind = lane.kind
        tracks = _lane_tracks(plan, kind)
        files = []
        for index in range(len(lane.intervals)):
            check_cancelled()
            files.append(transaction.reserve_auxiliary(f"{kind.value}-segment-{index:08d}.nut"))
        # Decode actual clips first to establish the exact stream geometry
        # for silence/black intervals, including leading and trailing gaps.
        order = sorted(range(len(files)), key=lambda index: lane.intervals[index].source is None)
        template = signature = None
        for number, index in enumerate(order, 1):
            check_cancelled()
            transaction.check_ready()
            interval, path = lane.intervals[index], files[index]
            detail(f"Rendering {kind.value} {'gap' if interval.source is None else 'clip'} ({number}/{len(files)})...")
            if interval.source is None and (
                template is None or transaction.capture_auxiliary(template) != identities[template]
            ):
                raise FileOperationError("The editor lane gap template changed.")

            def interval_progress(progress):
                percent = progress.percentage(interval.duration_ms / 1000)
                if percent is not None:
                    report(50 * (completed_ms + interval.duration_ms * min(1, max(0, percent / 100))) / work_ms)

            runner.run(build_lane_interval_command(executable, plan, kind, interval, path, template=template),
                       is_cancelled=is_cancelled, on_progress=interval_progress)
            check_cancelled()
            identity = transaction.capture_auxiliary(path)
            media = probe.probe_executable(installation.ffprobe_path, path, is_cancelled=is_cancelled)
            check_cancelled()
            parameters = stream_signature(tracks, media)
            if transaction.capture_auxiliary(path) != identity:
                raise FileOperationError("An editor lane interval changed during inspection.")
            identities[path] = identity
            if template is None:
                template, signature = path, parameters
            elif parameters != signature:
                raise FFmpegVerificationError("Stream geometry or audio parameters changed between lane intervals.")
            completed_ms += interval.duration_ms
            report(50 * completed_ms / work_ms)

        check_cancelled()
        manifest = transaction.reserve_auxiliary(f"{kind.value}.ffconcat")
        with manifest.open("x", encoding="ascii", newline="\n") as output:
            output.write("ffconcat version 1.0\n")
            for interval, path in zip(lane.intervals, files):
                check_cancelled()
                if transaction.capture_auxiliary(path) != identities[path]:
                    raise FileOperationError("An editor lane interval changed before composition.")
                # Generated ASCII basenames only; no user-controlled
                # filenames or metadata can become concat syntax.
                output.write(f"file {path.name}\nduration {_seconds(interval.duration_ms)}\n")
        identities[manifest] = transaction.capture_auxiliary(manifest)
        manifests.append((kind, manifest))

    check_cancelled()
    transaction.check_ready()
    verify_files()
    detail("Encoding independent timeline...")

    def concat_progress(progress):
        percent = progress.percentage(duration_ms / 1000)
        if percent is not None:
            report(50 + 45 * min(1, max(0, percent / 100)))

    runner.run(build_lane_concat_command(executable, plan, tuple(manifests), transaction.path),
               is_cancelled=is_cancelled, on_progress=concat_progress)
    check_cancelled()
    verify_files()
    report(95)
