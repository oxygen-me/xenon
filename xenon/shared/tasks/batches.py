"""Immutable submission and batch metadata shared by application entry points."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any
from uuid import uuid4

from xenon.shared.tasks.scheduling import TaskCategory
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim

MAX_BATCH_SIZE = 256


@dataclass(frozen=True)
class TaskSubmission:
    name: str
    function: Callable[..., Any] = field(repr=False)
    args: tuple = field(default=(), repr=False)
    kwargs: Mapping[str, Any] = field(default_factory=dict, repr=False)
    category: TaskCategory = TaskCategory.GENERAL
    destination: Path | None = None
    sources: tuple[Path, ...] = ()
    allow_existing: bool | None = None
    expected_destination: DestinationClaim | None = None
    expected_sources: tuple[SourceClaim, ...] | None = None

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("A task name is required.")
        if not callable(self.function) or not isinstance(self.args, tuple):
            raise ValueError("Invalid task operation.")
        if not isinstance(self.category, TaskCategory):
            raise ValueError("Invalid task category.")
        if not isinstance(self.kwargs, Mapping) or any(not isinstance(key, str) for key in self.kwargs):
            raise ValueError("Invalid task arguments.")
        if self.destination is not None and not isinstance(self.destination, Path):
            raise ValueError("Invalid task destination.")
        if not isinstance(self.sources, tuple) or any(not isinstance(path, Path) for path in self.sources):
            raise ValueError("Invalid task sources.")
        if self.allow_existing is not None and type(self.allow_existing) is not bool:
            raise ValueError("Invalid task overwrite permission.")
        if self.expected_destination is not None and (
            not isinstance(self.expected_destination, DestinationClaim)
            or self.expected_destination.requested != self.destination
        ):
            raise ValueError("Invalid reviewed destination.")
        if self.expected_sources is not None and (
            not isinstance(self.expected_sources, tuple)
            or any(not isinstance(claim, SourceClaim) for claim in self.expected_sources)
            or tuple(claim.requested for claim in self.expected_sources) != self.sources
        ):
            raise ValueError("Invalid reviewed sources.")
        # Snapshot the argument mapping; feature requests themselves are
        # immutable typed records rather than mutable UI state.
        object.__setattr__(self, "kwargs", MappingProxyType(dict(self.kwargs)))


@dataclass(frozen=True)
class TaskBatch:
    name: str
    task_ids: tuple[str, ...]
    id: str = field(default_factory=lambda: str(uuid4()))


@dataclass(frozen=True)
class BatchSummary:
    queued: int
    running: int
    cancelling: int
    completed: int
    failed: int
    cancelled: int

    @property
    def finished(self) -> int:
        return self.completed + self.failed + self.cancelled

    @property
    def total(self) -> int:
        return self.queued + self.running + self.cancelling + self.finished

    @property
    def is_finished(self) -> bool:
        return self.finished == self.total
