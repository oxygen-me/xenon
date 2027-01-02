"""Versioned, atomic application settings storage."""

import json
import os
import shutil
import stat
from dataclasses import asdict, fields
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.features.settings.domain.models import ApplicationSettings, DirectoryPreferences, validate_settings

SCHEMA_VERSION = 3
SCHEDULING_SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1
MAX_SETTINGS_BYTES = 256 * 1024


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError("Duplicate settings key.")
        result[key] = value
    return result


class SettingsStore:
    def __init__(self, path: Path) -> None:
        if not isinstance(path, Path):
            raise ValidationError("Invalid settings storage path.")
        self._path = path

    def load(self) -> ApplicationSettings:
        settings, _, _ = self._read()
        return settings

    def _read(self) -> tuple[ApplicationSettings, int | None, bytes | None]:
        try:
            with self._path.open("rb") as stream:
                data = stream.read(MAX_SETTINGS_BYTES + 1)
        except FileNotFoundError:
            return ApplicationSettings(), None, None
        except OSError as error:
            raise ConfigurationError("Unable to read settings.") from error
        if len(data) > MAX_SETTINGS_BYTES:
            raise ConfigurationError("Settings file is too large.")
        try:
            document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
            if not isinstance(document, dict):
                raise ConfigurationError("Invalid settings document.")
            version = document.get("version")
            if type(version) is not int or version not in (LEGACY_SCHEMA_VERSION, SCHEDULING_SCHEMA_VERSION, SCHEMA_VERSION):
                raise ConfigurationError("Unsupported settings version.")
            expected = {"version", "ffmpeg_directory", "ytdlp_path"}
            if version >= SCHEDULING_SCHEMA_VERSION:
                expected.add("scheduling")
            if version == SCHEMA_VERSION:
                expected.add("directories")
            if set(document) != expected:
                raise ConfigurationError("Invalid settings fields.")
            paths = {}
            for key in ("ffmpeg_directory", "ytdlp_path"):
                value = document[key]
                if value is not None and (not isinstance(value, str) or not value):
                    raise ConfigurationError("Invalid dependency path.")
                paths[key] = Path(value) if value is not None else None
            scheduling = SchedulingPreferences()
            if version >= SCHEDULING_SCHEMA_VERSION:
                values = document["scheduling"]
                if not isinstance(values, dict) or set(values) != {
                    field.name for field in fields(SchedulingPreferences)
                }:
                    raise ConfigurationError("Invalid scheduling fields.")
                scheduling = SchedulingPreferences(**values)
            directories = DirectoryPreferences()
            if version == SCHEMA_VERSION:
                values = document["directories"]
                if not isinstance(values, dict) or set(values) != {
                    field.name for field in fields(DirectoryPreferences)
                }:
                    raise ConfigurationError("Invalid directory preferences.")
                for key, value in values.items():
                    if value is not None and (not isinstance(value, str) or not value):
                        raise ConfigurationError("Invalid output directory.")
                directories = DirectoryPreferences(**{
                    key: Path(value) if value is not None else None
                    for key, value in values.items()
                })
            settings = ApplicationSettings(**paths, scheduling=scheduling, directories=directories)
            validate_settings(settings)
            return settings, version, data
        except (ValueError, UnicodeError, RecursionError, ValidationError) as error:
            raise ConfigurationError("Unable to decode settings.") from error

    @staticmethod
    def _encode(settings: ApplicationSettings) -> bytes:
        validate_settings(settings)
        document = {"version": SCHEMA_VERSION}
        for key in ("ffmpeg_directory", "ytdlp_path"):
            value = getattr(settings, key)
            document[key] = str(value) if value is not None else None
        document["scheduling"] = asdict(settings.scheduling)
        document["directories"] = {
            field.name: str(path) if (path := getattr(settings.directories, field.name)) is not None else None
            for field in fields(DirectoryPreferences)
        }
        data = json.dumps(document, indent=2, ensure_ascii=True).encode("utf-8") + b"\n"
        if len(data) > MAX_SETTINGS_BYTES:
            raise ValidationError("Settings file is too large.")
        return data

    def save(self, settings: ApplicationSettings) -> None:
        data = self._encode(settings)
        # Refuse to overwrite unreadable or unsupported existing configuration.
        _, version, original = self._read()
        if version in (LEGACY_SCHEMA_VERSION, SCHEDULING_SCHEMA_VERSION):
            self._backup(f"v{version}", original)
        self._write(data)

    def recover_defaults(self) -> Path:
        """Explicitly back up the invalid file before replacing it with defaults."""
        try:
            self.load()
        except ConfigurationError:
            pass
        else:
            raise ConfigurationError("Settings are valid; recovery is not needed.")
        data = self._encode(ApplicationSettings())
        backup = self._backup("invalid")
        self._write(data)
        return backup

    def _backup(self, label: str, expected: bytes | None = None) -> Path:
        return _backup_file(self._path, label, expected)

    def _write(self, data: bytes) -> None:
        _write_atomic(self._path, data, prefix=".settings-")


