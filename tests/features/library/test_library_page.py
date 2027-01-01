from pathlib import Path
from unittest.mock import Mock
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, MediaBatchHandoff

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QMessageBox

from xenon.shared.errors import FileOperationError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskFinished, TaskProgressChanged
from xenon.features.library.domain.models import (
    LibraryEntry, LibraryStatistics, LibraryQuery, LibraryMediaType, LibraryAvailability, LibrarySort,
)
from xenon.shared.tasks.models import Task
from xenon.features.library.presentation.page import LibraryPage
from xenon.features.library.presentation.model import ENTRY_ROLE, TECHNICAL_COLUMNS
from xenon.features.library.application.service import LibraryIndexResult


@pytest.fixture
def context(qtbot):
    service = Mock()
    entry = LibraryEntry(Path('C:/Media/example.mp4'), 100, 123)
    service.query.return_value = (entry,)
    service.statistics.return_value = LibraryStatistics(1, 0, 100)
    bus = EventBus()
    manager = Mock()
    page = LibraryPage(service, bus, manager)
    qtbot.addWidget(page)
    yield page, service, bus, manager, entry
    page.dispose()



def select_entry(page, row=0, *, extend=False):
    index = page._model.index(row, 0)
    flags = QItemSelectionModel.SelectionFlag
    page._selection.select(index, (flags.Select if extend else flags.ClearAndSelect) | flags.Rows)
    page._selection.setCurrentIndex(index, flags.NoUpdate)
    return index


def test_inventory(context):
    page, service, _, _, entry = context
    page.reload()
    service.query.assert_called_once_with(LibraryQuery())
    assert page._model.index(0, 0).data() == entry.path.name
    assert not page._views.isHidden()
    assert page._empty_state.isHidden()
    assert page._selected_section.isHidden()
    assert all(page._details.isColumnHidden(col) for col in TECHNICAL_COLUMNS)
    assert page._model.index(0, 3).data() == "100 B"


def test_search(context):
    page, service, *_ = context
    page._search.setText('example')
    page.reload()
    assert service.query.call_args.args[0].search == 'example'


def test_import_completion(context):
    page, service, bus, manager, entry = context
    task = Task(name='Import media')
    service.submit_import.return_value = task
    manager.get.return_value = task
    page.import_paths((entry.path,))
    service.submit_import.assert_called_once_with(
        (entry.path,), include_non_media=False
    )
    assert not page._buttons[0].isEnabled()
    assert not page._index_progress.isHidden()
    bus.publish(TaskProgressChanged(task.id, 45))
    assert page._index_progress.value() == 45
    task.result = LibraryIndexResult(1, 0, 0, ())
    bus.publish(TaskFinished(task.id, 'COMPLETED'))
    assert page._buttons[0].isEnabled()
    assert page._model.rowCount() == 1
    assert page._index_progress.isHidden()
    assert page._feedback.property("textRole") == "success"


def test_folder_import_preference(context):
    page, service, _, _, entry = context
    assert not page._include_non_media.isChecked()
    page._include_non_media.setChecked(True)
    page.import_paths((entry.path.parent,))
    service.submit_import.assert_called_once_with(
        (entry.path.parent,), include_non_media=True
    )
    assert not page._include_non_media.isEnabled()


def test_non_media_selection_has_no_media_actions(context, tmp_path):
    page, service, *_ = context
    path = tmp_path / "notes.py"
    path.touch()
    service.query.return_value = (LibraryEntry(path, 0, 0),)
    page.reload()
    index = select_entry(page)
    assert index.siblingAtColumn(1).data() == "Code"
    assert not page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()
    assert page._inspect_button.isHidden()
    assert page._convert_button.isHidden()
    assert page._remove_button.isEnabled()
    callback = Mock()
    page.handoff_requested.connect(callback)
    page._list.doubleClicked.emit(index)
    callback.assert_not_called()


def test_inspected_image_has_no_conversion_action(context, tmp_path):
    page, service, *_ = context
    path = tmp_path / "cover.png"
    path.touch()
    service.query.return_value = (
        LibraryEntry(path, 0, 0, video_codec="png", width=32, height=32),
    )
    page.reload()
    select_entry(page)
    assert page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()


@pytest.mark.parametrize('confirmed', [True, False])
def test_remove(context, monkeypatch, confirmed):
    page, service, _, _, entry = context
    page.reload()
    select_entry(page)
    service.remove.return_value = 1
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes if confirmed else QMessageBox.StandardButton.No)
    page.remove_selected()
    if confirmed:
        service.remove.assert_called_once_with((entry.path,))
    else:
        service.remove.assert_not_called()


def test_dispose(context):
    page, service, *_ = context
    page.dispose()
    page.reload()
    service.query.assert_not_called()
    assert not any(s.active for s in page._subscriptions)


