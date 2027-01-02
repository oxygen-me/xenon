"""Software preview of the spatial export contract, using only decoded frames."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from xenon.features.editing.domain.adjustments import transformed_size
from xenon.shared.errors import ValidationError


def transform_image(image, geometry, adjustment):
    """Apply crop, clockwise rotation and output-axis flips to an oriented image."""
    expected = transformed_size(geometry, adjustment)
    if image.isNull() or (image.width(), image.height()) != geometry.oriented_size:
        raise ValidationError("The native preview frame does not match the inspected video geometry.")
    if adjustment.crop:
        rect = adjustment.crop
        image = image.copy(rect.left, rect.top, rect.width, rect.height)
    if adjustment.rotation:
        image = image.transformed(QTransform().rotate(adjustment.rotation))
    if adjustment.flip_horizontal or adjustment.flip_vertical:
        orientation = Qt.Orientation.Horizontal if adjustment.flip_horizontal else Qt.Orientation.Vertical
        if adjustment.flip_vertical:
            orientation |= Qt.Orientation.Vertical
        image = image.flipped(orientation)
    if image.isNull() or (image.width(), image.height()) != expected:
        raise ValidationError("The native preview could not apply the video adjustments.")
    return image


def oriented_frame_image(frame):
    """Qt toImage includes the surface transform, not the frame presentation transform."""
    image = frame.toImage()
    rotation = frame.rotation()
    angle = rotation.value if hasattr(rotation, "value") else int(rotation)
    if angle:
        image = image.transformed(QTransform().rotate(angle))
    if frame.mirrored():
        image = image.flipped(Qt.Orientation.Horizontal)
    return image


class AdjustedVideoSurface(QWidget):
    """Black letterboxing with an aspect-fitted, already adjusted preview frame."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAccessibleName("Adjusted video preview")
        self._image = QImage()
        self._sample_aspect = 1.0

    def set_image(self, image=None, *, sample_aspect=1.0):
        self._image = QImage() if image is None else image
        self._sample_aspect = sample_aspect
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        if self._image.isNull():
            return
        width = self._image.width() * self._sample_aspect
        height = self._image.height()
        scale = min(self.width() / width, self.height() / height)
        width, height = width * scale, height * scale
        rect = QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(rect, self._image)
