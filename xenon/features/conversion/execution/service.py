"""Application service for media conversion."""

from collections.abc import Callable

from xenon.features.conversion.domain.models import (
    ConversionRequest,
    ConversionResult,
)
from xenon.shared.tasks.models import Task
from xenon.features.conversion.validation.request import validate_conversion_request
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.batches import MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim
from xenon.shared.errors import ValidationError
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.tasks.context import TaskContext
from xenon.features.conversion.execution.engine import FFmpegEngine


class ConversionService:
    """Coordinates synchronous and background conversions."""

    def __init__(
        self,
        engine: FFmpegEngine,
        task_manager: TaskManager,
    ) -> None:
        self._engine = engine
        self._task_manager = task_manager

    def convert(
        self,
        request: ConversionRequest,
        *,
        is_cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[float], None] | None = None,
        reviewed_destination: DestinationClaim | None = None,
    ) -> ConversionResult:
        """Convert media synchronously."""

        return self._engine.convert(
            request,
            is_cancelled=is_cancelled,
            on_progress=on_progress,
            **({"reviewed_destination": reviewed_destination} if reviewed_destination is not None else {}),
        )

    def submit(
        self,
        request: ConversionRequest,
    ) -> Task:
        """Submit a conversion to the task manager."""

        return self._task_manager.submit(
            f"Convert {request.input_path.name}",
            self._execute,
            request,
            category=TaskCategory.CONVERSION,
            destination=request.output_path,
            sources=(request.input_path,),
        )

    def submit_batch(
        self, requests: tuple[ConversionRequest, ...], *,
        reviewed_destinations: tuple[DestinationClaim, ...] | None = None,
        reviewed_sources: tuple[SourceClaim, ...] | None = None,
    ) -> TaskBatch:
        if not isinstance(requests, tuple) or not 1 <= len(requests) <= MAX_BATCH_SIZE:
            raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} batch requests.")
        for claims, expected_type in ((reviewed_destinations, DestinationClaim), (reviewed_sources, SourceClaim)):
            if claims is not None and (
                not isinstance(claims, tuple) or len(claims) != len(requests)
                or any(not isinstance(claim, expected_type) for claim in claims)
            ):
                raise ValidationError("Invalid reviewed file claims.")
        submissions = []
        for index, request in enumerate(requests):
            if not isinstance(request, ConversionRequest):
                raise ValidationError("Invalid batch request.")
            validate_conversion_request(request)
            reviewed = reviewed_destinations[index] if reviewed_destinations is not None else None
            submissions.append(TaskSubmission(
                f"Convert {request.input_path.name}", self._execute, (request,),
                kwargs={"reviewed_destination": reviewed} if request.overwrite and reviewed is not None else {},
                category=TaskCategory.CONVERSION, destination=request.output_path,
                sources=(request.input_path,), allow_existing=request.overwrite,
                expected_destination=reviewed,
                expected_sources=(reviewed_sources[index],) if reviewed_sources is not None else None,
            ))
        return self._task_manager.submit_batch("Convert files", tuple(submissions))

    def _execute(
        self,
        context: TaskContext,
        request: ConversionRequest,
        *, reviewed_destination: DestinationClaim | None = None,
    ) -> ConversionResult:
        return self.convert(
            request,
            is_cancelled=lambda: context.is_cancelled,
            on_progress=context.report_progress,
            **({"reviewed_destination": reviewed_destination} if reviewed_destination is not None else {}),
        )