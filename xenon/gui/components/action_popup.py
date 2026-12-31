"""Reusable themed modal action and progress popup.

The component owns presentation and dismissal rules only. Callers own
decisions, background work, cancellation and error handling.
"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.theme.tokens import Spacing


class ActionPopup(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("actionPopup")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.ApplicationModal if parent is None
                               else Qt.WindowModality.WindowModal)
        self.setFixedWidth(480)
        self._busy = False
        self._primary_action = None
        self._secondary_action = None

        self.heading = workspace_label("", "heading")
        self.heading.installEventFilter(self)
        self.heading.setCursor(Qt.CursorShape.SizeAllCursor)
        self.message = workspace_label("", "secondary")
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.progress_label = workspace_label("", "secondary")
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName("Operation progress")
        self.progress_bar.setTextVisible(True)
        self.primary = QPushButton()
        self.primary.setProperty("primaryAction", True)
        self.secondary = QPushButton()
        self.secondary.clicked.connect(self._secondary_clicked)
        self.primary.clicked.connect(self._primary_clicked)

        self.action_row = QWidget()
        actions = QHBoxLayout(self.action_row)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(Spacing.SM)
        actions.addStretch()
        actions.addWidget(self.secondary)
        actions.addWidget(self.primary)
        layout = QVBoxLayout(self)
        vertical_padding = Spacing.LG + Spacing.XS
        layout.setContentsMargins(Spacing.XL, vertical_padding, Spacing.XL, vertical_padding)
        layout.setSpacing(Spacing.MD)
        layout.addWidget(self.heading)
        layout.addWidget(self.message)
        layout.addWidget(self.progress_label)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.action_row)
        self.progress_label.hide()
        self.progress_bar.hide()

    def _start_window_move(self) -> bool:
        # Qt already has a native window here, even before the app shell
        # and startup services exist. Keep the shared popup independent.
        handle = self.windowHandle()
        return handle is not None and handle.startSystemMove()

    def eventFilter(self, watched, event):
        if (watched is self.heading
                and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
                and self._start_window_move()):
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _fit_contents(self):
        # Wrapped labels must be measured at the dialog's fixed width,
        # not at the narrower unconstrained layout size hint.
        self.ensurePolished()
        layout = self.layout()
        layout.invalidate()
        layout.activate()
        height = layout.totalHeightForWidth(self.width())
        if height >= 0:
            self.resize(self.width(), height)
        else:
            self.adjustSize()

    def present(self, title, message, *, primary, secondary=None,
                on_primary=None, on_secondary=None, keep_progress=False):
        """Set a decision/notice state. Dismissal always takes the secondary path."""
        self._busy = False
        self.setWindowTitle(title)
        self.heading.setText(title)
        self.message.setText(message)
        self._primary_action = on_primary or self.accept
        self._secondary_action = on_secondary or self.reject
        self.primary.setText(primary)
        self.primary.setEnabled(True)
        self.action_row.show()
        self.primary.show()
        self.secondary.setText(secondary or "")
        self.secondary.setEnabled(True)
        self.secondary.setVisible(secondary is not None)
        if not keep_progress:
            self.progress_label.hide()
            self.progress_bar.hide()
        self.primary.setDefault(secondary is None)
        self.secondary.setDefault(secondary is not None)
        (self.secondary if secondary is not None else self.primary).setFocus()
        self._fit_contents()

    def begin_progress(self, message, *, cancel=None, cancel_label="Cancel"):
        """Keep the dialog open during work; cancellation, if offered, is explicit."""
        self._busy = True
        self._primary_action = None
        self.primary.hide()
        self.secondary.setText(cancel_label)
        self._secondary_action = cancel
        self.secondary.setVisible(cancel is not None)
        self.secondary.setEnabled(cancel is not None)
        self.action_row.setVisible(cancel is not None)
        self.set_progress(message, None)

    def set_progress(self, message, percent=None):
        self.progress_label.setText(message)
        self.progress_label.show()
        self.progress_bar.show()
        if percent is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(max(0, min(100, int(percent))))
        self._fit_contents()

    def cancelling(self):
        self.secondary.setEnabled(False)
        self.progress_label.setText("Cancelling…")
        self._fit_contents()

    def finish(self, result=QDialog.DialogCode.Accepted):
        """Close after the owning operation reaches a terminal state."""
        self._busy = False
        self.done(result)

    def _primary_clicked(self):
        if not self._busy and self._primary_action is not None:
            self._primary_action()

    def _secondary_clicked(self):
        if self._secondary_action is not None and self.secondary.isEnabled():
            self._secondary_action()

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)


def ask_action(parent, title, message, *, primary, secondary) -> bool:
    """One-shot confirmation using the shared popup, for other feature UIs."""
    popup = ActionPopup(parent)
    popup.present(title, message, primary=primary, secondary=secondary)
    try:
        return popup.exec() == QDialog.DialogCode.Accepted
    finally:
        popup.deleteLater()
