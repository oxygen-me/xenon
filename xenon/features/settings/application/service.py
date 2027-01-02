"""Settings for the current and next application launch."""

from dataclasses import replace
from pathlib import Path

from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import SchedulingPreferencesChanged
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import AppearanceStore, SettingsStore


class SettingsService:
    """Keep dependency configuration and workspace defaults stable until restart."""

    def __init__(self, store: SettingsStore, *, event_bus: EventBus | None = None) -> None:
        self._store = store
        self._event_bus = event_bus
        self._startup_error: str | None = None
        try:
            self._active = store.load()
        except ConfigurationError as error:
            self._active = ApplicationSettings()
            self._startup_error = str(error)
        self._saved = self._active

    @property
    def active(self) -> ApplicationSettings:
        return self._active

    @property
    def saved(self) -> ApplicationSettings:
        return self._saved

    @property
    def startup_error(self) -> str | None:
        return self._startup_error

    @property
    def restart_required(self) -> bool:
        return self._saved != self._active or self._startup_error is not None

    def save(self, settings: ApplicationSettings) -> None:
        """Persist settings, applying live preferences without changing locators."""
        previous = self._active.scheduling
        self._store.save(settings)
        self._saved = settings
        self._active = replace(self._active, scheduling=settings.scheduling)
        if settings.scheduling != previous and self._event_bus is not None:
            self._event_bus.publish(SchedulingPreferencesChanged(settings.scheduling))

    def recover_defaults(self) -> Path:
        if self._startup_error is None:
            raise ConfigurationError("No startup configuration error to recover.")
        backup = self._store.recover_defaults()
        self._saved = ApplicationSettings()
        self._startup_error = None
        return backup


class AppearanceService:
    """Live appearance preferences, independent of dependency overrides."""

    def __init__(self, store: AppearanceStore) -> None:
        self._store = store
        self._startup_error: str | None = None
        try:
            self._preferences = store.load()
        except ConfigurationError as error:
            self._preferences = AppearancePreferences()
            self._startup_error = str(error)

    @property
    def preferences(self) -> AppearancePreferences:
        return self._preferences

    @property
    def theme(self) -> Theme:
        return self._preferences.theme

    @property
    def accent(self) -> str | None:
        return self._preferences.accent

    @property
    def startup_error(self) -> str | None:
        return self._startup_error

    def set_theme(self, theme: Theme) -> None:
        self.set_preferences(replace(self._preferences, theme=theme))

    def set_accent(self, accent: str | None) -> None:
        self.set_preferences(replace(self._preferences, accent=accent))

    def set_preferences(self, preferences: AppearancePreferences) -> None:
        # Never apply unsaved values. Explicit selection also recovers an
        # invalid appearance document after the original is backed up.
        if not isinstance(preferences, AppearancePreferences):
            raise ValidationError("Invalid appearance preferences.")
        self._store.save(preferences)
        self._preferences = preferences
        self._startup_error = None
