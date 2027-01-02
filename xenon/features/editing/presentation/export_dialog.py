"""Compact export configuration; only the worker renders media."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from xenon.features.editing.domain.adjustments import EditAdjustments
from xenon.features.editing.domain.models import EditExportMode, EditRequest, SequenceEditRequest, TimelineEditRequest
from xenon.features.editing.domain.export import timeline_output_source
from xenon.features.editing.presentation.timeline_state import format_timecode
from xenon.features.editing.validation.export import available_edit_formats, available_timeline_formats, resolve_edit_plan, resolve_output_profile
from xenon.gui.components.action_popup import ActionPopup, ask_action
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path, validate_absolute_local_path


def _destination_identity(path):
    try:
        info = inspect_ordinary_local_path(path)
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class EditExportDialog(ActionPopup):
    """Configure an immutable range or track, using cached capabilities."""

    def __init__(self, parent, source, trim, track, capabilities, *, default_directory: Path | None = None, timeline=None,
                 adjustments: EditAdjustments = EditAdjustments()):
        super().__init__(parent)
        self.setFixedWidth(520)
        self._source = source
        self._default_directory = default_directory if default_directory is not None else source.path.parent
        self._trim = trim
        self._track = track
        self._timeline = timeline
        self._adjustments = adjustments
        self._output_source = timeline_output_source(timeline) if timeline is not None else source
        self._capabilities = capabilities
        self.request = None
        if timeline is not None:
            equivalent = timeline.equivalent_single_track()
            self._composed = equivalent is None or equivalent.single_source_range() is None
            self._formats = {EditExportMode.PRECISE: available_timeline_formats(timeline, capabilities, adjustments=adjustments)}
        else:
            self._composed = track is not None and track.single_source_range() is None
            self._formats = {
                mode: available_edit_formats(source, mode, capabilities, composed=self._composed, adjustments=adjustments)
                for mode in EditExportMode if track is None or mode is EditExportMode.PRECISE
            }

        form = QWidget()
        fields = QVBoxLayout(form)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(Spacing.SM)
        row = QHBoxLayout()
        row.setSpacing(Spacing.MD)
        self._mode = QComboBox()
        self._format = QComboBox()
        for label, combo in (("Mode", self._mode), ("Format", self._format)):
            group = QVBoxLayout()
            group.setSpacing(Spacing.XS)
            caption = QLabel(label)
            caption.setBuddy(combo)
            combo.setAccessibleName(label)
            combo.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
            group.addWidget(caption)
            group.addWidget(combo)
            row.addLayout(group, 1)
        fields.addLayout(row)
        for mode, formats in self._formats.items():
            if formats or mode is EditExportMode.PRECISE:
                self._mode.addItem("Precise" if mode is EditExportMode.PRECISE else "Stream copy (approximate)", mode.value)

        self._mode_note = workspace_label("", "secondary")
        fields.addWidget(self._mode_note)
        destination_label = QLabel("Save to")
        self._destination = QLineEdit()
        self._destination.setAccessibleName("Export destination")
        self._destination.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        destination_label.setBuddy(self._destination)
        fields.addWidget(destination_label)
        destination_row = QHBoxLayout()
        destination_row.setSpacing(Spacing.SM)
        destination_row.addWidget(self._destination, 1)
        self._browse = QPushButton("Browse…")
        self._browse.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
        self._browse.clicked.connect(self._browse_destination)
        destination_row.addWidget(self._browse)
        fields.addLayout(destination_row)
        self._acknowledge = QCheckBox("Omit unsupported streams")
        omitted = source.omitted_tracks
        if omitted:
            description = ", ".join(f"#{item.index} ({item.kind})" for item in omitted)
            self._acknowledge.setToolTip(description)
            detail = FeedbackLabel(elide=True)
            detail.set_feedback(f"Unsupported streams: {description}", FeedbackTone.WARNING)
            fields.addWidget(detail)
        self._acknowledge.setVisible(bool(omitted))
        fields.addWidget(self._acknowledge)
        if timeline is not None:
            removed = []
            if source.video_track is not None and self._output_source.video_track is None:
                removed.append("Video")
            if source.audio_tracks and not self._output_source.audio_tracks:
                removed.append("Audio")
            if removed:
                fields.addWidget(workspace_label(f"{' and '.join(removed)} removed from timeline; not exported.", "secondary"))
        fields.addWidget(workspace_label("Chapters are not retained.", "secondary"))

        self._error = FeedbackLabel()
        self._error.setWordWrap(True)
        self._error.hide()
        fields.addWidget(self._error)
        self.layout().insertWidget(2, form)
        if timeline is not None:
            duration = timeline.duration_ms
            summary = " · ".join(f"{lane.kind.value.capitalize()}: {len(lane.clips)} clip{'s' if len(lane.clips) != 1 else ''}"
                                 for lane in timeline.lanes if lane.clips)
        else:
            duration = track.duration_ms if track is not None else trim.duration_ms
            summary = f"{len(track.clips)} clip{'s' if len(track.clips) != 1 else ''}" if track is not None else "Selected range"
        self.present("Export edit", f"{summary} · {format_timecode(duration)}",
                     primary="Export", secondary="Cancel", on_primary=self._accept_request)
        self._mode.currentIndexChanged.connect(self._refresh_formats)
        self._format.currentIndexChanged.connect(self._format_changed)
        self._destination.textChanged.connect(self._refresh_controls)
        self._acknowledge.toggled.connect(self._refresh_controls)
        self._refresh_formats()

    def _preferred_extension(self):
        return ".mp4" if self._output_source.video_track is not None else (
            ".mka" if len(self._output_source.audio_tracks) > 1 else ".flac"
        )

    def _refresh_formats(self, *_):
        previous = self._format.currentData()
        data = self._mode.currentData()
        mode = EditExportMode(data) if data is not None else None
        formats = self._formats.get(mode, ())
        with QSignalBlocker(self._format):
            self._format.clear()
            for extension in formats:
                self._format.addItem(extension[1:].upper(), extension)
            selected = previous if previous in formats else self._preferred_extension()
            if selected in formats:
                self._format.setCurrentIndex(formats.index(selected))
        if mode is EditExportMode.STREAM_COPY:
            note = "Copies streams without encoding. Cut points may shift to available packet/keyframe boundaries."
        elif mode is EditExportMode.PRECISE and formats:
            note = "Re-encodes the retained streams."
            if self._adjustments.active:
                note += " Media adjustments require precise export."
            if self._composed:
                note += " Arranged clips and gaps may require substantial temporary disk space."
        else:
            note = "No compatible export format is available."
            try:
                resolve_output_profile(self._output_source, self._preferred_extension(), EditExportMode.PRECISE,
                                       self._capabilities, composed=self._composed, adjustments=self._adjustments)
            except ValidationError as error:
                note = str(error)
        self._mode_note.setText(note)
        self._format_changed()

    def _format_changed(self, *_):
        extension = self._format.currentData()
        if extension:
            text = self._destination.text().strip()
            if text:
                try:
                    path = Path(text).with_suffix(extension)
                except ValueError:
                    path = self._default_directory / (self._source.path.stem + "-edited" + extension)
            else:
                path = self._default_directory / (self._source.path.stem + "-edited" + extension)
            self._destination.setText(str(path))
        self._refresh_controls()
        self._fit_contents()

    def _refresh_controls(self, *_):
        available = self._format.currentData() is not None
        self._browse.setEnabled(available)
        self._destination.setEnabled(available)
        self.primary.setEnabled(available and bool(self._destination.text().strip())
                               and (not self._source.omitted_tracks or self._acknowledge.isChecked()))

    def _browse_destination(self):
        extension = self._format.currentData()
        if not extension:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Choose export destination", self._destination.text(),
            f"{extension[1:].upper()} (*{extension})",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if filename:
            self._destination.setText(filename)

    def _accept_request(self):
        if not self.primary.isEnabled():
            return
        self._error.hide()
        self._error.set_feedback("")
        try:
            path = Path(self._destination.text().strip())
            extension = self._format.currentData()
            if not path.suffix:
                path = path.with_suffix(extension)
                self._destination.setText(str(path))
            if path.suffix.casefold() != extension:
                raise ValidationError(f"The destination must use the selected {extension} extension.")
            validate_absolute_local_path(path)
            existing = _destination_identity(path)
            mode = EditExportMode(self._mode.currentData())
            common = dict(source=self._source, output_path=path, mode=mode,
                          overwrite=existing is not None, expected_destination_identity=existing,
                          acknowledge_omitted_tracks=self._acknowledge.isChecked(), adjustments=self._adjustments)
            if self._timeline is not None:
                request = TimelineEditRequest(timeline=self._timeline, **common)
            elif self._track is not None:
                request = SequenceEditRequest(track=self._track, **common)
            else:
                request = EditRequest(trim=self._trim, **common)
            # Validate aliases, links, source identity and capabilities before
            # presenting a destructive replacement confirmation.
            resolve_edit_plan(request, self._capabilities)
            if existing is not None:
                if not ask_action(self, "Replace existing file?", f"Replace {path} with the exported edit?",
                                  primary="Replace file", secondary="Cancel"):
                    return
                if _destination_identity(path) != existing:
                    raise ValidationError("The destination changed. Review it and try again.")
                resolve_edit_plan(request, self._capabilities)
            self.request = request
            self.accept()
        except (ValidationError, OSError, ValueError) as error:
            self._error.set_feedback(str(error), FeedbackTone.ERROR)
            self._error.show()
            self._fit_contents()
