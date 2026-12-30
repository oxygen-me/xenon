"""Version-independent Library presentation preferences (no Qt dependencies)."""

from dataclasses import dataclass
from enum import StrEnum

from xenon.features.library.domain.models import LibrarySort


class LibraryView(StrEnum):
    LIST = "list"
    DETAILS = "details"
    GRID = "grid"


# Logical column identities are stable across visual reordering.
COLUMN_KEYS = ("name", "type", "duration", "size", "status", "video_codec",
               "audio_codec", "path", "modified")
MIN_COLUMN_WIDTH = 48
MAX_COLUMN_WIDTH = 2000


@dataclass(frozen=True)
class DetailColumn:
    key: str
    width: int
    visible: bool = True


DEFAULT_COLUMNS = (
    DetailColumn("name", 240), DetailColumn("type", 110),
    DetailColumn("duration", 90), DetailColumn("size", 118),
    DetailColumn("status", 105), DetailColumn("video_codec", 105, False),
    DetailColumn("audio_codec", 105, False), DetailColumn("modified", 155),
    DetailColumn("path", 300),
)


@dataclass(frozen=True)
class LibraryPreferences:
    view: LibraryView = LibraryView.LIST
    sort: LibrarySort = LibrarySort.NAME
    descending: bool = False
    thumbnails: bool = False
    columns: tuple[DetailColumn, ...] = DEFAULT_COLUMNS
