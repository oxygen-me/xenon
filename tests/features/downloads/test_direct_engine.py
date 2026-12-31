"""Worker recovery, progress and cancellation without Qt or external services."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from xenon.features.downloads.adapters.http.transport import (
    DirectResumeRejected,
    DirectTransportError,
    resource_key,
)
from xenon.features.downloads.domain.direct import DirectDownloadRequest
from xenon.features.downloads.execution.direct_engine import (
    DirectDownloadEngine,
    DirectResumeRequired,
)
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.shared.errors import ConfigurationError, FileOperationError, OperationCancelledError


_URL = "https://example.invalid/file?token=private-signed-value"
_DATA = b"firstsecond"
_ETAG = '"complete-v1"'


class _Response:
    def __init__(self, chunks, *, total=len(_DATA), etag=_ETAG):
        self.chunks = iter(chunks)
        self.total_bytes = total
        self.etag = etag
        self.resource_key = resource_key(_URL)
        self.closed = False
        self.read_sizes = []

    def read(self, size):
        self.read_sizes.append(size)
        next_value = next(self.chunks, b"")
        if isinstance(next_value, BaseException):
            raise next_value
        return next_value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.closed = True


class _Transport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def open(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response


class TestDirectEngine(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.destination = self.directory / "README"
        self.registry = self.directory / "recovery"
        self.request = DirectDownloadRequest(_URL, self.destination)

    def engine(self, response):
        transport = _Transport(response)
        return DirectDownloadEngine(transport, DirectResumeStore(self.registry)), transport

    def interrupt(self, *, etag=_ETAG, total=len(_DATA), request=None):
        response = _Response(
            [b"first", DirectTransportError("interrupted")], etag=etag, total=total,
        )
        engine, _ = self.engine(response)
        with self.assertRaises(DirectTransportError):
            engine.download(request or self.request)
        self.assertTrue(response.closed)
        return engine.retained(self.destination)

    def test_complete_unknown_and_zero_byte_file(self):
        for chunks, total, expected in (
            ([b"first", b"second"], len(_DATA), _DATA),
            ([b"first", b"second"], None, _DATA),
            ([], 0, b""),
        ):
            with self.subTest(total=total):
                response = _Response(chunks, total=total)
                engine, _ = self.engine(response)
                progress = []
                result = engine.download(self.request, on_progress=progress.append)
                self.assertEqual(result.output_path, self.destination)
                self.assertEqual(result.output_size, len(expected))
                self.assertEqual(self.destination.read_bytes(), expected)
                self.assertEqual(progress[0].bytes_received, 0)
                self.assertEqual(progress[-1].bytes_received, len(expected))
                self.assertEqual(progress[-1].total_bytes, total)
                self.assertTrue(all(0 < size <= 1024 * 1024 for size in response.read_sizes))
                self.assertTrue(response.closed)
                self.assertIsNone(engine.retained(self.destination))
                self.assertFalse(list(self.directory.glob(".xenon-direct-*")))
                self.destination.unlink()

    def test_persistent_resume_across_new_engine(self):
        record = self.interrupt()
        self.assertFalse(self.destination.exists())
        self.assertEqual(record.condition.offset, 5)
        self.assertEqual(record.digest, sha256(b"first").hexdigest())
        self.assertEqual(record.checkpoint.size, 5)
        metadata = next(self.registry.glob("*.json")).read_text()
        self.assertNotIn("private-signed-value", metadata)
        self.assertNotIn("https://", metadata)

        response = _Response([b"second"])
        engine, transport = self.engine(response)
        self.assertEqual(engine.list_retained(), (record,))
        progress = []
        result = engine.download(replace(self.request, resume=True), on_progress=progress.append)
        self.assertEqual(self.destination.read_bytes(), _DATA)
        self.assertEqual(result.output_size, len(_DATA))
        self.assertEqual(transport.calls[0][1]["resume"], record.condition)
        self.assertEqual(progress[0].bytes_received, 5)
        self.assertEqual(progress[-1].bytes_received, len(_DATA))
        self.assertEqual(engine.list_retained(), ())
        self.assertFalse(list(self.directory.glob(".xenon-direct-*")))

    def test_repeated_interruption_updates_the_checkpoint(self):
        first = self.interrupt()
        engine, _ = self.engine(_Response([b"sec", DirectTransportError("interrupted")]))
        with self.assertRaises(DirectTransportError):
            engine.download(replace(self.request, resume=True))
        updated = engine.retained(self.destination)
        self.assertEqual(updated.condition.offset, 8)
        self.assertEqual(updated.checkpoint.directory_name, first.checkpoint.directory_name)
        self.assertEqual(updated.digest, sha256(b"firstsec").hexdigest())
        engine, _ = self.engine(_Response([b"ond"]))
        engine.download(replace(self.request, resume=True))
        self.assertEqual(self.destination.read_bytes(), _DATA)

    def test_rejected_resume_does_not_append_or_restart(self):
        record = self.interrupt()
        engine, transport = self.engine(DirectResumeRejected("range rejected"))
        with self.assertRaises(DirectResumeRequired):
            engine.download(self.request)
        with self.assertRaises(DirectResumeRejected):
            engine.download(replace(self.request, url=_URL + "changed", resume=True))
        self.assertEqual(transport.calls, [])
        with self.assertRaises(DirectResumeRejected):
            engine.download(replace(self.request, resume=True))
        self.assertEqual(engine.retained(self.destination), record)
        partial = self.directory / record.checkpoint.directory_name / "payload.part"
        self.assertEqual(partial.read_bytes(), b"first")

        engine.discard_retained(self.destination)
        self.assertFalse(partial.exists())
        self.assertIsNone(engine.retained(self.destination))

    def test_unvalidated_partial_is_discarded(self):
        self.assertIsNone(self.interrupt(etag=None))
        self.assertFalse(list(self.directory.glob(".xenon-direct-*")))
        self.assertFalse(self.destination.exists())

    def test_cancelled_write_can_be_recovered(self):
        cancellation = Event()

        class CancellingResponse(_Response):
            def read(self, size):
                data = super().read(size)
                if len(self.read_sizes) == 2:
                    cancellation.set()
                return data

        response = CancellingResponse([b"first", b"second"])
        engine, _ = self.engine(response)
        with self.assertRaises(OperationCancelledError):
            engine.download(self.request, is_cancelled=cancellation.is_set)
        self.assertTrue(response.closed)
        self.assertFalse(self.destination.exists())
        self.assertEqual(engine.retained(self.destination).condition.offset, 5)

    def test_tampered_partial_is_not_resumed_or_deleted(self):
        record = self.interrupt()
        partial = self.directory / record.checkpoint.directory_name / "payload.part"
        partial.write_bytes(b"other content")
        engine, transport = self.engine(_Response([b"second"]))
        with self.assertRaises(FileOperationError):
            engine.download(replace(self.request, resume=True))
        self.assertEqual(transport.calls, [])
        with self.assertRaises(FileOperationError):
            engine.discard_retained(self.destination)
        engine.forget_retained(self.destination)
        self.assertEqual(partial.read_bytes(), b"other content")
        self.assertIsNone(engine.retained(self.destination))

    def test_resume_checks_content_digest_even_if_metadata_matches(self):
        record = self.interrupt()
        store = DirectResumeStore(self.registry)
        store.save(replace(record, digest=sha256(b"other").hexdigest()))
        engine, transport = self.engine(_Response([b"second"]))
        with self.assertRaisesRegex(DirectResumeRejected, "contents have changed"):
            engine.download(replace(self.request, resume=True))
        self.assertEqual(transport.calls, [])

    def test_changed_destination_is_never_overwritten_on_resume(self):
        self.destination.write_bytes(b"original file")
        request = replace(self.request, overwrite=True)
        record = self.interrupt(request=request)
        self.destination.write_bytes(b"changed destination")
        engine, transport = self.engine(_Response([b"second"]))
        with self.assertRaises(FileOperationError):
            engine.download(replace(request, resume=True))
        self.assertEqual(transport.calls, [])
        self.assertEqual(self.destination.read_bytes(), b"changed destination")
        self.assertEqual(engine.retained(self.destination), record)

    def test_corrupt_registry_refuses_automatic_replacement(self):
        record = self.interrupt()
        metadata = next(self.registry.glob("*.json"))
        metadata.write_text('{"version":1,"destination":"invalid"}')
        engine, transport = self.engine(_Response([b"second"]))
        with self.assertRaises(ConfigurationError):
            engine.download(self.request)
        self.assertEqual(transport.calls, [])
        engine.forget_retained(self.destination)
        partial = self.directory / record.checkpoint.directory_name / "payload.part"
        self.assertEqual(partial.read_bytes(), b"first")
        self.assertFalse(metadata.exists())

    def test_destination_claim_blocks_parallel_work(self):
        response = _Response([b"first", b"second"])
        engine, transport = self.engine(response)
        nested = []

        def progress(snapshot):
            if not nested:
                nested.append(snapshot)
                from xenon.shared.errors import OperationError
                with self.assertRaisesRegex(OperationError, "already owns"):
                    engine.download(self.request)

        engine.download(self.request, on_progress=progress)
        self.assertEqual(len(transport.calls), 1)

    def test_persistence_failure_does_not_leave_unregistered_partial(self):
        response = _Response([b"first", DirectTransportError("interrupted")])
        store = DirectResumeStore(self.registry)
        engine = DirectDownloadEngine(_Transport(response), store)
        with patch.object(store, "save", side_effect=ConfigurationError("unavailable")):
            with self.assertRaises(DirectTransportError):
                engine.download(self.request)
        self.assertFalse(list(self.directory.glob(".xenon-direct-*")))
