"""Synchronous and asynchronous remote media extraction."""

from collections.abc import Callable

from xenon.features.downloads.domain.remote_media import RemoteMediaInfo
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.tasks.context import TaskContext
from xenon.features.downloads.adapters.ytdlp.engine import YtDlpEngine


class RemoteExtractionService:
    """Provides application-level remote media extraction."""

    def __init__(
        self,
        engine: YtDlpEngine,
        task_manager: TaskManager,
    ) -> None:
        self._engine = engine
        self._task_manager = task_manager

    def extract(
        self,
        url: str,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> RemoteMediaInfo:
        """Extract remote media information synchronously."""

        return self._engine.extract(
            url,
            is_cancelled=is_cancelled,
        )

    def submit(self, url: str) -> Task:
        """Submit a background remote extraction task."""

        return self._task_manager.submit(
            "Extract remote media",
            self._execute,
            url,
            category=TaskCategory.MEDIA_EXTRACTION,
        )

    def _execute(
        self,
        context: TaskContext,
        url: str,
    ) -> RemoteMediaInfo:
        return self.extract(
            url,
            is_cancelled=lambda: context.is_cancelled,
        )