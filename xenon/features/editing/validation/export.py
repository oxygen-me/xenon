"""Resolve explicit copy/precise export modes against installed FFmpeg capabilities."""

from xenon.features.editing.domain.adjustments import EditAdjustments, validate_adjustments
from xenon.features.editing.domain.export import EDIT_OUTPUT_PROFILES, output_source, timeline_output_source
from xenon.features.editing.domain.models import EditExportMode, EditPlan, EditSource, ExportRequest, SequenceEditRequest, TimelineEditRequest, MAX_DURATION_MS
from xenon.features.editing.domain.multitrack import EditTimeline
from xenon.features.editing.validation.request import validate_edit_request
from xenon.shared.errors import ValidationError
from xenon.shared.media.capabilities import CodecType, FFmpegCapabilities
from xenon.shared.media.compatibility import get_container_compatibility, supports_codec, supports_encoder


def resolve_edit_plan(request: ExportRequest, capabilities: FFmpegCapabilities) -> EditPlan:
    """Choose the actual muxer and fixed precise encoders, without silent fallbacks."""
    validate_edit_request(request)

    if isinstance(request, TimelineEditRequest):
        equivalent = request.timeline.equivalent_single_track()
        composed = equivalent is None or equivalent.single_source_range() is None
    else:
        composed = isinstance(request, SequenceEditRequest) and request.track.single_source_range() is None
    muxer, video, audio = resolve_output_profile(
        output_source(request), request.output_path.suffix.casefold(), request.mode, capabilities,
        composed=composed, adjustments=request.adjustments,
    )
    return EditPlan(request, muxer, video, audio)


def resolve_output_profile(
    source: EditSource, extension: str, mode: EditExportMode, capabilities: FFmpegCapabilities,
    *, composed: bool = False, adjustments: EditAdjustments = EditAdjustments(),
) -> tuple[str, str | None, str | None]:
    """Resolve a format without touching the filesystem, also used by the UI."""
    if not isinstance(mode, EditExportMode):
        raise ValidationError("Unknown editor export mode.")
    validate_adjustments(source, adjustments, precise=mode is EditExportMode.PRECISE)
    if composed and mode is EditExportMode.STREAM_COPY:
        raise ValidationError("Arranged timelines require precise export.")
    output = EDIT_OUTPUT_PROFILES.get(extension)
    if output is None:
        raise ValidationError("Choose a supported editor output format.")
    compatibility = get_container_compatibility(output.extension)
    if compatibility is None or capabilities.find_muxer(compatibility.muxer) is None:
        raise ValidationError("The selected output format is unavailable in FFmpeg.")

    video, audio = source.video_track, source.audio_tracks
    if (video is None) != (output.video_encoder is None):
        raise ValidationError("Choose a video format for video or an audio format for audio.")
    if len(audio) > 1 and not output.multiple_audio_tracks:
        raise ValidationError("This output format cannot preserve all source audio tracks.")

    if mode is EditExportMode.STREAM_COPY:
        for track in source.retained_tracks:
            kind = CodecType(track.kind)
            if not supports_codec(compatibility, kind, track.codec):
                raise ValidationError("Stream copy is incompatible with this output format. Choose precise export or a different format.")
        return compatibility.muxer, None, None

    video_encoder = output.video_encoder if video else None
    audio_encoder = output.audio_encoder if audio else None
    for name, kind in ((video_encoder, CodecType.VIDEO), (audio_encoder, CodecType.AUDIO)):
        if name is None:
            continue
        encoder = capabilities.find_encoder(name)
        if (encoder is None or encoder.codec_type is not kind
                or not supports_encoder(compatibility, kind, name)):
            raise ValidationError(f"The precise export encoder '{name}' is unavailable.")
    if composed:
        # The sequence renderer uses one local FFV1/PCM NUT interval at a
        # time, then a safe concat manifest and the normal output encoder.
        if (capabilities.find_muxer("nut") is None or capabilities.find_demuxer("nut") is None
                or capabilities.find_demuxer("concat") is None):
            raise ValidationError("Arranged export requires FFmpeg's NUT and concat formats.")
        for name, kind, required in (("ffv1", CodecType.VIDEO, bool(video)),
                                     ("pcm_s32le", CodecType.AUDIO, bool(audio))):
            if required:
                encoder = capabilities.find_encoder(name)
                decoder = capabilities.find_decoder(name)
                if (encoder is None or encoder.codec_type is not kind
                        or decoder is None or decoder.codec_type is not kind):
                    raise ValidationError(f"Arranged export requires FFmpeg's {name} encoder and decoder.")
    return compatibility.muxer, video_encoder, audio_encoder


def available_edit_formats(source: EditSource, mode: EditExportMode, capabilities: FFmpegCapabilities,
                           *, composed: bool = False,
                           adjustments: EditAdjustments = EditAdjustments()) -> tuple[str, ...]:
    """Only expose formats that can preserve the retained streams."""
    result = []
    for extension in EDIT_OUTPUT_PROFILES:
        try:
            resolve_output_profile(source, extension, mode, capabilities, composed=composed, adjustments=adjustments)
        except ValidationError:
            continue
        result.append(extension)
    return tuple(result)


def available_timeline_formats(timeline: EditTimeline, capabilities: FFmpegCapabilities,
                               *, adjustments: EditAdjustments = EditAdjustments()) -> tuple[str, ...]:
    """Formats for the actual retained lane set, including intentional omission."""
    source = timeline_output_source(timeline)
    if timeline.duration_ms > MAX_DURATION_MS // 1000:
        raise ValidationError("The arranged timeline exceeds FFmpeg's supported duration.")
    equivalent = timeline.equivalent_single_track()
    return available_edit_formats(source, EditExportMode.PRECISE, capabilities,
                                  composed=equivalent is None or equivalent.single_source_range() is None,
                                  adjustments=adjustments)
