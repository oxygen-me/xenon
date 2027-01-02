"""Review and run authorized direct downloads with shared recovery and scheduling."""

from dataclasses import dataclass, replace
import re
import sys

from xenon.cli.consent import confirm_replacements
from xenon.cli.contracts import DownloadCommand, DownloadOutcome, DownloadReport
from xenon.cli.paths import resolve_directory, resolve_output_path
from xenon.cli.presentation import terminal_text
from xenon.cli.progress import ConsoleProgress
from xenon.cli.runtime import _review_source, console_interrupts, open_console_runtime
from xenon.features.downloads.adapters.http.transport import DirectHttpTransport, resource_key
from xenon.features.downloads.domain.direct import DirectDownloadRequest, DirectDownloadResult
from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.validation.direct import suggest_direct_filename, validate_direct_url
from xenon.features.downloads.validation.direct_batch import DirectBatchEntry, parse_batch_links, review_batch
from xenon.shared.errors import ConfigurationError, ValidationError, XenonError
from xenon.shared.events.types import TaskDetailChanged
from xenon.shared.files.validation import validate_absolute_local_path
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim
from xenon.shared.tasks.models import Task, TaskStatus


_MAX_LIST_CHARACTERS = 256_000
_MAX_LIST_BYTES = _MAX_LIST_CHARACTERS * 4 + 3
_URL_PATTERN = re.compile(r"""(?i)https?://[^\s<>'"]+""")


@dataclass(frozen=True)
class ReviewedDownload:
    requests: tuple[DirectDownloadRequest, ...]
    destinations: tuple[DestinationClaim, ...]


def _entries(command: DownloadCommand) -> tuple[tuple[DirectBatchEntry, ...], SourceClaim | None]:
    if command.urls_file is not None:
        if command.urls:
            raise ValidationError("Use URL arguments or --urls-file, not both.")
        try:
            claim = _review_source(command.urls_file)
            with claim.requested.open("rb") as stream:
                raw = stream.read(_MAX_LIST_BYTES + 1)
            claim.verify()
            if len(raw) > _MAX_LIST_BYTES:
                raise ValidationError("The link list is too large.")
            return parse_batch_links(raw.decode("utf-8-sig")), claim
        except (OSError, UnicodeError) as error:
            raise ValidationError("Unable to read the URL list as UTF-8 text.") from error

    if not 1 <= len(command.urls) <= MAX_BATCH_SIZE:
        raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} URLs.")
    if sum(len(url) for url in command.urls) > _MAX_LIST_CHARACTERS:
        raise ValidationError("The link list is too large.")
    entries = []
    for index, url in enumerate(command.urls, 1):
        try:
            validate_direct_url(url)
            filename = suggest_direct_filename(url)
        except ValidationError as error:
            raise ValidationError(f"Link {index}: {error}") from None
        entries.append(DirectBatchEntry(index, url, filename))
    return tuple(entries), None


def review(command: DownloadCommand) -> ReviewedDownload:
    entries, list_source = _entries(command)
    if command.output is not None:
        if len(entries) != 1 or command.output_directory is not None:
            raise ValidationError("--output requires exactly one URL.")
        output = resolve_output_path(command.output)
        directory = output.parent
        entries = (replace(entries[0], filename=output.name),)
    elif command.output_directory is not None:
        directory = resolve_directory(command.output_directory)
    else:
        raise ValidationError("Specify --output or --output-dir.")
    if command.resume and (command.output is None or len(entries) != 1):
        raise ValidationError("--resume requires one URL and an explicit --output filename.")

    entries = tuple(replace(entry, allow_http=command.allow_http) for entry in entries)
    first_review = review_batch(entries, directory)
    # Bind provisional replacement permission to the first set of snapshots.
    # Shared review rejects changed claims, duplicate outputs and invalid rows.
    if command.overwrite:
        entries = tuple(replace(row.entry, replacement=row.claim) if row.needs_replace else row.entry
                        for row in first_review)
        reviews = review_batch(entries, directory)
    else:
        reviews = first_review
    requests, destinations = [], []
    for first, row in zip(first_review, reviews):
        if first.claim != row.claim:
            raise ValidationError(f"Link {row.entry.line}: Output destination changed during review.")
        if row.claim is not None and list_source is not None and row.claim.keys & list_source.file.keys:
            raise ValidationError("A download destination cannot replace the URL list itself.")
        if row.needs_replace and not command.overwrite:
            raise ValidationError(f"Link {row.entry.line}: Output already exists; use --overwrite to review replacement.")
        if row.request is None or row.claim is None:
            if row.status == "Allow HTTP to continue.":
                raise ValidationError(f"Link {row.entry.line}: Unencrypted HTTP requires --allow-http.")
            raise ValidationError(f"Link {row.entry.line}: {row.status}")
        # Reject all Xenon-owned incomplete staging folders, not just the
        # direct download staging folders handled by the shared review.
        validate_absolute_local_path(row.claim.requested)
        validate_absolute_local_path(row.claim.canonical)
        requests.append(replace(row.request, resume=command.resume))
        destinations.append(row.claim)
    return ReviewedDownload(tuple(requests), tuple(destinations))


