"""Application navigation destinations."""

from enum import StrEnum


class PageId(StrEnum):
    HOME = "home"
    DOWNLOAD = "download"
    CONVERT = "convert"
    EDIT = "edit"
    INSPECT = "inspect"
    LIBRARY = "library"
    TASKS = "tasks"
    SETTINGS = "settings"
    TORRENT = "torrent"


_PAGE_LABELS = {
    PageId.HOME: "Home",
    PageId.DOWNLOAD: "Downloads",
    PageId.TORRENT: "Torrents",
    PageId.CONVERT: "Convert",
    PageId.EDIT: "Edit",
    PageId.INSPECT: "Inspect",
    PageId.LIBRARY: "Library",
    PageId.TASKS: "Tasks",
    PageId.SETTINGS: "Settings",
}


def page_label(page_id: PageId) -> str:
    """Presentation label; page IDs remain stable for navigation and icons."""
    return _PAGE_LABELS[page_id]
