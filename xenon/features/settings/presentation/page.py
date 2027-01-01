"""Application and media tool settings workspace."""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QMessageBox, QHBoxLayout, QLineEdit, QPushButton,
    QProgressBar, QSizePolicy, QVBoxLayout, QWidget,
)

from xenon.shared.appearance import Theme
from xenon.shared.errors import XenonError
from xenon.shared.events.types import (
    TaskDetailChanged, TaskFinished, TaskProgressChanged, TaskStateChanged,
)
from xenon.infrastructure.dependencies.installer import install, managed_status, stage_update
from xenon.shared.events.types import FFmpegAvailabilityChanged, YtDlpAvailabilityChanged
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.gui.theme.tokens import Spacing
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.presentation.dependency_status import (
    availability_tone, format_availability_source, format_availability_status,
)
from xenon.application.dependencies.availability import ToolAvailabilityStatus
from xenon.features.settings.presentation.formatting import (
    active_saved_description, draft_has_changes, path_summary, restart_needed, restart_notice,
)
from xenon.features.updates.presentation.panel import ApplicationUpdatePanel


class SettingsPage(WorkspacePage):
    theme_changed = Signal(object)

    def __init__(self, service, event_bus, ffmpeg, ytdlp, parent=None, *, task_manager=None, tools_root=None, dependency_recovery=(), update_root=None, request_update_install=None, appearance_service=None, request_restart=None):
        super().__init__("Settings", parent)
        self._service = service
        self._appearance_service = appearance_service
        self._request_restart = request_restart
        self._ffmpeg = ffmpeg
        self._ytdlp = ytdlp
        self._disposed = False
        self._task_manager = task_manager
        self._tools_root = tools_root
        self._install_id = None
        self._installed = False
        self._install_buttons = []
        self._managed_controls = {}
        self._application_updates = None
        self._replacement = False
        self._pending_replacement = False
        self._build_restart_notice()
        if appearance_service is not None:
            self._build_appearance(self.body)
        self._build_tools(dependency_recovery)
        self._build_paths()
        if update_root is not None and request_update_install is not None and task_manager is not None:
            self._application_updates = ApplicationUpdatePanel(
                event_bus, task_manager, update_root, request_update_install, self.content,
            )
            self.body.addWidget(self._application_updates)
        self.body.addStretch()
        self._subscriptions = (
            event_bus.subscribe(TaskFinished, self._install_finished),
            event_bus.subscribe(TaskDetailChanged, self._install_detail_changed),
            event_bus.subscribe(TaskProgressChanged, self._install_progress_changed),
            event_bus.subscribe(TaskStateChanged, self._install_state_changed),
            event_bus.subscribe(FFmpegAvailabilityChanged, self._availability_changed),
            event_bus.subscribe(YtDlpAvailabilityChanged, self._availability_changed),
        )
        self._refresh_managed()
        self.revert()
        self._availability_changed()

    @property
    def application_updates(self):
        return self._application_updates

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
        required = self._request_restart is not None and self._restart_required()
        self._restart_button.setVisible(required)
        self._restart_button.setEnabled(
            required and not self._disposed and not dirty and self._install_id is None
        )
        self._restart_button.setToolTip(
            "Save or revert unsaved path changes first." if dirty else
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

    def _build_appearance(self, layout):
        section = WorkspaceSection("Appearance", framed=True)
        row = QHBoxLayout()
        label = workspace_label("Theme", "secondary")
        self._theme_combo = QComboBox()
        self._theme_combo.setAccessibleName("Theme")
        label.setBuddy(self._theme_combo)
        row.addWidget(label)
        for theme, name in ((Theme.LIGHT, "Light"), (Theme.DARK, "Dark")):
            self._theme_combo.addItem(name, theme.value)
        self._theme_combo.setCurrentIndex(
            self._theme_combo.findData(self._appearance_service.theme.value)
        )
        row.addWidget(self._theme_combo)
        row.addWidget(workspace_label("Applies immediately", "secondary"))
        row.addStretch()
        section.body.addLayout(row)
        self._theme_feedback = self._feedback_label()
        error = self._appearance_service.startup_error or ""
        self._theme_feedback.set_feedback(error, FeedbackTone.ERROR)
        self._theme_feedback.setVisible(bool(error))
        section.body.addWidget(self._theme_feedback)
        layout.addWidget(section)
        self._theme_combo.currentIndexChanged.connect(self._change_theme)

    def _build_tools(self, dependency_recovery):
        tools = WorkspaceSection("Media tools", framed=True)
        self._check_tools_button = QPushButton("Check current tools")
        self._check_tools_button.clicked.connect(self._check_tools)
        tools.header.addWidget(self._check_tools_button)
        self._tool_rows = {}
        self._ffmpeg_status = self._build_tool(
            tools, "ffmpeg", "FFmpeg / FFprobe", "Inspect, convert and process media files.",
            self._ffmpeg, "directory",
        )
        self._ytdlp_status = self._build_tool(
            tools, "yt-dlp", "yt-dlp", "Find and download media from supported links.",
            self._ytdlp, "executable_path",
        )
        self._install_section = WorkspaceSection("Tool installation")
        self._install_target = workspace_label("", "secondary")
        self._install_section.header.addWidget(self._install_target)
        self._install_detail_label = self._feedback_label()
        self._install_progress_bar = QProgressBar()
        self._install_progress_bar.setAccessibleName("Tool installation progress")
        self._install_progress_bar.setFormat("%p% overall")
        self._cancel_install_button = QPushButton("Cancel installation")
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
        self.body.addWidget(tools)

    def _build_tool(self, tools, tool, title, purpose, service, path_attribute):
        section = WorkspaceSection(title)
        status = self._feedback_label()
        section.header.addWidget(status)
        section.body.addWidget(workspace_label(purpose, "secondary"))
        details = self._label("")
        details.hide()
        section.body.addWidget(details)
        self._tool_rows[tool] = (service, status, details, path_attribute)
        if self._task_manager is not None and self._tools_root is not None:
            label = self._feedback_label()
            row = QHBoxLayout()
            row.addWidget(label, 1)
            button = QPushButton("Install")
            button.setProperty("primaryAction", True)
            button.setAccessibleName("Install managed " + tool)
            button.clicked.connect(lambda checked=False, tool=tool: self._install(tool))
            update = QPushButton("Update / repair")
            update.setAccessibleName("Update or repair managed " + tool)
            update.clicked.connect(lambda checked=False, tool=tool: self._install(tool, replacement=True))
            row.addWidget(button)
            row.addWidget(update)
            section.body.addLayout(row)
            self._install_buttons.extend((button, update))
            self._managed_controls[tool] = (label, button, update)
        tools.body.addWidget(section)
        return status

    def _build_paths(self):
        section = WorkspaceSection("Custom tool paths", framed=True)
        self._paths_toggle = QPushButton("Edit paths")
        self._paths_toggle.setCheckable(True)
        self._paths_toggle.toggled.connect(self._toggle_paths)
        section.header.addWidget(self._paths_toggle)
        self._path_summary = workspace_label("", "secondary")
        section.body.addWidget(self._path_summary)
        self._recover_button = QPushButton("Back up invalid settings and reset")
        self._recover_button.clicked.connect(self._recover_settings)
        section.body.addWidget(self._recover_button)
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
        self.body.addWidget(section)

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
        self._update_restart_button(dirty)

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
        for service, *_ in self._tool_rows.values():
            if not service.availability.is_checking:
                service.refresh()

    def _update_check_button(self):
        self._check_tools_button.setEnabled(
            not self._disposed and self._install_id is None
            and any(not service.availability.is_checking for service, *_ in self._tool_rows.values())
        )

    def _change_theme(self, index):
        if self._disposed or not self.isEnabled() or index < 0:
            return
        theme = Theme(self._theme_combo.itemData(index))
        try:
            self._appearance_service.set_theme(theme)
        except XenonError as error:
            previous = self._theme_combo.blockSignals(True)
            try:
                self._theme_combo.setCurrentIndex(
                    self._theme_combo.findData(self._appearance_service.theme.value)
                )
            finally:
                self._theme_combo.blockSignals(previous)
            self._theme_feedback.set_feedback(str(error), FeedbackTone.ERROR)
            self._theme_feedback.show()
            return
        self._theme_feedback.set_feedback("")
        self._theme_feedback.hide()
        self.theme_changed.emit(theme)

    def _refresh_managed(self):
        self._pending_replacement = False
        for tool, (label, install_button, update_button) in self._managed_controls.items():
            installed, queued, status = managed_status(self._tools_root, tool)
            self._pending_replacement |= queued and 'pending' in status
            label.set_feedback(
                f"Managed installation: {status}",
                FeedbackTone.WARNING if queued else FeedbackTone.NEUTRAL,
            )
            idle = not self._disposed and self._install_id is None and not queued
            install_button.setVisible(not queued and not installed)
            update_button.setVisible(not queued and installed)
            install_button.setEnabled(idle and not installed)
            update_button.setEnabled(idle and installed)
        self._update_check_button()

    def _install(self, tool, *, replacement=False):
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return
        if tool not in self._managed_controls:
            return
        installed, queued, _ = managed_status(self._tools_root, tool)
        if queued or installed != replacement:
            self._refresh_managed()
            self._update_notice()
            return
        action = 'Update / repair' if replacement else 'Install'
        message = (
            f'Download and verify the current {tool} release? '
            'It will replace only the managed installation on restart. '
            'The previous files will be retained.'
            if replacement else
            f'Download and install {tool} from its official distribution?'
        )
        if QMessageBox.question(self, action + ' dependency', message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return
        installed, queued, _ = managed_status(self._tools_root, tool)
        if queued or installed != replacement:
            self._refresh_managed()
            self._update_notice()
            return
        task = self._task_manager.submit(
            action + ' ' + tool, stage_update if replacement else install,
            self._tools_root, tool,
        )
        self._replacement = replacement
        self._install_id = task.id
        self._refresh_managed()
        self._update_notice()
        self._install_feedback.set_feedback("")
        self._install_feedback.hide()
        self._install_target.setText("FFmpeg / FFprobe" if tool == "ffmpeg" else tool)
        self._install_detail_label.set_feedback(f"{action} {tool}: starting…", FeedbackTone.INFO)
        self._install_section.show()
        self._install_progress_bar.setRange(0, 0)
        self._cancel_install_button.setEnabled(True)
        for widget in (self._install_detail_label, self._install_progress_bar,
                       self._cancel_install_button):
            widget.show()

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
            self._install_detail_label.set_feedback("Cancelling installation…", FeedbackTone.INFO)

    def _cancel_install(self):
        if (self._disposed or self._install_id is None
                or not self._cancel_install_button.isEnabled()):
            return
        self._cancel_install_button.setEnabled(False)
        self._install_detail_label.set_feedback("Cancelling installation…", FeedbackTone.INFO)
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
            self._install_feedback.set_feedback(
                "Replacement verified and staged. Restart to activate it."
                if self._replacement else "Installation complete. Restart to use it.",
                FeedbackTone.SUCCESS,
            )
        elif event.status == 'CANCELLED':
            self._install_feedback.set_feedback("Installation cancelled.")
        else:
            self._install_feedback.set_feedback(event.error or "Installation failed.", FeedbackTone.ERROR)
        self._install_feedback.show()
        self._refresh_managed()
        self._update_notice()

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
            self._set_path_feedback(str(error), FeedbackTone.ERROR)
            return
        self._populate(self._service.saved)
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
                lines.append(f"{source} · {version}" if isinstance(version, str) and version else source)
                lines.append(str(getattr(installation, attribute)))
            if snapshot.error:
                lines.append(snapshot.error)
            elif snapshot.status is ToolAvailabilityStatus.UNAVAILABLE:
                lines.append("No valid installation found.")
            details.setText("\n".join(lines))
            details.setVisible(bool(lines))
        self._update_check_button()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._restart_button.setEnabled(False)
        if self._application_updates is not None:
            self._application_updates.dispose()
        for subscription in self._subscriptions:
            subscription.cancel()
