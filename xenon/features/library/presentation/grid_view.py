"""Responsive uniform tiles with a keyboard-only current-tile focus indicator."""

from PySide6.QtCore import QEvent, QSize, QTimer, Qt
from PySide6.QtWidgets import QListView


GRID_SIZE = QSize(164, 140)
MIN_TILE_WIDTH = 144


def fitted_grid_size(width: int) -> QSize:
    # QListView wraps at an exact viewport boundary on some styles. Leave
    # one pixel of slack rather than losing an entire column.
    width = max(1, width - 1)
    target = GRID_SIZE.width()
    # Prefer a tile count near the nominal width, then distribute the space
    # evenly. Never squeeze an extra column in at an unreadably narrow size.
    count = max(1, min((width + target // 2) // target, width // MIN_TILE_WIDTH))
    return QSize(width // count, GRID_SIZE.height())


class LibraryGridView(QListView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyboard_focus = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_tiles)
        self.setGridSize(GRID_SIZE)
        self.setSpacing(0)
        self.viewport().installEventFilter(self)

    def available_tile_width(self):
        width = self.viewport().width()
        # Icon-mode QListView can reserve the vertical scrollbar extent in
        # its layout even while the bar is hidden. Keep that small allowance
        # when no scrollbar is present, avoiding a whole-column wrap.
        scrollbar = self.verticalScrollBar()
        if not scrollbar.isVisible():
            width -= scrollbar.sizeHint().width()
        return max(1, width)

    def fit_tiles(self):
        size = fitted_grid_size(self.available_tile_width())
        if self.gridSize() != size:
            self.setGridSize(size)

    def eventFilter(self, watched, event):
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            # The viewport also changes when the vertical scrollbar appears.
            # Defer relayout until geometry has settled to avoid recursion.
            self._fit_timer.start(0)
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_timer.start(0)

    def _set_keyboard_focus(self, enabled):
        if self.keyboard_focus != enabled:
            self.keyboard_focus = enabled
            self.viewport().update()

    def focusInEvent(self, event):
        self._set_keyboard_focus(event.reason() in (Qt.FocusReason.TabFocusReason,
                                                    Qt.FocusReason.BacktabFocusReason,
                                                    Qt.FocusReason.ShortcutFocusReason))
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._set_keyboard_focus(False)
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        self._set_keyboard_focus(False)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        self._set_keyboard_focus(True)
        super().keyPressEvent(event)
