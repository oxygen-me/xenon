"""Transactional SQLite storage for local media inventory."""

import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path, PureWindowsPath

from xenon.shared.errors import FileOperationError, ValidationError
from xenon.features.library.domain.categories import file_category
from xenon.features.library.domain.models import (
    LibraryAvailability, LibraryEntry, LibraryMediaType, LibraryQuery,
    LibrarySort, LibraryStatistics, library_path_key, validate_library_entry,
    validate_library_query, extension_filter_key, codec_filter_key, location_filter_prefix,
)

SCHEMA_VERSION = 1
_COLUMNS = "path, size, modified_ns, duration, format_name, video_codec, audio_codec, width, height, missing"


class LibraryStore:
    """Open a short-lived connection per operation; share no connection across threads."""

    def __init__(self, path: Path) -> None:
        if not isinstance(path, Path):
            raise ValidationError("Invalid library database path.")
        self._path = path

    @contextmanager
    def _connection(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self._path, timeout=5)) as connection:
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    if version == 0:
                        if connection.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
                            raise ValidationError("Unrecognized library database.")
                        connection.execute("""CREATE TABLE entries (
                            path_key TEXT PRIMARY KEY NOT NULL,
                            path TEXT NOT NULL, size INTEGER NOT NULL CHECK(size >= 0),
                            modified_ns INTEGER NOT NULL CHECK(modified_ns >= 0),
                            duration REAL, format_name TEXT, video_codec TEXT, audio_codec TEXT,
                            width INTEGER, height INTEGER, missing INTEGER NOT NULL CHECK(missing IN (0, 1))
                        )""")
                        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                    elif version != SCHEMA_VERSION:
                        raise ValidationError("Unsupported library database version.")
                    yield connection
        except (OSError, sqlite3.Error, UnicodeError) as error:
            raise FileOperationError("Unable to access library storage.") from error

    def save(self, entry: LibraryEntry) -> None:
        validate_library_entry(entry)
        with self._connection() as connection:
            connection.execute(f"""INSERT INTO entries (path_key, {_COLUMNS})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path_key) DO UPDATE SET
                path=excluded.path, size=excluded.size, modified_ns=excluded.modified_ns,
                duration=excluded.duration, format_name=excluded.format_name,
                video_codec=excluded.video_codec, audio_codec=excluded.audio_codec,
                width=excluded.width, height=excluded.height, missing=excluded.missing""",
                (library_path_key(entry.path), str(entry.path), entry.size, entry.modified_ns,
                 entry.duration, entry.format_name, entry.video_codec, entry.audio_codec,
                 entry.width, entry.height, int(entry.missing)))

    @staticmethod
    def _decode(row) -> LibraryEntry:
        key, path, size, modified, duration, fmt, video, audio, width, height, missing = row
        if not isinstance(path, str) or type(missing) is not int or missing not in (0, 1):
            raise ValidationError("Invalid persisted library entry.")
        entry = LibraryEntry(Path(path), size, modified, duration, fmt, video, audio, width, height, bool(missing))
        validate_library_entry(entry)
        if library_path_key(entry.path) != key:
            raise ValidationError("Invalid persisted library path key.")
        return entry

    def load(self) -> tuple[LibraryEntry, ...]:
        with self._connection() as connection:
            return tuple(self._decode(row) for row in connection.execute(
                f"SELECT path_key, {_COLUMNS} FROM entries ORDER BY path_key"))

    def get(self, path: Path) -> LibraryEntry | None:
        key = library_path_key(path)
        with self._connection() as connection:
            row = connection.execute(f"SELECT path_key, {_COLUMNS} FROM entries WHERE path_key = ?", (key,)).fetchone()
            return self._decode(row) if row is not None else None

    def remove(self, path: Path) -> bool:
        key = library_path_key(path)
        with self._connection() as connection:
            return connection.execute("DELETE FROM entries WHERE path_key = ?", (key,)).rowcount == 1


    def query(self, query: LibraryQuery = LibraryQuery()) -> tuple[LibraryEntry, ...]:
        validate_library_query(query)
        conditions = []
        parameters = []
        if query.search:
            fields = ("path_key", "format_name", "video_codec", "audio_codec")
            conditions.append("(" + " OR ".join(
                f"instr(fold(coalesce({field}, '')), ?) > 0" for field in fields
            ) + ")")
            search = query.search.casefold()
            parameters.extend([search.replace("/", "\\"), *([search] * (len(fields) - 1))])
        if query.media_type is not LibraryMediaType.ALL:
            conditions.append("category(path, video_codec, audio_codec, width, height) = ?")
            parameters.append(query.media_type.value)
        if query.availability is not LibraryAvailability.ALL:
            conditions.append("missing = ?")
            parameters.append(int(query.availability is LibraryAvailability.MISSING))
        filters = query.filters
        if filters.extensions:
            extensions = tuple(dict.fromkeys(map(extension_filter_key, filters.extensions)))
            placeholders = ", ".join("?" for _ in extensions)
            conditions.append(f"extension(path) IN ({placeholders})")
            parameters.extend(extensions)
        if filters.location:
            conditions.append("instr(fold(path_key), ?) = 1")
            parameters.append(location_filter_prefix(filters.location))
        if filters.codecs:
            codecs = tuple(dict.fromkeys(map(codec_filter_key, filters.codecs)))
            placeholders = ", ".join("?" for _ in codecs)
            conditions.append(f"(fold(video_codec) IN ({placeholders}) OR "
                              f"fold(audio_codec) IN ({placeholders}))")
            parameters.extend(codecs * 2)
        for field, low, high in (
            ("size", filters.min_size, filters.max_size),
            ("duration", filters.min_duration, filters.max_duration),
            ("modified_ns", filters.min_modified_ns, filters.max_modified_ns),
        ):
            if low is not None:
                conditions.append(f"{field} >= ?")
                parameters.append(low)
            if high is not None:
                conditions.append(f"{field} <= ?")
                parameters.append(high)
        order = {
            LibrarySort.NAME: "filename(path)", LibrarySort.PATH: "fold(path)",
            LibrarySort.SIZE: "size", LibrarySort.DURATION: "duration",
            LibrarySort.MODIFIED: "modified_ns",
        }[query.sort]
        direction = "DESC" if query.descending else "ASC"
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self._connection() as connection:
            connection.create_function("fold", 1,
                lambda value: value.casefold() if value is not None else None, deterministic=True)
            connection.create_function("extension", 1,
                lambda path: PureWindowsPath(path).suffix.casefold(), deterministic=True)
            connection.create_function("filename", 1,
                lambda path: PureWindowsPath(path).name.casefold(), deterministic=True)
            connection.create_function("category", 5,
                lambda *args: file_category(*args).value, deterministic=True)
            rows = connection.execute(
                f"SELECT path_key, {_COLUMNS} FROM entries{where} "
                f"ORDER BY ({order}) IS NULL, {order} {direction}, path_key", parameters)
            return tuple(self._decode(row) for row in rows)

    def statistics(self) -> LibraryStatistics:
        with self._connection() as connection:
            total, missing = connection.execute(
                "SELECT count(*), coalesce(sum(missing), 0) FROM entries"
            ).fetchone()
            # Python integers avoid SQLite's signed 64-bit aggregate overflow.
            total_bytes = sum(row[0] for row in connection.execute("SELECT size FROM entries"))
            return LibraryStatistics(total, missing, total_bytes)

    def remove_many(self, paths: tuple[Path, ...]) -> int:
        if not isinstance(paths, tuple):
            raise ValidationError("Expected a tuple of library paths.")
        keys = tuple(dict.fromkeys(library_path_key(path) for path in paths))
        if not keys:
            return 0
        with self._connection() as connection:
            return connection.executemany(
                "DELETE FROM entries WHERE path_key = ?", ((key,) for key in keys)
            ).rowcount
