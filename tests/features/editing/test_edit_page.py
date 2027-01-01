"""GUI regressions for the editor workspace without a native decoder/audio device."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Signal, Qt, QPoint
from PySide6.QtWidgets import QWidget

from xenon.features.editing.domain.models import TrimRange
from xenon.features.editing.presentation.page import EditPage
from xenon.gui.theme.tokens import Dimensions
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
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
        self.set_volume = Mock()
        self.set_audio_track = Mock()
        self.set_gap_preview = Mock(side_effect=lambda active: self.pause() if active else None)
        self.seek = Mock(side_effect=self._set_position)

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
    page = EditPage(bus, manager, probe, preview_factory=FakePreview)
    qtbot.addWidget(page)
    page.resize(840, 522)
    page.show()
    try:
        yield page, manager, tmp_path.resolve()
    finally:
        page.dispose()
        manager.shutdown()


def open_source(page, manager, path: Path, *, audio_only=False, duration=6.0):
    path.write_bytes(b"synthetic")
    assert page.select_file(path)
    task = manager.get(page._probe_id)
    streams = (AudioStream(1, "audio", "aac"), AudioStream(2, "audio", "aac"))
    if not audio_only:
        streams = (VideoStream(0, "video", "h264"), *streams)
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
    page._preview.position_changed.emit(2800)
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
    assert page._sequence.track is None
