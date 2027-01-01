"""GUI-thread bridge between the visible Grid and its bounded preview workers."""

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtGui import QPixmap

from xenon.features.library.application.preview_scheduler import PreviewScheduler
from xenon.features.library.domain.previews import MAX_VISIBLE_PREVIEWS, PreviewTools, preview_key


# Normal scrolling/resize changes are sampled immediately. Periodically
# recheck a stable viewport too: QListView can complete its deferred item
# layout without changing the viewport, scroll values or model row count.
VISIBILITY_RESCAN_TICKS = 6


def visible_entries(grid, model):
    """Sample the uniform cells intersecting the actually visible viewport."""
    rect = grid.viewport().visibleRegion().boundingRect()
    if rect.isEmpty() or not grid.isVisible():
        return ()
    size = grid.gridSize()

    def points(first, last, step):
        return (*range(first, last + 1, max(1, step)), last)

    entries = {}
    for y in points(rect.top(), rect.bottom(), size.height() // 2):
        for x in points(rect.left(), rect.right(), size.width() // 2):
            index = grid.indexAt(QPoint(x, y))
            if index.isValid() and index.row() not in entries:
                entry = model.entry_at(index.row())
                if entry is not None:
                    entries[index.row()] = entry
                    if len(entries) >= MAX_VISIBLE_PREVIEWS:
                        return tuple(entries.values())
    return tuple(entries.values())


class GridPreviewController(QObject):
    def __init__(self, grid, model, generate, tools_provider=None, parent=None):
        super().__init__(parent)
        self._grid = grid
        self._model = model
        self._tools_provider = tools_provider or PreviewTools
        self._tools = PreviewTools()
        self._scheduler = PreviewScheduler(generate)
        self._pixmaps = {}
        self._state = None
        self._ticks_since_scan = 0
        self._active = False
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self.tick)

    def set_active(self, enabled):
        enabled = bool(enabled and not self._closed)
        if enabled == self._active:
            return
        self._active = enabled
        self._state = None
        if enabled:
            self._timer.start()
        else:
            self._timer.stop()
            self._scheduler.set_visible((), self._tools)
            self._scheduler.pump()
            self._clear_pixmaps()

    def _clear_pixmaps(self):
        if self._pixmaps:
            self._pixmaps.clear()
            self._grid.viewport().update()

    def invalidate(self):
        if self._closed:
            return
        self._scheduler.invalidate()
        self._state = None
        self._clear_pixmaps()

    def tick(self):
        if not self._active or self._closed:
            return
        tools = self._tools_provider()
        if tools != self._tools:
            self._clear_pixmaps()
        self._tools = tools
        grid = self._grid
        visible = grid.isVisible()
        region = grid.viewport().visibleRegion().boundingRect()
        count = self._model.rowCount()
        state = (visible, region.x(), region.y(), region.width(), region.height(),
                 grid.verticalScrollBar().value(), grid.horizontalScrollBar().value(),
                 grid.gridSize().width(), grid.gridSize().height(), count, self._tools)
        self._ticks_since_scan += 1
        if self._state != state or self._ticks_since_scan >= VISIBILITY_RESCAN_TICKS:
            entries = visible_entries(grid, self._model) if visible else ()
            self._scheduler.set_visible(entries, self._tools)
            self._ticks_since_scan = 0
            # If a populated, exposed view produced no indices, don't mark
            # it settled. Retry on the next tick rather than stranding jobs
            # until the user happens to scroll or resize.
            self._state = None if visible and not region.isEmpty() and count and not entries else state
        self._scheduler.pump()
        results = self._scheduler.results
        changed = False
        for key in tuple(self._pixmaps):
            if key not in results:
                del self._pixmaps[key]
                changed = True
        for key, image in results.items():
            if key not in self._pixmaps:
                self._pixmaps[key] = QPixmap.fromImage(image)
                changed = True
        if changed:
            grid.viewport().update()

    def preview_for(self, entry):
        if not self._active or self._closed:
            return None
        key = preview_key(entry)
        return self._pixmaps.get(key) if key is not None else None

    def shutdown(self):
        if not self._closed:
            self.set_active(False)
            self._closed = True
            self._clear_pixmaps()
        return self._scheduler.shutdown()
