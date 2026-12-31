"""Direct download contracts do not depend on Qt or media tools."""

from dataclasses import replace
import os
from pathlib import Path
import unittest

from xenon.features.downloads.domain.direct import DirectDownloadRequest
from xenon.features.downloads.validation.direct import (
    suggest_direct_filename,
    validate_direct_filename,
    validate_direct_redirect,
    validate_direct_request,
    validate_direct_url,
)
from xenon.shared.errors import ValidationError


class TestDirectDownloadValidation(unittest.TestCase):
    def test_http_and_https_urls(self):
        for url in (
            "https://example.com/file",
            "http://localhost:8080/file",
            "https://example.com:8443/file?token=abc",
            "https://[::1]/file",
        ):
            with self.subTest(url=url):
                validate_direct_url(url)

    def test_invalid_urls(self):
        for url in (
            "", None, "file:///C:/file", "ftp://example.com/file",
            "https://user:secret@example.com/file", "https://example.com:0/file",
            "https://example.com:65536/file", "https:///file",
            "https://example.com/a b", "https://example.com/a\n",
            "https://example.com\\file", "//example.com/file",
        ):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                validate_direct_url(url)

    def test_redirect_policy(self):
        validate_direct_redirect("http://example.com/a", "https://example.com/b")
        validate_direct_redirect("http://example.com/a", "http://example.org/b")
        validate_direct_redirect("https://example.com/a", "https://example.org/b")

        for destination in (
            "http://example.com/b", "file:///C:/file", "ftp://example.com/b",
            "https://user:secret@example.com/b",
        ):
            with self.subTest(destination=destination), self.assertRaises(ValidationError):
                validate_direct_redirect("https://example.com/a", destination)

    def test_filename_no_extension_required(self):
        for name in ("README", "archive.tar.gz", "my file.mkv", "日本語.txt", ".gitignore"):
            with self.subTest(name=name):
                validate_direct_filename(name)

    def test_unsafe_filenames(self):
        for name in (
            "", ".", "..", "../file", "a/b", "a\\b", "C:file", "file:stream",
            "NUL.txt", "COM1", "LPT¹.png", "file.", "file ", "a\x00b",
            "a\x7fb", "file?.txt", "a" * 256, "\ud800",
        ):
            with self.subTest(name=repr(name)), self.assertRaises(ValidationError):
                validate_direct_filename(name)

    def test_filename_suggestion(self):
        for url, expected in (
            ("https://example.com/files/movie%20clip.mp4?token=secret", "movie clip.mp4"),
            ("https://example.com/files/README", "README"),
            ("https://example.com/files/%E6%97%A5.txt", "日.txt"),
            ("https://example.com/files/", "download"),
            ("https://example.com/files/%2e%2e", "download"),
            ("https://example.com/files/a%2fb", "download"),
            ("https://example.com/files/a%5cb", "download"),
            ("https://example.com/files/a%3ab", "download"),
            ("https://example.com/files/CON.txt", "download"),
            ("https://example.com/files/%FF", "download"),
        ):
            with self.subTest(url=url):
                self.assertEqual(suggest_direct_filename(url), expected)

    def test_request_rejects_relative_destination(self):
        request = DirectDownloadRequest("https://example.com/file", Path("file"))
        with self.assertRaises(ValidationError):
            validate_direct_request(request)

    def test_internal_staging_is_not_a_final_destination(self):
        request = DirectDownloadRequest(
            "https://example.com/file",
            Path.cwd() / ".xenon-direct-abcdefgh" / "file",
        )
        with self.assertRaisesRegex(ValidationError, "staging directory"):
            validate_direct_request(request)

    def test_request_requires_http_consent(self):
        request = DirectDownloadRequest("http://example.com/file", Path("file"))
        with self.assertRaisesRegex(ValidationError, "explicit consent"):
            validate_direct_request(request)

    def test_request_requires_boolean_permissions(self):
        request = DirectDownloadRequest("https://example.com/file", Path("file"))
        for flag in ("overwrite", "resume", "allow_insecure_http"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValidationError, "boolean"):
                validate_direct_request(replace(request, **{flag: 1}))

    def test_request_repr_does_not_expose_url(self):
        request = DirectDownloadRequest("https://example.com/file?token=secret", Path("file"))
        self.assertNotIn("secret", repr(request))

    @unittest.skipUnless(os.name == "nt", "Xenon uses native Windows destinations")
    def test_absolute_windows_destinations(self):
        request = DirectDownloadRequest(
            "https://example.com/file", Path(r"C:\Downloads\README"),
        )
        validate_direct_request(request)
        validate_direct_request(replace(
            request, url="http://example.com/file", allow_insecure_http=True,
        ))

        for path in (
            Path(r"C:\Downloads\NUL.txt"),
            Path(r"C:\Downloads\file:stream"),
            Path(r"C:\Downloads\..\file"),
            Path(r"\\server\share\file"),
        ):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                validate_direct_request(replace(request, output_path=path))
