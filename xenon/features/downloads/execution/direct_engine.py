"""Run a direct transfer with bounded I/O and explicit recovery semantics."""

from collections.abc import Callable
from contextlib import contextmanager
from hashlib import sha256
import logging
from pathlib import Path
from threading import Lock
from time import monotonic

from xenon.features.downloads.adapters.http.transport import (
    DirectHttpTransport,
    DirectResumeRejected,
    DirectTransportError,
    ResumeRange,
    resource_key,
)
from xenon.features.downloads.domain.direct import (
    DirectDownloadRequest,
    DirectDownloadResult,
    DirectTransferProgress,
)
from xenon.features.downloads.execution.direct_partial import DirectPartialFile
from xenon.features.downloads.execution.direct_resume import (
    DirectResumeStore,
    RetainedDirectDownload,
    destination_key,
)
from xenon.features.downloads.validation.direct import validate_direct_request
from xenon.shared.tasks.destinations import DestinationClaim
from xenon.shared.errors import (
    FileOperationError,
    OperationCancelledError,
    OperationError,
    XenonError,
)


logger = logging.getLogger(__name__)
_CHUNK_SIZE = 256 * 1024
_PROGRESS_INTERVAL = 0.25


class DirectResumeRequired(OperationError):
    """A retained transfer exists; a new download must not silently replace it."""