@pytest.mark.parametrize("action", ["inspect", "convert"])
def test_open_available(context, tmp_path, action):
    page, service, *_ = context
    path = tmp_path / "media.mp4"
    path.touch()
    service.query.return_value = (LibraryEntry(path, 0, 0, video_codec="h264"),)
    page.reload()
    select_entry(page)
    callback = Mock()
    page.handoff_requested.connect(callback)
    getattr(page, f"_{action}_button").click()
    callback.assert_called_once_with(MediaHandoff(path, HandoffTarget(action)))


@pytest.mark.parametrize("missing", [True, False])
def test_open_unavailable(context, tmp_path, missing):
    page, service, *_ = context
    path = tmp_path / "missing.mp4"
    service.query.return_value = (LibraryEntry(path, 0, 0, video_codec="h264", missing=missing),)
    page.reload()
    select_entry(page)
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert page._inspect_button.isEnabled() == (not missing)
    page._inspect_button.click()
    callback.assert_not_called()
    if not missing:
        assert "Unable to open media" in page._feedback.text()


def test_open_multiple(context):
    page, service, _, _, entry = context
    service.query.return_value = (entry, LibraryEntry(entry.path.with_name("other.mp4"), 0, 0))
    page.reload()
    page._list.selectAll()
    assert not page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()
    assert page._inspect_button.isHidden()
    assert page._convert_button.isHidden()
    assert page._remove_button.isEnabled()
    assert page._selected_name.text() == "2 files selected"


def test_reload_error_clears_old_tooltip(context):
    page, service, *_ = context
    page._feedback.setToolTip('old indexing failure')
    service.query.side_effect = FileOperationError('storage failed')
    page.reload()
    assert page._feedback.text() == 'storage failed'
    assert page._feedback.toolTip() == ''


def test_cancelled_index_reloads_inventory(context):
    page, service, bus, manager, entry = context
    task = Task(name='Import media')
    service.submit_import.return_value = task
    manager.get.return_value = task
    page.import_paths((entry.path,))
    bus.publish(TaskFinished(task.id, 'CANCELLED'))
    assert page._model.rowCount() == 1
    assert page._buttons[0].isEnabled()
    assert page._index_progress.isHidden()
    assert page._feedback.text() == "Indexing cancelled."


def test_double_click_dispatch(context, tmp_path):
    page, service, *_ = context
    path = tmp_path / 'media.mp4'
    path.touch()
    service.query.return_value = (LibraryEntry(path, 0, 0, video_codec="h264"),)
    page.reload()
    index = select_entry(page)
    callback = Mock()
    page.handoff_requested.connect(callback)
    page._list.doubleClicked.emit(index)
    callback.assert_called_once_with(MediaHandoff(path, HandoffTarget.INSPECT))


def test_filter_disclosure_and_reset(context):
    page, service, *_ = context
    assert page._advanced_filters.isHidden()
    assert not page._reset_filters_button.isEnabled()
    page._filters_button.click()
    assert not page._advanced_filters.isHidden()
    page._search.setText("example")
    page._media_type.setCurrentIndex(page._media_type.findData(LibraryMediaType.AUDIO))
    page._availability.setCurrentIndex(page._availability.findData(LibraryAvailability.MISSING))
    page._sort.setCurrentIndex(page._sort.findData(LibrarySort.DURATION))
    page._descending.setChecked(True)
    assert service.query.call_args.args[0] == LibraryQuery(
        "example", LibraryMediaType.AUDIO, LibraryAvailability.MISSING, LibrarySort.DURATION, True,
    )
    page._filters_button.click()
    assert page._advanced_filters.isHidden()
    assert "active" in page._filters_button.text()
    assert page._reset_filters_button.isEnabled()
    service.query.reset_mock()
    page._reset_filters_button.click()
    service.query.assert_called_once_with(LibraryQuery())
    assert not page._reset_filters_button.isEnabled()
    assert "active" not in page._filters_button.text()
    assert not page._search_timer.isActive()


def test_technical_columns_preserve_selection(context):
    page, service, _, _, entry = context
    entry = LibraryEntry(entry.path, 2048, 0, duration=91.25,
                         video_codec="h264", audio_codec="aac", width=1920, height=1080)
    service.query.return_value = (entry,)
    page.reload()
    index = select_entry(page)
    assert page._selected_path.text() == str(entry.path)
    assert "1920 × 1080" in page._selected_technical.text()
    assert "h264" in page._selected_technical.text()
    assert index.siblingAtColumn(1).data() == "Video"
    assert index.siblingAtColumn(2).data() == "1:31"
    assert index.siblingAtColumn(3).data() == "2.00 KiB"
    assert index.siblingAtColumn(2).data(Qt.ItemDataRole.ToolTipRole) == "91.25 seconds"
    page._details_button.click()
    page._columns_button.click()
    assert all(not page._details.isColumnHidden(col) for col in TECHNICAL_COLUMNS)
    assert page.selected_paths() == (entry.path,)
    page._columns_button.click()
    assert all(page._details.isColumnHidden(col) for col in TECHNICAL_COLUMNS)
    page.reload()
    assert page.selected_paths() == (entry.path,)
    assert not page._selected_section.isHidden()


