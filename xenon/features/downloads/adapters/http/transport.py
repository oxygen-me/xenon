"""Bounded HTTP(S) response streams with explicit redirect and range policy."""

from dataclasses import dataclass, field
from hashlib import sha256
from http.client import HTTPException
import math
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from xenon.features.downloads.validation.direct import (
    validate_direct_redirect,
    validate_direct_url,
)
from xenon.shared.errors import OperationCancelledError, OperationError, ValidationError


_MAX_REDIRECTS = 5
_MAX_READ = 1024 * 1024
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_ETAG = re.compile(r'"[\x21\x23-\x7e\x80-\xff]*"')
_LENGTH = re.compile(r"[0-9]{1,19}")
_RANGE = re.compile(r"bytes ([0-9]{1,19})-([0-9]{1,19})/([0-9]{1,19})")


class DirectTransportError(OperationError):
    """A direct transfer response or connection could not be trusted."""


class DirectResumeRejected(DirectTransportError):
    """The saved partial cannot be extended by this response."""


def resource_key(url: str) -> str:
    """Identify the exact HTTP resource without retaining its URL or query."""

    validate_direct_url(url)
    return sha256(urldefrag(url).url.encode("utf-8")).hexdigest()


def strong_etag(value: str | None) -> str | None:
    if isinstance(value, str) and _ETAG.fullmatch(value):
        return value
    return None


@dataclass(frozen=True)
class ResumeRange:
    """Conditional range for the previously observed final resource only."""

    offset: int
    etag: str = field(repr=False)
    resource_key: str
    total_bytes: int | None = None

    def __post_init__(self) -> None:
        if (
            type(self.offset) is not int
            or self.offset <= 0
            or strong_etag(self.etag) is None
            or not isinstance(self.resource_key, str)
            or re.fullmatch(r"[0-9a-f]{64}", self.resource_key) is None
            or (
                self.total_bytes is not None
                and (type(self.total_bytes) is not int or self.total_bytes <= self.offset)
            )
        ):
            raise ValidationError("Invalid conditional download range.")


class _ManualRedirects(HTTPRedirectHandler):
    """Return redirect responses without urllib following their locations."""

    def http_error_302(self, req, fp, code, msg, headers):
        return fp

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _opener(url: str):
    handlers = [_ManualRedirects()]
    if urlsplit(url).scheme == "https":
        from xenon.infrastructure.network.https import create_https_context

        handlers.append(HTTPSHandler(context=create_https_context()))
    return build_opener(*handlers)


def _single_header(headers, name: str) -> str | None:
    values = headers.get_all(name, [])
    if len(values) > 1:
        raise DirectTransportError(f"Ambiguous {name} response header.")
    return values[0].strip() if values else None


def _content_length(headers) -> int | None:
    value = _single_header(headers, "Content-Length")
    if value is None:
        return None
    if _LENGTH.fullmatch(value) is None:
        raise DirectTransportError("Invalid response content length.")
    return int(value)


