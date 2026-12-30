"""Cancellation and reporting callbacks for background operations."""

from collections.abc import Callable
from threading import Event

from xenon.shared.errors import OperationCancelledError


class TaskContext:
    """Provides an operation with progress and cancellation controls."""

    def __init__(
        self,
        cancellation_event: Event,
        progress_callback: Callable[[float], None],
        detail_callback: Callable[[str], None] | None = None,
    ) -> None:
        self._cancellation_event = cancellation_event
        self._progress_callback = progress_callback
        self._detail_callback = detail_callback

    @property
    def is_cancelled(self) -> bool:
        return self._cancellation_event.is_set()

    def report_progress(self, percentage: float) -> None:
        if not 0.0 <= percentage <= 100.0:
            raise ValueError("Progress must be between 0 and 100.")

        self._progress_callback(percentage)

    def report_detail(self, detail: str) -> None:
        if self._detail_callback is not None:
            self._detail_callback(detail)

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled:
            raise OperationCancelledError("Task was cancelled.")
