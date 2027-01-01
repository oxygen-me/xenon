"""Theme-aware semantic icons for Library records."""

from xenon.features.library.domain.categories import LibraryMediaType
from xenon.gui.icons import get_icon
from xenon.gui.theme.stylesheet import current_colors, current_theme
from xenon.gui.theme.tokens import Dimensions
from xenon.shared.appearance import Theme


GRID_ICON_SIZE = 48


# The light variants are deliberately darker than the dark-theme hues.
_CATEGORY_COLORS = {
    LibraryMediaType.AUDIO: ("#76C5E8", "#126C94"),
    LibraryMediaType.VIDEO: ("#BDA4F0", "#6943A9"),
    LibraryMediaType.IMAGE: ("#80D5A1", "#176D46"),
    LibraryMediaType.SUBTITLE: ("#80CFD4", "#16757D"),
    LibraryMediaType.DOCUMENT: ("#B9C8DC", "#435A77"),
    LibraryMediaType.CODE: ("#EBC67B", "#85600E"),
    LibraryMediaType.ARCHIVE: ("#DAB68A", "#805328"),
    LibraryMediaType.BINARY: ("#E195A3", "#A43E59"),
}


def category_icon(category, size=Dimensions.ICON_MEDIUM):
    colors = current_colors()
    name = category.value if category in _CATEGORY_COLORS else "file"
    pair = _CATEGORY_COLORS.get(category)
    color = pair[0 if current_theme() is Theme.DARK else 1] if pair else colors.TEXT_SECONDARY
    return get_icon(name, color=color, size=size, preserve_selection_color=True)
