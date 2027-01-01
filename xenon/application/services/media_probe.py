"""Synchronous and asynchronous media inspection services."""

from collections.abc import Callable
from pathlib import Path

from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.batches import MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.tasks.destinations import SourceClaim
from xenon.shared.errors import ValidationError
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.tasks.context import TaskContext
from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine


class MediaProbeService:
    """Provides application-level media inspection operations."""

    def __init__(
        self,
        engine: FFprobeEngine,
        task_manager: TaskManager,
    ) -> None:
        self._engine = engine
        self._task_manager = task_manager

    def probe(
        self,
        path: Path,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> MediaInfo:
        """Inspect a media file synchronously."""

        return self._engine.probe(
            path,
            is_cancelled=is_cancelled,
        )

    def submit(self, path: Path) -> Task:
        """Submit a background media inspection task."""

        return self._task_manager.submit(
            f"Inspect {path.name}",
            self._execute,
            path,
            category=TaskCategory.PROBE,
        )

    def submit_batch(
        self, paths: tuple[Path, ...], *, reviewed_sources: tuple[SourceClaim, ...] | None = None,
    ) -> TaskBatch:
        """Queue bounded, shared-read inspection work for a reviewed input list."""
        if not isinstance(paths, tuple) or not 1 <= len(paths) <= MAX_BATCH_SIZE:
            raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} media paths.")
        if any(not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts for path in paths):
            raise ValidationError("Expected absolute local media paths.")
        if reviewed_sources is not None and (
            not isinstance(reviewed_sources, tuple) or len(reviewed_sources) != len(paths)
            or any(not isinstance(claim, SourceClaim) for claim in reviewed_sources)
        ):
            raise ValidationError("Invalid reviewed sources.")
        return self._task_manager.submit_batch("Inspect conversion inputs", tuple(
            TaskSubmission(
                f"Inspect {path.name}", self._execute, (path,), category=TaskCategory.PROBE,
                sources=(path,),
                expected_sources=(reviewed_sources[index],) if reviewed_sources is not None else None,
            )
            for index, path in enumerate(paths)
        ))

    def _execute(
        self,
        context: TaskContext,
        path: Path,
    ) -> MediaInfo:
        return self.probe(
            path,
            is_cancelled=lambda: context.is_cancelled,
        )