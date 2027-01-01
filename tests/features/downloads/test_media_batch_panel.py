"""Native Qt tests for inspected media batching."""

from threading import Event
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt

from xenon.features.downloads.adapters.ytdlp.engine import YtDlpEngine
from xenon.features.downloads.domain.models import DownloadResult
from xenon.features.downloads.domain.remote_media import RemoteFormat, RemoteMediaInfo
from xenon.features.downloads.execution.engine import DownloadEngine
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.presentation.page import DownloadPage
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import OperationCancelledError, ValidationError, YtDlpExtractionError
from xenon.shared.events.bus import EventBus
from xenon.shared.tasks.destinations import DestinationClaim


def info(url):
    return RemoteMediaInfo(url, "test", "Example", formats=(
        RemoteFormat(url.rsplit("/", 1)[-1], "mp4", video_codec="avc1",
                     audio_codec="mp4a.40.2", height=720),
    ))


@pytest.fixture
def workspace(qtbot, tmp_path):
    bus = EventBus()
    manager = TaskManager(bus, max_thread_count=2)
    extraction = Mock(spec=YtDlpEngine)
    extraction.extract.side_effect = lambda url, **kwargs: info(url)
    downloads = Mock(spec=DownloadEngine)
    release = Event()

    def download(request, *, is_cancelled, on_progress):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        request.output_path.write_bytes(b"media")
        return DownloadResult(request.url, request.output_path, 5, 0.01)

    downloads.download.side_effect = download
    extractor = RemoteExtractionService(extraction, manager)
    service = DownloadService(downloads, manager)
    page = DownloadPage(bus, manager, extractor, service)
    qtbot.addWidget(page)
    page.show()
    page._media_batch_button.click()
    panel = page._media_batch_panel
    panel._directory_field.setText(str(tmp_path.resolve()))
    try:
        yield page, panel, manager, extraction, downloads, release, extractor, service
    finally:
        release.set()
        page.dispose()
        assert manager.shutdown(timeout=5000)
        qtbot.waitUntil(lambda: all(manager.can_remove(task.id) for task in manager.get_all()), timeout=5000)
        page.close()


def wait_review(qtbot, panel):
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)


def test_inspect_review_and_submit_with_frozen_format_ids(workspace, qtbot, tmp_path):
    page, panel, manager, extraction, downloads, release, _, _ = workspace
    page.set_url("https://example.invalid/single")
    panel._links.setPlainText("https://example.invalid/first\ninvalid\nhttps://example.invalid/second")
    assert not manager.get_all()
    extraction.extract.assert_not_called()
    panel._inspect_button.click()
    wait_review(qtbot, panel)
    assert extraction.extract.call_count == 2
    downloads.download.assert_not_called()
    assert not manager.get_all()  # transient metadata tasks were released
    assert "Duplicate" in panel._table.item(0, panel.STATUS).text()
    panel._table.item(2, panel.NAME).setText("Second.mkv")
    panel._table.item(1, panel.USE).setCheckState(Qt.CheckState.Unchecked)
    assert panel._start_button.isEnabled()
    panel._refresh_button.click()
    assert panel._table.item(2, panel.NAME).text() == "Second.mkv"
    assert extraction.extract.call_count == 2
    page._media_single_button.click()
    assert page.url == "https://example.invalid/single"
    page._media_batch_button.click()
    panel._start_button.click()
    (batch,) = manager.get_all_batches()
    assert manager.batch_summary(batch.id).running == 1
    assert manager.batch_summary(batch.id).queued == 1
    page._media_single_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(batch.id).is_finished, timeout=5000)
    page._media_batch_button.click()
    assert panel._table.item(0, panel.STATUS).text() == "Completed"
    assert panel._table.item(2, panel.STATUS).text() == "Completed"
    assert panel._progress.value() == 2
    assert [call.args[0].format_ids for call in downloads.download.call_args_list] == [("first",), ("second",)]
    assert (tmp_path / "Example.mp4").read_bytes() == b"media"
    assert (tmp_path / "Second.mkv").read_bytes() == b"media"


def test_failed_inspection_can_retry_without_reinspecting_success(workspace, qtbot):
    _, panel, manager, extraction, _, _, _, _ = workspace
    def extract(url, **kwargs):
        if url.endswith("/second"):
            raise YtDlpExtractionError("Failed inspection")
        return info(url)
    extraction.extract.side_effect = extract
    panel._links.setPlainText("https://example.invalid/first\nhttps://example.invalid/second")
    panel._inspect_button.click()
    wait_review(qtbot, panel)
    assert "failed" in panel._table.item(1, panel.STATUS).text()
    assert not panel._start_button.isEnabled()
    panel._table.item(0, panel.NAME).setText("First.mp4")
    extraction.extract.side_effect = lambda url, **kwargs: info(url)
    panel._inspect_button.click()
    wait_review(qtbot, panel)
    assert extraction.extract.call_count == 3
    assert panel._table.item(0, panel.NAME).text() == "First.mp4"
    assert panel._start_button.isEnabled()
    assert not manager.get_all()
    panel._links.appendPlainText("https://example.invalid/third")
    assert panel._review_section.isHidden()
    assert not panel._start_button.isEnabled()


