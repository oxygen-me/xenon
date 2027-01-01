"""Searchable local media inventory records."""

from dataclasses import dataclass
from functools import cached_property
from math import isfinite
from enum import Enum
from pathlib import Path, PureWindowsPath

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path
from xenon.shared.media.models import MediaInfo
from xenon.features.library.domain.categories import LibraryMediaType, file_category


@dataclass(frozen=True)
class LibraryEntry:
    path: Path
    size: int
    modified_ns: int
    duration: float | None = None
    format_name: str | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    width: int | None = None
    height: int | None = None
    missing: bool = False

    @cached_property
    def path_key(self) -> str:
        """Validate the path once per immutable entry and reuse its identity."""
        return library_path_key(self.path)

    @cached_property
    def category(self) -> LibraryMediaType:
        return file_category(
            self.path, self.video_codec, self.audio_codec, self.width, self.height
        )

    @property
    def has_media_metadata(self) -> bool:
        return any(value is not None for value in (
            self.format_name, self.duration, self.video_codec, self.audio_codec,
            self.width, self.height,
        ))

    @property
    def can_inspect(self) -> bool:
        return self.has_media_metadata and self.category in (
            LibraryMediaType.VIDEO, LibraryMediaType.AUDIO, LibraryMediaType.IMAGE
        )

    @property
    def can_convert(self) -> bool:
        return self.category in (LibraryMediaType.VIDEO, LibraryMediaType.AUDIO) and (
            bool(self.video_codec or self.audio_codec)
            or self.width is not None or self.height is not None
        )

    @property
    def can_edit(self) -> bool:
        # The catalog is a hint, not proof of stream count or valid timing.
        return (self.can_convert and bool(self.video_codec or self.audio_codec)
                and self.duration is not None and 0.001 <= self.duration <= ((1 << 63) - 1) / 1000)


def library_path_key(path: Path) -> str:
    if not isinstance(path, Path):
        raise ValidationError("Invalid library path.")
    validate_local_path(path)
    windows = PureWindowsPath(path)
    if not windows.is_absolute() or ".." in windows.parts or not windows.name:
        raise ValidationError("Expected an absolute local file path.")
    return str(windows).lower()


def validate_library_entry(entry: LibraryEntry) -> None:
    if not isinstance(entry, LibraryEntry):
        raise ValidationError("Invalid library entry.")
    _ = entry.path_key
    for value in (entry.size, entry.modified_ns):
        if type(value) is not int or not 0 <= value <= 2**63 - 1:
            raise ValidationError("Invalid library file attributes.")
    for value in (entry.width, entry.height):
        if value is not None and (type(value) is not int or not 0 < value <= 2**63 - 1):
            raise ValidationError("Invalid media dimensions.")
    if entry.duration is not None and (
        type(entry.duration) not in (int, float)
        or not 0 <= entry.duration <= 2**63 - 1 or not isfinite(entry.duration)
    ):
        raise ValidationError("Invalid media duration.")
    for value in (entry.format_name, entry.video_codec, entry.audio_codec):
        if value is not None and not isinstance(value, str):
            raise ValidationError("Invalid media description.")
    if type(entry.missing) is not bool:
        raise ValidationError("Invalid missing-file status.")


def entry_from_media(path: Path, info: MediaInfo, *, size: int, modified_ns: int) -> LibraryEntry:
    """Project inspection metadata into the searchable inventory."""
    video = next((stream for stream in info.video_streams if not stream.attached_pic), None)
    audio = next(iter(info.audio_streams), None)
    entry = LibraryEntry(
        path=path, size=size, modified_ns=modified_ns,
        duration=info.format.duration, format_name=info.format.format_name,
        video_codec=video.codec_name if video else None,
        audio_codec=audio.codec_name if audio else None,
        width=video.width if video else None, height=video.height if video else None,
    )
    validate_library_entry(entry)
    return entry


class LibraryAvailability(Enum):
    ALL = "all"
    AVAILABLE = "available"
    MISSING = "missing"


