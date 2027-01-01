"""Resolve inspected files against a shared conversion policy and local claims."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from os.path import splitext

from xenon.features.conversion.domain.compatibility import (
    recommend_stream_configuration, validate_conversion_compatibility,
)
from xenon.features.conversion.domain.models import (
    AudioOptions, ConversionRequest, StreamMode, SubtitleOptions, VideoOptions,
)
from xenon.features.conversion.validation.request import validate_conversion_request
from xenon.features.conversion.validation.source import validate_conversion_media
from xenon.shared.errors import ValidationError
from xenon.shared.files.staging import is_incomplete_media_path
from xenon.shared.files.validation import validate_local_path
from xenon.shared.media.capabilities import CodecType, FFmpegCapabilities
from xenon.shared.media.compatibility import (
    ContainerCompatibility, filter_compatible_encoders, get_container_compatibility, supports_stream,
)
from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim


@dataclass(frozen=True)
class ConversionBatchPolicy:
    extension: str = ".mp4"
    video: str = "auto"
    audio: str = "auto"
    subtitles: str = "auto"
    preserve_metadata: bool = True


@dataclass(frozen=True)
class ConversionBatchEntry:
    path: Path
    filename: str
    included: bool = True
    media: MediaInfo | None = field(default=None, repr=False)
    source: SourceClaim | None = None
    inspection_status: str = "Not inspected"
    replacement: DestinationClaim | None = None


@dataclass(frozen=True)
class ConversionBatchReview:
    entry: ConversionBatchEntry
    status: str
    claim: DestinationClaim | None = None
    planned: ConversionRequest | None = None
    request: ConversionRequest | None = None

    @property
    def needs_replace(self) -> bool:
        return self.planned is not None and self.claim is not None and self.claim.file_signature is not None


def capture_batch_source(path: Path) -> SourceClaim:
    if not path.is_absolute() or ".." in path.parts or is_incomplete_media_path(path):
        raise ValidationError("Choose an ordinary, absolute local media file.")
    claim = SourceClaim.capture(path)
    if is_incomplete_media_path(claim.file.canonical):
        raise ValidationError("Incomplete media cannot be converted.")
    return claim


def validate_batch_filename(name: str) -> None:
    if not name or name in {".", ".."} or any(c in name for c in "/\\"):
        raise ValidationError("Enter a file name, not a path.")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValidationError("The file name contains invalid characters.")
    try:
        if len(name.encode("utf-16-le")) > 510:
            raise ValidationError("The file name is too long.")
    except UnicodeEncodeError:
        raise ValidationError("The file name contains invalid characters.") from None
    validate_local_path(Path(name))


def suggest_batch_filename(path: Path, extension: str) -> str:
    stem = path.stem.encode("utf-16-le", errors="replace")[:400].decode(
        "utf-16-le", errors="ignore",
    ).rstrip(" .")
    filename = f"{stem}.converted{extension}"
    try:
        validate_batch_filename(filename)
    except ValidationError:
        filename = f"media.converted{extension}"
    return filename


def apply_batch_extension(entry: ConversionBatchEntry, extension: str) -> ConversionBatchEntry:
    stem, _ = splitext(entry.filename)
    return replace(entry, filename=stem + extension, replacement=None)


def compatible_encoders(
    profile: ContainerCompatibility, codec_type: CodecType, capabilities: FFmpegCapabilities,
) -> tuple[str, ...]:
    return filter_compatible_encoders(profile, codec_type, tuple(
        encoder.name for encoder in capabilities.get_encoders(codec_type)
    ))


def _resolve_stream(profile, codec_type, streams, choice, capabilities, options_type):
    if not streams or choice == "discard":
        return options_type(mode=StreamMode.DISCARD)
    if not supports_stream(profile, codec_type):
        raise ValidationError(f"{profile.extension} cannot retain {codec_type.value}; choose Discard.")
    encoders = compatible_encoders(profile, codec_type, capabilities)
    if choice == "auto":
        recommendation = recommend_stream_configuration(
            profile, codec_type, tuple(stream.codec_name for stream in streams), encoders,
        )
        if not recommendation.is_available:
            raise ValidationError(f"No compatible {codec_type.value} encoder is installed.")
        return options_type(mode=recommendation.mode, encoder=recommendation.encoder)
    if choice == "copy":
        return options_type(mode=StreamMode.COPY)
    if isinstance(choice, str) and choice.startswith("encode:"):
        encoder = choice.removeprefix("encode:")
        if encoder not in encoders:
            raise ValidationError(f"The selected {codec_type.value} encoder is unavailable or incompatible.")
        return options_type(mode=StreamMode.ENCODE, encoder=encoder)
    raise ValidationError("Invalid batch stream policy.")


def build_batch_request(
    entry: ConversionBatchEntry, output: Path, policy: ConversionBatchPolicy,
    capabilities: FFmpegCapabilities, *, overwrite: bool = False,
) -> ConversionRequest:
    if entry.media is None:
        raise ValidationError("Inspect the input first.")
    profile = get_container_compatibility(policy.extension)
    if profile is None or capabilities.find_muxer(profile.muxer) is None:
        raise ValidationError("The selected output format is unavailable.")
    if output.suffix.casefold() != profile.extension:
        raise ValidationError(f"The file name must use {profile.extension}.")
    options = tuple(
        _resolve_stream(profile, codec, streams, choice, capabilities, kind)
        for codec, streams, choice, kind in (
            (CodecType.VIDEO, entry.media.video_streams, policy.video, VideoOptions),
            (CodecType.AUDIO, entry.media.audio_streams, policy.audio, AudioOptions),
            (CodecType.SUBTITLE, entry.media.subtitle_streams, policy.subtitles, SubtitleOptions),
        )
    )
    request = ConversionRequest(
        entry.path, output, profile.muxer, options[0], options[1], options[2],
        preserve_metadata=policy.preserve_metadata, overwrite=overwrite,
    )
    validate_conversion_request(request)
    validate_conversion_media(request, entry.media)
    validate_conversion_compatibility(request, entry.media)
    return request


def review_conversion_batch(
    entries: tuple[ConversionBatchEntry, ...], directory: Path | None,
    policy: ConversionBatchPolicy, capabilities: FFmpegCapabilities | None,
    *, is_reserved: Callable[[DestinationClaim], bool] = lambda _: False,
    source_reserved: Callable[[SourceClaim], bool] = lambda _: False,
) -> tuple[ConversionBatchReview, ...]:
    sources = []
    source_keys = set()
    for entry in entries:
        try:
            current = capture_batch_source(entry.path)
        except ValidationError as error:
            sources.append((None, str(error)))
        else:
            sources.append((current, ""))
            source_keys.update(current.file.keys)

    results = []
    claim_rows = {}
    duplicates = set()
    for index, (entry, (current, source_error)) in enumerate(zip(entries, sources)):
        if entry.source is not None and current != entry.source:
            entry = replace(entry, media=None, source=None, replacement=None,
                            inspection_status="Input changed; inspect again.")
        if not entry.included:
            results.append(ConversionBatchReview(entry, "Excluded"))
            continue
        if current is None:
            results.append(ConversionBatchReview(entry, source_error))
            continue
        if source_reserved(current):
            results.append(ConversionBatchReview(entry, "Input reserved by another task."))
            continue
        if entry.media is None or entry.source is None:
            results.append(ConversionBatchReview(entry, entry.inspection_status))
            continue
        if capabilities is None:
            results.append(ConversionBatchReview(entry, "Check FFmpeg tools first."))
            continue

        claim = planned = request = None
        try:
            validate_batch_filename(entry.filename)
            folder = entry.path.parent if directory is None else directory
            if not folder.is_absolute() or ".." in folder.parts:
                raise ValidationError("Choose an absolute output folder.")
            output = folder / entry.filename
            if is_incomplete_media_path(output):
                raise ValidationError("Cannot save into an incomplete media staging directory.")
            claim = DestinationClaim.capture(output)
            if is_incomplete_media_path(claim.canonical):
                raise ValidationError("Cannot save into an incomplete media staging directory.")
            for key in claim.keys:
                if key in claim_rows:
                    duplicates.update((index, claim_rows[key]))
                else:
                    claim_rows[key] = index
            if claim.keys & source_keys:
                raise ValidationError("Output is also a batch input.")
            overwrite = claim.file_signature is not None
            planned = build_batch_request(entry, output, policy, capabilities, overwrite=overwrite)
            if is_reserved(claim):
                status = "Output reserved by another task."
            elif overwrite and entry.replacement != claim:
                status = "Confirm replacement."
            else:
                request = planned
                status = "Ready"
        except ValidationError as error:
            status = str(error)
        if entry.replacement is not None and entry.replacement != claim:
            entry = replace(entry, replacement=None)
        results.append(ConversionBatchReview(entry, status, claim, planned, request))

    for index in duplicates:
        results[index] = replace(results[index], status="Duplicate output: rename or exclude.", request=None)
    return tuple(results)
