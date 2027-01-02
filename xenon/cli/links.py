"""Bounded URL arguments and UTF-8 URL lists shared by console downloads."""

from xenon.cli.runtime import _review_source
from xenon.features.downloads.validation.direct import suggest_direct_filename, validate_direct_url
from xenon.features.downloads.validation.direct_batch import DirectBatchEntry, parse_batch_links
from xenon.shared.errors import ValidationError
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import SourceClaim


_MAX_LIST_CHARACTERS = 256_000
_MAX_LIST_BYTES = _MAX_LIST_CHARACTERS * 4 + 3

def read_links(urls: tuple[str, ...], urls_file: str | None) -> tuple[tuple[DirectBatchEntry, ...], SourceClaim | None]:
    if urls_file is not None:
        if urls:
            raise ValidationError("Use URL arguments or --urls-file, not both.")
        try:
            claim = _review_source(urls_file)
            with claim.requested.open("rb") as stream:
                raw = stream.read(_MAX_LIST_BYTES + 1)
            claim.verify()
            if len(raw) > _MAX_LIST_BYTES:
                raise ValidationError("The link list is too large.")
            return parse_batch_links(raw.decode("utf-8-sig")), claim
        except (OSError, UnicodeError) as error:
            raise ValidationError("Unable to read the URL list as UTF-8 text.") from error

    if not 1 <= len(urls) <= MAX_BATCH_SIZE:
        raise ValidationError(f"Expected 1–{MAX_BATCH_SIZE} URLs.")
    if sum(len(url) for url in urls) > _MAX_LIST_CHARACTERS:
        raise ValidationError("The link list is too large.")
    entries = []
    for index, url in enumerate(urls, 1):
        try:
            validate_direct_url(url)
            filename = suggest_direct_filename(url)
        except ValidationError as error:
            raise ValidationError(f"Link {index}: {error}") from None
        entries.append(DirectBatchEntry(index, url, filename))
    return tuple(entries), None


