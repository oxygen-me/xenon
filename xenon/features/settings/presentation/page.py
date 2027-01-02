"""Application and media tool settings workspace."""

from dataclasses import dataclass, replace
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QComboBox, QFileDialog, QMessageBox, QHBoxLayout, QLineEdit, QPushButton,
    QProgressBar, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from xenon.shared.appearance import Theme
from xenon.shared.errors import XenonError
from xenon.shared.events.types import (
    SchedulingPreferencesChanged, TaskDetailChanged, TaskFinished, TaskProgressChanged, TaskStateChanged,
)
from xenon.application.dependencies.catalogue import ManagedDependencyCatalogue
from xenon.shared.dependencies import DEPENDENCIES, ManagedOperation
from xenon.shared.events.types import FFmpegAvailabilityChanged, FFmpegCapabilitiesChanged, YtDlpAvailabilityChanged
from xenon.features.settings.domain.models import ApplicationSettings, DirectoryPreferences
from xenon.features.settings.application.recommendations import read_scheduling_recommendation
from xenon.shared.tasks.preferences import SchedulingPreferences, SCHEDULING_MAXIMUMS
from xenon.features.settings.presentation.catalogue import (
    CATEGORY_LABELS, ENTRIES, SCHEDULING_ENTRIES, SettingsCategory,
)
from xenon.gui.theme.tokens import Dimensions, Spacing, colors_for
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.presentation.dependency_status import (
    availability_tone, format_availability_source, format_availability_status,
    format_managed_state, format_capability_state,
)
from xenon.application.dependencies.availability import ToolAvailabilityStatus
from xenon.features.settings.presentation.formatting import (
    active_saved_description, draft_has_changes, hardware_summary, path_summary, restart_needed, restart_notice,
    scheduling_summary,
)
from xenon.features.updates.presentation.panel import ApplicationUpdatePanel


@dataclass
class ManagedToolControls:
    status: FeedbackLabel
    install: QPushButton
    update: QPushButton
    remove: QPushButton
    archive_row: QWidget
    archive: QComboBox
    restore: QPushButton


