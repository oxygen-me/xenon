"""Batch review, submission and cancellation through the Direct download UI."""

from threading import Event
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt

from xenon.features.downloads.domain.direct import DirectDownloadResult
from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.presentation.direct_panel import DirectDownloadPanel
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import OperationCancelledError, ValidationError
from xenon.shared.events.bus import EventBus
from xenon.shared.tasks.destinations import DestinationClaim
from xenon.shared.tasks.preferences import SchedulingPreferences


@pytest.fixture
def workspace(qtbot, tmp_path):
    bus = EventBus()
    manager = TaskManager(bus, preferences=SchedulingPreferences(max_concurrent_downloads=1))
    engine = Mock(spec=DirectDownloadEngine)
    engine.list_retained.return_value = ()
    release = Event()

    def download(request, *, is_cancelled, on_progress):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        request.output_path.write_bytes(b"data")
        return DirectDownloadResult(request.output_path, 4, 0.01)

    engine.download.side_effect = download
    service = DirectDownloadService(engine, manager)
    panel = DirectDownloadPanel(bus, manager, service)
    qtbot.addWidget(panel)
    panel.show()
    panel._batch_mode_button.click()
    batch = panel._batch_panel
    batch._directory_field.setText(str(tmp_path.resolve()))
    try:
        yield panel, batch, manager, engine, release, service
    finally:
        release.set()
        panel.dispose()
        assert manager.shutdown(timeout=5000)
        qtbot.waitUntil(lambda: all(manager.can_remove(task.id) for task in manager.get_all()), timeout=5000)


def test_review_edit_exclude_and_submit(workspace, qtbot, tmp_path):
    panel, batch, manager, engine, release, _ = workspace
    panel._url_field.setText("https://example.invalid/single.txt")
    batch._links.setPlainText("https://example.invalid/file.txt\nhttp://other.invalid/FILE.txt\ninvalid")
    batch._review_button.click()
    assert not batch._start_button.isEnabled()
    assert not manager.get_all()
    engine.download.assert_not_called()
    assert "Duplicate" in batch._table.item(0, batch.STATUS).text()
    batch._table.item(1, batch.NAME).setText("other.txt")
    batch._table.item(1, batch.HTTP).setCheckState(Qt.CheckState.Checked)
    batch._table.item(2, batch.USE).setCheckState(Qt.CheckState.Unchecked)
    assert batch._start_button.isEnabled()
    panel._single_mode_button.click()
    assert panel._url_field.text() == "https://example.invalid/single.txt"
    panel._batch_mode_button.click()
    assert batch._table.item(1, batch.NAME).text() == "other.txt"
    batch._start_button.click()
    (registered,) = manager.get_all_batches()
    assert manager.batch_summary(registered.id).running == 1
    assert manager.batch_summary(registered.id).queued == 1
    assert batch._cancel_button.isEnabled()
    assert not batch._links.isEnabled()
    panel._single_mode_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(registered.id).is_finished, timeout=5000)
    panel._batch_mode_button.click()
    assert batch._progress.value() == 2
    assert batch._table.item(0, batch.STATUS).text() == "Completed"
    assert batch._table.item(1, batch.STATUS).text() == "Completed"
    assert batch._table.item(2, batch.STATUS).text() == "Excluded"
    assert (tmp_path / "file.txt").read_bytes() == b"data"
    assert (tmp_path / "other.txt").read_bytes() == b"data"
    assert batch._links.isEnabled()
    assert not batch._start_button.isEnabled()


def test_cancel_does_not_admit_waiting_members(workspace, qtbot):
    _, batch, manager, engine, release, _ = workspace
    batch._links.setPlainText("https://example.invalid/one\nhttps://example.invalid/two")
    batch._review_button.click()
    batch._start_button.click()
    (registered,) = manager.get_all_batches()
    # Wait until the fake engine is actually running, not just admitted.
    qtbot.waitUntil(lambda: engine.download.call_count == 1, timeout=5000)
    batch._cancel_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(registered.id).is_finished, timeout=5000)
    assert manager.batch_summary(registered.id).cancelled == 2
    assert engine.download.call_count == 1
    assert batch._progress.value() == 2
    assert not batch._active


def test_stale_overwrite_permission_requires_new_review(workspace, tmp_path):
    _, batch, manager, engine, _, _ = workspace
    path = tmp_path / "existing"
    path.write_bytes(b"original")
    batch._links.setPlainText("https://example.invalid/existing")
    batch._review_button.click()
    assert not batch._start_button.isEnabled()
    batch._table.item(0, batch.REPLACE).setCheckState(Qt.CheckState.Checked)
    assert batch._start_button.isEnabled()
    path.write_bytes(b"changed externally")
    batch._start_button.click()
    assert not batch._start_button.isEnabled()
    assert batch._table.item(0, batch.REPLACE).checkState() == Qt.CheckState.Unchecked
    assert not manager.get_all()
    engine.download.assert_not_called()
    assert path.read_bytes() == b"changed externally"


def test_reviewed_snapshot_checked_at_atomic_admission(workspace, tmp_path):
    from xenon.features.downloads.domain.direct import DirectDownloadRequest

    _, _, manager, engine, _, service = workspace
    path = tmp_path.resolve() / "existing"
    path.write_bytes(b"old")
    claim = DestinationClaim.capture(path)
    path.write_bytes(b"new version")
    with pytest.raises(ValidationError):
        service.submit_batch(
            (DirectDownloadRequest("https://example.invalid/existing", path, overwrite=True),),
            reviewed_destinations=(claim,),
        )
    assert not manager.get_all()
    engine.download.assert_not_called()


def test_refresh_preserves_edits_but_changed_input_invalidates_review(workspace):
    _, batch, manager, _, _, _ = workspace
    batch._links.setPlainText("https://example.invalid/file")
    batch._review_button.click()
    batch._table.item(0, batch.NAME).setText("renamed")
    batch._review_button.click()
    assert batch._table.item(0, batch.NAME).text() == "renamed"
    assert batch._start_button.isEnabled()
    batch._links.appendPlainText("https://example.invalid/other")
    assert batch._review_section.isHidden()
    batch.start_batch()
    assert not manager.get_all()
    batch._review_button.click()
    assert batch._table.rowCount() == 2
    assert batch._table.item(0, batch.NAME).text() == "file"
