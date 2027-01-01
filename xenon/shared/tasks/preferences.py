"""Bounded, persistent scheduling policy shared by application entry points."""

from dataclasses import dataclass, fields
from types import MappingProxyType

from xenon.shared.errors import ValidationError


@dataclass(frozen=True)
class SchedulingPreferences:
    max_concurrent_downloads: int = 2
    max_concurrent_conversions: int = 1
    max_concurrent_editor_exports: int = 1
    max_concurrent_image_exports: int = 1
    max_concurrent_processing: int = 1


SCHEDULING_MAXIMUMS = MappingProxyType({
    "max_concurrent_downloads": 16,
    "max_concurrent_conversions": 8,
    "max_concurrent_editor_exports": 8,
    "max_concurrent_image_exports": 8,
    "max_concurrent_processing": 8,
})


def validate_scheduling(preferences: SchedulingPreferences) -> None:
    if not isinstance(preferences, SchedulingPreferences):
        raise ValidationError("Invalid scheduling preferences.")
    for field in fields(SchedulingPreferences):
        value = getattr(preferences, field.name)
        maximum = SCHEDULING_MAXIMUMS[field.name]
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValidationError(f"{field.name} must be an integer from 1 to {maximum}.")
