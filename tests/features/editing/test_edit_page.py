"""GUI regressions for the editor workspace without a native decoder/audio device."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from PySide6.QtCore import Signal, Qt, QPoint
from PySide6.QtWidgets import QWidget

from xenon.application.dependencies.availability import ToolAvailabilityStatus
from xenon.application.dependencies.capability_availability import FFmpegCapabilityAvailability
from xenon.features.editing.domain.adjustments import AudioAdjustment, CropRect, EditAdjustments, VideoAdjustment
from xenon.features.editing.domain.models import EditExportMode, EditRequest, EditResult, EditTrack, SequenceEditRequest, TimelineEditRequest, TrimRange
from xenon.features.editing.domain.multitrack import LaneKind
from xenon.features.editing.presentation.clip_timeline import PlacementMode
from xenon.features.editing.presentation.export_dialog import EditExportDialog
from xenon.features.editing.presentation.page import EditPage
from xenon.gui.theme.tokens import Dimensions
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import FFmpegCapabilitiesChanged, TaskDetailChanged
from xenon.shared.media.capabilities import CodecCapability, CodecType, FFmpegCapabilities, FormatCapability
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream
from xenon.shared.tasks.models import Task, TaskStatus


class FakePreview(QWidget):
    changed = Signal()
    position_changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.source = None
        self.playing = self.can_play = self.can_seek = self.has_error = False
        self.status = ""
        self.audio_track_count = 0
        self.active_audio_track = -1
        self.position_ms = self.duration_ms = 0
        self.at_end = False
        self.setMinimumHeight(150)
        self.set_adjustments = Mock()
        self.adjustment_status = ""
        self.set_volume = Mock()
        self.set_audio_track = Mock()
        self.gap = False
        self.independent_audio = None
        self.set_gap_preview = Mock(side_effect=self._set_gap)
        self.seek = Mock(side_effect=self._set_position)

    def _set_gap(self, active):
        self.gap = active
        if active:
            self.pause()

    def begin_independent(self, *, audio_required):
        if audio_required and self.independent_audio is None:
            self.independent_audio = FakePreview()
            self.independent_audio.load(self.source)
        elif not audio_required and self.independent_audio is not None:
            self.end_independent()
        return self.independent_audio

    def end_independent(self):
        if self.independent_audio is not None:
            self.independent_audio.release()
            self.independent_audio = None

    def _set_position(self, position):
        self.position_ms = position
        self.at_end = False

    def load(self, source):
        self.source = source
        self.duration_ms = source.duration_ms
        self.position_ms = 0
        self.can_play = self.can_seek = True
        self.audio_track_count = len(source.audio_tracks)
        self.active_audio_track = 0 if self.audio_track_count else -1
        self.changed.emit()

    def release(self):
        self.end_independent()
        self.gap = False
        self.source = None
        self.playing = self.can_play = self.can_seek = self.has_error = False
        self.status = ""
        self.audio_track_count = 0
        self.active_audio_track = -1
        self.position_ms = self.duration_ms = 0
        self.at_end = False
        self.changed.emit()

    def pause(self):
        self.playing = False
        self.changed.emit()

    def start_playback(self):
        self.playing = True
        self.changed.emit()

    def toggle_playback(self):
        self.playing = not self.playing
        self.changed.emit()


@pytest.fixture
def editor(qtbot, tmp_path):
    bus = EventBus()
    manager = TaskManager(bus)
    probe = Mock()
    def submit(path):
        task = Task(f"Inspect {path.name}")
        manager.register(task)
        manager.start(task.id)
        return task
    probe.submit.side_effect = submit
    export = Mock()
    export.submit.side_effect = lambda request: submit(request.source.path)
    codecs = tuple(CodecCapability(name, kind, "", "") for name, kind in (
        ("libx264", CodecType.VIDEO), ("aac", CodecType.AUDIO), ("flac", CodecType.AUDIO),
        ("ffv1", CodecType.VIDEO), ("pcm_s32le", CodecType.AUDIO),
    ))
    caps = Mock()
    caps.availability = FFmpegCapabilityAvailability(
        ToolAvailabilityStatus.AVAILABLE, Mock(), FFmpegCapabilities(
            encoders=codecs, decoders=codecs,
            muxers=tuple(FormatCapability((name,), "") for name in ("mp4", "matroska", "flac", "nut")),
            demuxers=tuple(FormatCapability((name,), "") for name in ("nut", "concat")),
        ),
    )
    page = EditPage(bus, manager, probe, preview_factory=FakePreview,
                    export_service=export, capability_service=caps)
    qtbot.addWidget(page)
    page.resize(840, 522)
    page.show()
    try:
        yield page, manager, tmp_path.resolve()
    finally:
        page.dispose()
        manager.shutdown()


def open_source(page, manager, path: Path, *, audio_only=False, duration=6.0, geometry=False):
    path.write_bytes(b"synthetic")
    assert page.select_file(path)
    task = manager.get(page._probe_id)
    streams = (AudioStream(1, "audio", "aac"), AudioStream(2, "audio", "aac"))
    if not audio_only:
        streams = (VideoStream(0, "video", "h264", width=80 if geometry else None, height=48 if geometry else None), *streams)
    task.result = MediaInfo(MediaFormat(str(path), "matroska", duration=duration), streams)
    manager.complete(task.id)
    return task


def test_open_audio_and_video_and_reset(editor):
    page, manager, root = editor
    assert not page._play.isEnabled()
    assert not page._reset.isEnabled()
    open_source(page, manager, root / "video.mkv")
    assert page.trim_range == TrimRange(0, 6000)
    assert page.source.video_track is not None
    assert page._preview.source == page.source
    assert page._play.isEnabled()
    assert page._audio_tracks.count() == 2

    page._in_field.setText("00:00:01.125")
    page._out_field.setText("00:00:05.000")
    page._commit_fields()
    assert page.trim_range == TrimRange(1125, 5000)
    page._seek(2800)
    assert page.trim_range == TrimRange(1125, 5000)
    page._reset.click()
    assert page.trim_range == TrimRange(0, 6000)
    assert page._state.position_ms == 2800
    open_source(page, manager, root / "audio.mka", audio_only=True)
    assert page.source.video_track is None
    assert page._state.position_ms == 0
    assert page.trim_range == TrimRange(0, 6000)


def test_invalid_fields_and_set_points(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._in_field.setText("00:00:07.000")
    page._commit_fields()
    assert page.trim_range == TrimRange(0, 6000)
    assert page._range_message.message
    assert page._in_field.text() == "00:00:00.000"
    page._seek(2000)
    page._set_in.click()
    page._seek(3500)
    page._set_out.click()
    assert page.trim_range == TrimRange(2000, 3500)
    page._seek(1000)
    page._set_out.click()
    assert page.trim_range == TrimRange(2000, 3500)


def test_replace_pending_source_ignores_old_result(editor):
    page, manager, root = editor
    old, new = root / "old.mkv", root / "new.mkv"
    old.write_bytes(b"old")
    new.write_bytes(b"new")
    assert page.select_file(old)
    first = manager.get(page._probe_id)
    assert page.select_file(new)
    second = manager.get(page._probe_id)
    assert first.status == TaskStatus.CANCELLING
    first.result = MediaInfo(MediaFormat(str(old), "matroska", duration=6), (AudioStream(0, "audio", "aac"),))
    manager.complete(first.id)
    assert page.is_inspecting
    assert page.source is None
    second.result = MediaInfo(MediaFormat(str(new), "matroska", duration=2), (AudioStream(0, "audio", "aac"),))
    manager.complete(second.id)
    assert page.selected_path == new
    assert page.source.path == new
    assert page.trim_range == TrimRange(0, 2000)


def test_changed_source_rejected_before_preview(editor):
    page, manager, root = editor
    source = root / "changed.mkv"
    source.write_bytes(b"first")
    assert page.select_file(source)
    task = manager.get(page._probe_id)
    source.write_bytes(b"changed-file")
    task.result = MediaInfo(MediaFormat(str(source), "matroska", duration=2), (AudioStream(0, "audio", "aac"),))
    manager.complete(task.id)
    assert page.source is None
    assert page._preview.source is None
    assert "changed" in page._source_message.message.lower()
    assert not page._reset.isEnabled()


def test_preview_failure_preserves_range_and_close_releases(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._preview.can_play = page._preview.can_seek = False
    page._preview.has_error = True
    page._preview.status = "Preview unavailable"
    page._preview.changed.emit()
    assert not page._play.isEnabled()
    assert page._reset.isEnabled()
    assert page.trim_range == TrimRange(0, 6000)
    page._release.click()
    assert page.source is None
    assert page._preview.source is None
    assert not page._reset.isEnabled()


def test_hide_pauses_and_dispose_cancels_pending(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._play.click()
    assert page._preview.playing
    page.hide()
    assert not page._preview.playing
    new = root / "new.mkv"
    new.write_bytes(b"pending")
    page.select_file(new)
    task = manager.get(page._probe_id)
    page.dispose()
    assert task.status == TaskStatus.CANCELLING
    assert page.source is None
    assert page._preview.source is None
    assert not page.select_file(new)


def test_timeline_drag_and_keyboard(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._apply_range(1000, 5000)
    timeline = page._timeline
    qtbot.waitUntil(lambda: timeline.isVisible())
    start = QPoint(round(timeline._x(1000)), 45)
    destination = QPoint(round(timeline._x(2000)), 45)
    qtbot.mousePress(timeline, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(timeline, destination)
    qtbot.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=destination)
    assert abs(page.trim_range.start_ms - 2000) < 30
    assert page.trim_range.end_ms == 5000
    old_range = page.trim_range
    qtbot.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(round(timeline._x(2500)), 22))
    assert abs(page._state.position_ms - 2500) < 20
    assert page.trim_range == old_range
    qtbot.keyClick(timeline, Qt.Key.Key_Right)
    assert abs(page._state.position_ms - 2600) < 20
    assert page.trim_range == old_range


def test_controls_fit_at_minimum_workspace(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page.resize(692, 522)
    qtbot.waitUntil(lambda: page.scroll.horizontalScrollBar().maximum() == 0
                    and page.scroll.verticalScrollBar().maximum() == 0)


def test_trim_handles_snap_to_playhead_without_moving_it(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    timeline = page._timeline
    page._apply_range(1000, 5000)
    page._seek(2537)
    qtbot.waitUntil(lambda: timeline.isVisible())

    def drag(boundary, offset, modifiers=Qt.KeyboardModifier.NoModifier):
        value = page.trim_range.start_ms if boundary == "start" else page.trim_range.end_ms
        start = QPoint(round(timeline._x(value)), 45)
        end = QPoint(round(timeline._x(2537)) + offset, 45)
        qtbot.mousePress(timeline, Qt.MouseButton.LeftButton, pos=start)
        qtbot.mouseMove(timeline, end)
        qtbot.mouseRelease(timeline, Qt.MouseButton.LeftButton, modifiers, end)

    page._play.click()
    assert page._preview.playing
    drag("start", -5)
    assert page.trim_range == TrimRange(2537, 5000)
    assert not page._preview.playing
    assert page._state.position_ms == 2537

    page._apply_range(1000, 5000)
    drag("end", 5)
    assert page.trim_range == TrimRange(1000, 2537)
    assert page._state.position_ms == 2537

    page._apply_range(1000, 5000)
    drag("start", -5, Qt.KeyboardModifier.ShiftModifier)
    assert page.trim_range.start_ms < 2537
    assert page.trim_range.start_ms != 2537

    page._apply_range(2500, 5000)
    qtbot.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=QPoint(round(timeline._x(2500)), 45))
    assert page.trim_range == TrimRange(2500, 5000)

    # The playhead cannot snap an Out point onto an equal In point.
    page._apply_range(2537, 5000)
    drag("end", 0)
    assert page.trim_range.end_ms > page.trim_range.start_ms


def test_preview_volume_click_drag_and_keyboard(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    slider = page._volume
    assert slider.value() == 25
    left, right = slider._edges()
    y = slider.height() // 2
    qtbot.mouseClick(slider, Qt.MouseButton.LeftButton, pos=QPoint(right, y))
    assert slider.value() == 100
    page._preview.set_volume.assert_called_with(100)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(right, y))
    endpoint = QPoint(left, y)
    qtbot.mouseMove(slider, endpoint)
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=endpoint)
    assert slider.value() == 0
    page._preview.set_volume.assert_called_with(0)
    qtbot.keyClick(slider, Qt.Key.Key_Right)
    assert slider.value() == slider.singleStep()
    assert page.trim_range == TrimRange(0, 6000)


def test_clip_controls_are_icon_only_and_split_current_trim(editor):
    page, manager, root = editor
    for button in (page._split, page._delete, page._reset, page._insert, page._free,
                   page._move_left, page._move_right):
        assert not button.text()
        assert not button.icon().isNull()
        assert button.toolTip() == button.accessibleName()
        assert button.width() == button.height() == Dimensions.ICON_LARGE
        assert button.iconSize().width() == button.iconSize().height() == Dimensions.ICON_SMALL
        assert button.focusPolicy() == Qt.FocusPolicy.TabFocus
    divider = page._clip_mode_divider
    assert divider.width() == 1
    assert divider.height() == Dimensions.ICON_MEDIUM
    assert page._reset.geometry().right() < divider.geometry().left()
    assert divider.geometry().right() < page._insert.geometry().left()
    open_source(page, manager, root / "video.mkv")
    assert page._insert.isChecked()
    assert not page._split.isEnabled()
    assert page._split._icon_role() == "TEXT_DISABLED"
    assert page._insert._icon_role() == "ACCENT"
    page._insert.setDown(True)
    assert page._insert._icon_role() == "TEXT_PRIMARY"
    page._insert.setDown(False)
    assert page._insert._icon_role() == "ACCENT"
    page._apply_range(1000, 5000)
    page._seek(2500)
    page._play.click()
    page._split.click()
    track = page.clip_track
    assert page.trim_range is None
    assert [(c.start_ms, c.source_range) for c in track.clips] == [
        (0, TrimRange(1000, 2500)), (1500, TrimRange(2500, 5000)),
    ]
    assert page._clip_position == 1500
    assert page._selected_clip_id == track.clips[1].clip_id
    assert not page._preview.playing
    assert page._play.isEnabled()
    assert page._clip_timeline.isVisible()
    assert page._timeline.isHidden()
    page._preview.position_changed.emit(5500)
    assert page._clip_position == 1500


def split_three(page, manager, root):
    open_source(page, manager, root / "video.mkv")
    page._seek(2000)
    page._split.click()
    page._seek(4000)
    page._split.click()
    assert len(page.clip_track.clips) == 3
    return page.clip_track.clips


def test_clip_drag_insert_and_scrub_reordered_source(editor, qtbot):
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    widget = page._clip_timeline
    qtbot.waitUntil(lambda: widget.isVisible())
    start = QPoint(round(widget._x(1000)), 45)
    end = QPoint(round(widget._x(5900)), 45)
    qtbot.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(widget, end)
    qtbot.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=end)
    assert [c.clip_id for c in page.clip_track.clips] == [second.clip_id, third.clip_id, first.clip_id]
    assert page.clip_track.duration_ms == 6000
    assert page._selected_clip_id == first.clip_id
    page._seek(500)
    page._preview.seek.assert_called_with(2500)
    assert page._clip_position == 500
    page._move_left.click()
    assert [c.clip_id for c in page.clip_track.clips] == [second.clip_id, first.clip_id, third.clip_id]


def test_free_placement_rejects_overlap_and_switch_requires_confirmation(editor):
    from unittest.mock import patch
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    page._free.click()
    assert page._free.isChecked()
    assert not page._insert.isChecked()
    page._select_clip(second.clip_id)
    page._clip_start.setText("00:00:06.500")
    page._commit_clip_start()
    track = page.clip_track
    assert track.has_gaps
    assert [c.clip_id for c in track.clips] == [first.clip_id, third.clip_id, second.clip_id]
    assert track.duration_ms == 8500
    assert track.clips[-1].start_ms == 6500
    page._seek(2500)
    page._preview.set_gap_preview.assert_called_with(True)
    page._seek(6900)
    page._preview.set_gap_preview.assert_called_with(False)
    page._preview.seek.assert_called_with(2400)
    page._clip_start.setText("00:00:04.500")
    page._commit_clip_start()
    assert page.clip_track == track
    assert page._range_message.message
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=False):
        page._insert.click()
    assert page.clip_track == track
    assert page._free.isChecked()
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=True):
        page._insert.click()
    assert page._insert.isChecked()
    assert not page.clip_track.has_gaps
    assert page.clip_track.duration_ms == 6000


def test_moving_clip_in_free_mode_by_drag(editor, qtbot):
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    page._free.click()
    widget = page._clip_timeline
    qtbot.waitUntil(lambda: widget.isVisible())
    # The view has headroom beyond the original source for a full clip.
    assert widget.span_ms >= 8000
    start = QPoint(round(widget._x(3000)), 45)
    target = QPoint(round(widget._x(7000)), 45)
    qtbot.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(widget, target)
    qtbot.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=target)
    assert page.clip_track.clips[-1].clip_id == second.clip_id
    assert page.clip_track.clips[-1].start_ms == 6000
    assert page.clip_track.has_gaps


def test_clip_delete_reset_and_replacing_source(editor):
    from unittest.mock import patch
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    page._select_clip(second.clip_id)
    page._delete.click()
    assert [c.start_ms for c in page.clip_track.clips] == [0, 2000]
    assert page.clip_track.duration_ms == 4000
    page._delete.click()
    page._delete.click()
    assert not page.clip_track.clips
    assert not page._delete.isEnabled()
    assert not page._split.isEnabled()
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=True):
        page._reset.click()
    assert page.clip_track is None
    assert page.trim_range == TrimRange(0, 6000)
    assert page._timeline.isVisible()
    assert page._clip_timeline.isHidden()
    page._seek(2000)
    page._split.click()
    open_source(page, manager, root / "new.mkv")
    assert page.clip_track is None
    assert page.trim_range == TrimRange(0, 6000)
    assert page._insert.isChecked()


def test_clip_controls_fit_minimum_workspace(editor, qtbot):
    page, manager, root = editor
    split_three(page, manager, root)
    page.resize(692, 522)
    qtbot.waitUntil(lambda: page.scroll.horizontalScrollBar().maximum() == 0)
    assert page._clip_fields.isVisible()


def test_sequence_playback_reorders_and_stops_at_output_end(editor):
    page, manager, root = editor
    first, _, _ = split_three(page, manager, root)
    clock = [1000]
    page._sequence._clock_ms = lambda: clock[0]
    page._move_clip(first.clip_id, 2)
    page._seek(0)
    page._play.click()
    assert page._play.text() == "Pause"
    assert page._sequence_timer.isActive()
    assert page._preview.position_ms == 2000
    clock[0] += 1000
    page._preview.position_ms = 3000
    page._tick_sequence()
    assert page._clip_position == 1000
    clock[0] += 3000
    page._preview.position_ms = 6000
    page._preview.at_end = True
    page._tick_sequence()
    assert page._clip_position == 4000
    assert page._preview.position_ms == 0
    page._preview.position_changed.emit(5900)
    assert page._clip_position == 4000
    clock[0] += 2000
    page._preview.position_ms = 2000
    page._tick_sequence()
    assert page._clip_position == 6000
    assert page._play.text() == "Play"
    assert not page._sequence_timer.isActive()
    assert not page._preview.playing
    page._play.click()
    assert page._clip_position == 0
    assert page._preview.position_ms == 2000
    page.hide()
    assert not page._sequence_timer.isActive()
    assert not page._preview.playing


def test_sequence_gap_transport_and_edit_pause(editor, qtbot):
    page, manager, root = editor
    _, second, _ = split_three(page, manager, root)
    page._free.click()
    page._move_clip(second.clip_id, 7500)
    clock = [1000]
    page._sequence._clock_ms = lambda: clock[0]
    page._seek(2200)
    page._play.click()
    assert page._play.text() == "Pause"
    assert page._sequence_timer.isActive()
    assert not page._preview.playing
    clock[0] += 500
    qtbot.waitUntil(lambda: page._clip_position == 2700)
    page._play.click()
    clock[0] += 2000
    page._tick_sequence()
    assert page._clip_position == 2700
    assert page._play.text() == "Play"
    page._play.click()
    clock[0] += 1300
    page._tick_sequence()
    assert page._clip_position == 4000
    assert page._play.text() == "Pause"
    assert page._preview.playing
    assert page._preview.position_ms == 4000
    page._seek(4800)
    assert not page._sequence_timer.isActive()
    assert not page._preview.playing
    assert page._clip_position == 4800
    page._play.click()
    page._delete.click()
    assert not page._sequence_timer.isActive()
    assert not page._preview.playing
    page._play.click()
    open_source(page, manager, root / "new.mkv")
    assert not page._sequence_timer.isActive()
    assert page._sequence.track.single_source_range() == TrimRange(0, 6000)


def export_dialog(page, *, source=None, capabilities=None):
    return EditExportDialog(page, source or page.source, page.trim_range, page.clip_track,
                            capabilities or page._capability_service.availability.capabilities,
                            timeline=page.edit_timeline, adjustments=page._effective_adjustments())


def test_export_dialog_range_and_copy(editor):
    page, manager, root = editor
    assert not page._export.isEnabled()
    open_source(page, manager, root / "video.mkv")
    page._apply_range(1100, 3500)
    assert page._export.isEnabled()
    dialog = export_dialog(page)
    try:
        assert dialog._mode.currentData() == EditExportMode.PRECISE.value
        assert dialog._format.currentData() == ".mp4"
        assert Path(dialog._destination.text()) == root / "video-edited.mp4"
        dialog._mode.setCurrentIndex(dialog._mode.findData(EditExportMode.STREAM_COPY.value))
        assert "keyframe" in dialog._mode_note.text()
        dialog._format.setCurrentIndex(dialog._format.findData(".mkv"))
        assert Path(dialog._destination.text()) == root / "video-edited.mkv"
        dialog.primary.click()
        assert dialog.request == EditRequest(page.source, TrimRange(1100, 3500),
                                             root / "video-edited.mkv", EditExportMode.STREAM_COPY)
        page._export_service.submit.assert_not_called()
    finally:
        dialog.deleteLater()


def test_arranged_and_audio_export_formats(editor):
    page, manager, root = editor
    split_three(page, manager, root)
    page._move_clip(page.clip_track.clips[0].clip_id, 2)
    dialog = export_dialog(page)
    try:
        assert dialog._mode.count() == 1
        assert "temporary disk space" in dialog._mode_note.text()
        dialog.primary.click()
        assert isinstance(dialog.request, SequenceEditRequest)
        assert dialog.request.track == page.clip_track
    finally:
        dialog.deleteLater()
    open_source(page, manager, root / "audio.mka", audio_only=True)
    dialog = export_dialog(page)
    try:
        assert dialog._format.count() == 1
        assert dialog._format.currentData() == ".mka"
    finally:
        dialog.deleteLater()


def test_export_omissions_and_overwrite_confirmation(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    source = replace(page.source, omitted_tracks=(EditTrack(4, "subtitle", "ass"),))
    dialog = export_dialog(page, source=source)
    destination = root / "existing.mkv"
    destination.write_bytes(b"existing")
    try:
        dialog._format.setCurrentIndex(dialog._format.findData(".mkv"))
        assert not dialog.primary.isEnabled()
        dialog._acknowledge.setChecked(True)
        with patch("xenon.features.editing.presentation.export_dialog.ask_action") as ask:
            dialog._destination.setText(str(source.path))
            dialog.primary.click()
            assert dialog.request is None
            ask.assert_not_called()
            dialog._destination.setText(str(destination))
            ask.return_value = False
            dialog.primary.click()
            assert dialog.request is None
            ask.assert_called_once()
            def replace_while_confirming(*args, **kwargs):
                destination.write_bytes(b"changed")
                return True
            ask.side_effect = replace_while_confirming
            dialog.primary.click()
            assert dialog.request is None
            assert "changed" in dialog._error.message.lower()
            ask.side_effect = None
            ask.return_value = True
            dialog.primary.click()
            assert dialog.request.overwrite
            assert dialog.request.expected_destination_identity is not None
            assert dialog.request.acknowledge_omitted_tracks
            assert destination.read_bytes() == b"changed"
    finally:
        dialog.deleteLater()


def test_export_progress_completion_and_inspect_handoff(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._preview.start_playback()
    request = EditRequest(page.source, page.trim_range, root / "output.mp4")
    page._start_export(request)
    task = manager.get(page._export_id)
    assert page.is_exporting and not page._preview.playing
    assert not page._open.isEnabled() and not page._release.isEnabled()
    assert not page._timeline_panel.isEnabled()
    assert page._export_cancel.isEnabled()
    assert not page.select_file(page.source.path)
    page.clear_source()
    assert page.source == request.source
    manager.set_progress(task.id, 42.5)
    manager._event_bus.publish(TaskDetailChanged(task.id, "Encoding"))
    assert page._export_progress.value() == 425
    assert page._export_message.message == "Encoding"
    manager._event_bus.publish(TaskDetailChanged("unrelated", "Wrong"))
    assert page._export_message.message == "Encoding"
    request.output_path.write_bytes(b"verified output")
    task.result = EditResult(request.source.path, request.output_path, 15, 0.1,
                             request.mode, request.trim, request.duration_ms)
    manager.complete(task.id)
    assert not page.is_exporting and page._export.isEnabled()
    assert page.export_result == task.result
    assert page._inspect_export.isVisible()
    page.resize(692, 522)
    qtbot.waitUntil(lambda: page.scroll.horizontalScrollBar().maximum() == 0)
    requests = []
    page.handoff_requested.connect(requests.append)
    page._inspect_export.click()
    assert requests == [MediaHandoff(request.output_path, HandoffTarget.INSPECT)]
    page._convert_export.click()
    assert requests[-1] == MediaHandoff(request.output_path, HandoffTarget.CONVERT)
    request.output_path.unlink()
    page._inspect_export.click()
    page._convert_export.click()
    assert len(requests) == 2
    assert "unavailable" in page._export_message.message


def test_sequence_export_cancel_and_retry(editor):
    page, manager, root = editor
    split_three(page, manager, root)
    request = SequenceEditRequest(page.source, page.clip_track, root / "sequence.mp4")
    page._start_export(request)
    task = manager.get(page._export_id)
    page._export_service.submit.assert_called_once_with(request)
    page._export_cancel.click()
    assert task.status is TaskStatus.CANCELLING
    assert not page._export_cancel.isEnabled()
    manager._event_bus.publish(TaskDetailChanged(task.id, "Late detail"))
    assert "Cancelling" in page._export_message.message
    manager.mark_cancelled(task.id)
    assert not page.is_exporting
    assert page.clip_track == request.track
    assert page._export_message.message == "Export cancelled."
    page._start_export(request)
    manager.fail(page._export_id, "Synthetic failure")
    assert page._export_message.message == "Synthetic failure"
    assert page.export_result is None
    assert page._export.isEnabled()


def test_export_capability_refresh_and_fallback(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    service = page._capability_service
    available = service.availability
    service.availability = FFmpegCapabilityAvailability()
    service.refresh.return_value = True
    page._configure_export()
    service.refresh.assert_called_once()
    service.availability = available
    manager._event_bus.publish(FFmpegCapabilitiesChanged())
    assert "ready" in page._export_message.message
    page._export_service.submit.assert_not_called()
    dialog = export_dialog(page, capabilities=replace(available.capabilities, encoders=()))
    try:
        assert dialog._format.count() == 0
        assert not dialog.primary.isEnabled()
        dialog._mode.setCurrentIndex(dialog._mode.findData(EditExportMode.STREAM_COPY.value))
        assert dialog.primary.isEnabled()
    finally:
        dialog.deleteLater()
    page._seek(2000)
    page._split.click()
    while page.clip_track.clips:
        page._select_clip(page.clip_track.clips[0].clip_id)
        page._delete_clip()
    assert not page._export.isEnabled()


def test_preferred_export_folder_seeds_dialog(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    folder = root / "exports"
    folder.mkdir()
    page._default_directory = folder
    dialog = EditExportDialog(page, page.source, page.trim_range, page.clip_track,
                              page._capability_service.availability.capabilities, default_directory=folder)
    try:
        assert Path(dialog._destination.text()) == folder / "video-edited.mp4"
        dialog._format.setCurrentIndex(dialog._format.findData(".mkv"))
        assert Path(dialog._destination.text()) == folder / "video-edited.mkv"
        assert not list(folder.iterdir())
    finally:
        dialog.deleteLater()


def test_show_tracks_preserves_existing_arrangement_and_links(editor):
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    page._move_clip(first.clip_id, 2)
    original = page.clip_track
    page._seek(1200)
    page._show_tracks.click()
    timeline = page.edit_timeline
    assert timeline.equivalent_single_track() == original
    assert page.clip_track is None and page.trim_range is None
    assert page._clip_position == 1200 and page._play.isEnabled()
    assert page._lane_timeline.isVisible() and page._clip_timeline.isHidden()
    video = timeline.lane(LaneKind.VIDEO).clips[0]
    audio = timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(video.clip_id)
    assert set(timeline.selection(video.clip_id)) == {video.clip_id, audio.clip_id}
    assert all(set(rail._selected_ids) == {video.clip_id, audio.clip_id}
               for rail in page._lane_timeline.rails.values())
    assert page._link_toggle.text() == "Unlink"
    page._link_toggle.click()
    assert page.edit_timeline.selection(video.clip_id) == (video.clip_id,)
    assert page._play.isEnabled()  # identical placement, despite detachment
    assert page._link_toggle.text() == "Link"
    page._link_toggle.click()
    assert set(page.edit_timeline.selection(video.clip_id)) == {video.clip_id, audio.clip_id}


def test_independent_trim_split_move_and_lane_removal(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._apply_range(1000, 5000)
    page._show_tracks.click()
    original_video = page.edit_timeline.lane(LaneKind.VIDEO)
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    video = page.edit_timeline.lane(LaneKind.VIDEO)
    assert video.clips[0].source_range == original_video.clips[0].source_range
    page._lane_in.setText("00:00:02.000")
    page._lane_out.setText("00:00:04.000")
    page._commit_lane_trim()
    assert page._placement_mode is PlacementMode.FREE
    assert page.edit_timeline.lane(LaneKind.VIDEO) == video
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    assert (audio.start_ms, audio.source_range) == (1000, TrimRange(2000, 4000))
    assert page._play.isEnabled()
    assert page._independent is not None
    page._seek(2000)
    page._split.click()
    lane = page.edit_timeline.lane(LaneKind.AUDIO)
    assert len(lane.clips) == 2
    right = lane.clips[-1]
    page._clip_start.setText("00:00:06.000")
    page._commit_clip_start()
    assert page.edit_timeline.duration_ms == 7000
    assert page.edit_timeline.lane(LaneKind.VIDEO) == video
    current = page.edit_timeline
    page._move_clip(right.clip_id, 1500)
    assert page.edit_timeline is current
    assert page._range_message.message
    page._delete.click()
    page._delete.click()
    assert not page.edit_timeline.lane(LaneKind.AUDIO).clips
    assert page.edit_timeline.lane(LaneKind.VIDEO) == video
    assert page._export.isEnabled()
    dialog = export_dialog(page)
    try:
        assert dialog._mode.count() == 1
        assert dialog._format.currentData() == ".mp4"
        dialog.primary.click()
        assert isinstance(dialog.request, TimelineEditRequest)
        assert dialog.request.timeline is page.edit_timeline
    finally:
        dialog.deleteLater()


def test_lane_drag_has_shared_scale_and_preserves_other_lane(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._seek(3000)
    page._split.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[-1]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    video = page.edit_timeline.lane(LaneKind.VIDEO)
    page._free.click()
    rail = page._lane_timeline.rails[LaneKind.AUDIO]
    other = page._lane_timeline.rails[LaneKind.VIDEO]
    qtbot.waitUntil(lambda: rail.isVisible())
    assert rail.span_ms == other.span_ms == 9000
    assert rail._x(3000) == other._x(3000)
    start = QPoint(round(rail._x(4500)), rail.RAIL_TOP + 12)
    end = QPoint(round(rail._x(7500)), rail.RAIL_TOP + 12)
    qtbot.mousePress(rail, Qt.MouseButton.LeftButton, pos=start)
    qtbot.mouseMove(rail, end)
    qtbot.mouseRelease(rail, Qt.MouseButton.LeftButton, pos=end)
    assert page.edit_timeline.lane(LaneKind.AUDIO).clips[-1].start_ms == 6000
    assert page.edit_timeline.lane(LaneKind.VIDEO) == video
    assert rail.span_ms == other.span_ms
    page._seek(8500)
    assert rail.position_ms == other.position_ms == 8500
    assert rail._seek_duration == other._seek_duration == 9000


def test_ripple_rejects_linked_drift_and_reset_requires_consent(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._seek(3000)
    page._split.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    before = page.handoff_snapshot
    page._delete.click()
    assert page.handoff_snapshot == before
    assert "synchronized" in page._range_message.message
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=False):
        page._reset.click()
    assert page.handoff_snapshot == before
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=True):
        page._reset.click()
    assert page.edit_timeline is None
    assert page._lane_timeline.isHidden()
    assert page.trim_range == TrimRange(0, 6000)
    assert page._play.isEnabled()


def test_audio_only_lane_export_checks_snapshot_and_result(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    video = page.edit_timeline.lane(LaneKind.VIDEO).clips[0]
    page._select_clip(video.clip_id)
    page._link_toggle.click()
    stale = TimelineEditRequest(page.source, page.edit_timeline, root / "stale.mp4")
    page._delete.click()
    page._start_export(stale)
    page._export_service.submit.assert_not_called()
    assert "changed" in page._export_message.message
    dialog = export_dialog(page)
    try:
        assert dialog._format.count() == 1
        assert dialog._format.currentData() == ".mka"
        dialog.primary.click()
        request = dialog.request
        assert isinstance(request, TimelineEditRequest)
        assert request.timeline is page.edit_timeline
        page._start_export(request)
        task = manager.get(page._export_id)
        page._export_service.submit.assert_called_once_with(request)
        assert not page._timeline_panel.isEnabled()
        task.result = EditResult(request.source.path, request.output_path, 30, 0.1,
                                 request.mode, None, request.duration_ms)
        manager.complete(task.id)
        assert page.export_result is None
        assert "invalid result" in page._export_message.message
        page._start_export(request)
        task = manager.get(page._export_id)
        task.result = EditResult(request.source.path, request.output_path, 30, 0.1,
                                 request.mode, None, request.duration_ms, requested_timeline=request.timeline)
        manager.complete(task.id)
        assert page.export_result is task.result
    finally:
        dialog.deleteLater()
    page._select_clip(page.edit_timeline.lane(LaneKind.AUDIO).clips[0].clip_id)
    page._delete.click()
    assert not page._export.isEnabled()
    assert not page._play.isEnabled()
    page.clear_source()
    assert page.edit_timeline is None
    assert page._lane_timeline.isHidden()
    open_source(page, manager, root / "audio.mka", audio_only=True)
    assert not page._show_tracks.isEnabled()


def test_lane_mode_gap_closure_preserves_link_contract(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._seek(3000)
    page._split.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    page._free.click()
    page._delete.click()
    before = page.edit_timeline
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=False):
        page._insert.click()
    assert page.edit_timeline is before and page._free.isChecked()
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=True):
        page._insert.click()
    assert page.edit_timeline is before and page._free.isChecked()
    assert "synchronized" in page._range_message.message


def test_lane_controls_fit_minimum_workspace_and_scrub_independently(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._link_toggle.click()
    page._free.click()
    page._move_clip(page._selected_clip_id, 1000)
    assert page._play.isEnabled()
    page._seek(3500)
    assert page._preview.position_ms == 2500
    assert page._preview.independent_audio.position_ms == 3500
    page._toggle_playback()
    assert page._preview.playing
    assert page._preview.independent_audio.playing
    page._pause_preview()
    page.resize(692, 522)
    qtbot.waitUntil(lambda: page.scroll.horizontalScrollBar().maximum() == 0)
    assert page._lane_timeline.rails[LaneKind.VIDEO].width() == page._lane_timeline.rails[LaneKind.AUDIO].width()


def test_tracks_toggle_restores_trim_and_playhead_without_prompt(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._apply_range(1000, 5000)
    page._seek(2500)
    page._show_tracks.click()
    assert page._show_tracks.text() == "Single track"
    assert page._clip_position == 1500
    with patch("xenon.features.editing.presentation.page.ask_action") as ask:
        page._show_tracks.click()
        ask.assert_not_called()
    assert page.edit_timeline is None and page.clip_track is None
    assert page.trim_range == TrimRange(1000, 5000)
    assert page._state.position_ms == 2500
    assert page._timeline.isVisible() and page._lane_timeline.isHidden()
    assert page._show_tracks.text() == "Tracks"
    assert page._split.isEnabled()


def test_tracks_toggle_preserves_split_and_reordered_clips(editor):
    page, manager, root = editor
    first, _, _ = split_three(page, manager, root)
    page._move_clip(first.clip_id, 2)
    original = page.clip_track
    page._seek(1100)
    page._show_tracks.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[1]
    page._select_clip(audio.clip_id)
    with patch("xenon.features.editing.presentation.page.ask_action") as ask:
        page._show_tracks.click()
        ask.assert_not_called()
    assert page.edit_timeline is None and page.clip_track == original
    assert page._clip_position == 1100
    assert page._selected_clip_id == original.clips[1].clip_id
    assert page._clip_timeline.isVisible() and page._play.isEnabled()


def test_tracks_toggle_differing_lanes_requires_explicit_replacement(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    page._free.click()
    page._move_clip(audio.clip_id, 1000)
    original = page.edit_timeline
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=False):
        page._show_tracks.click()
    assert page.edit_timeline is original
    with patch("xenon.features.editing.presentation.page.ask_action", return_value=True) as ask:
        page._show_tracks.click()
    assert ask.call_args.kwargs["primary"] == "Keep audio"
    assert page.edit_timeline is None
    assert len(page.clip_track.clips) == 1
    assert page.clip_track.clips[0].start_ms == 1000
    assert page.clip_track.duration_ms == 7000
    assert page._play.isEnabled()
    page._show_tracks.click()
    timeline = page.edit_timeline
    assert timeline.equivalent_single_track() is not None
    assert timeline.lane(LaneKind.VIDEO).clips[0].start_ms == 1000


def drag_edge(qtbot, rail, start_ms, end_ms, *, shift=False):
    start = QPoint(round(rail._x(start_ms)), rail.RAIL_TOP + 12)
    end = QPoint(round(rail._x(end_ms)), rail.RAIL_TOP + 12)
    modifier = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    qtbot.mousePress(rail, Qt.MouseButton.LeftButton, modifier, start)
    qtbot.mouseMove(rail, end)
    qtbot.mouseRelease(rail, Qt.MouseButton.LeftButton, modifier, end)


def test_track_edge_drag_trims_linked_then_detached_clips(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    video = page._lane_timeline.rails[LaneKind.VIDEO]
    audio = page._lane_timeline.rails[LaneKind.AUDIO]
    qtbot.waitUntil(lambda: video.isVisible())
    page._seek(3500)
    drag_edge(qtbot, video, 6000, 3500)
    assert page._clip_position == 3500
    assert page.edit_timeline.lane(LaneKind.VIDEO).clips[0].source_range == TrimRange(0, 3500)
    assert page.edit_timeline.lane(LaneKind.AUDIO).clips[0].source_range == TrimRange(0, 3500)
    page._link_toggle.click()
    before = page.edit_timeline.lane(LaneKind.AUDIO)
    page._seek(1000)
    drag_edge(qtbot, video, 0, 1000)
    clip = page.edit_timeline.lane(LaneKind.VIDEO).clips[0]
    assert clip.source_range == TrimRange(1000, 3500)
    assert clip.start_ms == 1000
    assert page.edit_timeline.lane(LaneKind.AUDIO) == before
    assert page._free.isChecked()
    assert page._clip_position == 1000
    # Pick the audio rail and trim at the shared playback cursor.
    page._seek(2500)
    drag_edge(qtbot, audio, 3500, 2500)
    assert page.edit_timeline.lane(LaneKind.VIDEO).clips[0] == clip
    assert page.edit_timeline.lane(LaneKind.AUDIO).clips[0].source_range == TrimRange(0, 2500)
    assert page._active_lane is LaneKind.AUDIO


def test_clip_edge_drag_rejects_overlap_and_shift_bypasses_snap(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._seek(3000)
    page._split.click()
    rail = page._lane_timeline.rails[LaneKind.VIDEO]
    qtbot.waitUntil(lambda: rail.isVisible())
    first = page.edit_timeline.lane(LaneKind.VIDEO).clips[0]
    page._select_clip(first.clip_id)
    before = page.edit_timeline
    page._seek(4000)
    drag_edge(qtbot, rail, 3000, 4000)
    assert page.edit_timeline is before
    assert page._range_message.message
    page._seek(2537)
    drag_edge(qtbot, rail, 3000, 2500, shift=True)
    end = page.edit_timeline.lane(LaneKind.VIDEO).clips[0].source_range.end_ms
    assert abs(end - 2500) < 30 and end != 2537
    assert page._clip_position == 2537


def test_arranged_single_clip_edges_are_trimmable(editor, qtbot):
    page, manager, root = editor
    first, second, third = split_three(page, manager, root)
    rail = page._clip_timeline
    qtbot.waitUntil(lambda: rail.isVisible())
    page._select_clip(second.clip_id)
    page._seek(3500)
    drag_edge(qtbot, rail, 4000, 3500)
    assert page.clip_track.clips[0] == first
    assert page.clip_track.clips[1].source_range == TrimRange(2000, 3500)
    assert page.clip_track.clips[2] == third
    assert page._free.isChecked()
    assert page._clip_position == 3500


def test_split_uses_active_lane_under_playhead_not_old_selection(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    video = page.edit_timeline.lane(LaneKind.VIDEO)
    page._seek(3000)
    page._split.click()
    assert len(page.edit_timeline.lane(LaneKind.AUDIO).clips) == 2
    assert page._selected_clip_id == page.edit_timeline.lane(LaneKind.AUDIO).clips[-1].clip_id
    ruler = page._lane_timeline.rails[LaneKind.VIDEO]
    qtbot.mouseClick(ruler, Qt.MouseButton.LeftButton, pos=QPoint(round(ruler._x(1000)), 15))
    assert page._active_lane is LaneKind.AUDIO
    assert page._split.isEnabled()
    page._seek(1000)
    page._select_clip(None)
    assert page._split.isEnabled()
    page._split.click()
    assert len(page.edit_timeline.lane(LaneKind.AUDIO).clips) == 3
    assert page.edit_timeline.lane(LaneKind.VIDEO) == video
    assert not page._split.isEnabled()  # exact cut boundary


def test_keyboard_split_targets_focused_rail(editor, qtbot):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    page._link_toggle.click()
    assert page._active_lane is LaneKind.VIDEO
    audio = page._lane_timeline.rails[LaneKind.AUDIO]
    page._seek(2000)
    qtbot.keyClick(audio, Qt.Key.Key_S)
    assert page._active_lane is LaneKind.AUDIO
    assert len(page.edit_timeline.lane(LaneKind.AUDIO).clips) == 2
    assert len(page.edit_timeline.lane(LaneKind.VIDEO).clips) == 1
    assert page._lane_timeline._labels[LaneKind.AUDIO].property("textRole") == "primary"


def test_basic_trim_preview_silences_excluded_source_regions(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    clock = [1000]
    page._sequence._clock_ms = lambda: clock[0]
    page._apply_range(1000, 3500)
    assert page._preview.gap
    page._play.click()
    assert page._sequence.playing and not page._preview.playing
    clock[0] += 1000
    page._tick_sequence()
    assert page._state.position_ms == 1000
    assert page._preview.playing and not page._preview.gap
    clock[0] += 2500
    page._preview.position_ms = 3500
    page._tick_sequence()
    assert page._state.position_ms == 3500
    assert page._preview.gap and not page._preview.playing
    assert page._sequence.playing
    clock[0] += 2500
    page._tick_sequence()
    assert page._state.position_ms == 6000
    assert page._preview.gap and not page._sequence.playing
    page._seek(2500)
    assert not page._preview.gap and page._preview.position_ms == 2500
    assert page.trim_range == TrimRange(1000, 3500)
    page._seek(4000)
    assert page._preview.gap


def test_independent_preview_gaps_and_release_on_source_change(editor):
    page, manager, root = editor
    open_source(page, manager, root / "video.mkv")
    page._show_tracks.click()
    audio = page.edit_timeline.lane(LaneKind.AUDIO).clips[0]
    page._select_clip(audio.clip_id)
    page._link_toggle.click()
    page._free.click()
    page._move_clip(audio.clip_id, 1000)
    secondary = page._preview.independent_audio
    clock = [1000]
    page._independent._clock_ms = lambda: clock[0]
    page._seek(0)
    page._play.click()
    assert page._preview.playing and secondary.gap and not secondary.playing
    clock[0] += 1000
    page._preview.position_ms = 1000
    page._tick_sequence()
    assert page._preview.playing and secondary.playing
    assert secondary.position_ms == 0
    clock[0] += 5000
    page._preview.position_ms = 6000
    secondary.position_ms = 5000
    page._tick_sequence()
    assert page._preview.gap and not page._preview.playing
    assert secondary.playing
    page.clear_source()
    assert page._independent is None
    assert not secondary.playing and secondary.source is None
    assert not page._sequence_timer.isActive()


def test_adjustment_controls_and_export_snapshot(editor):
    page, manager, root = editor
    open_source(page, manager, root / "geometry.mkv", geometry=True)
    assert page._adjustment_panel.isHidden()
    page._adjustment_toggle.click()
    panel = page._adjustment_panel
    assert panel.isVisible()
    panel._rotation.setCurrentIndex(panel._rotation.findData(90))
    panel._horizontal.setChecked(True)
    assert page._adjustments.video == VideoAdjustment(rotation=90, flip_horizontal=True)
    panel._kind.setCurrentIndex(panel._kind.findData("crop"))
    # Applying an out-of-bounds crop does not modify the snapshot.
    panel._crop_fields[0].setValue(8)
    panel._apply_crop.click()
    assert page._adjustments.video.crop is None
    assert panel._crop_error.isVisible()
    for field, value in zip(panel._crop_fields, (8, 4, 64, 40)):
        field.setValue(value)
    panel._apply_crop.click()
    assert page._adjustments.video.crop == CropRect(8, 4, 64, 40)
    assert "40 × 64" in panel._geometry.text()

    panel._kind.setCurrentIndex(panel._kind.findData("audio"))
    panel._stream.setCurrentIndex(1)
    panel._gain.setValue(50)
    panel._mute.setChecked(True)
    assert page._adjustments.audio == (AudioAdjustment(2, 50, True),)
    panel._stream.setCurrentIndex(0)
    assert panel._gain.value() == 100 and not panel._mute.isChecked()
    assert page._preview.set_adjustments.call_args.args[0] == page._adjustments
    dialog = export_dialog(page)
    try:
        assert dialog._mode.count() == 1
        assert "adjustments require precise export" in dialog._mode_note.text()
        dialog.primary.click()
        request = dialog.request
        assert request.adjustments == page._adjustments
        assert request.mode is EditExportMode.PRECISE
    finally:
        dialog.deleteLater()
    # A previously configured export must not submit a different adjustment snapshot.
    panel._reset.click()
    assert page._adjustments == EditAdjustments()
    assert page._preview.set_adjustments.call_args.args[0] == EditAdjustments()
    page._start_export(request)
    page._export_service.submit.assert_not_called()
    assert "adjustments changed" in page._export_message.message
    panel._kind.setCurrentIndex(panel._kind.findData("video"))
    panel._rotation.setCurrentIndex(panel._rotation.findData(180))
    open_source(page, manager, root / "another.mkv", geometry=True)
    assert page._adjustments == EditAdjustments()
    assert page._adjustment_panel.isHidden()


def test_adjustments_follow_retained_lanes_and_lock_during_export(editor):
    page, manager, root = editor
    open_source(page, manager, root / "geometry.mkv", geometry=True)
    adjustments = EditAdjustments(VideoAdjustment(rotation=270), (AudioAdjustment(1, 75),))
    page._commit_adjustments(adjustments)
    page._show_tracks.click()
    timeline = page.edit_timeline
    video_id = timeline.lane(LaneKind.VIDEO).clips[0].clip_id
    audio_id = timeline.lane(LaneKind.AUDIO).clips[0].clip_id
    unlinked = timeline.unlink(audio_id)
    page._commit_lanes(unlinked.remove(video_id, ripple=False), audio_id)
    assert page._effective_adjustments() == EditAdjustments(audio=adjustments.audio)
    assert page._adjustments == adjustments  # retained if the user later restores that lane
    assert page._adjustment_panel._kind.currentData() == "audio"
    dialog = export_dialog(page)
    try:
        assert dialog._format.currentData() == ".mka"
        dialog.primary.click()
        request = dialog.request
        assert request.adjustments == EditAdjustments(audio=adjustments.audio)
    finally:
        dialog.deleteLater()
    page._start_export(request)
    assert page.is_exporting
    assert not page._adjustment_toggle.isEnabled()
    assert not page._adjustment_panel.isEnabled()
    page._commit_adjustments(EditAdjustments())
    assert page._adjustments == adjustments
    task = manager.get(page._export_id)
    task.result = EditResult(request.source.path, request.output_path, 50, 0.1, request.mode,
                             None, request.duration_ms, requested_timeline=request.timeline,
                             requested_adjustments=request.adjustments)
    manager.complete(task.id)
    assert page.export_result == task.result
    assert page._adjustment_toggle.isEnabled()


def test_adjustment_panel_without_video_geometry_or_audio_only(editor):
    page, manager, root = editor
    open_source(page, manager, root / "unknown.mkv")
    page._adjustment_toggle.click()
    panel = page._adjustment_panel
    assert not panel._video_controls.isEnabled()
    assert "unavailable" in panel._geometry.text()
    open_source(page, manager, root / "audio.mka", audio_only=True)
    page._adjustment_toggle.click()
    assert panel._kind.count() == 1 and panel._kind.currentData() == "audio"
    panel._gain.setValue(125)
    assert page._adjustments.audio == (AudioAdjustment(1, 125),)