def test_empty_and_filtered_states(context):
    page, service, *_ = context
    service.query.return_value = ()
    service.statistics.return_value = LibraryStatistics(0, 0, 0)
    page.reload()
    assert page._views.isHidden()
    assert not page._empty_state.isHidden()
    assert "empty" in page._empty_state.text()
    service.statistics.return_value = LibraryStatistics(1, 0, 100)
    page._search.setText("no results")
    page.reload()
    assert "No files match" in page._empty_state.text()
    assert page._reset_filters_button.isEnabled()


def test_missing_selection_explained(context):
    page, service, _, _, entry = context
    service.query.return_value = (LibraryEntry(entry.path, 0, 0, missing=True),)
    page.reload()
    select_entry(page)
    assert not page._selection_notice.isHidden()
    assert "Marked missing" in page._selection_notice.text()
    assert not page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()
    assert page._remove_button.isEnabled()


def test_index_failures_use_plain_text_feedback(context):
    page, service, bus, manager, entry = context
    task = Task(name="Import media")
    service.submit_import.return_value = task
    manager.get.return_value = task
    page.import_paths((entry.path,))
    task.result = LibraryIndexResult(0, 0, 0, ((entry.path, "<b>failed</b>"),))
    bus.publish(TaskFinished(task.id, "COMPLETED"))
    assert page._index_progress.isHidden()
    assert page._feedback.property("textRole") == "warning"
    assert "1 failure" in page._feedback.text()
    assert "&lt;b&gt;failed&lt;/b&gt;" in page._feedback.toolTip()



def test_list_and_details_share_order_selection_and_actions(context):
    page, service, _, _, entry = context
    second = LibraryEntry(entry.path.with_name("other.mp4"), 200, 0, video_codec="h264")
    service.query.return_value = (entry, second)
    page.reload()
    assert page._views.currentWidget() is page._list
    assert page._list_button.isChecked()
    assert page._columns_button.isHidden()
    assert page._list.model() is page._details.model() is page._model
    assert page._list.selectionModel() is page._details.selectionModel()
    assert page._model.index(1, 0).data(ENTRY_ROLE) == second
    assert not page._model.index(1, 0).data(Qt.ItemDataRole.DecorationRole).isNull()
    # List selection may consist of only its displayed column.
    page._selection.select(page._model.index(1, 0), QItemSelectionModel.SelectionFlag.ClearAndSelect)
    page._details_button.click()
    assert page._views.currentWidget() is page._details
    assert page._details_button.isChecked()
    assert not page._columns_button.isHidden()
    assert page.selected_paths() == (second.path,)
    assert page._selection.isRowSelected(1, page._model.index(1, 0).parent())
    assert page._inspect_button.isEnabled()
    assert page._convert_button.isEnabled()
    select_entry(page, 0, extend=True)
    page._list_button.click()
    assert page.selected_paths() == (entry.path, second.path)
    assert page._remove_button.isEnabled()
    assert not page._inspect_button.isEnabled()
    assert page._columns_button.isHidden()
    service.query.assert_called_once_with(LibraryQuery())


def test_reload_restores_canonical_paths_not_old_rows(context):
    page, service, _, _, entry = context
    second = LibraryEntry(entry.path.with_name("other.mp4"), 200, 0)
    service.query.return_value = (entry, second)
    page.reload()
    select_entry(page, 0)
    select_entry(page, 1, extend=True)
    changed = LibraryEntry(Path(str(second.path).upper()), 300, 0)
    service.query.return_value = (changed,)
    page.reload()
    assert page.selected_paths() == (changed.path,)
    assert page._selection.currentIndex().row() == 0
    assert page._selected_name.text() == changed.path.name
    service.query.return_value = ()
    page.reload()
    assert not page.selected_paths()
    assert page._selected_section.isHidden()


def test_details_header_sort_uses_query(context):
    page, service, *_ = context
    page.reload()
    page._details_button.click()
    header = page._details.horizontalHeader()
    service.query.reset_mock()
    header.sectionClicked.emit(3)
    service.query.assert_called_once_with(LibraryQuery(sort=LibrarySort.SIZE))
    assert header.sortIndicatorSection() == 3
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
    service.query.reset_mock()
    header.sectionClicked.emit(3)
    service.query.assert_called_once_with(LibraryQuery(sort=LibrarySort.SIZE, descending=True))
    assert header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
    service.query.reset_mock()
    header.sectionClicked.emit(1)
    service.query.assert_not_called()
    assert header.sortIndicatorSection() == 3
    page._reset_filters_button.click()
    assert header.sortIndicatorSection() == 0
    assert header.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder


