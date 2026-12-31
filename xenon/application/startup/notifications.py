"""Startup notices and the shared application update popup workflow."""

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication

from xenon.metadata import VERSION
from xenon.gui.components.action_popup import ActionPopup
from xenon.gui.presentation.formatting import format_file_size


def _show_notice(title, message):
    popup = ActionPopup()
    popup.present(title, message, primary="Close")
    quit_on_close = QApplication.quitOnLastWindowClosed()
    QApplication.setQuitOnLastWindowClosed(False)
    try:
        popup.exec()
    finally:
        QApplication.setQuitOnLastWindowClosed(quit_on_close)
        popup.deleteLater()


def show_startup_error(message: str) -> None:
    _show_notice("Xenon could not start", message)


def show_startup_warning(message: str) -> None:
    _show_notice("Xenon startup notice", message)


class StartupNotifications(QObject):
    """Present the existing Settings updater in a reusable modal popup.

    Automatic checks remain nonblocking and silent on failure/current
    versions. The popup owns no update worker, and cannot authorize an
    installation until the existing authenticated download succeeds.
    """

    def __init__(self, shell):
        super().__init__(shell)
        self._shell = shell
        self._updates = shell.application_updates
        self._available = None
        self._ready = None
        self._popup = None
        self._stopped = False
        self._downloading = False
        self._cancelling = False
        self._timer = QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._show_pending)
        if self._updates is not None:
            self._updates.startup_update_available.connect(self._offer_update)
            self._updates.startup_update_ready.connect(self._offer_install)
            self._updates.startup_download_progress.connect(self._update_progress)
            self._updates.startup_download_failed.connect(self._download_failed)

    def start(self):
        if self._updates is not None and not self._stopped and not self._shell.is_closing:
            self._updates.start_startup_check()

    def _active(self):
        return not self._stopped and not self._shell.is_closing

    def _offer_update(self, release):
        if self._active() and self._updates.can_start_update(release):
            self._available = release
            self._timer.start()

    def _offer_install(self, staged):
        if not self._active():
            return
        if self._downloading and self._popup is not None:
            if self._cancelling:
                self._download_failed("The download finished before cancellation. "
                                      "You can install the verified update later in Settings.")
                return
            if not self._updates.can_install_update(staged):
                self._download_failed("The installer is no longer available for in-app installation.")
                return
            self._downloading = False
            self._present_install(staged)
        elif self._updates.can_install_update(staged):
            self._ready = staged
            self._timer.start()

    def _show_pending(self):
        if not self._active():
            self.stop()
            return
        if (self._popup is not None or not self._shell.isVisible()
                or self._shell.isMinimized() or self._shell.has_pending_external_launch
                or QApplication.activeModalWidget() is not None):
            return
        self._timer.stop()
        if self._ready is not None:
            staged, self._ready = self._ready, None
            if self._updates.can_install_update(staged):
                self._new_popup()
                self._present_install(staged)
                self._popup.open()
        elif self._available is not None:
            release, self._available = self._available, None
            if not self._updates.can_start_update(release):
                return
            self._new_popup()
            self._popup.present(
                "Xenon update available",
                f"Xenon {release.version} is available (installed: {VERSION}). "
                f"Download and verify the update ({format_file_size(release.size)}) now? "
                "You can also update later in Settings.",
                primary="Download update", secondary="Later",
                on_primary=lambda: self._begin_download(release),
            )
            self._popup.open()

    def _new_popup(self):
        self._popup = ActionPopup(self._shell)
        self._popup.finished.connect(self._popup_finished)

    def _popup_finished(self, _result):
        popup, self._popup = self._popup, None
        self._downloading = self._cancelling = False
        if popup is not None:
            popup.deleteLater()
        if self._active() and (self._available is not None or self._ready is not None):
            self._timer.start()

    def _begin_download(self, release):
        if not self._active() or self._popup is None:
            return
        if not self._updates.can_start_update(release):
            self._popup.finish()
            return
        self._downloading = True
        self._popup.begin_progress("Downloading and verifying installer…",
                                   cancel=self._cancel_download, cancel_label="Cancel download")
        if not self._updates.start_startup_download(release):
            self._download_failed("The update download could not be started. Try again in Settings.")

    def _cancel_download(self):
        if self._downloading and not self._cancelling and self._popup is not None:
            self._cancelling = True
            self._popup.cancelling()
            self._updates.cancel_startup_download()

    def _update_progress(self, percent):
        if self._active() and self._downloading and not self._cancelling and self._popup is not None:
            message = "Verifying installer…" if percent >= 90 else "Downloading update…"
            self._popup.set_progress(message, percent)

    def _download_failed(self, message):
        if self._downloading and self._popup is not None:
            self._downloading = self._cancelling = False
            self._popup.present("Update not installed", message, primary="Close")

    def _present_install(self, staged):
        self._popup.set_progress("Download verified.", 100)
        self._popup.present(
            "Update ready to install",
            f"Xenon {staged.release.version} has been verified. Install now? "
            "Xenon will close its active tasks and open the verified Windows installer. "
            "Windows may request administrator approval.",
            primary="Install update", secondary="Later", keep_progress=True,
            on_primary=lambda: self._install(staged),
        )

    def _install(self, staged):
        if self._active() and self._popup is not None:
            self._popup.finish()
            self._updates.request_verified_install(staged)

    def stop(self):
        self._stopped = True
        self._timer.stop()
        self._available = self._ready = None
        if self._popup is not None:
            self._popup.finish()
