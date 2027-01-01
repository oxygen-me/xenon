"""Theme-aware preview volume slider without native style subcontrol artifacts."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSlider, QStyle

from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.stylesheet import current_colors


class VolumeSlider(QSlider):
    """Retain QSlider's keyboard/accessibility/value API, draw a single rail and thumb."""

    THUMB_RADIUS = 5
    RAIL_HEIGHT = 4

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setFixedSize(85, 24)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setRange(0, 100)

    def _edges(self):
        margin = self.THUMB_RADIUS + 1
        return margin, max(margin + 1, self.width() - margin)

    def _upside_down(self):
        return self.invertedAppearance() != (self.layoutDirection() == Qt.LayoutDirection.RightToLeft)

    def _position(self):
        left, right = self._edges()
        return left + QStyle.sliderPositionFromValue(
            self.minimum(), self.maximum(), self.sliderPosition(), right - left, self._upside_down(),
        )

    def _value_at(self, x):
        left, right = self._edges()
        return QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), round(max(0, min(right - left, x - left))),
            right - left, self._upside_down(),
        )

    def paintEvent(self, event):
        colors = current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, right = self._edges()
        center = self.height() / 2
        thumb = self._position()
        height = self.RAIL_HEIGHT
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors.BORDER))
        painter.drawRoundedRect(QRectF(left, center - height / 2, right - left, height), 2, 2)

        start = right if self._upside_down() else left
        if self.isEnabled() and thumb != start:
            painter.setBrush(QColor(colors.ACCENT))
            painter.drawRoundedRect(
                QRectF(min(start, thumb), center - height / 2, abs(thumb - start), height), 2, 2,
            )
        painter.setBrush(QColor(colors.TEXT_PRIMARY if self.isEnabled() else colors.TEXT_DISABLED))
        painter.drawEllipse(QPointF(thumb, center), self.THUMB_RADIUS, self.THUMB_RADIUS)
        if self.hasFocus():
            painter.setPen(QPen(QColor(colors.FOCUS), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 4, 4)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.setSliderDown(True)
        self.setSliderPosition(self._value_at(event.position().x()))
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setSliderPosition(self._value_at(event.position().x()))
            self.update()
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setSliderPosition(self._value_at(event.position().x()))
            self.setSliderDown(False)
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()

    def event(self, event):
        if event.type() == THEME_CHANGED:
            self.update()
        return super().event(event)
