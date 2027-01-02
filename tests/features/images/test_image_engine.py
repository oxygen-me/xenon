"""Native Qt image codec and transactional export regressions."""

from dataclasses import replace
import os
import struct
from unittest.mock import Mock, patch
import zlib

import pytest
from PySide6.QtGui import QColor, QImage

from xenon.features.images.domain.models import (
    ColorAdjustment, ImageAdjustments, ImageCrop, ImageExportRequest, ImageSize,
    SpatialAdjustment, StillFormat,
)
from xenon.features.images.execution.codec import available_read_formats, available_write_formats
from xenon.features.images.execution.engine import ImageEngine
from xenon.features.images.execution.render import render_image
from xenon.features.images.execution.service import ImageService
from xenon.shared.errors import FileOperationError, OperationCancelledError, ValidationError
from xenon.shared.files.validation import validate_absolute_local_path
from xenon.shared.tasks.scheduling import TaskCategory


@pytest.fixture
def images(qapp, tmp_path):
    root = tmp_path.resolve()
    guard = patch("xenon.shared.files.validation.validate_local_path") if os.name != "nt" else None
    if guard:
        guard.start()
    try:
        yield ImageEngine(), root
    finally:
        if guard:
            guard.stop()


def source_png(root, *, width=12, height=8):
    path = root / "source.png"
    image = QImage(width, height, QImage.Format.Format_RGBA8888)
    for x in range(width):
        for y in range(height):
            image.setPixelColor(x, y, QColor(x*10, y*10, 30, (x+y)*5))
    image.setText("Comment", "Private synthetic source metadata")
    assert image.save(str(path), "PNG")
    return path


def test_native_png_preview_export_color_and_alpha(images):
    engine, root = images
    path = source_png(root)
    original = path.read_bytes()
    loaded = engine.inspect(path)
    assert loaded.source.size == ImageSize(12, 8)
    assert loaded.source.has_alpha
    adjustment = ImageAdjustments(SpatialAdjustment(ImageCrop(3, 1, 7, 5), 90, True),
                                  ColorAdjustment(brightness=10))
    preview = render_image(loaded, adjustment, lambda: None, preview_edge=1024)
    out = root / "out.png"
    request = ImageExportRequest(loaded.source, out, adjustment)
    progress = []
    result = engine.export(request, on_progress=progress.append)
    assert result.output_size == ImageSize(5, 7)
    assert result.adjustments == adjustment
    assert result.output_bytes == out.stat().st_size
    decoded = QImage(str(out))
    for x in range(5):
        for y in range(7):
            # Crop then rotate clockwise and mirror horizontally transposes.
            sx, sy = 3 + y, 1 + x
            expected = QColor(sx*10+26, sy*10+26, 56, (sx+sy)*5)
            assert decoded.pixelColor(x, y).alpha() == expected.alpha()
            for actual, wanted in zip(decoded.pixelColor(x,y).getRgb()[:3], expected.getRgb()[:3]):
                assert abs(actual - wanted) <= 1
            assert decoded.pixelColor(x, y) == preview.pixelColor(x, y)
    assert not decoded.text("Comment")
    assert path.read_bytes() == original
    assert progress == sorted(progress) and progress[-1] == 95
    assert not list(root.glob(".xenon-edit-*"))
    small = render_image(loaded, ImageAdjustments(SpatialAdjustment(resize=ImageSize(120, 80))),
                         lambda: None, preview_edge=30)
    assert (small.width(), small.height()) == (30, 20)


def test_jpeg_orientation_and_explicit_opaque_background(images):
    engine, root = images
    if StillFormat.JPEG not in available_read_formats() or StillFormat.JPEG not in available_write_formats():
        pytest.skip("JPEG codec is unavailable")
    jpeg = root / "rotated.jpg"
    raw = QImage(16, 8, QImage.Format.Format_RGB32)
    raw.fill(QColor(50, 100, 150))
    assert raw.save(str(jpeg), "JPEG", 95)
    # TIFF IFD0 orientation 6, inserted as a minimal EXIF APP1 segment.
    exif = b"Exif\0\0II" + struct.pack("<HIH", 42, 8, 1) + struct.pack("<HHIHHI", 0x0112, 3, 1, 6, 0, 0)
    data = jpeg.read_bytes()
    jpeg.write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(exif)+2) + exif + data[2:])
    assert engine.inspect(jpeg).source.size == ImageSize(8, 16)
    data = jpeg.read_bytes()
    mpo = root / "multipicture.jpg"
    mpo.write_bytes(data[:2] + b"\xff\xe2\x00\x06MPF\0" + data[2:])
    with pytest.raises(ValidationError, match="Multi-picture"):
        engine.inspect(mpo)

    path = root / "alpha.png"
    transparent = QImage(40, 40, QImage.Format.Format_RGBA8888)
    transparent.fill(QColor(255, 0, 0, 0))
    assert transparent.save(str(path), "PNG")
    source = engine.inspect(path).source
    output = root / "opaque.jpg"
    request = ImageExportRequest(source, output, quality=95)
    with pytest.raises(ValidationError, match="background"):
        engine.export(request)
    assert not output.exists()
    engine.export(replace(request, background=(64, 128, 192)))
    pixel = QImage(str(output)).pixelColor(20, 20)
    assert pixel.alpha() == 255
    for actual, expected in zip(pixel.getRgb()[:3], (64, 128, 192)):
        assert abs(actual-expected) <= 4


