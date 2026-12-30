"""Disposable preview key and disk cache regressions independent of Qt."""

from dataclasses import replace
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.features.library.domain.models import LibraryEntry
from xenon.features.library.domain.previews import MAX_PREVIEW_BYTES, preview_key
from xenon.features.library.persistence.preview_cache import PreviewCache, png_dimensions


def png_header(width=32, height=32, length=64):
    # Cache tests exercise bounded headers and atomic files, not image decoding.
    return (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)
            + b"\x00" * (length - 24))


class TestPreviewKeys(unittest.TestCase):
    def test_canonical_key_and_recipe_identity(self):
        entry = LibraryEntry(Path(r"C:\Media\Sample.mp4"), 100, 200, duration=20)
        key = preview_key(entry)
        self.assertIsNotNone(key)
        self.assertEqual(key, preview_key(replace(entry, path=Path(r"c:\media\SAMPLE.MP4"))))
        for changed in (replace(entry, size=101), replace(entry, modified_ns=201),
                        replace(entry, duration=21), replace(entry, path=Path(r"C:\Other\Sample.mp4"))):
            self.assertNotEqual(key.digest(1, 2), preview_key(changed).digest(1, 2))
        self.assertNotEqual(key.digest(1, 2), key.digest(1, 3))

    def test_ineligible_entries(self):
        for suffix in (".dll", ".txt", ".py", ".svg", ".xyz"):
            self.assertIsNone(preview_key(LibraryEntry(Path(fr"C:\Media\file{suffix}"), 1, 2)))
        self.assertIsNone(preview_key(LibraryEntry(Path(r"C:\Media\missing.mp3"), 1, 2, missing=True)))
        self.assertIsNotNone(preview_key(LibraryEntry(Path(r"C:\Media\image.png"), 1, 2)))


class TestPreviewCache(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "previews"
        self.cache = PreviewCache(self.directory, max_bytes=128, max_files=2)
        self.keys = ("a" * 64, "b" * 64, "c" * 64)

    def test_bounds_and_access_eviction(self):
        data = png_header()
        first, second, third = self.keys
        self.assertTrue(self.cache.write(first, data))
        self.assertTrue(self.cache.write(second, data))
        # Ensure deterministic timestamp ordering across filesystems.
        os.utime(self.directory / f"{first}.png", (1, 1))
        os.utime(self.directory / f"{second}.png", (2, 2))
        self.cache = PreviewCache(self.directory, max_bytes=128, max_files=2)
        self.assertEqual(self.cache.read(first), data)
        self.assertTrue(self.cache.write(third, data))
        self.assertIsNone(self.cache.read(second))
        self.assertEqual(self.cache.read(first), data)
        self.assertEqual(self.cache.read(third), data)
        self.assertLessEqual(sum(p.stat().st_size for p in self.directory.glob("*.png")), 128)
        self.assertLessEqual(len(list(self.directory.glob("*.png"))), 2)

    def test_invalid_headers_and_partial_write(self):
        first, *_ = self.keys
        for data in (b"invalid", png_header(width=99999), png_header(height=0),
                     png_header(length=MAX_PREVIEW_BYTES + 1)):
            self.assertIsNone(png_dimensions(data))
            self.assertFalse(self.cache.write(first, data))
        self.assertTrue(self.cache.write(first, png_header()))
        original = (self.directory / f"{first}.png").read_bytes()
        with patch("xenon.features.library.persistence.preview_cache.os.replace", side_effect=OSError("denied")):
            self.assertFalse(self.cache.write(first, png_header(64, 64)))
        self.assertEqual(self.cache.read(first), original)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_corrupt_entry_and_unrelated_file(self):
        self.directory.mkdir()
        key = self.keys[0]
        (self.directory / f"{key}.png").write_bytes(b"broken")
        unrelated = self.directory / "important.txt"
        unrelated.write_text("leave me alone", encoding="utf-8")
        stale = self.directory / ".preview-interrupted.tmp"
        stale.write_bytes(b"partial preview")
        self.assertIsNone(self.cache.read(key))
        self.assertTrue(self.cache.write(key, png_header()))
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "leave me alone")
        self.assertFalse(stale.exists())

    def test_cache_directory_failure_is_nonfatal(self):
        self.directory.write_text("not a directory", encoding="utf-8")
        self.assertIsNone(self.cache.read(self.keys[0]))
        self.assertFalse(self.cache.write(self.keys[0], png_header()))
