"""Background library indexing and reconciliation."""

from __future__ import annotations

import stat
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from xenon.shared.errors import (
    FileOperationError, MediaProbeError, OperationCancelledError, ValidationError, XenonError,
)
from xenon.features.library.domain.categories import (
    AMBIGUOUS_MEDIA_EXTENSIONS, LibraryMediaType, MEDIA_EXTENSIONS, extension_category,
)
from xenon.features.library.domain.models import LibraryEntry, LibraryQuery, LibraryStatistics, entry_from_media
from xenon.features.library.persistence.store import LibraryStore
from xenon.features.library.application.scanning import discover_files, inspect_path
from xenon.shared.tasks.models import Task
from xenon.shared.tasks.context import TaskContext

if TYPE_CHECKING:
    from xenon.infrastructure.tasks.qt_manager import TaskManager
    from xenon.application.services.media_probe import MediaProbeService


@dataclass(frozen=True)
class LibraryIndexResult:
    indexed: int
    skipped: int
    missing: int
    failures: tuple[tuple[Path, str], ...]


class LibraryService:
    def __init__(self, store: LibraryStore, probe: MediaProbeService,
                 task_manager: TaskManager) -> None:
        self._store = store
        self._probe = probe
        self._task_manager = task_manager
        self._lock = Lock()

    def query(self, query: LibraryQuery = LibraryQuery()) -> tuple[LibraryEntry, ...]:
        return self._store.query(query)

    def statistics(self) -> LibraryStatistics:
        return self._store.statistics()

    def remove(self, paths: tuple[Path, ...]) -> int:
        if not self._lock.acquire(blocking=False):
            raise ValidationError("Library indexing is active.")
        try:
            return self._store.remove_many(paths)
        finally:
            self._lock.release()

    def submit_import(self, paths: tuple[Path, ...], *, include_non_media: bool = False) -> Task:
        if not isinstance(paths, tuple) or not paths or any(
            not isinstance(path, Path) for path in paths
        ):
            raise ValidationError('Expected a nonempty tuple of paths.')
        if type(include_non_media) is not bool:
            raise ValidationError('Invalid folder import preference.')
        return self._task_manager.submit(
            'Import files', self._import, paths, include_non_media=include_non_media
        )

    def submit_refresh(self) -> Task:
        return self._task_manager.submit('Refresh library', self._refresh)

    def _import(self, context: TaskContext, paths: tuple[Path, ...], *,
                include_non_media: bool = False):
        return self._run(context, paths, include_non_media=include_non_media)

    def _refresh(self, context: TaskContext):
        return self._run(context, None)

    def _run(self, context: TaskContext, paths, *, include_non_media=False):
        while not self._lock.acquire(timeout=0.1):
            context.raise_if_cancelled()
        try:
            context.raise_if_cancelled()
            failures = []
            indexed = skipped = missing = 0
            refresh = paths is None
            explicit_paths = set(paths or ())
            if refresh:
                candidates = [entry.path for entry in self._store.load()]
            else:
                candidates = list(discover_files(
                    paths, check_cancelled=context.raise_if_cancelled,
                    on_error=lambda path, error: failures.append((path, error)),
                    include_non_media=include_non_media,
                ))
            for number, path in enumerate(candidates, 1):
                context.raise_if_cancelled()
                old = self._store.get(path)
                try:
                    before = inspect_path(path)
                except FileNotFoundError as error:
                    if refresh and old is not None:
                        self._store.save(replace(old, missing=True))
                        missing += 1
                    else:
                        failures.append((path, str(error)))
                except (OSError, ValidationError) as error:
                    failures.append((path, str(error)))
                else:
                    try:
                        if not stat.S_ISREG(before.st_mode):
                            raise ValidationError('Expected a regular file.')
                        signature = (before.st_size, before.st_mtime_ns)
                        if old is not None and signature == (old.size, old.modified_ns):
                            if old.missing:
                                self._store.save(replace(old, missing=False))
                            skipped += 1
                        else:
                            suffix = path.suffix.casefold()
                            known_media = suffix in MEDIA_EXTENSIONS
                            allow_ambiguous = (
                                suffix in AMBIGUOUS_MEDIA_EXTENSIONS
                                and (
                                    path in explicit_paths or include_non_media
                                    or (old is not None and not old.has_media_metadata)
                                )
                            )
                            previously_probed = old is not None and old.has_media_metadata
                            # Preserve explicit import of media under unfamiliar
                            # extensions. Unknown files found in an opted-in
                            # folder need only filesystem metadata.
                            try_unknown = (
                                extension_category(path) is LibraryMediaType.UNKNOWN
                                and (path in explicit_paths or previously_probed)
                            )
                            info = None
                            if known_media or try_unknown:
                                try:
                                    info = self._probe.probe(
                                        path, is_cancelled=lambda: context.is_cancelled
                                    )
                                except MediaProbeError:
                                    if previously_probed or (known_media and not allow_ambiguous):
                                        raise
                                    # A new, unfamiliar explicit file can still
                                    # be indexed without media information.
                            context.raise_if_cancelled()
                            after = inspect_path(path)
                            if not stat.S_ISREG(after.st_mode) or signature != (after.st_size, after.st_mtime_ns):
                                raise ValidationError('File changed during inspection.')
                            if info is None:
                                entry = LibraryEntry(path, signature[0], signature[1])
                            else:
                                entry = entry_from_media(
                                    path, info, size=signature[0], modified_ns=signature[1]
                                )
                            self._store.save(entry)
                            indexed += 1
                    except (OperationCancelledError, FileOperationError):
                        raise
                    except (OSError, XenonError) as error:
                        failures.append((path, str(error)))
                context.report_progress(number / len(candidates) * 100)
            context.raise_if_cancelled()
            return LibraryIndexResult(indexed, skipped, missing, tuple(failures))
        finally:
            self._lock.release()
