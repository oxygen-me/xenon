"""Versioned, atomic application settings storage."""

import json
import os
import shutil
import stat
from dataclasses import asdict, fields
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from xenon.shared.appearance import Theme
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.features.settings.domain.models import ApplicationSettings, validate_settings

SCHEMA_VERSION = 2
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
            if type(version) is not int or version not in (LEGACY_SCHEMA_VERSION, SCHEMA_VERSION):
                raise ConfigurationError("Unsupported settings version.")
            expected = {"version", "ffmpeg_directory", "ytdlp_path"}
            if version == SCHEMA_VERSION:
                expected.add("scheduling")
            if set(document) != expected:
                raise ConfigurationError("Invalid settings fields.")
            paths = {}
            for key in ("ffmpeg_directory", "ytdlp_path"):
                value = document[key]
                if value is not None and (not isinstance(value, str) or not value):
                    raise ConfigurationError("Invalid dependency path.")
                paths[key] = Path(value) if value is not None else None
            scheduling = SchedulingPreferences()
            if version == SCHEMA_VERSION:
                values = document["scheduling"]
                if not isinstance(values, dict) or set(values) != {
                    field.name for field in fields(SchedulingPreferences)
                }:
                    raise ConfigurationError("Invalid scheduling fields.")
                scheduling = SchedulingPreferences(**values)
            settings = ApplicationSettings(**paths, scheduling=scheduling)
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
        data = json.dumps(document, indent=2, ensure_ascii=True).encode("utf-8") + b"\n"
        if len(data) > MAX_SETTINGS_BYTES:
            raise ValidationError("Settings file is too large.")
        return data

    def save(self, settings: ApplicationSettings) -> None:
        data = self._encode(settings)
        # Refuse to overwrite unreadable or unsupported existing configuration.
        _, version, original = self._read()
        if version == LEGACY_SCHEMA_VERSION:
            self._backup("v1", original)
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
        backup = self._path.with_name(
            self._path.name + "." + label + "-" + uuid4().hex + ".bak"
        )
        created = False
        try:
            info = self._path.lstat()
            if (not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
                raise ConfigurationError("Cannot back up a non-regular settings file.")
            with self._path.open("rb") as source:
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

    def _write(self, data: bytes) -> None:
        _write_atomic(self._path, data, prefix=".settings-")


class AppearanceStore:
    """Keep appearance separate from the strict legacy dependency document."""

    def __init__(self, path: Path) -> None:
        if not isinstance(path, Path):
            raise ValidationError("Invalid appearance storage path.")
        self._path = path

    def load(self) -> Theme:
        try:
            with self._path.open("rb") as stream:
                data = stream.read(MAX_SETTINGS_BYTES + 1)
        except FileNotFoundError:
            return Theme.DARK
        except OSError as error:
            raise ConfigurationError("Unable to read appearance preference.") from error
        if len(data) > MAX_SETTINGS_BYTES:
            raise ConfigurationError("Appearance preference is too large.")
        try:
            document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
            if (
                not isinstance(document, dict)
                or set(document) != {"version", "theme"}
                or type(document["version"]) is not int
                or document["version"] != 1
                or not isinstance(document["theme"], str)
            ):
                raise ConfigurationError("Invalid appearance preference.")
            return Theme(document["theme"])
        except (ValueError, UnicodeError, RecursionError) as error:
            raise ConfigurationError("Unable to decode appearance preference.") from error

    def save(self, theme: Theme) -> None:
        if not isinstance(theme, Theme):
            raise ValidationError("Invalid theme preference.")
        data = json.dumps({"version": 1, "theme": theme.value}, indent=2).encode("utf-8") + b"\n"
        _write_atomic(self._path, data, prefix=".appearance-")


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