def test_details_columns_and_model_roles(context):
    from datetime import datetime

    page, service, _, _, entry = context
    unknown = LibraryEntry(entry.path.with_name("unknown.xyz"), 1234,
                           1_700_000_000_000_000_000, missing=True)
    service.query.return_value = (unknown,)
    page.reload()
    model = page._model
    assert model.rowCount() == 1
    assert model.columnCount() == 9
    assert model.rowCount(model.index(0, 0)) == 0
    assert model.data(model.index(1, 0)) is None
    assert model.index(0, 1).data() == "Unknown"
    assert model.index(0, 4).data() == "Missing"
    assert model.index(0, 7).data() == str(unknown.path)
    assert model.index(0, 8).data() == datetime.fromtimestamp(
        1_700_000_000).strftime("%Y-%m-%d %H:%M")
    assert model.index(0, 3).data(Qt.ItemDataRole.ToolTipRole) == "1,234 bytes"
    assert "Missing" in model.index(0, 0).data(Qt.ItemDataRole.ToolTipRole)
    assert not model.index(0, 0).data(Qt.ItemDataRole.DecorationRole).isNull()
    assert model.index(0, 1).data(Qt.ItemDataRole.DecorationRole) is None
    assert not page._details.isColumnHidden(7)
    assert not page._details.isColumnHidden(8)
    assert page._details.horizontalHeader().sectionsMovable()


def test_grid_shares_results_and_selection(context):
    from xenon.features.library.presentation.model import GRID_ICON_ROLE

    page, service, _, _, entry = context
    entries = (entry, LibraryEntry(entry.path.with_name("notes.py"), 10, 0))
    service.query.return_value = entries
    page.reload()
    select_entry(page, 0)
    select_entry(page, 1, extend=True)
    page._grid_button.click()
    assert page._views.currentWidget() is page._grid
    assert page._grid.model() is page._model
    assert page._grid.selectionModel() is page._selection
    assert page.selected_paths() == tuple(record.path for record in entries)
    assert not page._model.index(1, 0).data(GRID_ICON_ROLE).isNull()
    assert page._columns_button.isHidden()
    page._details_button.click()
    assert page.selected_paths() == tuple(record.path for record in entries)
    page._list_button.click()
    assert page.selected_paths() == tuple(record.path for record in entries)
    service.query.assert_called_once_with(LibraryQuery())


def test_preferences_restore_view_sort_width_order_and_visibility(context, qtbot, tmp_path):
    from xenon.features.library.domain.preferences import LibraryView
    from xenon.features.library.persistence.preferences import LibraryPreferencesStore

    _, service, bus, manager, entry = context
    store = LibraryPreferencesStore(tmp_path / "library-preferences.json")
    page = LibraryPage(service, bus, manager, preferences_store=store)
    qtbot.addWidget(page)
    page.reload()
    page._details_button.click()
    header = page._details.horizontalHeader()
    header.moveSection(header.visualIndex(3), 1)
    page._details.setColumnWidth(3, 170)
    page._set_column_visible(3, False)
    page._set_column_visible(5, True)
    page._sort.setCurrentIndex(page._sort.findData(LibrarySort.SIZE))
    page._descending.setChecked(True)
    page._search.setText("session only")
    page._grid_button.click()
    page.dispose()  # flush pending debounce immediately on shutdown
    preferences = store.load()
    assert preferences.view is LibraryView.GRID
    assert preferences.sort is LibrarySort.SIZE and preferences.descending
    assert preferences.columns[1].key == "size"
    assert preferences.columns[1].width == 170 and not preferences.columns[1].visible

    reopened = LibraryPage(service, bus, manager, preferences_store=store)
    qtbot.addWidget(reopened)
    reopened.reload()
    assert reopened._views.currentWidget() is reopened._grid
    assert reopened._grid_button.isChecked()
    assert service.query.call_args.args[0] == LibraryQuery(sort=LibrarySort.SIZE, descending=True)
    header = reopened._details.horizontalHeader()
    assert header.visualIndex(3) == 1
    assert reopened._details.isColumnHidden(3)
    assert not reopened._details.isColumnHidden(5)
    reopened._set_column_visible(3, True)
    assert reopened._details.columnWidth(3) == 170
    assert not reopened._search.text()
    reopened._reset_columns()
    assert header.visualIndex(3) == 3
    assert reopened._details.columnWidth(3) == 118
    assert reopened._details.isColumnHidden(5)
    reopened.dispose()


def test_preference_failure_does_not_block_catalog(context, qtbot):
    from xenon.shared.errors import ConfigurationError

    _, service, bus, manager, _ = context
    store = Mock()
    store.load.side_effect = ConfigurationError("Unable to read Library preferences.")
    store.save.side_effect = ConfigurationError("Unable to save Library preferences.")
    page = LibraryPage(service, bus, manager, preferences_store=store)
    qtbot.addWidget(page)
    assert not page._preference_notice.isHidden()
    page.reload()
    assert page._model.rowCount() == 1
    page._grid_button.click()
    page._save_preferences()
    assert page._views.currentWidget() is page._grid
    assert "Unable to save" in page._preference_notice.text()
    page.dispose()


