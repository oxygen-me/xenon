"""Shared scrollable workspace, sections and descriptive action tiles."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from xenon.gui.icons import set_themed_icon
from xenon.gui.theme.tokens import Dimensions, Spacing


def workspace_label(text: str, role: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("textRole", role)
    label.setWordWrap(True)
    return label


class WorkspacePage(QWidget):
    """Consistent scrolling, page title and spacing for feature workspaces."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.content = QWidget()
        self.content.setObjectName("workspaceContent")
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(*([Spacing.XL] * 4))
        self.body.setSpacing(Spacing.XL)
        self.title_label = workspace_label(title, "title")
        self.body.addWidget(self.title_label)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("workspaceScrollArea")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        # Prefer a vertical layout; a horizontal scrollbar remains a safety
        # net for unusually narrow windows, long translated text or scaling.
        self.scroll.setWidget(self.content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll)


class WorkspaceSection(QWidget):
    """A titled content group with optional right-aligned header actions."""

    def __init__(
        self, title: str, parent: QWidget | None = None, *, framed: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setProperty("workspacePanel", framed)
        if framed:
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        margin = Spacing.LG if framed else 0
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing(Spacing.MD)
        self.header = QHBoxLayout()
        self.header.setSpacing(Spacing.SM)
        self.header.addWidget(workspace_label(title, "subheading"), 1)
        layout.addLayout(self.header)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(Spacing.MD)
        layout.addLayout(self.body)


class ActionTile(QPushButton):
    """One keyboard-accessible action, with a visible title and explanation."""

    def __init__(
        self, title: str, description: str, icon_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("actionTile", True)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumHeight(Dimensions.ACTION_TILE_HEIGHT)

        icon = QLabel(self)
        icon.setFixedSize(Dimensions.ICON_LARGE, Dimensions.ICON_LARGE)
        set_themed_icon(icon, icon_name, role="ACCENT", size=Dimensions.ICON_LARGE)
        self.title_label = workspace_label(title, "subheading")
        self.description_label = workspace_label(description, "secondary")
        for widget in (icon, self.title_label, self.description_label):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(Spacing.XS)
        text.addWidget(self.title_label)
        text.addWidget(self.description_label)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(*([Spacing.LG] * 4))
        layout.setSpacing(Spacing.MD)
        layout.addWidget(icon, alignment=Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(text, 1)


    def sizeHint(self) -> QSize:
        layout = self.layout()
        if layout is None:
            return super().sizeHint()
        return layout.sizeHint().expandedTo(self.minimumSize())

    def minimumSizeHint(self) -> QSize:
        layout = self.layout()
        if layout is None:
            return super().minimumSizeHint()
        return layout.minimumSize().expandedTo(self.minimumSize())
