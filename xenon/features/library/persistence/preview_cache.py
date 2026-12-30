"""Best-effort, bounded, atomic storage of derived PNG previews."""

from collections import OrderedDict
import os
from pathlib import Path
import re
import stat
import struct
from tempfile import NamedTemporaryFile
from threading import Lock
from time import time_ns

from xenon.features.library.domain.previews import MAX_PREVIEW_BYTES, PREVIEW_WIDTH, PREVIEW_HEIGHT


MAX_CACHE_BYTES = 128 * 1024 * 1024
MAX_CACHE_FILES = 1024
MAX_SCAN_ENTRIES = 4096
_NAME = re.compile(r"[0-9a-f]{64}\.png")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _ordinary(info):
    return not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & _REPARSE_POINT


def png_dimensions(data: bytes):
    """Check the PNG header before passing even cached data to an image decoder."""
    if (not isinstance(data, bytes) or not 33 <= len(data) <= MAX_PREVIEW_BYTES
            or data[:8] != b"\x89PNG\r\n\x1a\n" or data[8:16] != b"\x00\x00\x00\rIHDR"):
        return None
    width, height = struct.unpack(">II", data[16:24])
    return (width, height) if 0 < width <= PREVIEW_WIDTH and 0 < height <= PREVIEW_HEIGHT else None


class PreviewCache:
    """Cache failures are misses; never follow links or touch unrelated files."""

    def __init__(self, directory: Path, *, max_bytes=MAX_CACHE_BYTES, max_files=MAX_CACHE_FILES):
        self._directory = directory
        self._max_bytes = max_bytes
        self._max_files = max_files
        self._lock = Lock()
        self._accessed = OrderedDict()

    def _remember_access(self, name):
        self._accessed[name] = time_ns()
        self._accessed.move_to_end(name)
        while len(self._accessed) > max(1, self._max_files):
            self._accessed.popitem(last=False)

    def _directory_ready(self):
        if not self._directory.is_absolute():
            return False
        try:
            for parent in reversed(self._directory.parents):
                info = parent.lstat()
                if not _ordinary(info) or not stat.S_ISDIR(info.st_mode):
                    return False
            self._directory.mkdir(exist_ok=True)
            info = self._directory.lstat()
            return _ordinary(info) and stat.S_ISDIR(info.st_mode)
        except OSError:
            return False

    def _path(self, digest):
        name = f"{digest}.png"
        if not _NAME.fullmatch(name):
            raise ValueError("Invalid preview cache key.")
        return self._directory / name

    def read(self, digest):
        path = self._path(digest)
        with self._lock:
            if not self._directory_ready():
                return None
            try:
                info = path.lstat()
                if not _ordinary(info) or not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PREVIEW_BYTES:
                    return None
                with path.open("rb") as stream:
                    data = stream.read(MAX_PREVIEW_BYTES + 1)
                if not png_dimensions(data):
                    return None
                self._remember_access(path.name)
                try:
                    os.utime(path, None, follow_symlinks=False)
                except (OSError, NotImplementedError):
                    pass
                return data
            except OSError:
                return None

    def _make_room(self, target, size):
        if self._max_files < 1 or size > self._max_bytes:
            return False
        entries = []
        with os.scandir(self._directory) as directory:
            for number, item in enumerate(directory):
                if number >= MAX_SCAN_ENTRIES:
                    return False
                if not _NAME.fullmatch(item.name):
                    # Atomic replacement normally removes these. An interrupted
                    # previous run may leave a private temporary file behind.
                    if item.name.startswith(".preview-") and item.name.endswith(".tmp"):
                        info = item.stat(follow_symlinks=False)
                        if _ordinary(info) and stat.S_ISREG(info.st_mode):
                            (self._directory / item.name).unlink()
                    continue
                info = item.stat(follow_symlinks=False)
                if not _ordinary(info) or not stat.S_ISREG(info.st_mode):
                    if item.name == target.name:
                        return False
                    continue
                if item.name != target.name:
                    entries.append((max(info.st_mtime_ns, self._accessed.get(item.name, 0)),
                                    item.name, info.st_size))
        total = sum(item[2] for item in entries)
        count = len(entries)
        for _, name, old_size in sorted(entries):
            if total + size <= self._max_bytes and count + 1 <= self._max_files:
                break
            (self._directory / name).unlink()
            self._accessed.pop(name, None)
            total -= old_size
            count -= 1
        return total + size <= self._max_bytes and count + 1 <= self._max_files

    def write(self, digest, data):
        if not png_dimensions(data):
            return False
        path = self._path(digest)
        temporary = None
        with self._lock:
            if not self._directory_ready():
                return False
            try:
                if not self._make_room(path, len(data)):
                    return False
                with NamedTemporaryFile(mode="wb", dir=self._directory, prefix=".preview-",
                                        suffix=".tmp", delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(data)
                os.replace(temporary, path)
                self._remember_access(path.name)
                return True
            except OSError:
                return False
            finally:
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
