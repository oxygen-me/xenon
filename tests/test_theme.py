"""Qt palette, stylesheet and already-rendered icon regression tests."""

import pytest

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel, QPushButton

from xenon.gui.icons import set_themed_icon
from xenon.gui.shell.navigation import PageId
from xenon.gui.shell.navigation_item import NavigationItem
from xenon.gui.theme.stylesheet import (
    THEME_PROPERTY, apply_styles, create_palette, create_stylesheet,
)
from xenon.gui.theme.tokens import colors_for
from xenon.shared.appearance import Theme


@pytest.fixture
def styled_app(qt_app):
    previous = qt_app.property(THEME_PROPERTY)
    palette = qt_app.palette()
    font = qt_app.font()
    stylesheet = qt_app.styleSheet()
    style = qt_app.style().objectName()
    yield qt_app
    qt_app.setStyleSheet("")
    if style:
        qt_app.setStyle(style)
    qt_app.setProperty(THEME_PROPERTY, previous)
    qt_app.setFont(font)
    qt_app.setPalette(palette)
    qt_app.setStyleSheet(stylesheet)


@pytest.mark.parametrize("theme", list(Theme))
def test_palette_and_stylesheet_use_semantic_colors(theme):
    colors = colors_for(theme)
    palette = create_palette(theme)
    assert palette.color(QPalette.ColorRole.Window) == QColor(colors.BACKGROUND)
    assert palette.color(QPalette.ColorRole.WindowText) == QColor(colors.TEXT_PRIMARY)
    assert palette.color(QPalette.ColorRole.Highlight) == QColor(colors.SELECTION)
    assert palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text) == QColor(colors.TEXT_DISABLED)
    stylesheet = create_stylesheet(theme)
    assert colors.SUCCESS in stylesheet
    assert colors.ERROR in stylesheet
    assert colors.PROGRESS_FILL in stylesheet


def test_existing_and_hidden_icons_refresh_on_theme_change(styled_app, qtbot):
    apply_styles(styled_app, Theme.DARK)
    button = QPushButton()
    label = QLabel()
    navigation = NavigationItem(PageId.HOME)
    for widget in (button, label, navigation):
        qtbot.addWidget(widget)
    set_themed_icon(button, "settings")
    set_themed_icon(label, "settings", role="TEXT_PRIMARY")
    navigation.setChecked(True)
    dark_button = button.icon().pixmap(18, 18).toImage()
    dark_label = label.pixmap().toImage()
    dark_navigation = navigation._icon_label.pixmap().toImage()
    assert colors_for(Theme.DARK).TEXT_PRIMARY in navigation._text_label.styleSheet()

    apply_styles(styled_app, Theme.LIGHT)
    assert styled_app.property(THEME_PROPERTY) == Theme.LIGHT.value
    assert button.icon().pixmap(18, 18).toImage() != dark_button
    assert label.pixmap().toImage() != dark_label
    assert navigation._icon_label.pixmap().toImage() != dark_navigation
    assert colors_for(Theme.LIGHT).TEXT_PRIMARY in navigation._text_label.styleSheet()
    navigation.setEnabled(False)
    assert colors_for(Theme.LIGHT).TEXT_DISABLED in navigation._text_label.styleSheet()

    apply_styles(styled_app, Theme.DARK)
    assert button.icon().pixmap(18, 18).toImage() == dark_button
    assert label.pixmap().toImage() == dark_label
    assert colors_for(Theme.DARK).TEXT_DISABLED in navigation._text_label.styleSheet()
