"""Controlled HTTP responses: no external services or real media."""

from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import ssl
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from xenon.features.downloads.adapters.http.transport import (
    DirectHttpTransport,
    DirectResumeRejected,
    DirectTransportError,
    ResumeRange,
    resource_key,
)
from xenon.shared.errors import OperationCancelledError, ValidationError


_PAYLOAD = b"hello direct file"
_ETAG = '"revision-1"'
_LARGE_PAYLOAD = b'A' * (256 * 1024) + b'B' * 8192


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", headers=(), *, length=True):
        self.send_response(status)
        if length:
            self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Connection", "close")
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except OSError:
                pass
        self.close_connection = True

    def do_GET(self):
        self.server.requests.append((
            self.path, self.headers.get("Range"), self.headers.get("If-Range"),
            self.headers.get("Accept-Encoding"),
        ))
        path = self.path.split("?", 1)[0]
        if path == "/redirect":
            self.reply(302, headers=[("Location", "/file")])
        elif path == "/loop":
            self.reply(302, headers=[("Location", "/loop")])
        elif path == "/bad-redirect":
            self.reply(302, headers=[("Location", "file:///C:/file")])
        elif path == "/interrupted-file":
            if self.headers.get("Range"):
                offset = int(self.headers["Range"].removeprefix("bytes=").removesuffix("-"))
                self.reply(206, _LARGE_PAYLOAD[offset:], headers=[
                    ("ETag", _ETAG),
                    ("Content-Range", f"bytes {offset}-{len(_LARGE_PAYLOAD) - 1}/{len(_LARGE_PAYLOAD)}"),
                ])
            else:
                self.reply(200, _LARGE_PAYLOAD[:256 * 1024], headers=[
                    ("ETag", _ETAG), ("Content-Length", str(len(_LARGE_PAYLOAD))),
                ], length=False)
        elif path == "/unknown":
            self.reply(200, _PAYLOAD, length=False)
        elif path == "/chunked":
            self.reply(200, b"5\r\nhello\r\n0\r\n\r\n",
                       headers=[("Transfer-Encoding", "chunked")], length=False)
        elif path == "/truncated":
            self.reply(200, b"short", headers=[("Content-Length", "20")], length=False)
        elif path == "/duplicate":
            self.reply(200, _PAYLOAD, headers=[("Content-Length", str(len(_PAYLOAD)))])
        elif path == "/ambiguous":
            self.reply(200, b"", headers=[("Transfer-Encoding", "chunked")])
        elif path == "/invalid-length":
            self.reply(200, b"", headers=[("Content-Length", "-1")], length=False)
        elif path == "/encoded":
            self.reply(200, _PAYLOAD, headers=[("Content-Encoding", "gzip")])
        elif path == "/empty":
            self.reply(200)
        elif path == "/missing":
            self.reply(404)
        elif path == "/ignored":
            self.reply(200, _PAYLOAD, headers=[("ETag", _ETAG)])
        elif path == "/unsatisfied":
            self.reply(416)
        elif path in {"/file", "/wrong-offset", "/wrong-etag", "/wrong-total"}:
            if self.headers.get("Range"):
                offset = int(self.headers["Range"].removeprefix("bytes=").removesuffix("-"))
                if path == "/wrong-offset":
                    offset += 1
                etag = '"revision-2"' if path == "/wrong-etag" else _ETAG
                length = len(_PAYLOAD)
                total = length + 1 if path == "/wrong-total" else length
                self.reply(206, _PAYLOAD[offset:],
                           headers=[("ETag", etag),
                                    ("Content-Range", f"bytes {offset}-{length - 1}/{total}")])
            else:
                self.reply(200, _PAYLOAD, headers=[("ETag", _ETAG)])
        else:
            self.reply(404)


