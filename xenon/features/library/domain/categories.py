"""File categories shared by catalog discovery, queries and presentation."""

from enum import Enum
from pathlib import Path, PureWindowsPath

from xenon.shared.media.extensions import (
    VIDEO_EXTENSIONS as _VIDEO_EXTENSIONS,
    AUDIO_EXTENSIONS as _AUDIO_EXTENSIONS,
    IMAGE_PROBE_EXTENSIONS as _IMAGE_PROBE_EXTENSIONS,
    IMAGE_EXTENSIONS, AMBIGUOUS_MEDIA_EXTENSIONS,
)


class LibraryMediaType(Enum):
    ALL = "all"
    VIDEO = "video"
    AUDIO = "audio"
    IMAGE = "image"
    SUBTITLE = "subtitle"
    DOCUMENT = "document"
    CODE = "code"
    ARCHIVE = "archive"
    BINARY = "binary"
    UNKNOWN = "unknown"


MEDIA_EXTENSIONS = _VIDEO_EXTENSIONS | _AUDIO_EXTENSIONS | _IMAGE_PROBE_EXTENSIONS


_CATEGORY_EXTENSIONS = {
    LibraryMediaType.VIDEO: _VIDEO_EXTENSIONS - AMBIGUOUS_MEDIA_EXTENSIONS,
    LibraryMediaType.AUDIO: _AUDIO_EXTENSIONS,
    LibraryMediaType.IMAGE: IMAGE_EXTENSIONS,
    LibraryMediaType.SUBTITLE: frozenset(
        ".srt .ass .ssa .vtt .sub .sup .smi .ttml .lrc".split()
    ),
    LibraryMediaType.DOCUMENT: frozenset(
        ".txt .md .pdf .doc .docx .rtf .odt .xls .xlsx .csv .ppt .pptx .epub .nfo".split()
    ),
    LibraryMediaType.CODE: frozenset(
        ".py .pyw .c .cpp .cc .h .hpp .cs .java .js .jsx .tsx .rs .go .rb "
        ".php .swift .kt .lua .sh .bat .cmd .ps1 .html .css .json .xml .yaml "
        ".yml .toml .ini .sql .ipynb".split()
    ),
    LibraryMediaType.ARCHIVE: frozenset(
        ".zip .7z .rar .tar .gz .bz2 .xz .tgz .zst .cab .iso".split()
    ),
    LibraryMediaType.BINARY: frozenset(
        ".dll .exe .msi .sys .ocx .scr .com .bin .dat .lib .obj .pyd .so .dylib".split()
    ),
}

_EXTENSION_CATEGORY = {
    extension: category
    for category, extensions in _CATEGORY_EXTENSIONS.items()
    for extension in extensions
}

# Version-1 records have no attached-picture flag. Recognize typical embedded
# artwork codecs in audio-named files without modifying their stored metadata.
_STILL_CODECS = frozenset(
    "mjpeg mjpegb jpeg2000 png apng bmp gif tiff webp".split()
)


def extension_category(path: str | Path) -> LibraryMediaType:
    return _EXTENSION_CATEGORY.get(
        PureWindowsPath(path).suffix.casefold(), LibraryMediaType.UNKNOWN
    )


def file_category(
    path: str | Path,
    video_codec: str | None = None,
    audio_codec: str | None = None,
    width: int | None = None,
    height: int | None = None,
) -> LibraryMediaType:
    """Resolve the semantic type from the suffix and stored media information.

    The same function is used for SQL filtering and display. Known non-media
    types and still images retain their category; probed streams distinguish
    ambiguous media containers and media with unfamiliar extensions.
    """
    category = extension_category(path)
    if category not in (
        LibraryMediaType.VIDEO, LibraryMediaType.AUDIO, LibraryMediaType.UNKNOWN
    ):
        return category

    video = bool(video_codec) or width is not None or height is not None
    if video:
        if (
            category is LibraryMediaType.AUDIO
            and audio_codec
            and (not video_codec or video_codec.casefold() in _STILL_CODECS)
        ):
            return LibraryMediaType.AUDIO
        return LibraryMediaType.VIDEO
    if audio_codec:
        return LibraryMediaType.AUDIO
    return category
