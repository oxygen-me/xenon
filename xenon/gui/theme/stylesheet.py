"""Application-wide Qt styling."""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from xenon.shared.appearance import Theme
from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.tokens import (
    ColorPalette,
    colors_for,
    Dimensions,
    Radius,
    Spacing,
    Typography,
)


def create_palette(theme: Theme = Theme.DARK, accent: str | None = None) -> QPalette:
    colors = colors_for(theme, accent)
    palette = QPalette()
    role = QPalette.ColorRole

    roles = {
        role.Window: colors.BACKGROUND,
        role.WindowText: colors.TEXT_PRIMARY,
        role.Base: colors.BACKGROUND,
        role.AlternateBase: colors.SURFACE,
        role.Text: colors.TEXT_PRIMARY,
        role.Button: colors.CONTROL,
        role.ButtonText: colors.TEXT_PRIMARY,
        role.PlaceholderText: colors.TEXT_MUTED,
        role.Highlight: colors.SELECTION,
        role.HighlightedText: colors.SELECTION_TEXT,
        role.ToolTipBase: colors.SURFACE,
        role.ToolTipText: colors.TEXT_PRIMARY,
        role.Light: colors.HOVER,
        role.Midlight: colors.CONTROL,
        role.Mid: colors.BORDER,
        role.Dark: colors.SIDEBAR,
        role.Shadow: colors.BACKGROUND,
        role.Link: colors.INFO,
        role.LinkVisited: colors.INFO,
        role.Accent: colors.ACCENT,
    }

    for color_role, color in roles.items():
        palette.setColor(color_role, QColor(color))

    disabled = QPalette.ColorGroup.Disabled

    for color_role in (
        role.WindowText,
        role.Text,
        role.ButtonText,
        role.PlaceholderText,
    ):
        palette.setColor(
            disabled,
            color_role,
            QColor(colors.TEXT_DISABLED),
        )

    return palette


