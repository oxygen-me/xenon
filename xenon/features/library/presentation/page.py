"""Local media inventory workspace."""
from html import escape
from pathlib import Path
import stat

from PySide6.QtCore import Qt, QSize, QTimer, QSignalBlocker, Signal, QItemSelectionModel, QItemSelection, QProcess
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QListView, QTableView, QStackedWidget, QButtonGroup, QAbstractItemView,
    QFileDialog, QMessageBox, QHeaderView, QSizePolicy, QProgressBar, QApplication, QMenu, QDialog,
)

from xenon.shared.errors import ConfigurationError, XenonError, ValidationError
from xenon.features.library.application.scanning import inspect_path
from xenon.shared.events.types import FFmpegAvailabilityChanged, TaskFinished, TaskProgressChanged
from xenon.features.library.domain.models import LibraryQuery, LibraryFilters, LibraryMediaType, LibraryAvailability, LibrarySort
from xenon.gui.components.drop_overlay import DropOverlay
from xenon.gui.theme.tokens import Spacing, Dimensions
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.icons import get_icon, set_themed_icon
from xenon.features.library.application.service import LibraryIndexResult
from xenon.features.library.presentation.formatting import CATEGORY_LABELS, inventory_summary, technical_summary
from xenon.features.library.domain.preferences import (
    COLUMN_KEYS, DEFAULT_COLUMNS, MAX_COLUMN_WIDTH, MIN_COLUMN_WIDTH,
    DetailColumn, LibraryPreferences, LibraryView,
)
from xenon.features.library.presentation.model import HEADERS, LibraryResultModel, SORT_COLUMNS, TECHNICAL_COLUMNS
from xenon.features.library.presentation.grid_delegate import LibraryGridDelegate
from xenon.features.library.presentation.grid_view import LibraryGridView
from xenon.features.library.presentation.preview_controller import GridPreviewController
from xenon.features.library.presentation.filter_dialog import LibraryFilterDialog
from xenon.features.library.presentation.list_delegate import LibraryListDelegate
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone


from xenon.shared.media.handoff import (
    HandoffTarget, MediaBatchHandoff, MediaHandoff, validate_batch_handoff,
)
from xenon.shared.tasks.batches import MAX_BATCH_SIZE


