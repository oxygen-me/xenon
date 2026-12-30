"""One Qt result model for every Library presentation."""

from datetime import datetime
from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from xenon.features.library.domain.models import LibrarySort, library_path_key
from xenon.features.library.presentation.formatting import entry_columns, technical_summary
from xenon.features.library.presentation.category_icons import GRID_ICON_SIZE, category_icon


HEADERS = ("Name", "Type", "Duration", "Size", "Status", "Video codec",
           "Audio codec", "Path", "Date modified")
TECHNICAL_COLUMNS = (5, 6)
SORT_COLUMNS = {
    0: LibrarySort.NAME, 2: LibrarySort.DURATION, 3: LibrarySort.SIZE,
    7: LibrarySort.PATH, 8: LibrarySort.MODIFIED,
}
ENTRY_ROLE = Qt.ItemDataRole.UserRole + 1
GRID_ICON_ROLE = Qt.ItemDataRole.UserRole + 2


def _modified_text(entry):
    try:
        return datetime.fromtimestamp(entry.modified_ns // 1_000_000_000).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return "—"


class LibraryResultModel(QAbstractTableModel):
    """Read-only ordered domain records; no item objects or filesystem I/O."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries = ()
        self._rows_by_key = {}

    def replace_entries(self, entries):
        entries = tuple(entries)
        rows_by_key = {library_path_key(entry.path): row for row, entry in enumerate(entries)}
        self.beginResetModel()
        self._entries = entries
        self._rows_by_key = rows_by_key
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def entry_at(self, row):
        return self._entries[row] if 0 <= row < len(self._entries) else None

    def index_for_key(self, key):
        return self.index(self._rows_by_key.get(key, -1), 0)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.model() is not self:
            return None
        entry = self.entry_at(index.row())
        column = index.column()
        if entry is None or not 0 <= column < len(HEADERS):
            return None
        if role == ENTRY_ROLE:
            return entry
        if role == Qt.ItemDataRole.DisplayRole:
            return _modified_text(entry) if column == 8 else entry_columns(entry)[column]
        if role == Qt.ItemDataRole.DecorationRole and column == 0:
            return category_icon(entry.category)
        if role == GRID_ICON_ROLE and column == 0:
            return category_icon(entry.category, size=GRID_ICON_SIZE)
        if role == Qt.ItemDataRole.ToolTipRole:
            if column in (0, 7):
                path = escape(str(entry.path))
                status = "<br>Missing" if entry.missing else ""
                technical = technical_summary(entry)
                summary = f"<br>{escape(technical)}" if technical else ""
                return f"<qt>{path}{status}{summary}</qt>"
            if column == 3:
                return f"{entry.size:,} bytes"
            if column == 2 and entry.duration is not None:
                return f"{entry.duration} seconds"
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole
                and 0 <= section < len(HEADERS)):
            return HEADERS[section]
        return super().headerData(section, orientation, role)

    def refresh_icons(self):
        if self._entries:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._entries) - 1, 0),
                                  [Qt.ItemDataRole.DecorationRole, GRID_ICON_ROLE])
