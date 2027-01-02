"""Direct download CLI using the real scheduler, worker and recovery engine."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import replace
from http.server import ThreadingHTTPServer
from io import StringIO
import os
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import Mock, patch

from PySide6.QtCore import QTimer

from tests.cli.test_cli_runtime import configure
from tests.features.downloads import test_direct_http_transport as http_fixtures
from xenon.application.startup.profile import PROFILE_LOCK_NAME
from xenon.cli import download, runtime
from xenon.cli.contracts import DownloadCommand
from xenon.cli.entrypoint import ExitCode, main
from xenon.features.downloads.adapters.http.transport import DirectTransportError, resource_key
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore
from xenon.shared.errors import ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences


_URL = "https://example.invalid/file.bin?signature=private-test-value"
_PAYLOAD = b"firstsecond"


class Response:
    def __init__(self, url, chunks, *, total=len(_PAYLOAD), etag='"v1"'):
        self.chunks = iter(chunks)
        self.resource_key = resource_key(url)
        self.total_bytes = total
        self.etag = etag
        self.closed = False

    def read(self, size):
        value = next(self.chunks, b"")
        if isinstance(value, BaseException):
            raise value
        return value

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True


def use_transport(monkeypatch, open_response):
    transport = Mock()
    transport.open.side_effect = open_response
    monkeypatch.setattr(download, "DirectHttpTransport", Mock(return_value=transport))
    return transport


def rejected(command, message):
    try:
        download.download_files(command)
    except ValidationError as error:
        assert message.lower() in str(error).lower(), str(error)
    else:
        raise AssertionError("Expected input rejection")


def test_rejects_invalid_batch_before_profile_or_network(qt_app, tmp_path, monkeypatch):
    root, _, _, recovery = configure(qt_app, tmp_path, monkeypatch)
    transport = use_transport(monkeypatch, lambda *_args, **_kwargs: None)
    out = tmp_path / "out.bin"
    existing = tmp_path / "existing.bin"
    existing.write_bytes(b"preserve")
    command = DownloadCommand((_URL,), output=str(out))
    rejected(replace(command, urls=("http://example.invalid/file",)), "--allow-http")
    rejected(replace(command, urls=("file:///C:/secret",)), "HTTP")
    rejected(replace(command, urls=("https://user:secret@example.invalid/file",)), "HTTP")
    rejected(replace(command, output=str(existing)), "already exists")
    rejected(replace(command, urls=(_URL, _URL + "2"), output=None,
                     output_directory=str(tmp_path)), "Duplicate output")
    rejected(replace(command, output=None, output_directory=str(tmp_path / "missing")), "output directory")
    rejected(replace(command, output=None, output_directory=str(tmp_path), resume=True), "--resume")
    assert existing.read_bytes() == b"preserve"
    invalid = tmp_path / "invalid.txt"
    invalid.write_bytes(b"\xff\xff\xff")
    rejected(DownloadCommand(urls_file=str(invalid), output_directory=str(tmp_path)), "UTF-8")
    assert not root.exists()
    transport.open.assert_not_called()
    recovery.assert_not_called()


def test_bom_url_list_partial_failure_and_secret_redaction(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    success_url = "https://example.invalid/%E3%81%93%E3%82%93%E3%81%AB%E3%81%A1%E3%81%AF.txt?token=private-test-value"
    failure_url = "https://example.invalid/failure.bin?signature=private-test-value"
    list_file = tmp_path / "my links.txt"
    list_file.write_text(f"{success_url}\n\n{failure_url}\n", encoding="utf-8-sig")

    def open_response(url, **kwargs):
        if url == failure_url:
            raise DirectTransportError(f"Failed {failure_url}")
        return Response(url, [_PAYLOAD], total=None)

    transport = use_transport(monkeypatch, open_response)
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["download", "--urls-file", str(list_file), "--output-dir", str(tmp_path), "--json"])
    import json
    report = json.loads(out.getvalue())
    assert code == ExitCode.OPERATION_FAILED
    assert [item["status"] for item in report["results"]] == ["completed", "failed"]
    assert "private-test-value" not in (out.getvalue() + err.getvalue())
    assert "[URL redacted]" in report["results"][1]["error"]
    assert (tmp_path / "こんにちは.txt").read_bytes() == _PAYLOAD
    assert not (tmp_path / "failure.bin").exists()
    assert transport.open.call_count == 2
    assert not (root / PROFILE_LOCK_NAME).exists()
    assert not list(tmp_path.glob(".xenon-direct-*"))


def test_retained_partial_is_only_resumed_explicitly_with_matching_url(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    destination = tmp_path / "out.bin"
    command = DownloadCommand((_URL,), output=str(destination))
    first = Response(_URL, [b"first", DirectTransportError("interrupted")])
    transport = use_transport(monkeypatch, lambda *args, **kwargs: first)
    result = download.download_files(command)
    assert result.failed and result.results[0].retained
    assert not destination.exists() and first.closed
    store = DirectResumeStore(root / "direct-downloads")
    record = store.load(destination.resolve())
    assert record.condition.offset == 5
    metadata = next((root / "direct-downloads").glob("*.json")).read_text()
    assert "private-test-value" not in metadata
    rejected(command, "Retained partial")
    rejected(replace(command, urls=(_URL + "different",), resume=True), "does not match")
    transport.open.assert_called_once()

    second = Response(_URL, [b"second"])
    transport.open.side_effect = lambda *args, **kwargs: second
    result = download.download_files(replace(command, resume=True))
    assert not result.failed and not result.cancelled
    assert destination.read_bytes() == _PAYLOAD
    assert transport.open.call_args.kwargs["resume"] == record.condition
    assert store.load(destination.resolve()) is None
    assert not list(tmp_path.glob(".xenon-direct-*"))
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_batch_cancellation_does_not_start_queued_download(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    root.mkdir()
    SettingsStore(root / "settings.json").save(ApplicationSettings(
        scheduling=SchedulingPreferences(max_concurrent_downloads=1),
    ))
    interrupt = runtime.InterruptFlag()
    monkeypatch.setattr(runtime, "InterruptFlag", lambda: interrupt)
    waiting = Event()

    def open_response(url, *, is_cancelled, **kwargs):
        class SlowResponse(Response):
            def read(self, size):
                if not waiting.is_set():
                    waiting.set()
                    return b"first"
                deadline = monotonic() + 5
                while not is_cancelled() and monotonic() < deadline:
                    sleep(0.01)
                assert (root / PROFILE_LOCK_NAME).exists()
                return b"second"

        return SlowResponse(url, ())

    # Signal after the first response has entered its next read, not before
    # the first payload has been written.
    second_read = Event()

    def open_checked(url, *, is_cancelled, **kwargs):
        response = open_response(url, is_cancelled=is_cancelled, **kwargs)
        read = response.read

        def tracked(size):
            if waiting.is_set():
                second_read.set()
            return read(size)

        response.read = tracked
        return response

    transport = use_transport(monkeypatch, open_checked)
    timer = QTimer()
    timer.setInterval(10)

    def cancel():
        if second_read.is_set():
            interrupt.request()
            timer.stop()

    timer.timeout.connect(cancel)
    timer.start()
    try:
        report = download.download_files(DownloadCommand(
            (_URL, "https://example.invalid/queued.bin"), output_directory=str(tmp_path),
        ))
    finally:
        timer.stop()
    assert report.cancelled
    assert [item.status for item in report.results] == ["cancelled", "cancelled"]
    assert report.results[0].retained
    assert not report.results[1].retained
    transport.open.assert_called_once()
    assert not (tmp_path / "file.bin").exists()
    assert not (tmp_path / "queued.bin").exists()
    assert not (root / PROFILE_LOCK_NAME).exists()


@contextmanager
def local_server():
    with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
        server = ThreadingHTTPServer(("127.0.0.1", 0), http_fixtures._Handler)
        server.requests = []
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", server
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def test_local_http_end_to_end_batch_and_resume(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    with local_server() as (url, server):
        result = download.download_files(DownloadCommand(
            (url + "/file", url + "/unknown"), output_directory=str(tmp_path), allow_http=True,
        ))
        assert not result.failed
        assert (tmp_path / "file").read_bytes() == http_fixtures._PAYLOAD
        assert (tmp_path / "unknown").read_bytes() == http_fixtures._PAYLOAD
        destination = tmp_path / "resumable.bin"
        command = DownloadCommand((url + "/interrupted-file?token=private-test-value",),
                                  output=str(destination), allow_http=True)
        first = download.download_files(command)
        assert first.failed and first.results[0].retained
        second = download.download_files(replace(command, resume=True))
        assert not second.failed
        assert destination.read_bytes() == http_fixtures._LARGE_PAYLOAD
        assert server.requests[-1][1] == "bytes=262144-"
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_overwrite_resumable_download_preserves_original_until_success(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    dest = tmp_path / "replace.bin"
    dest.write_bytes(b"original")
    command = DownloadCommand((_URL,), output=str(dest), overwrite=True, yes=True)
    transport = use_transport(monkeypatch, lambda url, **kwargs: Response(
        url, [b"first", DirectTransportError("interrupted")],
    ))
    first = download.download_files(command)
    assert first.failed and first.results[0].retained
    assert dest.read_bytes() == b"original"
    rejected(replace(command, resume=True, overwrite=False, yes=False), "already exists")
    transport.open.side_effect = lambda url, **kwargs: Response(url, [b"second"])
    second = download.download_files(replace(command, resume=True))
    assert not second.failed
    assert dest.read_bytes() == _PAYLOAD
    assert transport.open.call_count == 2
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_overwrite_refuses_url_list_as_destination(qt_app, tmp_path, monkeypatch):
    root, _, _, recover = configure(qt_app, tmp_path, monkeypatch)
    links = tmp_path / "links.txt"
    links.write_text(_URL, encoding="utf-8")
    rejected(DownloadCommand(urls_file=str(links), output=str(links), overwrite=True, yes=True),
             "URL list itself")
    assert links.read_text(encoding="utf-8") == _URL
    recover.assert_not_called()
    assert not root.exists()


def test_download_decline_never_contacts_network(qt_app, tmp_path, monkeypatch):
    from tests.cli.test_cli_consent import Terminal
    import sys
    root, _, _, recover = configure(qt_app, tmp_path, monkeypatch)
    dest = tmp_path / "replace.bin"
    dest.write_bytes(b"original")
    transport = use_transport(monkeypatch, lambda *args, **kwargs: None)
    monkeypatch.setattr(sys, "stdin", Terminal("\n"))
    monkeypatch.setattr(sys, "stderr", Terminal())
    from xenon.shared.errors import OperationCancelledError
    try:
        download.download_files(DownloadCommand((_URL,), output=str(dest), overwrite=True))
    except OperationCancelledError:
        pass
    else:
        raise AssertionError("Expected decline")
    transport.open.assert_not_called()
    recover.assert_not_called()
    assert dest.read_bytes() == b"original"
    assert not root.exists()