class SettingsPage(WorkspacePage):
    appearance_changed = Signal(object)

    def __init__(self, service, event_bus, ffmpeg, ytdlp, parent=None, *, task_manager=None, tools_root=None, dependency_recovery=(), update_root=None, request_update_install=None, appearance_service=None, request_restart=None, ffmpeg_capabilities=None):
        super().__init__("Settings", parent)
        self._service = service
        self._appearance_service = appearance_service
        self._request_restart = request_restart
        self._ffmpeg = ffmpeg
        self._ytdlp = ytdlp
        self._disposed = False
        self._task_manager = task_manager
        self._catalogue = (ManagedDependencyCatalogue(tools_root, task_manager)
                           if tools_root is not None and task_manager is not None else None)
        self._ffmpeg_capabilities = ffmpeg_capabilities
        self._install_id = None
        self._onboarding_queue = []
        self._onboarding_active = False
        self._onboarding_results = []
        self._onboarding_failed = False
        self._installed = False
        self._install_buttons = []
        self._managed_controls = {}
        self._application_updates = None
        self._install_operation = ManagedOperation.INSTALL
        self._pending_replacement = False
        self._sections = []
        self._category_buttons = {}
        self._build_navigation()
        self._build_restart_notice()
        if appearance_service is not None:
            self._build_appearance()
        self._build_scheduling()
        self._build_directories()
        self._build_tools(dependency_recovery)
        self._build_paths()
        if update_root is not None and request_update_install is not None and task_manager is not None:
            self._application_updates = ApplicationUpdatePanel(
                event_bus, task_manager, update_root, request_update_install, self.content,
            )
            self._register_section(SettingsCategory.UPDATES, self._application_updates, ("application_updates",))
        self._empty_search = workspace_label("No settings match your search.", "secondary")
        self._empty_search.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self._empty_search)
        self._empty_search.hide()
        self.body.addStretch()
        self._finish_navigation()
        self._subscriptions = (
            event_bus.subscribe(SchedulingPreferencesChanged, self._scheduling_changed),
            event_bus.subscribe(TaskFinished, self._install_finished),
            event_bus.subscribe(TaskDetailChanged, self._install_detail_changed),
            event_bus.subscribe(TaskProgressChanged, self._install_progress_changed),
            event_bus.subscribe(TaskStateChanged, self._install_state_changed),
            event_bus.subscribe(FFmpegAvailabilityChanged, self._availability_changed),
            event_bus.subscribe(FFmpegCapabilitiesChanged, self._availability_changed),
            event_bus.subscribe(YtDlpAvailabilityChanged, self._availability_changed),
        )
        self._refresh_managed()
        self._populate_scheduling(self._service.saved.scheduling)
        self._populate_directories(self._service.saved.directories)
        self.revert()
        self._availability_changed()
        self._apply_settings_filter()

    @property
    def application_updates(self):
        return self._application_updates

    def _build_navigation(self):
        """Keep the category rail and search outside the scrolling settings."""
        outer = self.layout()
        self.body.removeWidget(self.title_label)
        outer.removeWidget(self.scroll)
        heading = QWidget(self)
        title_row = QHBoxLayout(heading)
        title_row.setContentsMargins(Spacing.XL, Spacing.XL, Spacing.XL, Spacing.LG)
        title_row.setSpacing(Spacing.LG)
        title_row.addWidget(self.title_label)
        title_row.addStretch()
        self._settings_search = QLineEdit()
        self._settings_search.setObjectName("settingsSearch")
        self._settings_search.setAccessibleName("Search all settings")
        self._settings_search.setPlaceholderText("Search settings…")
        self._settings_search.setClearButtonEnabled(True)
        self._settings_search.setMaximumWidth(440)
        self._settings_search.setMinimumWidth(184)
        title_row.addWidget(self._settings_search, 1)
        outer.addWidget(heading)

        content = QWidget(self)
        row = QHBoxLayout(content)
        row.setContentsMargins(Spacing.XL, 0, Spacing.LG, Spacing.XL)
        row.setSpacing(Spacing.LG)
        navigation = QWidget(content)
        navigation.setFixedWidth(132)
        self._category_layout = QVBoxLayout(navigation)
        self._category_layout.setContentsMargins(0, 0, 0, 0)
        self._category_layout.setSpacing(Spacing.XS)
        self._category_group = QButtonGroup(self)
        row.addWidget(navigation)
        self.body.setContentsMargins(0, 0, Spacing.SM, 0)
        self.body.setSpacing(Spacing.LG)
        row.addWidget(self.scroll, 1)
        outer.addWidget(content, 1)

    def _register_section(self, category, widget, keys, *, rows=None):
        self._sections.append((category, widget, tuple(keys), rows or {}))
        self.body.addWidget(widget)

    def _finish_navigation(self):
        categories = {category for category, *_ in self._sections}
        for category, label in CATEGORY_LABELS.items():
            if category not in categories:
                continue
            button = QPushButton(label)
            button.setProperty("settingsCategory", True)
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setMinimumHeight(Dimensions.CONTROL_HEIGHT)
            button.clicked.connect(lambda checked=False, target=category: self.show_category(target))
            self._category_group.addButton(button)
            self._category_layout.addWidget(button)
            self._category_buttons[category] = button
        self._category_layout.addStretch()
        self._current_category = next(iter(self._category_buttons))
        self._category_buttons[self._current_category].setChecked(True)
        self._settings_search.textChanged.connect(self._apply_settings_filter)

    def show_category(self, category: SettingsCategory | str) -> bool:
        """Reveal a real category, including from application-update handoffs."""
        if self._disposed:
            return False
        try:
            category = SettingsCategory(category)
        except ValueError:
            return False
        if category not in self._category_buttons:
            return False
        self._current_category = category
        with QSignalBlocker(self._settings_search):
            self._settings_search.clear()
        self._apply_settings_filter()
        return True

    def _apply_settings_filter(self, *_):
        if self._disposed:
            return
        query = self._settings_search.text().strip()
        searching = bool(query)
        self._category_group.setExclusive(False)
        for category, button in self._category_buttons.items():
            button.setChecked(not searching and category == self._current_category)
        self._category_group.setExclusive(True)

        visible_count = 0
        for category, section, keys, rows in self._sections:
            matched = {key for key in keys if not searching or ENTRIES[key].matches(query)}
            shown = bool(matched) if searching else category == self._current_category
            section.setVisible(shown)
            # Show actual matching settings, not a second set of controls.
            for key, widget in rows.items():
                widget.setVisible(not searching or key in matched)
            if shown:
                visible_count += 1
                if searching and section is self._paths_section:
                    self._paths_toggle.setChecked(True)
        self._empty_search.setVisible(searching and not visible_count)
        self.scroll.verticalScrollBar().setValue(0)

    def _build_restart_notice(self):
        self._restart_notice_row = QWidget()
        row = QHBoxLayout(self._restart_notice_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(Spacing.MD)
        self._notice = self._feedback_label()
        row.addWidget(self._notice, 1)
        self._restart_button = QPushButton("Restart now")
        self._restart_button.setProperty("primaryAction", True)
        self._restart_button.clicked.connect(self._restart)
        row.addWidget(self._restart_button)
        self._recover_button = QPushButton("Recover settings")
        self._recover_button.setToolTip("Back up invalid settings and restore defaults.")
        self._recover_button.clicked.connect(self._recover_settings)
        row.addWidget(self._recover_button)
        self._recover_button.hide()
        self.body.addWidget(self._restart_notice_row)
        self._restart_notice_row.hide()
        self._restart_button.hide()

    def _restart_required(self):
        return restart_needed(
            startup_error=self._service.startup_error,
            restart_required=self._service.restart_required,
            installed=self._installed, pending_replacement=self._pending_replacement,
        )

    def _update_restart_button(self, dirty):
        dirty = dirty or self._directories_dirty() or self._service.saved.directories != self._directory_baseline
        required = self._request_restart is not None and self._restart_required()
        self._restart_button.setVisible(required)
        self._restart_button.setEnabled(
            required and not self._disposed and not dirty and self._install_id is None
        )
        self._restart_button.setToolTip(
            "Save or revert unsaved settings first." if dirty else
            "Wait for the tool installation to finish." if self._install_id is not None else
            "Restart Xenon to apply saved changes."
        )

    def _restart(self):
        if self._request_restart is None or not self._restart_button.isEnabled():
            return
        if QMessageBox.question(
                self, "Restart Xenon",
                "Restart Xenon to apply changes? Active background tasks will be "
                "cancelled and unsaved workspace changes will be lost.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self._restart_button.isEnabled() and not self._disposed:
            self._request_restart()

    def _build_appearance(self):
        section = WorkspaceSection("Appearance", framed=True)
        theme_row = QWidget()
        row = QHBoxLayout(theme_row)
        row.setContentsMargins(0, 0, 0, 0)
        label = workspace_label("Theme", "secondary")
        self._theme_combo = QComboBox()
        self._theme_combo.setAccessibleName("Theme")
        label.setBuddy(self._theme_combo)
        row.addWidget(label, 1)
        for theme, name in ((Theme.LIGHT, "Light"), (Theme.DARK, "Dark")):
            self._theme_combo.addItem(name, theme.value)
        row.addWidget(self._theme_combo)
        section.body.addWidget(theme_row)

        accent_row = QWidget()
        row = QHBoxLayout(accent_row)
        row.setContentsMargins(0, 0, 0, 0)
        label = workspace_label("Accent color", "secondary")
        self._accent_button = QPushButton()
        self._accent_button.setAccessibleName("Choose accent color")
        self._accent_button.clicked.connect(self._choose_accent)
        self._reset_accent_button = QPushButton("Use default")
        self._reset_accent_button.setAccessibleName("Reset accent color")
        self._reset_accent_button.clicked.connect(self._reset_accent)
        label.setBuddy(self._accent_button)
        row.addWidget(label, 1)
        row.addWidget(self._accent_button)
        row.addWidget(self._reset_accent_button)
        section.body.addWidget(accent_row)

        self._theme_feedback = self._feedback_label()
        error = self._appearance_service.startup_error or ""
        self._theme_feedback.set_feedback(error, FeedbackTone.ERROR)
        self._theme_feedback.setVisible(bool(error))
        section.body.addWidget(self._theme_feedback)
        self._register_section(SettingsCategory.APPEARANCE, section, ("theme", "accent"),
                               rows={"theme": theme_row, "accent": accent_row})
        self._refresh_appearance_controls()
        self._theme_combo.currentIndexChanged.connect(self._change_theme)

    def _refresh_appearance_controls(self):
        preferences = self._appearance_service.preferences
        with QSignalBlocker(self._theme_combo):
            self._theme_combo.setCurrentIndex(self._theme_combo.findData(preferences.theme.value))
        effective = colors_for(preferences.theme, preferences.accent).ACCENT
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(effective))
        self._accent_button.setIcon(QIcon(swatch))
        self._accent_button.setText(preferences.accent or "Default")
        self._accent_button.setToolTip(
            f"Choose accent color (displayed as {effective} for contrast). Changes apply immediately."
        )
        self._reset_accent_button.setEnabled(
            not self._disposed and (preferences.accent is not None or self._appearance_service.startup_error is not None)
        )

    def _build_scheduling(self):
        section = WorkspaceSection("Task concurrency", framed=True)
        section.body.addWidget(workspace_label(
            "Set how many jobs can run at once. Processing jobs also share the total processing limit. "
            "Lower limits do not cancel jobs already running.", "secondary",
        ))
        self._scheduling_fields = {}
        rows = {}
        self._scheduling_baseline = self._service.saved.scheduling
        for entry in SCHEDULING_ENTRIES:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, Spacing.XS, 0, Spacing.XS)
            line.setSpacing(Spacing.LG)
            labels = QVBoxLayout()
            labels.setContentsMargins(0, 0, 0, 0)
            labels.setSpacing(Spacing.XS)
            label = workspace_label(entry.title, "primary")
            description = workspace_label(entry.description, "secondary")
            labels.addWidget(label)
            labels.addWidget(description)
            line.addLayout(labels, 1)
            field = QSpinBox()
            field.setProperty("schedulingLimit", True)
            field.setRange(1, SCHEDULING_MAXIMUMS[entry.key])
            field.setValue(getattr(self._scheduling_baseline, entry.key))
            field.setFixedWidth(82)
            field.setAccessibleName(entry.title)
            field.setAccessibleDescription(entry.description)
            label.setBuddy(field)
            line.addWidget(field, alignment=Qt.AlignmentFlag.AlignVCenter)
            self._scheduling_fields[entry.key] = field
            rows[entry.key] = row
            section.body.addWidget(row)

        self._scheduling_recommendation = read_scheduling_recommendation()
        recommendation = self._scheduling_recommendation
        recommended_row = QHBoxLayout()
        recommended_row.setSpacing(Spacing.MD)
        recommended_row.addWidget(workspace_label(
            f"Recommended: {scheduling_summary(recommendation.preferences)}.\n"
            f"{hardware_summary(recommendation.hardware)}."
            + ("" if recommendation.hardware.complete else " Using conservative limits."),
            "secondary",
        ), 1)
        self._recommended_scheduling_button = QPushButton("Use recommended")
        self._recommended_scheduling_button.setToolTip(
            "Prepare hardware-based limits for all task categories. Save limits to apply them."
        )
        self._recommended_scheduling_button.clicked.connect(self.use_recommended_scheduling)
        recommended_row.addWidget(self._recommended_scheduling_button, alignment=Qt.AlignmentFlag.AlignVCenter)
        section.body.addLayout(recommended_row)

        self._scheduling_notice = self._feedback_label()
        self._scheduling_feedback = self._feedback_label()
        section.body.addWidget(self._scheduling_notice)
        section.body.addWidget(self._scheduling_feedback)
        self._scheduling_feedback.hide()
        actions = QHBoxLayout()
        self._save_scheduling_button = QPushButton("Save limits")
        self._save_scheduling_button.setProperty("primaryAction", True)
        self._save_scheduling_button.setToolTip("Save every limit in this category, including those hidden by search.")
        self._revert_scheduling_button = QPushButton("Revert edits")
        self._defaults_scheduling_button = QPushButton("Restore defaults")
        for button, callback in (
            (self._save_scheduling_button, self.save_scheduling),
            (self._revert_scheduling_button, self.revert_scheduling),
            (self._defaults_scheduling_button, self.restore_scheduling_defaults),
        ):
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        section.body.addLayout(actions)
        self._register_section(SettingsCategory.TASKS, section, tuple(rows), rows=rows)
        for field in self._scheduling_fields.values():
            field.valueChanged.connect(self._scheduling_field_changed)

    def _scheduling_value(self):
        return SchedulingPreferences(**{key: field.value() for key, field in self._scheduling_fields.items()})

    def _scheduling_dirty(self):
        return self._scheduling_value() != self._scheduling_baseline

    def _path_dirty(self):
        return draft_has_changes(self._ffmpeg_path.text(), self._ytdlp_path.text(), self._service.saved)

    def _set_scheduling_feedback(self, message, tone=FeedbackTone.NEUTRAL):
        self._scheduling_feedback.set_feedback(message, tone)
        self._scheduling_feedback.setVisible(bool(message))

    def _scheduling_field_changed(self, *_):
        self._set_scheduling_feedback("")
        self._update_scheduling_draft()

    def _update_scheduling_draft(self, *_):
        dirty = self._scheduling_dirty()
        conflict = self._service.saved.scheduling != self._scheduling_baseline
        error = self._service.startup_error
        message = (
            "Settings must be recovered before saving limits."
            if error else "Saved limits changed elsewhere. Revert edits to reload them."
            if conflict else "Unsaved limits. Changes apply immediately after saving."
            if dirty else "Saved limits are active."
        )
        self._scheduling_notice.set_feedback(message, FeedbackTone.WARNING if error or conflict or dirty else FeedbackTone.NEUTRAL)
        self._save_scheduling_button.setEnabled(not self._disposed and dirty and not error and not conflict)
        self._revert_scheduling_button.setEnabled(not self._disposed and (dirty or conflict))
        self._defaults_scheduling_button.setEnabled(not self._disposed and self._scheduling_value() != SchedulingPreferences())
        self._recommended_scheduling_button.setEnabled(
            not self._disposed and not error and not conflict
            and self._scheduling_value() != self._scheduling_recommendation.preferences
        )
        self._update_restart_button(self._path_dirty() or dirty or conflict)

    def _populate_scheduling(self, preferences):
        self._scheduling_baseline = preferences
        for key, field in self._scheduling_fields.items():
            with QSignalBlocker(field):
                field.setValue(getattr(preferences, key))
        self._update_scheduling_draft()

    def _sync_scheduling_saved(self):
        saved = self._service.saved.scheduling
        if not self._scheduling_dirty() or self._scheduling_value() == saved:
            self._populate_scheduling(saved)
        else:
            self._update_scheduling_draft()

    def _scheduling_changed(self, event):
        if not self._disposed:
            self._sync_scheduling_saved()

    def revert_scheduling(self):
        if self._disposed or not self.isEnabled():
            return
        self._populate_scheduling(self._service.saved.scheduling)
        self._set_scheduling_feedback("")

    def restore_scheduling_defaults(self):
        if self._disposed or not self.isEnabled():
            return
        self._set_scheduling_draft(SchedulingPreferences())
        self._set_scheduling_feedback("Defaults selected. Save limits to apply them.")

    def use_recommended_scheduling(self):
        if (self._disposed or not self.isEnabled() or self._service.startup_error
                or self._service.saved.scheduling != self._scheduling_baseline):
            return
        self._set_scheduling_draft(self._scheduling_recommendation.preferences)
        self._set_scheduling_feedback("Recommended limits selected. Save limits to apply them.")

    def _set_scheduling_draft(self, preferences):
        for key, field in self._scheduling_fields.items():
            with QSignalBlocker(field):
                field.setValue(getattr(preferences, key))
        self._update_scheduling_draft()

    def save_scheduling(self):
        if self._disposed or not self.isEnabled() or self._service.startup_error:
            return
        for field in self._scheduling_fields.values():
            field.interpretText()
        if self._service.saved.scheduling != self._scheduling_baseline:
            self._update_scheduling_draft()
            return
        preferences = self._scheduling_value()
        if preferences == self._service.saved.scheduling:
            return
        try:
            self._service.save(replace(self._service.saved, scheduling=preferences))
        except XenonError as error:
            self._set_scheduling_feedback(str(error), FeedbackTone.ERROR)
            return
        self._populate_scheduling(self._service.saved.scheduling)
        self._set_scheduling_feedback("Limits saved and applied.", FeedbackTone.SUCCESS)
        self._update_notice()

    def _build_directories(self):
        section = WorkspaceSection("Default output folders", framed=True)
        section.body.addWidget(workspace_label(
            "These are initial suggestions for new jobs. You can still choose a different "
            "destination per operation. Saved changes take effect after restart.",
            "secondary",
        ))
        self._directory_baseline = self._service.saved.directories
        self._directory_fields = {}
        self._directory_browse_buttons = []
        rows = {}
        for key, placeholder in (
            ("download_directory", "System Downloads folder"),
            ("export_directory", "Same folder as the source file"),
        ):
            entry = ENTRIES[key]
            row = QWidget()
            column = QVBoxLayout(row)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(Spacing.XS)
            label = workspace_label(entry.title, "body")
            column.addWidget(label)
            column.addWidget(workspace_label(entry.description, "secondary"))
            line = QHBoxLayout()
            field = QLineEdit(str(getattr(self._directory_baseline, key) or ""))
            field.setPlaceholderText(placeholder)
            field.setAccessibleName(entry.title)
            field.setClearButtonEnabled(True)
            label.setBuddy(field)
            browse = QPushButton("Choose folder…")
            browse.clicked.connect(lambda checked=False, target=field:
                                   self._browse_directory_preference(target))
            line.addWidget(field, 1)
            line.addWidget(browse)
            column.addLayout(line)
            section.body.addWidget(row)
            self._directory_fields[key] = field
            self._directory_browse_buttons.append(browse)
            rows[key] = row

        self._directory_notice = self._feedback_label()
        self._directory_active = self._label("")
        self._directory_feedback = self._feedback_label()
        section.body.addWidget(self._directory_notice)
        section.body.addWidget(self._directory_active)
        section.body.addWidget(self._directory_feedback)
        self._directory_feedback.hide()
        actions = QHBoxLayout()
        self._save_directories_button = QPushButton("Save folders")
        self._save_directories_button.setProperty("primaryAction", True)
        self._revert_directories_button = QPushButton("Revert edits")
        self._default_directories_button = QPushButton("Restore defaults")
        for button, callback in (
            (self._save_directories_button, self.save_directories),
            (self._revert_directories_button, self.revert_directories),
            (self._default_directories_button, self.restore_directory_defaults),
        ):
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        section.body.addLayout(actions)
        self._register_section(SettingsCategory.DIRECTORIES, section, tuple(rows), rows=rows)
        for field in self._directory_fields.values():
            field.textChanged.connect(self._directory_field_changed)

    def _browse_directory_preference(self, field):
        if self._disposed:
            return
        directory = QFileDialog.getExistingDirectory(self, "Choose output folder", field.text())
        if directory and not self._disposed:
            field.setText(directory)

    def _directories_dirty(self):
        return any(field.text() != str(getattr(self._directory_baseline, key) or "")
                   for key, field in self._directory_fields.items())

    def _directory_field_changed(self, *_):
        self._directory_feedback.hide()
        self._update_directory_draft()

    def _update_directory_draft(self):
        dirty = self._directories_dirty()
        conflict = self._service.saved.directories != self._directory_baseline
        error = self._service.startup_error
        message = (
            "Settings must be recovered before saving folders." if error else
            "Saved folders changed elsewhere. Revert edits to reload them." if conflict else
            "Unsaved folder preferences." if dirty else
            "Saved folders take effect after restart." if self._service.active.directories != self._service.saved.directories else
            "Current folder preferences are active."
        )
        self._directory_notice.set_feedback(
            message, FeedbackTone.WARNING if error or conflict or dirty else FeedbackTone.NEUTRAL,
        )
        self._save_directories_button.setEnabled(not self._disposed and dirty and not error and not conflict)
        self._revert_directories_button.setEnabled(not self._disposed and (dirty or conflict))
        self._default_directories_button.setEnabled(
            not self._disposed and any(field.text() for field in self._directory_fields.values())
        )
        active, saved = self._service.active.directories, self._service.saved.directories
        if active != saved:
            self._directory_active.setText(
                f"Active download folder: {active.download_directory or 'System Downloads'}\n"
                f"Active export folder: {active.export_directory or 'Source folders'}"
            )
        self._directory_active.setVisible(active != saved)
        self._update_restart_button(self._path_dirty() or self._scheduling_dirty()
                                    or self._service.saved.scheduling != self._scheduling_baseline)

    def _populate_directories(self, preferences):
        self._directory_baseline = preferences
        for key, field in self._directory_fields.items():
            with QSignalBlocker(field):
                field.setText(str(getattr(preferences, key) or ""))
        self._update_directory_draft()

    def _sync_directories_saved(self):
        saved = self._service.saved.directories
        if not self._directories_dirty():
            self._populate_directories(saved)
        else:
            self._update_directory_draft()

    def revert_directories(self):
        if self._disposed or not self.isEnabled():
            return
        self._populate_directories(self._service.saved.directories)
        self._directory_feedback.hide()

    def restore_directory_defaults(self):
        if self._disposed or not self.isEnabled():
            return
        for field in self._directory_fields.values():
            with QSignalBlocker(field):
                field.clear()
        self._directory_feedback.hide()
        self._update_directory_draft()

    def save_directories(self):
        if self._disposed or not self.isEnabled() or not self._save_directories_button.isEnabled():
            return
        if self._service.saved.directories != self._directory_baseline:
            self._update_directory_draft()
            return
        try:
            directories = DirectoryPreferences(**{
                key: Path(field.text()) if field.text() else None
                for key, field in self._directory_fields.items()
            })
            self._service.save(replace(self._service.saved, directories=directories))
        except XenonError as error:
            self._directory_feedback.set_feedback(str(error), FeedbackTone.ERROR)
            self._directory_feedback.show()
            return
        self._populate_directories(self._service.saved.directories)
        message = ("Folders saved. Restart to apply." if self._service.active.directories != self._service.saved.directories
                   else "Folders saved.")
        self._directory_feedback.set_feedback(message, FeedbackTone.SUCCESS)
        self._directory_feedback.show()
        self._update_notice()

    def _build_tools(self, dependency_recovery):
        tools = WorkspaceSection("Dependency catalogue", framed=True)
        self._check_tools_button = QPushButton("Check current tools")
        self._check_tools_button.clicked.connect(self._check_tools)
        tools.header.addWidget(self._check_tools_button)
        self._tool_rows = {}
        self._tool_sections = {}
        services = {"ffmpeg": self._ffmpeg, "yt-dlp": self._ytdlp}
        statuses = {key: self._build_tool(tools, spec, services[key])
                    for key, spec in DEPENDENCIES.items()}
        self._ffmpeg_status = statuses["ffmpeg"]
        self._ytdlp_status = statuses["yt-dlp"]
        self._install_section = WorkspaceSection("Dependency operation")
        self._install_target = workspace_label("", "secondary")
        self._install_section.header.addWidget(self._install_target)
        self._install_detail_label = self._feedback_label()
        self._install_progress_bar = QProgressBar()
        self._install_progress_bar.setAccessibleName("Dependency operation progress")
        self._install_progress_bar.setFormat("%p% overall")
        self._cancel_install_button = QPushButton("Cancel")
        self._cancel_install_button.clicked.connect(self._cancel_install)
        self._install_section.header.addWidget(self._cancel_install_button)
        for widget in (self._install_detail_label, self._install_progress_bar):
            self._install_section.body.addWidget(widget)
        self._install_feedback = self._feedback_label()
        self._install_feedback.hide()
        self._install_section.body.addWidget(self._install_feedback)
        for widget in (self._install_detail_label, self._install_progress_bar, self._cancel_install_button):
            widget.hide()
        self._install_section.hide()
        tools.body.addWidget(self._install_section)
        if dependency_recovery:
            recovery = self._feedback_label()
            recovery.set_feedback("\n".join(dependency_recovery), FeedbackTone.WARNING)
            tools.body.addWidget(recovery)
        self._register_section(SettingsCategory.DEPENDENCIES, tools, tuple(self._tool_sections), rows=self._tool_sections)

    def _build_tool(self, tools, spec, service):
        tool = spec.key
        section = WorkspaceSection(spec.title)
        status = self._feedback_label()
        section.header.addWidget(status)
        section.body.addWidget(workspace_label(
            spec.purpose + "\nUsed by: " + ", ".join(spec.features), "secondary",
        ))
        provider = workspace_label(
            f"{spec.provider} · {spec.platform} · {spec.release_policy}", "secondary",
        )
        section.body.addWidget(provider)
        links = workspace_label("", "secondary")
        links.setTextFormat(Qt.TextFormat.RichText)
        links.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        links.setOpenExternalLinks(True)
        links.setText(" · ".join(
            f'<a href="{escape(url, quote=True)}">{title}</a>'
            for title, url in (("Releases", spec.release_url), ("Source", spec.source_url),
                               ("Notices", spec.notice_url))
        ))
        section.body.addWidget(links)
        details = self._label("")
        details.hide()
        section.body.addWidget(details)
        self._tool_rows[tool] = (service, status, details, spec.installation_path_attribute)
        if tool == "ffmpeg" and self._ffmpeg_capabilities is not None:
            self._capability_label = self._label("")
            section.body.addWidget(self._capability_label)
        if self._catalogue is not None:
            label = self._feedback_label()
            section.body.addWidget(label)
            row = QHBoxLayout()
            row.addStretch()
            button = QPushButton("Install")
            button.setProperty("primaryAction", True)
            button.setAccessibleName("Install managed " + tool)
            button.clicked.connect(lambda checked=False, tool=tool: self._install(tool))
            update = QPushButton("Update / repair")
            update.setAccessibleName("Update or repair managed " + tool)
            update.clicked.connect(lambda checked=False, tool=tool: self._install(tool, replacement=True))
            remove = QPushButton("Remove")
            remove.setAccessibleName("Remove managed " + tool)
            remove.setToolTip("Remove at restart; retain the files as a recovery copy.")
            remove.clicked.connect(lambda checked=False, tool=tool: self._run_managed_operation(tool, ManagedOperation.REMOVE))
            for action in (button, update):
                action.setToolTip(spec.verification)
            for action in (button, update, remove):
                row.addWidget(action)
            section.body.addLayout(row)

            archive_row = QWidget()
            archive_layout = QHBoxLayout(archive_row)
            archive_layout.setContentsMargins(0, 0, 0, 0)
            archive_layout.addWidget(workspace_label("Recovery copy", "secondary"))
            archive = QComboBox()
            archive.setAccessibleName("Retained " + tool + " recovery copy")
            archive.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            archive.setMinimumContentsLength(12)
            archive.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            archive_layout.addWidget(archive, 1)
            restore = QPushButton("Restore")
            restore.setAccessibleName("Restore retained " + tool)
            restore.setToolTip("Verify and stage this copy for activation at restart.")
            restore.clicked.connect(lambda checked=False, tool=tool: self._restore_managed(tool))
            archive_layout.addWidget(restore)
            section.body.addWidget(archive_row)
            self._install_buttons.extend((button, update, remove, archive, restore))
            self._managed_controls[tool] = ManagedToolControls(label, button, update, remove, archive_row, archive, restore)
        tools.body.addWidget(section)
        self._tool_sections[spec.search_key] = section
        return status

    def _build_paths(self):
        section = WorkspaceSection("Custom tool paths", framed=True)
        self._paths_section = section
        self._paths_toggle = QPushButton("Edit paths")
        self._paths_toggle.setCheckable(True)
        self._paths_toggle.toggled.connect(self._toggle_paths)
        section.header.addWidget(self._paths_toggle)
        self._path_summary = workspace_label("", "secondary")
        section.body.addWidget(self._path_summary)
        self._draft_notice = self._feedback_label()
        section.body.addWidget(self._draft_notice)

        self._path_editor = QWidget()
        layout = QVBoxLayout(self._path_editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.MD)
        layout.addWidget(workspace_label(
            "Leave a path empty to use automatic discovery. Saved changes take effect after restarting.",
            "secondary",
        ))
        self._ffmpeg_path = self._path_field(layout, "FFmpeg / FFprobe directory", "Choose folder…", self._browse_ffmpeg)
        self._ytdlp_path = self._path_field(layout, "yt-dlp executable", "Choose file…", self._browse_ytdlp)
        self._active = self._label("")
        layout.addWidget(self._active)
        actions = QHBoxLayout()
        self._save_button = QPushButton("Save paths")
        self._save_button.setProperty("primaryAction", True)
        self._revert_button = QPushButton("Revert edits")
        self._defaults_button = QPushButton("Restore defaults")
        for button, callback in ((self._save_button, self.save), (self._revert_button, self.revert), (self._defaults_button, self.restore_defaults)):
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        section.body.addWidget(self._path_editor)
        self._path_editor.hide()
        self._feedback = self._feedback_label()
        self._feedback.hide()
        section.body.addWidget(self._feedback)
        self._ffmpeg_path.textChanged.connect(self._update_path_draft)
        self._ytdlp_path.textChanged.connect(self._update_path_draft)
        self._register_section(SettingsCategory.DEPENDENCIES, section, ("ffmpeg_path", "ytdlp_path"))

    def _toggle_paths(self, expanded):
        self._paths_toggle.setText("Hide path settings" if expanded else "Edit paths")
        self._path_editor.setVisible(expanded)

    def _update_path_draft(self):
        saved = self._service.saved
        self._path_summary.setText("Saved: " + path_summary(saved))
        dirty = draft_has_changes(self._ffmpeg_path.text(), self._ytdlp_path.text(), saved)
        self._draft_notice.set_feedback(
            "Unsaved path changes." if dirty else "", FeedbackTone.WARNING,
        )
        self._draft_notice.setVisible(dirty)
        self._save_button.setEnabled(not self._disposed and self._service.startup_error is None)
        self._update_restart_button(dirty or self._scheduling_dirty()
                                    or self._service.saved.scheduling != self._scheduling_baseline)

    @staticmethod
    def _path_field(layout, title, button_text, browse):
        label = workspace_label(title, "secondary")
        layout.addWidget(label)
        row = QHBoxLayout()
        field = QLineEdit()
        field.setAccessibleName(title + " saved path")
        field.setPlaceholderText("Automatic discovery")
        field.setClearButtonEnabled(True)
        label.setBuddy(field)
        button = QPushButton(button_text)
        button.clicked.connect(browse)
        row.addWidget(field, 1)
        row.addWidget(button)
        layout.addLayout(row)
        return field

    def _check_tools(self):
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return
        self._refresh_managed()
        self._update_notice()
        for service in self._tool_check_services():
            if not service.availability.is_checking:
                service.refresh()

    def _tool_check_services(self):
        services = [row[0] for row in self._tool_rows.values()]
        if self._ffmpeg_capabilities is not None:
            services.append(self._ffmpeg_capabilities)
        return services

    def _update_check_button(self):
        self._check_tools_button.setEnabled(
            not self._disposed and self._install_id is None
            and any(not service.availability.is_checking for service in self._tool_check_services())
        )

    def _change_theme(self, index):
        if self._disposed or not self.isEnabled() or index < 0:
            return
        self._commit_appearance(self._appearance_service.set_theme, Theme(self._theme_combo.itemData(index)))

    def _choose_accent(self):
        if self._disposed or not self.isEnabled():
            return
        preferences = self._appearance_service.preferences
        initial = preferences.accent or colors_for(preferences.theme).ACCENT
        color = QColorDialog.getColor(
            QColor(initial), self, "Choose accent color", QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if color.isValid() and not self._disposed and self.isEnabled():
            self._commit_appearance(self._appearance_service.set_accent, color.name())

    def _reset_accent(self):
        if not self._disposed and self.isEnabled():
            self._commit_appearance(self._appearance_service.set_accent, None)

    def _commit_appearance(self, setter, value):
        previous = self._appearance_service.preferences
        try:
            setter(value)
        except XenonError as error:
            self._refresh_appearance_controls()
            self._theme_feedback.set_feedback(str(error), FeedbackTone.ERROR)
            self._theme_feedback.show()
            return
        self._refresh_appearance_controls()
        self._theme_feedback.set_feedback("")
        self._theme_feedback.hide()
        if self._appearance_service.preferences != previous:
            self.appearance_changed.emit(self._appearance_service.preferences)

    def _refresh_managed(self):
        self._pending_replacement = False
        for tool, controls in self._managed_controls.items():
            spec = DEPENDENCIES[tool]
            state = self._catalogue.snapshot(tool)
            self._pending_replacement |= state.restart_required
            controls.status.set_feedback(*format_managed_state(state))
            idle = not self._disposed and self._install_id is None
            for button, operation in (
                (controls.install, ManagedOperation.INSTALL),
                (controls.update, ManagedOperation.UPDATE_REPAIR),
                (controls.remove, ManagedOperation.REMOVE),
            ):
                allowed = state.allows(spec, operation)
                button.setVisible(allowed)
                button.setEnabled(idle and allowed)
            selection = controls.archive.currentData()
            with QSignalBlocker(controls.archive):
                controls.archive.clear()
                for copy in state.archives:
                    version = copy.recorded_version or "Version not recorded"
                    controls.archive.addItem(f"{version} · {copy.archive_id[-8:]}", copy)
                    if copy == selection:
                        controls.archive.setCurrentIndex(controls.archive.count() - 1)
            allowed = state.allows(spec, ManagedOperation.ROLLBACK)
            controls.archive_row.setVisible(allowed)
            controls.archive.setEnabled(idle and allowed)
            controls.restore.setEnabled(idle and allowed)
        self._update_check_button()

    def _install(self, tool, *, replacement=False):
        operation = ManagedOperation.UPDATE_REPAIR if replacement else ManagedOperation.INSTALL
        self._run_managed_operation(tool, operation)

    def _restore_managed(self, tool):
        if tool in self._managed_controls:
            archive = self._managed_controls[tool].archive.currentData()
            self._run_managed_operation(tool, ManagedOperation.ROLLBACK, archive=archive)

    def _run_managed_operation(self, tool, operation, *, archive=None):
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return
        if tool not in self._managed_controls:
            return
        spec = DEPENDENCIES[tool]
        state = self._catalogue.snapshot(tool)
        if (not state.allows(spec, operation)
                or (operation is ManagedOperation.ROLLBACK and archive not in state.archives)):
            self._refresh_managed()
            self._update_notice()
            return
        if operation is ManagedOperation.REMOVE:
            action = "Remove"
            message = (f"Remove Xenon's managed {spec.title} on restart? "
                       "The files will be retained as a recovery copy, so this does not reclaim disk space. "
                       "Features requiring this tool may become unavailable.")
        elif operation is ManagedOperation.ROLLBACK:
            action = "Restore"
            version = archive.recorded_version or "version not recorded"
            message = (f"Verify and restore {spec.title} ({version}, copy {archive.archive_id[-8:]})? "
                       "The copy will activate on restart; current managed files will be retained.")
        else:
            replacement = operation is ManagedOperation.UPDATE_REPAIR
            action = "Update / repair" if replacement else "Install"
            message = (
                f"Download and verify {spec.title} from {spec.provider}? "
                + ("The replacement will activate on restart. Previous managed files will be retained."
                   if replacement else "Install into Xenon's managed directory. Restart to use it.")
            )
        message += " Configured paths are not changed."
        if QMessageBox.question(self, action + ' dependency', message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._begin_managed_task(tool, operation, archive=archive)

    def _begin_managed_task(self, tool, operation, *, archive=None):
        spec = DEPENDENCIES[tool]
        action = {
            ManagedOperation.INSTALL: "Install",
            ManagedOperation.UPDATE_REPAIR: "Update / repair",
            ManagedOperation.REMOVE: "Remove",
            ManagedOperation.ROLLBACK: "Restore",
        }[operation]
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return False
        try:
            task = self._catalogue.submit(tool, operation, archive=archive)
        except (XenonError, RuntimeError) as error:
            self._install_target.setText(spec.title)
            self._install_feedback.set_feedback(str(error), FeedbackTone.ERROR)
            self._install_feedback.show()
            self._install_section.show()
            self._refresh_managed()
            self._update_notice()
            return False
        self._install_operation = operation
        self._install_id = task.id
        self._refresh_managed()
        self._update_notice()
        self._install_feedback.set_feedback("")
        self._install_feedback.hide()
        self._install_target.setText(spec.title)
        self._install_detail_label.set_feedback(f"{action} {tool}: starting…", FeedbackTone.INFO)
        self._install_section.show()
        self._install_progress_bar.setRange(0, 0)
        self._cancel_install_button.setEnabled(True)
        for widget in (self._install_detail_label, self._install_progress_bar,
                       self._cancel_install_button):
            widget.show()

        return True

    def begin_onboarding_installs(self, tools):
        """Submit only explicitly selected managed installs, one at a time."""
        if (self._disposed or not self.isEnabled() or self._catalogue is None
                or self._install_id is not None or self._onboarding_active):
            return
        self._onboarding_queue = list(dict.fromkeys(
            tool for tool in tools if tool in self._managed_controls
        ))
        self._onboarding_results = []
        self._onboarding_failed = False
        self._onboarding_active = bool(self._onboarding_queue)
        self._advance_onboarding_installs()

    def _advance_onboarding_installs(self):
        if not self._onboarding_active or self._disposed or not self.isEnabled():
            return
        while self._onboarding_queue:
            tool = self._onboarding_queue.pop(0)
            if self._begin_managed_task(tool, ManagedOperation.INSTALL):
                return
            self._onboarding_failed = True
            self._onboarding_results.append(
                f"{DEPENDENCIES[tool].title}: {self._install_feedback.message}"
            )
        self._onboarding_active = False
        self._install_target.setText("Setup tools")
        self._install_feedback.set_feedback(
            " ".join(self._onboarding_results),
            FeedbackTone.ERROR if self._onboarding_failed else FeedbackTone.NEUTRAL,
        )
        self._install_feedback.show()
        self._install_section.show()

    def _matches_install(self, event):
        return (not self._disposed and self._install_id is not None
                and event.task_id == self._install_id)

    def _install_detail_changed(self, event):
        if self._matches_install(event) and self._cancel_install_button.isEnabled():
            self._install_detail_label.set_feedback(event.detail, FeedbackTone.INFO)

    def _install_progress_changed(self, event):
        if self._matches_install(event):
            self._install_progress_bar.setRange(0, 100)
            self._install_progress_bar.setValue(int(event.progress))

    def _install_state_changed(self, event):
        if self._matches_install(event) and event.current_status == 'CANCELLING':
            self._cancel_install_button.setEnabled(False)
            self._install_detail_label.set_feedback("Cancelling dependency operation…", FeedbackTone.INFO)

    def _cancel_install(self):
        if (self._disposed or self._install_id is None
                or not self._cancel_install_button.isEnabled()):
            return
        self._cancel_install_button.setEnabled(False)
        if self._onboarding_active and self._onboarding_queue:
            self._onboarding_queue.clear()
            self._onboarding_results.append("Remaining setup installations skipped.")
        self._install_detail_label.set_feedback("Cancelling dependency operation…", FeedbackTone.INFO)
        self._task_manager.request_cancellation(self._install_id)

    def _install_finished(self, event):
        if self._disposed or self._install_id is None or event.task_id != self._install_id:
            return
        self._install_id = None
        for widget in (self._install_detail_label, self._install_progress_bar,
                       self._cancel_install_button):
            widget.hide()
        if event.status == 'COMPLETED':
            self._installed = True
            message = {
                ManagedOperation.INSTALL: "Installation complete. Restart to use it.",
                ManagedOperation.UPDATE_REPAIR: "Replacement verified and staged. Restart to activate it.",
                ManagedOperation.REMOVE: "Removal staged. Restart to retire the managed installation.",
                ManagedOperation.ROLLBACK: "Recovery copy verified and staged. Restart to activate it.",
            }[self._install_operation]
            self._install_feedback.set_feedback(message, FeedbackTone.SUCCESS)
        elif event.status == 'CANCELLED':
            self._install_feedback.set_feedback("Installation cancelled." if self._install_operation in (ManagedOperation.INSTALL, ManagedOperation.UPDATE_REPAIR) else "Dependency operation cancelled.")
        else:
            self._install_feedback.set_feedback(event.error or "Dependency operation failed.", FeedbackTone.ERROR)
        self._install_feedback.show()
        self._refresh_managed()
        self._update_notice()
        if self._onboarding_active:
            self._onboarding_failed |= event.status == "FAILED"
            self._onboarding_results.append(
                f"{self._install_target.text()}: {self._install_feedback.message}"
            )
            if event.status == 'CANCELLED':
                if self._onboarding_queue:
                    self._onboarding_results.append("Remaining setup installations skipped.")
                self._onboarding_queue.clear()
            self._advance_onboarding_installs()

    def _recover_settings(self):
        if self._disposed or not self.isEnabled() or not self._service.startup_error:
            return
        if QMessageBox.question(
                self, 'Recover settings',
                'Back up the existing invalid or unsupported settings file and reset '
                'saved settings to defaults? Unsaved edits will be discarded.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self._disposed or not self.isEnabled():
            return
        try:
            backup = self._service.recover_defaults()
        except XenonError as error:
            self.show_category(SettingsCategory.DEPENDENCIES)
            self._set_path_feedback(str(error), FeedbackTone.ERROR)
            return
        self._populate_scheduling(self._service.saved.scheduling)
        self._set_scheduling_feedback("")
        self._populate_directories(self._service.saved.directories)
        self._directory_feedback.hide()
        self._populate(self._service.saved)
        self.show_category(SettingsCategory.DEPENDENCIES)
        self._set_path_feedback(f"Settings recovered. Original saved to {backup}", FeedbackTone.SUCCESS)
        self._update_notice()

    @staticmethod
    def _label(text):
        label = workspace_label(text, "secondary")
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        return label

    @staticmethod
    def _feedback_label():
        label = FeedbackLabel()
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def _set_path_feedback(self, message, tone=FeedbackTone.NEUTRAL):
        self._feedback.set_feedback(message, tone)
        self._feedback.setVisible(bool(message))

    def _browse_ffmpeg(self):
        path = QFileDialog.getExistingDirectory(self, 'Select FFmpeg directory', self._ffmpeg_path.text())
        if path:
            self._ffmpeg_path.setText(path)

    def _browse_ytdlp(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Select yt-dlp executable', self._ytdlp_path.text(), 'Executables (*.exe)')
        if path:
            self._ytdlp_path.setText(path)

    def _populate(self, settings):
        with QSignalBlocker(self._ffmpeg_path), QSignalBlocker(self._ytdlp_path):
            self._ffmpeg_path.setText(str(settings.ffmpeg_directory or ''))
            self._ytdlp_path.setText(str(settings.ytdlp_path or ''))
        self._update_path_draft()

    def revert(self):
        if self._disposed or not self.isEnabled():
            return
        self._populate(self._service.saved)
        self._set_path_feedback("")
        self._update_notice()

    def restore_defaults(self):
        if self._disposed or not self.isEnabled():
            return
        self._populate(ApplicationSettings())
        self._set_path_feedback("Defaults selected. Save paths to persist changes.")

    def save(self):
        if self._disposed or not self.isEnabled():
            return
        ffmpeg = self._ffmpeg_path.text()
        ytdlp = self._ytdlp_path.text()
        try:
            self._service.save(replace(
                self._service.saved,
                ffmpeg_directory=Path(ffmpeg) if ffmpeg else None,
                ytdlp_path=Path(ytdlp) if ytdlp else None,
            ))
        except XenonError as error:
            self._set_path_feedback(str(error), FeedbackTone.ERROR)
            return
        self._populate(self._service.saved)
        self._set_path_feedback("Settings saved.", FeedbackTone.SUCCESS)
        self._update_notice()

    def _update_notice(self):
        active, saved = self._service.active, self._service.saved
        description = active_saved_description(active, saved)
        self._active.setText(description)
        self._active.setVisible(bool(description))
        error = self._service.startup_error
        self._recover_button.setVisible(bool(error))
        message = restart_notice(
            startup_error=error, restart_required=self._service.restart_required,
            installed=self._installed, pending_replacement=self._pending_replacement,
        )
        self._notice.set_feedback(message, FeedbackTone.ERROR if error else FeedbackTone.WARNING)
        self._notice.setVisible(bool(message))
        self._restart_notice_row.setVisible(bool(message))
        self._sync_scheduling_saved()
        self._sync_directories_saved()
        self._update_path_draft()

    def _availability_changed(self, event=None):
        if self._disposed:
            return
        for service, label, details, attribute in self._tool_rows.values():
            snapshot = service.availability
            if snapshot.status is ToolAvailabilityStatus.AVAILABLE and not snapshot.is_available:
                label.set_feedback("Check again", FeedbackTone.WARNING)
            else:
                label.set_feedback(format_availability_status(snapshot), availability_tone(snapshot))
            lines = []
            if snapshot.is_available and snapshot.installation is not None:
                installation = snapshot.installation
                source = format_availability_source(installation.source)
                version = getattr(installation, "version", None)
                lines.append("Selected: " + (f"{source} · {version}" if isinstance(version, str) and version else source))
                lines.append(str(getattr(installation, attribute)))
            if snapshot.error:
                lines.append(snapshot.error)
            elif snapshot.status is ToolAvailabilityStatus.UNAVAILABLE:
                lines.append("No valid installation found.")
            details.setText("\n".join(lines))
            details.setVisible(bool(lines))
        if self._ffmpeg_capabilities is not None:
            self._capability_label.setText(format_capability_state(
                self._ffmpeg.availability, self._ffmpeg_capabilities.availability,
            ))
        self._update_check_button()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._onboarding_queue.clear()
        self._onboarding_active = False
        self._restart_button.setEnabled(False)
        self._settings_search.setEnabled(False)
        for button in (*self._install_buttons, self._check_tools_button, self._cancel_install_button):
            button.setEnabled(False)
        if self._appearance_service is not None:
            self._theme_combo.setEnabled(False)
            self._accent_button.setEnabled(False)
            self._reset_accent_button.setEnabled(False)
        for button in self._category_buttons.values():
            button.setEnabled(False)
        for field in (*self._scheduling_fields.values(), *self._directory_fields.values(),
                      *self._directory_browse_buttons, self._save_directories_button,
                      self._revert_directories_button, self._default_directories_button):
            field.setEnabled(False)
        for button in (self._save_scheduling_button, self._revert_scheduling_button,
                       self._defaults_scheduling_button, self._recommended_scheduling_button):
            button.setEnabled(False)
        if self._application_updates is not None:
            self._application_updates.dispose()
        for subscription in self._subscriptions:
            subscription.cancel()