class LibrarySort(Enum):
    NAME = "name"
    PATH = "path"
    SIZE = "size"
    DURATION = "duration"
    MODIFIED = "modified"


MAX_LIBRARY_VALUE = 2**63 - 1


@dataclass(frozen=True)
class LibraryFilters:
    extensions: tuple[str, ...] = ()
    location: str = ""
    codecs: tuple[str, ...] = ()
    min_size: int | None = None
    max_size: int | None = None
    min_duration: float | None = None
    max_duration: float | None = None
    min_modified_ns: int | None = None
    max_modified_ns: int | None = None

    @property
    def active_count(self) -> int:
        return sum((
            bool(self.extensions), bool(self.location), bool(self.codecs),
            self.min_size is not None or self.max_size is not None,
            self.min_duration is not None or self.max_duration is not None,
            self.min_modified_ns is not None or self.max_modified_ns is not None,
        ))


def extension_filter_key(value: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("Enter file extensions such as mp4 or .mkv.")
    token = value.strip().removeprefix(".").casefold()
    if (not token or len(token) > 80
            or any(char in '.\\/<>:"|?*,' or ord(char) < 32 for char in token)):
        raise ValidationError("Enter individual file extensions such as mp4 or .mkv.")
    return "." + token


def codec_filter_key(value: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("Enter codec names such as h264 or aac.")
    token = value.strip().casefold()
    if not token or len(token) > 100 or any(ord(char) < 32 for char in token):
        raise ValidationError("Enter codec names such as h264 or aac.")
    return token


def location_filter_prefix(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("Enter an absolute local folder path.")
    folder = PureWindowsPath(value.strip())
    validate_local_path(Path(str(folder)))
    if not folder.is_absolute() or ".." in folder.parts:
        raise ValidationError("Enter an absolute local folder path, such as C:/Media.")
    # A separator boundary excludes siblings such as MediaBackup.
    return str(folder).casefold().rstrip("\\") + "\\"


def validate_library_filters(filters: LibraryFilters) -> None:
    if not isinstance(filters, LibraryFilters):
        raise ValidationError("Invalid Library filters.")
    for values, key in ((filters.extensions, extension_filter_key), (filters.codecs, codec_filter_key)):
        if not isinstance(values, tuple) or len(values) > 64:
            raise ValidationError("Enter at most 64 values in each file extension or codec filter.")
        for value in values:
            key(value)
    if not isinstance(filters.location, str):
        raise ValidationError("Enter an absolute local folder path.")
    if filters.location:
        location_filter_prefix(filters.location)
    for label, low, high, kinds in (
        ("File size", filters.min_size, filters.max_size, (int,)),
        ("Duration", filters.min_duration, filters.max_duration, (int, float)),
        ("Date modified", filters.min_modified_ns, filters.max_modified_ns, (int,)),
    ):
        for value in (low, high):
            if value is not None and (type(value) not in kinds
                    or not 0 <= value <= MAX_LIBRARY_VALUE or not isfinite(value)):
                raise ValidationError(f"{label} bounds must be non-negative and in range.")
        if low is not None and high is not None and low > high:
            raise ValidationError(f"{label} minimum cannot exceed the maximum.")


@dataclass(frozen=True)
class LibraryQuery:
    search: str = ""
    media_type: LibraryMediaType = LibraryMediaType.ALL
    availability: LibraryAvailability = LibraryAvailability.ALL
    sort: LibrarySort = LibrarySort.NAME
    descending: bool = False
    filters: LibraryFilters = LibraryFilters()


@dataclass(frozen=True)
class LibraryStatistics:
    total: int
    missing: int
    total_bytes: int

    @property
    def available(self) -> int:
        return self.total - self.missing


def validate_library_query(query: LibraryQuery) -> None:
    if not isinstance(query, LibraryQuery) or not (
        isinstance(query.search, str)
        and isinstance(query.media_type, LibraryMediaType)
        and isinstance(query.availability, LibraryAvailability)
        and isinstance(query.sort, LibrarySort)
        and type(query.descending) is bool
    ):
        raise ValidationError("Invalid library query.")
    validate_library_filters(query.filters)
