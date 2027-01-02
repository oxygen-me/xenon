"""Tests for the torrent inventory workspace."""

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from xenon.features.torrents.domain.models import (
    TorrentFile, TorrentIdentity, TorrentMetadata, TorrentProgress,
    TorrentRequest, TorrentSource, TorrentSourceType, TorrentStatus,
    TorrentTransfer,
)
from xenon.features.torrents.presentation.page import TorrentPage


@pytest.fixture
def page(qtbot):
    widget = TorrentPage()
    qtbot.addWidget(widget)
    yield widget
    widget.dispose()


@pytest.fixture
def transfer(tmp_path):
    return TorrentTransfer(
        id="a" * 32,
        request=TorrentRequest(
            TorrentSource(TorrentSourceType.FILE, tmp_path / "example.torrent"),
            tmp_path / "downloads",
        ),
        metadata=TorrentMetadata(TorrentIdentity(v1="b" * 40), "example", (
            TorrentFile(0, Path("example.bin"), 2048),
        )),
        status=TorrentStatus.QUEUED,
        progress=TorrentProgress(total_bytes=2048),
    )


def test_initial_state(page):
    assert page._tree.topLevelItemCount() == 0
    assert page.selected_transfer is None
    assert page._summary.text() == "0 transfers"
    assert page._tree.isHidden()
    assert not page._empty_state.isHidden()
    assert page._selected_section.isHidden()


def test_inventory(page, transfer):
    page.set_transfers((transfer,))
    item = page._items[transfer.id]
    assert item.text(0) == "example"
    assert item.text(1) == "Ready to start"
    assert item.text(3) == "2.0 KiB"
    assert not page._tree.isHidden()
    assert page._empty_state.isHidden()
    assert page._summary.text() == "1 transfer"


def test_progress_preserves_row_and_selection(page, transfer):
    page.set_transfers((transfer,))
    item = page._items[transfer.id]
    page._tree.setCurrentItem(item)
    updated = replace(transfer, status=TorrentStatus.DOWNLOADING,
                      progress=replace(transfer.progress, downloaded_bytes=1024,
                                       download_rate=1024, peer_count=3))
    page.set_transfers((updated,))
    assert page._items[transfer.id] is item
    assert page.selected_transfer == updated
    assert item.text(2) == "50.0%"
    assert item.text(4) == "1.0 KiB/s"
    assert item.text(6) == "3"
    assert page._progress.value() == 50
    assert "1.0 KiB of 2.0 KiB" in page._progress_label.text()
    assert not page._selected_section.isHidden()


def test_removal_clears_selection(page, transfer):
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    page.set_transfers(())
    assert page.selected_transfer is None
    assert page._detail.isHidden()
    assert page._selected_section.isHidden()
    assert not page._items
    assert not page._empty_state.isHidden()


def test_error_is_plain_text(page, transfer):
    failed = replace(transfer, status=TorrentStatus.FAILED, error="<b>failure</b>")
    page.set_transfers((failed,))
    page._tree.setCurrentItem(page._items[failed.id])
    assert page._error_label.text() == failed.error
    assert page._error_label.textFormat() == Qt.TextFormat.PlainText
    assert not page._error_label.isHidden()


def test_metadata_pending(page, transfer):
    pending = replace(transfer, metadata=None, magnet_identity=transfer.identity,
                      status=TorrentStatus.FETCHING_METADATA, progress=TorrentProgress())
    page.set_transfers((pending,))
    assert page._items[pending.id].text(2) == "—"


def test_inactive_rates_hidden(page, transfer):
    paused = replace(transfer, status=TorrentStatus.PAUSED,
                     progress=replace(transfer.progress, download_rate=1024))
    page.set_transfers((paused,))
    assert page._items[paused.id].text(4) == "0 B/s"


def test_disposed_page_ignores_updates(page, transfer):
    page.dispose()
    page.set_transfers((transfer,))
    assert not page._items


def test_import_disabled_without_inspector(page):
    assert not page._add_button.isEnabled()


