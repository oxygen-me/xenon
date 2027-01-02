"""Application service for remote media downloads."""

from collections.abc import Callable

from xenon.features.downloads.domain.models import (
    DownloadRequest,
    DownloadResult,
)
from xenon.shared.tasks.models import Task
from xenon.features.downloads.validation.request import validate_download_request
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.batches import MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.tasks.destinations import DestinationClaim
from xenon.shared.errors import ValidationError
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.tasks.context import TaskContext
from xenon.features.downloads.execution.engine import DownloadEngine


class DownloadService:
    """Coordinates synchronous and background downloads."""

    def __init__(
        self,
        engine: DownloadEngine,
        task_manager: TaskManager,
    ) -> None:
        self._engine = engine
        self._task_manager = task_manager

    def download(
        self,
        request: DownloadRequest,
        *,
        is_cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[float], None] | None = None,
        reviewed_destination: DestinationClaim | None = None,
    ) -> DownloadResult:
        """Download media synchronously."""
        return self._engine.download(
            request,
            is_cancelled=is_cancelled,
            on_progress=on_progress,
            **({"reviewed_destination": reviewed_destination} if reviewed_destination is not None else {}),
        )

    def submit(
        self,
        request: DownloadRequest,
    ) -> Task:
        """Submit a download to the task manager."""
        return self._task_manager.submit(
            f"Download {request.output_path.name}",
            self._execute,
            request,
            category=TaskCategory.MEDIA_DOWNLOAD,
            destination=request.output_path,
        )

    def submit_batch(
        self, requests: tuple[DownloadRequest, ...], *,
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
            if not isinstance(request, DownloadRequest):
                raise ValidationError("Invalid batch request.")
            validate_download_request(request)
            reviewed = reviewed_destinations[index] if reviewed_destinations is not None else None
            submissions.append(TaskSubmission(
                f"Download {request.output_path.name}", self._execute, (request,),
                kwargs={"reviewed_destination": reviewed} if request.overwrite and reviewed is not None else {},
                category=TaskCategory.MEDIA_DOWNLOAD, destination=request.output_path,
                allow_existing=request.overwrite,
                expected_destination=reviewed,
            ))
        return self._task_manager.submit_batch("Download media", tuple(submissions))

    def _execute(
        self,
        context: TaskContext,
        request: DownloadRequest,
        *, reviewed_destination: DestinationClaim | None = None,
    ) -> DownloadResult:
        """Execute a download within a task context."""
        return self.download(
            request,
            is_cancelled=lambda: context.is_cancelled,
            on_progress=context.report_progress,
            **({"reviewed_destination": reviewed_destination} if reviewed_destination is not None else {}),
        )