class TestDirectHttpTransport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proxy = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
        cls.proxy.start()
        cls.addClassCleanup(cls.proxy.stop)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.requests = []
        cls.thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.server.requests.clear()
        self.transport = DirectHttpTransport(timeout=2)

    def open(self, path, **kwargs):
        return self.transport.open(self.base + path, allow_insecure_http=True, **kwargs)

    def drain(self, response):
        data = bytearray()
        while chunk := response.read(4):
            data.extend(chunk)
        return bytes(data)

    def condition(self, path, *, total=len(_PAYLOAD)):
        return ResumeRange(5, _ETAG, resource_key(self.base + path), total_bytes=total)

    def test_complete_response(self):
        with self.open("/file?private=example") as response:
            self.assertEqual(response.total_bytes, len(_PAYLOAD))
            self.assertEqual(response.etag, _ETAG)
            self.assertEqual(self.drain(response), _PAYLOAD)
        self.assertEqual(self.server.requests[-1][-1], "identity")
        with self.assertRaises(RuntimeError):
            response.read(1)

    def test_empty_and_unknown_length(self):
        for path, size, body in (
            ("/empty", 0, b""), ("/unknown", None, _PAYLOAD), ("/chunked", None, b"hello"),
        ):
            with self.subTest(path=path), self.open(path) as response:
                self.assertEqual(response.total_bytes, size)
                self.assertEqual(self.drain(response), body)

    def test_truncated_response(self):
        with self.open("/truncated") as response, self.assertRaises(DirectTransportError):
            self.drain(response)

    def test_bad_framing_and_encoding(self):
        for path in ("/duplicate", "/ambiguous", "/invalid-length", "/encoded"):
            with self.subTest(path=path), self.assertRaises(DirectTransportError):
                self.open(path)

    def test_redirect_and_bound(self):
        with self.open("/redirect") as response:
            self.assertEqual(response.resource_key, resource_key(self.base + "/file"))
            self.assertEqual(self.drain(response), _PAYLOAD)
        self.assertEqual([item[0] for item in self.server.requests], ["/redirect", "/file"])

        self.server.requests.clear()
        with self.assertRaisesRegex(DirectTransportError, "Too many"):
            self.open("/loop")
        self.assertEqual(len(self.server.requests), 6)

    def test_blocked_redirect(self):
        with self.assertRaises(DirectTransportError):
            self.open("/bad-redirect")
        self.assertEqual(len(self.server.requests), 1)

    def test_https_downgrade_never_opens_second_request(self):
        class Redirect(io.BytesIO):
            status = 302
            headers = Message()

        response = Redirect()
        response.headers["Location"] = "http://example.invalid/file"
        with patch("xenon.features.downloads.adapters.http.transport._opener") as opener:
            opener.return_value.open.return_value = response
            with self.assertRaises(DirectTransportError):
                self.transport.open("https://example.invalid/file", allow_insecure_http=True)
            opener.assert_called_once()
            self.assertTrue(response.closed)

    def test_https_uses_native_context_and_never_retries_verification_failure(self):
        try:
            from xenon.infrastructure.network import https
        except ModuleNotFoundError as error:
            if error.name != "truststore":
                raise
            self.skipTest("Native truststore dependency is unavailable")

        from xenon.features.downloads.adapters.http import transport

        native_context = Mock()
        with patch.object(https, "create_https_context", return_value=native_context) as context, \
                patch.object(transport, "HTTPSHandler") as handler, \
                patch.object(transport, "build_opener") as build:
            build.return_value.open.side_effect = ssl.SSLCertVerificationError("certificate expired")
            with self.assertRaises(DirectTransportError):
                self.transport.open("https://example.invalid/file")
            context.assert_called_once_with()
            handler.assert_called_once_with(context=native_context)
            build.return_value.open.assert_called_once()

    def test_resume_after_redirect_scopes_headers(self):
        with self.open("/redirect", resume=self.condition("/file")) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(response.total_bytes, len(_PAYLOAD))
            self.assertEqual(self.drain(response), _PAYLOAD[5:])
        self.assertEqual(self.server.requests[0][1:3], (None, None))
        self.assertEqual(self.server.requests[1][1:3], ("bytes=5-", _ETAG))

    def test_resume_rejects_changed_or_invalid_response(self):
        for path in ("/ignored", "/wrong-offset", "/wrong-etag", "/wrong-total", "/unsatisfied"):
            with self.subTest(path=path), self.assertRaises(DirectResumeRejected):
                self.open(path, resume=self.condition(path))
        with self.assertRaises(DirectResumeRejected):
            self.open("/unknown", resume=self.condition("/file"))

    def test_range_rejects_weak_or_injected_validators(self):
        for etag in ('W/"weak"', 'unquoted', '"bad\r\nheader"'):
            with self.subTest(etag=etag), self.assertRaises(ValidationError):
                ResumeRange(5, etag, resource_key(self.base + "/file"))

    def test_http_consent_cancel_and_bounded_read(self):
        with self.assertRaises(ValidationError):
            self.transport.open(self.base + "/file")
        with self.assertRaises(OperationCancelledError):
            self.open("/file", is_cancelled=lambda: True)
        self.assertEqual(self.server.requests, [])
        with self.open("/file") as response:
            for size in (-1, 0, 1024 * 1024 + 1):
                with self.subTest(size=size), self.assertRaises(ValueError):
                    response.read(size)

    def test_worker_recovers_real_interrupted_http_response(self):
        from dataclasses import replace
        from xenon.features.downloads.domain.direct import DirectDownloadRequest
        from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
        from xenon.features.downloads.execution.direct_resume import DirectResumeStore

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            destination = root / "file"
            registry = root / "recovery"
            request = DirectDownloadRequest(
                self.base + "/interrupted-file?token=example", destination,
                allow_insecure_http=True,
            )
            engine = DirectDownloadEngine(self.transport, DirectResumeStore(registry))
            with self.assertRaises(DirectTransportError):
                engine.download(request)
            self.assertFalse(destination.exists())
            self.assertEqual(engine.retained(destination).condition.offset, 256 * 1024)

            # Instantiate a new store and engine; nothing is shared in memory.
            engine = DirectDownloadEngine(self.transport, DirectResumeStore(registry))
            result = engine.download(replace(request, resume=True))
            self.assertEqual(result.output_size, len(_LARGE_PAYLOAD))
            self.assertEqual(destination.read_bytes(), _LARGE_PAYLOAD)
            self.assertIsNone(engine.retained(destination))

    def test_http_error_does_not_expose_query(self):
        with self.assertRaises(DirectTransportError) as error:
            self.open("/missing?token=private")
        self.assertEqual(str(error.exception), "Download failed (HTTP 404).")
