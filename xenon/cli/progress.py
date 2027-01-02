"""Rate-limited console snapshots of already-reported scheduler progress."""

from collections.abc import Callable
from time import monotonic
from typing import TextIO

from xenon.cli.presentation import terminal_text
from xenon.shared.tasks.models import Task, TaskStatus


class ConsoleProgress:
    """Show activity without writing to stdout or fabricating percentages."""

    def __init__(
        self, labels: tuple[str, ...], stream: TextIO, *,
        clock: Callable[[], float] = monotonic, interval: float = 2.0,
        detail: Callable[[Task], str | None] | None = None,
    ) -> None:
        self._labels = tuple(terminal_text(label) for label in labels)
        self._stream = stream
        self._clock = clock
        self._interval = interval
        self._detail = detail
        self._started = clock()
        self._last_report: float | None = None
        self._disabled = False

    def __call__(self, tasks: tuple[Task, ...]) -> None:
        if self._disabled:
            return
        now = self._clock()
        finished = sum(task.is_finished for task in tasks)
        if finished == len(tasks):
            # The command emits its final report as soon as all workers release.
            return
        if self._last_report is not None and now - self._last_report < self._interval:
            return
        self._last_report = now

        elapsed = max(0, int(now - self._started))
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        parts = []
        for label, task in zip(self._labels, tasks):
            if task.status is TaskStatus.RUNNING:
                detail = self._detail(task) if self._detail is not None else None
                if task.progress is None:
                    progress = terminal_text(detail) if detail else "waiting for progress"
                else:
                    progress = f"{task.progress:.1f}%"
                    if detail:
                        progress += " · " + terminal_text(detail)
                parts.append(f"{label}: {progress}")
            elif task.status is TaskStatus.CANCELLING:
                parts.append(f"{label}: cancelling")

        queued = sum(task.status is TaskStatus.QUEUED for task in tasks)
        line = f"[{hours:02d}:{minutes:02d}:{seconds:02d}] {finished}/{len(tasks)} finished, {queued} queued"
        if parts:
            line += " | " + " | ".join(parts)
        try:
            print(line, file=self._stream, flush=True)
        except (OSError, ValueError):
            # Loss of diagnostic output must not interrupt task cleanup.
            self._disabled = True
