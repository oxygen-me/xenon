"""Shared oriented image processing for both export and a bounded preview."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform

from xenon.features.images.domain.color import ColorProcessor
from xenon.features.images.domain.models import ImageAdjustments, ImageSize, adjusted_size
from xenon.features.images.execution.codec import srgb_space
from xenon.shared.errors import FileOperationError, ValidationError

_BLOCK_BYTES = 65536 * 4


def _size(image):
    if image.isNull():
        raise FileOperationError("Unable to allocate image pixels.")
    return ImageSize(image.width(), image.height())


def rgba_view(image, *, writable=False):
    """A straight RGBA8888 pixel buffer, including no row padding."""
    if image.format() != QImage.Format.Format_RGBA8888 or image.bytesPerLine() != image.width() * 4:
        raise FileOperationError("Unexpected image pixel layout.")
    view = memoryview(image.bits() if writable else image.constBits())
    if len(view) != image.width() * image.height() * 4:
        raise FileOperationError("Unexpected image pixel buffer length.")
    return view.cast("B")


def _preview_size(size, limit):
    if limit is None:
        return size
    if type(limit) is not int or not 1 <= limit <= 1024:
        raise ValidationError("Preview edge must be between 1 and 1024 pixels.")
    factor = min(1.0, limit / max(size.width, size.height))
    return ImageSize(max(1, round(size.width * factor)), max(1, round(size.height * factor)))


def render_image(loaded, adjustments: ImageAdjustments, check, *, preview_edge=None, progress=None) -> QImage:
    """Full-resolution spatial edit (or bounded preview), then sRGB adjustment.

    The source and any text/EXIF are never modified or copied into the
    final pixel buffer. For a preview, downsample before color processing.
    """
    if not isinstance(adjustments, ImageAdjustments):
        raise ValidationError("Invalid image adjustments.")
    spatial = adjustments.spatial
    output_size = adjusted_size(loaded.source.size, spatial)
    target = _preview_size(output_size, preview_edge)
    image = loaded.image
    if _size(image) != loaded.source.size:
        raise ValidationError("The decoded image does not match inspection.")
    check()
    if spatial.crop:
        crop = spatial.crop
        image = image.copy(crop.left, crop.top, crop.width, crop.height)
        _size(image)
        check()
    if spatial.rotation:
        image = image.transformed(QTransform().rotate(spatial.rotation))
        _size(image)
        check()
    if spatial.flip_horizontal or spatial.flip_vertical:
        orientation = Qt.Orientation.Horizontal if spatial.flip_horizontal else Qt.Orientation.Vertical
        if spatial.flip_vertical:
            orientation |= Qt.Orientation.Vertical
        image = image.flipped(orientation)
        _size(image)
        check()
    if _size(image) != target:
        image = image.scaled(target.width, target.height, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        if _size(image) != target:
            raise FileOperationError("The image resize did not produce the requested dimensions.")
    check()
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    _size(rgba)
    # A new image discards arbitrary source text, EXIF and DPI metadata.
    result = QImage(target.width, target.height, QImage.Format.Format_RGBA8888)
    _size(result)
    result.setColorSpace(srgb_space())
    source, destination = rgba_view(rgba), rgba_view(result, writable=True)
    processor = ColorProcessor(adjustments.color)
    total = len(source)
    for start in range(0, total, _BLOCK_BYTES):
        check()
        end = min(total, start + _BLOCK_BYTES)
        destination[start:end] = processor.apply(bytes(source[start:end]))
        if progress is not None:
            progress(end / total)
    del source, destination
    check()
    return result


def flatten_image(image, background) -> QImage:
    """Explicit alpha-to-opaque composition; preserve the selected background."""
    if background is None:
        raise ValidationError("An explicit background is required.")
    result = QImage(image.width(), image.height(), QImage.Format.Format_RGB32)
    _size(result)
    result.setColorSpace(srgb_space())
    result.fill(QColor(*background))
    painter = QPainter(result)
    try:
        painter.drawImage(0, 0, image)
    finally:
        painter.end()
    return result


def verify_alpha(expected, actual, check):
    """Exact alpha equality even when the codec omits an all-opaque channel."""
    a = expected.convertToFormat(QImage.Format.Format_RGBA8888)
    b = actual.convertToFormat(QImage.Format.Format_RGBA8888)
    _size(a)
    _size(b)
    one, two = rgba_view(a), rgba_view(b)
    if len(one) != len(two):
        raise FileOperationError("The exported alpha plane has the wrong size.")
    for start in range(0, len(one), _BLOCK_BYTES):
        check()
        end = min(len(one), start + _BLOCK_BYTES)
        if bytes(one[start+3:end:4]) != bytes(two[start+3:end:4]):
            raise FileOperationError("The exported image did not preserve transparency.")