def test_copy_paths_including_missing(context, monkeypatch):
    from xenon.features.library.presentation import page as library_page

    page, service, _, _, entry = context
    missing = LibraryEntry(entry.path.with_name("missing.xyz"), 0, 0, missing=True)
    service.query.return_value = (entry, missing)
    page.reload()
    page._grid_button.click()
    select_entry(page, 0)
    select_entry(page, 1, extend=True)
    clipboard = Mock()
    monkeypatch.setattr(library_page.QApplication, "clipboard", lambda: clipboard)
    page.copy_selected_paths()
    clipboard.setText.assert_called_once_with(f"{entry.path}\n{missing.path}")
    menu = page._selection_menu()
    actions = {action.text(): action for action in menu.actions()}
    assert not actions["Show in folder"].isEnabled()
    assert actions["Copy paths"].isEnabled()
    assert actions["Remove from library"].isEnabled()
    menu.deleteLater()


def test_show_in_folder_revalidates_without_opening_file(context, tmp_path, monkeypatch):
    from xenon.features.library.presentation import page as library_page

    page, service, *_ = context
    path = tmp_path / "example.dll"
    path.touch()
    service.query.return_value = (LibraryEntry(path, 0, 0),)
    page.reload()
    select_entry(page)
    launcher = Mock(return_value=(True, 42))
    monkeypatch.setattr(library_page.QProcess, "startDetached", launcher)
    page.show_in_folder()
    launcher.assert_called_once_with("explorer.exe", ["/select,", str(path)])
    path.unlink()
    launcher.reset_mock()
    page.show_in_folder()
    launcher.assert_not_called()
    assert "Unable to show file in folder" in page._feedback.text()



def test_grid_icon_palette_tracks_light_and_dark(monkeypatch):
    from xenon.features.library.presentation import category_icons
    from xenon.gui.theme.tokens import colors_for
    from xenon.shared.appearance import Theme

    render = Mock()
    monkeypatch.setattr(category_icons, "get_icon", render)
    for category in LibraryMediaType:
        if category is LibraryMediaType.ALL:
            continue
        calls = {}
        for theme in Theme:
            monkeypatch.setattr(category_icons, "current_theme", lambda theme=theme: theme)
            for accent in (None, "#C76BE3"):
                monkeypatch.setattr(category_icons, "current_colors",
                                    lambda theme=theme, accent=accent: colors_for(theme, accent))
                category_icons.category_icon(category)
                calls[theme, accent] = render.call_args
                expected = "file" if category is LibraryMediaType.UNKNOWN else category.value
                assert render.call_args.args == (expected,)
                assert render.call_args.kwargs["preserve_selection_color"]
            # A custom accent must not change semantic category icon colors.
            assert calls[theme, None] == calls[theme, "#C76BE3"]
        assert calls[Theme.DARK, None].kwargs["color"] != calls[Theme.LIGHT, None].kwargs["color"]


def test_edit_action_requires_single_timed_media_selection(context, tmp_path):
    page, service, _, _, _ = context
    path = tmp_path / "source.mp4"
    path.write_bytes(b"synthetic")
    video = LibraryEntry(path, 9, 0, duration=2, video_codec="h264")
    image = LibraryEntry(tmp_path / "image.png", 10, 0, video_codec="png")
    service.query.return_value = (video, image)
    page.reload()
    select_entry(page, 0)
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert page._edit_button.isEnabled()
    menu = page._selection_menu()
    actions = [action for action in menu.actions() if action.text() == "Edit"]
    assert len(actions) == 1 and actions[0].isEnabled()
    actions[0].trigger()
    callback.assert_called_once_with(MediaHandoff(path, HandoffTarget.EDIT))
    menu.deleteLater()
    select_entry(page, 1, extend=True)
    assert not page._edit_button.isEnabled()
    select_entry(page, 1)
    assert page._edit_button.isHidden()
    callback.reset_mock()
    page._open_selected(HandoffTarget.EDIT)
    callback.assert_not_called()


def test_grid_context_actions_use_clicked_selection(context, qtbot, monkeypatch):
    page, service, _, _, entry = context
    entries = (
        entry, LibraryEntry(entry.path.with_name("other.mp4"), 10, 0),
        LibraryEntry(entry.path.with_name("document.txt"), 20, 0),
    )
    service.query.return_value = entries
    page.resize(1000, 680)
    page.reload()
    page._grid_button.click()
    page.show()
    qtbot.waitUntil(lambda: page._grid.visualRect(page._model.index(2, 0)).isValid())
    select_entry(page, 0)
    select_entry(page, 1, extend=True)
    menu = Mock()
    monkeypatch.setattr(page, "_selection_menu", lambda: menu)
    page._open_context_menu(page._grid, page._grid.visualRect(page._model.index(1, 0)).center())
    assert page.selected_paths() == (entries[0].path, entries[1].path)
    page._open_context_menu(page._grid, page._grid.visualRect(page._model.index(2, 0)).center())
    assert page.selected_paths() == (entries[2].path,)
    assert menu.exec.call_count == 2


