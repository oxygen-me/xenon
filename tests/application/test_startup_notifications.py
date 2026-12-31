"""Startup popups never compete with association dialogs or duplicate work."""

from unittest.mock import Mock

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from xenon.application.startup import notifications
from xenon.features.updates.application.service import Release, StagedUpdate


class Updates(QWidget):
    startup_update_available = Signal(object)
    startup_update_ready = Signal(object)
    startup_download_progress = Signal(float)
    startup_download_failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.start_startup_check = Mock()
        self.can_start_update = Mock(return_value=True)
        self.start_startup_download = Mock(return_value=True)
        self.cancel_startup_download = Mock(return_value=True)
        self.can_install_update = Mock(return_value=True)
        self.request_verified_install = Mock()


class Shell(QWidget):
    def __init__(self):
        super().__init__()
        self.application_updates = Updates()
        self.application_updates.setParent(self)
        self.is_closing = False
        self.has_pending_external_launch = False


def make_notifications(qtbot):
    shell = Shell()
    qtbot.addWidget(shell)
    shell.show()
    coordinator = notifications.StartupNotifications(shell)
    coordinator.start()
    shell.application_updates.start_startup_check.assert_called_once_with()
    return shell, coordinator


def make_release():
    return Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)


def offer(shell, coordinator):
    release = make_release()
    shell.application_updates.startup_update_available.emit(release)
    coordinator._show_pending()
    return release


def test_popup_defers_until_association_and_modal_clear(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    release = make_release()
    shell.has_pending_external_launch = True
    shell.application_updates.startup_update_available.emit(release)
    coordinator._show_pending()
    assert coordinator._popup is None
    shell.has_pending_external_launch = False
    modal = QWidget(shell)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: modal)
    coordinator._show_pending()
    assert coordinator._popup is None
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    coordinator._show_pending()
    popup = coordinator._popup
    assert popup is not None
    coordinator._show_pending()
    assert coordinator._popup is popup
    popup.primary.click()
    shell.application_updates.start_startup_download.assert_called_once_with(release)
    assert popup.progress_bar.isVisible()
    shell.application_updates.startup_download_progress.emit(42.0)
    assert popup.progress_bar.value() == 42
    coordinator.stop()


def test_declined_update_remains_in_settings(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    offer(shell, coordinator)
    coordinator._popup.secondary.click()
    assert coordinator._popup is None
    shell.application_updates.start_startup_download.assert_not_called()
    coordinator.stop()


def test_unsupported_update_never_prompts(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    shell.application_updates.can_start_update.return_value = False
    offer(shell, coordinator)
    assert coordinator._popup is None
    coordinator.stop()


def test_download_and_install_use_same_popup(qtbot, tmp_path, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    release = offer(shell, coordinator)
    popup = coordinator._popup
    popup.primary.click()
    shell.application_updates.startup_download_progress.emit(90.0)
    assert popup.progress_bar.value() == 90
    assert "Verifying" in popup.progress_label.text()
    staged = StagedUpdate(release, tmp_path / "setup.exe")
    shell.application_updates.startup_update_ready.emit(staged)
    assert coordinator._popup is popup
    assert popup.progress_bar.value() == 100
    assert popup.primary.text() == "Install update"
    shell.application_updates.request_verified_install.assert_not_called()
    popup.primary.click()
    assert coordinator._popup is None
    shell.application_updates.request_verified_install.assert_called_once_with(staged)
    coordinator.stop()


def test_cancelled_download_never_installs(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    offer(shell, coordinator)
    popup = coordinator._popup
    popup.primary.click()
    popup.secondary.click()
    shell.application_updates.cancel_startup_download.assert_called_once_with()
    assert coordinator._popup is popup
    shell.application_updates.startup_download_failed.emit("Update download cancelled.")
    assert popup.primary.text() == "Close"
    assert not popup.progress_bar.isVisible()
    popup.primary.click()
    assert coordinator._popup is None
    shell.application_updates.request_verified_install.assert_not_called()
    coordinator.stop()


def test_shutdown_drops_pending_notification(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    shell.application_updates.startup_update_available.emit(make_release())
    shell.is_closing = True
    coordinator._show_pending()
    assert coordinator._popup is None
    assert not coordinator._timer.isActive()


def test_decline_install_keeps_verified_update(qtbot, tmp_path, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    release = offer(shell, coordinator)
    coordinator._popup.primary.click()
    staged = StagedUpdate(release, tmp_path / "setup.exe")
    shell.application_updates.startup_update_ready.emit(staged)
    coordinator._popup.secondary.click()
    assert coordinator._popup is None
    shell.application_updates.request_verified_install.assert_not_called()
    coordinator.stop()
