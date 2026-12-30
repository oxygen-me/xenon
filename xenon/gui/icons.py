"""SVG icon loading and rendering."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QLabel

from xenon.gui.theme.events import THEME_CHANGED
from xenon.gui.theme.stylesheet import current_colors
from xenon.gui.theme.tokens import ColorPalette, Dimensions


ASSET_DIRECTORY = Path(__file__).resolve().parents[1] / "assets"
ICON_DIRECTORY = ASSET_DIRECTORY / "icons" / "lucide"
BRAND_LETTERMARK = "xenon-lettermark"


@lru_cache(maxsize=256)
def _load_svg(name: str) -> str:
    if not name or any(
        character not in "abcdefghijklmnopqrstuvwxyz0123456789-"
        for character in name
    ):
        raise ValueError(f"Invalid icon name: {name!r}")

    # Branding masters are not Lucide assets. Keep the original white SVG
    # intact for external use and tint its single monochrome path at runtime.
    branded = name == BRAND_LETTERMARK
    path = (ASSET_DIRECTORY if branded else ICON_DIRECTORY) / f"{name}.svg"

    if not path.is_file():
        raise FileNotFoundError(f"Icon not found: {path}")

    svg = path.read_text(encoding="utf-8")
    return svg.replace('fill="#ffffff"', 'fill="currentColor"') if branded else svg


def application_icon() -> QIcon:
    """Load the same multiresolution icon used by the executable/installer."""
    icon = QIcon(str(ASSET_DIRECTORY / "xenon.ico"))
    if icon.isNull() or icon.pixmap(32, 32).isNull():
        # Retain a vector fallback if the ICO image plugin is unavailable.
        icon = QIcon(str(ASSET_DIRECTORY / "xenon-icon.svg"))
    return icon


def _render_pixmap(
    svg: str,
    color: str,
    size: int,
    scale: int,
) -> QPixmap:
    data = QByteArray(
        svg.replace("currentColor", color).encode("utf-8")
    )

    renderer = QSvgRenderer(data)

    if not renderer.isValid():
        raise ValueError("Invalid SVG icon.")

    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)

    pixel_size = size * scale

    pixmap = QPixmap(pixel_size, pixel_size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)

    try:
        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )
        renderer.render(painter)
    finally:
        painter.end()

    pixmap.setDevicePixelRatio(float(scale))

    return pixmap


@lru_cache(maxsize=256)
def _create_icon(
    name: str,
    color: str,
    size: int,
    colors: ColorPalette,
    preserve_selection_color: bool,
) -> QIcon:
    svg = _load_svg(name)
    icon = QIcon()

    modes = (
        (QIcon.Mode.Normal, color),
        (QIcon.Mode.Active, colors.TEXT_PRIMARY),
        (QIcon.Mode.Selected, color if preserve_selection_color else colors.TEXT_PRIMARY),
        (QIcon.Mode.Disabled, colors.TEXT_DISABLED),
    )

    for mode, mode_color in modes:
        for scale in (1, 2, 3):
            pixmap = _render_pixmap(
                svg,
                mode_color,
                size,
                scale,
            )

            icon.addPixmap(
                pixmap,
                mode,
                QIcon.State.Off,
            )

    return icon


def get_icon(
    name: str,
    color: str | None = None,
    size: int = Dimensions.ICON_MEDIUM,
    *,
    preserve_selection_color: bool = False,
) -> QIcon:
    """Return a monochrome icon with interaction states."""

    if size <= 0:
        raise ValueError("Icon size must be positive.")

    colors = current_colors()
    return QIcon(_create_icon(
        name, colors.TEXT_SECONDARY if color is None else color, size, colors,
        preserve_selection_color,
    ))


class _ThemeIconBinding(QObject):
    """Refresh an icon or pixmap when the widget receives a theme event."""

    def __init__(self, widget: QAbstractButton | QLabel) -> None:
        super().__init__(widget)
        self._widget = widget
        widget.installEventFilter(self)

    def configure(self, name: str, role: str, size: int) -> None:
        self._name, self._role, self._size = name, role, size
        self._refresh()

    def _refresh(self) -> None:
        color = getattr(current_colors(), self._role)
        icon = get_icon(self._name, color=color, size=self._size)
        if isinstance(self._widget, QLabel):
            self._widget.setPixmap(icon.pixmap(self._size, self._size))
        else:
            self._widget.setIcon(icon)

    def eventFilter(self, watched, event) -> bool:
        if watched is self._widget and event.type() == THEME_CHANGED:
            self._refresh()
        return super().eventFilter(watched, event)


def set_themed_icon(
    widget: QAbstractButton | QLabel,
    name: str,
    *,
    role: str = "TEXT_SECONDARY",
    size: int = Dimensions.ICON_MEDIUM,
) -> None:
    """Bind a widget to an SVG and color role for the lifetime of the widget."""
    binding = getattr(widget, "_xenon_theme_icon", None)
    if binding is None:
        binding = _ThemeIconBinding(widget)
        widget._xenon_theme_icon = binding
    binding.configure(name, role, size)
