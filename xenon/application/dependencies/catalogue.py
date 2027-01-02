"""Authorize curated managed-tool operations through the application task service."""

from pathlib import Path

from xenon.infrastructure.dependencies.installer import (
    install, managed_snapshot, stage_update, stage_remove, stage_rollback,
)
from xenon.shared.dependencies import ArchivedDependency, ManagedDependencyState, ManagedOperation, dependency_spec
from xenon.shared.errors import OperationError


class ManagedDependencyCatalogue:
    def __init__(self, root: Path, task_manager):
        self._root = root
        self._task_manager = task_manager

    def snapshot(self, tool: str) -> ManagedDependencyState:
        return managed_snapshot(self._root, dependency_spec(tool).key)

    def submit(self, tool: str, operation: ManagedOperation, *, archive: ArchivedDependency | None = None):
        spec = dependency_spec(tool)
        state = self.snapshot(tool)
        if not isinstance(operation, ManagedOperation) or not state.allows(spec, operation):
            raise OperationError("Managed installation state changed or the operation is unavailable. Check current tools.")
        if operation is ManagedOperation.ROLLBACK:
            if not isinstance(archive, ArchivedDependency) or archive not in state.archives:
                raise OperationError("The selected recovery copy is no longer available. Check current tools.")
            return self._task_manager.submit(
                f"Restore {spec.key}", stage_rollback, self._root, spec.key, archive,
            )
        if archive is not None:
            raise OperationError("A recovery copy may only be selected for rollback.")
        action, worker = {
            ManagedOperation.INSTALL: ("Install", install),
            ManagedOperation.UPDATE_REPAIR: ("Update / repair", stage_update),
            ManagedOperation.REMOVE: ("Remove", stage_remove),
        }[operation]
        return self._task_manager.submit(f"{action} {spec.key}", worker, self._root, spec.key)
