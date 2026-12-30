"""Startup dialogs, including the optional authenticated update workflow."""

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from xenon.metadata import APPLICATION_NAME, VERSION
from xenon.gui.presentation.formatting import format_file_size


def show_startup_error(message: str) -> None:
    QMessageBox.critical(None, APPLICATION_NAME, message)


def show_startup_warning(message: str) -> None:
    QMessageBox.warning(None, APPLICATION_NAME, message)


class StartupNotifications(QObject):
    """Observe the existing Settings updater without owning another worker.

    Automatic checks are nonblocking and silent on failure/current versions.
    A prompt waits for pending association requests or another modal dialog.
    The download and verified installation each require explicit consent.
    """

    def __init__(self, shell):
        super().__init__(shell)
        self._shell = shell
        self._updates = shell.application_updates
        self._available = None
        self._stopped = False
        self._ready = None
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._show_pending)
        if self._updates is not None:
            self._updates.startup_update_available.connect(self._offer_update)
            self._updates.startup_update_ready.connect(self._offer_install)

    def start(self):
        if self._updates is not None and not self._stopped and not self._shell.is_closing:
            self._updates.start_startup_check()

    def _offer_update(self, release):
        if not self._stopped and not self._shell.is_closing and self._updates.can_start_update(release):
            self._available = release
            self._timer.start()

    def _offer_install(self, staged):
        if not self._stopped and not self._shell.is_closing and self._updates.can_install_update(staged):
            self._ready = staged
            self._timer.start()

    def _show_pending(self):
        if self._stopped or self._shell.is_closing:
            self.stop()
            return
        if (not self._shell.isVisible() or self._shell.isMinimized()
                or self._shell.has_pending_external_launch
                or QApplication.activeModalWidget() is not None):
            return
        # Stop before opening a modal dialog; its nested event loop must not
        # re-enter this handler. Revalidate state after the user's decision.
        self._timer.stop()
        if self._ready is not None:
            staged, self._ready = self._ready, None
            self._updates.confirm_install(staged, self._shell)
        elif self._available is not None:
            release, self._available = self._available, None
            if not self._updates.can_start_update(release):
                return
            answer = QMessageBox.question(
                self._shell, "Xenon update available",
                f"Xenon {release.version} is available (installed: {VERSION}).\n\n"
                f"Download and verify the update ({format_file_size(release.size)}) now? "
                "You can also update later in Settings.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes and not self._stopped and not self._shell.is_closing:
                if self._updates.can_start_update(release):
                    self._shell.show_application_updates()
                    self._updates.start_startup_download(release)

    def stop(self):
        self._stopped = True
        self._timer.stop()
        self._available = self._ready = None
