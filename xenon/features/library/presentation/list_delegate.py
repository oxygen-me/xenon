"""Compact filename-first rows without thumbnail requests or per-file widgets."""

from PySide6.QtWidgets import QStyledItemDelegate

from xenon.features.library.presentation.model import ENTRY_ROLE
from xenon.features.library.presentation.formatting import media_type_text
from xenon.gui.presentation.formatting import format_file_size
from xenon.gui.theme.tokens import Dimensions


class LibraryListDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        entry = index.data(ENTRY_ROLE)
        if entry is None:
            return
        if entry.missing:
            option.text += "  ·  Missing"
        metadata = f"  ·  {media_type_text(entry)}  ·  {format_file_size(entry.size)}"
        # Leave room for the category glyph and the stylesheet's item padding.
        available = option.rect.width() - Dimensions.ICON_MEDIUM - 32
        if option.fontMetrics.horizontalAdvance(option.text + metadata) <= available:
            option.text += metadata
