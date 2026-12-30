"""Pure protocol/argument validation; no Qt or torrent session required."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from xenon.shared.errors import ValidationError
from xenon.application.launch.request import (
    LaunchRequest, MAX_FRAME, MAX_SOURCE, decode_request, encode_request,
    parse_launch_arguments, server_name,
)


MAGNET = "magnet:?xt=urn:btih:" + "a" * 40


class TestLaunchRequest(unittest.TestCase):
    def test_normal_activation(self):
        self.assertEqual(parse_launch_arguments([]), LaunchRequest())
        self.assertEqual(decode_request(encode_request(LaunchRequest())), LaunchRequest())

    def test_magnet_argument(self):
        self.assertEqual(parse_launch_arguments(["--open", MAGNET]), LaunchRequest(MAGNET))
        self.assertEqual(parse_launch_arguments([MAGNET]), LaunchRequest(MAGNET))

    def test_valid_magnet_round_trip(self):
        request = LaunchRequest(MAGNET + "&dn=example%20test")
        self.assertEqual(decode_request(encode_request(request)), request)

    def test_malformed_magnet_rejected(self):
        with self.assertRaises(ValidationError):
            parse_launch_arguments(["--open", "magnet:?xt=invalid"])

    def test_reject_duplicate_conflicting_magnet_hashes(self):
        with self.assertRaises(ValidationError):
            parse_launch_arguments([MAGNET + "&xt=urn:btih:" + "b" * 40])

    def test_unknown_switches_and_extra_arguments(self):
        for arguments in (["--open"], ["--open", MAGNET, "--other"],
                          ["--unknown"], ["-platform", "offscreen"], [MAGNET, MAGNET]):
            with self.subTest(arguments=arguments), self.assertRaises(ValidationError):
                parse_launch_arguments(arguments)

    def test_unsupported_sources(self):
        for value in ("x.exe", "http://example.invalid/x.torrent", "file:///x.torrent",
                      r"\\server\share\x.torrent", r"\\?\C:\x.torrent",
                      r"C:x.torrent", "bad\x00.torrent", "NUL.torrent", "x.torrent:stream"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_launch_arguments(["--open", value])

    def test_source_limit(self):
        with self.assertRaises(ValidationError):
            parse_launch_arguments([MAGNET + "&dn=" + "x" * MAX_SOURCE])

    def test_frame_size_limit(self):
        with self.assertRaises(ValidationError):
            decode_request(b"x" * MAX_FRAME + b"\n")

    def test_malformed_frames(self):
        for frame in (b"{}", b"{}\n", b"\xff\n", b"{}\n{}\n",
                      b'{"version":2,"source":null}\n',
                      b'{"version":true,"source":null}\n',
                      b'{"version":1,"source":null,"source":null}\n',
                      b'{"version":1,"source":null,"extra":1}\n',
                      b'{"version":1,"source":[] }\n',
                      b'{"version":1,"source":"relative.torrent"}\n'):
            with self.subTest(frame=frame), self.assertRaises(ValidationError):
                decode_request(frame)

    def test_untrusted_encoder_input_rejected(self):
        with self.assertRaises(ValidationError):
            encode_request(LaunchRequest("https://example.invalid/x.torrent"))

    def test_endpoint_per_data_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(server_name(root), server_name(root / "."))
            self.assertNotEqual(server_name(root / "a"), server_name(root / "b"))
            self.assertLess(len(server_name(root)), 80)
            identity = os.path.normcase(str(root.resolve()))
            digest = hashlib.sha256(os.fsencode(identity)).hexdigest()[:32]
            self.assertEqual(server_name(root), f"xenon-122-launch-{digest}")

    @unittest.skipUnless(os.name == "nt", "Windows path validation")
    def test_windows_file_normalization_and_unicode_roundtrip(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tést with spaces.TORRENT"
            request = parse_launch_arguments(["--open", str(path)])
            self.assertEqual(request.source, path)
            self.assertEqual(decode_request(encode_request(request)), request)

    @unittest.skipUnless(os.name == "nt", "Windows path validation")
    def test_relative_file_is_resolved_by_sender(self):
        request = parse_launch_arguments(["example.torrent"])
        self.assertEqual(request.source, Path("example.torrent").absolute())
        self.assertTrue(request.source.is_absolute())


if __name__ == "__main__":
    unittest.main()
