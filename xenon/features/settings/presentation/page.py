"""Dependency settings workspace."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QMessageBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QProgressBar, QScrollArea, QVBoxLayout, QWidget,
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
from xenon.features.updates.presentation.panel import ApplicationUpdatePanel


class SettingsPage(QWidget):
    theme_changed = Signal(object)

    def __init__(self, service, event_bus, ffmpeg, ytdlp, parent=None, *, task_manager=None, tools_root=None, dependency_recovery=(), update_root=None, request_update_install=None, appearance_service=None):
        super().__init__(parent)
        self._service = service
        self._appearance_service = appearance_service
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
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(*([Spacing.XL] * 4))
        layout.setSpacing(Spacing.MD)
        heading = QLabel('settings')
        heading.setProperty('textRole', 'title')
        layout.addWidget(heading)
        if appearance_service is not None:
            self._build_appearance(layout)
        layout.addWidget(self._label('Dependency path changes take effect after restarting. Empty paths use automatic discovery.'))
        self._ffmpeg_path, self._ffmpeg_status = self._section(layout, 'FFmpeg / FFprobe', self._browse_ffmpeg)
        self._ytdlp_path, self._ytdlp_status = self._section(layout, 'yt-dlp', self._browse_ytdlp)
        if task_manager is not None and tools_root is not None:
            for tool in ('ffmpeg', 'yt-dlp'):
                status = self._label('')
                layout.addWidget(status)
                row = QHBoxLayout()
                button = QPushButton('install managed ' + tool)
                button.clicked.connect(lambda checked=False, tool=tool: self._install(tool))
                update = QPushButton('update / repair ' + tool)
                update.clicked.connect(lambda checked=False, tool=tool: self._install(tool, replacement=True))
                row.addWidget(button)
                row.addWidget(update)
                layout.addLayout(row)
                self._install_buttons.extend((button, update))
                self._managed_controls[tool] = (status, button, update)
        self._install_detail_label = self._label('')
        self._install_progress_bar = QProgressBar()
        self._install_progress_bar.setFormat('%p% overall')
        self._cancel_install_button = QPushButton('cancel installation')
        self._cancel_install_button.clicked.connect(self._cancel_install)
        for widget in (self._install_detail_label, self._install_progress_bar,
                       self._cancel_install_button):
            widget.hide()
            layout.addWidget(widget)
        if dependency_recovery:
            layout.addWidget(self._label('\n'.join(dependency_recovery)))
        self._recover_button = QPushButton('back up invalid settings and reset')
        self._recover_button.clicked.connect(self._recover_settings)
        layout.addWidget(self._recover_button)
        self._active = self._label('')
        self._notice = self._label('')
        self._feedback = self._label('')
        layout.addWidget(self._active)
        layout.addWidget(self._notice)
        layout.addWidget(self._feedback)
        actions = QHBoxLayout()
        self._save_button = QPushButton('save')
        self._revert_button = QPushButton('revert edits')
        self._defaults_button = QPushButton('restore defaults')
        for button, callback in ((self._save_button, self.save), (self._revert_button, self.revert), (self._defaults_button, self.restore_defaults)):
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        if update_root is not None and request_update_install is not None and task_manager is not None:
            self._application_updates = ApplicationUpdatePanel(
                event_bus, task_manager, update_root, request_update_install, content,
            )
            layout.addWidget(self._application_updates)
        layout.addStretch()
        scroll = QScrollArea(self)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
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

    def _build_appearance(self, layout):
        heading = QLabel("Appearance")
        heading.setProperty("textRole", "subheading")
        layout.addWidget(heading)
        row = QHBoxLayout()
        row.addWidget(QLabel("Theme"))
        self._theme_combo = QComboBox()
        self._theme_combo.setAccessibleName("Theme")
        for theme, label in ((Theme.LIGHT, "Light"), (Theme.DARK, "Dark")):
            self._theme_combo.addItem(label, theme.value)
        self._theme_combo.setCurrentIndex(
            self._theme_combo.findData(self._appearance_service.theme.value)
        )
        row.addWidget(self._theme_combo)
        row.addStretch()
        layout.addLayout(row)
        self._theme_feedback = self._label(self._appearance_service.startup_error or "")
        self._theme_feedback.setProperty("textRole", "error")
        self._theme_feedback.setVisible(bool(self._appearance_service.startup_error))
        layout.addWidget(self._theme_feedback)
        self._theme_combo.currentIndexChanged.connect(self._change_theme)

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
            self._theme_feedback.setText(str(error))
            self._theme_feedback.show()
            return
        self._theme_feedback.clear()
        self._theme_feedback.hide()
        self.theme_changed.emit(theme)

    def _refresh_managed(self):
        self._pending_replacement = False
        for tool, (label, install_button, update_button) in self._managed_controls.items():
            installed, queued, status = managed_status(self._tools_root, tool)
            self._pending_replacement |= queued and 'pending' in status
            label.setText(f'Managed {tool}: {status}')
            idle = self._install_id is None and not queued
            install_button.setEnabled(idle and not installed)
            update_button.setEnabled(idle and installed)

    def _install(self, tool, *, replacement=False):
        if self._disposed or not self.isEnabled() or self._install_id is not None:
            return
        if tool not in self._managed_controls:
            return
        installed, queued, _ = managed_status(self._tools_root, tool)
        if queued or installed != replacement:
            self._refresh_managed()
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
        task = self._task_manager.submit(
            action + ' ' + tool, stage_update if replacement else install,
            self._tools_root, tool,
        )
        self._replacement = replacement
        self._install_id = task.id
        self._refresh_managed()
        self._feedback.clear()
        self._install_detail_label.setText(f'{action} {tool}: starting...')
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
            self._install_detail_label.setText(event.detail)

    def _install_progress_changed(self, event):
        if self._matches_install(event):
            self._install_progress_bar.setRange(0, 100)
            self._install_progress_bar.setValue(int(event.progress))

    def _install_state_changed(self, event):
        if self._matches_install(event) and event.current_status == 'CANCELLING':
            self._cancel_install_button.setEnabled(False)
            self._install_detail_label.setText('Cancelling installation...')

    def _cancel_install(self):
        if (self._disposed or self._install_id is None
                or not self._cancel_install_button.isEnabled()):
            return
        self._cancel_install_button.setEnabled(False)
        self._install_detail_label.setText('Cancelling installation...')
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
            self._feedback.setText(
                'Replacement verified and staged. Restart to activate it.'
                if self._replacement else 'Installation complete. Restart to use it.'
            )
        elif event.status == 'CANCELLED':
            self._feedback.setText('Installation cancelled.')
        else:
            self._feedback.setText(event.error or event.status)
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
            self._feedback.setText(str(error))
            return
        self._populate(self._service.saved)
        self._feedback.setText(f'Settings recovered. Original saved to {backup}')
        self._update_notice()

    @staticmethod
    def _label(text):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def _section(self, layout, title, browse):
        heading = QLabel(title)
        heading.setProperty('textRole', 'subheading')
        layout.addWidget(heading)
        status = self._label('')
        layout.addWidget(status)
        row = QHBoxLayout()
        field = QLineEdit()
        field.setAccessibleName(title + ' saved path')
        field.setPlaceholderText('automatic discovery')
        button = QPushButton('browse')
        button.clicked.connect(browse)
        row.addWidget(field, 1)
        row.addWidget(button)
        layout.addLayout(row)
        return field, status

    def _browse_ffmpeg(self):
        path = QFileDialog.getExistingDirectory(self, 'select FFmpeg directory', self._ffmpeg_path.text())
        if path:
            self._ffmpeg_path.setText(path)

    def _browse_ytdlp(self):
        path, _ = QFileDialog.getOpenFileName(self, 'select yt-dlp executable', self._ytdlp_path.text(), 'Executables (*.exe)')
        if path:
            self._ytdlp_path.setText(path)

    def _populate(self, settings):
        self._ffmpeg_path.setText(str(settings.ffmpeg_directory or ''))
        self._ytdlp_path.setText(str(settings.ytdlp_path or ''))

    def revert(self):
        self._populate(self._service.saved)
        self._feedback.clear()
        self._update_notice()

    def restore_defaults(self):
        self._populate(ApplicationSettings())
        self._feedback.setText('Defaults selected. Save to persist changes.')

    def save(self):
        if self._disposed or not self.isEnabled():
            return
        ffmpeg = self._ffmpeg_path.text()
        ytdlp = self._ytdlp_path.text()
        try:
            self._service.save(ApplicationSettings(Path(ffmpeg) if ffmpeg else None, Path(ytdlp) if ytdlp else None))
        except XenonError as error:
            self._feedback.setText(str(error))
            return
        self._populate(self._service.saved)
        self._feedback.setText('Settings saved.')
        self._update_notice()

    def _update_notice(self):
        active = self._service.active
        saved = self._service.saved
        self._active.setText(f'Active overrides: FFmpeg: {active.ffmpeg_directory or "automatic"}; yt-dlp: {active.ytdlp_path or "automatic"}\nSaved overrides: FFmpeg: {saved.ffmpeg_directory or "automatic"}; yt-dlp: {saved.ytdlp_path or "automatic"}')
        self._recover_button.setVisible(bool(self._service.startup_error))
        if self._service.startup_error:
            self._notice.setText('Configuration error: ' + self._service.startup_error + '. Defaults are active; the existing file is protected.')
        else:
            self._notice.setText('Restart required.' if self._service.restart_required or self._installed or self._pending_replacement else 'No restart required.')

    def _availability_changed(self, event=None):
        if self._disposed:
            return
        for service, label, attribute in ((self._ffmpeg, self._ffmpeg_status, 'directory'), (self._ytdlp, self._ytdlp_status, 'executable_path')):
            snapshot = service.availability
            text = snapshot.status.name.lower()
            if snapshot.installation is not None:
                installation = snapshot.installation
                text += f' — {installation.source}: {getattr(installation, attribute)}'
                version = getattr(installation, 'version', None)
                if isinstance(version, str) and version:
                    text += f' ({version})'
            if snapshot.error:
                text += ': ' + snapshot.error
            label.setText(text)

    def dispose(self):
        self._disposed = True
        if self._application_updates is not None:
            self._application_updates.dispose()
        for subscription in self._subscriptions:
            subscription.cancel()
