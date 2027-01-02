"""Metadata-only review and authorized media downloads through shared services."""

from dataclasses import dataclass, replace
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, unquote, urlsplit

from xenon.cli.consent import confirm_replacements
from xenon.cli.contracts import (
    DownloadOutcome, DownloadReport, MediaDownloadCommand, RemoteFormatSummary, RemoteInspection,
)
from xenon.cli.links import read_links
from xenon.cli.paths import resolve_directory, resolve_output_path, review_destination
from xenon.cli.presentation import terminal_text
from xenon.cli.progress import ConsoleProgress
from xenon.cli.runtime import _core_application, console_interrupts, open_console_runtime
from xenon.features.downloads.adapters.ytdlp.engine import YtDlpEngine
from xenon.features.downloads.domain.models import DownloadMode, DownloadRequest, DownloadResult
from xenon.features.downloads.domain.remote_media import RemoteFormatType, RemoteMediaInfo
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.features.downloads.execution.engine import DownloadEngine
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.validation.media_batch import (
    MediaBatchEntry, available_extensions, review_media_batch, with_media,
)
from xenon.features.downloads.validation.request import (
    is_selectable_format_id, validate_download_selection, validate_download_url,
)
from xenon.shared.errors import ConfigurationError, OperationCancelledError, OperationError, ValidationError
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim
from xenon.shared.tasks.models import Task, TaskStatus


_MODES = {
    "video-audio": DownloadMode.VIDEO_AUDIO,
    "video-only": DownloadMode.VIDEO_ONLY,
    "audio-only": DownloadMode.AUDIO_ONLY,
}
_URL_PATTERN = re.compile(r"""(?i)https?://[^\s<>'"]+""")


def _safe_text(value: str, url: str) -> str:
    # Do not reveal remote response URLs or known signed query values, even
    # if an external extractor includes them in a diagnostic or title.
    text = _URL_PATTERN.sub("[URL redacted]", value)
    parsed = urlsplit(url)
    secrets = {parsed.query, parsed.fragment}
    for key, secret in parse_qsl(parsed.query, keep_blank_values=False):
        if len(secret) >= 4:
            secrets.add(secret)
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            text = text.replace(secret, "[redacted]").replace(unquote(secret), "[redacted]")
    return terminal_text(text)


def _validate_url(url: str, allow_http: bool) -> None:
    validate_download_url(url)
    if len(url) > 256_000:
        raise ValidationError("The media URL is too long.")
    if urlsplit(url).scheme == "http" and not allow_http:
        raise ValidationError("Unencrypted HTTP URLs require --allow-http.")


def _extract(urls: tuple[str, ...]) -> tuple[RemoteMediaInfo, ...]:
    with console_interrupts() as interrupt:
        with open_console_runtime(interrupt) as runtime:
            service = RemoteExtractionService(YtDlpEngine(runtime.ytdlp_locator()), runtime.tasks)
            print(f"Inspecting {len(urls)} media URL(s)...", file=sys.stderr, flush=True)
            tasks = runtime.run_batch(
                lambda: service.submit_batch(urls),
                progress=ConsoleProgress(tuple(f"Link {index}" for index in range(1, len(urls) + 1)), sys.stderr),
            )
            interrupt.check()
            results = []
            for index, (task, url) in enumerate(zip(tasks, urls), 1):
                if task.status is TaskStatus.CANCELLED:
                    raise OperationCancelledError("Media inspection cancelled.")
                if task.status is not TaskStatus.COMPLETED or not isinstance(task.result, RemoteMediaInfo):
                    raise OperationError(f"Link {index}: {_safe_text(task.error or 'Media inspection failed.', url)}")
                if task.result.url != url:
                    raise OperationError(f"Link {index}: Media inspection returned mismatched information.")
                results.append(task.result)
            return tuple(results)


def inspect_url(url: str, *, allow_http: bool = False) -> RemoteInspection:
    _validate_url(url, allow_http)
    _application = _core_application()
    media, = _extract((url,))
    live = media.is_live is True or media.live_status in {"is_live", "is_upcoming", "post_live"}
    duplicates = len({item.format_id for item in media.formats}) != len(media.formats)

    def clean(value: str | None) -> str | None:
        return _safe_text(value, url) if value is not None else None

    return RemoteInspection(
        title=_safe_text(media.title, url), duration=media.duration, is_live=live,
        formats=tuple(RemoteFormatSummary(
            format_id=_safe_text(item.format_id, url), extension=clean(item.extension),
            format_type=item.format_type.name.lower(), video_codec=clean(item.video_codec),
            audio_codec=clean(item.audio_codec), width=item.width, height=item.height,
            frame_rate=item.frame_rate, estimated_size=item.estimated_size,
            has_drm=item.has_drm,
            selectable=not live and not duplicates and item.has_drm is not True
            and item.format_type is not RemoteFormatType.UNKNOWN
            and is_selectable_format_id(item.format_id)
            and _safe_text(item.format_id, url) == item.format_id,
        ) for item in media.formats),
    )


@dataclass(frozen=True)
class MediaInputs:
    entries: tuple[MediaBatchEntry, ...]
    list_source: SourceClaim | None
    directory: Path
    extension: str
    mode: DownloadMode
    explicit: DestinationClaim | None


