"""Images operations use the same task/resource accounting as other workspaces."""

from xenon.features.images.validation.request import validate_image_request
from xenon.shared.tasks.scheduling import TaskCategory


class ImageService:
    def __init__(self, engine, task_manager):
        self._engine, self._task_manager = engine, task_manager

    def inspect(self, path):
        return self._task_manager.submit(f"Inspect image {path.name}", self._inspect, path,
                                         category=TaskCategory.PROBE, sources=(path,))

    def _inspect(self, context, path):
        return self._engine.inspect(path, is_cancelled=lambda: context.is_cancelled)

    def submit(self, request):
        validate_image_request(request)
        return self._task_manager.submit(f"Export image {request.source.path.name}", self._execute, request,
                                         category=TaskCategory.IMAGE_EXPORT, destination=request.output_path,
                                         sources=(request.source.path,))

    def _execute(self, context, request):
        return self._engine.export(request, is_cancelled=lambda: context.is_cancelled,
                                   on_progress=context.report_progress, on_detail=context.report_detail)
