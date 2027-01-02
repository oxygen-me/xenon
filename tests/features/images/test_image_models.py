"""Image geometry, color transforms and safe destination contracts."""

from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.features.images.domain.color import ColorProcessor
from xenon.features.images.domain.models import (
    ColorAdjustment, ImageAdjustments, ImageCrop, ImageExportRequest, ImageSize,
    ImageSource, SpatialAdjustment, StillFormat, adjusted_size,
)
from xenon.features.images.validation.request import validate_image_request
from xenon.shared.errors import ValidationError
from xenon.shared.files.identity import capture_source_identity


class TestImageModels(unittest.TestCase):
    def test_geometry_order_and_bounds(self):
        size = ImageSize(80, 48)
        adjustment = SpatialAdjustment(ImageCrop(3, 5, 21, 29), 90, True)
        self.assertEqual(adjusted_size(size, adjustment), ImageSize(29, 21))
        self.assertEqual(adjusted_size(size, replace(adjustment, resize=ImageSize(16, 8))), ImageSize(16, 8))
        for factory in (lambda: ImageSize(0, 1), lambda: ImageSize(8000, 8000),
                        lambda: ImageSize(True, 15), lambda: ImageSize(16385, 1),
                        lambda: ImageCrop(-1, 0, 2, 2), lambda: SpatialAdjustment(rotation=45),
                        lambda: SpatialAdjustment(flip_vertical=1),
                        lambda: adjusted_size(size, SpatialAdjustment(ImageCrop(75, 0, 8, 8), resize=ImageSize(1, 1))),
                        lambda: ColorAdjustment(exposure=301), lambda: ColorAdjustment(hue=181),
                        lambda: ColorAdjustment(red=-1), lambda: ColorAdjustment(contrast=True)):
            with self.subTest(factory=factory), self.assertRaises(ValidationError):
                factory()

    def test_rgb_color_settings_preserve_alpha_and_original(self):
        original = bytes((128, 64, 32, 70, 120, 120, 120, 0))
        self.assertEqual(ColorProcessor(ColorAdjustment()).apply(original), original)
        brighter = ColorProcessor(ColorAdjustment(brightness=10)).apply(original)
        self.assertEqual(brighter[3::4], original[3::4])
        self.assertEqual(brighter[:3], bytes((154, 90, 58)))
        exposure = ColorProcessor(ColorAdjustment(exposure=100)).apply(original)
        self.assertAlmostEqual(exposure[0], 176, delta=1)
        self.assertEqual(ColorProcessor(ColorAdjustment(red=0)).apply(original)[:4], bytes((0, 64, 32, 70)))
        gray = ColorProcessor(ColorAdjustment(saturation=0)).apply(original)
        self.assertTrue(max(gray[:3]) - min(gray[:3]) <= 1)
        hue = ColorProcessor(ColorAdjustment(hue=120, saturation=100)).apply(original)
        self.assertNotEqual(hue[:3], original[:3])
        self.assertEqual(hue[3::4], original[3::4])
        self.assertTrue(all(abs(value-120) <= 1 for value in hue[4:7]))
        self.assertEqual(original, bytes((128, 64, 32, 70, 120, 120, 120, 0)))

    def test_extreme_chroma_lookup_is_bounded(self):
        values = bytes((0, 0, 0, 0, 255, 255, 255, 255, 255, 0, 0, 120, 0, 255, 255, 50))
        for hue in range(-180, 181, 15):
            for saturation in (0, 100, 200):
                with self.subTest(hue=hue, saturation=saturation):
                    output = ColorProcessor(ColorAdjustment(hue=hue, saturation=saturation)).apply(values)
                    self.assertEqual(len(output), len(values))
                    self.assertEqual(output[3::4], values[3::4])

    def test_image_request_checks_alpha_and_explicit_replacement(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            guard = patch("xenon.shared.files.validation.validate_local_path") if os.name != "nt" else None
            if guard:
                guard.start()
                self.addCleanup(guard.stop)
            source_path = root / "image.png"
            source_path.write_bytes(b"synthetic")
            source = ImageSource(capture_source_identity(source_path), StillFormat.PNG, ImageSize(80, 48), True)
            request = ImageExportRequest(source, root / "out.png")
            validate_image_request(request)
            jpeg = replace(request, output_path=root / "out.jpg")
            validate_image_request(replace(jpeg, background=(255, 255, 255)))
            for invalid in (jpeg, replace(request, background=(0, 0, 0)),
                            replace(jpeg, background=(0, True, 0)), replace(request, quality=0),
                            replace(request, output_path=source_path),
                            replace(request, output_path=root / "out.gif"),
                            replace(request, overwrite=True)):
                with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                    validate_image_request(invalid)
            request.output_path.write_bytes(b"existing")
            info = request.output_path.stat()
            fingerprint = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            approved = replace(request, overwrite=True, expected_destination_identity=fingerprint)
            validate_image_request(approved)
            request.output_path.write_bytes(b"changed")
            with self.assertRaises(ValidationError):
                validate_image_request(approved)
            source_path.write_bytes(b"changed original")
            with self.assertRaises(ValidationError):
                validate_image_request(replace(request, output_path=root / "new.png"))
