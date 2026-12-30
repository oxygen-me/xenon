"""Responsive virtualized Library tiles; no preview decoding or child widgets."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from xenon.features.library.presentation.category_icons import GRID_ICON_SIZE
from xenon.features.library.presentation.model import ENTRY_ROLE, GRID_ICON_ROLE
from xenon.gui.presentation.formatting import format_file_size
from xenon.gui.theme.stylesheet import current_colors
from xenon.gui.theme.tokens import Radius


class LibraryGridDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(self.parent().gridSize())

    def paint(self, painter, option, index):
        entry = index.data(ENTRY_ROLE)
        if entry is None:
            return
        colors = current_colors()
        state = QStyle.StateFlag
        selected = bool(option.state & state.State_Selected)
        hovered = bool(option.state & state.State_MouseOver)
        enabled = bool(option.state & state.State_Enabled)
        rect = option.rect.adjusted(4, 4, -4, -4)
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            background = colors.SELECTED if selected else colors.HOVER if hovered else colors.SURFACE
            painter.setPen(QPen(QColor(background if selected else colors.BORDER)))
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), Radius.PANEL, Radius.PANEL)
            if self.parent().keyboard_focus and option.state & state.State_HasFocus:
                painter.setPen(QPen(QColor(colors.FOCUS), 1))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(1, 1, -2, -2), Radius.PANEL, Radius.PANEL)
            icon_rect = QRect(rect.center().x() - GRID_ICON_SIZE // 2,
                              rect.top() + 12, GRID_ICON_SIZE, GRID_ICON_SIZE)
            icon = index.data(GRID_ICON_ROLE)
            if icon is not None:
                icon.paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter,
                           QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled)
            text_left = rect.left() + 8
            text_width = max(0, rect.width() - 16)
            painter.setFont(option.font)
            metrics = painter.fontMetrics()
            alignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter

            def draw_line(y, text, color, elide=Qt.TextElideMode.ElideRight):
                painter.setPen(QColor(color if enabled else colors.TEXT_DISABLED))
                painter.drawText(QRect(text_left, rect.top() + y, text_width, 19),
                                 alignment, metrics.elidedText(text, elide, text_width))

            draw_line(67, entry.path.name, colors.TEXT_PRIMARY, Qt.TextElideMode.ElideMiddle)
            extension = entry.path.suffix[1:].upper()
            size = format_file_size(entry.size)
            draw_line(87, f"{extension} · {size}" if extension else size, colors.TEXT_SECONDARY)
            if entry.missing:
                draw_line(107, "Missing", colors.WARNING)
        finally:
            painter.restore()
