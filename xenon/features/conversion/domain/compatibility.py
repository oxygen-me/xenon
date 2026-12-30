"""Conversion-specific stream recommendations and compatibility validation."""

from dataclasses import dataclass

from xenon.features.conversion.domain.models import (
    ConversionRequest,
    StreamMode,
)
from xenon.shared.errors import ValidationError
from xenon.shared.media.capabilities import CodecType
from xenon.shared.media.compatibility import (
    ContainerCompatibility,
    can_copy_streams,
    get_container_compatibility,
    preferred_encoder,
    supports_codec,
    supports_encoder,
    supports_stream,
)
from xenon.shared.media.models import MediaInfo


@dataclass(frozen=True)
class StreamRecommendation:
    """Recommended configuration for a stream category."""

    mode: StreamMode
    encoder: str | None = None
    reason: str | None = None

    @property
    def is_available(self) -> bool:
        return (
            self.mode != StreamMode.ENCODE
            or self.encoder is not None
        )


def recommend_stream_configuration(
    profile: ContainerCompatibility,
    codec_type: CodecType,
    source_codecs: tuple[str | None, ...],
    available_encoders: tuple[str, ...],
) -> StreamRecommendation:
    """Recommend a conservative output configuration."""

    if not source_codecs:
        return StreamRecommendation(
            mode=StreamMode.DISCARD,
            reason="No source streams.",
        )

    if not supports_stream(profile, codec_type):
        return StreamRecommendation(
            mode=StreamMode.DISCARD,
            reason=(
                "The output format does not support "
                "this stream category."
            ),
        )

    if can_copy_streams(
        profile,
        codec_type,
        source_codecs,
    ):
        return StreamRecommendation(
            mode=StreamMode.COPY,
        )

    encoder = preferred_encoder(
        profile,
        codec_type,
        available_encoders,
    )

    if encoder is None:
        return StreamRecommendation(
            mode=StreamMode.ENCODE,
            reason=(
                "No compatible encoder is available."
            ),
        )

    return StreamRecommendation(
        mode=StreamMode.ENCODE,
        encoder=encoder,
        reason=(
            "Source codecs require conversion "
            "for this output format."
        ),
    )


def validate_conversion_compatibility(
    request: ConversionRequest,
    media: MediaInfo | None = None,
) -> None:
    """Validate a request against the supported format policy."""

    profile = get_container_compatibility(
        request.output_path.suffix,
        request.container,
    )

    if profile is None:
        return

    categories = (
        (
            request.video,
            CodecType.VIDEO,
            media.video_streams if media else (),
        ),
        (
            request.audio,
            CodecType.AUDIO,
            media.audio_streams if media else (),
        ),
        (
            request.subtitles,
            CodecType.SUBTITLE,
            media.subtitle_streams if media else (),
        ),
    )

    for options, codec_type, streams in categories:
        if options.mode == StreamMode.DISCARD:
            continue

        # A retained but absent category produces no streams.
        if media is not None and not streams:
            continue

        category = codec_type.value

        if not supports_stream(profile, codec_type):
            raise ValidationError(
                f"{profile.extension} does not support "
                f"{category} streams."
            )

        if options.mode == StreamMode.ENCODE:
            if not supports_encoder(
                profile,
                codec_type,
                options.encoder,
            ):
                raise ValidationError(
                    f"Encoder '{options.encoder}' is not "
                    f"supported by the "
                    f"{profile.extension} compatibility policy."
                )

        elif options.mode == StreamMode.COPY:
            if media is None:
                continue

            for stream in streams:
                if not supports_codec(
                    profile,
                    codec_type,
                    stream.codec_name,
                ):
                    codec = (
                        stream.codec_name
                        or "unknown"
                    )

                    raise ValidationError(
                        f"Cannot copy {category} codec "
                        f"'{codec}' to {profile.extension}."
                    )