class LibraryPage(WorkspacePage):
    handoff_requested = Signal(object)

    def __init__(self, service, event_bus, task_manager, parent=None, *, preferences_store=None,
                 preview_generator=None, preview_tools=None):
        super().__init__("Library", parent)
        self._service = service
        self._task_manager = task_manager
        self._task_id = None
        self._disposed = False
        self._updating_selection = False
        self._applying_columns = False
        self._extra_filters = LibraryFilters()
        self._query_error = False
        self._preview_controller = None
        self._preferences_store = preferences_store
        self._preferences = LibraryPreferences()
        preference_error = ""
        if preferences_store is not None:
            try:
                self._preferences = preferences_store.load()
            except ConfigurationError as error:
                preference_error = str(error)
        self._build_ui()
        if preview_generator is not None:
            self._preview_controller = GridPreviewController(
                self._grid, self._model, preview_generator, preview_tools, parent=self,
            )
            self._grid.preview_provider = self._preview_controller.preview_for
        self._thumbnail_option.setEnabled(self._preview_controller is not None)
        self._preference_timer = QTimer(self)
        self._preference_timer.setSingleShot(True)
        self._preference_timer.setInterval(250)
        self._preference_timer.timeout.connect(self._save_preferences)
        self._restore_preferences()
        self._preference_notice.set_feedback(preference_error, FeedbackTone.WARNING)
        self._preference_notice.setVisible(bool(preference_error))
        self._drop_overlay = DropOverlay(self, title="Import files", description="Drop files or folders to add them to the library.")
        self._subscriptions = (
            event_bus.subscribe(TaskFinished, self._finished),
            event_bus.subscribe(TaskProgressChanged, self._progress),
        )
        if self._preview_controller is not None:
            self._subscriptions += (event_bus.subscribe(FFmpegAvailabilityChanged, self._preview_tools_changed),)
        self._update_actions()

    def _build_ui(self):
        self.body.setSpacing(Spacing.LG)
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
        self._grid_button = QPushButton("Grid")
        self._view_buttons = QButtonGroup(self)
        for button, name, index in (
            (self._list_button, "view-list", 0),
            (self._details_button, "view-details", 1),
            (self._grid_button, "view-grid", 2),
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
        self._refresh_button = QPushButton("Refresh library")
        self._refresh_button.clicked.connect(self.refresh)
        inventory.header.addWidget(self._refresh_button)
        self._summary = workspace_label("", "secondary")
        self._summary.hide()
        summary_row = QHBoxLayout()
        summary_row.addWidget(self._summary, 1)
        summary_row.addWidget(self._columns_button)
        self._thumbnail_option = QCheckBox("Show media thumbnails")
        self._thumbnail_option.setToolTip("Generate local video frames, embedded audio artwork and still-image previews in Grid only.")
        self._thumbnail_option.toggled.connect(self._thumbnail_changed)
        self._thumbnail_option.hide()
        summary_row.addWidget(self._thumbnail_option)
        inventory.body.addLayout(summary_row)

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
        self._more_filters_button = QPushButton("More filters…")
        self._more_filters_button.clicked.connect(self._edit_filters)
        advanced.addWidget(self._more_filters_button)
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

        self._preference_notice = FeedbackLabel()
        self._preference_notice.setWordWrap(True)
        self._preference_notice.hide()
        inventory.body.addWidget(self._preference_notice)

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

        self._grid = LibraryGridView()
        self._grid.setObjectName("libraryGrid")
        self._grid.setAccessibleName("Library files, grid view")
        self._grid.setViewMode(QListView.ViewMode.IconMode)
        self._grid.setFlow(QListView.Flow.LeftToRight)
        self._grid.setWrapping(True)
        self._grid.setMovement(QListView.Movement.Static)
        self._grid.setResizeMode(QListView.ResizeMode.Adjust)
        self._grid.setUniformItemSizes(True)
        self._grid.setMouseTracking(True)
        self._grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._grid.setSelectionRectVisible(True)
        self._grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._grid.setItemDelegate(LibraryGridDelegate(self._grid))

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
        for view in (self._list, self._details, self._grid):
            view.setModel(self._model)
            view.setSelectionModel(self._selection)
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setIconSize(QSize(Dimensions.ICON_MEDIUM, Dimensions.ICON_MEDIUM))
            view.doubleClicked.connect(self._open_double_clicked)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda point, view=view: self._open_context_menu(view, point)
            )
            self._views.addWidget(view)
        self._list.setModelColumn(0)
        self._grid.setModelColumn(0)
        self._selection.selectionChanged.connect(self._selection_changed)

        header = self._details.horizontalHeader()
        header.setSectionsMovable(True)
        header.setSectionsClickable(True)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(MIN_COLUMN_WIDTH)
        header.setMaximumSectionSize(MAX_COLUMN_WIDTH)
        header.sectionClicked.connect(self._sort_details_column)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.setToolTip("Right-click a column header to choose visible columns or reset the layout.")
        header.customContextMenuRequested.connect(self._open_columns_menu)
        self._column_widths = {}
        self._apply_columns(DEFAULT_COLUMNS)
        self._update_sort_indicator()
        self._empty_state = workspace_label("Library not loaded yet.", "secondary")
        self._empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory.body.addWidget(self._empty_state, 1)
        inventory.body.addWidget(self._views, 1)
        self._views.hide()
        self._columns_button.hide()
        self.body.addWidget(inventory, 1)

        self._selected_section = WorkspaceSection("", framed=True)
        # Use the selected filename/count as the section heading, not a second
        # redundant heading above it. Keep the file view large, especially Grid.
        placeholder = self._selected_section.header.takeAt(0).widget()
        placeholder.hide()
        placeholder.deleteLater()
        self._selected_section.layout().setSpacing(Spacing.XS)
        self._selected_section.body.setSpacing(Spacing.XS)
        self._selected_name = workspace_label("", "subheading")
        self._selected_path = workspace_label("", "secondary")
        self._selected_technical = workspace_label("", "secondary")
        for label in (self._selected_name, self._selected_path, self._selected_technical):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._selected_name.setWordWrap(False)
        self._selected_section.header.addWidget(self._selected_name, 1)
        for label in (self._selected_path, self._selected_technical):
            self._selected_section.body.addWidget(label)
        self._selection_notice = FeedbackLabel()
        self._selection_notice.setWordWrap(True)
        self._selected_section.body.addWidget(self._selection_notice)
        self._inspect_button = QPushButton("Inspect")
        self._inspect_button.setProperty("primaryAction", True)
        self._convert_button = QPushButton("Convert")
        self._edit_button = QPushButton("Edit")
        self._remove_button = QPushButton("Remove from library")
        self._more_button = QPushButton("More…")
        self._more_button.setAccessibleName("More file actions")
        self._more_button.clicked.connect(self._open_selection_menu)
        self._inspect_button.clicked.connect(lambda: self._open_selected(HandoffTarget.INSPECT))
        self._convert_button.clicked.connect(
            lambda: self._open_selected(HandoffTarget.CONVERT)
        )
        self._edit_button.clicked.connect(lambda: self._open_selected(HandoffTarget.EDIT))
        self._remove_button.clicked.connect(self.remove_selected)
        for button in (self._inspect_button, self._convert_button, self._edit_button, self._remove_button, self._more_button):
            self._selected_section.header.addWidget(button)
        self.body.addWidget(self._selected_section)
        self._buttons = [self._import_files_button, self._import_folder_button, self._include_non_media,
                         self._refresh_button, self._remove_button]
        self._update_filter_controls()

    def _restore_preferences(self):
        preferences = self._preferences
        with QSignalBlocker(self._sort), QSignalBlocker(self._descending):
            self._sort.setCurrentIndex(self._sort.findData(preferences.sort))
            self._descending.setChecked(preferences.descending)
        self._apply_columns(preferences.columns)
        self._update_sort_indicator()
        index = (LibraryView.LIST, LibraryView.DETAILS, LibraryView.GRID).index(preferences.view)
        self._view_buttons.button(index).setChecked(True)
        self._views.setCurrentIndex(index)
        with QSignalBlocker(self._thumbnail_option):
            self._thumbnail_option.setChecked(preferences.thumbnails)
        self._grid.set_thumbnail_mode(preferences.thumbnails)
        self._thumbnail_option.setVisible(index == 2)
        header = self._details.horizontalHeader()
        header.sectionMoved.connect(self._schedule_preferences)
        header.sectionResized.connect(self._remember_column_width)

    def _apply_columns(self, columns):
        header = self._details.horizontalHeader()
        self._applying_columns = True
        try:
            for visual, column in enumerate(columns):
                logical = COLUMN_KEYS.index(column.key)
                header.moveSection(header.visualIndex(logical), visual)
                # Resize while visible; hidden sections report a width of zero.
                self._details.setColumnHidden(logical, False)
                self._details.setColumnWidth(logical, column.width)
                self._column_widths[logical] = column.width
                self._details.setColumnHidden(logical, not column.visible)
        finally:
            self._applying_columns = False
        self._sync_columns_button()

    def _remember_column_width(self, logical, _old, width):
        if not self._applying_columns and MIN_COLUMN_WIDTH <= width <= MAX_COLUMN_WIDTH:
            self._column_widths[logical] = width
            self._schedule_preferences()

    def _current_preferences(self):
        header = self._details.horizontalHeader()
        columns = tuple(
            DetailColumn(COLUMN_KEYS[logical], self._column_widths[logical],
                         not self._details.isColumnHidden(logical))
            for visual in range(len(COLUMN_KEYS))
            for logical in (header.logicalIndex(visual),)
        )
        return LibraryPreferences(
            view=(LibraryView.LIST, LibraryView.DETAILS, LibraryView.GRID)[self._views.currentIndex()],
            sort=self._sort.currentData(), descending=self._descending.isChecked(),
            thumbnails=self._thumbnail_option.isChecked(), columns=columns,
        )

    def _schedule_preferences(self, *_args):
        if (self._preferences_store is not None and not self._disposed
                and not self._applying_columns):
            self._preference_timer.start()

    def _save_preferences(self):
        if self._preferences_store is None:
            return
        preferences = self._current_preferences()
        if preferences == self._preferences:
            return
        try:
            self._preferences_store.save(preferences)
        except ConfigurationError as error:
            self._preference_notice.set_feedback(str(error), FeedbackTone.WARNING)
            self._preference_notice.show()
        else:
            self._preferences = preferences
            self._preference_notice.hide()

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
        self._thumbnail_option.setVisible(index == 2)
        current = self._selection.currentIndex()
        if current.isValid():
            # A Details cursor may be on a column that List does not display.
            current = current.siblingAtColumn(0)
            self._selection.setCurrentIndex(current, QItemSelectionModel.SelectionFlag.NoUpdate)
            self._views.currentWidget().scrollTo(current)
        self._sync_previews()
        self._schedule_preferences()

    def _thumbnail_changed(self, enabled):
        self._grid.set_thumbnail_mode(enabled)
        self._sync_previews()
        self._schedule_preferences()

    def _sync_previews(self):
        controller = self._preview_controller
        if controller is not None:
            controller.set_active(self._ready() and self.isVisible()
                                  and self._views.currentWidget() is self._grid
                                  and not self._views.isHidden()
                                  and self._thumbnail_option.isChecked())

    def _preview_tools_changed(self, _event):
        if self._preview_controller is not None:
            self._preview_controller.invalidate()

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "_views"):
            self._sync_previews()

    def hideEvent(self, event):
        if getattr(self, "_preview_controller", None) is not None:
            self._preview_controller.set_active(False)
        super().hideEvent(event)

    def shutdown_previews(self):
        if self._preview_controller is None:
            return True
        self._grid.preview_provider = None
        return self._preview_controller.shutdown()

    def _toggle_columns(self, expanded: bool) -> None:
        for column in TECHNICAL_COLUMNS:
            self._details.setColumnHidden(column, not expanded)
        self._sync_columns_button()
        self._schedule_preferences()

    def _sync_columns_button(self):
        visible = any(not self._details.isColumnHidden(col) for col in TECHNICAL_COLUMNS)
        with QSignalBlocker(self._columns_button):
            self._columns_button.setChecked(visible)
        self._columns_button.setText("Hide technical columns" if visible else "Show technical columns")

    def _set_column_visible(self, column, visible):
        if column == 0:
            return
        self._details.setColumnHidden(column, not visible)
        self._sync_columns_button()
        self._schedule_preferences()

    def _reset_columns(self):
        self._apply_columns(DEFAULT_COLUMNS)
        self._schedule_preferences()

    def _open_columns_menu(self, point):
        if self._disposed:
            return
        header = self._details.horizontalHeader()
        menu = QMenu(header)
        for logical, title in enumerate(HEADERS):
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(not self._details.isColumnHidden(logical))
            action.setEnabled(logical != 0)
            action.toggled.connect(lambda checked, col=logical: self._set_column_visible(col, checked))
        menu.addSeparator()
        menu.addAction("Reset columns").triggered.connect(self._reset_columns)
        menu.exec(header.viewport().mapToGlobal(point))
        menu.deleteLater()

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
            self._descending.isChecked(), self._extra_filters,
        )

    def _edit_filters(self):
        if self._disposed:
            return
        dialog = LibraryFilterDialog(self._extra_filters, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self._apply_extra_filters(dialog.filters)
        finally:
            dialog.deleteLater()

    def _apply_extra_filters(self, filters):
        if self._disposed or filters == self._extra_filters:
            return
        self._extra_filters = filters
        self._filter_changed()

    def _update_filter_controls(self):
        query = self._query()
        advanced = (
            query.availability is not LibraryAvailability.ALL
            or query.sort is not LibrarySort.NAME or query.descending
            or query.filters.active_count > 0
        )
        count = query.filters.active_count
        self._more_filters_button.setText(f"More filters ({count})…" if count else "More filters…")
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
        self._schedule_preferences()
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
        self._extra_filters = LibraryFilters()
        self._update_filter_controls()
        self._schedule_preferences()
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
        if self._preview_controller is not None:
            self._preview_controller.set_active(False)
        selected = {entry.path_key for entry in self._selected_entries()}
        current = self._model.entry_at(self._selection.currentIndex().row())
        current_key = current.path_key if current else None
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

    @staticmethod
    def _batch_conversion_error(entries) -> str:
        if len(entries) > MAX_BATCH_SIZE:
            return f"Batch conversion accepts at most {MAX_BATCH_SIZE} files. Reduce the selection."
        missing = sum(entry.missing for entry in entries)
        unsupported = sum(not entry.missing and not entry.can_convert for entry in entries)
        if missing or unsupported:
            reasons = []
            if missing:
                reasons.append(f"{missing} marked missing")
            if unsupported:
                reasons.append(f"{unsupported} unsupported or uninspected")
            return "Batch conversion requires available indexed audio/video files. Deselect " + " and ".join(reasons) + "."
        return ""

    def _update_actions(self):
        ready = self._ready()
        entries = self._selected_entries()
        for button in self._buttons:
            button.setEnabled(ready)
        self._remove_button.setEnabled(ready and bool(entries))
        self._more_button.setEnabled(not self._disposed and bool(entries))
        entry = entries[0] if len(entries) == 1 else None
        available = ready and entry is not None and not entry.missing
        self._inspect_button.setEnabled(available and entry.can_inspect)
        multi = len(entries) > 1
        batch_visible = multi and any(item.can_convert for item in entries)
        batch_error = self._batch_conversion_error(entries) if multi else ""
        self._convert_button.setText("Convert batch" if multi else "Convert")
        self._convert_button.setEnabled(
            ready and not batch_error if batch_visible else available and entry.can_convert
        )
        self._convert_button.setToolTip(
            batch_error or "Add selected files to the conversion batch."
            if batch_visible else ""
        )
        self._inspect_button.setVisible(entry is not None and entry.can_inspect)
        self._convert_button.setVisible(batch_visible or (entry is not None and entry.can_convert))
        self._edit_button.setVisible(entry is not None and entry.can_edit)
        self._edit_button.setEnabled(available and entry.can_edit)
        self._selected_section.setVisible(bool(entries))
        self._selected_name.setText(
            entry.path.name if entry else f"{len(entries)} files selected" if entries else ""
        )
        self._selected_name.setToolTip(self._selected_name.text())
        self._selected_path.setText(str(entry.path) if entry else "")
        self._selected_path.setVisible(entry is not None)
        technical = technical_summary(entry) if entry else ""
        self._selected_technical.setText(technical)
        self._selected_technical.setVisible(bool(technical))
        notice = (
            "Marked missing. Refresh the library to check whether the file is available."
            if entry and entry.missing else batch_error if batch_visible else ""
        )
        self._selection_notice.set_feedback(notice, FeedbackTone.WARNING)
        self._selection_notice.setVisible(bool(notice))
        self._update_filter_controls()
        self.setAcceptDrops(ready)
        self._sync_previews()

    def _selected_available_path(self, target=HandoffTarget.INSPECT):
        entries = self._selected_entries()
        if len(entries) != 1:
            return None
        entry = entries[0]
        if entry is None or entry.missing:
            return None
        supported = {HandoffTarget.INSPECT: entry.can_inspect, HandoffTarget.CONVERT: entry.can_convert,
                     HandoffTarget.EDIT: entry.can_edit}.get(target, False)
        return entry.path if supported else None

    def _open_double_clicked(self, index):
        if index.isValid() and (self._selection.isRowSelected(index.row(), index.parent())
                                or self._selection.isSelected(index)):
            self._open_selected(HandoffTarget.INSPECT)

    def copy_selected_paths(self):
        paths = self.selected_paths()
        if not self._disposed and paths:
            QApplication.clipboard().setText("\n".join(map(str, paths)))

    def show_in_folder(self):
        entries = self._selected_entries()
        if not self._ready() or len(entries) != 1 or entries[0].missing:
            return
        path = entries[0].path
        try:
            if not stat.S_ISREG(inspect_path(path).st_mode):
                raise ValidationError("Expected a regular file.")
            started, _ = QProcess.startDetached("explorer.exe", ["/select,", str(path)])
            if not started:
                raise OSError("Unable to launch File Explorer.")
        except (OSError, XenonError) as error:
            self.set_operation_error(f"Unable to show file in folder: {error}")
            return
        self.set_operation_error("")

    def _selection_menu(self):
        menu = QMenu(self)
        entries = self._selected_entries()
        single = entries[0] if len(entries) == 1 else None
        ready = self._ready()
        available = ready and single is not None and not single.missing
        def add_action(icon, label, callback, enabled):
            action = menu.addAction(get_icon(icon), label)
            action.triggered.connect(callback)
            action.setEnabled(enabled)
            return action

        if single is not None and single.can_inspect:
            add_action("inspect", "Inspect", self._inspect_button.click, available)
        if single is not None and single.can_convert:
            add_action("convert", "Convert", self._convert_button.click, available)
        elif len(entries) > 1 and any(entry.can_convert for entry in entries):
            error = self._batch_conversion_error(entries)
            paths = tuple(entry.path for entry in entries)
            action = add_action(
                "convert", "Convert batch", lambda: self._open_batch_selection(paths), ready and not error
            )
            if error:
                action.setToolTip(error)
        if single is not None and single.can_edit:
            add_action("edit", "Edit", self._edit_button.click, available)
        if menu.actions():
            menu.addSeparator()
        add_action("library", "Show in folder", self.show_in_folder, available)
        add_action("copy", "Copy path" if single else "Copy paths",
                   self.copy_selected_paths, bool(entries) and not self._disposed)
        menu.addSeparator()
        add_action("delete", "Remove from library", self.remove_selected, ready and bool(entries))
        return menu

    def _open_context_menu(self, view, point):
        if self._disposed:
            return
        index = view.indexAt(point)
        if not index.isValid():
            return
        # Right-clicking an unselected row selects it; selected rows retain a
        # multi-selection so copy and catalog removal apply to the whole set.
        if not self._selection.isSelected(index):
            flags = QItemSelectionModel.SelectionFlag
            self._selection.setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
        menu = self._selection_menu()
        menu.exec(view.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _open_selection_menu(self):
        if self._disposed or not self.selected_paths():
            return
        menu = self._selection_menu()
        menu.exec(self._more_button.mapToGlobal(self._more_button.rect().bottomLeft()))
        menu.deleteLater()

    def _set_feedback(self, message, tone=FeedbackTone.NEUTRAL, *, tooltip=""):
        self._query_error = False
        self._feedback.set_feedback(message, tone)
        self._feedback.setToolTip(tooltip)
        self._feedback.setVisible(bool(message))

    def set_operation_error(self, message):
        self._set_feedback(message, FeedbackTone.ERROR if message else FeedbackTone.NEUTRAL)

    def set_handoff_error(self, message: str) -> None:
        self.set_operation_error(message)

    def _open_batch_selection(self, expected_paths: tuple[Path, ...] | None = None):
        if not self._ready():
            return
        entries = self._selected_entries()
        paths = tuple(entry.path for entry in entries)
        if len(paths) < 2 or (expected_paths is not None and paths != expected_paths):
            self.set_operation_error("The library selection changed. Select the files again.")
            return
        error = self._batch_conversion_error(entries)
        if error:
            self.set_operation_error(error)
            return
        request = MediaBatchHandoff(paths, HandoffTarget.CONVERT)
        try:
            validate_batch_handoff(request)
        except (OSError, XenonError) as error:
            self.set_operation_error(str(error))
            return
        self.set_operation_error("")
        self.handoff_requested.emit(request)

    def _open_selected(self, target: HandoffTarget):
        if not self._ready():
            return
        if target is HandoffTarget.CONVERT and len(self._selected_entries()) > 1:
            self._open_batch_selection()
            return
        path = self._selected_available_path(target)
        if path is None:
            return
        try:
            if not stat.S_ISREG(inspect_path(path).st_mode):
                raise ValidationError("Expected a regular file.")
        except (OSError, XenonError) as error:
            self.set_operation_error(f"Unable to open media: {error}")
            return
        self.set_operation_error("")
        self.handoff_requested.emit(MediaHandoff(path, target))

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
            self._query_error = True
            self._replace_results(())
            self._summary.hide()
            self._views.hide()
            self._columns_button.hide()
            self._empty_state.setText("Unable to load library results.")
            self._empty_state.show()
            self._update_actions()
            return
        if self._query_error:
            self._query_error = False
            self._set_feedback("")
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
        if self._preview_controller is not None:
            # Explicit catalog refresh/import is also an opportunity to retry
            # missing artwork, failed decodes, or unavailable sources.
            self._preview_controller.invalidate()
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
        if self._disposed:
            return
        self._preference_timer.stop()
        self._save_preferences()
        self._disposed = True
        self.shutdown_previews()
        self._search_timer.stop()
        self._index_progress.hide()
        self._drop_overlay.deactivate()
        for control in (self._search, self._media_type, self._filters_button,
                        self._availability, self._sort, self._descending, self._columns_button,
                        self._more_filters_button, self._thumbnail_option,
                        self._list_button, self._details_button, self._grid_button):
            control.setEnabled(False)
        for subscription in self._subscriptions:
            subscription.cancel()
        self._update_actions()
