"""Responsive uniform tiles with a keyboard-only current-tile focus indicator."""

from PySide6.QtCore import QEvent, QSize, QTimer, Qt
from PySide6.QtWidgets import QListView


GRID_SIZE = QSize(164, 140)
MIN_TILE_WIDTH = 144
THUMBNAIL_GRID_SIZE = QSize(192, 180)
MIN_THUMBNAIL_TILE_WIDTH = 164


def fitted_grid_size(width: int, thumbnail_mode=False) -> QSize:
    # QListView wraps at an exact viewport boundary on some styles. Leave
    # one pixel of slack rather than losing an entire column.
    width = max(1, width - 1)
    nominal = THUMBNAIL_GRID_SIZE if thumbnail_mode else GRID_SIZE
    minimum = MIN_THUMBNAIL_TILE_WIDTH if thumbnail_mode else MIN_TILE_WIDTH
    target = nominal.width()
    # Prefer a tile count near the nominal width, then distribute the space
    # evenly. Never squeeze an extra column in at an unreadably narrow size.
    count = max(1, min((width + target // 2) // target, width // minimum))
    return QSize(width // count, nominal.height())


class LibraryGridView(QListView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyboard_focus = False
        self.thumbnail_mode = False
        self.preview_provider = None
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
        size = fitted_grid_size(self.available_tile_width(), self.thumbnail_mode)
        if self.gridSize() != size:
            self.setGridSize(size)

    def set_thumbnail_mode(self, enabled):
        if self.thumbnail_mode != enabled:
            self.thumbnail_mode = enabled
            self.fit_tiles()
            self.viewport().update()

    def preview_for(self, entry):
        if self.thumbnail_mode and self.preview_provider is not None:
            return self.preview_provider(entry)
        return None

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
