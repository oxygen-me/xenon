"""Synchronous and asynchronous remote media extraction."""

from collections.abc import Callable

from xenon.features.downloads.domain.remote_media import RemoteMediaInfo
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.batches import MAX_BATCH_SIZE, TaskBatch, TaskSubmission
from xenon.shared.errors import ValidationError
from xenon.features.downloads.validation.request import validate_download_url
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

    def submit_batch(self, urls: tuple[str, ...]) -> TaskBatch:
        """Queue metadata-only inspection, bounded by the extraction lane."""
        if not isinstance(urls, tuple) or not 1 <= len(urls) <= MAX_BATCH_SIZE:
            raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} media URLs.")
        for url in urls:
            validate_download_url(url)
        return self._task_manager.submit_batch("Inspect media links", tuple(
            TaskSubmission("Extract remote media", self._execute, (url,),
                           category=TaskCategory.MEDIA_EXTRACTION)
            for url in urls
        ))

    def _execute(
        self,
        context: TaskContext,
        url: str,
    ) -> RemoteMediaInfo:
        return self.extract(
            url,
            is_cancelled=lambda: context.is_cancelled,
        )