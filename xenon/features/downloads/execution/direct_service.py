"""Application task integration for direct file transfers."""

from __future__ import annotations

from math import ceil, isfinite
from pathlib import Path
from typing import TYPE_CHECKING

from xenon.features.downloads.domain.direct import DirectDownloadRequest, DirectTransferProgress
from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
from xenon.features.downloads.execution.direct_resume import RetainedDirectDownload
from xenon.features.downloads.validation.direct import validate_direct_request
from xenon.shared.tasks.context import TaskContext
from xenon.shared.tasks.destinations import DestinationClaim
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.batches import MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.errors import ValidationError

if TYPE_CHECKING:
    from xenon.infrastructure.tasks.qt_manager import TaskManager


def _format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{value:,} B" if unit == "B" else f"{amount:,.2f} {unit}"
        amount /= 1024
    raise AssertionError("Unreachable size unit.")


def describe_transfer(progress: DirectTransferProgress) -> str:
    received = _format_bytes(progress.bytes_received)
    total = progress.total_bytes
    parts = [f"{received} / {_format_bytes(total)}" if total is not None
             else f"{received} received"]
    rate = progress.bytes_per_second
    if rate is not None and isfinite(rate) and rate > 0:
        parts.append(f"{_format_bytes(int(rate))}/s")
        if total is not None and progress.bytes_received < total:
            seconds = ceil((total - progress.bytes_received) / rate)
            hours, remainder = divmod(seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            eta = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
            parts.append(f"{eta} remaining")
    return " · ".join(parts)


class DirectDownloadService:
    """Submit direct transfers to the same task manager as all Xenon work."""

    def __init__(self, engine: DirectDownloadEngine, task_manager: TaskManager) -> None:
        self._engine = engine
        self._task_manager = task_manager

    def submit(self, request: DirectDownloadRequest) -> Task:
        validate_direct_request(request)
        return self._task_manager.submit(
            f"Download {request.output_path.name}", self._execute, request,
            category=TaskCategory.DIRECT_DOWNLOAD,
            destination=request.output_path,
        )

    def submit_batch(
        self, requests: tuple[DirectDownloadRequest, ...], *,
        reviewed_destinations: tuple[DestinationClaim, ...] | None = None,
    ) -> TaskBatch:
        if not isinstance(requests, tuple) or not 1 <= len(requests) <= MAX_BATCH_SIZE:
            raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} batch requests.")
        if reviewed_destinations is not None and (
            not isinstance(reviewed_destinations, tuple)
            or len(reviewed_destinations) != len(requests)
            or any(not isinstance(claim, DestinationClaim) for claim in reviewed_destinations)
        ):
            raise ValidationError("Invalid reviewed destinations.")
        submissions = []
        for index, request in enumerate(requests):
            if not isinstance(request, DirectDownloadRequest):
                raise ValidationError("Invalid batch request.")
            validate_direct_request(request)
            reviewed = reviewed_destinations[index] if reviewed_destinations is not None else None
            submissions.append(TaskSubmission(
                f"Download {request.output_path.name}", self._execute, (request,),
                kwargs={"reviewed_destination": reviewed} if request.overwrite and reviewed is not None else {},
                category=TaskCategory.DIRECT_DOWNLOAD, destination=request.output_path,
                allow_existing=request.overwrite,
                expected_destination=reviewed,
            ))
        return self._task_manager.submit_batch("Download files", tuple(submissions))

    def _execute(self, context: TaskContext, request: DirectDownloadRequest,
                 *, reviewed_destination: DestinationClaim | None = None):
        def report(snapshot: DirectTransferProgress) -> None:
            total = snapshot.total_bytes
            if total is not None:
                # Terminal task completion supplies 100 only after publication.
                percentage = 0.0 if total == 0 else min(99.0, 100.0 * snapshot.bytes_received / total)
                context.report_progress(percentage)
            context.report_detail(describe_transfer(snapshot))

        context.report_detail("Preparing download…")
        return self._engine.download(
            request, is_cancelled=lambda: context.is_cancelled, on_progress=report,
            **({"reviewed_destination": reviewed_destination} if reviewed_destination is not None else {}),
        )

    def retained(self, destination: Path) -> RetainedDirectDownload | None:
        return self._engine.retained(destination)

    def list_retained(self) -> tuple[RetainedDirectDownload, ...]:
        return self._engine.list_retained()

    def discard_retained(self, destination: Path) -> None:
        self._engine.discard_retained(destination)

    def forget_retained(self, destination: Path) -> None:
        self._engine.forget_retained(destination)
