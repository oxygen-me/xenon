"""Non-destructive single-source editor workspace."""

from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from xenon.features.editing.presentation.preview import MediaPreview
from xenon.features.editing.presentation.timeline import TrimTimeline
from xenon.features.editing.presentation.timeline_state import (
    TimelineState, format_timecode, parse_timecode,
)
from xenon.features.editing.validation.source import (
    build_edit_source, capture_source_identity, verify_source_identity,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspacePage, workspace_label
from xenon.gui.icons import set_themed_icon
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.shared.errors import ValidationError
from xenon.shared.events.types import TaskFinished
from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.models import TaskStatus


def _button(text, callback, *, icon=None):
    widget = QPushButton(text)
    widget.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
    widget.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if icon:
        set_themed_icon(widget, icon)
    widget.clicked.connect(callback)
    return widget


class EditPage(WorkspacePage):
    """Inspect asynchronously, preview locally, and edit source-relative in/out points."""

    def __init__(self, event_bus, task_manager, media_probe_service, parent=None, *,
                 preview_factory=MediaPreview):
        super().__init__("Edit", parent)
        self.setObjectName("editPage")
        self.body.setSpacing(Spacing.MD)
        self.body.setContentsMargins(*([Spacing.LG] * 4))
        self._task_manager = task_manager
        self._media_probe_service = media_probe_service
        self._probe_id = None
        self._identity = None
        self._source = None
        self._state = TimelineState()
        self._disposed = False
        self._last_directory = ""
        self._preview_load_error = ""
        self._build_ui(preview_factory)
        self._subscription = event_bus.subscribe(TaskFinished, self._on_probe_finished)
        self._refresh()

    @property
    def source(self):
        return self._source

    @property
    def selected_path(self):
        return self._identity.path if self._identity is not None else None

    @property
    def trim_range(self):
        return self._state.trim if self._source is not None else None

    @property
    def is_inspecting(self):
        return self._probe_id is not None

    def _build_ui(self, preview_factory):
        self.body.removeWidget(self.title_label)
        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        row.addWidget(self.title_label, 1)
        self._open = _button("Open file…", self._browse, icon="add")
        self._release = _button("Close file", self.clear_source)
        row.addWidget(self._open)
        row.addWidget(self._release)
        self.body.addLayout(row)

        self._file_label = FeedbackLabel("No file selected", elide=True)
        self._file_label.setProperty("textRole", "primary")
        self._source_details = workspace_label("", "secondary")
        self._source_details.setWordWrap(False)
        self._source_details.hide()
        source_row = QHBoxLayout()
        source_row.setSpacing(Spacing.SM)
        source_row.addWidget(self._file_label, 1)
        source_row.addWidget(self._source_details)
        self.body.addLayout(source_row)
        self._source_message = FeedbackLabel(elide=True)
        self.body.addWidget(self._source_message)
        self._source_message.hide()

        self._preview = preview_factory()
        self._preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.body.addWidget(self._preview, 1)
        self._preview.changed.connect(self._refresh_preview)
        self._preview.position_changed.connect(self._on_position)

        transport = QHBoxLayout()
        transport.setSpacing(Spacing.SM)
        self._play = _button("Play", self._toggle_playback, icon="play")
        self._play.setMinimumWidth(86)
        self._back = _button("Start", lambda: self._seek(0))
        transport.addWidget(self._play)
        transport.addWidget(self._back)
        self._position = workspace_label("", "secondary")
        self._position.setWordWrap(False)
        self._position.setAccessibleName("Playback position and source duration")
        transport.addWidget(self._position)
        transport.addStretch()
        self._audio_tracks = QComboBox()
        self._audio_tracks.setAccessibleName("Preview audio track")
        self._audio_tracks.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        self._audio_tracks.activated.connect(self._preview.set_audio_track)
        self._audio_tracks.hide()
        transport.addWidget(self._audio_tracks)
        self._volume_label = QLabel("Volume")
        transport.addWidget(self._volume_label)
        self._volume = QSlider(Qt.Orientation.Horizontal)
        self._volume.setObjectName("editorVolume")
        self._volume.setAccessibleName("Preview volume")
        self._volume.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._volume.setRange(0, 100)
        self._volume.setFixedWidth(85)
        self._volume.setValue(25)
        self._volume.valueChanged.connect(self._preview.set_volume)
        self._volume.setToolTip("Preview volume (does not change export)")
        transport.addWidget(self._volume)
        self.body.addLayout(transport)
        self._preview_message = FeedbackLabel(elide=True)
        self.body.addWidget(self._preview_message)
        self._preview_message.hide()

        panel = QWidget()
        panel.setProperty("workspacePanel", True)
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        timeline_layout = QVBoxLayout(panel)
        timeline_layout.setContentsMargins(*([Spacing.MD] * 4))
        timeline_layout.setSpacing(Spacing.SM)
        header = QHBoxLayout()
        header.addWidget(workspace_label("Trim range", "subheading"))
        header.addStretch()
        self._range_duration = workspace_label("", "secondary")
        self._range_duration.setWordWrap(False)
        header.addWidget(self._range_duration)
        self._reset = _button("Reset range", self._reset_range)
        header.addWidget(self._reset)
        timeline_layout.addLayout(header)
        self._timeline = TrimTimeline()
        self._timeline.seek_started.connect(self._preview.pause)
        self._timeline.seek_requested.connect(self._seek)
        self._timeline.boundary_requested.connect(self._drag_boundary)
        timeline_layout.addWidget(self._timeline)
        fields = QHBoxLayout()
        fields.setSpacing(Spacing.SM)
        self._in_field = self._time_field("In point")
        self._out_field = self._time_field("Out point")
        self._set_in = _button("Set In", lambda: self._set_boundary_at_playhead("start"))
        self._set_in.setToolTip("Set the in point to the current playhead")
        self._set_out = _button("Set Out", lambda: self._set_boundary_at_playhead("end"))
        self._set_out.setToolTip("Set the out point to the current playhead")
        for label, field, button in (
            ("In", self._in_field, self._set_in), ("Out", self._out_field, self._set_out),
        ):
            title = QLabel(label)
            title.setBuddy(field)
            fields.addWidget(title)
            fields.addWidget(field)
            fields.addWidget(button)
        fields.addStretch()
        timeline_layout.addLayout(fields)
        self._range_message = FeedbackLabel()
        self._range_message.setWordWrap(True)
        timeline_layout.addWidget(self._range_message)
        self._range_message.hide()
        self.body.addWidget(panel)

    def _time_field(self, name):
        field = QLineEdit()
        field.setAccessibleName(name)
        field.setToolTip("HH:MM:SS.mmm")
        field.setMinimumWidth(112)
        field.setMaximumWidth(180)
        field.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        field.setMaxLength(23)
        field.editingFinished.connect(self._commit_fields)
        return field

    def _browse(self):
        if self._disposed:
            return
        name, _ = QFileDialog.getOpenFileName(self, "Open media file", self._last_directory)
        if name:
            self.select_file(Path(name))

    def select_file(self, path: Path):
        if self._disposed:
            return False
        try:
            identity = capture_source_identity(path)
        except ValidationError as error:
            self._set_source_message(str(error), FeedbackTone.ERROR)
            return False

        self.clear_source()
        self._identity = identity
        self._last_directory = str(identity.path.parent)
        self._file_label.set_feedback(str(identity.path))
        try:
            self._probe_id = self._media_probe_service.submit(identity.path).id
        except Exception as error:
            self._set_source_message(f"Could not inspect media: {error}", FeedbackTone.ERROR)
            self._refresh()
            return False
        self._set_source_message("Inspecting media…", FeedbackTone.INFO)
        self._refresh()
        return True

    def clear_source(self):
        task_id, self._probe_id = self._probe_id, None
        self._source = self._identity = None
        self._state = TimelineState()
        self._preview_load_error = ""
        self._preview.release()
        if task_id is not None:
            task = self._task_manager.get(task_id)
            if task is not None and task.status in (TaskStatus.PENDING, TaskStatus.RUNNING):
                self._task_manager.request_cancellation(task_id)
        self._file_label.set_feedback("No file selected")
        self._file_label.setToolTip("")
        self._source_details.clear()
        self._source_details.hide()
        self._set_source_message("")
        self._set_range_message("")
        self._refresh()

    def _on_probe_finished(self, event):
        if self._disposed or event.task_id != self._probe_id:
            return
        self._probe_id = None
        task = self._task_manager.get(event.task_id)
        if task is None or task.status != TaskStatus.COMPLETED or not isinstance(task.result, MediaInfo):
            message = ("Inspection cancelled." if task and task.status == TaskStatus.CANCELLED
                       else task.error if task and task.error else "Media inspection failed.")
            self._set_source_message(message, FeedbackTone.ERROR)
        else:
            try:
                self._source = build_edit_source(self._identity, task.result)
                self._state = TimelineState.for_duration(self._source.duration_ms)
            except ValidationError as error:
                self._source = None
                self._state = TimelineState()
                self._set_source_message(str(error), FeedbackTone.ERROR)
            else:
                tracks = len(self._source.audio_tracks)
                info = "Video" if self._source.video_track is not None else "Audio"
                if tracks:
                    info += f" · {tracks} audio track{'s' if tracks != 1 else ''}"
                self._source_details.setText(info)
                self._source_details.show()
                self._set_source_message("")
                # A native playback failure is independent of the valid edit timeline.
                try:
                    self._preview.load(self._source)
                except Exception as error:
                    self._preview.release()
                    self._preview_load_error = f"Preview unavailable: {error}"
        self._refresh()

    def _set_source_message(self, message, tone=FeedbackTone.NEUTRAL):
        self._source_message.set_feedback(message, tone)
        self._source_message.setVisible(bool(message))

    def _set_range_message(self, message):
        self._range_message.set_feedback(message, FeedbackTone.WARNING)
        self._range_message.setVisible(bool(message))

    def _verify_source(self):
        if self._source is None:
            return False
        try:
            verify_source_identity(self._source.identity)
            return True
        except ValidationError as error:
            self.clear_source()
            self._set_source_message(str(error), FeedbackTone.ERROR)
            return False

    def _toggle_playback(self):
        if self._preview.playing or self._verify_source():
            self._preview.toggle_playback()

    def _seek(self, position):
        if not self._preview.can_seek or self._source is None:
            return
        # No filesystem stat or probe in the drag path.
        self._state = self._state.seek(position)
        self._preview.seek(self._state.position_ms)
        self._refresh_position()

    def _on_position(self, position):
        if self._source is not None and not self._timeline.is_scrubbing:
            self._state = self._state.seek(position)
            self._refresh_position()

    def _drag_boundary(self, boundary, position):
        if self._source is not None:
            self._state = self._state.drag_boundary(boundary, position)
            self._set_range_message("")
            self._refresh_range()

    def _set_boundary_at_playhead(self, boundary):
        if self._source is None:
            return
        start, end = self._state.start_ms, self._state.end_ms
        if boundary == "start":
            start = self._state.position_ms
        else:
            end = self._state.position_ms
        self._apply_range(start, end)

    def _commit_fields(self):
        if self._source is None:
            return
        try:
            start = parse_timecode(self._in_field.text())
            end = parse_timecode(self._out_field.text())
        except ValidationError as error:
            self._set_range_message(str(error))
            self._refresh_range()
            return
        self._apply_range(start, end)

    def _apply_range(self, start, end):
        try:
            self._state = self._state.with_range(start, end)
        except ValidationError as error:
            self._set_range_message(str(error))
        else:
            self._set_range_message("")
        self._refresh_range()

    def _reset_range(self):
        self._state = self._state.reset_range()
        self._set_range_message("")
        self._refresh_range()

    def _refresh_position(self):
        self._position.setText(
            f"{format_timecode(self._state.position_ms)} / {format_timecode(self._state.duration_ms)}"
        )
        self._timeline.set_state(self._state, seekable=self._preview.can_seek)

    def _refresh_range(self):
        self._in_field.setText(format_timecode(self._state.start_ms))
        self._out_field.setText(format_timecode(self._state.end_ms))
        self._range_duration.setText(f"Duration  {format_timecode(self._state.trim.duration_ms)}")
        self._refresh_position()

    def _refresh_preview(self):
        # This signal may fire while the page is being disposed.
        self._play.setEnabled(self._preview.can_play)
        self._play.setText("Pause" if self._preview.playing else "Play")
        set_themed_icon(self._play, "pause" if self._preview.playing else "play")
        self._back.setEnabled(self._preview.can_seek)
        self._volume.setEnabled(self._preview.can_play)
        count = self._preview.audio_track_count
        with QSignalBlocker(self._audio_tracks):
            if self._audio_tracks.count() != count:
                self._audio_tracks.clear()
                self._audio_tracks.addItems([f"Track {index + 1}" for index in range(count)])
            self._audio_tracks.setCurrentIndex(self._preview.active_audio_track)
        self._audio_tracks.setVisible(count > 1)
        self._audio_tracks.setEnabled(self._preview.can_play)
        message = self._preview_load_error or self._preview.status
        self._preview_message.set_feedback(
            message, FeedbackTone.WARNING if self._preview.has_error or self._preview_load_error else FeedbackTone.NEUTRAL,
        )
        self._preview_message.setVisible(bool(message))
        self._refresh_position()

    def _refresh(self):
        self._release.setEnabled(self._identity is not None)
        for widget in (self._reset, self._in_field, self._out_field, self._set_in, self._set_out):
            widget.setEnabled(self._source is not None)
        self._refresh_range()
        self._refresh_preview()

    def hideEvent(self, event):
        self._preview.pause()
        super().hideEvent(event)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._subscription.cancel()
        self.clear_source()