def create_stylesheet(theme: Theme = Theme.DARK, accent: str | None = None) -> str:
    colors = colors_for(theme, accent)
    controls = Path(__file__).resolve().parents[2] / "assets" / "icons" / "controls"
    chevron = (controls / f"chevron-{theme.value}.svg").as_posix()
    chevron_disabled = (controls / f"chevron-{theme.value}-disabled.svg").as_posix()
    chevron_up = (controls / f"chevron-up-{theme.value}.svg").as_posix()
    chevron_up_disabled = (controls / f"chevron-up-{theme.value}-disabled.svg").as_posix()
    # Inset the painted handle from the native window resize band. The
    # margin also lets Qt round the actual visible thumb, not a wider shape.
    thumb_inset = Dimensions.SCROLLBAR_WIDTH - Dimensions.SCROLLBAR_THUMB_WIDTH
    thumb_radius = Dimensions.SCROLLBAR_THUMB_WIDTH // 2
    return f"""
        /* Base */

        QWidget {{
            color: {colors.TEXT_PRIMARY};
            selection-background-color: {colors.SELECTION};
            selection-color: {colors.SELECTION_TEXT};
        }}

        QMainWindow, QDialog {{
            background-color: {colors.BACKGROUND};
        }}

        QDialog#actionPopup {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
        }}

        QWidget:disabled {{
            color: {colors.TEXT_DISABLED};
        }}

        /* Typography */

        QLabel[textRole="secondary"] {{
            color: {colors.TEXT_SECONDARY};
        }}

        QLabel[textRole="muted"] {{
            color: {colors.TEXT_MUTED};
        }}

        QLabel[textRole="error"] {{
            color: {colors.ERROR};
        }}

        QLabel[textRole="success"] {{
            color: {colors.SUCCESS};
        }}

        QLabel[textRole="warning"] {{
            color: {colors.WARNING};
        }}

        QLabel[textRole="info"] {{
            color: {colors.INFO};
        }}

        QLabel[textRole="heading"] {{
            font-size: {Typography.HEADING}px;
            font-weight: 600;
        }}

        QLabel[textRole="subheading"] {{
            font-size: {Typography.SUBHEADING}px;
            font-weight: 600;
        }}

        QLabel[textRole="title"] {{
            font-size: {Typography.TITLE}px;
            font-weight: 600;
        }}

        /* Buttons */

        QPushButton, QToolButton {{
            qproperty-focusPolicy: TabFocus;
            background-color: {colors.CONTROL};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            padding: {Spacing.XS}px {Spacing.MD}px;
        }}

        QPushButton:hover, QToolButton:hover {{
            background-color: {colors.HOVER};
        }}

        QPushButton:pressed, QToolButton:pressed {{
            background-color: {colors.PRESSED};
        }}

        QPushButton:checked, QToolButton:checked {{
            background-color: {colors.SELECTED};
        }}

        QPushButton:focus, QToolButton:focus {{
            border-color: {colors.FOCUS};
        }}

        QPushButton:disabled, QToolButton:disabled {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_DISABLED};
        }}

        /* Emphasize the next action in a workflow, not every button. */

        QPushButton[primaryAction="true"] {{
            background-color: {colors.SELECTED};
            border-color: {colors.ACCENT};
            font-weight: 600;
        }}

        QPushButton[primaryAction="true"]:hover {{
            background-color: {colors.HOVER};
        }}

        QPushButton[primaryAction="true"]:pressed {{
            background-color: {colors.PRESSED};
        }}

        QPushButton[primaryAction="true"]:focus {{
            border-color: {colors.TEXT_PRIMARY};
        }}

        QPushButton[primaryAction="true"]:disabled {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_DISABLED};
            border-color: {colors.BORDER};
        }}

        QPushButton[settingsCategory="true"] {{
            background-color: transparent;
            border: 1px solid transparent;
            text-align: left;
            padding: {Spacing.SM}px {Spacing.MD}px;
        }}

        QPushButton[settingsCategory="true"]:hover {{
            background-color: {colors.HOVER};
        }}

        QPushButton[settingsCategory="true"]:checked {{
            background-color: {colors.SELECTED};
            color: {colors.TEXT_PRIMARY};
        }}

        QPushButton[settingsCategory="true"]:focus {{
            border-color: {colors.FOCUS};
        }}

        /* Text inputs */

        QLineEdit, QPlainTextEdit, QTextEdit,
        QSpinBox, QDoubleSpinBox, QComboBox {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            padding: {Spacing.SM}px;
        }}

        QLineEdit:focus, QPlainTextEdit:focus,
        QTextEdit:focus, QSpinBox:focus,
        QDoubleSpinBox:focus, QComboBox:focus {{
            border-color: {colors.FOCUS};
        }}

        QColorDialog QSpinBox,
        QSpinBox[schedulingLimit="true"],
        QSpinBox[editorAdjustment="true"] {{
            padding-right: 26px;
        }}

        QColorDialog QSpinBox::up-button,
        QSpinBox[schedulingLimit="true"]::up-button,
        QSpinBox[editorAdjustment="true"]::up-button,
        QColorDialog QSpinBox::down-button,
        QSpinBox[schedulingLimit="true"]::down-button,
        QSpinBox[editorAdjustment="true"]::down-button {{
            subcontrol-origin: border;
            width: 24px;
            border: none;
            background: transparent;
        }}

        QColorDialog QSpinBox::up-button,
        QSpinBox[schedulingLimit="true"]::up-button,
        QSpinBox[editorAdjustment="true"]::up-button {{
            subcontrol-position: top right;
            border-top-right-radius: {Radius.CONTROL}px;
        }}

        QColorDialog QSpinBox::down-button,
        QSpinBox[schedulingLimit="true"]::down-button,
        QSpinBox[editorAdjustment="true"]::down-button {{
            subcontrol-position: bottom right;
            border-bottom-right-radius: {Radius.CONTROL}px;
        }}

        QColorDialog QSpinBox::up-button:hover,
        QSpinBox[schedulingLimit="true"]::up-button:hover,
        QSpinBox[editorAdjustment="true"]::up-button:hover,
        QColorDialog QSpinBox::down-button:hover,
        QSpinBox[schedulingLimit="true"]::down-button:hover,
        QSpinBox[editorAdjustment="true"]::down-button:hover {{
            background: {colors.HOVER};
        }}

        QColorDialog QSpinBox::up-arrow,
        QSpinBox[schedulingLimit="true"]::up-arrow,
        QSpinBox[editorAdjustment="true"]::up-arrow {{
            image: url("{chevron_up}");
            width: 16px;
            height: 16px;
        }}

        QColorDialog QSpinBox::down-arrow,
        QSpinBox[schedulingLimit="true"]::down-arrow,
        QSpinBox[editorAdjustment="true"]::down-arrow {{
            image: url("{chevron}");
            width: 16px;
            height: 16px;
        }}

        QColorDialog QSpinBox::up-arrow:disabled,
        QSpinBox[schedulingLimit="true"]::up-arrow:disabled,
        QSpinBox[editorAdjustment="true"]::up-arrow:disabled,
        QColorDialog QSpinBox::up-arrow:off,
        QSpinBox[schedulingLimit="true"]::up-arrow:off,
        QSpinBox[editorAdjustment="true"]::up-arrow:off {{
            image: url("{chevron_up_disabled}");
        }}

        QColorDialog QSpinBox::down-arrow:disabled,
        QSpinBox[schedulingLimit="true"]::down-arrow:disabled,
        QSpinBox[editorAdjustment="true"]::down-arrow:disabled,
        QColorDialog QSpinBox::down-arrow:off,
        QSpinBox[schedulingLimit="true"]::down-arrow:off,
        QSpinBox[editorAdjustment="true"]::down-arrow:off {{
            image: url("{chevron_disabled}");
        }}


        /* Combo boxes: one flat control rather than a separate native arrow button. */

        QComboBox {{
            padding-right: 30px;
            /* Use a list popup instead of Fusion's extra menu frame. */
            combobox-popup: 0;
        }}

        QComboBox:enabled:hover {{
            background-color: {colors.CONTROL};
        }}

        QComboBox:on {{
            border-color: {colors.FOCUS};
        }}

        QComboBox::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: center right;
            width: 28px;
            border: none;
            background: transparent;
        }}

        QComboBox::down-arrow {{
            image: url("{chevron}");
            width: 16px;
            height: 16px;
        }}

        QComboBox::down-arrow:disabled {{
            image: url("{chevron_disabled}");
        }}

        QComboBox QAbstractItemView {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            selection-background-color: {colors.SELECTED};
            selection-color: {colors.TEXT_PRIMARY};
            outline: none;
            padding: 3px;
        }}

        QComboBox QAbstractItemView::item {{
            padding: 5px 8px;
        }}

        /* Item views */

        QListView, QTreeView, QTableView {{
            background-color: {colors.BACKGROUND};
            alternate-background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            outline: none;
        }}

        QListView::item:selected,
        QTreeView::item:selected,
        QTableView::item:selected {{
            background-color: {colors.SELECTED};
            color: {colors.TEXT_PRIMARY};
        }}

        QHeaderView::section {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_SECONDARY};
            border: none;
            border-bottom: 1px solid {colors.BORDER};
            padding: {Spacing.SM}px;
        }}

        QListView:focus, QTreeView:focus, QTableView:focus {{
            border-color: {colors.FOCUS};
        }}

        QTableView {{
            gridline-color: {colors.BORDER};
        }}

        /* Menus */

        QMenu {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            padding: {Spacing.XS}px;
        }}

        QMenu::item {{
            padding: {Spacing.SM}px {Spacing.XL}px;
            border-radius: {Radius.CONTROL}px;
        }}

        QMenu::item:selected {{
            background-color: {colors.HOVER};
        }}

        QMenu::separator {{
            height: 1px;
            background-color: {colors.BORDER};
            margin: {Spacing.XS}px;
        }}

        /* Tooltips */

        QToolTip {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_PRIMARY};
            border: 1px solid {colors.BORDER};
            padding: {Spacing.XS}px;
        }}

        /* Scrollbars */

        QScrollBar:vertical {{
            background: transparent;
            width: {Dimensions.SCROLLBAR_WIDTH}px;
            margin: 0;
        }}

        QScrollBar:horizontal {{
            background: transparent;
            height: {Dimensions.SCROLLBAR_WIDTH}px;
            margin: 0;
        }}

        QScrollBar::handle:vertical {{
            background: {colors.SELECTED};
            border-radius: {thumb_radius}px;
            margin-right: {thumb_inset}px;
            min-height: 24px;
        }}

        QScrollBar::handle:horizontal {{
            background: {colors.SELECTED};
            border-radius: {thumb_radius}px;
            margin-bottom: {thumb_inset}px;
            min-width: 24px;
        }}

        QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{
            background: {colors.PRESSED};
        }}

        QScrollBar::handle:horizontal:hover, QScrollBar::handle:horizontal:pressed {{
            background: {colors.PRESSED};
        }}

        QScrollBar::add-line,
        QScrollBar::sub-line {{
            width: 0;
            height: 0;
        }}

        QScrollBar::add-page,
        QScrollBar::sub-page {{
            background: transparent;
        }}

        /* Progress bars */

        QProgressBar {{
            background-color: {colors.CONTROL};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            text-align: center;
        }}

        QProgressBar::chunk {{
            background-color: {colors.PROGRESS_FILL};
            border-radius: {Radius.CONTROL}px;
        }}
        
        /* Window chrome */

        QWidget#titleBar {{
            background-color: {colors.SURFACE};
        }}

        QToolButton[windowControl="true"] {{
            background-color: transparent;
            border: none;
            border-radius: 0;
            padding: 0;
        }}

        QToolButton[windowControl="true"]:hover {{
            background-color: {colors.HOVER};
        }}

        QToolButton[windowControl="true"]:pressed {{
            background-color: {colors.PRESSED};
        }}

        QToolButton[windowControl="true"]:focus {{
            border: 1px solid {colors.FOCUS};
        }}

        QToolButton#windowCloseButton:hover {{
            background-color: {colors.CLOSE_HOVER};
        }}

        QToolButton#windowCloseButton:pressed {{
            background-color: {colors.CLOSE_PRESSED};
        }}
        
        /* Sidebar */

        QWidget#sidebar {{
            background-color: {colors.SIDEBAR};
        }}

        QToolButton#sidebarToggle {{
            background-color: transparent;
            border: 1px solid transparent;
            border-radius: {Radius.CONTROL}px;
            padding: 0;
        }}

        QToolButton#sidebarToggle:hover {{
            background-color: {colors.HOVER};
        }}

        QToolButton#sidebarToggle:pressed {{
            background-color: {colors.PRESSED};
        }}

        QToolButton#sidebarToggle:focus {{
            border-color: {colors.FOCUS};
        }}

        QPushButton[navigationItem="true"] {{
            background-color: transparent;
            border: 1px solid transparent;
            border-radius: {Radius.PANEL}px;
            padding: 0;
        }}

        QPushButton[navigationItem="true"] QLabel {{
            color: {colors.TEXT_SECONDARY};
            background-color: transparent;
            border: none;
        }}

        QPushButton[navigationItem="true"]:hover {{
            background-color: {colors.HOVER};
        }}

        QPushButton[navigationItem="true"]:checked {{
            background-color: {colors.SELECTED};
        }}

        QWidget#navigationIndicator {{
            background-color: {colors.ACCENT};
            border: none;
            border-radius: 1px;
        }}

        QPushButton[navigationItem="true"]:pressed {{
            background-color: {colors.PRESSED};
        }}

        QPushButton[navigationItem="true"]:focus {{
            border-color: {colors.FOCUS};
        }}

        QPushButton[navigationItem="true"]:disabled {{
            background-color: transparent;
            border-color: transparent;
        }}
        
        /* Workspace */

        QStackedWidget#workspace {{
            background-color: {colors.BACKGROUND};
            border: none;
        }}
        
        /* Status bar */

        QWidget#statusBar {{
            background-color: {colors.SURFACE};
            border-top: 1px solid {colors.BORDER};
        }}

        QWidget#statusBar QLabel {{
            font-size: {Typography.CAPTION}px;
        }}

        QToolButton#statusTasksButton {{
            background-color: transparent;
            color: {colors.TEXT_SECONDARY};
            border: 1px solid transparent;
            border-radius: {Radius.CONTROL}px;
            font-size: {Typography.CAPTION}px;
            padding: 2px {Spacing.SM}px;
        }}

        QToolButton#statusTasksButton[hasActiveTasks="true"] {{
            background-color: {colors.SELECTED};
            color: {colors.TEXT_PRIMARY};
        }}

        QToolButton#statusTasksButton:hover,
        QToolButton#statusTasksButton[hasActiveTasks="true"]:hover {{
            background-color: {colors.HOVER};
            color: {colors.TEXT_PRIMARY};
        }}

        QToolButton#statusTasksButton:pressed,
        QToolButton#statusTasksButton[hasActiveTasks="true"]:pressed {{
            background-color: {colors.PRESSED};
        }}

        QToolButton#statusTasksButton:focus {{
            border-color: {colors.FOCUS};
        }}

        QToolButton#statusTasksButton:disabled,
        QToolButton#statusTasksButton[hasActiveTasks="true"]:disabled {{
            background-color: transparent;
            color: {colors.TEXT_MUTED};
        }}
        
        /* Application shell */

        QWidget#shellRoot {{
            background-color: {colors.BACKGROUND};
        }}

        /* Media inspection */

        QTreeWidget#mediaDetails {{
            background-color: {colors.BACKGROUND};
            alternate-background-color: {colors.SIDEBAR};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.PANEL}px;
            outline: none;
        }}

        QTreeWidget#mediaDetails:focus {{
            border-color: {colors.FOCUS};
        }}

        QTreeWidget#mediaDetails::item {{
            min-height: 26px;
            padding: 2px 4px;
        }}

        QTreeWidget#mediaDetails::item:selected {{
            background-color: {colors.SELECTED};
            color: {colors.TEXT_PRIMARY};
        }}

        QTreeWidget#mediaDetails QHeaderView::section {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_SECONDARY};
            border: none;
            border-bottom: 1px solid {colors.BORDER};
            padding: {Spacing.SM}px;
        }}
        
        /* File drop overlay */

        QWidget#dropOverlay {{
            background-color: {colors.OVERLAY};
        }}

        QWidget#dropOverlayPanel {{
            background-color: {colors.SURFACE};
            border: 2px dashed {colors.FOCUS};
            border-radius: {Radius.PANEL}px;
        }}

        QWidget#dropOverlayPanel QLabel {{
            background-color: transparent;
            border: none;
        }}
        
        /* Background task list */

        QListView#libraryList,
        QListView#libraryGrid,
        QTableView#libraryDetails,
        QTreeWidget#torrentList,
        QTreeWidget#taskList {{
            background-color: {colors.BACKGROUND};
            alternate-background-color: {colors.SIDEBAR};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.PANEL}px;
            outline: none;
        }}

        QListView#libraryList:focus,
        QTableView#libraryDetails:focus,
        QTreeWidget#torrentList:focus,
        QTreeWidget#taskList:focus {{
            border-color: {colors.FOCUS};
        }}

        QListView#libraryGrid:focus {{
            border-color: {colors.BORDER};
        }}

        QTreeWidget#recentTaskList {{
            background-color: {colors.SURFACE};
            alternate-background-color: {colors.BACKGROUND};
            border: none;
            outline: none;
        }}

        QListView#libraryList::item,
        QTableView#libraryDetails::item,
        QTreeWidget#torrentList::item,
        QTreeWidget#taskList::item,
        QTreeWidget#recentTaskList::item {{
            min-height: 32px;
            padding: 2px 8px;
        }}

        QListView#libraryList::item:selected,
        QTableView#libraryDetails::item:selected,
        QTreeWidget#torrentList::item:selected,
        QTreeWidget#taskList::item:selected,
        QTreeWidget#recentTaskList::item:selected {{
            background-color: {colors.SELECTED};
            color: {colors.TEXT_PRIMARY};
        }}

        QTableView#libraryDetails QHeaderView {{
            background-color: {colors.SURFACE};
        }}

        QTableView#libraryDetails QHeaderView::section,
        QTreeWidget#torrentList QHeaderView::section,
        QTreeWidget#taskList QHeaderView::section,
        QTreeWidget#recentTaskList QHeaderView::section {{
            background-color: {colors.SURFACE};
            color: {colors.TEXT_SECONDARY};
            border: none;
            border-bottom: 1px solid {colors.BORDER};
            padding: {Spacing.SM}px;
        }}

        
        QToolButton[editorAction="true"] {{
            background-color: transparent;
            border: none;
            padding: 0px;
        }}
        QToolButton[editorAction="true"]:hover,
        QToolButton[editorAction="true"]:pressed,
        QToolButton[editorAction="true"]:checked,
        QToolButton[editorAction="true"]:disabled {{
            background-color: transparent;
        }}
        QWidget[editorToolbarDivider="true"] {{
            background-color: {colors.BORDER};
            border: none;
        }}

        /* Shared workspace layout */

        QWidget[workspacePanel="true"] {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.PANEL}px;
        }}

        QScrollArea#editorAdjustmentScroll, QScrollArea#editorAdjustmentScroll > QWidget,
        QStackedWidget#editorAdjustmentPages {{
            background-color: {colors.SURFACE};
            border: none;
        }}

        QWidget#workspaceContent, QScrollArea#workspaceScrollArea {{
            background-color: {colors.BACKGROUND};
            border: none;
        }}

        QWidget#metricCard, QWidget#metricCard QLabel {{
            background-color: transparent;
            border: none;
        }}

        QPushButton[actionTile="true"] {{
            background-color: {colors.SURFACE};
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.PANEL}px;
            padding: 0;
        }}

        QPushButton[actionTile="true"] QLabel {{
            background-color: transparent;
            border: none;
        }}

        QPushButton[actionTile="true"]:hover {{
            background-color: {colors.HOVER};
        }}

        QPushButton[actionTile="true"]:pressed {{
            background-color: {colors.PRESSED};
        }}

        QPushButton[actionTile="true"]:focus {{
            border-color: {colors.FOCUS};
        }}

        QPushButton[actionTile="true"] QLabel[textRole="subheading"] {{
            color: {colors.TEXT_PRIMARY};
        }}

        QPushButton[actionTile="true"] QLabel[textRole="secondary"] {{
            color: {colors.TEXT_SECONDARY};
        }}

        QPushButton[actionTile="true"] QLabel:disabled {{
            color: {colors.TEXT_DISABLED};
        }}

        /* Conversion settings */

        QTabWidget#conversionTrackTabs::pane {{
            border: 1px solid {colors.BORDER};
            border-radius: {Radius.CONTROL}px;
            background-color: {colors.SURFACE};
        }}

        QTabBar#conversionTrackTabBar::tab {{
            background-color: {colors.CONTROL};
            border: 1px solid {colors.BORDER};
            padding: {Spacing.SM}px {Spacing.LG}px;
        }}

        QTabBar#conversionTrackTabBar::tab:selected {{
            background-color: {colors.SELECTED};
            border-bottom-color: {colors.ACCENT};
        }}

        QTabBar#conversionTrackTabBar::tab:hover:!selected {{
            background-color: {colors.HOVER};
        }}

        QTabBar#conversionTrackTabBar::tab:focus {{
            border-color: {colors.FOCUS};
        }}

    """


