"""Startup prompts never compete with association dialogs or duplicate work."""

from unittest.mock import Mock

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QMessageBox

from xenon.application.startup import notifications
from xenon.features.updates.application.service import Release, StagedUpdate


class Updates(QWidget):
    startup_update_available = Signal(object)
    startup_update_ready = Signal(object)

    def __init__(self):
        super().__init__()
        self.start_startup_check = Mock()
        self.can_start_update = Mock(return_value=True)
        self.start_startup_download = Mock()
        self.can_install_update = Mock(return_value=True)
        self.confirm_install = Mock()


class Shell(QWidget):
    def __init__(self):
        super().__init__()
        self.application_updates = Updates()
        self.application_updates.setParent(self)
        self.is_closing = False
        self.has_pending_external_launch = False
        self.show_application_updates = Mock()


def make_notifications(qtbot):
    shell = Shell()
    qtbot.addWidget(shell)
    shell.show()
    coordinator = notifications.StartupNotifications(shell)
    coordinator.start()
    shell.application_updates.start_startup_check.assert_called_once_with()
    return shell, coordinator


def test_update_prompt_defers_until_association_and_modal_clear(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    question = Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(notifications.QMessageBox, "question", question)
    release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
    shell.has_pending_external_launch = True
    shell.application_updates.startup_update_available.emit(release)
    coordinator._show_pending()
    question.assert_not_called()
    shell.has_pending_external_launch = False
    modal = QWidget(shell)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: modal)
    coordinator._show_pending()
    question.assert_not_called()
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    coordinator._show_pending()
    question.assert_called_once()
    shell.show_application_updates.assert_called_once_with()
    shell.application_updates.start_startup_download.assert_called_once_with(release)
    coordinator._show_pending()
    question.assert_called_once()
    coordinator.stop()


def test_declined_update_remains_in_settings(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    question = Mock(return_value=QMessageBox.StandardButton.No)
    monkeypatch.setattr(notifications.QMessageBox, "question", question)
    release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
    shell.application_updates.startup_update_available.emit(release)
    coordinator._show_pending()
    assert question.call_count == 1
    shell.application_updates.start_startup_download.assert_not_called()
    shell.show_application_updates.assert_not_called()
    coordinator.stop()


def test_unsupported_update_never_prompts(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    question = Mock()
    monkeypatch.setattr(notifications.QMessageBox, "question", question)
    shell.application_updates.can_start_update.return_value = False
    shell.application_updates.startup_update_available.emit(
        Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
    )
    coordinator._show_pending()
    question.assert_not_called()
    coordinator.stop()


def test_verified_download_uses_existing_install_confirmation(qtbot, tmp_path, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    monkeypatch.setattr(notifications.QApplication, "activeModalWidget", lambda: None)
    staged = StagedUpdate(Release("99.1.2", "setup.exe", "url", 2048, "a" * 64), tmp_path / "setup.exe")
    shell.application_updates.startup_update_ready.emit(staged)
    coordinator._show_pending()
    shell.application_updates.confirm_install.assert_called_once_with(staged, shell)
    coordinator.stop()


def test_shutdown_drops_pending_notification(qtbot, monkeypatch):
    shell, coordinator = make_notifications(qtbot)
    question = Mock()
    monkeypatch.setattr(notifications.QMessageBox, "question", question)
    release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
    shell.application_updates.startup_update_available.emit(release)
    shell.is_closing = True
    coordinator._show_pending()
    question.assert_not_called()
    assert not coordinator._timer.isActive()
