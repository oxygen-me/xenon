"""Non-destructive single-source editor workspace."""

from pathlib import Path

from PySide6.QtCore import QProcess, QRect, QRectF, QSize, Qt, QSignalBlocker, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
    QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from xenon.features.editing.domain.adjustments import EditAdjustments, VideoAdjustment, validate_adjustments
from xenon.features.editing.domain.models import EditRequest, EditResult, SequenceEditRequest, TimelineEditRequest, TrimRange
from xenon.features.editing.domain.multitrack import EditTimeline, LaneKind
from xenon.features.editing.domain.timeline import ClipTrack, TimelineClip
from xenon.features.editing.presentation.adjustment_panel import AdjustmentPanel
from xenon.features.editing.presentation.clip_timeline import ClipTimeline, PlacementMode
from xenon.features.editing.presentation.preview import MediaPreview
from xenon.features.editing.presentation.lane_timeline import LaneTimeline
from xenon.features.editing.presentation.export_dialog import EditExportDialog
from xenon.features.editing.presentation.sequence_playback import SequencePlayback
from xenon.features.editing.presentation.independent_playback import IndependentPlayback
from xenon.features.editing.presentation.timeline import TrimTimeline
from xenon.features.editing.presentation.volume import VolumeSlider
from xenon.features.editing.presentation.timeline_state import (
    TimelineState, format_timecode, parse_timecode,
)
from xenon.features.editing.validation.export import resolve_edit_plan
from xenon.features.editing.validation.source import (
    build_edit_source, capture_source_identity, verify_source_identity,
)
from xenon.gui.components.action_popup import ask_action
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspacePage, workspace_label
from xenon.gui.icons import get_icon, set_themed_icon
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.stylesheet import current_colors
from xenon.gui.theme.tokens import Dimensions, Radius, Spacing
from xenon.shared.errors import ValidationError
from xenon.shared.events.types import (
    FFmpegCapabilitiesChanged, TaskDetailChanged, TaskFinished, TaskProgressChanged, TaskStateChanged,
)
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, validate_handoff_file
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


