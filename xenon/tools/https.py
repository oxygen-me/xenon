"""Verified HTTPS using the operating system's native certificate policy."""
import ssl
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import truststore

from xenon.shared.errors import OperationError


def create_https_context():
    """Use native Windows trust without changing the global ssl module."""
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return context


def _is_https(url):
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https" and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None
            and parsed.port in (None, 443) and not parsed.fragment
        )
    except (TypeError, ValueError):
        return False


class HTTPSOnlyRedirects(HTTPRedirectHandler):
    """Reject a transport downgrade before making the redirected request."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_https(newurl):
            raise OperationError("Insecure download redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_https(request, *, timeout, redirect_handler=None):
    """Open HTTPS with native validation and an optional stricter redirect policy.

    No retries with a weaker TLS policy, global SSL modification or CA
    bundle override are performed.
    """
    url = request.full_url if isinstance(request, Request) else request
    if not _is_https(url):
        raise OperationError("An HTTPS download URL is required.")
    handler = HTTPSOnlyRedirects() if redirect_handler is None else redirect_handler
    return build_opener(
        HTTPSHandler(context=create_https_context()), handler,
    ).open(request, timeout=timeout)
