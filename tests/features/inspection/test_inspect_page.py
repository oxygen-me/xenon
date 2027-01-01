"""Tests for the media inspection page."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import warnings
import json

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import (
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
)

from xenon.shared.events.bus import EventBus
from xenon.shared.media.models import MediaFormat, MediaInfo
from xenon.shared.tasks.models import Task
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.features.inspection.presentation.page import InspectPage
from xenon.application.services.media_probe import MediaProbeService


@pytest.fixture
def inspection(qt_app):
    event_bus = EventBus()
    manager = TaskManager(event_bus)

    service = Mock(spec=MediaProbeService)

    def submit(path):
        task = Task(name=f"Inspect {path.name}")

        manager.register(task)
        manager.start(task.id)

        return task

    service.submit.side_effect = submit

    page = InspectPage(
        event_bus=event_bus,
        task_manager=manager,
        media_probe_service=service,
    )

    yield page, manager, service

    page.dispose()
    page.close()
    page.deleteLater()

    manager.shutdown()


def begin_inspection(page, manager):
    page.select_file(Path("example.mkv"))
    page.start_inspection()

    return manager.get(page._active_task_id)


def make_media():
    return MediaInfo(
        format=MediaFormat(
            filename="example.mkv",
            format_name="matroska",
        ),
        streams=(),
    )


def test_initial_state(inspection):
    page, _, _ = inspection

    assert page.selected_path is None
    assert not page.is_inspecting
    assert page._browse_button.isEnabled()
    assert not page._inspect_button.isEnabled()
    assert not page._cancel_button.isEnabled()
    assert page._cancel_button.isHidden()
    assert page._results.isHidden()
    assert page._details.isHidden()


def test_select_file(inspection):
    page, _, _ = inspection

    path = Path("example.mkv")

    page.select_file(path)

    assert page.selected_path == path
    assert page._path_field.text() == str(path)
    assert page._inspect_button.isEnabled()


def test_inspection_requires_file(inspection):
    page, _, service = inspection

    page.start_inspection()

    service.submit.assert_not_called()


def test_start_inspection(inspection):
    page, manager, service = inspection

    task = begin_inspection(page, manager)

    service.submit.assert_called_once_with(
        Path("example.mkv")
    )

    assert task is not None
    assert page.is_inspecting
    assert not page._browse_button.isEnabled()
    assert not page._inspect_button.isEnabled()
    assert page._cancel_button.isEnabled()
    assert not page._progress_bar.isHidden()
    assert page._inspect_button.isHidden()
    assert not page._cancel_button.isHidden()
    assert page._results.isHidden()


def test_duplicate_inspection_is_prevented(inspection):
    page, manager, service = inspection

    begin_inspection(page, manager)

    page.start_inspection()

    assert service.submit.call_count == 1


def test_file_cannot_change_during_inspection(inspection):
    page, manager, _ = inspection

    begin_inspection(page, manager)

    page.select_file(Path("another.mkv"))

    assert page.selected_path == Path("example.mkv")


def test_successful_inspection(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    task.result = make_media()

    manager.complete(task.id)

    assert not page.is_inspecting
    assert page._details.topLevelItemCount() == 1
    assert not page._results.isHidden()
    assert page._details.isHidden()
    assert page._fact_labels["Format"].text() == "Matroska"
    assert page._tracks_note.text() == "No tracks were reported."

    assert page._message_label.text() == (
        "Inspection complete."
    )

    assert page._browse_button.isEnabled()
    assert page._inspect_button.isEnabled()
    assert not page._cancel_button.isEnabled()
    assert page._progress_bar.isHidden()


def test_failed_inspection(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    manager.fail(task.id, "invalid media")

    assert not page.is_inspecting
    assert page._message_label.text() == "invalid media"
    assert page._message_label.property("textRole") == "error"
    assert page._details.topLevelItemCount() == 0
    assert page._results.isHidden()


def test_cancel_inspection(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    page.cancel_inspection()

    assert page.is_inspecting
    assert not page._cancel_button.isEnabled()

    assert page._message_label.text() == (
        "Cancelling inspection…"
    )

    manager.mark_cancelled(task.id)

    assert not page.is_inspecting

    assert page._message_label.text() == (
        "Inspection cancelled."
    )


def test_unrelated_task_is_ignored(inspection):
    page, manager, _ = inspection

    active_task = begin_inspection(page, manager)

    unrelated = Task(name="unrelated")

    manager.register(unrelated)
    manager.start(unrelated.id)
    manager.complete(unrelated.id)

    assert page.is_inspecting
    assert page._active_task_id == active_task.id


def test_invalid_result(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    task.result = "unexpected result"

    manager.complete(task.id)

    assert not page.is_inspecting
    assert page._message_label.property("textRole") == "error"
    assert page._details.topLevelItemCount() == 0


def test_selecting_new_file_clears_results(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    task.result = make_media()

    manager.complete(task.id)

    page.select_file(Path("another.mkv"))

    assert page._details.topLevelItemCount() == 0
    assert page.selected_path == Path("another.mkv")
    assert page._results.isHidden()
    assert all(not value.text() for value in page._fact_labels.values())


def test_submission_failure(inspection):
    page, _, service = inspection

    service.submit.side_effect = RuntimeError(
        "submission failed"
    )

    page.select_file(Path("example.mkv"))
    page.start_inspection()

    assert not page.is_inspecting
    assert page._inspect_button.isEnabled()
    assert page._message_label.property("textRole") == "error"

    assert "submission failed" in (
        page._message_label.text()
    )


def test_dispose(inspection):
    page, _, _ = inspection

    page.dispose()

    assert all(
        not subscription.active
        for subscription in page._subscriptions
    )


def test_export_initially_disabled(inspection):
    page, _, _ = inspection

    assert not page._export_button.isEnabled()


def test_export_enabled_after_completion(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)
    task.result = make_media()

    manager.complete(task.id)

    assert page._export_button.isEnabled()


def test_export_disabled_after_file_change(inspection):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)
    task.result = make_media()

    manager.complete(task.id)

    page.select_file(Path("another.mkv"))

    assert not page._export_button.isEnabled()


def test_export_json(inspection, tmp_path):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)
    task.result = make_media()

    manager.complete(task.id)

    destination = tmp_path / "inspection.json"

    page.export_results(destination)

    data = json.loads(
        destination.read_text(encoding="utf-8")
    )

    assert data["format"]["filename"] == "example.mkv"


def test_export_text(inspection, tmp_path):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)
    task.result = make_media()

    manager.complete(task.id)

    destination = tmp_path / "inspection.txt"

    page.export_results(destination)

    text = destination.read_text(encoding="utf-8")

    assert "container" in text
    assert "file: example.mkv" in text


def test_export_without_results(inspection, tmp_path):
    page, _, _ = inspection

    with pytest.raises(RuntimeError):
        page.export_results(
            tmp_path / "inspection.json"
        )


def test_export_unsupported_format(inspection, tmp_path):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)
    task.result = make_media()

    manager.complete(task.id)

    with pytest.raises(ValueError):
        page.export_results(
            tmp_path / "inspection.xml"
        )


def test_export_cannot_overwrite_source(
    inspection,
    tmp_path,
):
    page, manager, _ = inspection

    source = tmp_path / "example.json"
    source.write_text("original", encoding="utf-8")

    page.select_file(source)
    page.start_inspection()

    task = manager.get(page._active_task_id)
    task.result = make_media()

    manager.complete(task.id)

    with pytest.raises(ValueError):
        page.export_results(source)

    assert source.read_text(encoding="utf-8") == "original"


def test_drop_local_file(inspection, tmp_path):
    page, _, _ = inspection

    path = tmp_path / "example.mkv"
    path.touch()

    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl.fromLocalFile(str(path))
    ])

    assert page._get_dropped_file(mime_data) == path


def test_drop_directory(inspection, tmp_path):
    page, _, _ = inspection

    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl.fromLocalFile(str(tmp_path))
    ])

    assert page._get_dropped_file(mime_data) is None


def test_drop_remote_url(inspection):
    page, _, _ = inspection

    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl("https://example.com/video.mp4")
    ])

    assert page._get_dropped_file(mime_data) is None


def test_drop_multiple_files(inspection, tmp_path):
    page, _, _ = inspection

    first = tmp_path / "first.mkv"
    second = tmp_path / "second.mkv"

    first.touch()
    second.touch()

    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl.fromLocalFile(str(first)),
        QUrl.fromLocalFile(str(second)),
    ])

    assert page._get_dropped_file(mime_data) is None


def test_drop_plain_text(inspection):
    page, _, _ = inspection

    mime_data = QMimeData()
    mime_data.setText("example.mkv")

    assert page._get_dropped_file(mime_data) is None


def test_drop_nonexistent_file(inspection, tmp_path):
    page, _, _ = inspection

    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl.fromLocalFile(
            str(tmp_path / "missing.mkv")
        )
    ])

    assert page._get_dropped_file(mime_data) is None


def make_drop_mime(path):
    mime_data = QMimeData()

    mime_data.setUrls([
        QUrl.fromLocalFile(str(path))
    ])

    return mime_data


def make_drag_event(mime_data):
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r".*QDragEnterEvent\.QDragEnterEvent.*",
            category=DeprecationWarning,
        )

        return QDragEnterEvent(
            QPoint(10, 10),
            Qt.DropAction.CopyAction,
            mime_data,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )


def test_valid_drag_activates_overlay(
    inspection,
    tmp_path,
):
    page, _, _ = inspection

    path = tmp_path / "example.mkv"
    path.touch()

    mime_data = make_drop_mime(path)
    event = make_drag_event(mime_data)

    page.dragEnterEvent(event)

    assert event.isAccepted()
    assert not page._drop_overlay.isHidden()


def test_invalid_drag_does_not_activate_overlay(
    inspection,
):
    page, _, _ = inspection

    mime_data = QMimeData()
    mime_data.setText("invalid")

    event = make_drag_event(mime_data)

    page.dragEnterEvent(event)

    assert not event.isAccepted()
    assert page._drop_overlay.isHidden()


def test_drag_leave_hides_overlay(inspection):
    page, _, _ = inspection

    page._drop_overlay.activate()

    page.dragLeaveEvent(QDragLeaveEvent())

    assert page._drop_overlay.isHidden()


def test_drop_hides_overlay_and_selects_file(
    inspection,
    tmp_path,
):
    page, _, _ = inspection

    path = tmp_path / "example.mkv"
    path.touch()

    mime_data = make_drop_mime(path)

    page._drop_overlay.activate()

    event = QDropEvent(
        QPointF(10, 10),
        Qt.DropAction.CopyAction,
        mime_data,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )

    page.dropEvent(event)

    assert event.isAccepted()
    assert page._drop_overlay.isHidden()
    assert page.selected_path == path


def test_busy_page_rejects_drag(
    inspection,
    tmp_path,
):
    page, manager, _ = inspection

    begin_inspection(page, manager)

    path = tmp_path / "example.mkv"
    path.touch()

    mime_data = make_drop_mime(path)
    event = make_drag_event(mime_data)

    page.dragEnterEvent(event)

    assert not event.isAccepted()
    assert page._drop_overlay.isHidden()


def test_external_cancellation_updates_inspector(
    inspection,
):
    page, manager, _ = inspection

    task = begin_inspection(page, manager)

    manager.request_cancellation(task.id)

    assert page.is_inspecting
    assert not page._cancel_button.isEnabled()

    assert page._message_label.text() == (
        "Cancelling inspection…"
    )


def test_unrelated_cancellation_is_ignored(
    inspection,
):
    page, manager, _ = inspection

    begin_inspection(page, manager)

    unrelated = Task(name="unrelated")

    manager.register(unrelated)
    manager.start(unrelated.id)
    manager.request_cancellation(unrelated.id)

    assert page._cancel_button.isEnabled()

    assert page._message_label.text() == (
        "Inspecting media…"
    )


def test_technical_details_are_optional_and_reset(inspection):
    page, manager, _ = inspection
    task = begin_inspection(page, manager)
    task.result = make_media()
    manager.complete(task.id)

    assert page._details.isHidden()
    page._details_button.click()
    assert not page._details.isHidden()
    assert page._details_button.text() == "Hide technical details"
    page._details_button.click()
    assert page._details.isHidden()
    assert page._details.topLevelItemCount() == 1

    page._details_button.click()
    page.select_file(Path("another.mkv"))
    assert page._details.isHidden()
    assert not page._details_button.isChecked()
    assert page._details_button.text() == "Show technical details"


def test_new_inspection_clears_previous_overview(inspection):
    page, manager, _ = inspection
    task = begin_inspection(page, manager)
    task.result = make_media()
    manager.complete(task.id)
    assert page._export_button.isEnabled()

    page.start_inspection()

    assert page._results.isHidden()
    assert page._details.topLevelItemCount() == 0
    assert not page._export_button.isEnabled()
    assert not page._copy_button.isEnabled()


def test_copy_report_does_not_require_expanding_details(inspection, monkeypatch):
    from PySide6.QtWidgets import QApplication

    page, manager, _ = inspection
    task = begin_inspection(page, manager)
    task.result = make_media()
    manager.complete(task.id)
    clipboard = Mock()
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: clipboard))

    page._copy_button.click()

    clipboard.setText.assert_called_once()
    assert "file: example.mkv" in clipboard.setText.call_args.args[0]
    assert page._details.isHidden()
    assert page._report_feedback.text() == "Report copied."
    assert not page._report_feedback.isHidden()


def test_tracks_summary_limits_display_but_keeps_report(inspection):
    from xenon.shared.media.models import AudioStream, VideoStream

    page, manager, _ = inspection
    task = begin_inspection(page, manager)
    task.result = MediaInfo(
        format=make_media().format,
        streams=(
            VideoStream(index=0, codec_type="video", codec_name="h264", width=1920, height=1080),
            *(AudioStream(index=index, codec_type="audio", codec_name="aac", channels=2)
              for index in range(1, 6)),
        ),
    )
    manager.complete(task.id)

    assert page._tracks.count() == 8
    assert page._tracks.itemAtPosition(0, 0).widget().text() == "Video"
    assert page._tracks.itemAtPosition(0, 1).widget().text() == "H.264 · 1920 × 1080"
    assert page._tracks_note.text() == "2 more tracks in technical details."
    assert page._details.topLevelItemCount() == 7
    page.select_file(Path("another.mkv"))
    assert page._tracks.count() == 0
    assert page._tracks_note.isHidden()


def test_report_export_feedback(inspection, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog

    page, manager, _ = inspection
    task = begin_inspection(page, manager)
    task.result = make_media()
    manager.complete(task.id)
    destination = tmp_path / "report"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName",
        staticmethod(lambda *args: (str(destination), "Text (*.txt)")),
    )

    page._export_button.click()

    assert destination.with_suffix(".txt").is_file()
    assert page._report_feedback.text() == "Results exported to report.txt."
    assert page._report_feedback.property("textRole") == "success"


def test_submission_failure_after_success_does_not_leave_stale_report(inspection):
    page, manager, service = inspection
    task = begin_inspection(page, manager)
    task.result = make_media()
    manager.complete(task.id)
    service.submit.side_effect = RuntimeError("unavailable")

    page.start_inspection()

    assert page._results.isHidden()
    assert not page._copy_button.isEnabled()
    assert not page._export_button.isEnabled()
    assert page._message_label.property("textRole") == "error"


@pytest.mark.parametrize("name, can_convert", [("video.mkv", True), ("image.png", False)])
def test_inspection_handoff_requires_compatible_result(inspection, tmp_path, name, can_convert):
    from xenon.shared.media.handoff import HandoffTarget, MediaHandoff
    from xenon.shared.media.models import VideoStream
    page, manager, _ = inspection
    path = tmp_path / name
    path.touch()
    page.select_file(path)
    page.start_inspection()
    callback = Mock()
    page.handoff_requested.connect(callback)
    assert not page._convert_button.isEnabled()
    assert not page._edit_button.isEnabled()
    task = manager.get(page._active_task_id)
    task.result = MediaInfo(
        format=MediaFormat(filename=name, duration=2),
        streams=(VideoStream(index=0, codec_type="video", codec_name="h264"),),
    )
    manager.complete(task.id)
    assert page._convert_button.isEnabled() == can_convert
    assert page._edit_button.isEnabled() == can_convert
    page._convert_button.click()
    if can_convert:
        callback.assert_called_once_with(MediaHandoff(path, HandoffTarget.CONVERT))
        callback.reset_mock()
        page._edit_button.click()
        callback.assert_called_once_with(MediaHandoff(path, HandoffTarget.EDIT))
    else:
        page._edit_button.click()
        callback.assert_not_called()
