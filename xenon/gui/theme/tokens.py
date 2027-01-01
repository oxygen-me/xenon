"""Shared visual design tokens for Xenon."""

from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Final

from xenon.shared.appearance import Theme, normalize_accent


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


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))


def _mix(first: str, second: str, fraction: float) -> str:
    return "#" + "".join(f"{round(a + (b - a) * fraction):02X}"
                         for a, b in zip(_rgb(first), _rgb(second)))


def _luminance(color: str) -> float:
    channels = (channel / 255 for channel in _rgb(color))
    return sum(weight * (value / 12.92 if value <= 0.04045
                         else ((value + 0.055) / 1.055) ** 2.4)
               for value, weight in zip(channels, (0.2126, 0.7152, 0.0722)))


def _contrast(first: str, second: str) -> float:
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


@lru_cache(maxsize=128)
def colors_for(theme: Theme, accent: str | None = None) -> ColorPalette:
    if theme == Theme.DARK:
        base = DARK_COLORS
    elif theme == Theme.LIGHT:
        base = LIGHT_COLORS
    else:
        raise ValueError(f"Unknown theme: {theme!r}")
    accent = normalize_accent(accent)
    if accent is None:
        return base

    # Keep the chosen hue where possible. Bring very dark/light colors
    # toward the readable end of the theme before using them for indicators.
    surfaces = (base.BACKGROUND, base.SIDEBAR, base.SURFACE, base.CONTROL)
    target = "#FFFFFF" if theme == Theme.DARK else "#000000"
    requested = accent
    for step in range(101):
        accent = _mix(requested, target, step / 100)
        if all(_contrast(accent, surface) >= 4.5 for surface in surfaces):
            break

    def tinted(surface: str, amount: int, *, focus: bool = True) -> str:
        # Reduce the tint if it compromises text or keyboard focus. Quantize
        # the fraction before checking the actual rendered eight-bit colors.
        for step in range(amount, -1, -1):
            candidate = _mix(surface, accent, step / 100)
            if (_contrast(base.TEXT_PRIMARY, candidate) >= 4.5
                    and _contrast(base.TEXT_SECONDARY, candidate) >= 4.5
                    and (not focus or _contrast(accent, candidate) >= 3)):
                return candidate
        return surface

    selected = tinted(base.SURFACE, 24)
    return replace(
        base,
        ACCENT=accent, FOCUS=accent,
        HOVER=tinted(base.CONTROL, 9),
        SELECTED=selected, SELECTION=selected,
        PRESSED=tinted(base.CONTROL, 24),
        PROGRESS_FILL=tinted(base.SURFACE, 38, focus=False),
    )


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
