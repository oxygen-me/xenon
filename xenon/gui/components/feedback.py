"""Theme-aware plain-text feedback label."""

from html import escape

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from xenon.gui.presentation.feedback import FeedbackTone


class FeedbackLabel(QLabel):
    """Apply semantic text roles and optionally elide compact status messages."""

    def __init__(
        self,
        message: str = "",
        tone: FeedbackTone = FeedbackTone.NEUTRAL,
        parent: QWidget | None = None,
        *,
        elide: bool = False,
    ) -> None:
        super().__init__(parent)
        self._message = ""
        self._elide = elide
        self.setTextFormat(Qt.TextFormat.PlainText)
        if elide:
            self.setSizePolicy(
                QSizePolicy.Policy.Ignored,
                QSizePolicy.Policy.Preferred,
            )
        self.set_feedback(message, tone)

    @property
    def message(self) -> str:
        return self._message

    def set_feedback(
        self, message: str, tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._message = message
        if self.property("textRole") != tone.value:
            self.setProperty("textRole", tone.value)
            style = self.style()
            style.unpolish(self)
            style.polish(self)
            self.update()
        self._refresh_text()

    def _refresh_text(self) -> None:
        if not self._elide:
            self.setText(self._message)
            return
        compact = self._message.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        text = self.fontMetrics().elidedText(
            compact,
            Qt.TextElideMode.ElideRight,
            max(0, self.contentsRect().width()),
        )
        self.setText(text)
        # Expose the full message in the tooltip/accessibility interface
        # when the compact label cannot fit it. Escape data as plain text.
        self.setAccessibleName(self._message)
        self.setToolTip(
            f"<qt>{escape(self._message)}</qt>" if text != self._message else ""
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, "_elide", False):
            self._refresh_text()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            getattr(self, "_elide", False)
            and event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange)
        ):
            self._refresh_text()
