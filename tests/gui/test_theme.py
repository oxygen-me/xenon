"""Qt palette, stylesheet and already-rendered icon regression tests."""

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPalette, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QLabel, QLineEdit, QPushButton, QScrollBar, QStyle,
    QStyleOptionComboBox, QStyleOptionSlider, QToolButton, QVBoxLayout, QWidget,
)

from xenon.gui.components.workspace_page import ActionTile
from xenon.gui.icons import set_themed_icon
from xenon.gui.shell.navigation import PageId
from xenon.gui.shell.navigation_item import NavigationItem
from xenon.gui.theme.stylesheet import (
    ACCENT_PROPERTY, THEME_PROPERTY, apply_styles, create_palette, create_stylesheet, current_colors,
)
from xenon.gui.theme.tokens import Dimensions, colors_for
from xenon.shared.appearance import Theme

from tests._paths import REPOSITORY_ROOT
from tests._qt_lifecycle import flush_deferred_deletes


@pytest.fixture
def styled_app(qt_app):
    # Keep real application-wide styling, but don't repolish widgets that
    # earlier fixtures have already scheduled for destruction.
    flush_deferred_deletes()
    previous = qt_app.property(THEME_PROPERTY)
    previous_accent = qt_app.property(ACCENT_PROPERTY)
    palette = qt_app.palette()
    font = qt_app.font()
    stylesheet = qt_app.styleSheet()
    style = qt_app.style().objectName()
    yield qt_app
    # pytest-qt schedules registered widgets for deletion before fixture
    # teardown. Drain them before restoring global styling.
    flush_deferred_deletes()
    if qt_app.styleSheet() != stylesheet:
        qt_app.setStyleSheet("")
    if style and qt_app.style().objectName() != style:
        qt_app.setStyle(style)
    qt_app.setProperty(THEME_PROPERTY, previous)
    qt_app.setProperty(ACCENT_PROPERTY, previous_accent)
    if qt_app.font() != font:
        qt_app.setFont(font)
    if qt_app.palette() != palette:
        qt_app.setPalette(palette)
    if qt_app.styleSheet() != stylesheet:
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


@pytest.mark.parametrize("theme", list(Theme))
def test_combo_box_uses_themed_chevron_and_native_interaction(styled_app, qtbot, theme):
    apply_styles(styled_app, theme)
    stylesheet = styled_app.styleSheet()
    controls = REPOSITORY_ROOT / "xenon" / "assets" / "icons" / "controls"
    for suffix in ("", "-disabled"):
        path = controls / f"chevron-{theme.value}{suffix}.svg"
        assert path.as_posix() in stylesheet
        assert not QPixmap(str(path)).isNull()

    combo = QComboBox()
    combo.addItems(["First", "Second"])
    combo.resize(200, 36)
    qtbot.addWidget(combo)
    combo.show()
    combo.setFocus()
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    arrow = combo.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox, option,
        QStyle.SubControl.SC_ComboBoxArrow, combo,
    )
    assert arrow.isValid() and combo.rect().contains(arrow)
    qtbot.mousePress(combo, Qt.MouseButton.LeftButton, pos=arrow.center())
    assert combo.view().isVisible()
    assert not combo.style().styleHint(QStyle.StyleHint.SH_ComboBox_Popup, option, combo)
    # The themed list fills the popup, with no surrounding Fusion menu frame.
    view = combo.view()
    assert view.mapTo(view.window(), QPoint()) == QPoint()
    assert view.size() == view.window().size()
    qtbot.mouseRelease(combo, Qt.MouseButton.LeftButton, pos=arrow.center())
    combo.hidePopup()
    combo.setCurrentIndex(0)
    qtbot.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentIndex() == 1


@pytest.mark.parametrize("theme", list(Theme))
def test_buttons_accept_tab_focus_without_taking_mouse_focus(styled_app, qtbot, theme):
    apply_styles(styled_app, theme)
    window = QWidget()
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    entry = QLineEdit()
    push = QPushButton("Action")
    tool = QToolButton()
    tool.setText("Tool")
    navigation = NavigationItem(PageId.HOME)
    for widget in (entry, push, tool, navigation):
        layout.addWidget(widget)
        widget.ensurePolished()

    window.show()
    window.activateWindow()
    entry.setFocus()
    qtbot.waitUntil(entry.hasFocus)
    assert entry.focusPolicy() == Qt.FocusPolicy.StrongFocus

    for button in (push, tool, navigation):
        assert button.focusPolicy() == Qt.FocusPolicy.TabFocus
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert entry.hasFocus()
        assert not button.hasFocus()

    for button in (push, tool, navigation):
        qtbot.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
        assert button.hasFocus()


