"""Shared visual design tokens for Xenon."""

from dataclasses import dataclass
from typing import Final

from xenon.shared.appearance import Theme


@dataclass(frozen=True)
class ColorPalette:
    BACKGROUND: str
    SIDEBAR: str
    SURFACE: str
    CONTROL: str
    HOVER: str
    SELECTED: str
    PRESSED: str
    BORDER: str
    FOCUS: str
    TEXT_PRIMARY: str
    TEXT_SECONDARY: str
    TEXT_MUTED: str
    TEXT_DISABLED: str
    ACCENT: str
    SUCCESS: str
    WARNING: str
    ERROR: str
    INFO: str
    SELECTION: str
    SELECTION_TEXT: str
    PROGRESS_FILL: str
    CLOSE_HOVER: str
    CLOSE_PRESSED: str
    OVERLAY: str


DARK_COLORS: Final = ColorPalette(
    BACKGROUND="#17191D", SIDEBAR="#1E2126", SURFACE="#22262C",
    CONTROL="#2A3038", HOVER="#343D47", SELECTED="#304761",
    PRESSED="#3A4858", BORDER="#444D58", FOCUS="#8DBFFF",
    TEXT_PRIMARY="#F0F3F6", TEXT_SECONDARY="#BBC4CF",
    TEXT_MUTED="#A0AAB7", TEXT_DISABLED="#737E8C",
    ACCENT="#8DBFFF", SUCCESS="#80D5A1", WARNING="#F2C36C",
    ERROR="#FF9B9B", INFO="#9CCAFF",
    SELECTION="#304761", SELECTION_TEXT="#F0F3F6",
    PROGRESS_FILL="#365C86", CLOSE_HOVER="#9F2525",
    CLOSE_PRESSED="#821E1E", OVERLAY="rgba(0, 0, 0, 185)",
)

LIGHT_COLORS: Final = ColorPalette(
    BACKGROUND="#F5F7FA", SIDEBAR="#E9EDF3", SURFACE="#FFFFFF",
    CONTROL="#EDF1F6", HOVER="#DEE6F1", SELECTED="#D4E4FA",
    PRESSED="#C9D9ED", BORDER="#AAB7C5", FOCUS="#245AAB",
    TEXT_PRIMARY="#202A36", TEXT_SECONDARY="#445469",
    TEXT_MUTED="#58677B", TEXT_DISABLED="#778696",
    ACCENT="#245AAB", SUCCESS="#17633D", WARNING="#805006",
    ERROR="#A52A36", INFO="#245AAB",
    SELECTION="#D4E4FA", SELECTION_TEXT="#202A36",
    PROGRESS_FILL="#B9D5F7", CLOSE_HOVER="#FAD7DC",
    CLOSE_PRESSED="#F3B9C3", OVERLAY="rgba(32, 42, 54, 125)",
)


def colors_for(theme: Theme) -> ColorPalette:
    if theme == Theme.DARK:
        return DARK_COLORS
    if theme == Theme.LIGHT:
        return LIGHT_COLORS
    raise ValueError(f"Unknown theme: {theme!r}")


class Typography:
    FAMILY: Final = "Segoe UI"
    MONOSPACE_FAMILY: Final = "Consolas"

    SMALL: Final = 11
    CAPTION: Final = 12
    BODY: Final = 13
    SUBHEADING: Final = 16
    HEADING: Final = 22
    TITLE: Final = 28


class Spacing:
    XS: Final = 4
    SM: Final = 8
    MD: Final = 12
    LG: Final = 16
    XL: Final = 24
    XXL: Final = 32


class Radius:
    CONTROL: Final = 4
    PANEL: Final = 6


class Dimensions:
    WINDOW_WIDTH: Final = 1280
    WINDOW_HEIGHT: Final = 800

    WINDOW_MIN_WIDTH: Final = 900
    WINDOW_MIN_HEIGHT: Final = 600

    SIDEBAR_EXPANDED: Final = 208
    SIDEBAR_COLLAPSED: Final = 56

    TITLE_BAR_HEIGHT: Final = 46
    TITLE_BAR_LETTERMARK: Final = 24
    STATUS_BAR_HEIGHT: Final = 32

    NAVIGATION_ITEM_HEIGHT: Final = 40
    NAVIGATION_INDICATOR_WIDTH: Final = 3
    NAVIGATION_INDICATOR_HEIGHT: Final = 20
    CONTROL_HEIGHT: Final = 32
    ACTION_TILE_HEIGHT: Final = 92

    ICON_SMALL: Final = 14
    ICON_MEDIUM: Final = 18
    ICON_LARGE: Final = 24

    SCROLLBAR_WIDTH: Final = 10
    SCROLLBAR_THUMB_WIDTH: Final = 6
    WINDOW_RESIZE_HIT_WIDTH: Final = 4

    WINDOW_CONTROL_WIDTH: Final = 46
    WINDOW_CONTROL_ICON: Final = 14

    NAVIGATION_ICON_SPACING: Final = 10
    SIDEBAR_TOGGLE_SIZE: Final = 40

    DROP_PANEL_WIDTH: Final = 360
    DROP_PANEL_HEIGHT: Final = 200
    DROP_OVERLAY_ICON: Final = 48
