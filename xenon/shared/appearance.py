"""Persisted, UI-independent application appearance preferences."""

from dataclasses import dataclass
from enum import StrEnum
import re

from xenon.shared.errors import ValidationError


class Theme(StrEnum):
    LIGHT = "light"
    DARK = "dark"


def normalize_accent(value: str | None) -> str | None:
    """None selects the built-in palette; otherwise accept only opaque RGB."""
    if value is None:
        return None
    if not isinstance(value, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is None:
        raise ValidationError("Accent color must be a six-digit hexadecimal RGB color.")
    return value.upper()


@dataclass(frozen=True)
class AppearancePreferences:
    theme: Theme = Theme.DARK
    accent: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.theme, Theme):
            raise ValidationError("Invalid theme preference.")
        object.__setattr__(self, "accent", normalize_accent(self.accent))
