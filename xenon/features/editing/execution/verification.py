"""Validate the generated media's structure and aggregate timing."""

import math

from xenon.features.editing.domain.adjustments import transformed_size
from xenon.features.editing.domain.export import output_source
from xenon.features.editing.domain.models import EditPlan, TimelineEditRequest
from xenon.features.editing.validation.source import duration_milliseconds
from xenon.shared.errors import FFmpegVerificationError, ValidationError
from xenon.shared.media.models import AudioStream, MediaInfo, VideoStream


_CODEC_NAMES = {
    "libx264": "h264", "libvpx-vp9": "vp9",
    "libmp3lame": "mp3", "libopus": "opus",
}
_FORMAT_NAMES = {"ipod": "mov", "mp4": "mov", "webm": "matroska", "opus": "ogg"}


def verify_edit_output(plan: EditPlan, source: MediaInfo, output: MediaInfo) -> int:
    """Return measured duration after checking the expected muxer, tracks and timing.

    This is metadata-level verification, not a full decode or frame comparison.
    """
    request = plan.request
    formats = set((output.format.format_name or "").split(","))
    if not formats.intersection({plan.muxer, _FORMAT_NAMES.get(plan.muxer, plan.muxer)}):
        raise FFmpegVerificationError("The exported container is not the selected format.")

    expected = []
    for track in output_source(request).retained_tracks:
        encoder = plan.video_encoder if track.kind == "video" else plan.audio_encoder
        codec = track.codec if plan.is_approximate else _CODEC_NAMES.get(encoder, encoder)
        expected.append((track.kind, codec))
    actual = []
    for stream in output.streams:
        if isinstance(stream, VideoStream) and not stream.attached_pic:
            actual.append(("video", stream.codec_name))
        elif isinstance(stream, AudioStream):
            actual.append(("audio", stream.codec_name))
        else:
            raise FFmpegVerificationError("Unexpected stream in the exported media.")
    if actual != expected:
        raise FFmpegVerificationError("The exported tracks do not match the edit plan.")

    if request.adjustments.video.active:
        expected_size = transformed_size(request.source.video_geometry, request.adjustments.video)
        video = output.video_streams[0]
        if (video.width, video.height) != expected_size or video.rotation_degrees != 0:
            raise FFmpegVerificationError("The exported video geometry does not match the adjustments.")

    try:
        duration = duration_milliseconds(output.format.duration)
    except ValidationError as error:
        raise FFmpegVerificationError("The exported media has no valid duration.") from error

    # Compressed audio padding and video frame spacing affect container-level
    # duration. A coarse runtime sanity check cannot certify exact cut points.
    tolerance = 250
    for stream in source.video_streams:
        if not stream.attached_pic and stream.frame_rate and math.isfinite(stream.frame_rate):
            tolerance = max(tolerance, math.ceil(2000 / max(2, stream.frame_rate)))
    if plan.is_approximate:
        if duration > request.source.duration_ms + max(1000, tolerance):
            raise FFmpegVerificationError("The copy export is longer than the source.")
    else:
        if abs(duration - request.duration_ms) > tolerance:
            raise FFmpegVerificationError("The precise export duration differs from the requested edit.")
    # Aggregate duration alone can hide a truncated independently rendered
    # lane. Check individual stream durations when the container exposes
    # them; formats without per-stream timing still use the aggregate check.
    if isinstance(request, TimelineEditRequest) and request.timeline.equivalent_single_track() is None:
        for stream in output.streams:
            if stream.duration is None:
                continue
            try:
                measured = duration_milliseconds(stream.duration)
            except ValidationError as error:
                raise FFmpegVerificationError("An exported lane has invalid duration.") from error
            bound = tolerance if isinstance(stream, VideoStream) else 250
            if abs(measured - request.duration_ms) > bound:
                raise FFmpegVerificationError("An exported lane duration differs from the timeline.")
    return duration


def verify_trim_output(plan: EditPlan, source: MediaInfo, output: MediaInfo) -> int:
    """Compatibility entry point for existing trim callers."""
    return verify_edit_output(plan, source, output)