def test_comprehensive_filters_are_shared_and_reset(context):
    from xenon.features.library.domain.models import LibraryFilters

    page, service, _, _, entry = context
    page.reload()
    select_entry(page)
    filters = LibraryFilters(extensions=(".mp4",), location="C:/Media", codecs=("h264",),
                             min_size=10, max_duration=60)
    page._apply_extra_filters(filters)
    assert service.query.call_args.args[0] == LibraryQuery(filters=filters)
    assert page.selected_paths() == (entry.path,)
    assert "active" in page._filters_button.text()
    assert "(5)" in page._more_filters_button.text()
    assert page._reset_filters_button.isEnabled()
    service.query.reset_mock()
    page._grid_button.click()
    page._details_button.click()
    page._list_button.click()
    service.query.assert_not_called()
    assert page._query().filters == filters
    page._reset_filters_button.click()
    service.query.assert_called_once_with(LibraryQuery())
    assert page._query().filters == LibraryFilters()
    assert "active" not in page._filters_button.text()


def test_filter_dialog_validates_before_applying(qtbot):
    from PySide6.QtWidgets import QDialog
    from xenon.features.library.domain.models import LibraryFilters
    from xenon.features.library.presentation.filter_dialog import LibraryFilterDialog

    original = LibraryFilters(extensions=(".mp4",))
    dialog = LibraryFilterDialog(original)
    qtbot.addWidget(dialog)
    dialog._fields["min_size"].setText("10 GiB")
    dialog._fields["max_size"].setText("1 MiB")
    dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.filters == original
    assert not dialog._feedback.isHidden()
    dialog._fields["min_size"].setText("1 MiB")
    dialog._fields["max_size"].setText("10 GiB")
    dialog._fields["codecs"].setText("aac, H264")
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.filters.min_size == 1024**2
    assert dialog.filters.max_size == 10 * 1024**3
    assert dialog.filters.codecs == ("aac", "h264")


def test_query_failure_clears_stale_selection_and_recovers(context):
    page, service, _, _, entry = context
    page.reload()
    select_entry(page)
    service.query.side_effect = FileOperationError("Storage failed")
    page.reload()
    assert not page.selected_paths()
    assert page._views.isHidden()
    assert not page._remove_button.isEnabled()
    assert page._empty_state.text() == "Unable to load library results."
    service.query.side_effect = None
    page.reload()
    assert page._model.rowCount() == 1
    assert not page._views.isHidden()
    assert page._feedback.isHidden()


def test_grid_fills_rows_and_keeps_keyboard_focus(context, qtbot):
    from xenon.features.library.presentation.grid_view import fitted_grid_size

    page, service, _, _, entry = context
    service.query.return_value = tuple(
        LibraryEntry(entry.path.with_name(f"file_{index}.mp4"), 100, 0) for index in range(90)
    )
    page.reload()
    page._grid_button.click()
    page.show()
    grid = page._grid
    for width in (800, 1224):
        page.resize(width, 680)
        qtbot.waitUntil(lambda: grid.gridSize() == fitted_grid_size(grid.available_tile_width()))
        def row_fills():
            rects = [grid.visualRect(page._model.index(i, 0)) for i in range(12)]
            first = rects[0]
            if not first.isValid():
                return False
            row = [rect for rect in rects if rect.top() == first.top() and rect.isValid()]
            remaining = grid.viewport().width() - (row[-1].right() + 1)
            return 0 <= remaining < 26
        qtbot.waitUntil(row_fills)
    # The no-scrollbar layout must not reserve a whole unused column either.
    service.query.return_value = service.query.return_value[:11]
    page.resize(1224, 900)
    page.reload()
    qtbot.waitUntil(lambda: grid.gridSize() == fitted_grid_size(grid.available_tile_width()))
    qtbot.waitUntil(row_fills)
    rect = grid.visualRect(page._model.index(0, 0))
    qtbot.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert not grid.keyboard_focus
    assert page.selected_paths() == (service.query.return_value[0].path,)
    qtbot.keyClick(grid, Qt.Key.Key_Right)
    assert grid.keyboard_focus
    assert page.selected_paths() == (service.query.return_value[1].path,)


@pytest.mark.parametrize("mode,key", [
    ("list", Qt.Key.Key_Down), ("details", Qt.Key.Key_Down), ("grid", Qt.Key.Key_Right),
])
def test_keyboard_multiselect_across_views(context, qtbot, mode, key):
    page, service, _, _, entry = context
    records = tuple(LibraryEntry(entry.path.with_name(f"file_{i}.mp4"), 100, 0) for i in range(5))
    service.query.return_value = records
    page.resize(1000, 720)
    page.reload()
    getattr(page, f"_{mode}_button").click()
    page.show()
    view = getattr(page, f"_{mode}")
    qtbot.waitUntil(lambda: view.visualRect(page._model.index(1, 0)).isValid())
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                     pos=view.visualRect(page._model.index(0, 0)).center())
    qtbot.keyClick(view, key, modifier=Qt.KeyboardModifier.ShiftModifier)
    assert page.selected_paths() == (records[0].path, records[1].path)
    qtbot.keyClick(view, Qt.Key.Key_A, modifier=Qt.KeyboardModifier.ControlModifier)
    assert page.selected_paths() == tuple(record.path for record in records)
    assert page._remove_button.isEnabled()
    assert not page._inspect_button.isEnabled()


