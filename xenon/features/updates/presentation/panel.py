"""Settings controls for explicit application updates."""

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QPushButton

from xenon.shared.events.types import TaskFinished, TaskProgressChanged, TaskStateChanged
from xenon.metadata import RELEASE_URL, VERSION
from xenon.features.updates.application.service import (
    Release, StagedUpdate, check_for_update, download_update, install_supported,
    signing_configured,
)
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.action_popup import ask_action
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.presentation.formatting import format_file_size


class ApplicationUpdatePanel(WorkspaceSection):
    startup_update_available = Signal(object)
    startup_update_ready = Signal(object)
    startup_download_progress = Signal(float)
    startup_download_failed = Signal(str)

    def __init__(self, event_bus, task_manager, root, request_install, parent=None):
        super().__init__("Application updates", parent, framed=True)
        self._tasks = task_manager
        self._root = root
        self._request_install = request_install
        self._task_id = None
        self._action = None
        self._release = None
        self._staged = None
        self._disposed = False
        self._startup_checked = False
        self._startup_task_id = None

        self._installed_version = workspace_label(f"Installed version: {VERSION}", "secondary")
        self.body.addWidget(self._installed_version)
        self._capability_notice = FeedbackLabel()
        self._capability_notice.setWordWrap(True)
        self.body.addWidget(self._capability_notice)
        self._status = FeedbackLabel()
        self._status.setWordWrap(True)
        self._status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._status.hide()
        self.body.addWidget(self._status)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Application update progress")
        self._progress.hide()
        self.body.addWidget(self._progress)

        actions = QHBoxLayout()
        self._check = QPushButton("Check for updates")
        self._download = QPushButton("Download update")
        self._download.setProperty("primaryAction", True)
        self._install = QPushButton("Install update")
        self._install.setProperty("primaryAction", True)
        self._releases = QPushButton("Release page")
        for button, callback in (
            (self._check, self._start_check), (self._download, self._start_download),
            (self._install, self._install_update), (self._releases, self._open_releases),
        ):
            actions.addWidget(button)
            button.clicked.connect(callback)
        actions.addStretch()
        self.body.addLayout(actions)
        self._subscriptions = (
            event_bus.subscribe(TaskFinished, self._finished),
            event_bus.subscribe(TaskProgressChanged, self._progress_changed),
            event_bus.subscribe(TaskStateChanged, self._state_changed),
        )
        self._refresh()

    def _set_status(self, message, tone=FeedbackTone.NEUTRAL):
        self._status.set_feedback(message, tone)
        self._status.setVisible(bool(message))

    def _refresh(self):
        idle = self._task_id is None and not self._disposed
        supported = install_supported()
        can_download = supported and self._release is not None and self._staged is None
        can_install = supported and self._staged is not None
        self._check.setEnabled(idle and self._staged is None)
        self._download.setEnabled(idle and can_download)
        self._install.setEnabled(idle and can_install)
        self._check.setVisible(self._staged is None)
        self._download.setVisible(can_download)
        self._install.setVisible(can_install)
        self._releases.setEnabled(not self._disposed)

        primary = not can_download and not can_install
        if self._check.property("primaryAction") != primary:
            self._check.setProperty("primaryAction", primary)
            style = self._check.style()
            style.unpolish(self._check)
            style.polish(self._check)
        if supported:
            notice = ""
            tone = FeedbackTone.NEUTRAL
        elif not signing_configured():
            notice = "Release authentication is not configured. In-app installation is unavailable; use the official release page."
            tone = FeedbackTone.WARNING
        else:
            notice = "In-app installation is available in the packaged Windows application."
            tone = FeedbackTone.NEUTRAL
        self._capability_notice.set_feedback(notice, tone)
        self._capability_notice.setVisible(bool(notice))

    def _begin_progress(self, message):
        self._set_status(message, FeedbackTone.INFO)
        self._progress.setRange(0, 0)
        self._progress.show()
        self._refresh()

    def _start_check(self):
        if self._disposed or not self.isEnabled() or self._task_id is not None or self._staged is not None:
            return
        self._release = None
        task = self._tasks.submit("Check for Xenon updates", check_for_update)
        self._task_id = task.id
        self._action = "check"
        self._begin_progress("Checking for updates…")

    def start_startup_check(self):
        """Share the manual check state; never submit a second check."""
        if self._startup_checked:
            return
        self._startup_checked = True
        if self._task_id is not None or self._release is not None:
            return
        self._start_check()
        self._startup_task_id = self._task_id

    def can_start_update(self, release):
        return (
            not self._disposed and self.isEnabled() and self._task_id is None
            and self._release is release and self._staged is None
            and install_supported()
        )

    def start_startup_download(self, release):
        if not self.can_start_update(release):
            return False
        self._start_download()
        self._startup_task_id = self._task_id
        return self._task_id is not None

    def cancel_startup_download(self):
        if (self._disposed or self._task_id is None or self._action != "download"
                or self._startup_task_id != self._task_id):
            return False
        self._tasks.request_cancellation(self._task_id)
        return True

    def can_install_update(self, staged):
        return (
            not self._disposed and self.isEnabled() and self._task_id is None
            and self._staged is staged and staged is not None and install_supported()
        )

    def _start_download(self):
        if (self._disposed or not self.isEnabled() or self._task_id is not None
                or self._release is None or self._staged is not None or not install_supported()):
            return
        task = self._tasks.submit("Download Xenon update", download_update, self._root, self._release)
        self._task_id = task.id
        self._action = "download"
        self._begin_progress("Downloading and verifying installer. See Tasks to cancel.")

    def _progress_changed(self, event):
        if not self._disposed and self._task_id is not None and event.task_id == self._task_id:
            self._progress.setRange(0, 100)
            self._progress.setValue(int(event.progress))
            if self._action == "download" and self._startup_task_id == event.task_id:
                self.startup_download_progress.emit(event.progress)

    def _state_changed(self, event):
        if (not self._disposed and self._task_id is not None and event.task_id == self._task_id
                and event.current_status == "CANCELLING"):
            action = "check" if self._action == "check" else "download"
            self._set_status(f"Cancelling update {action}…", FeedbackTone.INFO)

    def _finished(self, event):
        if self._disposed or self._task_id is None or event.task_id != self._task_id:
            return
        task = self._tasks.get(event.task_id)
        action = self._action
        startup = self._startup_task_id == event.task_id
        self._startup_task_id = None
        self._task_id = None
        self._action = None
        self._progress.hide()
        if event.status == "CANCELLED":
            self._set_status("Update check cancelled." if action == "check" else "Update download cancelled.")
        elif event.status != "COMPLETED":
            self._set_status(event.error or "Update operation failed.", FeedbackTone.ERROR)
        elif task is None:
            self._set_status("Update task result is unavailable.", FeedbackTone.ERROR)
        elif action == "check":
            if isinstance(task.result, Release):
                self._release = task.result
                self._set_status(
                    f"Update available: {self._release.version} · {format_file_size(self._release.size)}",
                    FeedbackTone.INFO,
                )
            elif task.result is None:
                self._set_status("No newer stable release found.", FeedbackTone.SUCCESS)
            else:
                self._set_status("Invalid update check result.", FeedbackTone.ERROR)
        elif action == "download" and isinstance(task.result, StagedUpdate):
            self._staged = task.result
            self._set_status(
                f"Version {self._staged.release.version} verified and ready to install.",
                FeedbackTone.SUCCESS,
            )
        else:
            self._set_status("Invalid update download result.", FeedbackTone.ERROR)
        self._refresh()
        if startup and event.status == "COMPLETED" and task is not None:
            if action == "check" and isinstance(task.result, Release):
                self.startup_update_available.emit(task.result)
            elif action == "download" and isinstance(task.result, StagedUpdate):
                self.startup_update_ready.emit(task.result)
                return
        if startup and action == "download":
            self.startup_download_failed.emit(self._status.message)

    def _install_update(self):
        self.confirm_install(self._staged, self)

    def confirm_install(self, staged, parent):
        if not self.can_install_update(staged):
            return
        if not ask_action(
            parent, "Install Xenon update",
            "Close Xenon and its active tasks, then open the verified Windows installer? "
            "Windows may request administrator approval. Launch Xenon from the installer "
            "or Start menu after installation.",
            primary="Install update", secondary="Later",
        ):
            return
        self.request_verified_install(staged)

    def request_verified_install(self, staged):
        """Use the normal shutdown/installer path after explicit consent."""
        if self.can_install_update(staged):
            self._request_install(staged)
            return True
        return False

    def _open_releases(self):
        if not self._disposed:
            if not QDesktopServices.openUrl(QUrl(RELEASE_URL)):
                self._set_status("Could not open the release page.", FeedbackTone.ERROR)

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        for subscription in self._subscriptions:
            subscription.cancel()
        self._progress.hide()
        self._refresh()
