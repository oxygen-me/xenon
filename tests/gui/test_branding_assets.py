"""Validate independent branding masters and the packaged ICO without Qt."""

import struct
import unittest
from xml.etree import ElementTree

from tests._paths import REPOSITORY_ROOT


ASSETS = REPOSITORY_ROOT / "xenon" / "assets"
SIZES = {16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 128, 256}
SVG = "{http://www.w3.org/2000/svg}"


class TestBrandingAssets(unittest.TestCase):
    def test_branding_masters_share_identical_lettermark_paths(self):
        roots = [ElementTree.parse(ASSETS / name).getroot() for name in (
            "xenon-lettermark.svg", "xenon-wordmark.svg", "xenon-icon.svg",
        )]
        marks = [root.find(f"{SVG}path[@id='lettermark']") for root in roots]
        for root, mark in zip(roots, marks):
            self.assertIsNotNone(mark)
            self.assertEqual(mark.attrib["d"], marks[0].attrib["d"])
            self.assertEqual(mark.attrib["fill"], "#ffffff")
            self.assertFalse(root.findall(f".//{SVG}image"))
            self.assertFalse(root.findall(f".//{SVG}text"))
        backing = roots[-1].find(f"{SVG}path[@id='backing']")
        self.assertIsNotNone(backing)
        self.assertEqual(backing.attrib["fill"], "#000000")

    def test_ico_contains_all_expected_32_bit_png_frames(self):
        data = (ASSETS / "xenon.ico").read_bytes()
        self.assertEqual(struct.unpack_from("<HHH", data), (0, 1, len(SIZES)))
        embedded = set()
        for index in range(len(SIZES)):
            width, height, _, _, _, bits, length, offset = struct.unpack_from(
                "<BBBBHHII", data, 6 + index * 16,
            )
            width, height = width or 256, height or 256
            self.assertEqual(width, height)
            self.assertEqual(bits, 32)
            self.assertNotIn(width, embedded)
            embedded.add(width)
            self.assertGreaterEqual(offset, 6 + 16 * len(SIZES))
            self.assertLessEqual(offset + length, len(data))
            frame = data[offset:offset + length]
            self.assertEqual(frame[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(frame[12:16], b"IHDR")
            self.assertEqual(struct.unpack_from(">II", frame, 16), (width, height))
            self.assertEqual(frame[24:26], bytes((8, 6)))  # RGBA pixels
        self.assertEqual(embedded, SIZES)


if __name__ == "__main__":
    unittest.main()
