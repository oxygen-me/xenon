"""Submit an edit export to the existing background task manager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from xenon.features.editing.domain.models import ExportRequest, EditResult
from xenon.features.editing.execution.engine import EditEngine
from xenon.shared.tasks.context import TaskContext

if TYPE_CHECKING:
    from xenon.infrastructure.tasks.qt_manager import TaskManager
    from xenon.shared.tasks.models import Task
from xenon.shared.tasks.scheduling import TaskCategory


class EditService:
    def __init__(self, engine: EditEngine, task_manager: TaskManager):
        self._engine = engine
        self._task_manager = task_manager

    def submit(self, request: ExportRequest) -> Task:
        return self._task_manager.submit(
            f"Edit {request.source.path.name}", self._execute, request,
            category=TaskCategory.EDITOR_EXPORT,
            destination=request.output_path,
            sources=(request.source.path,),
        )

    def _execute(self, context: TaskContext, request: ExportRequest) -> EditResult:
        return self._engine.export(
            request, is_cancelled=lambda: context.is_cancelled,
            on_progress=context.report_progress, on_detail=context.report_detail,
        )
