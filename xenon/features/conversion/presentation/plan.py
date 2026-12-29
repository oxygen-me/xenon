"""Explain the effective conversion request without depending on Qt."""

from dataclasses import dataclass

from xenon.features.conversion.domain.models import AudioOptions, StreamMode, SubtitleOptions, VideoOptions
from xenon.gui.presentation.formatting import format_bit_rate, format_frame_rate, format_sample_rate
from xenon.shared.media.models import MediaInfo


_ENCODER_NAMES = {
    "libx264": "H.264",
    "libx265": "H.265 / HEVC",
    "libvpx": "VP8",
    "libvpx-vp9": "VP9",
    "libaom-av1": "AV1",
    "libsvtav1": "AV1",
    "libmp3lame": "MP3",
    "libopus": "Opus",
    "libvorbis": "Vorbis",
    "aac": "AAC",
    "flac": "FLAC",
    "alac": "ALAC",
    "pcm_s16le": "16-bit PCM",
    "pcm_s24le": "24-bit PCM",
    "pcm_s32le": "32-bit PCM",
    "srt": "SubRip",
    "mov_text": "MP4 subtitles",
}


@dataclass(frozen=True)
class ConversionPlan:
    operations: tuple[str, ...]
    warnings: tuple[str, ...]


def _track_count(kind: str, count: int) -> str:
    return f"{count} {kind} {'track' if count == 1 else 'tracks'}"


def _parameters(options: VideoOptions | AudioOptions | SubtitleOptions) -> str:
    parts = []
    if isinstance(options, (VideoOptions, AudioOptions)) and options.bit_rate is not None:
        parts.append(format_bit_rate(options.bit_rate).replace(".00 ", " "))
    if isinstance(options, VideoOptions):
        if options.width is not None and options.height is not None:
            parts.append(f"{options.width} × {options.height}")
        elif options.width is not None:
            parts.append(f"{options.width} px wide")
        elif options.height is not None:
            parts.append(f"{options.height} px high")
        if options.frame_rate is not None:
            parts.append(format_frame_rate(options.frame_rate))
        if options.quality is not None:
            parts.append(f"quality {options.quality:g}")
        if options.preset is not None:
            parts.append(f"{options.preset} preset")
    elif isinstance(options, AudioOptions):
        if options.channels is not None:
            parts.append(f"{options.channels} {'channel' if options.channels == 1 else 'channels'}")
        if options.sample_rate is not None:
            parts.append(format_sample_rate(options.sample_rate))
    return f" ({', '.join(parts)})" if parts else ""


def summarize_conversion(
    media: MediaInfo,
    video: VideoOptions,
    audio: AudioOptions,
    subtitles: SubtitleOptions,
    preserve_metadata: bool,
) -> ConversionPlan:
    """Describe the current stream modes and flag actual source streams that are omitted."""
    operations = []
    warnings = []
    omitted = []
    categories = (
        ("video", video, len(media.video_streams)),
        ("audio", audio, len(media.audio_streams)),
        ("subtitle", subtitles, len(media.subtitle_streams)),
    )
    for kind, options, count in categories:
        if not count:
            continue
        tracks = _track_count(kind, count)
        if options.mode == StreamMode.COPY:
            operations.append(f"Keep {tracks} without re-encoding.")
        elif options.mode == StreamMode.DISCARD:
            omitted.append(tracks)
        elif options.encoder is None:
            warnings.append(f"No compatible {kind} encoder selected.")
        else:
            encoder = _ENCODER_NAMES.get(options.encoder, options.encoder)
            operations.append(f"Re-encode {tracks} as {encoder}{_parameters(options)}.")

    other_count = len(media.streams) - sum(count for _, _, count in categories)
    if other_count > 0:
        omitted.append(f"{other_count} other {'stream' if other_count == 1 else 'streams'}")
    if omitted:
        warnings.append("Omitted from output: " + ", ".join(omitted) + ".")
    if not preserve_metadata:
        warnings.append("Source metadata will not be preserved.")
    return ConversionPlan(tuple(operations), tuple(warnings))
