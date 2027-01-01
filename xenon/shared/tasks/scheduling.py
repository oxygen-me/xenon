"""Resource admission policy for background operations (no Qt dependency)."""

from collections import Counter
from enum import Enum, auto

from xenon.shared.tasks.preferences import SchedulingPreferences, validate_scheduling


class TaskCategory(Enum):
    GENERAL = auto()
    PROBE = auto()
    MEDIA_EXTRACTION = auto()
    DIRECT_DOWNLOAD = auto()
    MEDIA_DOWNLOAD = auto()
    CONVERSION = auto()
    EDITOR_EXPORT = auto()
    IMAGE_EXPORT = auto()


_DOWNLOADS = {TaskCategory.DIRECT_DOWNLOAD, TaskCategory.MEDIA_DOWNLOAD}
_PROCESSING = {
    TaskCategory.MEDIA_DOWNLOAD, TaskCategory.CONVERSION,
    TaskCategory.EDITOR_EXPORT, TaskCategory.IMAGE_EXPORT,
}
# Separate bounded lanes so slow network requests and heavy processing
# cannot occupy every slot needed by local probes or general operations.
_AUXILIARY = {
    TaskCategory.GENERAL: 2,
    TaskCategory.PROBE: 2,
    TaskCategory.MEDIA_EXTRACTION: 2,
}


class TaskAdmission:
    """Track admitted jobs until their workers release their resources."""

    def __init__(self, preferences: SchedulingPreferences, max_threads: int | None = None):
        if max_threads is not None and (type(max_threads) is not int or max_threads < 1):
            raise ValueError("Expected a positive thread limit.")
        self._max_threads = max_threads
        self._active: dict[str, TaskCategory] = {}
        self.set_preferences(preferences)

    def set_preferences(self, preferences: SchedulingPreferences) -> None:
        validate_scheduling(preferences)
        self._preferences = preferences

    @property
    def thread_limit(self) -> int:
        if self._max_threads is not None:
            return self._max_threads
        return (self._preferences.max_concurrent_downloads
                + self._preferences.max_concurrent_processing + sum(_AUXILIARY.values()))

    def can_admit(self, category: TaskCategory) -> bool:
        if not isinstance(category, TaskCategory):
            raise ValueError("Invalid task category.")
        if len(self._active) >= self.thread_limit:
            return False
        counts = Counter(self._active.values())
        preferences = self._preferences
        if category in _DOWNLOADS and sum(counts[c] for c in _DOWNLOADS) >= preferences.max_concurrent_downloads:
            return False
        if category in _PROCESSING and sum(counts[c] for c in _PROCESSING) >= preferences.max_concurrent_processing:
            return False
        limits = {
            **_AUXILIARY,
            TaskCategory.CONVERSION: preferences.max_concurrent_conversions,
            TaskCategory.EDITOR_EXPORT: preferences.max_concurrent_editor_exports,
            TaskCategory.IMAGE_EXPORT: preferences.max_concurrent_image_exports,
        }
        return category not in limits or counts[category] < limits[category]

    def admit(self, task_id: str, category: TaskCategory) -> None:
        if task_id in self._active or not self.can_admit(category):
            raise RuntimeError("Task admission is unavailable.")
        self._active[task_id] = category

    def release(self, task_id: str) -> None:
        self._active.pop(task_id)
