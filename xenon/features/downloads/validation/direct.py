"""Structural validation for direct downloads, without network or file I/O."""

import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

from xenon.features.downloads.domain.direct import DirectDownloadRequest
from xenon.features.downloads.validation.request import validate_download_url
from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path
from xenon.shared.files.staging import is_direct_staging_path


def validate_direct_url(url: str) -> None:
    """Accept the same ordinary HTTP(S) URL syntax as media downloads."""

    try:
        validate_download_url(url)
    except ValidationError as error:
        raise ValidationError("A valid HTTP or HTTPS file URL is required.") from error


def validate_direct_redirect(source: str, destination: str) -> None:
    """Validate a resolved redirect without permitting an HTTPS downgrade."""

    validate_direct_url(source)
    validate_direct_url(destination)

    if urlsplit(source).scheme == "https" and urlsplit(destination).scheme != "https":
        raise ValidationError("An HTTPS download cannot redirect to HTTP.")


def validate_direct_filename(filename: str) -> None:
    """Require a single safe Windows filename, with or without an extension."""

    if (
        not isinstance(filename, str)
        or not filename
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
        or any(ord(character) < 32 or ord(character) == 127 for character in filename)
    ):
        raise ValidationError("A valid local filename is required.")

    try:
        length = len(filename.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        raise ValidationError("The filename contains invalid characters.") from None

    if length > 255:
        raise ValidationError("The filename is too long.")

    validate_local_path(Path(filename))


def suggest_direct_filename(url: str) -> str:
    """Suggest only the decoded final URL segment, never a server path."""

    validate_direct_url(url)

    try:
        filename = unquote(urlsplit(url).path.rsplit("/", 1)[-1], errors="strict")
        validate_direct_filename(filename)
    except (UnicodeError, ValidationError):
        return "download"

    return filename


def validate_direct_request(request: DirectDownloadRequest) -> None:
    """Validate an explicit transfer before the adapter can open a stream."""

    validate_direct_url(request.url)

    for flag in (request.overwrite, request.resume, request.allow_insecure_http):
        if type(flag) is not bool:
            raise ValidationError("Download permissions must be boolean.")

    if urlsplit(request.url).scheme == "http" and not request.allow_insecure_http:
        raise ValidationError("Unencrypted HTTP downloads require explicit consent.")

    path = request.output_path
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        raise ValidationError("The download destination must be an absolute local path.")

    if is_direct_staging_path(path):
        raise ValidationError("Cannot save into a direct-download staging directory.")
    validate_direct_filename(path.name)
    if os.name == "nt":
        validate_local_path(path)