def _safe_error(error: str) -> str:
    # Shared transport diagnostics omit URLs. Defense in depth for unexpected
    # worker messages, which should not expose signed query strings.
    return terminal_text(_URL_PATTERN.sub("[URL redacted]", error))


def _outcome(task: Task, request: DirectDownloadRequest, service: DirectDownloadService,
             index: int) -> DownloadOutcome:
    output = str(request.output_path)
    if task.status is TaskStatus.COMPLETED and isinstance(task.result, DirectDownloadResult):
        return DownloadOutcome(index, output, "completed", task.result.output_size, task.result.elapsed_time)
    try:
        retained = service.retained(request.output_path) is not None
    except (XenonError, OSError, ValueError):
        # The recovery registry may itself be inaccessible; don't hide
        # other completed results or assert that a partial is recoverable.
        retained = None
    if task.status is TaskStatus.CANCELLED:
        return DownloadOutcome(index, output, "cancelled", retained=retained)
    return DownloadOutcome(index, output, "failed",
                           error=_safe_error(task.error or "No download result was produced."),
                           retained=retained)


def download_files(command: DownloadCommand) -> DownloadReport:
    reviewed = review(command)
    requests, destinations = reviewed.requests, reviewed.destinations
    confirm_replacements(destinations, overwrite=command.overwrite, yes=command.yes)
    with console_interrupts() as interrupt:
        with open_console_runtime(interrupt) as runtime:
            service = DirectDownloadService(
                DirectDownloadEngine(DirectHttpTransport(), DirectResumeStore(runtime.root / "direct-downloads")),
                runtime.tasks,
            )
            for index, (request, destination) in enumerate(zip(requests, destinations), 1):
                interrupt.check()
                destination.verify()
                try:
                    retained = service.retained(request.output_path)
                except ConfigurationError:
                    raise ConfigurationError(f"Link {index}: Unable to check retained download state.") from None
                if request.resume:
                    if retained is None:
                        raise ValidationError(f"Link {index}: No retained download for this destination.")
                    if retained.request_key != resource_key(request.url):
                        raise ValidationError(f"Link {index}: URL does not match the retained download.")
                elif retained is not None:
                    raise ValidationError(f"Link {index}: Retained partial exists. Use --resume with the original URL and output, or choose another destination.")

            print(f"Downloading {len(requests)} file(s)...", file=sys.stderr, flush=True)
            details = {}
            subscription = runtime.bus.subscribe(
                TaskDetailChanged, lambda event: details.__setitem__(event.task_id, event.detail),
            )
            try:
                tasks = runtime.run_batch(lambda: service.submit_batch(
                    requests, reviewed_destinations=destinations,
                ), progress=ConsoleProgress(
                    tuple(request.output_path.name for request in requests), sys.stderr,
                    detail=lambda task: _safe_error(details[task.id]) if task.id in details else None,
                ))
            finally:
                subscription.cancel()
            return DownloadReport(
                tuple(_outcome(task, request, service, index) for index, (task, request)
                      in enumerate(zip(tasks, requests), 1)),
                interrupted=interrupt.requested,
            )
