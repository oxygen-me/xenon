"""Shared decision/progress popup behavior."""

from PySide6.QtWidgets import QDialog
from xenon.gui.components.action_popup import ActionPopup


def test_busy_popup_cannot_be_dismissed(qtbot):
    popup = ActionPopup()
    qtbot.addWidget(popup)
    popup.present("Test", "Proceed?", primary="Proceed", secondary="Close")
    popup.open()
    popup.begin_progress("Working")
    popup.reject()
    assert popup.isVisible()
    assert not popup.close()
    assert popup.isVisible()
    popup.set_progress("Verifying", 42)
    assert popup.progress_bar.value() == 42
    popup.finish()
    assert popup.result() == QDialog.DialogCode.Accepted
    assert not popup.isVisible()


def test_decline_is_rejected(qtbot):
    popup = ActionPopup()
    qtbot.addWidget(popup)
    popup.present("Test", "Proceed?", primary="Proceed", secondary="Later")
    popup.open()
    popup.secondary.click()
    assert popup.result() == QDialog.DialogCode.Rejected
    assert not popup.isVisible()
