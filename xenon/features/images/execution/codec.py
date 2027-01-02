"""Use Qt's bounded still codecs; never implicitly decode animated or vector media."""

from dataclasses import dataclass
import os
from pathlib import Path
import stat

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice
from PySide6.QtGui import QColorSpace, QImage, QImageReader, QImageWriter

from xenon.features.images.domain.models import (
    ImageSize, ImageSource, MAX_ENCODED_BYTES, STILL_FORMATS, StillFormat,
)
from xenon.shared.errors import FileOperationError, ValidationError
from xenon.shared.files.identity import SourceIdentity, identity_from_stat, verify_source_identity


@dataclass(frozen=True)
class LoadedImage:
    """Worker result: immutable source inspection and oriented sRGB pixels."""

    source: ImageSource
    image: QImage


def _read_file(path: Path, expected: SourceIdentity, check):
    """Read a bounded ordinary source through one file descriptor; check identity."""
    if not 0 < expected.size <= MAX_ENCODED_BYTES:
        raise ValidationError("Encoded images must be no larger than 128 MiB.")
    parts = []
    remaining = expected.size
    try:
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or identity_from_stat(path, before) != expected:
                raise ValidationError("The image source changed before opening.")
            while remaining:
                check()
                part = handle.read(min(remaining, 1024 * 1024))
                if not part:
                    raise ValidationError("The image source changed while reading.")
                parts.append(part)
                remaining -= len(part)
            if handle.read(1) or identity_from_stat(path, os.fstat(handle.fileno())) != expected:
                raise ValidationError("The image source changed while reading.")
    except OSError as error:
        raise FileOperationError("Unable to read the image file.") from error
    check()
    return b"".join(parts)


def _guard_png(data, check):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("The file does not contain a PNG image.")
    cursor = 8
    for index in range(100_000):
        if index % 1024 == 0:
            check()
        if cursor + 12 > len(data):
            break
        size = int.from_bytes(data[cursor:cursor+4], "big")
        kind = data[cursor+4:cursor+8]
        end = cursor + size + 12
        if end > len(data):
            break
        if kind in (b"acTL", b"fcTL", b"fdAT"):
            raise ValidationError("Animated PNG is not supported by still-image editing.")
        if kind == b"IEND" and size == 0:
            return
        cursor = end
    raise ValidationError("The PNG has an invalid or excessive chunk structure.")


def _guard_webp(data, check):
    if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValidationError("The file does not contain a WebP image.")
    end = int.from_bytes(data[4:8], "little") + 8
    if end > len(data) or end < 12:
        raise ValidationError("The WebP container is incomplete.")
    cursor = 12
    for index in range(100_000):
        if cursor == end:
            return
        if index % 1024 == 0:
            check()
        if cursor + 8 > end:
            break
        kind = data[cursor:cursor+4]
        size = int.from_bytes(data[cursor+4:cursor+8], "little")
        next_chunk = cursor + 8 + size + (size & 1)
        if next_chunk > end:
            break
        if kind in (b"ANIM", b"ANMF") or (kind == b"VP8X" and size >= 1 and data[cursor+8] & 0x02):
            raise ValidationError("Animated WebP is not supported by still-image editing.")
        cursor = next_chunk
    raise ValidationError("The WebP has an invalid or excessive chunk structure.")


def _guard_jpeg(data, check):
    """Reject multi-picture JPEG containers before Qt can select frame zero."""
    if not data.startswith(b"\xff\xd8\xff"):
        raise ValidationError("The file does not contain a JPEG image.")
    cursor = 2
    for index in range(100_000):
        if index % 1024 == 0:
            check()
        if cursor + 1 >= len(data) or data[cursor] != 0xff:
            break
        # Marker fill bytes are legal.
        while cursor < len(data) and data[cursor] == 0xff:
            cursor += 1
            if cursor % 4096 == 0:
                check()
        if cursor == len(data):
            break
        marker = data[cursor]
        cursor += 1
        if marker in (0xda, 0xd9):  # Start of scan or end of image.
            return
        if marker == 0x01 or 0xd0 <= marker <= 0xd7:
            continue
        if cursor + 2 > len(data):
            break
        size = int.from_bytes(data[cursor:cursor+2], "big")
        if size < 2 or cursor + size > len(data):
            break
        if marker == 0xe2 and size >= 6 and data[cursor+2:cursor+6] == b"MPF\0":
            raise ValidationError("Multi-picture JPEG is not supported by still-image editing.")
        cursor += size
    raise ValidationError("The JPEG has an invalid or excessive header structure.")


