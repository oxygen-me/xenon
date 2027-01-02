"""Qt tests for the batch conversion workspace and scheduler handoff."""

from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QMimeData, QUrl, Qt

from tests.features.conversion.test_conversion_batch import capabilities, media
from xenon.application.dependencies.availability import ToolAvailabilityStatus
from xenon.application.dependencies.capability_availability import FFmpegCapabilityAvailability
from xenon.application.dependencies.ffmpeg_capabilities import FFmpegCapabilityService
from xenon.application.services.media_probe import MediaProbeService
from xenon.features.conversion.domain.models import ConversionRequest, ConversionResult, StreamMode
from xenon.features.conversion.execution.engine import FFmpegEngine
from xenon.features.conversion.execution.service import ConversionService
from xenon.features.conversion.presentation.page import ConvertPage
from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegInstallation
from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import OperationCancelledError, ValidationError, FFprobeExecutionError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import FFmpegCapabilitiesChanged
from xenon.shared.media.capabilities import CodecType
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim
from xenon.shared.tasks.preferences import SchedulingPreferences


@pytest.fixture
def workspace(qtbot, tmp_path):
    bus = EventBus()
    manager = TaskManager(bus, max_thread_count=4, preferences=SchedulingPreferences(
        max_concurrent_conversions=2, max_concurrent_processing=2,
    ))
    tools = Mock(spec=FFmpegCapabilityService)
    tools.availability = FFmpegCapabilityAvailability(
        ToolAvailabilityStatus.AVAILABLE,
        FFmpegInstallation(tmp_path, tmp_path / "ffmpeg.exe", tmp_path / "ffprobe.exe", "test"),
        capabilities(),
    )
    probe = Mock(spec=FFprobeEngine)
    probe.probe.side_effect = lambda path, **kwargs: media(path, video="vp9" if path.suffix == ".webm" else "h264")
    engine = Mock(spec=FFmpegEngine)
    release = Event()

    def convert(request, *, is_cancelled, on_progress):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        request.output_path.write_bytes(b"converted")
        return ConversionResult(request.input_path, request.output_path, 9, 0.1)

    engine.convert.side_effect = convert
    probe_service = MediaProbeService(probe, manager)
    service = ConversionService(engine, manager)
    page = ConvertPage(event_bus=bus, task_manager=manager, capability_service=tools,
                       conversion_service=service, media_probe_service=probe_service)
    qtbot.addWidget(page)
    page.show()
    try:
        yield page, page._batch_panel, manager, probe, engine, release, tools, bus, probe_service, service
    finally:
        release.set()
        page.dispose()
        assert manager.shutdown(timeout=5000)
        qtbot.waitUntil(lambda: all(manager.can_remove(task.id) for task in manager.get_all()), timeout=5000)
        page.close()


def files(tmp_path, *names):
    paths = tuple(tmp_path.resolve() / name for name in names)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"source")
    return paths


def inspect(qtbot, page, panel, paths):
    assert page.add_batch_files(paths)
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)


def test_batch_conversion_concurrency_and_switching(workspace, qtbot, tmp_path):
    page, panel, manager, probe, engine, release, *_ = workspace
    paths = files(tmp_path, "first.mp4", "second.webm", "third.mkv")
    assert page._single_mode_button.isChecked()
    assert page.add_batch_files(paths)
    assert page._batch_mode_button.isChecked()
    assert page.input_path is None
    probe.probe.assert_not_called()
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert probe.probe.call_count == 3
    assert not manager.get_all()
    assert panel._start_button.isEnabled()
    assert "V: copy" in panel._table.item(0, panel.PLAN).text()
    assert "libx264" in panel._table.item(1, panel.PLAN).text()
    panel._table.item(2, panel.NAME).setText("renamed.mp4")
    page._single_mode_button.click()
    assert page.input_path is None
    page._batch_mode_button.click()
    assert panel._table.item(2, panel.NAME).text() == "renamed.mp4"
    panel._start_button.click()
    (batch,) = manager.get_all_batches()
    assert manager.batch_summary(batch.id).running == 2
    assert manager.batch_summary(batch.id).queued == 1
    qtbot.waitUntil(lambda: engine.convert.call_count == 2, timeout=5000)
    page._single_mode_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(batch.id).is_finished, timeout=5000)
    page._batch_mode_button.click()
    assert panel._progress.value() == 3
    assert all(panel._table.item(row, panel.STATUS).text() == "Completed" for row in range(3))
    requests = {call.args[0].input_path: call.args[0] for call in engine.convert.call_args_list}
    assert requests[paths[0]].video.mode == StreamMode.COPY
    assert requests[paths[1]].video.encoder == "libx264"
    assert (tmp_path / "renamed.mp4").read_bytes() == b"converted"
    assert all(path.read_bytes() == b"source" for path in paths)


