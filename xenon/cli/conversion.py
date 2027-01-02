"""Review and execute local conversion batches using the GUI's shared policy."""

from dataclasses import dataclass
from pathlib import Path
import sys

from xenon.application.services.media_probe import MediaProbeService
from xenon.cli.contracts import ConversionCommand, ConversionOutcome, ConversionReport
from xenon.cli.presentation import terminal_text
from xenon.cli.progress import ConsoleProgress
from xenon.cli.runtime import _review_source, console_interrupts, open_console_runtime
from xenon.features.conversion.domain.models import ConversionResult
from xenon.features.conversion.execution.engine import FFmpegEngine
from xenon.features.conversion.execution.service import ConversionService
from xenon.features.conversion.validation.batch import (
    ConversionBatchEntry, ConversionBatchPolicy, build_batch_request, suggest_batch_filename,
)
from xenon.infrastructure.media.ffmpeg.capability_discovery import FFmpegCapabilityDiscovery
from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine
from xenon.shared.errors import OperationCancelledError, OperationError, ValidationError
from xenon.shared.files.validation import validate_absolute_local_path, validate_local_path
from xenon.shared.media.capabilities import FFmpegCapabilities
from xenon.shared.media.compatibility import get_container_compatibility
from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim
from xenon.shared.tasks.models import Task, TaskStatus
from xenon.shared.tasks.scheduling import TaskCategory


@dataclass(frozen=True)
class ReviewedConversion:
    sources: tuple[SourceClaim, ...]
    destinations: tuple[DestinationClaim, ...]
    policy: ConversionBatchPolicy


def _resolve_directory(value: str) -> Path:
    if not value.strip():
        raise ValidationError("An output directory is required.")
    try:
        path = Path(value)
        validate_local_path(path)
        expanded = path.expanduser()
        validate_local_path(expanded)
        resolved = expanded.resolve(strict=True)
        validate_absolute_local_path(resolved)
        if not resolved.is_dir():
            raise ValidationError("The output directory must already exist.")
        return resolved
    except (OSError, RuntimeError, ValueError) as error:
        raise ValidationError(f"Unable to resolve output directory: {value}") from error


def _review_destination(path: Path) -> DestinationClaim:
    validate_absolute_local_path(path)
    claim = DestinationClaim.capture(path)
    validate_absolute_local_path(claim.canonical)
    if claim.file_signature is not None:
        raise ValidationError(f"Output already exists: {claim.canonical}")
    return claim


def review(command: ConversionCommand) -> ReviewedConversion:
    """Reject ambiguous paths and collisions before opening the profile."""
    if not 1 <= len(command.paths) <= MAX_BATCH_SIZE:
        raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} input files.")
    if command.output is not None:
        if len(command.paths) != 1 or command.output_directory is not None or command.extension is not None:
            raise ValidationError("--output requires one input and cannot be used with --output-dir or --format.")
        path = Path(command.output)
        validate_local_path(path)
        try:
            path = path.expanduser()
        except (OSError, RuntimeError, ValueError) as error:
            raise ValidationError("Unable to resolve output filename.") from error
        validate_local_path(path)
        extension = path.suffix.casefold()
        outputs = (_resolve_directory(str(path.parent)) / path.name,)
    elif command.output_directory is not None and command.extension is not None:
        extension = "." + command.extension.removeprefix(".").casefold()
        directory = _resolve_directory(command.output_directory)
        outputs = None
    else:
        raise ValidationError("Use --output or specify both --output-dir and --format.")
    if get_container_compatibility(extension) is None:
        raise ValidationError(f"Unsupported output format: {extension or '(none)'}")

    sources = tuple(_review_source(value) for value in command.paths)
    if outputs is None:
        outputs = tuple(directory / suggest_batch_filename(source.requested, extension) for source in sources)
    destinations = tuple(_review_destination(path) for path in outputs)
    source_keys = {key for source in sources for key in source.file.keys}
    output_keys = set()
    for claim in destinations:
        if claim.keys & source_keys:
            raise ValidationError("An output is also a conversion input.")
        if claim.keys & output_keys:
            raise ValidationError(f"Duplicate output destination: {claim.canonical}. Use explicit filenames.")
        output_keys.update(claim.keys)

    return ReviewedConversion(sources, destinations, ConversionBatchPolicy(
        extension=extension, video=command.video, audio=command.audio, subtitles=command.subtitles,
        preserve_metadata=command.preserve_metadata,
    ))


def _result(task: Task, expected_type: type, phase: str):
    if task.status is TaskStatus.CANCELLED:
        raise OperationCancelledError(f"{phase} cancelled.")
    if task.status is not TaskStatus.COMPLETED or not isinstance(task.result, expected_type):
        raise OperationError(f"{phase}: {task.error or 'No result was produced.'}")
    return task.result


def _outcome(task: Task, source: SourceClaim, destination: DestinationClaim) -> ConversionOutcome:
    common = (str(source.requested), str(destination.canonical))
    if task.status is TaskStatus.COMPLETED and isinstance(task.result, ConversionResult):
        return ConversionOutcome(*common, "completed", task.result.output_size, task.result.elapsed_time)
    if task.status is TaskStatus.CANCELLED:
        return ConversionOutcome(*common, "cancelled")
    return ConversionOutcome(*common, "failed", error=terminal_text(task.error or "No conversion result was produced."))


def convert_media(command: ConversionCommand) -> ConversionReport:
    with console_interrupts() as interrupt:
        reviewed = review(command)
        sources, destinations = reviewed.sources, reviewed.destinations
        with open_console_runtime(interrupt) as runtime:
            locator = runtime.locator()
            probe = MediaProbeService(FFprobeEngine(locator), runtime.tasks)
            print(f"Inspecting {len(sources)} input(s)...", file=sys.stderr, flush=True)
            inspections = runtime.run_batch(lambda: probe.submit_batch(
                tuple(source.requested for source in sources), reviewed_sources=sources,
            ))
            interrupt.check()
            media = tuple(_result(task, MediaInfo, f"Inspection of {terminal_text(source.requested)}")
                          for task, source in zip(inspections, sources))

            discovery = FFmpegCapabilityDiscovery(locator)
            print("Checking FFmpeg capabilities...", file=sys.stderr, flush=True)
            capabilities = _result(runtime.run_task(lambda: runtime.tasks.submit(
                "Discover FFmpeg capabilities",
                lambda context: discovery.discover(is_cancelled=lambda: context.is_cancelled),
                category=TaskCategory.PROBE,
            )), FFmpegCapabilities, "Capability discovery")

            requests = []
            for source, destination, info in zip(sources, destinations, media):
                interrupt.check()
                # Never adopt a changed claim during inspection or review.
                source.verify()
                destination.verify()
                entry = ConversionBatchEntry(source.requested, destination.requested.name, media=info, source=source)
                try:
                    requests.append(build_batch_request(
                        entry, destination.requested, reviewed.policy, capabilities, overwrite=False,
                    ))
                except ValidationError as error:
                    raise ValidationError(f"{source.requested}: {error}") from error

            service = ConversionService(FFmpegEngine(locator), runtime.tasks)
            print(f"Converting {len(requests)} file(s)...", file=sys.stderr, flush=True)
            tasks = runtime.run_batch(lambda: service.submit_batch(
                tuple(requests), reviewed_sources=sources, reviewed_destinations=destinations,
            ), progress=ConsoleProgress(
                tuple(source.requested.name for source in sources), sys.stderr,
            ))
            return ConversionReport(
                tuple(_outcome(task, source, destination) for task, source, destination
                      in zip(tasks, sources, destinations)),
                interrupted=interrupt.requested,
            )
