"""Stable identity and bounds for disposable Library previews."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from xenon.features.library.domain.models import LibraryEntry, LibraryMediaType, library_path_key


PREVIEW_VERSION = 1
PREVIEW_WIDTH = 256
PREVIEW_HEIGHT = 160
MAX_PREVIEW_BYTES = 512 * 1024
MAX_VISIBLE_PREVIEWS = 128

# Only ordinary local raster formats are passed to an image decoder.
IMAGE_FORMATS = {
    ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif",
    ".webp": "webp", ".bmp": "bmp", ".ico": "ico", ".tif": "tiff", ".tiff": "tiff",
}


@dataclass(frozen=True)
class PreviewKey:
    path_key: str
    size: int
    modified_ns: int
    category: LibraryMediaType
    duration: float | None

    def digest(self, device: int, inode: int) -> str:
        payload = (PREVIEW_VERSION, self.path_key, self.size, self.modified_ns,
                   self.category.value, self.duration, device, inode)
        return sha256(json.dumps(payload, ensure_ascii=True).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PreviewTools:
    ffmpeg: Path | None = None
    ffprobe: Path | None = None


def preview_key(entry: LibraryEntry) -> PreviewKey | None:
    if entry.missing:
        return None
    category = entry.category
    if category is LibraryMediaType.IMAGE:
        if entry.path.suffix.casefold() not in IMAGE_FORMATS:
            return None
    elif category not in (LibraryMediaType.VIDEO, LibraryMediaType.AUDIO):
        return None
    return PreviewKey(library_path_key(entry.path), entry.size, entry.modified_ns,
                      category, entry.duration)
