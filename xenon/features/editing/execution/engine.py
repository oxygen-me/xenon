"""Perform source-relative trim exports using the shared FFmpeg infrastructure."""

from __future__ import annotations

from collections.abc import Callable
from time import monotonic
from typing import TYPE_CHECKING

from xenon.features.editing.domain.models import EditExportMode, EditRequest, EditResult
from xenon.features.editing.execution.command import build_trim_command
from xenon.features.editing.execution.transaction import EditOutputTransaction
from xenon.features.editing.execution.verification import verify_trim_output
from xenon.features.editing.validation.export import resolve_edit_plan
from xenon.features.editing.validation.source import build_edit_source
from xenon.infrastructure.media.ffmpeg.progress import FFmpegProgress
from xenon.shared.errors import FFmpegNotFoundError, OperationCancelledError, ValidationError

if TYPE_CHECKING:
    from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegLocator
    from xenon.infrastructure.media.ffmpeg.capability_discovery import FFmpegCapabilityDiscovery
    from xenon.infrastructure.media.ffmpeg.process import FFmpegProcessRunner
    from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine


class EditEngine:
    """Validate, stage, execute, verify and publish a single export."""

    def __init__(
        self, locator: FFmpegLocator, *,
        discovery: FFmpegCapabilityDiscovery | None = None,
        probe_engine: FFprobeEngine | None = None,
        process_runner: FFmpegProcessRunner | None = None,
    ):
        # Tests can inject the process boundary; production always uses the
        # existing managed subprocess implementations.
        if discovery is None:
            from xenon.infrastructure.media.ffmpeg.capability_discovery import FFmpegCapabilityDiscovery
            discovery = FFmpegCapabilityDiscovery(locator)
        if probe_engine is None:
            from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine
            probe_engine = FFprobeEngine(locator)
        if process_runner is None:
            from xenon.infrastructure.media.ffmpeg.process import FFmpegProcessRunner
            process_runner = FFmpegProcessRunner()
        self._locator = locator
        self._discovery = discovery
        self._probe = probe_engine
        self._runner = process_runner

    def export(
        self, request: EditRequest, *,
        is_cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[float], None] | None = None,
        on_detail: Callable[[str], None] | None = None,
    ) -> EditResult:
        started = monotonic()

        def check_cancelled():
            if is_cancelled is not None and is_cancelled():
                raise OperationCancelledError("Editing was cancelled.")

        def detail(message):
            if on_detail is not None:
                on_detail(message)

        def report(progress: FFmpegProgress):
            percentage = progress.percentage(request.trim.duration_ms / 1000)
            if percentage is not None and on_progress is not None:
                on_progress(min(95.0, percentage))

        check_cancelled()
        detail("Preparing export...")
        # Snapshot the destination before the relatively slow tool discovery.
        with EditOutputTransaction(request) as transaction:
            installation = self._locator.locate()
            check_cancelled()
            if installation is None:
                raise FFmpegNotFoundError("FFmpeg and FFprobe are required to export edits.")
            source = self._probe.probe_executable(
                installation.ffprobe_path, request.source.path, is_cancelled=is_cancelled,
            )
            if build_edit_source(request.source.identity, source) != request.source:
                raise ValidationError("The source inspection changed. Reopen it before exporting.")
            discover = (self._discovery.discover_muxers_executable
                        if request.mode is EditExportMode.STREAM_COPY
                        else self._discovery.discover_executable)
            capabilities = discover(installation.ffmpeg_path, is_cancelled=is_cancelled)
            plan = resolve_edit_plan(request, capabilities)
            transaction.check_ready()
            check_cancelled()
            detail("Copying selected range..." if plan.is_approximate else "Encoding selected range...")
            self._runner.run(
                build_trim_command(installation.ffmpeg_path, plan, transaction.path),
                is_cancelled=is_cancelled, on_progress=report,
            )
            check_cancelled()
            detail("Verifying export...")
            staged = transaction.capture_output()
            output = self._probe.probe_executable(
                installation.ffprobe_path, transaction.path, is_cancelled=is_cancelled,
            )
            duration_ms = verify_trim_output(plan, source, output)
            check_cancelled()
            transaction.commit(staged, is_cancelled=is_cancelled)
            return EditResult(
                request.source.path, request.output_path, staged[2], monotonic() - started,
                request.mode, request.trim, duration_ms,
            )
