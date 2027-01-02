"""Open one-time setup before preference-dependent services start."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import QApplication, QDialog

from xenon.application.startup.onboarding_session import OnboardingSession
from xenon.features.settings.presentation.onboarding import OnboardingDialog
from xenon.gui.theme.stylesheet import apply_styles


def prompt_onboarding(root: Path, *, before_prompt: Callable[[], None] | None = None) -> tuple[str, ...] | None:
    session = OnboardingSession.load(root)
    if session is None:
        return ()
    if before_prompt is not None:
        before_prompt()
    appearance = session.initial.appearance
    apply_styles(QApplication.instance(), appearance.theme, appearance.accent)
    dialog = OnboardingDialog(session)
    quit_on_close = QApplication.quitOnLastWindowClosed()
    QApplication.setQuitOnLastWindowClosed(False)
    try:
        return dialog.tools if dialog.exec() == QDialog.DialogCode.Accepted else None
    finally:
        QApplication.setQuitOnLastWindowClosed(quit_on_close)
        dialog.restore_appearance()
        dialog.deleteLater()