def test_thumbnails_are_opt_in_visible_grid_only(context, qtbot, tmp_path):
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QAbstractItemView
    from xenon.features.library.persistence.preferences import LibraryPreferencesStore

    _, service, bus, manager, entry = context
    records = tuple(LibraryEntry(entry.path.with_name(f"video_{i}.mp4"), 100, 0) for i in range(90))
    service.query.return_value = records
    service.statistics.return_value = LibraryStatistics(len(records), 0, 9000)
    calls = []

    def generate(record, key, tools, cancelled):
        if cancelled():
            return None
        calls.append(record.path)
        image = QImage(128, 72, QImage.Format.Format_RGB32)
        image.fill(QColor("#77aaff"))
        return image

    store = LibraryPreferencesStore(tmp_path / "library-preferences.json")
    page = LibraryPage(service, bus, manager, preferences_store=store, preview_generator=generate)
    qtbot.addWidget(page)
    try:
        page.resize(1000, 720)
        page.reload()
        page.show()
        assert not page._thumbnail_option.isChecked()
        page._grid_button.click()
        assert not page._thumbnail_option.isHidden()
        qtbot.wait(180)
        assert not calls
        page._thumbnail_option.setChecked(True)
        grid = page._grid
        first = page._model.index(0, 0)
        grid.scrollTo(first, QAbstractItemView.ScrollHint.PositionAtTop)
        def visible_records():
            region = grid.viewport().visibleRegion()
            return tuple(record for row, record in enumerate(records)
                         if region.intersects(grid.visualRect(page._model.index(row, 0))))

        qtbot.waitUntil(lambda: bool(visible_records()))
        # Check an independently observed visible tile. Window clipping or
        # DPI differences must not turn an offscreen row into the test target.
        target = visible_records()[0]
        controller = page._preview_controller
        qtbot.waitUntil(lambda: controller.preview_for(target) is not None)
        assert 0 < len(calls) < len(records)
        assert all(path in {record.path for record in records} for path in calls)
        scheduler = controller._scheduler
        already_submitted = {future for future, _ in scheduler._running.values()}
        page._details_button.click()
        assert page._thumbnail_option.isHidden()
        assert page._thumbnail_option.isChecked()
        assert controller.preview_for(target) is None
        assert not controller._active
        assert not scheduler._wanted
        assert all(future in already_submitted and cancel.is_set()
                   for future, cancel in scheduler._running.values())
        # A previously admitted worker can enter/finish concurrently with
        # switching views. Drain those futures before counting invocations;
        # no new work or stale images may appear in Details or List.
        qtbot.waitUntil(lambda: all(future.done() for future in already_submitted))
        prior = len(calls)
        qtbot.wait(180)
        assert len(calls) == prior
        page._list_button.click()
        qtbot.wait(180)
        assert len(calls) == prior
        assert not scheduler._wanted
        assert not scheduler.results
        page.dispose()
        assert store.load().thumbnails
    finally:
        page.dispose()
        qtbot.waitUntil(page.shutdown_previews)


def test_preview_jobs_cancel_when_grid_hidden(context, qtbot):
    from threading import Event
    from time import sleep

    _, service, bus, manager, _ = context
    started = Event()
    stopped = Event()

    def generate(entry, key, tools, cancelled):
        started.set()
        try:
            while not cancelled():
                sleep(0.01)
        finally:
            stopped.set()
        return None

    page = LibraryPage(service, bus, manager, preview_generator=generate)
    qtbot.addWidget(page)
    try:
        page.resize(1000, 720)
        page.reload()
        page.show()
        page._grid_button.click()
        page._thumbnail_option.setChecked(True)
        qtbot.waitUntil(started.is_set)
        page.hide()
        qtbot.waitUntil(stopped.is_set)
        assert not page._preview_controller._active
    finally:
        page.dispose()
        qtbot.waitUntil(page.shutdown_previews)


def test_multi_convert_dispatch(context, tmp_path):
    page, service, *_ = context
    video, audio = tmp_path / "clip.mp4", tmp_path / "track.flac"
    video.touch()
    audio.touch()
    service.query.return_value = (
        LibraryEntry(video, 0, 0, video_codec="h264"),
        LibraryEntry(audio, 0, 0, audio_codec="flac"),
    )
    page.reload()
    select_entry(page, 1)
    select_entry(page, 0, extend=True)
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert page._convert_button.text() == "Convert batch"
    assert not page._convert_button.isHidden()
    assert page._convert_button.isEnabled()
    assert page._inspect_button.isHidden()
    assert page._edit_button.isHidden()
    page._details_button.click()
    page._convert_button.click()
    callback.assert_called_once_with(MediaBatchHandoff((video, audio), HandoffTarget.CONVERT))
    callback.reset_mock()
    menu = page._selection_menu()
    action = next(action for action in menu.actions() if action.text() == "Convert batch")
    action.trigger()
    callback.assert_called_once_with(MediaBatchHandoff((video, audio), HandoffTarget.CONVERT))
    callback.reset_mock()
    select_entry(page, 0)
    action.trigger()
    callback.assert_not_called()
    assert "selection changed" in page._feedback.text()
    assert page._convert_button.text() == "Convert"
    page._convert_button.click()
    callback.assert_called_once_with(MediaHandoff(video, HandoffTarget.CONVERT))


