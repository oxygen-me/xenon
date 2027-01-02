"""One-time preference setup, separate from versioned preference documents."""

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import stat

from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import (
    AppearanceStore, SettingsStore, MAX_SETTINGS_BYTES,
    _backup_file, _unique_object, _write_atomic,
)
from xenon.shared.appearance import AppearancePreferences
from xenon.shared.errors import ConfigurationError, ValidationError

SETUP_GENERATION = 2
MARKER_VERSION = 1


def _regular_bytes(path: Path, limit: int = MAX_SETTINGS_BYTES) -> bytes | None:
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise ConfigurationError("Setup cannot replace a non-regular preference file.")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ConfigurationError("Setup preference file is too large.")
        return data
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ConfigurationError("Unable to read setup preferences.") from error


@dataclass(frozen=True)
class SetupSnapshot:
    existing_profile: bool
    settings: ApplicationSettings
    appearance: AppearancePreferences
    settings_bytes: bytes | None
    appearance_bytes: bytes | None
    settings_error: str | None
    appearance_error: str | None


class OnboardingStore:
    def __init__(self, root: Path):
        self.marker = root / "onboarding.json"
        self.settings = SettingsStore(root / "settings.json")
        self.appearance = AppearanceStore(root / "appearance.json")
        self._root = root

    def needs_setup(self) -> bool:
        # Preserve unknown or damaged records. Never trap an existing user
        # in setup or overwrite evidence of a newer client's completion.
        try:
            raw = _regular_bytes(self.marker, 4096)
            if raw is None:
                return True
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
            if (not isinstance(document, dict)
                    or set(document) != {"version", "generation", "status"}
                    or type(document["version"]) is not int
                    or document["version"] != MARKER_VERSION
                    or type(document["generation"]) is not int
                    or document["generation"] < 1
                    or document["status"] not in ("completed", "skipped")):
                raise ConfigurationError("Unrecognized onboarding record.")
            return document["generation"] < SETUP_GENERATION
        except (ConfigurationError, ValueError, UnicodeError, RecursionError) as error:
            logging.getLogger(__name__).warning("Preserving onboarding record: %s", error)
            return False

    def load(self) -> SetupSnapshot | None:
        if not self.needs_setup():
            return None
        existing = any((self._root / name).exists() for name in (
            "settings.json", "appearance.json", "library.sqlite3",
            "torrents.json", "library-preferences.json", "tools",
        ))
        settings, appearance = ApplicationSettings(), AppearancePreferences()
        settings_bytes = appearance_bytes = None
        settings_error = appearance_error = None
        try:
            settings_bytes = _regular_bytes(self._root / "settings.json")
            settings, _, original = self.settings._read()
            if original != settings_bytes:
                raise ConfigurationError("Settings changed during setup.")
        except ConfigurationError as error:
            settings, settings_error = ApplicationSettings(), str(error)
        try:
            appearance_bytes = _regular_bytes(self._root / "appearance.json")
            if appearance_bytes is not None:
                appearance, _ = self.appearance._decode(appearance_bytes)
        except ConfigurationError as error:
            appearance, appearance_error = AppearancePreferences(), str(error)
        return SetupSnapshot(existing, settings, appearance, settings_bytes,
                             appearance_bytes, settings_error, appearance_error)

    def complete(self, initial: SetupSnapshot, settings: ApplicationSettings,
                 appearance: AppearancePreferences, *, skipped: bool = False) -> None:
        if not self.needs_setup():
            raise ConfigurationError("Setup has already been recorded.")
        marker = json.dumps({
            "version": MARKER_VERSION, "generation": SETUP_GENERATION,
            "status": "skipped" if skipped else "completed",
        }, indent=2).encode("utf-8") + b"\n"
        if skipped:
            _write_atomic(self.marker, marker, prefix=".onboarding-")
            return
        if (settings.ffmpeg_directory != initial.settings.ffmpeg_directory
                or settings.ytdlp_path != initial.settings.ytdlp_path):
            raise ValidationError("Setup cannot change configured dependency paths.")
        changes = []
        for name, before, after, original, error, store in (
            ("settings.json", initial.settings, settings, initial.settings_bytes,
             initial.settings_error, self.settings),
            ("appearance.json", initial.appearance, appearance, initial.appearance_bytes,
             initial.appearance_error, self.appearance),
        ):
            if error:
                if before != after:
                    raise ConfigurationError("Recover the protected preference in Settings first.")
                continue
            path = self._root / name
            data = store._encode(after)
            if _regular_bytes(path) != original:
                raise ConfigurationError("Preferences changed during setup; reopen Xenon to try again.")
            if before == after:
                continue
            changes.append((path, original, data, store, after))
        # Preflight all changes and keep original bytes before publishing any.
        for path, original, _, _, _ in changes:
            if original is not None:
                _backup_file(path, "onboarding", original)
        published = []
        try:
            for path, original, data, store, after in changes:
                if _regular_bytes(path) != original:
                    raise ConfigurationError("Preferences changed during setup.")
                store.save(after)
                published.append((path, original, data))
            _write_atomic(self.marker, marker, prefix=".onboarding-")
        except (ConfigurationError, OSError, ValidationError) as error:
            rollback_failed = False
            for path, original, data in reversed(published):
                try:
                    if _regular_bytes(path) != data:
                        raise ConfigurationError("Preference changed after setup save.")
                    if original is None:
                        path.unlink()
                    else:
                        _write_atomic(path, original, prefix=".onboarding-restore-")
                except (ConfigurationError, OSError):
                    rollback_failed = True
            if rollback_failed:
                raise ConfigurationError(
                    "Setup could not finish or restore every preference. Original backups are retained."
                ) from error
            raise ConfigurationError("Setup could not finish; preferences were left intact.") from error