def test_conflicts_shared_folder_and_overwrite_consent(workspace, qtbot, tmp_path):
    page, panel, manager, _, engine, _, *_ = workspace
    paths = files(tmp_path, "a/clip.mkv", "b/CLIP.mp4")
    inspect(qtbot, page, panel, paths)
    assert panel._start_button.isEnabled()
    panel._location_combo.setCurrentIndex(panel._location_combo.findData("shared"))
    panel._directory_field.setText(str(tmp_path.resolve()))
    assert not panel._start_button.isEnabled()
    assert "Duplicate" in panel._table.item(0, panel.STATUS).text()
    panel._table.item(1, panel.NAME).setText("other.mp4")
    assert panel._start_button.isEnabled()
    target = tmp_path / "other.mp4"
    target.write_bytes(b"old")
    panel._refresh_button.click()
    assert not panel._start_button.isEnabled()
    panel._table.item(1, panel.REPLACE).setCheckState(Qt.CheckState.Checked)
    assert panel._start_button.isEnabled()
    target.write_bytes(b"external change")
    panel._start_button.click()
    assert not panel._start_button.isEnabled()
    assert panel._table.item(1, panel.REPLACE).checkState() == Qt.CheckState.Unchecked
    assert not manager.get_all()
    engine.convert.assert_not_called()


def test_source_changed_requires_reinspection(workspace, qtbot, tmp_path):
    page, panel, manager, probe, engine, _, *_ = workspace
    (path,) = files(tmp_path, "input.mkv")
    inspect(qtbot, page, panel, (path,))
    path.write_bytes(b"changed after inspection")
    panel._start_button.click()
    assert not manager.get_all()
    engine.convert.assert_not_called()
    assert "Input changed" in panel._table.item(0, panel.STATUS).text()
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert probe.probe.call_count == 2
    assert panel._start_button.isEnabled()


def test_explicit_policy_and_cancel_remaining_conversions(workspace, qtbot, tmp_path):
    page, panel, manager, _, engine, release, *_ = workspace
    paths = files(tmp_path, "first.webm", "second.webm", "third.webm")
    inspect(qtbot, page, panel, paths)
    video = panel._stream_combos[CodecType.VIDEO]
    video.setCurrentIndex(video.findData("copy"))
    assert not panel._start_button.isEnabled()
    video.setCurrentIndex(video.findData("encode:libx264"))
    assert panel._start_button.isEnabled()
    panel._start_button.click()
    (batch,) = manager.get_all_batches()
    qtbot.waitUntil(lambda: engine.convert.call_count == 2, timeout=5000)
    panel._cancel_button.click()
    release.set()
    qtbot.waitUntil(lambda: manager.batch_summary(batch.id).is_finished, timeout=5000)
    assert manager.batch_summary(batch.id).cancelled == 3
    assert engine.convert.call_count == 2


def test_cancel_inspection_and_retry(workspace, qtbot, tmp_path):
    page, panel, manager, probe, engine, release, *_ = workspace
    def blocked(path, *, is_cancelled):
        assert release.wait(5)
        if is_cancelled():
            raise OperationCancelledError("Cancelled")
        return media(path)
    probe.probe.side_effect = blocked
    paths = files(tmp_path, "one.mp4", "two.mp4", "three.mp4")
    assert page.add_batch_files(paths)
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: probe.probe.call_count == 2, timeout=5000)
    panel._cancel_inspection.click()
    release.set()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert not manager.get_all()
    assert probe.probe.call_count == 2
    assert not panel._start_button.isEnabled()
    engine.convert.assert_not_called()
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert probe.probe.call_count == 5
    assert panel._start_button.isEnabled()


def test_failed_inspection_retry_keeps_completed_metadata(workspace, qtbot, tmp_path):
    page, panel, manager, probe, _, _, *_ = workspace
    paths = files(tmp_path, "one.mp4", "two.mp4")
    def partial(path, **kwargs):
        if path == paths[1]:
            raise FFprobeExecutionError("Failed")
        return media(path)
    probe.probe.side_effect = partial
    inspect(qtbot, page, panel, paths)
    assert not panel._start_button.isEnabled()
    probe.probe.side_effect = lambda path, **kwargs: media(path)
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert probe.probe.call_count == 3
    assert panel._start_button.isEnabled()
    assert not manager.get_all()