def test_mixed_batch_disabled(context, tmp_path):
    page, service, *_ = context
    valid = tmp_path / "clip.mp4"
    valid.touch()
    service.query.return_value = (
        LibraryEntry(valid, 0, 0, video_codec="h264"),
        LibraryEntry(tmp_path / "notes.txt", 0, 0),
        LibraryEntry(tmp_path / "missing.mp4", 0, 0, video_codec="h264", missing=True),
    )
    page.reload()
    page._list.selectAll()
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert not page._convert_button.isHidden()
    assert not page._convert_button.isEnabled()
    assert "1 marked missing" in page._selection_notice.text()
    assert "1 unsupported or uninspected" in page._selection_notice.text()
    menu = page._selection_menu()
    action = next(action for action in menu.actions() if action.text() == "Convert batch")
    assert not action.isEnabled()
    page._open_selected(HandoffTarget.CONVERT)
    callback.assert_not_called()
    assert "Deselect" in page._feedback.text()


def test_stale_batch_file_rejected(context, tmp_path):
    page, service, *_ = context
    first, second = tmp_path / "first.mp4", tmp_path / "second.mp4"
    first.touch()
    second.touch()
    service.query.return_value = tuple(
        LibraryEntry(path, 0, 0, video_codec="h264") for path in (first, second)
    )
    page.reload()
    page._list.selectAll()
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert page._convert_button.isEnabled()
    second.unlink()
    page._convert_button.click()
    callback.assert_not_called()
    assert second.name in page._feedback.text()


def test_batch_selection_limit(context, tmp_path):
    from xenon.shared.tasks.batches import MAX_BATCH_SIZE
    page, service, *_ = context
    service.query.return_value = tuple(
        LibraryEntry(tmp_path / f"{i}.mp4", 0, 0, video_codec="h264")
        for i in range(MAX_BATCH_SIZE + 1)
    )
    page.reload()
    page._list.selectAll()
    assert not page._convert_button.isHidden()
    assert not page._convert_button.isEnabled()
    assert str(MAX_BATCH_SIZE) in page._selection_notice.text()


def test_preview_visibility_resamples_after_delayed_layout(context, qtbot, monkeypatch):
    """A delayed Qt item layout need not change viewport geometry or scroll values."""
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QAbstractItemView
    from xenon.features.library.domain.previews import preview_key
    from xenon.features.library.presentation import preview_controller

    _, service, bus, manager, entry = context
    records = tuple(LibraryEntry(entry.path.with_name(f"video_{i}.mp4"), 100, 0) for i in range(90))
    service.query.return_value = records
    service.statistics.return_value = LibraryStatistics(len(records), 0, 9000)

    def generate(record, key, tools, cancelled):
        image = QImage(128, 72, QImage.Format.Format_RGB32)
        image.fill(QColor("#77aaff"))
        return image

    page = LibraryPage(service, bus, manager, preview_generator=generate)
    qtbot.addWidget(page)
    try:
        page.resize(1000, 720)
        page.reload()
        page.show()
        page._grid_button.click()
        page._thumbnail_option.setChecked(True)
        controller = page._preview_controller
        # Drive the controller explicitly so timer scheduling cannot hide a
        # missed visibility refresh. Wait only for the real grid geometry.
        controller._timer.stop()
        grid = page._grid
        first = page._model.index(0, 0)
        grid.scrollTo(first, QAbstractItemView.ScrollHint.PositionAtTop)
        qtbot.waitUntil(lambda: grid.viewport().visibleRegion().intersects(grid.visualRect(first)))
        actual_visible = preview_controller.visible_entries
        visible = actual_visible(grid, page._model)
        assert records[0] in visible and 2 <= len(visible) < len(records)
        samples = []

        def delayed_sample(grid, model):
            samples.append(1)
            if len(samples) == 1:
                return ()
            if len(samples) == 2:
                return (visible[1],)
            return actual_visible(grid, model)

        monkeypatch.setattr(preview_controller, "visible_entries", delayed_sample)
        controller.tick()
        assert len(samples) == 1
        assert not controller._scheduler._wanted
        controller.tick()
        assert len(samples) == 2
        assert set(controller._scheduler._wanted) == {preview_key(visible[1])}

        # A partial sample must also be corrected after layout settles, even
        # when the geometry-based cache key never changes.
        for _ in range(preview_controller.VISIBILITY_RESCAN_TICKS):
            controller.tick()
        assert len(samples) == 3
        assert set(controller._scheduler._wanted) == {preview_key(record) for record in visible}

        def preview_ready():
            controller.tick()
            return controller.preview_for(records[0]) is not None

        qtbot.waitUntil(preview_ready)
    finally:
        page.dispose()
        qtbot.waitUntil(page.shutdown_previews)