class DirectDownloadEngine:
    """Synchronous, cancellable worker; the task service will own scheduling."""

    def __init__(self, transport: DirectHttpTransport, resume_store: DirectResumeStore) -> None:
        self._transport = transport
        self._store = resume_store
        self._lock = Lock()
        self._active: set[str] = set()

    @contextmanager
    def _claim(self, destination: Path):
        key = destination_key(destination)
        with self._lock:
            if key in self._active:
                raise OperationError("A direct download already owns this destination.")
            self._active.add(key)
        try:
            yield
        finally:
            with self._lock:
                self._active.remove(key)

    def retained(self, destination: Path) -> RetainedDirectDownload | None:
        return self._store.load(destination)

    def list_retained(self) -> tuple[RetainedDirectDownload, ...]:
        return self._store.list_records()

    def discard_retained(self, destination: Path) -> None:
        """Discard an explicitly selected and still-owned retained partial."""

        with self._claim(destination):
            record = self._store.load(destination)
            if record is not None:
                DirectPartialFile.restore(destination, record.checkpoint).discard()
                self._store.remove(destination)

    def forget_retained(self, destination: Path) -> None:
        """Explicit recovery for invalid metadata; leaves all file data intact."""

        with self._claim(destination):
            self._store.remove(destination)

    @staticmethod
    def _cancel_if_requested(is_cancelled: Callable[[], bool] | None) -> None:
        if is_cancelled is not None and is_cancelled():
            raise OperationCancelledError("Download cancelled.")

    def download(
        self,
        request: DirectDownloadRequest,
        *,
        is_cancelled: Callable[[], bool] | None = None,
        on_progress: Callable[[DirectTransferProgress], None] | None = None,
        reviewed_destination: DestinationClaim | None = None,
    ) -> DirectDownloadResult:
        validate_direct_request(request)
        with self._claim(request.output_path):
            self._cancel_if_requested(is_cancelled)
            if reviewed_destination is not None:
                if reviewed_destination.requested != request.output_path:
                    raise FileOperationError("The reviewed download destination does not match.")
                reviewed_destination.verify()
            return self._download_owned(request, is_cancelled, on_progress, reviewed_destination)

    def _download_owned(self, request, is_cancelled, on_progress, reviewed_destination) -> DirectDownloadResult:
        started = monotonic()
        destination = request.output_path
        request_key = resource_key(request.url)
        record = self._store.load(destination)
        if request.resume:
            if record is None:
                raise DirectResumeRejected("No retained download is available for this destination.")
            if record.request_key != request_key:
                raise DirectResumeRejected("The URL does not match the retained download.")
            if reviewed_destination is not None and (
                record.checkpoint.parent_identity != reviewed_destination.parent_identity
                or record.checkpoint.original_destination != reviewed_destination.file_signature
            ):
                raise DirectResumeRejected("The retained download destination does not match the reviewed output.")
            partial = DirectPartialFile.restore(destination, record.checkpoint)
            partial.validate_destination(overwrite=request.overwrite)
            digest = partial.hash_contents(is_cancelled=is_cancelled)
            if digest.hexdigest() != record.digest:
                raise DirectResumeRejected("The retained download contents have changed.")
            condition = record.condition
            received = condition.offset
        else:
            if record is not None:
                raise DirectResumeRequired("Resume or discard the retained download first.")
            partial = DirectPartialFile(destination, overwrite=request.overwrite,
                                        reviewed_destination=reviewed_destination)
            digest = sha256()
            condition = None
            received = 0

        response = None
        writer_opened = False
        try:
            self._cancel_if_requested(is_cancelled)
            with self._transport.open(
                request.url, allow_insecure_http=request.allow_insecure_http,
                resume=condition, is_cancelled=is_cancelled,
            ) as response:
                total = response.total_bytes
                last_report_time = monotonic()
                last_report_bytes = received
                if on_progress is not None:
                    on_progress(DirectTransferProgress(received, total, None))

                def report(*, force: bool = False) -> None:
                    nonlocal last_report_time, last_report_bytes
                    if on_progress is None:
                        return
                    now = monotonic()
                    elapsed = now - last_report_time
                    delta = received - last_report_bytes
                    if delta <= 0 or (not force and elapsed < _PROGRESS_INTERVAL):
                        return
                    rate = delta / elapsed if elapsed > 0 else None
                    on_progress(DirectTransferProgress(received, total, rate))
                    last_report_time, last_report_bytes = now, received

                with partial.open_append() as stream:
                    writer_opened = True
                    while True:
                        self._cancel_if_requested(is_cancelled)
                        chunk = response.read(_CHUNK_SIZE)
                        self._cancel_if_requested(is_cancelled)
                        if not chunk:
                            break
                        if total is not None and received + len(chunk) > total:
                            raise DirectTransportError("The response exceeds the expected file size.")
                        if stream.write(chunk) != len(chunk):
                            raise FileOperationError("Unable to write the entire download chunk.")
                        digest.update(chunk)
                        received += len(chunk)
                        report()

                if total is not None and received != total:
                    raise DirectTransportError("The downloaded file length is incomplete.")
                report(force=True)

            self._cancel_if_requested(is_cancelled)
            output = partial.publish(expected_size=received)
        except (DirectTransportError, OperationCancelledError):
            # A failed handshake must leave the existing checkpoint unchanged.
            if not (record is not None and not writer_opened):
                retained = self._retain(
                    partial, response, request_key, received, digest.hexdigest(),
                )
                if not retained:
                    self._discard_failed(partial, had_record=record is not None)
            self._cancel_if_requested(is_cancelled)
            raise
        except BaseException:
            if not (record is not None and not writer_opened):
                self._discard_failed(partial, had_record=record is not None)
            raise

        # Publication is already successful; a stale registry must not turn
        # a committed file into a reported failed download.
        if record is not None:
            try:
                self._store.remove(destination)
            except XenonError:
                logger.warning("Unable to remove completed direct-download recovery metadata.")
        return DirectDownloadResult(output, received, monotonic() - started)

    def _retain(self, partial, response, request_key, received, digest) -> bool:
        if response is None or response.etag is None or received <= 0:
            return False
        if response.total_bytes is not None and received >= response.total_bytes:
            return False
        try:
            checkpoint = partial.checkpoint()
            if checkpoint.size != received:
                return False
            # Persist the stream digest for verification on recovery;
            # this is not a server-supplied content checksum.
            self._store.save(RetainedDirectDownload(
                partial.destination, request_key, checkpoint,
                ResumeRange(received, response.etag, response.resource_key, response.total_bytes),
                digest,
            ))
            return True
        except XenonError:
            logger.warning("Unable to retain the interrupted direct download.")
            return False

    def _discard_failed(self, partial: DirectPartialFile, *, had_record: bool) -> None:
        try:
            partial.discard()
        except XenonError:
            logger.warning("Unable to discard the failed direct-download partial.")
            return
        if had_record:
            try:
                self._store.remove(partial.destination)
            except XenonError:
                logger.warning("Unable to remove discarded direct-download recovery metadata.")