APPEARANCE_SCHEMA_VERSION = 2


class AppearanceStore:
    """Versioned preferences, separate from restart-bound settings."""

    def __init__(self, path: Path) -> None:
        if not isinstance(path, Path):
            raise ValidationError("Invalid appearance storage path.")
        self._path = path

    def _read_bytes(self) -> bytes | None:
        try:
            with self._path.open("rb") as stream:
                data = stream.read(MAX_SETTINGS_BYTES + 1)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise ConfigurationError("Unable to read appearance preference.") from error
        if len(data) > MAX_SETTINGS_BYTES:
            raise ConfigurationError("Appearance preference is too large.")
        return data

    @staticmethod
    def _decode(data: bytes) -> tuple[AppearancePreferences, int]:
        try:
            document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
            if not isinstance(document, dict):
                raise ConfigurationError("Invalid appearance preference.")
            version = document.get("version")
            if type(version) is not int or version not in (1, APPEARANCE_SCHEMA_VERSION):
                raise ConfigurationError("Unsupported appearance version.")
            expected = {"version", "theme"}
            if version == APPEARANCE_SCHEMA_VERSION:
                expected.add("accent")
            if set(document) != expected or not isinstance(document["theme"], str):
                raise ConfigurationError("Invalid appearance preference.")
            return AppearancePreferences(Theme(document["theme"]), document.get("accent")), version
        except (ValueError, UnicodeError, RecursionError, ValidationError) as error:
            raise ConfigurationError("Unable to decode appearance preference.") from error

    def load(self) -> AppearancePreferences:
        data = self._read_bytes()
        return AppearancePreferences() if data is None else self._decode(data)[0]

    @staticmethod
    def _encode(preferences: AppearancePreferences) -> bytes:
        if not isinstance(preferences, AppearancePreferences):
            raise ValidationError("Invalid appearance preferences.")
        return json.dumps({
            "version": APPEARANCE_SCHEMA_VERSION,
            "theme": preferences.theme.value,
            "accent": preferences.accent,
        }, indent=2).encode("utf-8") + b"\n"
    def save(self, preferences: AppearancePreferences) -> None:
        data = self._encode(preferences)
        # Preserve the old document on the first change. An explicit new
        # appearance choice may recover an invalid document, but not erase it.
        original = self._read_bytes()
        if original is not None:
            try:
                _, version = self._decode(original)
            except ConfigurationError:
                _backup_file(self._path, "invalid", original)
            else:
                if version == 1:
                    _backup_file(self._path, "v1", original)
        _write_atomic(self._path, data, prefix=".appearance-")


def _backup_file(path: Path, label: str, expected: bytes | None = None) -> Path:
    backup = path.with_name(
        path.name + "." + label + "-" + uuid4().hex + ".bak"
    )
    created = False
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise ConfigurationError("Cannot back up a non-regular settings file.")
        with path.open("rb") as source:
            if expected is not None and source.read(len(expected) + 1) != expected:
                raise ConfigurationError("Settings changed before migration; original left intact.")
            source.seek(0)
            with backup.open("xb") as output:
                created = True
                if expected is None:
                    shutil.copyfileobj(source, output)
                else:
                    output.write(expected)
                output.flush()
                os.fsync(output.fileno())
    except OSError as error:
        if created:
            try:
                backup.unlink()
            except OSError:
                pass
        raise ConfigurationError("Unable to back up settings; original left intact.") from error
    return backup


def _write_atomic(path: Path, data: bytes, *, prefix: str) -> None:
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="wb", prefix=prefix, suffix=".tmp",
                                dir=path.parent, delete=False) as stream:
            temporary_path = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except OSError as error:
        raise ConfigurationError("Unable to save settings.") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
