"""Qt background task workers."""

import logging

from collections.abc import Callable
from threading import Event
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Signal

from xenon.shared.errors import OperationCancelledError
from xenon.shared.tasks.context import TaskContext


logger = logging.getLogger(__name__)


class WorkerSignals(QObject):
    """Signals emitted by a background task worker."""

    progress = Signal(str, float)
    detail = Signal(str, str)
    completed = Signal(str, object)
    failed = Signal(str, str)
    cancelled = Signal(str)
    finished = Signal(str)


class TaskWorker(QRunnable):
    """Executes an operation in a background thread."""

    def __init__(
        self,
        task_id: str,
        function: Callable[..., Any],
        args: tuple,
        kwargs: dict[str, Any],
        cancellation_event: Event,
        before_execute: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()

        self.task_id = task_id
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.cancellation_event = cancellation_event
        self.before_execute = before_execute

        self.signals = WorkerSignals()

    def run(self) -> None:
        context = TaskContext(
            cancellation_event=self.cancellation_event,
            progress_callback=lambda percentage: (
                self.signals.progress.emit(self.task_id, percentage)
            ),
            detail_callback=lambda detail: (
                self.signals.detail.emit(self.task_id, detail)
            ),
        )

        try:
            context.raise_if_cancelled()
            if self.before_execute is not None:
                self.before_execute()
                context.raise_if_cancelled()

            result = self.function(
                context,
                *self.args,
                **self.kwargs,
            )

        except OperationCancelledError:
            self.signals.cancelled.emit(self.task_id)

        except Exception as error:
            logger.exception("Background task failed.")
            self.signals.failed.emit(self.task_id, str(error) or type(error).__name__)

        else:
            self.signals.completed.emit(self.task_id, result)

        finally:
            self.signals.finished.emit(self.task_id)