def test_cancel_inspection_cancels_queued_and_running(workspace, qtbot):
    _, panel, manager, extraction, downloads, release, _, _ = workspace
    def extract(url, *, is_cancelled):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        return info(url)
    extraction.extract.side_effect = extract
    panel._links.setPlainText("\n".join(f"https://example.invalid/{index}" for index in range(4)))
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: extraction.extract.call_count == 2, timeout=5000)
    panel._cancel_inspection_button.click()
    release.set()
    wait_review(qtbot, panel)
    assert extraction.extract.call_count == 2
    assert not manager.get_all()
    assert all(panel._table.item(row, panel.STATUS).text() == "Inspection cancelled" for row in range(4))
    assert panel._inspect_button.isEnabled()
    assert not panel._start_button.isEnabled()
    downloads.download.assert_not_called()


def test_overwrite_consent_and_policy_changes(workspace, qtbot, tmp_path):
    _, panel, manager, extraction, downloads, _, _, _ = workspace
    target = tmp_path / "Example.mp4"
    target.write_bytes(b"original")
    panel._links.setPlainText("https://example.invalid/first")
    panel._inspect_button.click()
    wait_review(qtbot, panel)
    panel._table.item(0, panel.REPLACE).setCheckState(Qt.CheckState.Checked)
    assert panel._start_button.isEnabled()
    target.write_bytes(b"changed")
    panel._start_button.click()
    assert not panel._start_button.isEnabled()
    assert panel._table.item(0, panel.REPLACE).checkState() == Qt.CheckState.Unchecked
    assert not manager.get_all()
    downloads.download.assert_not_called()
    panel._container_combo.setCurrentIndex(panel._container_combo.findData(".webm"))
    assert not panel._start_button.isEnabled()
    assert "compatible" in panel._table.item(0, panel.STATUS).text()
    panel._container_combo.setCurrentIndex(panel._container_combo.findData(".mkv"))
    assert panel._start_button.isEnabled()
    assert extraction.extract.call_count == 1


def test_cancel_download_batch_does_not_admit_remaining_members(workspace, qtbot):
    _, panel, manager, _, downloads, release, _, _ = workspace
    panel._links.setPlainText("https://example.invalid/first\nhttps://example.invalid/second")
    panel._inspect_button.click()
    wait_review(qtbot, panel)
    panel._table.item(1, panel.NAME).setText("Second.mp4")
    panel._start_button.click()
    (batch,) = manager.get_all_batches()
    qtbot.waitUntil(lambda: downloads.download.call_count == 1, timeout=5000)
    panel._cancel_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(batch.id).is_finished, timeout=5000)
    assert manager.batch_summary(batch.id).cancelled == 2
    assert downloads.download.call_count == 1
    assert panel._progress.value() == 2


def test_inspection_batch_invalid_input_is_atomic(workspace):
    _, _, manager, extraction, _, _, extractor, _ = workspace
    with pytest.raises(ValidationError):
        extractor.submit_batch(("https://example.invalid/first", "invalid"))
    assert not manager.get_all()
    extraction.extract.assert_not_called()


def test_reviewed_media_destination_checked_at_admission(workspace, tmp_path):
    from xenon.features.downloads.domain.models import DownloadRequest
    _, _, manager, _, downloads, _, _, service = workspace
    target = tmp_path.resolve() / "Example.mp4"
    target.write_bytes(b"old")
    claim = DestinationClaim.capture(target)
    target.write_bytes(b"changed external file")
    with pytest.raises(ValidationError):
        service.submit_batch((DownloadRequest("https://example.invalid/first", target, overwrite=True),),
                             reviewed_destinations=(claim,))
    assert not manager.get_all()
    downloads.download.assert_not_called()


def test_dispose_during_inspection_releases_transient_tasks(workspace, qtbot):
    page, panel, manager, extraction, _, release, _, _ = workspace
    def extract(url, *, is_cancelled):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        return info(url)
    extraction.extract.side_effect = extract
    panel._links.setPlainText("https://example.invalid/first\nhttps://example.invalid/second")
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: extraction.extract.call_count == 2, timeout=5000)
    page.dispose()
    release.set()
    wait_review(qtbot, panel)
    assert not manager.get_all()
    assert not panel._subscriptions
