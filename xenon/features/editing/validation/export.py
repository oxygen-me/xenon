"""Resolve explicit copy/precise export modes against installed FFmpeg capabilities."""

from xenon.features.editing.domain.export import EDIT_OUTPUT_PROFILES
from xenon.features.editing.domain.models import EditExportMode, EditPlan, EditRequest
from xenon.features.editing.validation.request import validate_edit_request
from xenon.shared.errors import ValidationError
from xenon.shared.media.capabilities import CodecType, FFmpegCapabilities
from xenon.shared.media.compatibility import get_container_compatibility, supports_codec, supports_encoder


def resolve_edit_plan(request: EditRequest, capabilities: FFmpegCapabilities) -> EditPlan:
    """Choose the actual muxer and fixed precise encoders, without silent fallbacks."""
    validate_edit_request(request)

    output = EDIT_OUTPUT_PROFILES.get(request.output_path.suffix.casefold())
    if output is None:
        raise ValidationError("Choose a supported editor output format.")
    compatibility = get_container_compatibility(output.extension)
    if compatibility is None or capabilities.find_muxer(compatibility.muxer) is None:
        raise ValidationError("The selected output format is unavailable in FFmpeg.")

    video, audio = request.source.video_track, request.source.audio_tracks
    if (video is None) != (output.video_encoder is None):
        raise ValidationError("Choose a video format for video or an audio format for audio.")
    if len(audio) > 1 and not output.multiple_audio_tracks:
        raise ValidationError("This output format cannot preserve all source audio tracks.")

    if request.mode is EditExportMode.STREAM_COPY:
        for track in request.source.retained_tracks:
            kind = CodecType(track.kind)
            if not supports_codec(compatibility, kind, track.codec):
                raise ValidationError("Stream copy is incompatible with this output format. Choose precise export or a different format.")
        return EditPlan(request, compatibility.muxer, None, None)

    video_encoder = output.video_encoder if video else None
    audio_encoder = output.audio_encoder if audio else None
    for name, kind in ((video_encoder, CodecType.VIDEO), (audio_encoder, CodecType.AUDIO)):
        if name is None:
            continue
        encoder = capabilities.find_encoder(name)
        if (encoder is None or encoder.codec_type is not kind
                or not supports_encoder(compatibility, kind, name)):
            raise ValidationError(f"The precise export encoder '{name}' is unavailable.")
    return EditPlan(request, compatibility.muxer, video_encoder, audio_encoder)