class DirectHttpResponse:
    """An owned response; reads are bounded and verify known framing length."""

    def __init__(self, response, *, url: str, resume: ResumeRange | None) -> None:
        self._response = response
        self._received = 0
        self._closed = False
        self.resource_key = resource_key(url)
        self.status = response.status
        headers = response.headers

        encoding = _single_header(headers, "Content-Encoding")
        if encoding is not None and encoding.lower() != "identity":
            raise DirectTransportError("The server did not provide identity encoding.")

        length = _content_length(headers)
        transfer = _single_header(headers, "Transfer-Encoding")
        if transfer is not None and (transfer.lower() != "chunked" or length is not None):
            raise DirectTransportError("Unsupported or ambiguous response framing.")

        self.etag = strong_etag(_single_header(headers, "ETag"))
        content_range = _single_header(headers, "Content-Range")

        if resume is None:
            if self.status != 200 or content_range is not None:
                raise DirectTransportError("Expected a complete file response.")
            self.total_bytes = length
            self.expected_bytes = length
        else:
            match = _RANGE.fullmatch(content_range or "")
            if self.status != 206 or match is None:
                raise DirectResumeRejected("The server did not honor the requested range.")
            start, end, total = map(int, match.groups())
            if (
                self.resource_key != resume.resource_key
                or self.etag != resume.etag
                or start != resume.offset
                or end != total - 1
                or start > end
                or (resume.total_bytes is not None and total != resume.total_bytes)
                or (length is not None and length != end - start + 1)
            ):
                raise DirectResumeRejected("The response does not match the retained partial.")
            self.total_bytes = total
            self.expected_bytes = end - start + 1

    def read(self, size: int) -> bytes:
        if self._closed:
            raise RuntimeError("The download response is closed.")
        if type(size) is not int or not 0 < size <= _MAX_READ:
            raise ValueError("A bounded positive read size is required.")
        try:
            # HTTPResponse.read1 returns available bytes rather than
            # waiting to fill a large buffer on a slow connection.
            # The worker can therefore check cancellation between reads.
            data = self._response.read1(size)
        except (OSError, HTTPException):
            raise DirectTransportError("The download response was interrupted.") from None

        self._received += len(data)
        if self.expected_bytes is not None and (
            self._received > self.expected_bytes
            or (not data and self._received != self.expected_bytes)
        ):
            raise DirectTransportError("The response length did not match the expected size.")
        return data

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._response.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()


class DirectHttpTransport:
    """Open a verified resource; callers own and close the returned stream."""

    def __init__(self, *, timeout: float = 15.0) -> None:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool):
            raise ValueError("A finite, positive network timeout is required.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("A finite, positive network timeout is required.")
        self._timeout = timeout

    def open(
        self,
        url: str,
        *,
        allow_insecure_http: bool = False,
        resume: ResumeRange | None = None,
        is_cancelled=None,
    ) -> DirectHttpResponse:
        validate_direct_url(url)
        if type(allow_insecure_http) is not bool:
            raise ValidationError("HTTP consent must be boolean.")
        if urlsplit(url).scheme == "http" and not allow_insecure_http:
            raise ValidationError("Unencrypted HTTP downloads require explicit consent.")

        current = urldefrag(url).url
        for redirect_count in range(_MAX_REDIRECTS + 1):
            if is_cancelled is not None and is_cancelled():
                raise OperationCancelledError("Download cancelled.")

            headers = {"Accept-Encoding": "identity", "User-Agent": "Xenon"}
            # Validators are scoped to the exact final resource, not blindly
            # forwarded across redirects or attached to an unrelated origin.
            ranged = resume is not None and resource_key(current) == resume.resource_key
            if ranged:
                headers["Range"] = f"bytes={resume.offset}-"
                headers["If-Range"] = resume.etag

            try:
                request = Request(current, headers=headers, method="GET")
                response = _opener(current).open(request, timeout=self._timeout)
            except HTTPError as error:
                error.close()
                if resume is not None and error.code == 416:
                    raise DirectResumeRejected("The server rejected the requested range.") from None
                raise DirectTransportError(f"Download failed (HTTP {error.code}).") from None
            except (URLError, OSError, HTTPException, ValueError):
                raise DirectTransportError("Unable to open the download response.") from None

            try:
                if is_cancelled is not None and is_cancelled():
                    raise OperationCancelledError("Download cancelled.")

                if response.status in _REDIRECTS:
                    if redirect_count == _MAX_REDIRECTS:
                        raise DirectTransportError("Too many download redirects.")
                    location = _single_header(response.headers, "Location")
                    if not location or any(
                        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\"
                        for ch in location
                    ):
                        raise DirectTransportError("Invalid download redirect.")
                    try:
                        destination = urljoin(current, location)
                        validate_direct_redirect(current, destination)
                    except (ValueError, ValidationError):
                        raise DirectTransportError("Invalid or insecure download redirect.") from None
                    current = urldefrag(destination).url
                    response.close()
                    continue

                if resume is not None and not ranged:
                    raise DirectResumeRejected("The download redirected to a different resource.")

                return DirectHttpResponse(response, url=current, resume=resume)
            except BaseException:
                response.close()
                raise

        raise DirectTransportError("Too many download redirects.")
