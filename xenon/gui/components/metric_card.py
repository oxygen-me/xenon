"""Reusable compact labeled metric."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from xenon.gui.theme.tokens import Spacing


class MetricCard(QWidget):
    """Displays a compact labeled summary value within a section."""

    def __init__(
        self,
        label: str,
        value: str = "0",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self.setObjectName("metricCard")

        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        self._label = QLabel(label)

        self._label.setProperty(
            "textRole", "secondary"
        )

        self._value = QLabel(value)

        self._value.setProperty(
            "textRole", "heading"
        )

        self._label.setTextFormat(
            Qt.TextFormat.PlainText
        )

        self._value.setTextFormat(
            Qt.TextFormat.PlainText
        )

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.XS)
        layout.addWidget(self._value)
        layout.addWidget(self._label)

    @property
    def value(self) -> str:
        return self._value.text()

    def set_value(self, value: str) -> None:
        self._value.setText(value)