"""Reinspect, render, encode and verify a still before its final publication."""

from time import monotonic

from PySide6.QtGui import QImage

from xenon.features.images.domain.models import ImageExportResult, ImageSize, adjusted_size
from xenon.features.images.execution.codec import (
    available_write_formats, decode_staged, load_image, write_image,
)
from xenon.features.images.execution.render import flatten_image, render_image, verify_alpha
from xenon.features.images.validation.request import validate_image_request
from xenon.shared.errors import FileOperationError, OperationCancelledError, ValidationError
from xenon.shared.files.identity import capture_source_identity
from xenon.shared.files.media_output import StagedMediaOutput


class ImageEngine:
    def inspect(self, path, *, is_cancelled=None):
        check = self._check(is_cancelled)
        check()
        return load_image(capture_source_identity(path), check)

    @staticmethod
    def _check(is_cancelled):
        def check():
            if is_cancelled is not None and is_cancelled():
                raise OperationCancelledError("Image editing was cancelled.")
        return check

    def export(self, request, *, is_cancelled=None, on_progress=None, on_detail=None):
        started = monotonic()
        check = self._check(is_cancelled)
        def report(value):
            if on_progress is not None:
                on_progress(value)
        def detail(value):
            if on_detail is not None:
                on_detail(value)

        check()
        validate_image_request(request)
        detail("Preparing image export…")
        with StagedMediaOutput(request, validate_image_request) as transaction:
            if request.output_format not in available_write_formats():
                raise ValidationError("The selected image encoder is unavailable.")
            loaded = load_image(request.source.identity, check)
            if loaded.source != request.source:
                raise ValidationError("Image inspection changed. Reopen the source.")
            report(10)
            detail("Applying image adjustments…")
            image = render_image(loaded, request.adjustments, check,
                                 progress=lambda value: report(10 + value * 65))
            del loaded
            if not request.output_format.preserves_alpha:
                if request.background is not None:
                    image = flatten_image(image, request.background)
                else:
                    image = image.convertToFormat(QImage.Format.Format_RGB32)
                if image.isNull():
                    raise FileOperationError("Unable to prepare the opaque image.")
            elif not request.source.has_alpha:
                image = image.convertToFormat(QImage.Format.Format_RGB32)
                if image.isNull():
                    raise FileOperationError("Unable to prepare image pixels.")
            check()
            transaction.check_ready()
            detail("Encoding image…")
            write_image(transaction.path, image, request.output_format, request.quality)
            check()
            report(85)
            detail("Verifying image…")
            staged = transaction.capture_output()
            decoded = decode_staged(transaction.path, staged, request.output_format, check)
            size = ImageSize(decoded.width(), decoded.height())
            if size != adjusted_size(request.source.size, request.adjustments.spatial):
                raise FileOperationError("The exported dimensions do not match the image edit.")
            if request.output_format.preserves_alpha and request.source.has_alpha:
                verify_alpha(image, decoded, check)
            elif decoded.hasAlphaChannel() and not request.output_format.preserves_alpha:
                raise FileOperationError("The opaque output contains an unexpected alpha channel.")
            report(95)
            check()
            transaction.commit(staged, is_cancelled=is_cancelled)
            return ImageExportResult(request.source, request.output_path, request.output_format,
                                     size, staged[2], request.adjustments, monotonic() - started)