def _prepare(command: MediaDownloadCommand) -> MediaInputs:
    rows, list_source = read_links(command.urls, command.urls_file)
    mode = _MODES.get(command.mode)
    if mode is None:
        raise ValidationError("Unsupported media download mode.")
    if command.yes and not command.overwrite:
        raise ValidationError("--yes requires --overwrite.")
    if command.format_ids and len(rows) != 1:
        raise ValidationError("Explicit format IDs require exactly one media URL.")
    entries = []
    for row in rows:
        try:
            _validate_url(row.url, command.allow_http)
            validate_download_selection(row.url, mode, command.format_ids)
        except ValidationError as error:
            raise ValidationError(f"Link {row.line}: {error}") from None
        entries.append(MediaBatchEntry(row.line, row.url))
    explicit = None
    if command.output is not None:
        if len(entries) != 1 or command.output_directory is not None or command.extension is not None:
            raise ValidationError("--output requires one URL and cannot be combined with --output-dir or --format.")
        output = resolve_output_path(command.output)
        extension = output.suffix.casefold()
        directory = output.parent
        explicit = review_destination(output, overwrite=command.overwrite)
        if list_source is not None and explicit.keys & list_source.file.keys:
            raise ValidationError("A media download cannot replace the URL list itself.")
    elif command.output_directory is not None and command.extension is not None:
        directory = resolve_directory(command.output_directory)
        extension = "." + command.extension.removeprefix(".").casefold()
    else:
        raise ValidationError("Use --output or specify both --output-dir and --format.")
    if extension not in available_extensions(mode):
        raise ValidationError("The output format is unsupported for the selected download mode.")
    return MediaInputs(tuple(entries), list_source, directory, extension, mode, explicit)


def _review(inputs: MediaInputs, media: tuple[RemoteMediaInfo, ...],
            command: MediaDownloadCommand) -> tuple[tuple[DownloadRequest, ...], tuple[DestinationClaim, ...]]:
    entries = tuple(with_media(entry, replace(info, title=_safe_text(info.title, entry.url)), inputs.extension)
                    for entry, info in zip(inputs.entries, media))
    if inputs.explicit is not None:
        entries = (replace(entries[0], filename=inputs.explicit.requested.name),)
    first_review = review_media_batch(entries, inputs.directory, inputs.mode, format_ids=command.format_ids)
    if command.overwrite:
        entries = tuple(replace(row.entry, replacement=row.claim) if row.needs_replace else row.entry
                        for row in first_review)
        reviews = review_media_batch(entries, inputs.directory, inputs.mode, format_ids=command.format_ids)
    else:
        reviews = first_review
    requests, destinations = [], []
    for first, row in zip(first_review, reviews):
        if first.claim != row.claim or (inputs.explicit is not None and row.claim is not None
                                        and row.claim != inputs.explicit):
            raise ValidationError(f"Link {row.entry.line}: Output destination changed during review.")
        if (row.claim is not None and inputs.list_source is not None
                and row.claim.keys & inputs.list_source.file.keys):
            raise ValidationError("A media download cannot replace the URL list itself.")
        if row.needs_replace and not command.overwrite:
            raise ValidationError(f"Link {row.entry.line}: Output already exists; use --overwrite to review replacement.")
        if row.request is None or row.claim is None:
            raise ValidationError(f"Link {row.entry.line}: {_safe_text(row.status, row.entry.url)}")
        requests.append(row.request)
        destinations.append(row.claim)
    return tuple(requests), tuple(destinations)


def _outcome(task: Task, request: DownloadRequest, index: int) -> DownloadOutcome:
    output = str(request.output_path)
    if task.status is TaskStatus.COMPLETED and isinstance(task.result, DownloadResult):
        return DownloadOutcome(index, output, "completed", task.result.output_size, task.result.elapsed_time)
    if task.status is TaskStatus.CANCELLED:
        return DownloadOutcome(index, output, "cancelled")
    return DownloadOutcome(index, output, "failed",
                           error=_safe_text(task.error or "No media download result was produced.", request.url))


def download_media(command: MediaDownloadCommand) -> DownloadReport:
    inputs = _prepare(command)
    # Preserve the headless application across the two exclusive sessions.
    # Metadata extraction finishes and unlocks before an interactive prompt.
    _application = _core_application()
    media = _extract(tuple(entry.url for entry in inputs.entries))
    requests, destinations = _review(inputs, media, command)
    confirm_replacements(destinations, overwrite=command.overwrite, yes=command.yes)
    with console_interrupts() as interrupt:
        with open_console_runtime(interrupt) as runtime:
            resume_store = DirectResumeStore(runtime.root / "direct-downloads")
            for index, (request, destination) in enumerate(zip(requests, destinations), 1):
                interrupt.check()
                destination.verify()
                try:
                    if resume_store.load(destination.requested) is not None:
                        raise ValidationError(f"Link {index}: A retained direct download owns this destination.")
                except ConfigurationError:
                    raise ConfigurationError(f"Link {index}: Unable to check retained download state.") from None
            service = DownloadService(DownloadEngine(runtime.ytdlp_locator(), runtime.locator()), runtime.tasks)
            print(f"Downloading {len(requests)} media file(s)...", file=sys.stderr, flush=True)
            tasks = runtime.run_batch(
                lambda: service.submit_batch(requests, reviewed_destinations=destinations),
                progress=ConsoleProgress(tuple(request.output_path.name for request in requests), sys.stderr),
            )
            return DownloadReport(
                tuple(_outcome(task, request, index) for index, (task, request)
                      in enumerate(zip(tasks, requests), 1)),
                interrupted=interrupt.requested,
            )
