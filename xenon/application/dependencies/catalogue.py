"""Authorize curated managed-tool operations through the application task service."""

from pathlib import Path

from xenon.infrastructure.dependencies.installer import install, managed_snapshot, stage_update
from xenon.shared.dependencies import ManagedDependencyState, ManagedOperation, dependency_spec
from xenon.shared.errors import OperationError


class ManagedDependencyCatalogue:
    def __init__(self, root: Path, task_manager):
        self._root = root
        self._task_manager = task_manager

    def snapshot(self, tool: str) -> ManagedDependencyState:
        return managed_snapshot(self._root, dependency_spec(tool).key)

    def submit(self, tool: str, operation: ManagedOperation):
        spec = dependency_spec(tool)
        if not isinstance(operation, ManagedOperation) or not self.snapshot(tool).allows(spec, operation):
            raise OperationError("Managed installation state changed or the operation is unavailable. Check current tools.")
        action, worker = (
            ("Install", install) if operation is ManagedOperation.INSTALL
            else ("Update / repair", stage_update)
        )
        return self._task_manager.submit(f"{action} {spec.key}", worker, self._root, spec.key)
