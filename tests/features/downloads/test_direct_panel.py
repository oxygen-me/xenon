"""Native Qt regression checks for the direct-file mode."""

from threading import Event
from unittest.mock import Mock

import pytest

from xenon.application.dependencies.availability import FFmpegAvailability, YtDlpAvailability
from xenon.features.downloads.adapters.http.transport import resource_key
from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.presentation.page import DownloadPage
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
from xenon.shared.tasks.models import TaskStatus


_URL = "https://example.invalid/file.txt"


class _Response:
    def __init__(self, data, *, total=None, blocked=None, release=None):
        self._chunks = iter(data)
        self.total_bytes = total
        self.etag = '"revision-1"'
        self.resource_key = resource_key(_URL)
        self._blocked = blocked
        self._release = release
        self._reads = 0

    def read(self, size):
        self._reads += 1
        if self._reads == 2 and self._blocked is not None:
            self._blocked.set()
            assert self._release.wait(5)
        return next(self._chunks, b"")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


@pytest.fixture
def workspace(qtbot, tmp_path):
    bus = EventBus()
    manager = TaskManager(bus, max_thread_count=2)
    transport = Mock()
    engine = DirectDownloadEngine(transport, DirectResumeStore(tmp_path / "recovery"))
    service = DirectDownloadService(engine, manager)
    page = DownloadPage(
        event_bus=bus, task_manager=manager,
        extraction_service=Mock(spec=RemoteExtractionService),
        download_service=Mock(spec=DownloadService),
        direct_download_service=service,
        ffmpeg_availability_service=Mock(availability=FFmpegAvailability()),
        ytdlp_availability_service=Mock(availability=YtDlpAvailability()),
    )
    qtbot.addWidget(page)
    page.show()
    panel = page._direct_panel
    panel._directory_field.setText(str(tmp_path.resolve()))
    release = Event()
    try:
        yield page, panel, manager, transport, service, release
    finally:
        page.dispose()
        release.set()
        assert manager.shutdown(timeout=5000)
        qtbot.waitUntil(lambda: all(manager.can_remove(task.id) for task in manager.get_all()), timeout=5000)


def test_media_default_separate_inputs_and_unavailable_tools(workspace):
    page, panel, _, _, _, _ = workspace
    assert page._media_mode_button.isChecked()
    assert not page._media_workspace.isHidden()
    assert panel.isHidden()
    page.set_url("https://example.invalid/media")
    assert not page.extraction_dependencies_ready

    page._direct_mode_button.click()
    assert page._media_workspace.isHidden()
    assert not panel.isHidden()
    panel._url_field.setText(_URL)
    assert panel._filename_field.text() == "file.txt"
    assert panel._start_button.isEnabled()

    page._media_mode_button.click()
    assert page.url == "https://example.invalid/media"
    page._direct_mode_button.click()
    assert panel._url_field.text() == _URL


def test_http_consent_is_per_url(workspace):
    page, panel, _, _, _, _ = workspace
    page._direct_mode_button.click()
    panel._url_field.setText("http://127.0.0.1/file.txt")
    assert not panel._http_checkbox.isHidden()
    assert not panel._start_button.isEnabled()
    panel._http_checkbox.setChecked(True)
    assert panel._start_button.isEnabled()
    panel._url_field.setText("http://127.0.0.1/other.txt")
    assert not panel._http_checkbox.isChecked()
    assert not panel._start_button.isEnabled()
    assert panel._filename_field.text() == "other.txt"


def test_mode_switch_cancel_and_resume_through_shared_tasks(workspace, qtbot, tmp_path):
    page, panel, manager, transport, service, release = workspace
    blocked = Event()
    transport.open.return_value = _Response(
        [b"first", b"second"], blocked=blocked, release=release,
    )
    page._direct_mode_button.click()
    panel._url_field.setText(_URL)
    panel._start_button.click()
    qtbot.waitUntil(blocked.is_set, timeout=5000)
    task = panel._task
    assert task is not None
    assert task.status == TaskStatus.RUNNING
    assert panel._progress.maximum() == 0

    # Hiding the Direct panel must not cancel its task.
    page._media_mode_button.click()
    assert task.status == TaskStatus.RUNNING
    page._direct_mode_button.click()
    panel._cancel_button.click()
    release.set()
    qtbot.waitUntil(lambda: not panel.is_downloading, timeout=5000)
    assert task.status == TaskStatus.CANCELLED
    destination = tmp_path.resolve() / "file.txt"
    assert not destination.exists()
    assert service.retained(destination).condition.offset == 5
    assert panel._retained_combo.count() == 1

    panel._use_retained_button.click()
    assert panel._start_button.text() == "Resume download"
    transport.open.return_value = _Response([b"second"], total=11)
    panel._start_button.click()
    qtbot.waitUntil(lambda: panel.download_result is not None, timeout=5000)
    assert destination.read_bytes() == b"firstsecond"
    assert panel.download_result.output_size == 11
    assert service.retained(destination) is None
    assert not panel._result_section.isHidden()
    assert panel._retained_combo.count() == 0
    assert len(manager.get_all()) == 2


@pytest.mark.parametrize("name, inspect, convert", [
    ("file.mp4", True, True), ("file.png", True, False),
    ("file.txt", False, False), ("file.ts", False, False),
])
def test_direct_completed_file_handoff(workspace, qtbot, tmp_path, name, inspect, convert):
    from xenon.shared.media.handoff import HandoffTarget, MediaHandoff
    page, panel, manager, transport, _, _ = workspace
    transport.open.return_value = _Response([b"test"], total=4)
    page._direct_mode_button.click()
    panel._url_field.setText(_URL)
    panel._filename_field.setText(name)
    callback = Mock()
    page.direct_handoff_requested.connect(callback)
    assert not panel._inspect_button.isEnabled()
    assert not panel._convert_button.isEnabled()
    assert not panel._edit_button.isEnabled()
    panel._start_button.click()
    qtbot.waitUntil(lambda: not panel.is_downloading, timeout=5000)
    assert panel.download_result is not None
    assert panel._inspect_button.isEnabled() == inspect
    assert panel._convert_button.isEnabled() == convert
    assert panel._edit_button.isEnabled() == convert
    panel._inspect_button.click()
    panel._convert_button.click()
    panel._edit_button.click()
    expected = []
    if inspect:
        expected.append(MediaHandoff(panel.download_result.output_path, HandoffTarget.INSPECT))
    if convert:
        expected.append(MediaHandoff(panel.download_result.output_path, HandoffTarget.CONVERT))
        expected.append(MediaHandoff(panel.download_result.output_path, HandoffTarget.EDIT))
    assert [call.args[0] for call in callback.call_args_list] == expected
    assert len(manager.get_all()) == 1
    if convert:
        panel.download_result.output_path.unlink()
        callback.reset_mock()
        panel._edit_button.click()
        callback.assert_not_called()
        assert "unavailable" in panel._status.message.lower()

