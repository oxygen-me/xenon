"""Generate bounded silent previews from verified local Library sources."""

import json
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from xenon.features.library.application.scanning import inspect_path
from xenon.features.library.domain.models import LibraryMediaType
from xenon.features.library.domain.previews import (
    IMAGE_FORMATS, MAX_PREVIEW_BYTES, PREVIEW_HEIGHT, PREVIEW_WIDTH,
)
from xenon.features.library.persistence.preview_cache import png_dimensions
from xenon.shared.errors import OperationCancelledError, XenonError


MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000
PREVIEW_TIMEOUT = 8
# Exclude playlist/concat/network and image-sequence demuxers. The source must
# be an ordinary indexed file, and FFmpeg may use only the local file protocol.
MEDIA_DEMUXERS = (
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,asf,flv,ogg,"
    "mp3,wav,flac,aac,aiff,ac3,eac3,caf,ape,wv,tta,amr,au,rm,ivf,dsf,loas,"
    "h264,hevc,m4v,mpegvideo,vc1"
)


def _run_managed(command, **kwargs):
    # Keep the native Windows process adapter out of portable unit tests.
    from xenon.infrastructure.processes.capture import run_managed
    return run_managed(command, **kwargs)


def _check(cancelled):
    if cancelled():
        raise OperationCancelledError("Library preview cancelled.")


def _signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _bounded(image):
    if image.isNull():
        return None
    if image.width() > PREVIEW_WIDTH or image.height() > PREVIEW_HEIGHT:
        image = image.scaled(PREVIEW_WIDTH, PREVIEW_HEIGHT,
                             Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return None if image.isNull() else image


def _decode_png(data):
    if not png_dimensions(data):
        return None
    return _bounded(QImage.fromData(data, "PNG"))


def _encode_png(image):
    data = QByteArray()
    buffer = QBuffer(data)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        return None
    try:
        if not image.save(buffer, "PNG"):
            return None
    finally:
        buffer.close()
    value = bytes(data)
    return value if png_dimensions(value) else None


def _read_image(entry):
    if entry.size > MAX_IMAGE_BYTES:
        return None
    fmt = IMAGE_FORMATS.get(entry.path.suffix.casefold())
    if not fmt:
        return None
    reader = QImageReader(str(entry.path), QByteArray(fmt.encode("ascii")))
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.isEmpty() or size.width() * size.height() > MAX_IMAGE_PIXELS:
        return None
    if size.width() > PREVIEW_WIDTH or size.height() > PREVIEW_HEIGHT:
        reader.setScaledSize(size.scaled(QSize(PREVIEW_WIDTH, PREVIEW_HEIGHT),
                                         Qt.AspectRatioMode.KeepAspectRatio))
    return _bounded(reader.read())


def _input_options(path):
    return ["-protocol_whitelist", "file", "-format_whitelist", MEDIA_DEMUXERS,
            "-probesize", "8388608", "-analyzeduration", "3000000",
            "-max_streams", "64", "-i", str(path)]


def _artwork_stream(entry, tools, run, cancelled):
    if tools.ffprobe is None:
        return None
    command = [
        str(tools.ffprobe), "-v", "error", "-max_alloc", "67108864",
        "-select_streams", "v", "-show_entries", "stream=index:stream_disposition=attached_pic",
        "-of", "json", *_input_options(entry.path),
    ]
    result = run(command, timeout=PREVIEW_TIMEOUT, is_cancelled=cancelled)
    if result.returncode:
        return None
    try:
        streams = json.loads(result.stdout).get("streams", [])
        for stream in streams:
            index = stream.get("index")
            if (type(index) is int and 0 <= index < 64
                    and stream.get("disposition", {}).get("attached_pic") == 1):
                return f"0:{index}"
    except (ValueError, TypeError, AttributeError):
        return None
    return None


def ffmpeg_preview_command(entry, tools, output, stream, seek=0.0):
    command = [str(tools.ffmpeg), "-hide_banner", "-nostdin", "-loglevel", "error",
               "-max_alloc", "67108864", "-threads", "1", "-filter_threads", "1",
               "-max_pixels", str(MAX_IMAGE_PIXELS)]
    if seek > 0:
        command.extend(("-ss", f"{seek:.3f}"))
    command.extend(_input_options(entry.path))
    command.extend((
        "-map", stream, "-frames:v", "1", "-an", "-sn", "-dn",
        "-map_metadata", "-1", "-map_chapters", "-1",
        "-vf", f"scale={PREVIEW_WIDTH}:{PREVIEW_HEIGHT}:force_original_aspect_ratio=decrease,setsar=1",
        "-c:v", "png", "-pix_fmt", "rgba", "-threads", "1",
        "-f", "image2", "-update", "1", "-fs", str(MAX_PREVIEW_BYTES), "-y", str(output),
    ))
    return command


def _read_media(entry, tools, run, cancelled):
    if tools.ffmpeg is None:
        return None
    if entry.category is LibraryMediaType.AUDIO:
        stream = _artwork_stream(entry, tools, run, cancelled)
        if stream is None:
            return None
        seeks = (0.0,)
    else:
        stream = "0:V:0"  # exclude attached pictures from video frames
        seek = min(entry.duration * 0.1, 30.0) if entry.duration and entry.duration > 1 else 0.0
        seeks = (seek, 0.0) if seek > 0 else (0.0,)
    with TemporaryDirectory(prefix="xenon-library-preview-") as directory:
        output = Path(directory) / "preview.png"
        for seek in seeks:
            _check(cancelled)
            output.unlink(missing_ok=True)
            result = run(ffmpeg_preview_command(entry, tools, output, stream, seek),
                         timeout=PREVIEW_TIMEOUT, is_cancelled=cancelled)
            _check(cancelled)
            if result.returncode or not output.is_file():
                continue
            with output.open("rb") as file:
                image = _decode_png(file.read(MAX_PREVIEW_BYTES + 1))
            if image is not None:
                return image
    return None


class PreviewGenerator:
    """Run in a bounded worker; return QImage, never a GUI-thread QPixmap."""

    def __init__(self, cache, *, run=None, inspect_source=inspect_path):
        self._cache = cache
        self._run = run or _run_managed
        self._inspect_source = inspect_source

    def _verify(self, entry):
        info = self._inspect_source(entry.path)
        if not stat.S_ISREG(info.st_mode) or (info.st_size, info.st_mtime_ns) != (entry.size, entry.modified_ns):
            return None
        return _signature(info)

    def __call__(self, entry, key, tools, cancelled):
        try:
            _check(cancelled)
            if (entry.missing or key.category is not entry.category
                    or key.size != entry.size or key.modified_ns != entry.modified_ns
                    or entry.category not in (LibraryMediaType.IMAGE, LibraryMediaType.VIDEO, LibraryMediaType.AUDIO)):
                return None
            before = self._verify(entry)
            if before is None:
                return None
            digest = key.digest(before[0], before[1])
            data = self._cache.read(digest)
            _check(cancelled)
            image = _decode_png(data) if data is not None else None
            cached = image is not None
            if image is None:
                image = (_read_image(entry) if entry.category is LibraryMediaType.IMAGE
                         else _read_media(entry, tools, self._run, cancelled))
            _check(cancelled)
            if image is None or self._verify(entry) != before:
                return None
            if not cached:
                encoded = _encode_png(image)
                if encoded is not None:
                    self._cache.write(digest, encoded)
            _check(cancelled)
            return image if self._verify(entry) == before else None
        except OperationCancelledError:
            raise
        except (OSError, XenonError, subprocess.TimeoutExpired, ValueError):
            return None
