from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QMessageBox

from xenon.shared.errors import FileOperationError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskFinished, TaskProgressChanged
from xenon.features.library.domain.models import (
    LibraryEntry, LibraryStatistics, LibraryQuery, LibraryMediaType, LibraryAvailability, LibrarySort,
)
from xenon.shared.tasks.models import Task
from xenon.features.library.presentation.page import LibraryPage
from xenon.features.library.application.service import LibraryIndexResult


@pytest.fixture
def context(qtbot):
    service = Mock()
    entry = LibraryEntry(Path(r'C:\Media\example.mp4'), 100, 123)
    service.query.return_value = (entry,)
    service.statistics.return_value = LibraryStatistics(1, 0, 100)
    bus = EventBus()
    manager = Mock()
    page = LibraryPage(service, bus, manager)
    qtbot.addWidget(page)
    yield page, service, bus, manager, entry
    page.dispose()


def test_inventory(context):
    page, service, _, _, entry = context
    page.reload()
    service.query.assert_called_once_with(LibraryQuery())
    assert page._tree.topLevelItem(0).text(0) == entry.path.name
    assert not page._tree.isHidden()
    assert page._empty_state.isHidden()
    assert page._selected_section.isHidden()
    assert all(page._tree.isColumnHidden(col) for col in (5, 6, 7))
    assert page._tree.topLevelItem(0).text(3) == "100 B"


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
    assert page._tree.topLevelItemCount() == 1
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
    item = page._tree.topLevelItem(0)
    item.setSelected(True)
    assert item.text(1) == "Code"
    assert not page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()
    assert page._inspect_button.isHidden()
    assert page._convert_button.isHidden()
    assert page._remove_button.isEnabled()
    callback = Mock()
    page.inspect_requested.connect(callback)
    page._tree.itemDoubleClicked.emit(item, 0)
    callback.assert_not_called()


def test_inspected_image_has_no_conversion_action(context, tmp_path):
    page, service, *_ = context
    path = tmp_path / "cover.png"
    path.touch()
    service.query.return_value = (
        LibraryEntry(path, 0, 0, video_codec="png", width=32, height=32),
    )
    page.reload()
    page._tree.topLevelItem(0).setSelected(True)
    assert page._inspect_button.isEnabled()
    assert not page._convert_button.isEnabled()


@pytest.mark.parametrize('confirmed', [True, False])
def test_remove(context, monkeypatch, confirmed):
    page, service, _, _, entry = context
    page.reload()
    page._tree.topLevelItem(0).setSelected(True)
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
    page._tree.topLevelItem(0).setSelected(True)
    callback = Mock()
    getattr(page, f"{action}_requested").connect(callback)
    getattr(page, f"_{action}_button").click()
    callback.assert_called_once_with(path)


@pytest.mark.parametrize("missing", [True, False])
def test_open_unavailable(context, tmp_path, missing):
    page, service, *_ = context
    path = tmp_path / "missing.mp4"
    service.query.return_value = (LibraryEntry(path, 0, 0, video_codec="h264", missing=missing),)
    page.reload()
    page._tree.topLevelItem(0).setSelected(True)
    callback = Mock()
    page.inspect_requested.connect(callback)
    assert page._inspect_button.isEnabled() == (not missing)
    page._inspect_button.click()
    callback.assert_not_called()
    if not missing:
        assert "Unable to open media" in page._feedback.text()


def test_open_multiple(context):
    page, service, _, _, entry = context
    service.query.return_value = (entry, LibraryEntry(entry.path.with_name("other.mp4"), 0, 0))
    page.reload()
    page._tree.selectAll()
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
    assert page._tree.topLevelItemCount() == 1
    assert page._buttons[0].isEnabled()
    assert page._index_progress.isHidden()
    assert page._feedback.text() == "Indexing cancelled."


def test_double_click_dispatch(context, tmp_path):
    page, service, *_ = context
    path = tmp_path / 'media.mp4'
    path.touch()
    service.query.return_value = (LibraryEntry(path, 0, 0, video_codec="h264"),)
    page.reload()
    item = page._tree.topLevelItem(0)
    item.setSelected(True)
    callback = Mock()
    page.inspect_requested.connect(callback)
    page._tree.itemDoubleClicked.emit(item, 0)
    callback.assert_called_once_with(path)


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
    item = page._tree.topLevelItem(0)
    item.setSelected(True)
    assert page._selected_path.text() == str(entry.path)
    assert "1920 × 1080" in page._selected_technical.text()
    assert "h264" in page._selected_technical.text()
    assert item.text(1) == "Video"
    assert item.text(2) == "1:31"
    assert item.text(3) == "2.00 KiB"
    assert item.toolTip(2) == "91.25 seconds"
    page._columns_button.click()
    assert all(not page._tree.isColumnHidden(col) for col in (5, 6, 7))
    assert page.selected_paths() == (entry.path,)
    page._columns_button.click()
    assert all(page._tree.isColumnHidden(col) for col in (5, 6, 7))
    page.reload()
    assert page.selected_paths() == (entry.path,)
    assert not page._selected_section.isHidden()


def test_empty_and_filtered_states(context):
    page, service, *_ = context
    service.query.return_value = ()
    service.statistics.return_value = LibraryStatistics(0, 0, 0)
    page.reload()
    assert page._tree.isHidden()
    assert not page._empty_state.isHidden()
    assert "empty" in page._empty_state.text()
    service.statistics.return_value = LibraryStatistics(1, 0, 100)
    page._search.setText("no results")
    page.reload()
    assert "matches" in page._empty_state.text()
    assert page._reset_filters_button.isEnabled()


def test_missing_selection_explained(context):
    page, service, _, _, entry = context
    service.query.return_value = (LibraryEntry(entry.path, 0, 0, missing=True),)
    page.reload()
    page._tree.topLevelItem(0).setSelected(True)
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
