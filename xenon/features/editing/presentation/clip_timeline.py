"""Single-track clip selection, drag preview and timeline scrubbing."""

from enum import StrEnum

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from xenon.features.editing.domain.models import MAX_DURATION_MS
from xenon.features.editing.presentation.timeline_state import format_timecode
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.stylesheet import current_colors
from xenon.shared.errors import ValidationError


class PlacementMode(StrEnum):
    INSERT = "insert"
    FREE = "free"


class ClipTimeline(QWidget):
    """Display arranged clips; commit a single validated move on release."""

    seek_requested = Signal(object)
    clip_selected = Signal(object)
    move_requested = Signal(object, object)
    interaction_started = Signal()
    split_requested = Signal()
    delete_requested = Signal()

    RAIL_TOP = 31
    RAIL_HEIGHT = 28
    SNAP_DISTANCE = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.track = None
        self.selected_id = None
        self.position_ms = 0
        self.mode = PlacementMode.INSERT
        self._span_ms = 1
        self._seek_duration = 0
        self._selected_ids = ()
        self._show_ruler = True
        self._drag_id = None
        self._seek_drag = False
        self._press_x = 0
        self._offset = 0
        self._candidate = None
        self._valid = True
        self.setFixedHeight(70)
        self.setMinimumWidth(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName("Clip timeline")
        self.setAccessibleDescription(
            "Select and drag clips on the track. Use the ruler or arrows to seek, "
            "S to split at the playhead, Delete to remove the selected clip. "
            "In Free placement hold Shift to bypass snapping."
        )
        self.setMouseTracking(True)

    def set_ruler_visible(self, visible):
        if self._show_ruler == visible:
            return
        self._show_ruler = visible
        self.RAIL_TOP = 31 if visible else 4
        self.setFixedHeight(self.RAIL_TOP + self.RAIL_HEIGHT + 11)
        self.update()

    def set_track(self, track, selected_id, position_ms, mode, *,
                  span_ms=None, duration_ms=None, selected_ids=None):
        changed = track is not self.track or mode != self.mode
        if changed:
            self._clear_drag()
        self.track, self.selected_id, self.position_ms, self.mode = track, selected_id, position_ms, mode
        if changed or span_ms is not None:
            self._span_ms = self._calculate_span() if span_ms is None else span_ms
        self._seek_duration = (track.duration_ms if track is not None else 0) if duration_ms is None else duration_ms
        self._selected_ids = (selected_id,) if selected_ids is None else selected_ids
        self.setEnabled(track is not None)
        self.update()

    def _clear_drag(self):
        self._drag_id = None
        self._seek_drag = False
        self._candidate = None
        self._valid = True

    @property
    def span_ms(self):
        return self._span_ms

    def _calculate_span(self):
        if self.track is None:
            return 1
        duration = self.track.duration_ms
        if self.mode is PlacementMode.FREE:
            # Room after the last clip for dragging a full clip into empty
            # space. Exact placement can extend further via the time field.
            longest = max((clip.duration_ms for clip in self.track.clips), default=1000)
            duration = max(self.track.source_duration_ms, duration + longest)
        return min(MAX_DURATION_MS, max(1, duration))

    def _edges(self):
        return 12, max(13, self.width() - 12)

    def _x(self, position):
        left, right = self._edges()
        return left + (right - left) * (position / self.span_ms)

    def _position(self, x):
        left, right = self._edges()
        fraction = max(0.0, min(1.0, (x - left) / (right - left)))
        return min(self.span_ms, round(fraction * self.span_ms))

    def _clip(self, clip_id):
        return next((clip for clip in self.track.clips if clip.clip_id == clip_id), None) if self.track else None

    def _clip_at_point(self, point):
        if self.track is None or not self.RAIL_TOP <= point.y() <= self.RAIL_TOP + self.RAIL_HEIGHT:
            return None
        return self.track.clip_at(self._position(point.x()))

    def _others(self, clip_id):
        return tuple(clip for clip in self.track.clips if clip.clip_id != clip_id)

    def _candidate_at(self, point, modifiers):
        clip = self._clip(self._drag_id)
        if clip is None:
            return
        left_x = point.x() - self._offset
        if self.mode is PlacementMode.INSERT:
            center_x = left_x + (self._x(clip.end_ms) - self._x(clip.start_ms)) / 2
            self._candidate = sum(center_x > self._x((other.start_ms + other.end_ms) / 2)
                                  for other in self._others(clip.clip_id))
            try:
                self.track.reorder(clip.clip_id, self._candidate)
                self._valid = True
            except ValidationError:
                self._valid = False
            return

        candidate = min(self.span_ms - clip.duration_ms, self._position(left_x))
        if not modifiers & Qt.KeyboardModifier.ShiftModifier:
            # Match either moving edge to nearby clip edges or the playhead.
            anchors = {0, self.position_ms, *getattr(self.track, "snap_anchors", ())}
            for other in self._others(clip.clip_id):
                anchors.update((other.start_ms, other.end_ms))
            snaps = set()
            for anchor in anchors:
                snaps.update((anchor, anchor - clip.duration_ms))
            nearby = sorted(
                (start for start in snaps if 0 <= start <= self.span_ms - clip.duration_ms
                 and abs(self._x(start) - left_x) <= self.SNAP_DISTANCE),
                key=lambda start: (abs(self._x(start) - left_x), start),
            )
            for start in nearby:
                try:
                    self.track.move(clip.clip_id, start)
                except ValidationError:
                    continue
                candidate = start
                break
        self._candidate = candidate
        try:
            self.track.move(clip.clip_id, candidate)
            self._valid = True
        except ValidationError:
            self._valid = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = current_colors()
        left, right = self._edges()
        if self.track is not None and self._seek_duration and self._show_ruler:
            painter.setPen(QColor(colors.TEXT_MUTED))
            label_width = painter.fontMetrics().horizontalAdvance(format_timecode(self.span_ms))
            count = max(1, min(6, (right - left) // max(130, label_width + 16)))
            for index in range(count + 1):
                ms = self.span_ms * index // count
                x = self._x(ms)
                text = format_timecode(ms)
                width = painter.fontMetrics().horizontalAdvance(text)
                text_x = max(left, min(x - width / 2, right - width))
                painter.drawText(QPointF(text_x, 15), text)
                painter.drawLine(QPointF(x, 21), QPointF(x, 27))

        painter.setPen(QPen(QColor(colors.BORDER), 1))
        painter.setBrush(QColor(colors.CONTROL))
        painter.drawRoundedRect(QRectF(left, self.RAIL_TOP, right - left, self.RAIL_HEIGHT), 4, 4)

        if self.track is not None:
            for clip in self.track.clips:
                selected = clip.clip_id in self._selected_ids
                x, end = self._x(clip.start_ms), self._x(clip.end_ms)
                rect = QRectF(x + 1, self.RAIL_TOP, max(1, end - x - 2), self.RAIL_HEIGHT)
                painter.setBrush(QColor(colors.SELECTED if selected else colors.SURFACE))
                painter.setPen(QPen(QColor(colors.ACCENT if selected else colors.BORDER), 1.5 if selected else 1))
                painter.drawRoundedRect(rect, 3, 3)
                if rect.width() > 18:
                    painter.setPen(QColor(colors.TEXT_PRIMARY if selected else colors.TEXT_SECONDARY))
                    text = format_timecode(clip.source_range.start_ms)
                    text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(1, int(rect.width()) - 10))
                    painter.drawText(rect.adjusted(5, 0, -5, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            if not self.track.clips:
                painter.setPen(QColor(colors.TEXT_MUTED))
                painter.drawText(QRectF(left, self.RAIL_TOP, right-left, self.RAIL_HEIGHT), Qt.AlignmentFlag.AlignCenter, "No clips")
            if self._seek_duration:
                x = self._x(self.position_ms)
                painter.setPen(QPen(QColor(colors.TEXT_PRIMARY), 2))
                painter.drawLine(QPointF(x, max(0, self.RAIL_TOP - 7)), QPointF(x, self.RAIL_TOP + self.RAIL_HEIGHT + 6))
                if self._show_ruler:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(colors.TEXT_PRIMARY))
                    painter.drawPolygon(QPolygonF([QPointF(x-5, 19), QPointF(x+5, 19), QPointF(x, 25)]))

        if self._drag_id is not None and self._candidate is not None:
            if self.mode is PlacementMode.INSERT:
                others = self._others(self._drag_id)
                target = others[self._candidate].start_ms if self._candidate < len(others) else self.track.duration_ms
                x = self._x(target)
                painter.setPen(QPen(QColor(colors.ACCENT if self._valid else colors.ERROR), 3))
                painter.drawLine(QPointF(x, self.RAIL_TOP - 3), QPointF(x, self.RAIL_TOP + self.RAIL_HEIGHT + 4))
            else:
                clip = self._clip(self._drag_id)
                if clip is not None:
                    x, end = self._x(self._candidate), self._x(self._candidate + clip.duration_ms)
                    color = QColor(colors.ACCENT if self._valid else colors.ERROR)
                    fill = QColor(color)
                    fill.setAlpha(50)
                    painter.setBrush(fill)
                    painter.setPen(QPen(color, 2, Qt.PenStyle.DashLine))
                    painter.drawRoundedRect(QRectF(x, self.RAIL_TOP, max(1, end-x), self.RAIL_HEIGHT), 3, 3)

        if self.hasFocus():
            painter.setPen(QPen(QColor(colors.FOCUS), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(1, 1, self.width()-2, self.height()-2), 4, 4)

    def _seek(self, point):
        if self.track is not None:
            self.seek_requested.emit(min(self._seek_duration, self._position(point.x())))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.track is None:
            return super().mousePressEvent(event)
        self._clear_drag()
        point = event.position()
        clip = self._clip_at_point(point)
        self.interaction_started.emit()
        if clip is not None:
            self.clip_selected.emit(clip.clip_id)
            self._drag_id = clip.clip_id
            self._press_x = point.x()
            self._offset = point.x() - self._x(clip.start_ms)
        else:
            if self.RAIL_TOP <= point.y() <= self.RAIL_TOP + self.RAIL_HEIGHT:
                self.clip_selected.emit(None)
            self._seek_drag = True
            self._seek(point)
        event.accept()

    def mouseMoveEvent(self, event):
        point = event.position()
        if self._drag_id is not None:
            if self._candidate is not None or abs(point.x() - self._press_x) >= 4:
                self._candidate_at(point, event.modifiers())
                self.update()
        elif self._seek_drag:
            self._seek(point)
        else:
            clip = self._clip_at_point(point)
            self.setCursor(Qt.CursorShape.OpenHandCursor if clip else Qt.CursorShape.PointingHandCursor)
            self.setToolTip(
                f"Source {format_timecode(clip.source_range.start_ms)} – {format_timecode(clip.source_range.end_ms)}"
                if clip else "Click the ruler to seek. Drag clips to move them."
            )
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        if self._drag_id is not None:
            if self._candidate is not None or abs(event.position().x() - self._press_x) >= 4:
                self._candidate_at(event.position(), event.modifiers())
                clip_id, candidate = self._drag_id, self._candidate
                self._clear_drag()
                if candidate is not None:
                    self.move_requested.emit(clip_id, candidate)
            else:
                self._clear_drag()
        elif self._seek_drag:
            self._seek(event.position())
            self._clear_drag()
        self.update()
        event.accept()

    def keyPressEvent(self, event):
        if self.track is not None:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self._clear_drag()
                self.update()
            elif key == Qt.Key.Key_S:
                self.split_requested.emit()
            elif key == Qt.Key.Key_Delete:
                self.delete_requested.emit()
            elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
                step = 1000 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 100
                position = {
                    Qt.Key.Key_Left: self.position_ms - step,
                    Qt.Key.Key_Right: self.position_ms + step,
                    Qt.Key.Key_Home: 0,
                    Qt.Key.Key_End: self._seek_duration,
                }[key]
                self.interaction_started.emit()
                self.seek_requested.emit(max(0, min(position, self._seek_duration)))
            else:
                return super().keyPressEvent(event)
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event):
        if event.type() == THEME_CHANGED:
            self.update()
        return super().event(event)