class _ClipActionButton(QToolButton):
    """Flat editor toolbar button with tint-only pointer and checked states."""

    def __init__(self, icon, tooltip, callback, *, checkable=False):
        super().__init__()
        self._icon_name = icon
        self.setProperty("editorAction", True)
        self.setFixedSize(Dimensions.ICON_LARGE, Dimensions.ICON_LARGE)
        size = Dimensions.ICON_SMALL
        self.setIconSize(QSize(size, size))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCheckable(checkable)
        set_themed_icon(self, icon, size=size)
        self.clicked.connect(callback)

    def _icon_role(self):
        if not self.isEnabled():
            return "TEXT_DISABLED"
        if self.isDown():
            return "TEXT_PRIMARY" if self.isChecked() else "ACCENT"
        if self.isChecked():
            return "ACCENT"
        if self.underMouse():
            return "TEXT_PRIMARY"
        return "TEXT_SECONDARY"

    def paintEvent(self, event):
        colors = current_colors()
        painter = QPainter(self)
        if self.hasFocus():
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(colors.FOCUS), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(1, 1, -1, -1),
                Radius.CONTROL, Radius.CONTROL,
            )
        size = self.iconSize()
        rect = QRect(
            (self.width() - size.width()) // 2,
            (self.height() - size.height()) // 2,
            size.width(), size.height(),
        )
        icon = get_icon(self._icon_name, color=getattr(colors, self._icon_role()), size=size.width())
        icon.paint(painter, rect)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class EditPage(WorkspacePage):
    """Inspect, preview, edit and export a single local source."""

    handoff_requested = Signal(object)

    def __init__(self, event_bus, task_manager, media_probe_service, parent=None, *,
                 preview_factory=MediaPreview, export_service=None, capability_service=None, default_directory: Path | None = None):
        super().__init__("Edit", parent)
        self.setObjectName("editPage")
        self.body.setSpacing(Spacing.MD)
        self.body.setContentsMargins(*([Spacing.LG] * 4))
        self._task_manager = task_manager
        self._media_probe_service = media_probe_service
        self._export_service = export_service
        self._capability_service = capability_service
        self._export_id = None
        self._export_request = None
        self._export_result = None
        self._submitting_export = False
        self._configuring_export = False
        self._waiting_capabilities = False
        self._probe_id = None
        self._identity = None
        self._source = None
        self._adjustments = EditAdjustments()
        self._applied_preview_adjustments = EditAdjustments()
        self._state = TimelineState()
        self._clip_track = None
        self._edit_timeline = None
        self._equivalent_track = None
        self._active_lane = LaneKind.VIDEO
        self._selected_clip_id = None
        self._clip_position = 0
        self._placement_mode = PlacementMode.INSERT
        self._sequence_seekable = False
        self._independent = None
        self._preview_syncing = False
        self._disposed = False
        self._last_directory = ""
        self._default_directory = default_directory
        self._preview_load_error = ""
        self._build_ui(preview_factory)
        self._subscription = event_bus.subscribe(TaskFinished, self._on_probe_finished)
        self._export_subscriptions = (
            event_bus.subscribe(TaskFinished, self._on_export_finished),
            event_bus.subscribe(TaskProgressChanged, self._on_export_progress),
            event_bus.subscribe(TaskStateChanged, self._on_export_state),
            event_bus.subscribe(TaskDetailChanged, self._on_export_detail),
            event_bus.subscribe(FFmpegCapabilitiesChanged, self._on_export_capabilities),
        )
        self._refresh()

    @property
    def source(self):
        return self._source

    @property
    def selected_path(self):
        return self._identity.path if self._identity is not None else None

    @property
    def trim_range(self):
        return self._state.trim if self._source is not None and self._clip_track is None and self._edit_timeline is None else None

    @property
    def clip_track(self):
        return self._clip_track

    @property
    def edit_timeline(self):
        return self._edit_timeline

    @property
    def _arranged(self):
        return self._clip_track is not None or self._edit_timeline is not None

    @property
    def _arranged_duration(self):
        return self._edit_timeline.duration_ms if self._edit_timeline is not None else self._clip_track.duration_ms

    @property
    def _preview_track(self):
        return self._equivalent_track if self._edit_timeline is not None else self._clip_track

    @property
    def is_inspecting(self):
        return self._probe_id is not None

    @property
    def is_exporting(self):
        return self._export_id is not None or self._submitting_export

    @property
    def is_handoff_busy(self):
        return self._disposed or self.is_inspecting or self.is_exporting or self._configuring_export

    @property
    def handoff_snapshot(self):
        """Immutable input/edit state to check after modal replacement consent."""
        return self._identity, self.trim_range, self._clip_track, self._edit_timeline

    @property
    def export_result(self):
        return self._export_result

    def _build_ui(self, preview_factory):
        self.body.removeWidget(self.title_label)
        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        row.addWidget(self.title_label, 1)
        self._open = _button("Open file…", self._browse, icon="add")
        self._release = _button("Close file", self.clear_source)
        row.addWidget(self._open)
        row.addWidget(self._release)
        self._export = _button("Export…", self._configure_export)
        self._export.setProperty("primaryAction", True)
        self._export.setVisible(self._export_service is not None)
        row.addWidget(self._export)
        self.body.addLayout(row)
        self._build_export_status()

        self._file_label = FeedbackLabel("No file selected", elide=True)
        self._file_label.setProperty("textRole", "primary")
        self._source_details = workspace_label("", "secondary")
        self._source_details.setWordWrap(False)
        self._source_details.hide()
        source_row = QHBoxLayout()
        source_row.setSpacing(Spacing.SM)
        source_row.addWidget(self._file_label, 1)
        source_row.addWidget(self._source_details)
        self._adjustment_toggle = _button("Adjustments", self._toggle_adjustments, icon="settings")
        self._adjustment_toggle.setCheckable(True)
        self._adjustment_toggle.setToolTip("Video and audio adjustments for the edited media")
        source_row.addWidget(self._adjustment_toggle)
        self.body.addLayout(source_row)
        self._source_message = FeedbackLabel(elide=True)
        self.body.addWidget(self._source_message)
        self._source_message.hide()

        self._preview = preview_factory()
        self._preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        preview_row = QHBoxLayout()
        preview_row.setSpacing(Spacing.SM)
        preview_row.addWidget(self._preview, 1)
        self._adjustment_panel = AdjustmentPanel()
        self._adjustment_panel.proposed.connect(self._commit_adjustments)
        self._adjustment_panel.hide()
        preview_row.addWidget(self._adjustment_panel)
        self.body.addLayout(preview_row, 1)
        self._sequence = SequencePlayback(self._preview)
        self._sequence_timer = QTimer(self)
        self._sequence_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._sequence_timer.setInterval(20)
        self._sequence_timer.timeout.connect(self._tick_sequence)
        self._preview.changed.connect(self._refresh_preview)

        self._transport_widget = QWidget()
        transport = QHBoxLayout(self._transport_widget)
        transport.setContentsMargins(0, 0, 0, 0)
        transport.setSpacing(Spacing.SM)
        self._play = _button("Play", self._toggle_playback, icon="play")
        self._play.setMinimumWidth(86)
        self._back = _button("Start", lambda: self._seek(0))
        transport.addWidget(self._play)
        transport.addWidget(self._back)
        self._position = workspace_label("", "secondary")
        self._position.setWordWrap(False)
        self._position.setAccessibleName("Playback position and timeline duration")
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
        self._volume = VolumeSlider()
        self._volume.setObjectName("editorVolume")
        self._volume.setAccessibleName("Preview volume")
        self._volume.setValue(25)
        self._volume.valueChanged.connect(self._preview.set_volume)
        self._volume.setToolTip("Preview volume (does not change export)")
        transport.addWidget(self._volume)
        self.body.addWidget(self._transport_widget)
        self._preview_message = FeedbackLabel(elide=True)
        self.body.addWidget(self._preview_message)
        self._preview_message.hide()

        panel = QWidget()
        self._timeline_panel = panel
        panel.setProperty("workspacePanel", True)
        panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        timeline_layout = QVBoxLayout(panel)
        timeline_layout.setContentsMargins(*([Spacing.MD] * 4))
        timeline_layout.setSpacing(Spacing.SM)
        header = QHBoxLayout()
        header.setSpacing(Spacing.XS)
        header.addWidget(workspace_label("Timeline", "subheading"))
        header.addSpacing(Spacing.XS)
        self._split = _ClipActionButton("edit", "Split at playhead", self._split_at_playhead)
        self._delete = _ClipActionButton("delete", "Remove selected clip", self._delete_clip)
        self._reset = _ClipActionButton("reset", "Reset edit", self._reset_edit)
        for button in (self._split, self._delete, self._reset):
            header.addWidget(button)
        header.addSpacing(Spacing.XS)
        self._clip_mode_divider = QWidget()
        self._clip_mode_divider.setProperty("editorToolbarDivider", True)
        self._clip_mode_divider.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._clip_mode_divider.setFixedSize(1, Dimensions.ICON_MEDIUM)
        header.addWidget(self._clip_mode_divider, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(Spacing.XS)
        self._insert = _ClipActionButton(
            "insert", "Insert mode — reorder clips without gaps",
            lambda: self._change_mode(PlacementMode.INSERT), checkable=True,
        )
        self._free = _ClipActionButton(
            "free-placement", "Free placement — move clips independently",
            lambda: self._change_mode(PlacementMode.FREE), checkable=True,
        )
        self._mode_buttons = QButtonGroup(self)
        for button in (self._insert, self._free):
            self._mode_buttons.addButton(button)
            header.addWidget(button)
        self._insert.setChecked(True)
        header.addSpacing(Spacing.XS)
        self._show_tracks = _button("Tracks", self._toggle_lanes)
        self._show_tracks.setToolTip("Show linked video and audio on separate tracks")
        header.addWidget(self._show_tracks)
        header.addStretch()
        self._range_duration = workspace_label("", "secondary")
        self._range_duration.setWordWrap(False)
        header.addWidget(self._range_duration)
        timeline_layout.addLayout(header)
        self._timeline = TrimTimeline()
        self._timeline.seek_started.connect(self._pause_preview)
        self._timeline.boundary_drag_started.connect(self._pause_preview)
        self._timeline.seek_requested.connect(self._seek)
        self._timeline.boundary_requested.connect(self._drag_boundary)
        timeline_layout.addWidget(self._timeline)
        self._clip_timeline = ClipTimeline()
        self._clip_timeline.interaction_started.connect(self._pause_preview)
        self._clip_timeline.seek_requested.connect(self._seek_sequence)
        self._clip_timeline.clip_selected.connect(self._select_clip)
        self._clip_timeline.move_requested.connect(self._move_clip)
        self._clip_timeline.trim_requested.connect(self._trim_clip)
        self._clip_timeline.split_requested.connect(self._split_at_playhead)
        self._clip_timeline.delete_requested.connect(self._delete_clip)
        timeline_layout.addWidget(self._clip_timeline)
        self._clip_timeline.hide()
        self._lane_timeline = LaneTimeline()
        self._lane_timeline.interaction_started.connect(self._pause_preview)
        self._lane_timeline.seek_requested.connect(self._seek_sequence)
        self._lane_timeline.clip_selected.connect(lambda kind, clip_id: self._select_clip(clip_id))
        self._lane_timeline.move_requested.connect(self._move_clip)
        self._lane_timeline.trim_requested.connect(self._trim_clip)
        self._lane_timeline.lane_activated.connect(self._activate_lane)
        self._lane_timeline.split_requested.connect(self._split_at_playhead)
        self._lane_timeline.delete_requested.connect(self._delete_clip)
        timeline_layout.addWidget(self._lane_timeline)
        self._lane_timeline.hide()
        self._trim_fields = QWidget()
        fields = QHBoxLayout(self._trim_fields)
        fields.setContentsMargins(0, 0, 0, 0)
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
        timeline_layout.addWidget(self._trim_fields)
        self._clip_fields = QWidget()
        clip_fields = QHBoxLayout(self._clip_fields)
        clip_fields.setContentsMargins(0, 0, 0, 0)
        clip_fields.setSpacing(Spacing.SM)
        self._clip_picker = QComboBox()
        self._clip_picker.setAccessibleName("Selected clip")
        self._clip_picker.setMinimumWidth(98)
        self._clip_picker.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        self._clip_picker.activated.connect(self._pick_clip)
        clip_fields.addWidget(self._clip_picker)
        self._move_left = _ClipActionButton("move-left", "Move selected clip earlier", lambda: self._move_adjacent(-1))
        self._move_right = _ClipActionButton("move-right", "Move selected clip later", lambda: self._move_adjacent(1))
        clip_fields.addWidget(self._move_left)
        clip_fields.addWidget(self._move_right)
        start_label = QLabel("Start")
        self._clip_start = QLineEdit()
        self._clip_start.setAccessibleName("Clip timeline start")
        self._clip_start.setToolTip("Timeline position (HH:MM:SS.mmm)")
        self._clip_start.setMinimumWidth(112)
        self._clip_start.setMaximumWidth(180)
        self._clip_start.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        self._clip_start.setMaxLength(23)
        self._clip_start.editingFinished.connect(self._commit_clip_start)
        start_label.setBuddy(self._clip_start)
        clip_fields.addWidget(start_label)
        clip_fields.addWidget(self._clip_start)
        self._clip_source_range = FeedbackLabel(elide=True)
        clip_fields.addWidget(self._clip_source_range, 1)
        self._lane_field_spacer = QWidget()
        clip_fields.addWidget(self._lane_field_spacer, 1)
        self._lane_field_spacer.hide()
        timeline_layout.addWidget(self._clip_fields)
        self._clip_fields.hide()
        self._lane_fields = QWidget()
        lane_fields = QHBoxLayout(self._lane_fields)
        lane_fields.setContentsMargins(0, 0, 0, 0)
        lane_fields.setSpacing(Spacing.SM)
        self._link_toggle = _button("Unlink", self._toggle_clip_link)
        lane_fields.addWidget(self._link_toggle)
        self._lane_in = QLineEdit()
        self._lane_out = QLineEdit()
        for caption, field in (("Source in", self._lane_in), ("Source out", self._lane_out)):
            label = QLabel(caption)
            label.setBuddy(field)
            field.setAccessibleName(caption)
            field.setToolTip("Source-relative trim (HH:MM:SS.mmm)")
            field.setMinimumWidth(106)
            field.setMaximumWidth(150)
            field.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
            field.setMaxLength(23)
            field.editingFinished.connect(self._commit_lane_trim)
            lane_fields.addWidget(label)
            lane_fields.addWidget(field)
        lane_fields.addStretch()
        timeline_layout.addWidget(self._lane_fields)
        self._lane_fields.hide()
        self._range_message = FeedbackLabel()
        self._range_message.setWordWrap(True)
        timeline_layout.addWidget(self._range_message)
        self._range_message.hide()
        self.body.addWidget(panel)

    def _build_export_status(self):
        self._export_status = QWidget()
        row = QHBoxLayout(self._export_status)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Spacing.SM)
        self._export_message = FeedbackLabel(elide=True)
        row.addWidget(self._export_message, 1)
        self._export_progress = QProgressBar()
        self._export_progress.setAccessibleName("Editor export progress")
        self._export_progress.setMinimumWidth(90)
        self._export_progress.setMaximumWidth(180)
        row.addWidget(self._export_progress)
        self._export_cancel = _button("Cancel export", self._cancel_export)
        row.addWidget(self._export_cancel)
        self._open_export = _button("Open file", self._open_exported_file)
        self._reveal_export = _button("Show in Explorer", self._reveal_exported_file)
        self._inspect_export = _button("Inspect", self._inspect_exported_file)
        self._convert_export = _button("Convert", self._convert_exported_file)
        for button in (self._open_export, self._reveal_export, self._inspect_export, self._convert_export):
            row.addWidget(button)
        self.body.addWidget(self._export_status)
        self._export_status.hide()

    def _export_ready(self):
        return (self._export_service is not None and self._capability_service is not None
                and self._source is not None and not self._disposed
                and (not self._arranged or self._arranged_duration > 0))

    def _refresh_export_controls(self):
        busy = self.is_exporting
        locked = busy or self._configuring_export
        self._open.setEnabled(not locked and not self._disposed)
        self._release.setEnabled(self._identity is not None and not locked and not self._disposed)
        self._timeline_panel.setEnabled(not locked)
        self._transport_widget.setEnabled(not locked)
        self._adjustment_panel.setEnabled(not locked)
        self._refresh_adjustments(locked=locked)
        availability = self._capability_service.availability if self._capability_service is not None else None
        checking = availability is not None and availability.is_checking
        self._export.setEnabled(self._export_ready() and not locked and not checking)
        if checking:
            tooltip = "Checking FFmpeg export capabilities…"
        elif availability is not None and not availability.is_available:
            tooltip = "Check FFmpeg export capabilities"
        else:
            tooltip = "Configure and export the current edit"
        self._export.setToolTip(tooltip)
        self._export_progress.setVisible(busy)
        self._export_cancel.setVisible(busy)
        task = self._task_manager.get(self._export_id) if self._export_id is not None else None
        self._export_cancel.setEnabled(task is not None and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING))
        for button in (self._open_export, self._reveal_export, self._inspect_export, self._convert_export):
            button.setVisible(self._export_result is not None and not locked)
        show_status = busy or bool(self._export_message.message) or self._export_result is not None
        self._export_status.setVisible(show_status)
        self.body.setSpacing(Spacing.MD - Spacing.XS // 2 if show_status else Spacing.MD)

    def _export_feedback(self, message, tone=FeedbackTone.NEUTRAL):
        self._export_message.set_feedback(message, tone)
        self._refresh_export_controls()

    def _on_export_capabilities(self, event):
        if self._disposed:
            return
        if self._waiting_capabilities:
            availability = self._capability_service.availability
            if not availability.is_checking:
                self._waiting_capabilities = False
                self._export_feedback(
                    "Export tools ready. Choose Export." if availability.is_available else
                    (availability.error or "FFmpeg export tools are unavailable. Check tools in Settings."),
                    FeedbackTone.INFO if availability.is_available else FeedbackTone.WARNING,
                )
        self._refresh_export_controls()

    def _configure_export(self):
        if not self._export_ready() or self.is_exporting or self._configuring_export:
            return
        availability = self._capability_service.availability
        if not availability.is_available:
            if not availability.is_checking:
                self._waiting_capabilities = True
                self._export_feedback("Checking FFmpeg export capabilities…", FeedbackTone.INFO)
                if not self._capability_service.refresh():
                    self._waiting_capabilities = False
                    self._export_feedback("Unable to check export tools. Check tools in Settings.", FeedbackTone.WARNING)
            return
        if not self._verify_source():
            return
        self._pause_preview()
        self._configuring_export = True
        self._refresh_export_controls()
        dialog = None
        request = None
        try:
            options = {"default_directory": self._default_directory, "adjustments": self._effective_adjustments()}
            if self._edit_timeline is not None:
                options["timeline"] = self._edit_timeline
            dialog = EditExportDialog(self, self._source, self.trim_range, self._clip_track,
                                      availability.capabilities, **options)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                request = dialog.request
        except Exception as error:
            self._export_feedback(f"Could not configure export: {error}", FeedbackTone.ERROR)
        finally:
            if dialog is not None:
                dialog.deleteLater()
            self._configuring_export = False
            self._refresh_export_controls()
        if request is not None:
            self._start_export(request)

    def _start_export(self, request):
        if not self._export_ready() or self.is_exporting or self._configuring_export:
            return
        try:
            if request.source != self._source:
                raise ValidationError("The source changed. Configure export again.")
            if request.adjustments != self._effective_adjustments():
                raise ValidationError("The media adjustments changed. Configure export again.")
            if isinstance(request, TimelineEditRequest):
                if request.timeline != self._edit_timeline:
                    raise ValidationError("The track arrangement changed. Configure export again.")
            elif isinstance(request, SequenceEditRequest):
                if self._edit_timeline is not None or request.track != self._clip_track:
                    raise ValidationError("The clip arrangement changed. Configure export again.")
            elif not isinstance(request, EditRequest) or self._arranged or request.trim != self.trim_range:
                raise ValidationError("The selected range changed. Configure export again.")
            availability = self._capability_service.availability
            if not availability.is_available:
                raise ValidationError("FFmpeg export capabilities are unavailable.")
            resolve_edit_plan(request, availability.capabilities)
            self._pause_preview()
            self._submitting_export = True
            self._export_result = None
            self._export_progress.setRange(0, 0)
            self._export_progress.setTextVisible(False)
            self._export_feedback("Preparing export…", FeedbackTone.INFO)
            task = self._export_service.submit(request)
            self._export_request = request
            self._export_id = task.id
            if task.status is TaskStatus.QUEUED:
                self._export_feedback("Export queued.", FeedbackTone.INFO)
        except Exception as error:
            self._export_feedback(f"Could not start export: {error}", FeedbackTone.ERROR)
        finally:
            self._submitting_export = False
            self._refresh_export_controls()
        if self._export_id is not None:
            task = self._task_manager.get(self._export_id)
            if task is not None and task.is_finished:
                self._finish_export()
            else:
                self._update_export_progress()

    def _cancel_export(self):
        task = self._task_manager.get(self._export_id) if self._export_id is not None else None
        if task is not None and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING):
            self._task_manager.request_cancellation(task.id)

    def _update_export_progress(self):
        task = self._task_manager.get(self._export_id) if self._export_id is not None else None
        if task is None:
            return
        if task.progress is None:
            self._export_progress.setRange(0, 0)
            self._export_progress.setTextVisible(False)
        else:
            self._export_progress.setRange(0, 1000)
            self._export_progress.setValue(round(task.progress * 10))
            self._export_progress.setFormat(f"{task.progress:.1f}%")
            self._export_progress.setTextVisible(True)

    def _on_export_progress(self, event):
        if not self._disposed and event.task_id == self._export_id:
            self._update_export_progress()

    def _on_export_state(self, event):
        if not self._disposed and event.task_id == self._export_id:
            task = self._task_manager.get(event.task_id)
            if task is not None and task.status is TaskStatus.CANCELLING:
                self._export_feedback("Cancelling export…", FeedbackTone.INFO)
            elif task is not None and task.status is TaskStatus.RUNNING:
                self._export_feedback("Preparing export…", FeedbackTone.INFO)
            self._refresh_export_controls()

    def _on_export_detail(self, event):
        if not self._disposed and event.task_id == self._export_id:
            task = self._task_manager.get(event.task_id)
            if task is not None and task.status is TaskStatus.RUNNING:
                self._export_feedback(event.detail, FeedbackTone.INFO)

    def _on_export_finished(self, event):
        if not self._disposed and event.task_id == self._export_id:
            self._finish_export()

    def _finish_export(self):
        task = self._task_manager.get(self._export_id)
        request = self._export_request
        self._export_id = self._export_request = None
        result = task.result if task is not None else None
        if task is not None and task.status is TaskStatus.COMPLETED:
            valid = (isinstance(result, EditResult) and request is not None
                     and result.input_path == request.source.path and result.output_path == request.output_path
                     and result.mode is request.mode and result.output_duration_ms > 0 and result.output_size > 0
                     and result.requested_range == (request.trim if isinstance(request, EditRequest) else None)
                     and result.requested_track == (request.track if isinstance(request, SequenceEditRequest) else None)
                     and result.requested_timeline == (request.timeline if isinstance(request, TimelineEditRequest) else None)
                     and result.requested_adjustments == request.adjustments)
            if valid:
                self._export_result = result
                self._export_feedback(f"Exported · {format_timecode(result.output_duration_ms)} · {result.output_path.name}",
                                      FeedbackTone.SUCCESS)
            else:
                self._export_feedback("Export returned an invalid result.", FeedbackTone.ERROR)
        elif task is not None and task.status is TaskStatus.CANCELLED:
            self._export_feedback("Export cancelled.")
        else:
            self._export_feedback((task.error if task is not None else None) or "Export failed.", FeedbackTone.ERROR)
        self._refresh_export_controls()

    def _exported_path(self):
        if self._export_result is None or self.is_exporting:
            return None
        path = self._export_result.output_path
        try:
            validate_handoff_file(path)
        except (ValidationError, OSError) as error:
            self._export_feedback(f"Exported file is unavailable: {error}", FeedbackTone.ERROR)
            return None
        return path

    def _open_exported_file(self):
        path = self._exported_path()
        if path is not None:
            try:
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                    raise OSError("Unable to open the exported file.")
            except OSError as error:
                self._export_feedback(str(error), FeedbackTone.ERROR)

    def _reveal_exported_file(self):
        path = self._exported_path()
        if path is not None:
            try:
                started, _ = QProcess.startDetached("explorer.exe", ["/select,", str(path)])
                if not started:
                    raise OSError("Unable to launch File Explorer.")
            except OSError as error:
                self._export_feedback(str(error), FeedbackTone.ERROR)

    def _inspect_exported_file(self):
        path = self._exported_path()
        if path is not None:
            self.handoff_requested.emit(MediaHandoff(path, HandoffTarget.INSPECT))

    def _convert_exported_file(self):
        path = self._exported_path()
        if path is not None:
            self.handoff_requested.emit(MediaHandoff(path, HandoffTarget.CONVERT))

    def set_handoff_error(self, message):
        self._export_feedback(message, FeedbackTone.ERROR)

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
        if self._disposed or self.is_exporting or self._configuring_export:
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
        if not self._disposed and (self.is_exporting or self._configuring_export):
            return
        self._export_result = None
        self._waiting_capabilities = False
        self._export_message.set_feedback("")
        task_id, self._probe_id = self._probe_id, None
        self._source = self._identity = None
        self._adjustments = EditAdjustments()
        self._applied_preview_adjustments = EditAdjustments()
        self._adjustment_toggle.setChecked(False)
        self._adjustment_panel.hide()
        self._state = TimelineState()
        self._clip_track = None
        self._edit_timeline = None
        self._equivalent_track = None
        self._active_lane = LaneKind.VIDEO
        self._selected_clip_id = None
        self._clip_position = 0
        self._placement_mode = PlacementMode.INSERT
        self._sequence_seekable = False
        self._preview_load_error = ""
        self._sequence_timer.stop()
        self._preview_syncing = True
        try:
            if self._independent is not None:
                self._independent.clear()
                self._independent = None
            self._sequence.clear()
            self._preview.release()
        finally:
            self._preview_syncing = False
        if task_id is not None:
            task = self._task_manager.get(task_id)
            if task is not None and task.status in (TaskStatus.PENDING, TaskStatus.QUEUED, TaskStatus.RUNNING):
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
                    self._sync_trim_preview()
                except Exception as error:
                    self._preview.release()
                    self._preview_load_error = f"Preview unavailable: {error}"
        self._refresh()

    def _retained_adjustment_lanes(self):
        if self._source is None:
            return False, False
        if self._edit_timeline is not None:
            video = self._edit_timeline.lane(LaneKind.VIDEO)
            audio = self._edit_timeline.lane(LaneKind.AUDIO)
            return bool(video and video.clips), bool(audio and audio.clips)
        if self._clip_track is not None and not self._clip_track.clips:
            return False, False
        return self._source.video_track is not None, bool(self._source.audio_tracks)

    def _effective_adjustments(self):
        video, audio = self._retained_adjustment_lanes()
        return EditAdjustments(self._adjustments.video if video else VideoAdjustment(),
                               self._adjustments.audio if audio else ())

    def _toggle_adjustments(self):
        show = self._adjustment_toggle.isChecked() and self._source is not None
        self._adjustment_panel.setVisible(show)
        if show:
            self._refresh_adjustments()

    def _commit_adjustments(self, adjustments):
        if self._source is None or self.is_exporting or self._configuring_export or self._disposed:
            return
        try:
            validate_adjustments(self._source, adjustments, precise=True)
        except ValidationError as error:
            self._set_range_message(str(error))
            return
        if adjustments == self._adjustments:
            return
        self._adjustments = adjustments
        self._set_range_message("")
        self._refresh_adjustments()

    def _refresh_adjustments(self, *, locked=None):
        if locked is None:
            locked = self.is_exporting or self._configuring_export
        video, audio = self._retained_adjustment_lanes()
        self._adjustment_toggle.setEnabled(not locked and self._source is not None and not self._disposed)
        self._adjustment_toggle.setText("Adjustments •" if self._adjustments.active else "Adjustments")
        self._adjustment_panel.set_context(self._source, self._adjustments, video=video, audio=audio)
        effective = self._effective_adjustments()
        if effective != self._applied_preview_adjustments:
            self._applied_preview_adjustments = effective
            self._preview.set_adjustments(effective)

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

    @property
    def _controller(self):
        return self._independent if self._independent is not None else self._sequence

    def _pause_preview(self):
        self._sequence_timer.stop()
        self._controller.pause()
        self._refresh_preview()

    def _toggle_playback(self):
        if self._source is None:
            return
        if self._controller.playing:
            self._pause_preview()
        elif self._controller.can_play and self._verify_source():
            self._controller.play()
            self._update_sequence_transport()

    def _seek(self, position):
        if self._arranged:
            self._seek_sequence(position)
            return
        if self._source is None:
            return
        self._sequence_timer.stop()
        self._state = self._state.seek(position)
        self._sequence.seek(self._state.position_ms)
        self._refresh_preview()

    def _end_independent_preview(self):
        if self._independent is not None:
            self._independent.clear()
            self._independent = None
            self._preview.end_independent()

    def _sync_trim_preview(self):
        if self._source is None or self._arranged:
            return
        self._sequence_timer.stop()
        self._preview_syncing = True
        try:
            self._refresh_adjustments()
            self._end_independent_preview()
            trim = self._state.trim
            # Simple trim view keeps the original source ruler. Its excluded
            # regions are gaps for preview only; export remains just the trim.
            track = ClipTrack(self._source.duration_ms, (TimelineClip(trim, trim.start_ms),))
            self._sequence.set_track(track, self._state.position_ms, duration_ms=self._state.duration_ms)
        finally:
            self._preview_syncing = False
        self._refresh_preview()

    def _drag_boundary(self, boundary, position):
        if self._source is not None and not self._arranged:
            self._state = self._state.drag_boundary(boundary, position)
            self._set_range_message("")
            self._sync_trim_preview()
            self._refresh_range()

    def _set_boundary_at_playhead(self, boundary):
        if self._source is None or self._arranged:
            return
        start, end = self._state.start_ms, self._state.end_ms
        if boundary == "start":
            start = self._state.position_ms
        else:
            end = self._state.position_ms
        self._apply_range(start, end)

    def _commit_fields(self):
        if self.is_exporting or self._configuring_export:
            return
        if self._source is None or self._arranged:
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
        if self.is_exporting or self._configuring_export:
            return
        try:
            self._state = self._state.with_range(start, end)
        except ValidationError as error:
            self._set_range_message(str(error))
        else:
            self._set_range_message("")
            self._sync_trim_preview()
        self._refresh_range()

    def _reset_range(self):
        self._state = self._state.reset_range()
        self._set_range_message("")
        self._sync_trim_preview()
        self._refresh_range()

    def _toggle_lanes(self):
        if self.is_exporting or self._configuring_export:
            return
        if self._edit_timeline is None:
            self._enter_lanes()
        else:
            self._leave_lanes()

    def _leave_lanes(self):
        current = self._edit_timeline
        if current is None or self.is_exporting or self._configuring_export:
            return
        self._pause_preview()
        track = current.equivalent_single_track()
        if track is None:
            # A single rail cannot represent differing lane schedules. Ask
            # before replacing either one with the selected lane's schedule.
            lane = current.lane(self._active_lane)
            if lane is None or not lane.clips:
                lane = next((item for item in current.lanes if item.clips), lane)
            if lane is None:
                return
            kept = lane.kind.value
            other = "audio" if lane.kind is LaneKind.VIDEO else "video"
            if not ask_action(self, "Return to single track?",
                              f"Keep the {kept} arrangement and make {other} follow it again. "
                              f"This replaces the independent {other} edits, including any removed clips.",
                              primary=f"Keep {kept}", secondary="Cancel") or self._edit_timeline is not current:
                return
            track = ClipTrack(self._source.duration_ms, tuple(
                TimelineClip(clip.source_range, clip.start_ms, clip.clip_id) for clip in lane.clips
            ))
        selected = self._selected_clip()
        selected_id = next((clip.clip_id for clip in track.clips if selected is not None
                            and clip.source_range == selected.source_range and clip.start_ms == selected.start_ms), None)
        position = min(self._clip_position, track.duration_ms)
        self._edit_timeline = self._equivalent_track = None
        self._active_lane = LaneKind.VIDEO
        self._clip_track = None
        self._selected_clip_id = None
        self._sequence.clear()
        if len(track.clips) == 1 and not track.has_gaps:
            # Recover the original in/out handles for a simple contiguous
            # range. Do not collapse a split/reordered/gapped arrangement.
            trim = track.clips[0].source_range
            self._placement_mode = PlacementMode.INSERT
            self._state = TimelineState.for_duration(self._source.duration_ms).with_range(
                trim.start_ms, trim.end_ms).seek(trim.start_ms + position)
            self._sync_trim_preview()
            self._set_range_message("")
            self._refresh()
        else:
            self._clip_position = position
            self._commit_track(track, selected_id)
        self._lane_timeline.set_timeline(None, None, 0, self._placement_mode)

    def _activate_lane(self, kind):
        if (self._edit_timeline is None or self._edit_timeline.lane(kind) is None
                or self.is_exporting or self._configuring_export or self._active_lane is kind):
            return
        self._active_lane = kind
        if self._selected_clip_id is not None:
            selected = self._edit_timeline.selection(self._selected_clip_id)
            # Keep the partner selection if the other rail is linked; do
            # not let Delete/trim operate on an unrelated inactive rail.
            self._selected_clip_id = next((clip.clip_id for clip in self._edit_timeline.lane(kind).clips
                                           if clip.clip_id in selected), None)
        self._refresh_clip_controls()

    def _lane_clip_at_playhead(self):
        lane = self._edit_timeline.lane(self._active_lane)
        clip = lane.clip_at(self._clip_position) if lane is not None else None
        return clip if clip is not None and clip.start_ms < self._clip_position else None

    def _enter_lanes(self):
        if (self.is_exporting or self._configuring_export or self._edit_timeline is not None
                or self._source is None or self._source.video_track is None or not self._source.audio_tracks):
            return
        self._enter_sequence()
        timeline = EditTimeline.from_source(self._source, self._clip_track)
        self._commit_lanes(timeline, self._selected_clip_id)

    def _commit_lanes(self, timeline, selected_id):
        self._pause_preview()
        self._edit_timeline = timeline
        self._equivalent_track = timeline.equivalent_single_track()
        self._clip_track = None
        self._selected_clip_id = selected_id
        if selected_id is not None:
            self._active_lane = timeline.locate(selected_id)[0]
        self._clip_position = max(0, min(self._clip_position, timeline.duration_ms))
        self._set_range_message("")
        self._refresh_clip_controls()
        self._sync_sequence_preview()
        self._refresh_preview()
        self._refresh_export_controls()

    def _selection_lane_clips(self):
        if self._edit_timeline is not None:
            if self._selected_clip_id is None:
                return ()
            kind, _ = self._edit_timeline.locate(self._selected_clip_id)
            return self._edit_timeline.lane(kind).clips
        return self._clip_track.clips if self._clip_track is not None else ()

    def _matching_partner(self, clip):
        if clip is None or clip.link_id is not None:
            return None
        kind, _ = self._edit_timeline.locate(clip.clip_id)
        other = self._edit_timeline.lane(LaneKind.AUDIO if kind is LaneKind.VIDEO else LaneKind.VIDEO)
        return next((item for item in other.clips if item.link_id is None
                     and item.source_id == clip.source_id and item.source_range == clip.source_range
                     and item.start_ms == clip.start_ms), None) if other is not None else None

    def _toggle_clip_link(self):
        if self.is_exporting or self._configuring_export or self._edit_timeline is None:
            return
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            if clip.link_id is not None:
                timeline = self._edit_timeline.unlink(clip.clip_id)
            else:
                other = self._matching_partner(clip)
                if other is None:
                    raise ValidationError("Only matching, synchronized video and audio clips can be linked.")
                timeline = self._edit_timeline.link(clip.clip_id, other.clip_id)
        except ValidationError as error:
            self._set_range_message(str(error))
            return
        self._commit_lanes(timeline, clip.clip_id)

    def _refresh_lane_fields(self, clip):
        linked = clip is not None and clip.link_id is not None
        self._link_toggle.setText("Unlink" if linked else "Link")
        self._link_toggle.setToolTip("Detach selected video and audio" if linked else
                                     "Link matching synchronized video and audio")
        self._link_toggle.setEnabled(linked or self._matching_partner(clip) is not None)
        for field, value in ((self._lane_in, clip.source_range.start_ms if clip is not None else None),
                             (self._lane_out, clip.source_range.end_ms if clip is not None else None)):
            field.setEnabled(clip is not None)
            field.setText(format_timecode(value) if value is not None else "")

    def _commit_lane_trim(self):
        if self.is_exporting or self._configuring_export or self._edit_timeline is None:
            return
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            trim = TrimRange(parse_timecode(self._lane_in.text()), parse_timecode(self._lane_out.text()))
        except ValidationError as error:
            self._set_range_message(str(error))
            self._refresh_lane_fields(clip)
            return
        self._trim_clip(clip.clip_id, trim)

    def _trim_clip(self, clip_id, trim):
        if self.is_exporting or self._configuring_export or not self._arranged:
            return
        try:
            if self._edit_timeline is not None:
                timeline = self._edit_timeline.trim(clip_id, trim)
                if timeline == self._edit_timeline:
                    return
                gaps = any(lane.has_gaps for lane in timeline.lanes)
            else:
                track = self._clip_track.trim(clip_id, trim)
                if track == self._clip_track:
                    return
                gaps = track.has_gaps
        except ValidationError as error:
            self._set_range_message(str(error))
            self._refresh_clip_controls()
            return
        # Retained source frames keep their output positions. Never ripple
        # unrelated clips simply because a handle made a gap.
        changed_mode = self._placement_mode is PlacementMode.INSERT and gaps
        if changed_mode:
            self._placement_mode = PlacementMode.FREE
        if self._edit_timeline is not None:
            self._commit_lanes(timeline, clip_id)
        else:
            self._commit_track(track, clip_id)
        if changed_mode:
            self._set_range_message("Switched to free placement to preserve clip positions.")

    def _change_lane_mode(self, mode):
        current = self._edit_timeline
        if mode is PlacementMode.INSERT and any(lane.has_gaps for lane in current.lanes):
            if not ask_action(self, "Close track gaps?",
                              "Insert mode removes empty spaces from both tracks. Linked clips must stay synchronized.",
                              primary="Close gaps", secondary="Cancel") or self._edit_timeline is not current:
                self._refresh_clip_controls()
                return
            try:
                timeline = current.close_gaps(*(lane.kind for lane in current.lanes))
            except ValidationError as error:
                self._set_range_message(str(error))
                self._refresh_clip_controls()
                return
            self._placement_mode = mode
            self._commit_lanes(timeline, self._selected_clip_id)
            return
        self._placement_mode = mode
        self._refresh_clip_controls()

    def _selected_clip(self):
        if self._edit_timeline is not None:
            if self._selected_clip_id is None:
                return None
            return self._edit_timeline.locate(self._selected_clip_id)[1]
        if self._clip_track is None:
            return None
        return next((clip for clip in self._clip_track.clips if clip.clip_id == self._selected_clip_id), None)

    def _refresh_split(self):
        if self._source is None:
            enabled = False
        elif self._edit_timeline is not None:
            enabled = self._lane_clip_at_playhead() is not None
        elif self._clip_track is None:
            enabled = self._state.start_ms < self._state.position_ms < self._state.end_ms
        else:
            clip = self._clip_track.clip_at(self._clip_position)
            enabled = clip is not None and clip.start_ms < self._clip_position
        self._split.setEnabled(enabled)
        tooltip = (f"Split {self._active_lane.value} at playhead" if self._edit_timeline is not None
                   else "Split at playhead")
        if self._split.toolTip() != tooltip:
            self._split.setToolTip(tooltip)
            self._split.setAccessibleName(tooltip)

    def _enter_sequence(self):
        if self._clip_track is not None:
            return
        self._pause_preview()
        self._clip_track = ClipTrack.from_trim(self._source.duration_ms, self._state.trim)
        self._selected_clip_id = self._clip_track.clips[0].clip_id
        self._clip_position = max(0, min(self._clip_track.duration_ms,
                                        self._state.position_ms - self._state.start_ms))

    def _split_at_playhead(self):
        if self._source is None or not self._split.isEnabled() or self.is_exporting or self._configuring_export:
            return
        self._pause_preview()
        if self._edit_timeline is not None:
            kind, clip = self._active_lane, self._lane_clip_at_playhead()
            if clip is None:
                return
            try:
                timeline = self._edit_timeline.split_at(clip.clip_id, self._clip_position)
            except ValidationError as error:
                self._set_range_message(str(error))
                return
            right = timeline.lane(kind).clip_at(self._clip_position)
            self._commit_lanes(timeline, right.clip_id)
            return
        self._enter_sequence()
        try:
            track = self._clip_track.split_at(self._clip_position)
        except ValidationError as error:
            self._set_range_message(str(error))
            return
        right = track.clip_at(self._clip_position)
        self._commit_track(track, right.clip_id if right is not None else None)

    def _select_clip(self, clip_id):
        if self.is_exporting or self._configuring_export:
            return
        if self._edit_timeline is not None and clip_id is not None:
            self._active_lane = self._edit_timeline.locate(clip_id)[0]
        self._selected_clip_id = clip_id
        self._refresh_clip_controls()

    def _pick_clip(self, index):
        self._select_clip(self._clip_picker.itemData(index))

    def _commit_track(self, track, selected_id):
        self._pause_preview()
        self._clip_track = track
        self._selected_clip_id = selected_id if any(c.clip_id == selected_id for c in track.clips) else None
        self._clip_position = max(0, min(self._clip_position, track.duration_ms))
        self._set_range_message("")
        self._refresh_clip_controls()
        self._sync_sequence_preview()
        self._refresh_preview()
        self._refresh_export_controls()

    def _move_clip(self, clip_id, destination):
        if self.is_exporting or self._configuring_export:
            return
        if self._edit_timeline is not None:
            try:
                timeline = (self._edit_timeline.reorder(clip_id, destination)
                            if self._placement_mode is PlacementMode.INSERT
                            else self._edit_timeline.move(clip_id, destination))
            except ValidationError as error:
                self._set_range_message(str(error))
                self._refresh_clip_controls()
                return
            self._commit_lanes(timeline, clip_id)
            return
        if self._clip_track is None:
            return
        try:
            if self._placement_mode is PlacementMode.INSERT:
                track = self._clip_track.reorder(clip_id, destination)
            else:
                track = self._clip_track.move(clip_id, destination)
        except ValidationError as error:
            self._set_range_message(str(error))
            self._refresh_clip_controls()
            return
        self._commit_track(track, clip_id)

    def _move_adjacent(self, delta):
        if not self._arranged or self._placement_mode is not PlacementMode.INSERT:
            return
        selected = self._selected_clip()
        if selected is not None:
            clips = self._selection_lane_clips()
            index = clips.index(selected) + delta
            if 0 <= index < len(clips):
                self._move_clip(selected.clip_id, index)

    def _commit_clip_start(self):
        if self.is_exporting or self._configuring_export:
            return
        if not self._arranged or self._placement_mode is not PlacementMode.FREE:
            return
        clip = self._selected_clip()
        if clip is None:
            return
        try:
            position = parse_timecode(self._clip_start.text())
        except ValidationError as error:
            self._set_range_message(str(error))
            self._refresh_clip_controls()
            return
        if position != clip.start_ms:
            self._move_clip(clip.clip_id, position)

    def _delete_clip(self):
        if self.is_exporting or self._configuring_export:
            return
        clip = self._selected_clip()
        if clip is None:
            return
        if self._edit_timeline is not None:
            kind, _ = self._edit_timeline.locate(clip.clip_id)
            try:
                timeline = self._edit_timeline.remove(clip.clip_id, ripple=self._placement_mode is PlacementMode.INSERT)
            except ValidationError as error:
                self._set_range_message(str(error))
                return
            clips = timeline.lane(kind).clips
            index = self._selection_lane_clips().index(clip)
            self._commit_lanes(timeline, clips[min(index, len(clips)-1)].clip_id if clips else None)
            return
        index = self._clip_track.clips.index(clip)
        track = self._clip_track.remove(clip.clip_id, ripple=self._placement_mode is PlacementMode.INSERT)
        selected_id = track.clips[min(index, len(track.clips)-1)].clip_id if track.clips else None
        self._commit_track(track, selected_id)

    def _change_mode(self, mode):
        if self.is_exporting or self._configuring_export:
            return
        if self._source is None or self._placement_mode is mode:
            self._refresh_clip_controls()
            return
        self._pause_preview()
        if self._edit_timeline is not None:
            self._change_lane_mode(mode)
            return
        if mode is PlacementMode.FREE:
            self._enter_sequence()
            self._placement_mode = mode
            self._commit_track(self._clip_track, self._selected_clip_id)
            return
        if self._clip_track is not None and self._clip_track.has_gaps:
            current = self._clip_track
            if not ask_action(
                self, "Close timeline gaps?",
                "Insert mode keeps clips together. Switching modes will remove the empty spaces.",
                primary="Close gaps", secondary="Cancel",
            ) or self._clip_track is not current:
                self._refresh_clip_controls()
                return
            self._placement_mode = mode
            self._commit_track(current.close_gaps(), self._selected_clip_id)
        else:
            self._placement_mode = mode
            self._refresh_clip_controls()

    def _reset_edit(self):
        if self.is_exporting or self._configuring_export:
            return
        if not self._arranged and not self._adjustments.active:
            self._reset_range()
            return
        self._pause_preview()
        source = self._source
        adjustments = self._adjustments
        current = self._edit_timeline if self._edit_timeline is not None else self._clip_track
        message = "Restore the full original source and discard the current edit."
        if adjustments.active:
            message += " Video and audio adjustments will also be reset."
        if not ask_action(self, "Reset edit?", message, primary="Reset edit", secondary="Cancel"):
            return
        if (self._source is not source or self._adjustments != adjustments
                or (self._edit_timeline if self._edit_timeline is not None else self._clip_track) is not current):
            return
        self._adjustments = EditAdjustments()
        self._edit_timeline = self._equivalent_track = None
        self._active_lane = LaneKind.VIDEO
        self._clip_track = None
        self._sequence.clear()
        self._selected_clip_id = None
        self._clip_position = 0
        self._placement_mode = PlacementMode.INSERT
        self._state = TimelineState.for_duration(self._source.duration_ms)
        self._sync_trim_preview()
        self._set_range_message("")
        self._refresh()

    def _seek_sequence(self, position):
        if not self._arranged:
            return
        self._sequence_timer.stop()
        self._clip_position = max(0, min(position, self._arranged_duration))
        self._controller.seek(self._clip_position)
        self._refresh_preview()

    def _sync_sequence_preview(self):
        self._sequence_timer.stop()
        self._preview_syncing = True
        try:
            self._refresh_adjustments()
            if self._preview_track is not None:
                self._end_independent_preview()
                self._sequence.set_track(self._preview_track, self._clip_position)
            elif self._edit_timeline is not None:
                self._sequence.clear()
                audio_lane = self._edit_timeline.lane(LaneKind.AUDIO)
                if self._independent is not None:
                    self._independent.clear()
                audio = self._preview.begin_independent(audio_required=bool(audio_lane and audio_lane.clips))
                # Reuse native players but bind a fresh controller to the
                # immutable arrangement, including intentionally empty lanes.
                self._independent = IndependentPlayback(self._preview, audio)
                self._independent.set_timeline(self._edit_timeline, self._clip_position)
        finally:
            self._preview_syncing = False

    def _update_transport_position(self):
        if self._arranged:
            self._clip_position = self._controller.position_ms
        elif self._source is not None:
            self._state = self._state.seek(self._controller.position_ms)

    def _update_sequence_transport(self):
        self._update_transport_position()
        if self._controller.playing:
            if not self._sequence_timer.isActive():
                self._sequence_timer.start()
        else:
            self._sequence_timer.stop()
        self._refresh_preview()

    def _tick_sequence(self):
        if not self._controller.playing:
            self._sequence_timer.stop()
            return
        previous = self._controller.position_ms
        self._controller.tick()
        self._update_transport_position()
        if not self._controller.playing:
            self._update_sequence_transport()
        elif previous != self._controller.position_ms:
            self._refresh_position()

    def _refresh_clip_controls(self):
        independent = self._edit_timeline is not None
        in_sequence = self._arranged
        source_loaded = self._source is not None
        self._timeline.setVisible(not in_sequence)
        self._trim_fields.setVisible(not in_sequence)
        self._clip_timeline.setVisible(self._clip_track is not None)
        self._lane_timeline.setVisible(independent)
        self._clip_fields.setVisible(in_sequence)
        self._clip_source_range.setVisible(not independent)
        self._lane_field_spacer.setVisible(independent)
        self._lane_fields.setVisible(independent)
        self._show_tracks.setText("Single track" if independent else "Tracks")
        self._show_tracks.setToolTip("Return to one synchronized track" if independent else
                                     "Show linked video and audio on separate tracks")
        self._show_tracks.setEnabled(source_loaded and self._source.video_track is not None
                                     and bool(self._source.audio_tracks))
        for button in (self._insert, self._free, self._reset):
            button.setEnabled(source_loaded)
        self._insert.setChecked(self._placement_mode is PlacementMode.INSERT)
        self._free.setChecked(self._placement_mode is PlacementMode.FREE)
        self._refresh_split()
        clip = self._selected_clip()
        self._delete.setEnabled(clip is not None)
        if not in_sequence:
            self._clip_timeline.set_track(None, None, 0, self._placement_mode)
            self._lane_timeline.set_timeline(None, None, 0, self._placement_mode)
            return
        self._range_duration.setText(f"Duration  {format_timecode(self._arranged_duration)}")
        clips = self._selection_lane_clips()
        entries = ([(f"{lane.kind.value.title()} {index}", item) for lane in self._edit_timeline.lanes
                    for index, item in enumerate(lane.clips, 1)] if independent
                   else [(f"Clip {index}", item) for index, item in enumerate(clips, 1)])
        with QSignalBlocker(self._clip_picker):
            self._clip_picker.clear()
            self._clip_picker.addItem("No clip selected", None)
            selected_index = 0
            for index, (label, item) in enumerate(entries, 1):
                self._clip_picker.addItem(label, item.clip_id)
                if item.clip_id == self._selected_clip_id:
                    selected_index = index
            self._clip_picker.setCurrentIndex(selected_index)
        self._clip_picker.setEnabled(bool(entries))
        self._clip_picker.setMaximumWidth(184 if independent else 16777215)
        self._clip_start.setText(format_timecode(clip.start_ms) if clip is not None else "")
        free = self._placement_mode is PlacementMode.FREE
        self._clip_start.setEnabled(clip is not None)
        self._clip_start.setReadOnly(not free)
        self._move_left.setVisible(not free)
        self._move_right.setVisible(not free)
        index = clips.index(clip) if clip is not None else -1
        self._move_left.setEnabled(index > 0)
        self._move_right.setEnabled(0 <= index < len(clips) - 1)
        self._clip_source_range.set_feedback(
            f"Source {format_timecode(clip.source_range.start_ms)} – {format_timecode(clip.source_range.end_ms)}"
            if clip is not None else ""
        )
        if independent:
            self._refresh_lane_fields(clip)
        self._refresh_position()

    def _refresh_position(self):
        if self._arranged:
            self._position.setText(
                f"{format_timecode(self._clip_position)} / {format_timecode(self._arranged_duration)}"
            )
            if self._edit_timeline is not None:
                self._lane_timeline.set_timeline(self._edit_timeline, self._selected_clip_id,
                                                 self._clip_position, self._placement_mode,
                                                 active_kind=self._active_lane)
            else:
                self._clip_timeline.set_track(
                    self._clip_track, self._selected_clip_id, self._clip_position, self._placement_mode,
                )
            self._refresh_split()
            return
        self._position.setText(
            f"{format_timecode(self._state.position_ms)} / {format_timecode(self._state.duration_ms)}"
        )
        self._timeline.set_state(self._state, seekable=self._source is not None)
        self._refresh_split()

    def _refresh_range(self):
        self._in_field.setText(format_timecode(self._state.start_ms))
        self._out_field.setText(format_timecode(self._state.end_ms))
        self._range_duration.setText(f"Duration  {format_timecode(self._state.trim.duration_ms)}")
        self._refresh_position()

    def _refresh_preview(self):
        # Native playback signals may fire synchronously during a decoder
        # switch or seek. Do not reenter a partially installed transport.
        if self._preview_syncing:
            return
        controller = self._controller
        playing = controller.playing
        playable = self._source is not None and controller.can_play
        self._play.setEnabled(playing or playable)
        self._play.setToolTip("Play or pause the edited timeline")
        self._play.setText("Pause" if playing else "Play")
        set_themed_icon(self._play, "pause" if playing else "play")
        self._back.setEnabled(self._source is not None and (
            self._arranged_duration > 0 if self._arranged else self._state.duration_ms > 0))
        count = self._preview.audio_track_count
        self._volume.setEnabled(count > 0 and playable)
        with QSignalBlocker(self._audio_tracks):
            if self._audio_tracks.count() != count:
                self._audio_tracks.clear()
                self._audio_tracks.addItems([f"Track {index + 1}" for index in range(count)])
            self._audio_tracks.setCurrentIndex(self._preview.active_audio_track)
        self._audio_tracks.setVisible(count > 1)
        self._audio_tracks.setEnabled(playable)
        status = controller.status if self._independent is not None else self._preview.status
        adjustment_status = self._preview.adjustment_status
        message = self._preview_load_error or controller.message or status or adjustment_status
        self._preview_message.set_feedback(
            message, FeedbackTone.WARNING if self._preview_load_error or controller.message or self._preview.has_error or adjustment_status
            else FeedbackTone.NEUTRAL,
        )
        self._preview_message.setVisible(bool(message))
        ready = playable
        became_ready = ready and not self._sequence_seekable
        self._sequence_seekable = ready
        if became_ready and not playing:
            self._preview_syncing = True
            try:
                controller.sync_preview()
            finally:
                self._preview_syncing = False
        self._refresh_position()

    def _refresh(self):
        self._release.setEnabled(self._identity is not None)
        for widget in (self._reset, self._in_field, self._out_field, self._set_in, self._set_out):
            widget.setEnabled(self._source is not None)
        self._refresh_range()
        self._refresh_clip_controls()
        self._refresh_preview()
        self._refresh_export_controls()

    def hideEvent(self, event):
        self._pause_preview()
        super().hideEvent(event)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._subscription.cancel()
        for subscription in self._export_subscriptions:
            subscription.cancel()
        self._cancel_export()
        self._export_id = None
        self._export_request = None
        self.clear_source()