def test_import_preview(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    dialog = TorrentImportDialog(lambda path: transfer.metadata)
    qtbot.addWidget(dialog)
    dialog._source.setText(str(transfer.request.source.value))
    dialog.inspect_source()
    assert dialog._selected_indices() == (0,)
    assert dialog._size.text() == "1 of 1 files selected · 2.0 KiB"


def test_import_source_edit_invalidates_preview(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    dialog = TorrentImportDialog(lambda path: transfer.metadata)
    qtbot.addWidget(dialog)
    dialog._source.setText(str(transfer.request.source.value))
    dialog.inspect_source()
    dialog._source.setText("other.torrent")
    assert dialog._metadata is None
    assert dialog._files.topLevelItemCount() == 0
    dialog.accept()
    assert dialog.request is None


def test_import_magnet_disabled(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    dialog = TorrentImportDialog(lambda path: transfer.metadata)
    qtbot.addWidget(dialog)
    dialog._source.setText("magnet:?xt=urn:btih:" + "a" * 40)
    dialog.accept()
    assert dialog.request is None
    assert dialog._feedback.text() == "Magnet links are not enabled."


@pytest.mark.parametrize("status,enabled", [
    (TorrentStatus.QUEUED, {"start", "cancel", "remove"}),
    (TorrentStatus.FETCHING_METADATA, {"cancel", "remove"}),
    (TorrentStatus.CHECKING_FILES, {"pause", "cancel", "remove"}),
    (TorrentStatus.DOWNLOADING, {"pause", "cancel", "remove"}),
    (TorrentStatus.PAUSED, {"resume", "cancel", "remove"}),
    (TorrentStatus.COMPLETED, {"pause", "cancel", "remove"}),
    (TorrentStatus.SEEDING, {"pause", "cancel", "remove"}),
    (TorrentStatus.CANCELLED, {"remove"}),
    (TorrentStatus.FAILED, {"remove"}),
])
def test_action_availability(page, transfer, status, enabled):
    page.set_transfers((replace(transfer, status=status),))
    page._tree.setCurrentItem(page._items[transfer.id])
    assert {a for a, b in page._action_buttons.items() if b.isEnabled()} == enabled
    assert {a for a, b in page._action_buttons.items() if not b.isHidden()} == enabled


def test_action_dispatch(page, transfer, qtbot):
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    with qtbot.waitSignal(page.action_requested, timeout=1000) as signal:
        page._action_buttons["start"].click()
    assert signal.args == ["start", transfer.id]


def test_pending_action_blocks_dispatch(page, transfer):
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    calls = []
    page.action_requested.connect(lambda *args: calls.append(args))
    page.set_pending_actions(frozenset({transfer.id}))
    page.request_action("start")
    assert not calls
    assert not any(b.isEnabled() for b in page._action_buttons.values())
    assert not page._action_buttons["start"].isHidden()
    assert page._status_notice.text() == "Applying transfer action…"
    page.set_pending_actions(frozenset())
    assert page._action_buttons["start"].isEnabled()


@pytest.mark.parametrize("confirmed", [True, False])
def test_remove_confirmation(page, transfer, monkeypatch, confirmed):
    from PySide6.QtWidgets import QMessageBox
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    calls = []
    page.action_requested.connect(lambda *args: calls.append(args))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: (
        QMessageBox.StandardButton.Yes if confirmed else QMessageBox.StandardButton.No))
    page.request_action("remove")
    assert calls == ([("remove", transfer.id)] if confirmed else [])


def test_operation_error(page):
    page.set_operation_error("<b>error</b>")
    assert page._operation_error.text() == "<b>error</b>"
    assert page._operation_error.textFormat() == Qt.TextFormat.PlainText
    page.set_operation_error("")
    assert page._operation_error.isHidden()


def test_disposed_actions(page, transfer):
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    page.dispose()
    assert not any(b.isEnabled() for b in page._action_buttons.values())


def test_prefilled_import(qtbot, transfer):
    from unittest.mock import Mock
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    inspect = Mock(return_value=transfer.metadata)
    source = transfer.request.source.value
    dialog = TorrentImportDialog(inspect, initial_source=source)
    qtbot.addWidget(dialog)
    inspect.assert_called_once_with(source)
    assert dialog._selected_indices() == (0,)
    assert dialog.request is None


@pytest.mark.parametrize("kind", ["valid", "wrong_suffix", "multiple", "remote", "directory", "missing", "magnet"])
def test_torrent_drop(qtbot, tmp_path, monkeypatch, kind):
    from unittest.mock import Mock
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent
    widget = TorrentPage(inspect=Mock())
    qtbot.addWidget(widget)
    path = tmp_path / "example.TORRENT"
    path.touch()
    urls = [QUrl.fromLocalFile(str(path))]
    if kind == "wrong_suffix":
        path = tmp_path / "example.txt"
        path.touch()
        urls = [QUrl.fromLocalFile(str(path))]
    elif kind == "multiple":
        urls *= 2
    elif kind == "remote":
        urls = [QUrl("https://example.org/example.torrent")]
    elif kind == "directory":
        path.unlink()
        path.mkdir()
    elif kind == "missing":
        path.unlink()
    elif kind == "magnet":
        urls = [QUrl("magnet:?xt=urn:btih:" + "a" * 40)]
    mime = QMimeData()
    mime.setUrls(urls)
    event = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    open_import = Mock()
    monkeypatch.setattr(widget, "open_import", open_import)
    widget.dropEvent(event)
    assert event.isAccepted() == (kind == "valid")
    if kind == "valid":
        open_import.assert_called_once_with(path)
    else:
        open_import.assert_not_called()
    widget.dispose()


def test_disposed_drop_disabled(qtbot):
    widget = TorrentPage(inspect=lambda path: None)
    qtbot.addWidget(widget)
    assert widget.acceptDrops()
    widget.dispose()
    assert not widget.acceptDrops()


def test_magnet_requires_selection(page, transfer):
    request = replace(transfer.request, source=TorrentSource(
        TorrentSourceType.MAGNET, "magnet:?xt=urn:btih:" + "b" * 40))
    magnet = replace(transfer, request=request)
    page.set_transfers((magnet,))
    page._tree.setCurrentItem(page._items[magnet.id])
    assert page._select_button.isEnabled()
    assert not page._action_buttons["start"].isEnabled()
    assert not page._action_buttons["start"].isHidden()
    assert "Choose at least one file" in page._status_notice.text()
    page.set_transfers((replace(magnet, request=replace(request, selected_file_indices=(0,))),))
    assert page._action_buttons["start"].isEnabled()


def test_selection_dialog(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentSelectionDialog
    dialog = TorrentSelectionDialog(transfer)
    qtbot.addWidget(dialog)
    assert dialog._size.text() == "1 of 1 files selected · 2.0 KiB"
    item = dialog._files.topLevelItem(0)
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not dialog._confirm.isEnabled()
    dialog.accept()
    assert dialog.indices is None
    item.setCheckState(0, Qt.CheckState.Checked)
    dialog.accept()
    assert dialog.indices == (0,)


def test_magnet_import_enabled(qtbot, transfer, tmp_path):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    dialog = TorrentImportDialog(lambda path: transfer.metadata, allow_magnets=True)
    qtbot.addWidget(dialog)
    dialog._source.setText("magnet:?xt=urn:btih:" + "b" * 40)
    assert dialog._preview_button.isHidden()
    assert dialog._selection.isHidden()
    assert dialog._confirm.isEnabled()
    dialog._destination.setText(str(tmp_path))
    dialog.accept()
    assert dialog.request.source.source_type is TorrentSourceType.MAGNET
    assert dialog.request.selected_file_indices is None


@pytest.mark.parametrize("enabled", [True, False])
def test_magnet_text_drop(qtbot, monkeypatch, enabled):
    from unittest.mock import Mock
    from PySide6.QtCore import QMimeData, QPointF
    from PySide6.QtGui import QDropEvent

    widget = TorrentPage(inspect=Mock(), allow_magnets=enabled)
    qtbot.addWidget(widget)
    uri = "magnet:?xt=urn:btih:" + "a" * 40
    mime = QMimeData()
    mime.setText(uri)
    event = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    open_import = Mock()
    monkeypatch.setattr(widget, "open_import", open_import)
    widget.dropEvent(event)
    assert event.isAccepted() == enabled
    if enabled:
        open_import.assert_called_once_with(uri)
    else:
        open_import.assert_not_called()
    widget.dispose()



def test_inventory_details_disclosure_preserves_selection(page, transfer):
    page.set_transfers((transfer,))
    page._tree.setCurrentItem(page._items[transfer.id])
    assert all(page._tree.isColumnHidden(col) for col in (3, 6, 7))
    assert not page._tree.isColumnHidden(5)  # Upload rate remains visible.
    page._columns_button.click()
    assert all(not page._tree.isColumnHidden(col) for col in (3, 6, 7))
    assert page.selected_transfer == transfer
    assert page._columns_button.text() == "Hide details"
    page._columns_button.click()
    assert all(page._tree.isColumnHidden(col) for col in (3, 6, 7))
    assert page.selected_transfer == transfer


def test_import_file_selection_can_restore_all(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    metadata = replace(transfer.metadata, files=(
        TorrentFile(0, Path("a.bin"), 1024),
        TorrentFile(1, Path("b.bin"), 2048),
        TorrentFile(2, Path("padding"), 1024, is_padding=True),
    ))
    dialog = TorrentImportDialog(lambda path: metadata)
    qtbot.addWidget(dialog)
    dialog._source.setText(str(transfer.request.source.value))
    assert not dialog._confirm.isEnabled()
    assert dialog._selection.isHidden()
    dialog.inspect_source()
    assert not dialog._selection.isHidden()
    assert dialog._selection._details.isHidden()
    assert dialog._selected_indices() == (0, 1)
    assert dialog._size.text() == "2 of 2 files selected · 3.0 KiB"
    assert dialog._confirm.isEnabled()
    dialog._selection._toggle_button.click()
    assert not dialog._selection._details.isHidden()
    dialog._selection._clear_button.click()
    assert not dialog._confirm.isEnabled()
    assert not dialog._selection._warning.isHidden()
    dialog._selection._toggle_button.click()
    assert dialog._selection._details.isHidden()
    assert not dialog._selection._warning.isHidden()
    dialog._selection._toggle_button.click()
    dialog._selection._all_button.click()
    assert dialog._selected_indices() == (0, 1)
    assert dialog._confirm.isEnabled()
    assert dialog._selection._warning.isHidden()
    dialog._source.setText("other.torrent")
    assert dialog._selection.isHidden()
    assert not dialog._confirm.isEnabled()
    assert dialog._selected_indices() == ()


def test_selection_dialog_restores_original_partial_selection(qtbot, transfer):
    from xenon.features.torrents.presentation.import_dialog import TorrentSelectionDialog
    transfer = replace(
        transfer,
        metadata=replace(transfer.metadata, files=(
            TorrentFile(0, Path("a.bin"), 1024),
            TorrentFile(3, Path("b.bin"), 2048),
        )),
        request=replace(transfer.request, selected_file_indices=(3,)),
    )
    dialog = TorrentSelectionDialog(transfer)
    qtbot.addWidget(dialog)
    assert dialog._selected_indices() == (3,)
    assert dialog._size.text() == "1 of 2 files selected · 2.0 KiB"
    dialog._selection._all_button.click()
    dialog.accept()
    assert dialog.indices == (0, 3)


def test_preferred_torrent_folder_initializes_destination(qtbot, tmp_path):
    from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog
    folder = tmp_path / "transfers"
    dialog = TorrentImportDialog(lambda path: None, default_directory=folder)
    qtbot.addWidget(dialog)
    assert dialog._destination.text() == str(folder)
    assert not folder.exists()
