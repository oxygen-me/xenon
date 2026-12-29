"""Sidebar navigation control."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from xenon.gui.icons import get_icon
from xenon.gui.shell.navigation import PageId, page_label
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.stylesheet import current_colors
from xenon.gui.theme.tokens import (
    Dimensions,
    Spacing,
)


class NavigationItem(QPushButton):
    """Checkable sidebar navigation item."""

    def __init__(
        self,
        page_id: PageId,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self.page_id = page_id

        self.setProperty("navigationItem", True)
        self.setAccessibleName(page_label(page_id))
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.setFixedHeight(
            Dimensions.NAVIGATION_ITEM_HEIGHT
        )

        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )

        self._build_ui()

        self.toggled.connect(self._update_presentation)

        self._update_presentation(False)
        self.set_collapsed(False)

    def _build_ui(self) -> None:
        size = Dimensions.ICON_MEDIUM

        self._selection_indicator = QWidget(self)
        self._selection_indicator.setObjectName("navigationIndicator")
        self._selection_indicator.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True
        )
        self._selection_indicator.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._selection_indicator.setFixedSize(
            Dimensions.NAVIGATION_INDICATOR_WIDTH,
            Dimensions.NAVIGATION_INDICATOR_HEIGHT,
        )
        self._selection_indicator.move(
            Spacing.XS,
            (Dimensions.NAVIGATION_ITEM_HEIGHT - Dimensions.NAVIGATION_INDICATOR_HEIGHT) // 2,
        )

        self._icon_label = QLabel(self)
        self._icon_label.setFixedSize(size, size)

        self._text_label = QLabel(
            page_label(self.page_id),
            self,
        )

        self._text_label.setObjectName(
            "navigationLabel"
        )

        for label in (
            self._icon_label,
            self._text_label,
        ):
            label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                True,
            )

        self._content_layout = QHBoxLayout(self)

        self._content_layout.setContentsMargins(
            Spacing.MD,
            0,
            Spacing.MD,
            0,
        )

        self._content_layout.setSpacing(
            Dimensions.NAVIGATION_ICON_SPACING
        )

        self._content_layout.addWidget(
            self._icon_label
        )

        self._content_layout.addWidget(
            self._text_label,
            1,
        )
        self._selection_indicator.raise_()

    def set_collapsed(self, collapsed: bool) -> None:
        self._text_label.setVisible(not collapsed)

        margin = 0 if collapsed else Spacing.MD

        self._content_layout.setContentsMargins(
            margin,
            0,
            margin,
            0,
        )

        self._content_layout.setAlignment(
            Qt.AlignmentFlag.AlignCenter
            if collapsed
            else Qt.AlignmentFlag.AlignLeft
        )

        self.setToolTip(
            page_label(self.page_id) if collapsed else ""
        )

    def _update_presentation(self, selected: bool) -> None:
        colors = current_colors()
        active = selected and self.isEnabled()
        if not self.isEnabled():
            color = colors.TEXT_DISABLED
        elif selected:
            color = colors.TEXT_PRIMARY
        else:
            color = colors.TEXT_SECONDARY

        size = Dimensions.ICON_MEDIUM

        icon = get_icon(
            self.page_id.value,
            color=colors.ACCENT if active else color,
            size=size,
        )

        self._icon_label.setPixmap(
            icon.pixmap(size, size)
        )

        self._text_label.setStyleSheet(
            f"color: {color}; font-weight: {'600' if active else '400'};"
        )
        self._selection_indicator.setVisible(active)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)

        if (
            event.type() == QEvent.Type.EnabledChange
            and hasattr(self, "_icon_label")
        ):
            self._update_presentation(self.isChecked())

    def event(self, event) -> bool:
        if event.type() == THEME_CHANGED and hasattr(self, "_icon_label"):
            self._update_presentation(self.isChecked())
            return True
        return super().event(event)