@pytest.mark.parametrize("theme", list(Theme))
def test_shell_surfaces_render_semantic_colors(styled_app, qtbot, theme):
    apply_styles(styled_app, theme)
    colors = colors_for(theme)
    expected = {
        "shellRoot": colors.BACKGROUND,
        "titleBar": colors.SURFACE,
        "sidebar": colors.SIDEBAR,
        "statusBar": colors.SURFACE,
        "workspaceContent": colors.BACKGROUND,
    }
    for name, color in expected.items():
        widget = QWidget()
        widget.setObjectName(name)
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        widget.resize(64, 64)
        qtbot.addWidget(widget)
        widget.ensurePolished()
        image = widget.grab().toImage()
        assert not image.isNull()
        assert image.pixelColor(image.width() // 2, image.height() // 2) == QColor(color)


def test_live_theme_preserves_custom_control_heights(styled_app, qtbot):
    # A global QPushButton min-height must not overwrite the custom layout
    # minima when the stylesheet is first applied or switched live.
    apply_styles(styled_app, Theme.DARK)
    navigation = NavigationItem(PageId.HOME)
    tile = ActionTile("Convert media", "Change a file format.", "convert")
    for widget in (navigation, tile):
        qtbot.addWidget(widget)
        widget.show()

    for theme in (Theme.DARK, Theme.LIGHT, Theme.DARK):
        apply_styles(styled_app, theme)
        assert navigation.minimumHeight() == Dimensions.NAVIGATION_ITEM_HEIGHT
        assert navigation.maximumHeight() == Dimensions.NAVIGATION_ITEM_HEIGHT
        assert tile.minimumHeight() >= Dimensions.ACTION_TILE_HEIGHT
        assert tile.sizeHint().height() >= Dimensions.ACTION_TILE_HEIGHT


@pytest.mark.parametrize("theme", list(Theme))
@pytest.mark.parametrize("orientation", [Qt.Orientation.Vertical, Qt.Orientation.Horizontal])
def test_thin_scrollbar_retains_full_handle_hit_area(styled_app, qtbot, theme, orientation):
    apply_styles(styled_app, theme)
    bar = QScrollBar(orientation)
    bar.setRange(0, 100)
    bar.setPageStep(20)
    bar.setValue(40)
    qtbot.addWidget(bar)
    vertical = orientation == Qt.Orientation.Vertical
    extent = Dimensions.SCROLLBAR_WIDTH
    bar.resize(extent if vertical else 180, 180 if vertical else extent)
    bar.ensurePolished()

    option = QStyleOptionSlider()
    bar.initStyleOption(option)
    style = bar.style()
    slider = style.subControlRect(
        QStyle.ComplexControl.CC_ScrollBar, option,
        QStyle.SubControl.SC_ScrollBarSlider, bar,
    )
    assert slider.isValid()
    assert (slider.width() if vertical else slider.height()) == extent
    # Both the painted and transparent portions belong to the same slider.
    if vertical:
        painted = QPoint(slider.left() + 2, slider.center().y())
        transparent = QPoint(slider.right() - 1, slider.center().y())
        rounded_corner = QPoint(
            slider.left() + Dimensions.SCROLLBAR_THUMB_WIDTH - 1, slider.top()
        )
    else:
        painted = QPoint(slider.center().x(), slider.top() + 2)
        transparent = QPoint(slider.center().x(), slider.bottom() - 1)
        rounded_corner = QPoint(
            slider.left(), slider.top() + Dimensions.SCROLLBAR_THUMB_WIDTH - 1
        )
    for point in (painted, transparent):
        assert style.hitTestComplexControl(
            QStyle.ComplexControl.CC_ScrollBar, option, point, bar,
        ) == QStyle.SubControl.SC_ScrollBarSlider

    pixmap = bar.grab()
    image = pixmap.toImage()
    ratio = pixmap.devicePixelRatio()

    def pixel(point):
        return image.pixelColor(int((point.x() + 0.5) * ratio),
                                int((point.y() + 0.5) * ratio))

    assert pixel(painted) == QColor(colors_for(theme).SELECTED)
    assert pixel(transparent) != QColor(colors_for(theme).SELECTED)
    assert pixel(rounded_corner) != QColor(colors_for(theme).SELECTED)


def test_lettermark_uses_primary_and_refreshes_on_theme_change(styled_app, qtbot):
    from xenon.gui.shell.title_bar import TitleBar

    window = QWidget()
    qtbot.addWidget(window)
    apply_styles(styled_app, Theme.DARK)
    bar = TitleBar(window)

    def assert_mark(theme):
        image = bar._title.pixmap().toImage()
        expected = QColor(colors_for(theme).TEXT_PRIMARY)
        opaque = [image.pixelColor(x, y)
                  for x in range(image.width()) for y in range(image.height())
                  if image.pixelColor(x, y).alpha() == 255]
        assert opaque and all(pixel == expected for pixel in opaque)
        assert image.pixelColor(0, 0).alpha() == 0
        return image

    dark = assert_mark(Theme.DARK)
    apply_styles(styled_app, Theme.LIGHT)
    assert assert_mark(Theme.LIGHT) != dark
    apply_styles(styled_app, Theme.DARK)
    assert assert_mark(Theme.DARK) == dark


def test_live_accent_refreshes_hidden_icons_and_preserves_library_colors(styled_app, qtbot):
    from xenon.features.library.domain.categories import LibraryMediaType
    from xenon.features.library.presentation.category_icons import category_icon

    apply_styles(styled_app, Theme.DARK)
    navigation = NavigationItem(PageId.HOME)
    qtbot.addWidget(navigation)
    navigation.setChecked(True)
    default_icon = navigation._icon_label.pixmap().toImage()
    category = LibraryMediaType.AUDIO
    default_category = category_icon(category).pixmap(18, 18).toImage()

    seed = "#CC67E3"
    apply_styles(styled_app, Theme.DARK, seed)
    colors = colors_for(Theme.DARK, seed)
    assert styled_app.property(ACCENT_PROPERTY) == seed
    assert current_colors() == colors
    assert styled_app.palette().color(QPalette.ColorRole.Highlight) == QColor(colors.SELECTION)
    assert colors.ACCENT in styled_app.styleSheet()
    assert navigation._icon_label.pixmap().toImage() != default_icon
    assert category_icon(category).pixmap(18, 18).toImage() == default_category

    apply_styles(styled_app, Theme.LIGHT, seed)
    assert current_colors() == colors_for(Theme.LIGHT, seed)
    assert category_icon(category).pixmap(18, 18).toImage() != default_category

    apply_styles(styled_app, Theme.DARK)
    assert styled_app.property(ACCENT_PROPERTY) is None
    assert current_colors() == colors_for(Theme.DARK)
    assert navigation._icon_label.pixmap().toImage() == default_icon
