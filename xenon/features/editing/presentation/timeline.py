"""Compact timeline: independent playhead and draggable in/out range handles."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from xenon.features.editing.presentation.timeline_state import TimelineState, format_timecode
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.stylesheet import current_colors


class TrimTimeline(QWidget):
    # QMediaPlayer positions are qint64; Python object signals avoid Qt int32
    # overflow when the source is longer than about 24 days.
    seek_requested = Signal(object)
    boundary_requested = Signal(str, object)
    seek_started = Signal()
    boundary_drag_started = Signal()
    SNAP_DISTANCE = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = TimelineState()
        self._drag = None
        self._drag_offset = 0
        self._press_x = 0
        self._drag_moved = False
        self._snapped = False
        self._seekable = False
        self.setFixedHeight(70)
        self.setMinimumWidth(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName("Playback timeline")
        self.setAccessibleDescription(
            "Left and right arrows seek; Home and End jump to the ends. "
            "Trim handles snap to the playhead; hold Shift to bypass snapping. "
            "Use the In and Out fields to set the trim range with the keyboard."
        )
        self.setToolTip("Trim handles snap to the playhead. Hold Shift to bypass snapping.")
        self.setMouseTracking(True)

    def set_state(self, state, *, seekable):
        self.state = state
        self._seekable = seekable
        if not state.duration_ms:
            self._drag = None
            self._snapped = False
            self.unsetCursor()
        self.setEnabled(bool(state.duration_ms))
        self.update()

    @property
    def is_scrubbing(self):
        return self._drag == "seek"

    def _edges(self):
        return 12, max(13, self.width() - 12)

    def _x(self, position):
        left, right = self._edges()
        return left + (right - left) * (position / self.state.duration_ms if self.state.duration_ms else 0)

    def _position(self, x):
        left, right = self._edges()
        fraction = max(0.0, min(1.0, (x - left) / (right - left)))
        return min(self.state.duration_ms, round(fraction * self.state.duration_ms))

    def _handle_at(self, point):
        # Top ruler always seeks, even when the playhead overlaps a boundary.
        if not self.state.duration_ms or not 29 <= point.y() <= 63:
            return None
        start_distance = abs(point.x() - self._x(self.state.start_ms))
        end_distance = abs(point.x() - self._x(self.state.end_ms))
        if min(start_distance, end_distance) <= 10:
            return "start" if start_distance <= end_distance else "end"
        return None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = current_colors()
        left, right = self._edges()
        painter.setPen(QColor(colors.TEXT_MUTED))
        # Adaptive ruler labels keep narrow workspaces legible.
        label_width = painter.fontMetrics().horizontalAdvance(format_timecode(self.state.duration_ms))
        label_count = max(1, min(6, (right - left) // max(130, label_width + 16)))
        if self.state.duration_ms:
            for index in range(label_count + 1):
                ms = self.state.duration_ms * index // label_count
                x = self._x(ms)
                text = format_timecode(ms)
                width = painter.fontMetrics().horizontalAdvance(text)
                text_x = max(left, min(x - width / 2, right - width))
                painter.drawText(QPointF(text_x, 15), text)
                painter.drawLine(QPointF(x, 21), QPointF(x, 27))

        painter.setPen(QPen(QColor(colors.BORDER), 1))
        painter.setBrush(QColor(colors.CONTROL))
        painter.drawRoundedRect(QRectF(left, 31, right - left, 28), 4, 4)
        if self.state.duration_ms:
            start, end = self._x(self.state.start_ms), self._x(self.state.end_ms)
            painter.setBrush(QColor(colors.SELECTED))
            painter.setPen(QPen(QColor(colors.ACCENT), 1))
            painter.drawRoundedRect(QRectF(start, 31, max(1, end - start), 28), 3, 3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.ACCENT))
            for x in (start, end):
                painter.drawRoundedRect(QRectF(x - 4, 31, 8, 28), 2, 2)
                painter.setPen(QPen(QColor(colors.SURFACE), 1.5))
                painter.drawLine(QPointF(x, 39), QPointF(x, 51))
                painter.setPen(Qt.PenStyle.NoPen)
            # Independent contrasting playhead; handle band starts below ruler.
            x = self._x(self.state.position_ms)
            painter.setPen(QPen(QColor(colors.TEXT_PRIMARY), 3 if self._snapped else 2))
            painter.drawLine(QPointF(x, 24), QPointF(x, 65))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.TEXT_PRIMARY))
            painter.drawPolygon(QPolygonF([QPointF(x-5, 19), QPointF(x+5, 19), QPointF(x, 25)]))
        if self.hasFocus():
            painter.setPen(QPen(QColor(colors.FOCUS), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(1, 1, self.width()-2, self.height()-2), 4, 4)

    def _move(self, point, modifiers):
        handle_x = point.x() - self._drag_offset
        position = self._position(handle_x)
        if self._drag in ("start", "end"):
            if not self._drag_moved and abs(point.x() - self._press_x) < 1:
                return
            self._drag_moved = True
            playhead = self.state.position_ms
            legal = (playhead < self.state.end_ms if self._drag == "start"
                     else playhead > self.state.start_ms)
            self._snapped = (
                legal and not modifiers & Qt.KeyboardModifier.ShiftModifier
                and abs(handle_x - self._x(playhead)) <= self.SNAP_DISTANCE
            )
            self.boundary_requested.emit(self._drag, playhead if self._snapped else position)
        elif self._drag == "seek" and self._seekable:
            self.seek_requested.emit(position)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.state.duration_ms:
            return super().mousePressEvent(event)
        point = event.position()
        self._drag = self._handle_at(point)
        self._drag_offset = 0
        self._press_x = point.x()
        self._drag_moved = False
        self._snapped = False
        if self._drag in ("start", "end"):
            boundary = self.state.start_ms if self._drag == "start" else self.state.end_ms
            self._drag_offset = point.x() - self._x(boundary)
            self.boundary_drag_started.emit()
        if self._drag is None:
            if not self._seekable:
                return
            self._drag = "seek"
            self.seek_started.emit()
        self._move(point, event.modifiers())
        event.accept()

    def mouseMoveEvent(self, event):
        point = event.position()
        if self._drag is not None:
            self._move(point, event.modifiers())
        else:
            handle = self._handle_at(point)
            self.setCursor(Qt.CursorShape.SizeHorCursor if handle else
                           Qt.CursorShape.PointingHandCursor if self._seekable else
                           Qt.CursorShape.ArrowCursor)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._move(event.position(), event.modifiers())
            self._drag = None
            self._snapped = False
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._seekable and event.key() in (
            Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
        ):
            step = 1000 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 100
            position = {
                Qt.Key.Key_Left: self.state.position_ms - step,
                Qt.Key.Key_Right: self.state.position_ms + step,
                Qt.Key.Key_Home: 0,
                Qt.Key.Key_End: self.state.duration_ms,
            }[event.key()]
            self.seek_started.emit()
            self.seek_requested.emit(self.state.seek(position).position_ms)
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event):
        if event.type() == THEME_CHANGED:
            self.update()
        return super().event(event)
