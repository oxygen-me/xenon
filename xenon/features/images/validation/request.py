"""Still export validation without loading a codec or touching the destination."""

from xenon.features.images.domain.models import (
    ImageAdjustments, ImageExportRequest, ImageSource, adjusted_size,
)
from xenon.shared.errors import ValidationError
from xenon.shared.files.destination import validate_media_destination
from xenon.shared.files.identity import verify_source_identity


def validate_image_request(request: ImageExportRequest):
    if not isinstance(request, ImageExportRequest) or not isinstance(request.source, ImageSource):
        raise ValidationError("Invalid image export request.")
    if not isinstance(request.adjustments, ImageAdjustments):
        raise ValidationError("Invalid image adjustments.")
    adjusted_size(request.source.size, request.adjustments.spatial)
    if request.output_format is None:
        raise ValidationError("Choose PNG, JPEG, WebP or BMP.")
    if type(request.quality) is not int or not 1 <= request.quality <= 100:
        raise ValidationError("Image quality must be between 1 and 100.")
    background = request.background
    if background is not None and (not isinstance(background, tuple) or len(background) != 3
                                   or any(type(value) is not int or not 0 <= value <= 255 for value in background)):
        raise ValidationError("The background must be an explicit RGB color.")
    if request.output_format.preserves_alpha and background is not None:
        raise ValidationError("Alpha-preserving formats do not use a background.")
    if request.source.has_alpha and not request.output_format.preserves_alpha and background is None:
        raise ValidationError("Choose a background color before exporting to an opaque format.")
    expected = request.expected_destination_identity
    if type(request.overwrite) is not bool or request.overwrite != (expected is not None):
        raise ValidationError("Replacing an image requires explicit destination confirmation.")
    if expected is not None and (not isinstance(expected, tuple) or len(expected) != 5
                                 or any(type(value) is not int for value in expected)):
        raise ValidationError("Invalid image replacement confirmation.")
    verify_source_identity(request.source.identity)
    validate_media_destination(request.source.path, request.output_path,
                               overwrite=request.overwrite, expected_identity=expected)
