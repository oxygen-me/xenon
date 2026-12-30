"""Local media inventory workspace."""
from html import escape
from pathlib import Path
import stat

from PySide6.QtCore import Qt, QSize, QTimer, QSignalBlocker, Signal, QItemSelectionModel, QItemSelection
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QListView, QTableView, QStackedWidget, QButtonGroup, QAbstractItemView,
    QFileDialog, QMessageBox, QHeaderView, QSizePolicy, QProgressBar,
)

from xenon.shared.errors import XenonError, ValidationError
from xenon.features.library.application.scanning import inspect_path
from xenon.shared.events.types import TaskFinished, TaskProgressChanged
from xenon.features.library.domain.models import LibraryQuery, LibraryMediaType, LibraryAvailability, LibrarySort, library_path_key
from xenon.gui.components.drop_overlay import DropOverlay
from xenon.gui.theme.tokens import Spacing, Dimensions
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.icons import set_themed_icon
from xenon.features.library.application.service import LibraryIndexResult
from xenon.features.library.presentation.formatting import CATEGORY_LABELS, inventory_summary, technical_summary
from xenon.features.library.presentation.model import LibraryResultModel, SORT_COLUMNS, TECHNICAL_COLUMNS
from xenon.features.library.presentation.list_delegate import LibraryListDelegate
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
        self._updating_selection = False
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
        self._list_button = QPushButton("List")
        self._details_button = QPushButton("Details")
        self._view_buttons = QButtonGroup(self)
        for button, name, index in (
            (self._list_button, "view-list", 0),
            (self._details_button, "view-details", 1),
        ):
            button.setCheckable(True)
            button.setToolTip(f"{button.text()} view")
            button.setAccessibleName(f"{button.text()} view")
            set_themed_icon(button, name)
            self._view_buttons.addButton(button, index)
            inventory.header.addWidget(button)
        self._list_button.setChecked(True)
        self._view_buttons.idClicked.connect(self._switch_view)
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

        self._model = LibraryResultModel(self)
        self._list = QListView()
        self._list.setObjectName("libraryList")
        self._list.setAccessibleName("Library files, list view")
        self._list.setUniformItemSizes(True)
        self._list.setResizeMode(QListView.ResizeMode.Adjust)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setItemDelegate(LibraryListDelegate(self._list))

        self._details = QTableView()
        self._details.setObjectName("libraryDetails")
        self._details.setAccessibleName("Library files, details view")
        self._details.setShowGrid(False)
        self._details.verticalHeader().hide()
        self._details.verticalHeader().setDefaultSectionSize(32)
        self._details.setAlternatingRowColors(True)

        self._selection = QItemSelectionModel(self._model, self)
        self._views = QStackedWidget()
        self._views.setMinimumHeight(144)
        for view in (self._list, self._details):
            view.setModel(self._model)
            view.setSelectionModel(self._selection)
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setIconSize(QSize(Dimensions.ICON_MEDIUM, Dimensions.ICON_MEDIUM))
            view.doubleClicked.connect(self._open_double_clicked)
            self._views.addWidget(view)
        self._list.setModelColumn(0)
        self._selection.selectionChanged.connect(self._selection_changed)

        header = self._details.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionsClickable(True)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column, width in enumerate((240, 110, 90, 118, 105, 105, 105, 300, 155)):
            self._details.setColumnWidth(column, width)
        # Keep the everyday metadata visible before the long path column.
        header.moveSection(header.visualIndex(8), header.visualIndex(7))
        header.sectionClicked.connect(self._sort_details_column)
        self._toggle_columns(False)
        self._update_sort_indicator()
        self._empty_state = workspace_label("Library not loaded yet.", "secondary")
        self._empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory.body.addWidget(self._empty_state, 1)
        inventory.body.addWidget(self._views, 1)
        self._views.hide()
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

    def event(self, event):
        if event.type() == THEME_CHANGED and hasattr(self, "_model"):
            self._model.refresh_icons()
        return super().event(event)

    def _switch_view(self, index):
        # List may select only column zero. Normalize to full rows so the
        # same selection is highlighted across every Details column.
        selection = QItemSelection()
        for first, last in self._selected_row_ranges():
            selection.select(self._model.index(first, 0), self._model.index(last, 0))
        flags = QItemSelectionModel.SelectionFlag
        self._selection.select(selection, flags.ClearAndSelect | flags.Rows)
        self._views.setCurrentIndex(index)
        self._columns_button.setVisible(index == 1 and self._model.rowCount() > 0)
        current = self._selection.currentIndex()
        if current.isValid():
            # A Details cursor may be on a column that List does not display.
            current = current.siblingAtColumn(0)
            self._selection.setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._views.currentWidget().scrollTo(current)

    def _toggle_columns(self, expanded: bool) -> None:
        for column in TECHNICAL_COLUMNS:
            self._details.setColumnHidden(column, not expanded)
        self._columns_button.setText("Hide technical columns" if expanded else "Show technical columns")

    def _update_sort_indicator(self):
        query = self._query()
        column = next(col for col, sort in SORT_COLUMNS.items() if sort is query.sort)
        header = self._details.horizontalHeader()
        header.setSortIndicator(column, Qt.SortOrder.DescendingOrder if query.descending
                                else Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorShown(True)

    def _sort_details_column(self, column):
        sort = SORT_COLUMNS.get(column)
        if sort is None or not self._ready():
            self._update_sort_indicator()
            return
        descending = not self._descending.isChecked() if self._sort.currentData() is sort else False
        with QSignalBlocker(self._sort), QSignalBlocker(self._descending):
            self._sort.setCurrentIndex(self._sort.findData(sort))
            self._descending.setChecked(descending)
        self._filter_changed()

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

    def _selected_row_ranges(self):
        # Use ranges rather than materializing one QModelIndex per selected cell.
        ranges = []
        for selection in sorted(self._selection.selection(), key=lambda span: span.top()):
            first, last = selection.top(), selection.bottom()
            if ranges and first <= ranges[-1][1] + 1:
                ranges[-1] = (ranges[-1][0], max(ranges[-1][1], last))
            else:
                ranges.append((first, last))
        return ranges

    def _selected_entries(self):
        return tuple(self._model.entry_at(row) for first, last in self._selected_row_ranges()
                     for row in range(first, last + 1))

    def selected_paths(self):
        return tuple(entry.path for entry in self._selected_entries())

    def _selection_changed(self):
        if not self._updating_selection:
            self._update_actions()

    def _replace_results(self, entries):
        selected = {library_path_key(path) for path in self.selected_paths()}
        current = self._model.entry_at(self._selection.currentIndex().row())
        current_key = library_path_key(current.path) if current else None
        self._updating_selection = True
        try:
            self._model.replace_entries(entries)
            selection = QItemSelection()
            rows = sorted(index.row() for key in selected
                          if (index := self._model.index_for_key(key)).isValid())
            first = last = None
            for row in rows:
                if last is not None and row != last + 1:
                    selection.select(self._model.index(first, 0), self._model.index(last, 0))
                    first = None
                if first is None:
                    first = row
                last = row
            if first is not None:
                selection.select(self._model.index(first, 0), self._model.index(last, 0))
            flags = QItemSelectionModel.SelectionFlag
            self._selection.select(selection, flags.ClearAndSelect | flags.Rows)
            if current_key is not None:
                index = self._model.index_for_key(current_key)
                if index.isValid():
                    self._selection.setCurrentIndex(index, flags.NoUpdate)
        finally:
            self._updating_selection = False

    def _ready(self):
        return not self._disposed and self._task_id is None and self.isEnabled()

    def _update_actions(self):
        ready = self._ready()
        entries = self._selected_entries()
        for button in self._buttons:
            button.setEnabled(ready)
        self._remove_button.setEnabled(ready and bool(entries))
        entry = entries[0] if len(entries) == 1 else None
        available = ready and entry is not None and not entry.missing
        self._inspect_button.setEnabled(available and entry.can_inspect)
        self._convert_button.setEnabled(available and entry.can_convert)
        self._inspect_button.setVisible(entry is not None and entry.can_inspect)
        self._convert_button.setVisible(entry is not None and entry.can_convert)
        self._selected_section.setVisible(bool(entries))
        self._selected_name.setText(
            entry.path.name if entry else f"{len(entries)} files selected" if entries else ""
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
        entries = self._selected_entries()
        if len(entries) != 1:
            return None
        entry = entries[0]
        if entry is None or entry.missing:
            return None
        supported = entry.can_convert if for_conversion else entry.can_inspect
        return entry.path if supported else None

    def _open_double_clicked(self, index):
        if index.isValid() and (self._selection.isRowSelected(index.row(), index.parent())
                                or self._selection.isSelected(index)):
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
        self._replace_results(entries)
        self._update_sort_indicator()
        self._summary.setText(inventory_summary(len(entries), stats))
        self._summary.show()
        self._views.setVisible(bool(entries))
        self._columns_button.setVisible(bool(entries) and self._views.currentIndex() == 1)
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
                        self._availability, self._sort, self._descending, self._columns_button,
                        self._list_button, self._details_button):
            control.setEnabled(False)
        for subscription in self._subscriptions:
            subscription.cancel()
        self._update_actions()
