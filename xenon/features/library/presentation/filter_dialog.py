"""A secondary, validated filter editor that leaves the file view uncluttered."""

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from xenon.features.library.domain.models import LibraryFilters
from xenon.features.library.presentation.filter_values import (
    duration_bound_text, modified_bound_text, parse_filter_fields, size_bound_text,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Spacing
from xenon.shared.errors import ValidationError


class LibraryFilterDialog(QDialog):
    def __init__(self, filters: LibraryFilters, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Library filters")
        self.setMinimumWidth(600)
        self.filters = filters
        self._fields = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([Spacing.LG] * 4))
        layout.setSpacing(Spacing.MD)
        form = QFormLayout()
        form.setHorizontalSpacing(Spacing.LG)
        form.setVerticalSpacing(Spacing.SM)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        extensions = self._field("extensions", "File extensions", "e.g. mp4, mkv, png",
                                 ", ".join(filters.extensions))
        extensions.setToolTip("Comma-separated filename extensions; match any listed extension.")
        form.addRow("Extensions", extensions)
        location_row = QWidget()
        location_layout = QHBoxLayout(location_row)
        location_layout.setContentsMargins(0, 0, 0, 0)
        location_layout.setSpacing(Spacing.SM)
        self._location = self._field("location", "Folder location", "Any folder", filters.location)
        self._location.setToolTip("Match this folder and its indexed subfolders, not similarly named siblings.")
        location_layout.addWidget(self._location, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        location_layout.addWidget(browse)
        form.addRow("Location", location_row)
        codecs = self._field("codecs", "Audio or video codecs", "e.g. h264, aac",
                             ", ".join(filters.codecs))
        codecs.setToolTip("Comma-separated codec names; match either audio or video.")
        form.addRow("Codecs", codecs)
        form.addRow("Size (MiB by default)", self._range(
            "min_size", "max_size", "Minimum file size", "Maximum file size",
            "Min (e.g. 10 MiB)", "Max (e.g. 2 GiB)",
            size_bound_text(filters.min_size), size_bound_text(filters.max_size)))
        form.addRow("Duration (s or h:mm:ss)", self._range(
            "min_duration", "max_duration", "Minimum duration", "Maximum duration",
            "Min (e.g. 0:30)", "Max (e.g. 1:00:00)",
            duration_bound_text(filters.min_duration), duration_bound_text(filters.max_duration)))
        form.addRow("Modified (YYYY-MM-DD)", self._range(
            "min_modified", "max_modified", "Modified from date", "Modified through date",
            "From (inclusive)", "Through (inclusive)",
            modified_bound_text(filters.min_modified_ns), modified_bound_text(filters.max_modified_ns)))
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.hide()
        layout.addWidget(self._feedback)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel |
                                   QDialogButtonBox.StandardButton.Reset)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply filters")
        buttons.button(QDialogButtonBox.StandardButton.Reset).setText("Clear fields")
        buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(self._clear_fields)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _field(self, key, name, placeholder, value):
        field = QLineEdit(value)
        field.setAccessibleName(name)
        field.setPlaceholderText(placeholder)
        field.setClearButtonEnabled(True)
        self._fields[key] = field
        return field

    def _range(self, first, last, first_name, last_name, first_hint, last_hint, first_value, last_value):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.SM)
        layout.addWidget(self._field(first, first_name, first_hint, first_value), 1)
        layout.addWidget(self._field(last, last_name, last_hint, last_value), 1)
        return row

    def _browse(self):
        location = QFileDialog.getExistingDirectory(self, "Filter by folder", self._location.text())
        if location:
            self._location.setText(location)

    def _clear_fields(self):
        for field in self._fields.values():
            field.clear()
        self._feedback.hide()

    def accept(self):
        try:
            filters = parse_filter_fields(**{key: field.text() for key, field in self._fields.items()})
        except ValidationError as error:
            self._feedback.set_feedback(str(error), FeedbackTone.ERROR)
            self._feedback.show()
            return
        self.filters = filters
        super().accept()
