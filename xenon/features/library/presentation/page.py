"""Local media inventory workspace."""
from html import escape
from pathlib import Path
import stat

from PySide6.QtCore import Qt, QTimer, QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QTreeWidget, QTreeWidgetItem, QAbstractItemView,
    QFileDialog, QMessageBox, QHeaderView, QSizePolicy, QProgressBar,
)

from xenon.shared.errors import XenonError, ValidationError
from xenon.features.library.application.scanning import inspect_path
from xenon.shared.events.types import TaskFinished, TaskProgressChanged
from xenon.features.library.domain.models import LibraryQuery, LibraryMediaType, LibraryAvailability, LibrarySort
from xenon.gui.components.drop_overlay import DropOverlay
from xenon.gui.theme.tokens import Spacing
from xenon.features.library.application.service import LibraryIndexResult
from xenon.features.library.presentation.formatting import CATEGORY_LABELS, entry_columns, inventory_summary, technical_summary
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone


class LibraryPage(WorkspacePage):
    inspect_requested = Signal(object)
    convert_requested = Signal(object)

    def __init__(self, service, event_bus, task_manager, parent=None):
        super().__init__("Library", parent)
        self._service = service
        self._task_manager = task_manager
        self._task_id = None
        self._disposed = False
        self._entries = {}
        self._build_ui()
        self._drop_overlay = DropOverlay(self, title="Import files", description="Drop files or folders to add them to the library.")
        self._subscriptions = (
            event_bus.subscribe(TaskFinished, self._finished),
            event_bus.subscribe(TaskProgressChanged, self._progress),
        )
        self._update_actions()

    def _build_ui(self):
        self.body.removeWidget(self.title_label)
        heading = QHBoxLayout()
        heading.addWidget(self.title_label, 1)
        self._import_files_button = QPushButton("Import files…")
        self._import_files_button.setProperty("primaryAction", True)
        self._import_files_button.clicked.connect(self._choose_files)
        self._import_folder_button = QPushButton("Import folder…")
        self._import_folder_button.clicked.connect(self._choose_folder)
        heading.addWidget(self._import_files_button)
        heading.addWidget(self._import_folder_button)
        self.body.insertLayout(0, heading)
        self._include_non_media = QCheckBox("Include non-media files in folder imports")
        self._include_non_media.setToolTip(
            "Applies to imported or dropped folders. Individually selected files are always included."
        )
        self.body.insertWidget(1, self._include_non_media)

        inventory = WorkspaceSection("Indexed files", framed=True)
        inventory.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._columns_button = QPushButton("Show technical columns")
        self._columns_button.setCheckable(True)
        self._columns_button.toggled.connect(self._toggle_columns)
        inventory.header.addWidget(self._columns_button)
        self._refresh_button = QPushButton("Refresh library")
        self._refresh_button.clicked.connect(self.refresh)
        inventory.header.addWidget(self._refresh_button)
        self._summary = workspace_label("", "secondary")
        self._summary.hide()
        inventory.body.addWidget(self._summary)

        filters = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search files…")
        self._search.setAccessibleName("Search library")
        self._search.setClearButtonEnabled(True)
        filters.addWidget(self._search, 1)
        self._media_type = QComboBox()
        self._media_type.setAccessibleName("File type")
        for option, label in CATEGORY_LABELS.items():
            self._media_type.addItem(label, option)
        filters.addWidget(self._media_type)
        self._filters_button = QPushButton("Filter and sort")
        self._filters_button.setCheckable(True)
        self._filters_button.toggled.connect(self._toggle_filters)
        filters.addWidget(self._filters_button)
        self._reset_filters_button = QPushButton("Reset")
        self._reset_filters_button.setAccessibleName("Reset search and filters")
        self._reset_filters_button.clicked.connect(self._reset_filters)
        filters.addWidget(self._reset_filters_button)
        inventory.body.addLayout(filters)

        self._advanced_filters = QWidget()
        advanced = QHBoxLayout(self._advanced_filters)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.setSpacing(Spacing.SM)
        self._availability = QComboBox()
        self._availability.setAccessibleName("Availability filter")
        for label, option in (
            ("Any availability", LibraryAvailability.ALL),
            ("Available", LibraryAvailability.AVAILABLE), ("Missing", LibraryAvailability.MISSING),
        ):
            self._availability.addItem(label, option)
        advanced.addWidget(self._availability)
        self._sort = QComboBox()
        self._sort.setAccessibleName("Sort by")
        for label, option in (
            ("Name", LibrarySort.NAME), ("Path", LibrarySort.PATH), ("File size", LibrarySort.SIZE),
            ("Duration", LibrarySort.DURATION), ("Date modified", LibrarySort.MODIFIED),
        ):
            self._sort.addItem(label, option)
        sort_label = workspace_label("Sort by", "secondary")
        sort_label.setBuddy(self._sort)
        advanced.addWidget(sort_label)
        advanced.addWidget(self._sort)
        self._descending = QCheckBox("Descending")
        advanced.addWidget(self._descending)
        advanced.addStretch()
        inventory.body.addWidget(self._advanced_filters)
        self._advanced_filters.hide()

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self.reload)
        self._search.textChanged.connect(self._search_changed)
        for combo in (self._media_type, self._availability, self._sort):
            combo.currentIndexChanged.connect(self._filter_changed)
        self._descending.toggled.connect(self._filter_changed)

        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._feedback.hide()
        inventory.body.addWidget(self._feedback)
        self._index_progress = QProgressBar()
        self._index_progress.setAccessibleName("Library indexing progress")
        self._index_progress.hide()
        inventory.body.addWidget(self._index_progress)

        self._tree = QTreeWidget()
        self._tree.setObjectName("libraryList")
        self._tree.setAccessibleName("Library files")
        self._tree.setHeaderLabels(["Name", "Type", "Duration", "Size", "Status", "Video codec", "Audio codec", "Path"])
        self._tree.setRootIsDecorated(False)
        self._tree.setAlternatingRowColors(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tree.setMinimumHeight(144)
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((85, 90, 95, 95, 105, 105, 300), 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self._tree.setColumnWidth(column, width)
        self._toggle_columns(False)
        self._tree.itemSelectionChanged.connect(self._update_actions)
        self._tree.itemDoubleClicked.connect(self._open_double_clicked)
        self._empty_state = workspace_label("Library not loaded yet.", "secondary")
        self._empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory.body.addWidget(self._empty_state, 1)
        inventory.body.addWidget(self._tree, 1)
        self._tree.hide()
        self._columns_button.hide()
        self.body.addWidget(inventory, 1)

        self._selected_section = WorkspaceSection("Selection", framed=True)
        self._selected_name = workspace_label("", "subheading")
        self._selected_path = workspace_label("", "secondary")
        self._selected_technical = workspace_label("", "secondary")
        for label in (self._selected_name, self._selected_path, self._selected_technical):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self._selected_section.body.addWidget(label)
        self._selection_notice = FeedbackLabel()
        self._selection_notice.setWordWrap(True)
        self._selected_section.body.addWidget(self._selection_notice)
        self._inspect_button = QPushButton("Inspect")
        self._inspect_button.setProperty("primaryAction", True)
        self._convert_button = QPushButton("Convert")
        self._remove_button = QPushButton("Remove from library")
        self._inspect_button.clicked.connect(lambda: self._open_selected(self.inspect_requested))
        self._convert_button.clicked.connect(
            lambda: self._open_selected(self.convert_requested, for_conversion=True)
        )
        self._remove_button.clicked.connect(self.remove_selected)
        actions = QHBoxLayout()
        for button in (self._inspect_button, self._convert_button, self._remove_button):
            actions.addWidget(button)
        actions.addStretch()
        self._selected_section.body.addLayout(actions)
        self.body.addWidget(self._selected_section)
        self._buttons = [self._import_files_button, self._import_folder_button, self._include_non_media,
                         self._refresh_button, self._remove_button]
        self._update_filter_controls()

    def _toggle_columns(self, expanded: bool) -> None:
        for column in (5, 6, 7):
            self._tree.setColumnHidden(column, not expanded)
        self._columns_button.setText("Hide technical columns" if expanded else "Show technical columns")

    def _toggle_filters(self, expanded: bool) -> None:
        self._advanced_filters.setVisible(expanded)

    def _query(self) -> LibraryQuery:
        return LibraryQuery(
            self._search.text(), self._media_type.currentData(),
            self._availability.currentData(), self._sort.currentData(),
            self._descending.isChecked(),
        )

    def _update_filter_controls(self):
        query = self._query()
        advanced = (
            query.availability is not LibraryAvailability.ALL
            or query.sort is not LibrarySort.NAME or query.descending
        )
        self._filters_button.setText("Filter and sort (active)" if advanced else "Filter and sort")
        self._reset_filters_button.setEnabled(not self._disposed and query != LibraryQuery())

    def _search_changed(self):
        if self._disposed:
            return
        self._update_filter_controls()
        self._search_timer.start()

    def _filter_changed(self):
        if self._disposed:
            return
        self._search_timer.stop()
        self._update_filter_controls()
        self.reload()

    def _reset_filters(self):
        if self._disposed:
            return
        self._search_timer.stop()
        with (QSignalBlocker(self._search), QSignalBlocker(self._media_type),
              QSignalBlocker(self._availability), QSignalBlocker(self._sort),
              QSignalBlocker(self._descending)):
            self._search.clear()
            self._media_type.setCurrentIndex(self._media_type.findData(LibraryMediaType.ALL))
            self._availability.setCurrentIndex(self._availability.findData(LibraryAvailability.ALL))
            self._sort.setCurrentIndex(self._sort.findData(LibrarySort.NAME))
            self._descending.setChecked(False)
        self._update_filter_controls()
        self.reload()

    def selected_paths(self):
        return tuple(Path(item.data(0, Qt.ItemDataRole.UserRole)) for item in self._tree.selectedItems())

    def _ready(self):
        return not self._disposed and self._task_id is None and self.isEnabled()

    def _update_actions(self):
        ready = self._ready()
        paths = self.selected_paths()
        for button in self._buttons:
            button.setEnabled(ready)
        self._remove_button.setEnabled(ready and bool(paths))
        single = len(paths) == 1
        entry = self._entries.get(paths[0]) if single else None
        self._inspect_button.setEnabled(ready and self._selected_available_path() is not None)
        self._convert_button.setEnabled(
            ready and self._selected_available_path(for_conversion=True) is not None
        )
        self._inspect_button.setVisible(entry is not None and entry.can_inspect)
        self._convert_button.setVisible(entry is not None and entry.can_convert)
        self._selected_section.setVisible(bool(paths))
        self._selected_name.setText(
            entry.path.name if entry else f"{len(paths)} files selected" if paths else ""
        )
        self._selected_path.setText(str(entry.path) if entry else "")
        self._selected_path.setVisible(entry is not None)
        technical = technical_summary(entry) if entry else ""
        self._selected_technical.setText(technical)
        self._selected_technical.setVisible(bool(technical))
        notice = (
            "Marked missing. Refresh the library to check whether the file is available."
            if entry and entry.missing else ""
        )
        self._selection_notice.set_feedback(notice, FeedbackTone.WARNING)
        self._selection_notice.setVisible(bool(notice))
        self._update_filter_controls()
        self.setAcceptDrops(ready)

    def _selected_available_path(self, *, for_conversion=False):
        paths = self.selected_paths()
        if len(paths) != 1:
            return None
        entry = self._entries.get(paths[0])
        if entry is None or entry.missing:
            return None
        supported = entry.can_convert if for_conversion else entry.can_inspect
        return entry.path if supported else None

    def _open_double_clicked(self, item, column):
        if item.isSelected():
            self._open_selected(self.inspect_requested)

    def _set_feedback(self, message, tone=FeedbackTone.NEUTRAL, *, tooltip=""):
        self._feedback.set_feedback(message, tone)
        self._feedback.setToolTip(tooltip)
        self._feedback.setVisible(bool(message))

    def set_operation_error(self, message):
        self._set_feedback(message, FeedbackTone.ERROR if message else FeedbackTone.NEUTRAL)

    def _open_selected(self, signal, *, for_conversion=False):
        if not self._ready():
            return
        path = self._selected_available_path(for_conversion=for_conversion)
        if path is None:
            return
        try:
            if not stat.S_ISREG(inspect_path(path).st_mode):
                raise ValidationError("Expected a regular file.")
        except (OSError, XenonError) as error:
            self.set_operation_error(f"Unable to open media: {error}")
            return
        self.set_operation_error("")
        signal.emit(path)

    def reload(self):
        if not self._ready():
            return
        self._search_timer.stop()
        query = self._query()
        try:
            entries = self._service.query(query)
            stats = self._service.statistics()
        except XenonError as error:
            self.set_operation_error(str(error))
            return
        selected = set(self.selected_paths())
        self._entries = {entry.path: entry for entry in entries}
        with QSignalBlocker(self._tree):
            self._tree.clear()
            for entry in entries:
                item = QTreeWidgetItem(list(entry_columns(entry)))
                item.setData(0, Qt.ItemDataRole.UserRole, str(entry.path))
                item.setData(0, Qt.ItemDataRole.UserRole + 1, entry.missing)
                path_tooltip = f"<qt>{escape(str(entry.path))}</qt>"
                item.setToolTip(0, path_tooltip)
                item.setToolTip(7, path_tooltip)
                item.setToolTip(3, f"{entry.size:,} bytes")
                if entry.duration is not None:
                    item.setToolTip(2, f"{entry.duration} seconds")
                self._tree.addTopLevelItem(item)
                item.setSelected(entry.path in selected)
        self._summary.setText(inventory_summary(len(entries), stats))
        self._summary.show()
        self._tree.setVisible(bool(entries))
        self._columns_button.setVisible(bool(entries))
        self._empty_state.setText(
            "No files match the current search or filters." if stats.total
            else "Your library is empty. Import files or folders to get started."
        )
        self._empty_state.setVisible(not entries)
        self._update_actions()

    def _choose_files(self):
        if self._ready():
            paths, _ = QFileDialog.getOpenFileNames(self, "Import files")
            self.import_paths(tuple(map(Path, paths)))

    def _choose_folder(self):
        if self._ready():
            path = QFileDialog.getExistingDirectory(self, "Import folder")
            if path:
                self.import_paths((Path(path),))

    def _submit(self, callback, *args, **kwargs):
        if not self._ready():
            return
        try:
            task = callback(*args, **kwargs)
        except XenonError as error:
            self.set_operation_error(str(error))
            return
        self._task_id = task.id
        self._set_feedback("Indexing files…", FeedbackTone.INFO)
        self._index_progress.setRange(0, 0)
        self._index_progress.show()
        self._update_actions()

    def import_paths(self, paths):
        if paths:
            self._submit(
                self._service.submit_import, paths,
                include_non_media=self._include_non_media.isChecked(),
            )

    def refresh(self):
        self._submit(self._service.submit_refresh)

    def remove_selected(self):
        paths = self.selected_paths()
        if not self._ready() or not paths:
            return
        answer = QMessageBox.question(self, "Remove from library", f"Remove {len(paths)} {'file' if len(paths) == 1 else 'files'} from the library? The original files will not be deleted.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes or not self._ready():
            return
        try:
            count = self._service.remove(paths)
        except XenonError as error:
            self.set_operation_error(str(error))
            return
        self._set_feedback(f"{count} {'file' if count == 1 else 'files'} removed from the library.", FeedbackTone.SUCCESS)
        self.reload()

    def _progress(self, event):
        if not self._disposed and event.task_id == self._task_id:
            self._index_progress.setRange(0, 100)
            self._index_progress.setValue(int(event.progress))

    def _finished(self, event):
        if self._disposed or event.task_id != self._task_id:
            return
        task = self._task_manager.get(event.task_id)
        result = task.result if task is not None else None
        self._task_id = None
        self._index_progress.hide()
        if isinstance(result, LibraryIndexResult):
            failures = len(result.failures)
            message = (
                f"{result.indexed} indexed · {result.skipped} unchanged · "
                f"{result.missing} missing · {failures} {'failure' if failures == 1 else 'failures'}"
            )
            details = [f"{path}: {error}" for path, error in result.failures[:20]]
            if failures > 20:
                details.append(f"… and {failures - 20} more.")
            tooltip = "<qt>" + "<br>".join(escape(detail) for detail in details) + "</qt>" if details else ""
            self._set_feedback(message, FeedbackTone.WARNING if failures or result.missing else FeedbackTone.SUCCESS, tooltip=tooltip)
        elif event.status == "CANCELLED":
            self._set_feedback("Indexing cancelled.")
        else:
            self.set_operation_error(event.error or "Indexing did not complete.")
        self._update_actions()
        self.reload()

    def _drop_paths(self, event):
        urls = event.mimeData().urls()
        if not urls or not all(url.isLocalFile() and url.toLocalFile() for url in urls):
            return ()
        return tuple(Path(url.toLocalFile()) for url in urls)

    def dragEnterEvent(self, event):
        if self._ready() and self._drop_paths(event):
            self._drop_overlay.activate()
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            self._drop_overlay.deactivate()
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self._drop_overlay.deactivate()
        event.accept()

    def dropEvent(self, event):
        self._drop_overlay.deactivate()
        paths = self._drop_paths(event)
        if not self._ready() or not paths:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.import_paths(paths)

    def dispose(self):
        self._disposed = True
        self._search_timer.stop()
        self._index_progress.hide()
        self._drop_overlay.deactivate()
        for control in (self._search, self._media_type, self._filters_button,
                        self._availability, self._sort, self._descending, self._columns_button):
            control.setEnabled(False)
        for subscription in self._subscriptions:
            subscription.cancel()
        self._update_actions()