def _guard_format(data: bytes, fmt: StillFormat, check):
    if fmt is StillFormat.PNG:
        _guard_png(data, check)
    elif fmt is StillFormat.WEBP:
        _guard_webp(data, check)
    elif fmt is StillFormat.JPEG:
        _guard_jpeg(data, check)
    elif fmt is StillFormat.BMP:
        if not data.startswith(b"BM"):
            raise ValidationError("The file does not contain a BMP image.")
    else:
        raise ValidationError("Unsupported image format.")


def _available(formats):
    names = {bytes(item).lower() for item in formats}
    return tuple(fmt for fmt in StillFormat if fmt.value.encode("ascii") in names
                 or (fmt is StillFormat.JPEG and b"jpg" in names))


def available_read_formats():
    return _available(QImageReader.supportedImageFormats())


def available_write_formats():
    return _available(QImageWriter.supportedImageFormats())


def srgb_space():
    return QColorSpace(QColorSpace.NamedColorSpace.SRgb)


def _decode(data: bytes, fmt: StillFormat, check) -> QImage:
    """Preflight exact container and dimensions before requesting pixels."""
    if fmt not in available_read_formats():
        raise ValidationError(f"The {fmt.value.upper()} image decoder is unavailable.")
    _guard_format(data, fmt, check)
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        raise FileOperationError("Unable to open the image decoder buffer.")
    reader = QImageReader(buffer, QByteArray(fmt.value.encode("ascii")))
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    if not reader.canRead():
        raise ValidationError(f"Unable to read the selected image: {reader.errorString()}")
    dimensions = reader.size()
    ImageSize(dimensions.width(), dimensions.height())
    if reader.imageCount() not in (0, 1):
        raise ValidationError("Only a single still image is supported.")
    check()
    image = reader.read()
    if image.isNull():
        raise ValidationError(f"Unable to decode the image: {reader.errorString()}")
    ImageSize(image.width(), image.height())
    check()
    target = srgb_space()
    if image.colorSpace().isValid():
        if image.colorSpace() != target:
            image = image.convertedToColorSpace(target)
    else:
        image.setColorSpace(target)
    if image.isNull():
        raise FileOperationError("Unable to normalize the image color space.")
    return image


def load_image(identity: SourceIdentity, check) -> LoadedImage:
    verify_source_identity(identity)
    fmt = STILL_FORMATS.get(identity.path.suffix.casefold())
    if fmt is None:
        raise ValidationError("Choose a still PNG, JPEG, WebP or BMP image.")
    data = _read_file(identity.path, identity, check)
    image = _decode(data, fmt, check)
    verify_source_identity(identity)
    source = ImageSource(identity, fmt, ImageSize(image.width(), image.height()), image.hasAlphaChannel())
    return LoadedImage(source, image)


def write_image(path: Path, image: QImage, fmt: StillFormat, quality: int):
    if fmt not in available_write_formats():
        raise ValidationError(f"The {fmt.value.upper()} image encoder is unavailable.")
    file = QFile(str(path))
    # The transaction's private stage must be created exclusively.
    if not file.open(QIODevice.OpenModeFlag.WriteOnly | QIODevice.OpenModeFlag.NewOnly):
        raise FileOperationError("Unable to create the staged image.")
    try:
        writer = QImageWriter(file, QByteArray(fmt.value.encode("ascii")))
        if fmt in (StillFormat.JPEG, StillFormat.WEBP):
            writer.setQuality(quality)
        if not writer.write(image):
            raise FileOperationError(f"Unable to encode the image: {writer.errorString()}")
        if not file.flush():
            raise FileOperationError("Unable to flush the staged image.")
    finally:
        file.close()


def decode_staged(path: Path, fingerprint, fmt: StillFormat, check) -> QImage:
    # The transaction already checked this internal path and binds the
    # exact staged identity again after decoding; user paths cannot use it.
    identity = SourceIdentity(path, *fingerprint)
    return _decode(_read_file(path, identity, check), fmt, check)
