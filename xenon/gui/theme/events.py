"""Notify existing widgets after a complete application theme change."""

from PySide6.QtCore import QEvent


THEME_CHANGED = QEvent.Type(QEvent.registerEventType())
