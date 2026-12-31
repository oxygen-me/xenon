"""Shared decision/progress popup behavior."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog
from xenon.gui.components.action_popup import ActionPopup
from xenon.gui.theme.tokens import Spacing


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

def test_heading_drag_is_independent_of_shell_and_busy_state(qtbot, monkeypatch):
    popup = ActionPopup()
    qtbot.addWidget(popup)
    moves = []

    def move():
        moves.append(True)
        return True

    monkeypatch.setattr(popup, "_start_window_move", move)
    popup.present("Migration", "Proceed?", primary="Migrate", secondary="Close")
    popup.open()
    qtbot.mouseClick(popup.heading, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(popup.heading, Qt.MouseButton.RightButton)
    qtbot.mouseClick(popup.message, Qt.MouseButton.LeftButton)
    assert moves == [True]
    popup.begin_progress("Working")
    qtbot.mouseClick(popup.heading, Qt.MouseButton.LeftButton)
    assert moves == [True, True]
    popup.finish()


def test_popup_fits_wrapped_message_and_hides_empty_actions(qtbot):
    popup = ActionPopup()
    qtbot.addWidget(popup)
    popup.present("Migration", "Proceed?", primary="Migrate", secondary="Close")
    popup.open()
    popup.layout().activate()
    short_height = popup.height()

    popup.present(
        "Migration",
        "Your saved settings, library, transfers and managed tools will be migrated. "
        "The original profile is retained as a recovery copy. " * 3,
        primary="Migrate",
        secondary="Close",
    )
    popup.layout().activate()
    assert popup.width() == 480
    assert popup.height() > short_height
    assert popup.message.height() >= popup.message.heightForWidth(popup.message.width())
    assert popup.message.y() - popup.heading.geometry().bottom() - 1 <= Spacing.MD + Spacing.XS

    popup.begin_progress("Copying and verifying profile data…")
    popup.layout().activate()
    assert popup.action_row.isHidden()
    assert popup.progress_bar.isVisible()
    assert popup.height() - popup.progress_bar.geometry().bottom() - 1 <= Spacing.LG + 2 * Spacing.XS
    popup.finish()


def test_popup_retains_cancel_and_confirmation_actions(qtbot):
    popup = ActionPopup()
    qtbot.addWidget(popup)
    cancelled = []
    popup.present("Update", "Download?", primary="Download", secondary="Later")
    popup.open()
    popup.begin_progress("Downloading…", cancel=lambda: cancelled.append(True))
    assert popup.action_row.isVisible()
    assert popup.secondary.isVisible()
    assert not popup.primary.isVisible()
    popup.secondary.click()
    assert cancelled == [True]

    popup.present("Update", "Install?", primary="Install", secondary="Later",
                  keep_progress=True)
    assert popup.progress_bar.isVisible()
    assert popup.action_row.isVisible()
    assert popup.primary.isVisible()
    assert popup.secondary.isVisible()
    popup.secondary.click()
    assert popup.result() == QDialog.DialogCode.Rejected
