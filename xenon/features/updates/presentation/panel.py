"""Settings controls for explicit application updates."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from xenon.shared.events.types import TaskFinished
from xenon.metadata import RELEASE_URL, VERSION
from xenon.features.updates.application.service import (
    Release, StagedUpdate, check_for_update, download_update, install_supported,
    signing_configured,
)


class ApplicationUpdatePanel(QWidget):
    def __init__(self, event_bus, task_manager, root, request_install, parent=None):
        super().__init__(parent)
        self._tasks = task_manager
        self._root = root
        self._request_install = request_install
        self._task_id = None
        self._action = None
        self._release = None
        self._staged = None
        self._disposed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Application updates")
        heading.setProperty("textRole", "subheading")
        layout.addWidget(heading)
        self._status = QLabel(f"Installed version: {VERSION}")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        if not signing_configured():
            note = QLabel("Release authentication is not configured. Use the release page to update manually.")
            note.setWordWrap(True)
            layout.addWidget(note)
        elif not install_supported():
            note = QLabel("In-app installation is available in the packaged Windows application.")
            note.setWordWrap(True)
            layout.addWidget(note)

        actions = QHBoxLayout()
        self._check = QPushButton("check for updates")
        self._download = QPushButton("download update")
        self._install = QPushButton("install update")
        self._releases = QPushButton("release page")
        for button, callback in (
            (self._check, self._start_check), (self._download, self._start_download),
            (self._install, self._install_update), (self._releases, self._open_releases),
        ):
            actions.addWidget(button)
            button.clicked.connect(callback)
        actions.addStretch()
        layout.addLayout(actions)
        self._subscription = event_bus.subscribe(TaskFinished, self._finished)
        self._refresh()

    def _refresh(self):
        idle = self._task_id is None and not self._disposed
        self._check.setEnabled(idle and self._staged is None)
        self._download.setEnabled(idle and install_supported() and self._release is not None and self._staged is None)
        self._install.setEnabled(idle and install_supported() and self._staged is not None)

    def _start_check(self):
        if self._disposed or not self.isEnabled() or self._task_id is not None or self._staged is not None:
            return
        self._release = None
        task = self._tasks.submit("Check for Xenon updates", check_for_update)
        self._task_id = task.id
        self._action = "check"
        self._status.setText("Checking for updates...")
        self._refresh()

    def _start_download(self):
        if (self._disposed or not self.isEnabled() or self._task_id is not None
                or self._release is None or self._staged is not None or not install_supported()):
            return
        task = self._tasks.submit("Download Xenon update", download_update, self._root, self._release)
        self._task_id = task.id
        self._action = "download"
        self._status.setText("Downloading and verifying installer. See tasks for progress or cancellation.")
        self._refresh()

    def _finished(self, event):
        if self._disposed or event.task_id != self._task_id:
            return
        task = self._tasks.get(event.task_id)
        action = self._action
        self._task_id = None
        self._action = None
        if event.status != "COMPLETED":
            self._status.setText(event.error or event.status)
        elif task is None:
            self._status.setText("Update task result is unavailable.")
        elif action == "check":
            if isinstance(task.result, Release):
                self._release = task.result
                self._status.setText(f"Installed: {VERSION} — available: {self._release.version}")
            elif task.result is None:
                self._status.setText(f"Installed: {VERSION} — no newer stable release.")
            else:
                self._status.setText("Invalid update check result.")
        elif action == "download" and isinstance(task.result, StagedUpdate):
            self._staged = task.result
            self._status.setText(f"Version {self._staged.release.version} verified and ready to install.")
        else:
            self._status.setText("Invalid update download result.")
        self._refresh()

    def _install_update(self):
        if (self._disposed or not self.isEnabled() or self._task_id is not None
                or self._staged is None or not install_supported()):
            return
        if QMessageBox.question(
            self, "Install Xenon update",
            "Close Xenon and its active tasks, then open the verified Windows installer? "
            "Windows may request administrator approval. Launch Xenon from the installer "
            "or Start menu after installation.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        if not self._disposed and self.isEnabled() and self._task_id is None:
            self._request_install(self._staged)

    def _open_releases(self):
        if not self._disposed:
            if not QDesktopServices.openUrl(QUrl(RELEASE_URL)):
                self._status.setText("Could not open the release page.")

    def dispose(self):
        self._disposed = True
        self._subscription.cancel()
