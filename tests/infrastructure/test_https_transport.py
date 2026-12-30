"""Native TLS context and downloader regression tests; no external networking."""
import hashlib
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request

from xenon.shared.errors import OperationError
from xenon.features.updates.application import service as application_update
from xenon.infrastructure.network import https


class TestHTTPSTransport(unittest.TestCase):
    def test_native_context_requires_certificates_and_hostname(self):
        context = https.create_https_context()
        self.assertIsInstance(context, https.truststore.SSLContext)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_context_is_scoped_not_global(self):
        original = ssl.SSLContext
        https.create_https_context()
        self.assertIs(ssl.SSLContext, original)

    def test_opener_uses_native_context(self):
        with patch.object(https, "create_https_context") as context, \
                patch.object(https, "HTTPSHandler") as tls_handler, \
                patch.object(https, "build_opener") as build:
            result = https.open_https("https://example.com/", timeout=12)
            tls_handler.assert_called_once_with(context=context.return_value)
            self.assertIs(build.call_args.args[0], tls_handler.return_value)
            self.assertIsInstance(build.call_args.args[1], https.HTTPSOnlyRedirects)
            build.return_value.open.assert_called_once_with("https://example.com/", timeout=12)
            self.assertIs(result, build.return_value.open.return_value)

    def test_reject_non_https_before_opening(self):
        with patch.object(https, "build_opener") as build:
            for url in ("http://example.com/", "ftp://example.com/",
                        "https://user:password@example.com/",
                        "https://example.com:80/", "https://"):
                with self.subTest(url=url), self.assertRaises(OperationError):
                    https.open_https(url, timeout=1)
            build.assert_not_called()

    def test_refuse_insecure_redirect(self):
        handler = https.HTTPSOnlyRedirects()
        request = Request("https://example.com/")
        with self.assertRaises(OperationError):
            handler.redirect_request(request, None, 302, "", {}, "http://example.com/file")

    def test_permit_https_redirect(self):
        handler = https.HTTPSOnlyRedirects()
        request = Request("https://example.com/")
        redirected = handler.redirect_request(
            request, None, 302, "", {}, "https://example.net/file"
        )
        self.assertEqual(redirected.full_url, "https://example.net/file")

    def test_verification_error_never_retries_with_weaker_tls(self):
        with patch.object(https, "build_opener") as build:
            build.return_value.open.side_effect = ssl.SSLCertVerificationError("expired")
            with self.assertRaises(ssl.SSLCertVerificationError):
                https.open_https("https://example.com/", timeout=2)
            build.assert_called_once()
            build.return_value.open.assert_called_once()

    def test_application_updater_preserves_host_allowlist(self):
        with patch.object(application_update, "open_https") as open_https:
            result = application_update._open(
                application_update.API_URL, {"api.github.com"},
                accept="application/vnd.github+json",
            )
            request = open_https.call_args.args[0]
            self.assertEqual(request.full_url, application_update.API_URL)
            self.assertEqual(open_https.call_args.kwargs["timeout"], 20)
            redirects = open_https.call_args.kwargs["redirect_handler"]
            with self.assertRaises(OperationError):
                redirects.redirect_request(
                    request, None, 302, "", {}, "https://example.com/"
                )
            self.assertIs(result, open_https.return_value)

    def test_managed_download_preserves_hash_and_streamed_content(self):
        from xenon.infrastructure.dependencies import installer

        content = b"synthetic verified download"
        response = Mock()
        response.geturl.return_value = installer.FFMPEG
        response.read.side_effect = [content, b""]
        response.headers = {"Content-Length": str(len(content))}
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        context = Mock()
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "payload"
            with patch.object(installer, "open_https", return_value=response) as open_https:
                digest = installer.download(context, installer.FFMPEG, destination, 1024)
                open_https.assert_called_once_with(installer.FFMPEG, timeout=15)
            self.assertEqual(destination.read_bytes(), content)
            self.assertEqual(digest, hashlib.sha256(content).hexdigest())
            context.report_progress.assert_called_with(75)
            self.assertTrue(any("Downloading:" in call.args[0]
                                for call in context.report_detail.call_args_list))

    def test_managed_download_without_content_length(self):
        from xenon.infrastructure.dependencies import installer

        response = Mock()
        response.headers = {}
        response.geturl.return_value = installer.FFMPEG
        response.read.side_effect = [b"payload", b""]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        context = Mock()
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "payload"
            with patch.object(installer, "open_https", return_value=response):
                installer.download(context, installer.FFMPEG, destination, 1024)
        context.report_progress.assert_called_once_with(75)
        self.assertTrue(any("total size unknown" in call.args[0]
                            for call in context.report_detail.call_args_list))

    def test_managed_download_rejects_incomplete_content(self):
        from xenon.infrastructure.dependencies import installer

        response = Mock()
        response.headers = {"Content-Length": "8"}
        response.geturl.return_value = installer.FFMPEG
        response.read.side_effect = [b"short", b""]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "payload"
            with patch.object(installer, "open_https", return_value=response):
                with self.assertRaisesRegex(OperationError, "Incomplete download"):
                    installer.download(Mock(), installer.FFMPEG, destination, 1024)

    def test_managed_certificate_error_creates_no_download(self):
        from xenon.infrastructure.dependencies import installer

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "payload"
            with patch.object(installer, "open_https",
                              side_effect=ssl.SSLCertVerificationError("expired")):
                with self.assertRaises(ssl.SSLCertVerificationError):
                    installer.download(Mock(), installer.FFMPEG, destination, 1024)
            self.assertFalse(destination.exists())
