"""Local-only review of a batch of direct file transfers."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

from xenon.features.downloads.domain.direct import DirectDownloadRequest
from xenon.features.downloads.validation.direct import (
    suggest_direct_filename, validate_direct_filename, validate_direct_request,
    validate_direct_url,
)
from xenon.shared.errors import ValidationError
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import DestinationClaim


@dataclass(frozen=True)
class DirectBatchEntry:
    line: int
    url: str = field(repr=False)
    filename: str
    included: bool = True
    allow_http: bool = False
    replacement: DestinationClaim | None = None

    @property
    def source_label(self) -> str:
        try:
            validate_direct_url(self.url)
            host = urlsplit(self.url).hostname or ""
        except ValidationError:
            host = "Invalid URL"
        return f"{self.line} · {host}"


@dataclass(frozen=True)
class DirectBatchReview:
    entry: DirectBatchEntry
    status: str
    claim: DestinationClaim | None = None
    needs_http: bool = False
    needs_replace: bool = False
    request: DirectDownloadRequest | None = None


def parse_batch_links(text: str) -> tuple[DirectBatchEntry, ...]:
    if len(text) > 256_000:
        raise ValidationError("The link list is too large.")
    entries = []
    for line, raw in enumerate(text.splitlines(), 1):
        url = raw.strip()
        if not url:
            continue
        if len(entries) >= MAX_BATCH_SIZE:
            raise ValidationError(f"Enter at most {MAX_BATCH_SIZE} links per batch.")
        try:
            filename = suggest_direct_filename(url)
        except ValidationError:
            filename = ""
        entries.append(DirectBatchEntry(line, url, filename))
    if not entries:
        raise ValidationError("Enter at least one file URL.")
    return tuple(entries)


def review_batch(
    entries: tuple[DirectBatchEntry, ...], directory: Path,
    *, retained: tuple[Path, ...] = (),
    is_reserved: Callable[[DestinationClaim], bool] = lambda _: False,
) -> tuple[DirectBatchReview, ...]:
    retained_paths = set()
    for path in retained:
        retained_paths.add(str(path).casefold())
        try:
            retained_paths.add(str(path.parent.resolve(strict=True) / path.name).casefold())
        except (OSError, RuntimeError, ValueError):
            pass

    reviews = []
    claim_rows = {}
    duplicates = set()
    for index, entry in enumerate(entries):
        if not entry.included:
            reviews.append(DirectBatchReview(entry, "Excluded"))
            continue
        claim = None
        needs_http = False
        needs_replace = False
        request = None
        try:
            validate_direct_url(entry.url)
            needs_http = urlsplit(entry.url).scheme == "http"
            validate_direct_filename(entry.filename)
            if not directory.is_absolute() or ".." in directory.parts:
                raise ValidationError("Choose an absolute output folder.")
            path = directory / entry.filename
            # Validate structural constraints before touching the destination.
            validate_direct_request(DirectDownloadRequest(
                entry.url, path, allow_insecure_http=True,
            ))
            claim = DestinationClaim.capture(path)
            needs_replace = claim.file_signature is not None
            for key in claim.keys:
                if key in claim_rows:
                    duplicates.update((index, claim_rows[key]))
                else:
                    claim_rows[key] = index

            if str(claim.canonical).casefold() in retained_paths:
                status = "Retained partial: resume in Single file or rename."
            elif is_reserved(claim):
                status = "Output reserved by another task."
            elif needs_http and not entry.allow_http:
                status = "Allow HTTP to continue."
            elif needs_replace and entry.replacement != claim:
                status = "Confirm replacement."
            else:
                request = DirectDownloadRequest(
                    entry.url, path, overwrite=needs_replace,
                    allow_insecure_http=needs_http and entry.allow_http,
                )
                status = "Ready"
        except ValidationError as error:
            status = str(error)
        # A replaced/removed destination or changed parent invalidates prior consent.
        if entry.replacement is not None and entry.replacement != claim:
            entry = replace(entry, replacement=None)
        reviews.append(DirectBatchReview(entry, status, claim, needs_http, needs_replace, request))

    for index in duplicates:
        reviews[index] = replace(reviews[index], status="Duplicate output: rename or exclude.", request=None)
    return tuple(reviews)
