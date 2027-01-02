"""Two-step welcome and preference setup using the shared startup popup."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QFileDialog, QHBoxLayout, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from xenon.features.settings.domain.models import DirectoryPreferences, validate_directories
from xenon.gui.components.action_popup import ActionPopup
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Spacing, colors_for
from xenon.gui.theme.stylesheet import ACCENT_PROPERTY, THEME_PROPERTY, apply_styles, current_theme
from xenon.features.settings.presentation.formatting import hardware_summary, scheduling_summary
from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.shared.dependencies import DEPENDENCIES
from xenon.shared.errors import XenonError


class OnboardingDialog(ActionPopup):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.setFixedWidth(600)
        self._session = session
        application = QApplication.instance()
        self._before_preview = AppearancePreferences(current_theme(), application.property(ACCENT_PROPERTY))
        self.finished.connect(self.restore_appearance)
        self.tools = ()
        self._step = 0
        self._accent = session.initial.appearance.accent
        self._paths = {}
        self._tool_choices = {}
        self._appearance_panel, first = self._panel()
        self._tools_panel, second = self._panel()
        self.layout().insertWidget(2, self._appearance_panel)
        self.layout().insertWidget(3, self._tools_panel)
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self.layout().insertWidget(4, self._feedback)
        self._feedback.hide()

        self._theme = QComboBox()
        for theme in (Theme.DARK, Theme.LIGHT):
            self._theme.addItem(theme.value.title(), theme.value)
        self._theme.setCurrentIndex(self._theme.findData(session.initial.appearance.theme.value))
        self._theme.setAccessibleName("Theme")
        first.addLayout(self._row("Theme", self._theme))

        self._accent_button = QPushButton()
        self._accent_button.setAccessibleName("Choose accent color")
        self._accent_button.clicked.connect(self._choose_accent)
        self._accent_reset = QPushButton("Reset to default")
        self._accent_reset.setAccessibleName("Reset accent color")
        self._accent_reset.clicked.connect(self._reset_accent)
        first.addLayout(self._row("Accent color", self._accent_button, self._accent_reset))
        self._appearance_valid = session.initial.appearance_error is None
        self._theme.setEnabled(self._appearance_valid)
        self._accent_button.setEnabled(self._appearance_valid)
        self._theme.currentIndexChanged.connect(self._refresh_accent)
        self._refresh_accent()
        if not self._appearance_valid:
            first.addWidget(workspace_label(
                "Existing appearance preferences are protected. Recover them in Settings.", "secondary",
            ))

        first.addWidget(workspace_label("Default output folders", "primary"))
        settings_valid = session.initial.settings_error is None
        for key, title, placeholder in (
            ("download_directory", "Downloads", "System Downloads folder"),
            ("export_directory", "Exports", "Source folder"),
        ):
            field = QLineEdit(str(getattr(session.initial.settings.directories, key) or ""))
            field.setPlaceholderText(placeholder)
            field.setClearButtonEnabled(True)
            field.setAccessibleName(title + " folder")
            browse = QPushButton("Browse…")
            browse.clicked.connect(lambda checked=False, target=field: self._browse(target))
            first.addLayout(self._row(title, field, browse, stretch_field=True))
            field.setEnabled(settings_valid)
            browse.setEnabled(settings_valid)
            self._paths[key] = field
        first.addWidget(workspace_label("You can change the destination for individual jobs.", "secondary"))
        if not settings_valid:
            first.addWidget(workspace_label(
                "Existing settings are protected. Recover them in Settings.", "secondary",
            ))
        defaults = QPushButton("Use setup defaults")
        defaults.clicked.connect(self._use_defaults)
        defaults.setEnabled(settings_valid or self._appearance_valid)
        first.addWidget(defaults, alignment=Qt.AlignmentFlag.AlignRight)

        for key, spec in DEPENDENCIES.items():
            choice = QCheckBox(spec.title)
            choice.setToolTip(f"Download and verify the managed copy from {spec.provider}.")
            reason = session.tool_unavailable_reason(key)
            choice.setEnabled(reason is None)
            second.addWidget(choice)
            second.addWidget(workspace_label(
                f"{spec.purpose} {reason or 'Provider: ' + spec.provider + '.'}", "secondary",
            ))
            self._tool_choices[key] = choice
        second.addWidget(workspace_label(
            "Selected tools download in the background after setup. Restart to use them. "
            "You can install or manage them later in Settings.", "secondary",
        ))
        recommendation = session.recommendation
        summary = hardware_summary(recommendation.hardware)
        second.addWidget(workspace_label(
            f"Detected hardware: {summary}."
            + ("" if recommendation.hardware.complete else " Using conservative limits."),
            "secondary",
        ))
        self._reset_limits = QCheckBox(
            f"Use recommended limits ({scheduling_summary(recommendation.preferences)})"
        )
        self._reset_limits.setToolTip(
            "Starting limits based on CPU and physical memory. Fine-tune them in Settings → Tasks."
        )
        self._reset_limits.setEnabled(settings_valid)
        self._reset_limits.setChecked(settings_valid and not session.initial.existing_profile)
        second.addWidget(self._reset_limits)

        self._back = QPushButton("Back")
        self._back.clicked.connect(self._previous)
        self.action_row.layout().insertWidget(1, self._back)
        self._show_step(0)

    @staticmethod
    def _panel():
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.SM)
        return panel, layout

    @staticmethod
    def _row(title, field, *extra, stretch_field=False):
        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        label = workspace_label(title, "secondary")
        label.setBuddy(field)
        if stretch_field:
            label.setMinimumWidth(80)
        row.addWidget(label, 0 if stretch_field else 1)
        row.addWidget(field, 1 if stretch_field else 0)
        for widget in extra:
            row.addWidget(widget)
        return row

    @staticmethod
    def _preview(preferences):
        app = QApplication.instance()
        if (app.property(THEME_PROPERTY) != preferences.theme.value
                or app.property(ACCENT_PROPERTY) != preferences.accent):
            apply_styles(app, preferences.theme, preferences.accent)

    def restore_appearance(self, *_):
        """Discard the temporary application-wide preview on any dismissal."""
        self._preview(self._before_preview)

    def _refresh_accent(self):
        theme = Theme(self._theme.currentData())
        effective = colors_for(theme, self._accent).ACCENT
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(effective))
        self._accent_button.setIcon(QIcon(swatch))
        self._accent_button.setText(f"{self._accent or 'Default'} · Change…")
        self._accent_button.setToolTip(f"Choose accent color (displayed as {effective}).")
        self._accent_reset.setVisible(self._accent is not None)
        self._accent_reset.setEnabled(self._appearance_valid and self._accent is not None)
        self._preview(AppearancePreferences(theme, self._accent))

    def _choose_accent(self):
        initial = self._accent or colors_for(Theme(self._theme.currentData())).ACCENT
        color = QColorDialog.getColor(QColor(initial), self, "Choose accent color")
        if color.isValid():
            self._accent = color.name().upper()
            self._refresh_accent()

    def _reset_accent(self):
        self._accent = None
        self._refresh_accent()

    def _browse(self, field):
        directory = QFileDialog.getExistingDirectory(self, "Choose output folder", field.text())
        if directory:
            field.setText(directory)

    def _use_defaults(self):
        if self._session.initial.appearance_error is None:
            self._theme.setCurrentIndex(self._theme.findData(Theme.DARK.value))
            self._reset_accent()
        if self._session.initial.settings_error is None:
            for field in self._paths.values():
                field.clear()
            self._reset_limits.setChecked(True)

    def _directories(self):
        preferences = DirectoryPreferences(**{
            key: Path(field.text().strip()) if field.text().strip() else None
            for key, field in self._paths.items()
        })
        validate_directories(preferences)
        return preferences

    def _show_step(self, step):
        self._step = step
        self._feedback.hide()
        self._appearance_panel.setVisible(step == 0)
        self._tools_panel.setVisible(step == 1)
        self._back.setVisible(step == 1)
        if step == 0:
            title = "Welcome to Xenon 2.0" if self._session.initial.existing_profile else "Welcome to Xenon"
            self.present(
                title,
                "Choose how Xenon looks and where new media jobs start. "
                "Your existing library and files will stay in place.",
                primary="Continue", secondary="Skip setup",
                on_primary=self._next, on_secondary=self._skip,
            )
            self._theme.setFocus()
        else:
            self.present(
                "Tools and performance",
                "Choose optional managed tools and task defaults. Nothing downloads unless you select it.",
                primary="Finish setup", secondary="Skip setup",
                on_primary=self._complete, on_secondary=self._skip,
            )
            self._back.setFocus()

    def _error(self, error):
        self._feedback.set_feedback(str(error), FeedbackTone.ERROR)
        self._feedback.show()
        self._fit_contents()

    def _next(self):
        try:
            self._directories()
        except XenonError as error:
            self._error(error)
            return
        self._show_step(1)

    def _previous(self):
        self._show_step(0)

    def _complete(self):
        try:
            self.tools = self._session.complete(
                self._directories(),
                AppearancePreferences(Theme(self._theme.currentData()), self._accent),
                reset_limits=self._reset_limits.isChecked(),
                tools=tuple(key for key, choice in self._tool_choices.items()
                            if choice.isEnabled() and choice.isChecked()),
            )
        except XenonError as error:
            self._error(error)
            return
        self.finish()

    def _skip(self):
        try:
            self._session.skip()
        except XenonError as error:
            self._error(error)
            return
        self.finish()