THEME_PROPERTY = "xenonTheme"
ACCENT_PROPERTY = "xenonAccent"


def current_theme() -> Theme:
    application = QApplication.instance()
    value = application.property(THEME_PROPERTY) if application is not None else None
    return Theme(value) if value is not None else Theme.DARK


def current_colors() -> ColorPalette:
    application = QApplication.instance()
    accent = application.property(ACCENT_PROPERTY) if application is not None else None
    return colors_for(current_theme(), accent)


def apply_styles(application: QApplication, theme: Theme = Theme.DARK, accent: str | None = None) -> None:
    # Validate and prepare styling before changing the application.
    palette = create_palette(theme, accent)
    stylesheet = create_stylesheet(theme, accent)

    if application.property(THEME_PROPERTY) is None:
        application.setStyle("Fusion")
        font = QFont(Typography.FAMILY)
        font.setPixelSize(Typography.BODY)
        application.setFont(font)

    application.setProperty(THEME_PROPERTY, theme.value)
    application.setProperty(ACCENT_PROPERTY, accent)
    application.setPalette(palette)
    application.setStyleSheet(stylesheet)

    # SVG pixmaps and literal widget colors need an explicit refresh after
    # the palette and stylesheet have both changed, including hidden pages.
    for widget in application.allWidgets():
        QCoreApplication.sendEvent(widget, QEvent(THEME_CHANGED))
