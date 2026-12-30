"""Independent, bounded, atomic storage for recoverable Library preferences."""

import json
import os
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from xenon.features.library.domain.models import LibrarySort
from xenon.features.library.domain.preferences import (
    DEFAULT_COLUMNS, MAX_COLUMN_WIDTH, MIN_COLUMN_WIDTH, DetailColumn,
    LibraryPreferences, LibraryView,
)
from xenon.shared.errors import ConfigurationError, ValidationError


VERSION = 1
MAX_BYTES = 64 * 1024


def _enum(enum, value, default):
    try:
        return enum(value) if isinstance(value, str) else default
    except ValueError:
        return default


def _bool(value, default):
    return value if type(value) is bool else default


def _columns(value):
    defaults = {column.key: column for column in DEFAULT_COLUMNS}
    columns = {}
    if isinstance(value, list):
        for item in value:
            if not isinstance(item, dict):
                continue
            key = item.get("key")
            if not isinstance(key, str) or key not in defaults or key in columns:
                continue
            default = defaults[key]
            width = item.get("width")
            if type(width) is not int or not MIN_COLUMN_WIDTH <= width <= MAX_COLUMN_WIDTH:
                width = default.width
            visible = key == "name" or _bool(item.get("visible"), default.visible)
            columns[key] = DetailColumn(key, width, visible)
    for key, default in defaults.items():
        columns.setdefault(key, default)
    return tuple(columns.values())


def _decode(document):
    if not isinstance(document, dict):
        return LibraryPreferences()
    version = document.get("version")
    if type(version) is int and version != VERSION:
        raise ConfigurationError("Unsupported Library preference version.")
    if type(version) is not int:
        return LibraryPreferences()
    return LibraryPreferences(
        view=_enum(LibraryView, document.get("view"), LibraryView.LIST),
        sort=_enum(LibrarySort, document.get("sort"), LibrarySort.NAME),
        descending=_bool(document.get("descending"), False),
        thumbnails=_bool(document.get("thumbnails"), False),
        columns=_columns(document.get("columns")),
    )


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Library preference key.")
        result[key] = value
    return result


class LibraryPreferencesStore:
    def __init__(self, path: Path):
        self._path = path

    def load(self) -> LibraryPreferences:
        try:
            with self._path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return LibraryPreferences()
        except OSError as error:
            raise ConfigurationError("Unable to read Library preferences.") from error
        if len(data) > MAX_BYTES:
            raise ConfigurationError("Library preferences file is too large.")
        try:
            document = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
        except (ValueError, UnicodeError, RecursionError):
            return LibraryPreferences()
        return _decode(document)

    def save(self, preferences: LibraryPreferences):
        if (not isinstance(preferences, LibraryPreferences)
                or not isinstance(preferences.view, LibraryView)
                or not isinstance(preferences.sort, LibrarySort)
                or type(preferences.descending) is not bool
                or type(preferences.thumbnails) is not bool
                or not isinstance(preferences.columns, tuple)
                or not all(isinstance(column, DetailColumn) for column in preferences.columns)):
            raise ValidationError("Invalid Library preferences.")
        document = {
            "version": VERSION, "view": preferences.view.value,
            "sort": preferences.sort.value, "descending": preferences.descending,
            "thumbnails": preferences.thumbnails,
            "columns": [asdict(column) for column in preferences.columns],
        }
        if (_decode(document) != preferences
                or any(type(column.width) is not int or type(column.visible) is not bool
                       for column in preferences.columns)):
            raise ValidationError("Invalid Library column preferences.")
        # Do not replace a document from a newer version or one we cannot read.
        self.load()
        data = json.dumps(document, indent=2).encode("utf-8") + b"\n"
        temporary = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="wb", prefix=".library-preferences-", suffix=".tmp",
                                    dir=self._path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
        except OSError as error:
            raise ConfigurationError("Unable to save Library preferences.") from error
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