def test_reject_animation_disguised_format_and_oversized_dimensions(images):
    engine, root = images
    path = source_png(root)
    raw = path.read_bytes()
    # A real PNG with an APNG marker, even if the plugin only reads frame 0.
    payload = struct.pack(">II", 2, 0)
    chunk = struct.pack(">I", len(payload)) + b"acTL" + payload + struct.pack(">I", zlib.crc32(b"acTL"+payload))
    animated = root / "animated.png"
    animated.write_bytes(raw[:33] + chunk + raw[33:])
    with pytest.raises(ValidationError, match="Animated PNG"):
        engine.inspect(animated)
    wrong = root / "wrong.jpg"
    wrong.write_bytes(raw)
    if StillFormat.JPEG in available_read_formats():
        with pytest.raises(ValidationError, match="JPEG"):
            engine.inspect(wrong)
    gif = root / "source.gif"
    gif.write_bytes(b"GIF89a")
    with pytest.raises(ValidationError, match="still"):
        engine.inspect(gif)
    if StillFormat.WEBP in available_read_formats():
        webp = root / "animated.webp"
        payload = b"VP8X" + struct.pack("<I", 10) + b"\x02" + b"\0"*9
        webp.write_bytes(b"RIFF" + struct.pack("<I", 4+len(payload)) + b"WEBP" + payload)
        with pytest.raises(ValidationError, match="Animated WebP"):
            engine.inspect(webp)

    # Replace IHDR dimensions without allocating the declared image.
    large = root / "large.png"
    ihdr = struct.pack(">II", 10000, 10000) + raw[24:29]
    large.write_bytes(raw[:8] + struct.pack(">I", 13) + b"IHDR" + ihdr
                      + struct.pack(">I", zlib.crc32(b"IHDR"+ihdr)) + raw[33:])
    with pytest.raises(ValidationError):
        engine.inspect(large)


@pytest.mark.parametrize("extension", [".bmp", ".webp"])
def test_optional_encoders_verify_dimensions_and_alpha(images, extension):
    engine, root = images
    fmt = StillFormat(extension[1:])
    if fmt not in available_read_formats() or fmt not in available_write_formats():
        pytest.skip(f"{fmt.value} codec is unavailable")
    path = source_png(root)
    source = engine.inspect(path).source
    out = root / f"export{extension}"
    request = ImageExportRequest(source, out,
        adjustments=ImageAdjustments(SpatialAdjustment(resize=ImageSize(22, 14))),
        background=None if fmt.preserves_alpha else (255, 255, 255))
    result = engine.export(request)
    assert result.output_format is fmt and result.output_size == ImageSize(22, 14)
    decoded = QImage(str(out))
    if fmt.preserves_alpha:
        assert decoded.hasAlphaChannel() and decoded.pixelColor(0,0).alpha() < 255
    else:
        assert decoded.pixelColor(0,0).alpha() == 255


def test_overwrite_cancellation_failed_verification_and_staging(images):
    engine, root = images
    path = source_png(root)
    source = engine.inspect(path).source
    out = root / "existing.png"
    out.write_bytes(b"previous output")
    info = out.stat()
    fingerprint = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    request = ImageExportRequest(source, out, overwrite=True, expected_destination_identity=fingerprint)
    cancelled = False
    def progress(value):
        nonlocal cancelled
        if value >= 85:
            cancelled = True
    with pytest.raises(OperationCancelledError):
        engine.export(request, on_progress=progress, is_cancelled=lambda: cancelled)
    assert out.read_bytes() == b"previous output"
    assert not list(root.glob(".xenon-edit-*"))

    def wrong_image(path, image, fmt, quality):
        with pytest.raises(ValidationError, match="Incomplete editor"):
            validate_absolute_local_path(path)
        replacement = QImage(2, 2, QImage.Format.Format_RGB32)
        replacement.fill(QColor("red"))
        assert replacement.save(str(path), "PNG")
    with patch("xenon.features.images.execution.engine.write_image", side_effect=wrong_image):
        with pytest.raises(FileOperationError, match="dimensions"):
            engine.export(request)
    assert out.read_bytes() == b"previous output"
    assert not list(root.glob(".xenon-edit-*"))

    # A confirmed, unchanged destination can actually be replaced.
    engine.export(request)
    assert QImage(str(out)).size() == QImage(str(path)).size()
    assert not list(root.glob(".xenon-edit-*"))
    # Renew consent for the now-different output.
    existing = out.read_bytes()
    info = out.stat()
    request = replace(request, expected_destination_identity=(
        info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    def alter_source(value):
        if value >= 75:
            path.write_bytes(b"changed")
    with pytest.raises(ValidationError):
        engine.export(request, on_progress=alter_source)
    assert out.read_bytes() == existing
    assert not list(root.glob(".xenon-edit-*"))


def test_image_service_reserves_inputs_outputs_and_processing_category(images):
    engine, root = images
    source = engine.inspect(source_png(root)).source
    task_manager = Mock()
    service = ImageService(engine, task_manager)
    service.inspect(source.path)
    assert task_manager.submit.call_args.kwargs == {"category": TaskCategory.PROBE, "sources": (source.path,)}
    req = ImageExportRequest(source, root / "out.png")
    service.submit(req)
    assert task_manager.submit.call_args.kwargs == {
        "category": TaskCategory.IMAGE_EXPORT, "destination": req.output_path, "sources": (source.path,),
    }
