"""Settings for the current and next application launch."""

from pathlib import Path

from xenon.shared.errors import ConfigurationError
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore


class SettingsService:
    """Keep running dependency configuration stable until restart."""

    def __init__(self, store: SettingsStore) -> None:
        self._store = store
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
        """Persist settings without mutating running locators."""
        self._store.save(settings)
        self._saved = settings

    def recover_defaults(self) -> Path:
        if self._startup_error is None:
            raise ConfigurationError("No startup configuration error to recover.")
        backup = self._store.recover_defaults()
        self._saved = ApplicationSettings()
        self._startup_error = None
        return backup
