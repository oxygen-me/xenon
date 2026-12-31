"""Prompt before opening the primary profile, holding the startup locks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from xenon.application.profile_migration import migrate_profile
from xenon.gui.components.action_popup import ActionPopup
from xenon.shared.errors import ConfigurationError


def prompt_profile_migration(legacy: Path, canonical: Path) -> bool:
    """Consent, then run the existing transaction while Qt stays responsive.

    Called under the startup guard and legacy profile lock. Only the
    filesystem transaction runs on a worker. The caller retains both locks
    until the worker has stopped and the popup has returned.
    """
    popup = ActionPopup()
    timer = QTimer(popup)
    timer.setInterval(50)
    progress_lock = Lock()
    latest = None
    future = None
    start_error = None

    def report(percent, message):
        nonlocal latest
        # Coalesce progress updates without touching any Qt widget off-thread.
        with progress_lock:
            latest = (percent, message)

    def poll():
        nonlocal latest
        with progress_lock:
            update, latest = latest, None
        try:
            if update is not None:
                popup.set_progress(update[1], update[0])
        finally:
            if future is not None and future.done():
                timer.stop()
                popup.finish()

    # This connection is what advances the popup and dismisses it after
    # the worker completes (including a failed transaction).
    timer.timeout.connect(poll)

    def begin():
        nonlocal future, start_error
        try:
            popup.begin_progress("Preparing profile migration…")
            future = executor.submit(migrate_profile, legacy, canonical, progress=report)
            timer.start()
        except Exception as error:
            # Exceptions raised by a Qt signal handler do not propagate out
            # of QDialog.exec(). Close the popup and surface the failure below
            # rather than leaving an indeterminate progress bar forever.
            start_error = error
            popup.finish()

    popup.present(
        "Profile migration required",
        "Xenon needs to migrate your saved settings, library, transfers and managed "
        "tools to its new data directory before it can start. The original profile "
        "will be retained as a recovery copy. Your media files will not be moved.",
        primary="Migrate profile", secondary="Close Xenon", on_primary=begin,
    )
    # This may be the only window before the application's normal event loop.
    # Its dismissal must not request QApplication.quit on a successful migration.
    quit_on_close = QApplication.quitOnLastWindowClosed()
    QApplication.setQuitOnLastWindowClosed(False)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="xenon-profile") as executor:
            popup.exec()
            timer.stop()
            if start_error is not None:
                raise ConfigurationError(f"Unable to start profile migration: {start_error}") from start_error
            if future is None:
                return False
            # Keep the profile locks even if system shutdown ends the dialog's
            # event loop; never release them while the migration worker runs.
            try:
                if not future.result():
                    raise ConfigurationError("The legacy profile changed before migration could complete.")
                return True
            except ConfigurationError:
                raise
            except Exception as error:
                raise ConfigurationError(f"Profile migration failed: {error}") from error
    finally:
        QApplication.setQuitOnLastWindowClosed(quit_on_close)
        popup.deleteLater()
