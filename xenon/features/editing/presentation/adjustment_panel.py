"""Compact source-wide adjustment controls with validated crop commits."""

from dataclasses import replace

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from xenon.features.editing.domain.adjustments import (
    AudioAdjustment, CropRect, EditAdjustments, transformed_size,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.shared.errors import ValidationError


class _AdjustmentPages(QStackedWidget):
    """The scroll area only measures the selected adjustment category."""

    def sizeHint(self):
        return self.currentWidget().sizeHint() if self.currentWidget() else QSize()

    def minimumSizeHint(self):
        return self.currentWidget().minimumSizeHint() if self.currentWidget() else QSize()


class AdjustmentPanel(QWidget):
    """One video lane, and separate gain/mute settings for each audio stream."""

    proposed = Signal(object)

    def __init__(self):
        super().__init__()
        self.setProperty("workspacePanel", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(284)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        self._context = (None, False, False)
        self._adjustments = EditAdjustments()
        self._syncing = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(Spacing.MD, Spacing.MD, Spacing.SM, Spacing.SM)
        outer.setSpacing(Spacing.SM)
        header = QHBoxLayout()
        title = workspace_label("Adjustments", "subheading")
        title.setWordWrap(False)
        header.addWidget(title, 1)
        self._reset = QPushButton("Reset")
        self._reset.setToolTip("Reset all video and audio adjustments")
        self._reset.clicked.connect(lambda: self.proposed.emit(EditAdjustments()))
        header.addWidget(self._reset)
        outer.addLayout(header)
        self._kind = QComboBox()
        self._kind.setAccessibleName("Adjustment category")
        outer.addWidget(self._kind)
        scroll = QScrollArea()
        scroll.setObjectName("editorAdjustmentScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._pages = _AdjustmentPages()
        self._pages.setObjectName("editorAdjustmentPages")
        self._video_page = QWidget()
        self._crop_page = QWidget()
        self._audio_page = QWidget()
        self._empty_page = workspace_label("No retained media to adjust.", "secondary")
        self._pages.addWidget(self._video_page)
        self._pages.addWidget(self._crop_page)
        self._pages.addWidget(self._audio_page)
        self._pages.addWidget(self._empty_page)
        scroll.setWidget(self._pages)
        outer.addWidget(scroll, 1)

        video = QVBoxLayout(self._video_page)
        video.setContentsMargins(0, 0, Spacing.XS, 0)
        video.setSpacing(Spacing.SM)
        self._geometry = workspace_label("", "secondary")
        video.addWidget(self._geometry)
        self._video_controls = QWidget()
        controls = QVBoxLayout(self._video_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(Spacing.SM)
        self._rotation = QComboBox()
        self._rotation.setAccessibleName("Clockwise video rotation")
        for angle in (0, 90, 180, 270):
            self._rotation.addItem(f"{angle}°", angle)
        row = QHBoxLayout()
        rotation_label = QLabel("Rotation")
        rotation_label.setBuddy(self._rotation)
        row.addWidget(rotation_label, 1)
        row.addWidget(self._rotation)
        controls.addLayout(row)
        self._horizontal = QCheckBox("Flip horizontally")
        self._vertical = QCheckBox("Flip vertically")
        controls.addWidget(self._horizontal)
        controls.addWidget(self._vertical)
        video.addWidget(self._video_controls)
        video.addStretch()
        crop_layout = QVBoxLayout(self._crop_page)
        crop_layout.setContentsMargins(0, 0, Spacing.XS, 0)
        crop_layout.setSpacing(Spacing.SM)
        self._crop_geometry = workspace_label("", "secondary")
        crop_layout.addWidget(self._crop_geometry)
        self._crop_controls = QWidget()
        crop_controls = QVBoxLayout(self._crop_controls)
        crop_controls.setContentsMargins(0, 0, 0, 0)
        crop_controls.setSpacing(Spacing.SM)
        crop_grid = QGridLayout()
        crop_grid.setSpacing(Spacing.XS)
        self._crop_fields = []
        for index, caption in enumerate(("Left", "Top", "Width", "Height")):
            label = QLabel(caption)
            field = self._spin(f"Crop {caption.lower()}", minimum=0 if index < 2 else 2, step=2)
            label.setBuddy(field)
            crop_grid.addWidget(label, index // 2 * 2, index % 2)
            crop_grid.addWidget(field, index // 2 * 2 + 1, index % 2)
            self._crop_fields.append(field)
        crop_controls.addLayout(crop_grid)
        row = QHBoxLayout()
        self._apply_crop = QPushButton("Apply crop")
        self._clear_crop = QPushButton("Clear")
        self._apply_crop.clicked.connect(self._commit_crop)
        self._clear_crop.clicked.connect(self._remove_crop)
        row.addWidget(self._apply_crop, 1)
        row.addWidget(self._clear_crop)
        crop_controls.addLayout(row)
        self._crop_error = FeedbackLabel()
        self._crop_error.setWordWrap(True)
        self._crop_error.hide()
        crop_controls.addWidget(self._crop_error)
        crop_layout.addWidget(self._crop_controls)
        crop_layout.addStretch()
        for control in (self._rotation, self._horizontal, self._vertical):
            signal = control.currentIndexChanged if control is self._rotation else control.toggled
            signal.connect(self._change_video)

        audio = QVBoxLayout(self._audio_page)
        audio.setContentsMargins(0, 0, Spacing.XS, 0)
        audio.setSpacing(Spacing.SM)
        self._stream = QComboBox()
        self._stream.setAccessibleName("Audio stream to adjust")
        audio.addWidget(self._stream)
        self._gain = self._spin("Audio gain", minimum=0, step=5)
        self._gain.setRange(0, 200)
        self._gain.setSuffix("%")
        self._gain.setValue(100)
        row = QHBoxLayout()
        gain_label = QLabel("Gain")
        gain_label.setBuddy(self._gain)
        row.addWidget(gain_label, 1)
        row.addWidget(self._gain)
        audio.addLayout(row)
        self._mute = QCheckBox("Mute stream")
        audio.addWidget(self._mute)
        audio.addWidget(workspace_label("Gain above 100% may clip on export. Preview volume is separate and capped.", "secondary"))
        audio.addStretch()
        self._stream.currentIndexChanged.connect(self._sync_audio)
        self._gain.valueChanged.connect(self._change_audio)
        self._mute.toggled.connect(self._change_audio)
        self._kind.currentIndexChanged.connect(self._show_kind)
        self.set_context(None, EditAdjustments(), video=False, audio=False)

    def sizeHint(self):
        # The inner scroll area owns the control overflow. Never let its
        # full form height push the timeline below the workspace viewport.
        return QSize(self.width(), 170)

    @staticmethod
    def _spin(name, *, minimum, step):
        field = QSpinBox()
        field.setAccessibleName(name)
        field.setProperty("editorAdjustment", True)
        field.setRange(minimum, 2147483647)
        field.setSingleStep(step)
        field.setKeyboardTracking(False)
        field.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return field

    def set_context(self, source, adjustments, *, video, audio):
        context = source, video, audio
        if context == self._context and adjustments == self._adjustments and self._kind.count():
            return
        old_source = self._context[0]
        previous = self._kind.currentData()
        previous_stream = self._stream.currentData() if old_source == source else None
        self._syncing = True
        try:
            if context != self._context or not self._kind.count():
                self._context = context
                self._kind.clear()
                if video:
                    self._kind.addItem("Video", "video")
                    self._kind.addItem("Crop", "crop")
                if audio:
                    self._kind.addItem("Audio", "audio")
                if not self._kind.count():
                    self._kind.addItem("No media", None)
                index = self._kind.findData(previous)
                if index >= 0:
                    self._kind.setCurrentIndex(index)
                self._stream.clear()
                if audio:
                    for ordinal, track in enumerate(source.audio_tracks, 1):
                        self._stream.addItem(f"Track {ordinal} · #{track.index}", track.index)
                    index = self._stream.findData(previous_stream)
                    if index >= 0:
                        self._stream.setCurrentIndex(index)
            self._adjustments = adjustments
            self._reset.setEnabled(adjustments.active)
            self._sync_video()
            self._sync_audio()
        finally:
            self._syncing = False
        self._show_kind()

    def _show_kind(self, *_):
        kind = self._kind.currentData()
        self._pages.setCurrentWidget({"video": self._video_page, "crop": self._crop_page,
                                      "audio": self._audio_page}.get(kind, self._empty_page))
        self._pages.updateGeometry()

    def _sync_video(self):
        source, retained, _ = self._context
        geometry = source.video_geometry if source and retained else None
        self._video_controls.setEnabled(geometry is not None)
        self._video_controls.setVisible(geometry is not None)
        self._crop_controls.setEnabled(geometry is not None)
        self._crop_controls.setVisible(geometry is not None)
        self._crop_error.hide()
        if geometry is None:
            message = "Video dimensions or orientation unavailable."
            self._geometry.setText(message)
            self._crop_geometry.setText(message)
            return
        width, height = geometry.oriented_size
        adjustment = self._adjustments.video
        out_w, out_h = transformed_size(geometry, adjustment)
        self._geometry.setText(f"{width} × {height} → {out_w} × {out_h}")
        self._crop_geometry.setText(f"Source: {width} × {height} px (before rotation)")
        self._rotation.setCurrentIndex(self._rotation.findData(adjustment.rotation))
        self._horizontal.setChecked(adjustment.flip_horizontal)
        self._vertical.setChecked(adjustment.flip_vertical)
        limits = (width - 2, height - 2, width, height)
        usable = width >= 2 and height >= 2
        crop = adjustment.crop
        values = (crop.left, crop.top, crop.width, crop.height) if crop else (0, 0, width // 2 * 2, height // 2 * 2)
        for field, maximum, value in zip(self._crop_fields, limits, values):
            field.setMaximum(max(field.minimum(), min(2147483647, maximum)))
            field.setValue(min(field.maximum(), max(field.minimum(), value)))
            field.setEnabled(usable)
        self._apply_crop.setEnabled(usable)
        self._clear_crop.setEnabled(usable)

    def _sync_audio(self, *_):
        index = self._stream.currentData()
        if index is None:
            return
        adjustment = next((item for item in self._adjustments.audio if item.stream_index == index), AudioAdjustment(index))
        was_syncing = self._syncing
        self._syncing = True
        try:
            self._gain.setValue(adjustment.gain_percent)
            self._mute.setChecked(adjustment.muted)
        finally:
            self._syncing = was_syncing

    def _change_video(self, *_):
        if self._syncing or not self._context[1] or self._context[0].video_geometry is None:
            return
        video = replace(self._adjustments.video, rotation=self._rotation.currentData(),
                        flip_horizontal=self._horizontal.isChecked(), flip_vertical=self._vertical.isChecked())
        self.proposed.emit(replace(self._adjustments, video=video))

    def _commit_crop(self):
        if not self._context[1]:
            return
        try:
            geometry = self._context[0].video_geometry
            crop = CropRect(*(field.value() for field in self._crop_fields))
            video = replace(self._adjustments.video, crop=crop)
            transformed_size(geometry, video)
            if (crop.left, crop.top, crop.width, crop.height) == (0, 0, *geometry.oriented_size):
                video = replace(video, crop=None)
        except ValidationError as error:
            self._crop_error.set_feedback(str(error), FeedbackTone.WARNING)
            self._crop_error.show()
            return
        self._crop_error.hide()
        self.proposed.emit(replace(self._adjustments, video=video))

    def _remove_crop(self):
        if self._adjustments.video.crop is None:
            self._syncing = True
            try:
                self._sync_video()
            finally:
                self._syncing = False
        else:
            self.proposed.emit(replace(self._adjustments, video=replace(self._adjustments.video, crop=None)))

    def _change_audio(self, *_):
        index = self._stream.currentData()
        if self._syncing or not self._context[2] or index is None:
            return
        adjustment = AudioAdjustment(index, self._gain.value(), self._mute.isChecked())
        items = [item for item in self._adjustments.audio if item.stream_index != index]
        if adjustment.active:
            items.append(adjustment)
        self.proposed.emit(replace(self._adjustments, audio=tuple(sorted(items, key=lambda item: item.stream_index))))
