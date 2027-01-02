"""The startup popup never leaves quit-on-last-window behavior changed."""

from unittest.mock import Mock

from PySide6.QtWidgets import QApplication, QDialog

from xenon.application.startup import onboarding


def test_setup_cancel_restores_quit_policy(qtbot, tmp_path, monkeypatch):
    popup = Mock()
    popup.exec.return_value = QDialog.DialogCode.Rejected
    monkeypatch.setattr(onboarding, "OnboardingDialog", Mock(return_value=popup))
    monkeypatch.setattr(onboarding, "apply_styles", Mock())
    before = QApplication.quitOnLastWindowClosed()
    assert onboarding.prompt_onboarding(tmp_path) is None
    assert QApplication.quitOnLastWindowClosed() == before
    popup.restore_appearance.assert_called_once_with()
    popup.deleteLater.assert_called_once_with()


def test_setup_accept_returns_consented_tools(qtbot, tmp_path, monkeypatch):
    popup = Mock(tools=("ffmpeg",))
    popup.exec.return_value = QDialog.DialogCode.Accepted
    monkeypatch.setattr(onboarding, "OnboardingDialog", Mock(return_value=popup))
    monkeypatch.setattr(onboarding, "apply_styles", Mock())
    before = QApplication.quitOnLastWindowClosed()
    assert onboarding.prompt_onboarding(tmp_path) == ("ffmpeg",)
    assert QApplication.quitOnLastWindowClosed() == before


def test_completed_setup_never_constructs_dialog(qtbot, tmp_path, monkeypatch):
    session = onboarding.OnboardingSession.load(tmp_path)
    session.skip()
    factory = Mock()
    monkeypatch.setattr(onboarding, "OnboardingDialog", factory)
    assert onboarding.prompt_onboarding(tmp_path) == ()
    factory.assert_not_called()
