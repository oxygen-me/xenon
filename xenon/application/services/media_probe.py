"""Synchronous and asynchronous media inspection services."""

from collections.abc import Callable
from pathlib import Path

from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory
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

    def _execute(
        self,
        context: TaskContext,
        path: Path,
    ) -> MediaInfo:
        return self.probe(
            path,
            is_cancelled=lambda: context.is_cancelled,
        )