def test_multi_drop_routes_to_batch_and_single_remains_independent(workspace, tmp_path):
    page, panel, _, probe, _, _, *_ = workspace
    paths = files(tmp_path, "one.mp4", "two.mp4")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    event = Mock()
    event.mimeData.return_value = mime
    page.dragEnterEvent(event)
    event.acceptProposedAction.assert_called_once()
    event.reset_mock()
    page.dropEvent(event)
    event.acceptProposedAction.assert_called_once()
    assert page._batch_mode_button.isChecked()
    assert [entry.path for entry in panel._entries] == list(paths)
    probe.probe.assert_not_called()
    assert page.add_batch_files((paths[0],))
    assert len(panel._entries) == 2
    page._single_mode_button.click()
    assert page.input_path is None


def test_service_rejects_stale_source_at_admission(workspace, tmp_path):
    _, _, manager, probe, engine, _, _, _, probe_service, service = workspace
    (path,) = files(tmp_path, "one.mp4")
    output = path.with_name("output.mp4")
    source = SourceClaim.capture(path)
    destination = DestinationClaim.capture(output)
    path.write_bytes(b"changed after review")
    with pytest.raises(ValidationError):
        probe_service.submit_batch((path,), reviewed_sources=(source,))
    with pytest.raises(ValidationError):
        service.submit_batch((ConversionRequest(path, output),),
                             reviewed_sources=(source,), reviewed_destinations=(destination,))
    assert not manager.get_all()
    probe.probe.assert_not_called()
    engine.convert.assert_not_called()


def test_capability_change_blocks_missing_selected_encoder(workspace, qtbot, tmp_path):
    page, panel, _, probe, _, _, tools, bus, *_ = workspace
    paths = files(tmp_path, "one.webm")
    inspect(qtbot, page, panel, paths)
    video = panel._stream_combos[CodecType.VIDEO]
    video.setCurrentIndex(video.findData("encode:libx264"))
    assert panel._start_button.isEnabled()
    tools.availability = replace(tools.availability, capabilities=replace(
        capabilities(), encoders=tuple(item for item in capabilities().encoders if item.name != "libx264"),
    ))
    bus.publish(FFmpegCapabilitiesChanged())
    assert video.currentData() == "encode:libx264"
    assert not panel._start_button.isEnabled()
    assert probe.probe.call_count == 1


def test_source_changes_during_inspection_discard_result(workspace, qtbot, tmp_path):
    page, panel, manager, probe, engine, release, *_ = workspace
    (path,) = files(tmp_path, "input.mkv")
    def blocked(path, *, is_cancelled):
        assert release.wait(5)
        return media(path)
    probe.probe.side_effect = blocked
    assert page.add_batch_files((path,))
    panel._inspect_button.click()
    qtbot.waitUntil(lambda: probe.probe.call_count == 1, timeout=5000)
    path.write_bytes(b"changed during inspection")
    release.set()
    qtbot.waitUntil(lambda: not panel._inspection_rows, timeout=5000)
    assert not manager.get_all()
    assert panel._entries[0].media is None
    assert "Input changed" in panel._table.item(0, panel.STATUS).text()
    assert not panel._start_button.isEnabled()
    engine.convert.assert_not_called()


def test_preferred_folder_initializes_single_and_batch_exports(workspace, qtbot, tmp_path):
    _, _, manager, _, _, _, tools, bus, probe_service, service = workspace
    folder = tmp_path / "exports"
    folder.mkdir()
    source, = files(tmp_path, "movie.mkv")
    page = ConvertPage(event_bus=bus, task_manager=manager, capability_service=tools,
                       conversion_service=service, media_probe_service=probe_service, default_directory=folder)
    qtbot.addWidget(page)
    try:
        panel = page._batch_panel
        assert panel._location_combo.currentData() == "shared"
        assert panel._directory() == folder
        page.select_file(source)
        assert page.output_path.parent == folder
        page.set_output_path(tmp_path / ("manual" + page.container.extension))
        assert page.output_path.parent == tmp_path
        page.reset_output_path()
        assert page.output_path.parent == folder
    finally:
        page.dispose()
