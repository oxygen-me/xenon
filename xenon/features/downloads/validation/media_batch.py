"""Review inspected remote media against a common batch download policy."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from os.path import splitext
from urllib.parse import urlsplit

from xenon.features.downloads.domain.models import DownloadMode, DownloadRequest
from xenon.features.downloads.domain.remote_media import RemoteMediaInfo
from xenon.features.downloads.domain.selection import DownloadSelection, resolve_download_selection
from xenon.features.downloads.validation.direct import validate_direct_filename
from xenon.features.downloads.validation.request import validate_download_url
from xenon.shared.errors import ValidationError
from xenon.shared.files.staging import is_incomplete_media_path
from xenon.shared.media.compatibility import CONTAINER_COMPATIBILITY
from xenon.shared.tasks.batches import MAX_BATCH_SIZE
from xenon.shared.tasks.destinations import DestinationClaim


@dataclass(frozen=True)
class MediaBatchEntry:
    line: int
    url: str = field(repr=False)
    valid_url: bool = True
    included: bool = True
    media: RemoteMediaInfo | None = field(default=None, repr=False)
    filename: str = ""
    inspection_status: str = "Not inspected"
    replacement: DestinationClaim | None = None

    @property
    def source_label(self) -> str:
        if not self.valid_url:
            return f"{self.line} · Invalid URL"
        if self.media is not None:
            return f"{self.line} · {self.media.title}"
        return f"{self.line} · {urlsplit(self.url).hostname}"


@dataclass(frozen=True)
class MediaBatchReview:
    entry: MediaBatchEntry
    status: str
    selection: DownloadSelection | None = None
    claim: DestinationClaim | None = None
    request: DownloadRequest | None = None

    @property
    def needs_replace(self) -> bool:
        return self.claim is not None and self.claim.file_signature is not None


def parse_media_batch(text: str) -> tuple[MediaBatchEntry, ...]:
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
            validate_download_url(url)
        except ValidationError:
            entries.append(MediaBatchEntry(line, url, valid_url=False, inspection_status="Invalid URL"))
        else:
            entries.append(MediaBatchEntry(line, url))
    if not entries:
        raise ValidationError("Enter at least one media URL.")
    return tuple(entries)


def available_extensions(mode: DownloadMode) -> tuple[str, ...]:
    return tuple(
        extension for extension, profile in CONTAINER_COMPATIBILITY.items()
        if (mode == DownloadMode.AUDIO_ONLY or profile.video.codecs)
        and (mode == DownloadMode.VIDEO_ONLY or profile.audio.codecs)
    )


def suggest_media_filename(title: str, extension: str) -> str:
    name = "".join(
        "_" if char in '<>:"/\\|?*' or ord(char) < 32 or ord(char) == 127 else char
        for char in title
    ).strip().rstrip(" .")
    name = name.encode("utf-16-le", errors="replace")[:400].decode(
        "utf-16-le", errors="ignore",
    ).rstrip(" .")
    try:
        validate_direct_filename(name + extension)
        if not name:
            raise ValidationError("Empty title.")
    except ValidationError:
        name = "media"
    return name + extension


def with_media(entry: MediaBatchEntry, media: RemoteMediaInfo, extension: str) -> MediaBatchEntry:
    if not isinstance(media, RemoteMediaInfo) or media.url != entry.url:
        return replace(entry, inspection_status="Invalid inspection result")
    return replace(
        entry, media=media, filename=suggest_media_filename(media.title, extension),
        inspection_status="Inspected", replacement=None,
    )


def apply_output_extension(entry: MediaBatchEntry, extension: str) -> MediaBatchEntry:
    if not entry.filename:
        return entry
    stem, _ = splitext(entry.filename)
    return replace(entry, filename=stem + extension, replacement=None)


def review_media_batch(
    entries: tuple[MediaBatchEntry, ...], directory: Path, mode: DownloadMode,
    *, is_reserved: Callable[[DestinationClaim], bool] = lambda _: False,
    format_ids: tuple[str, ...] = (),
) -> tuple[MediaBatchReview, ...]:
    reviews = []
    claim_rows = {}
    duplicates = set()
    for index, entry in enumerate(entries):
        if not entry.included:
            reviews.append(MediaBatchReview(entry, "Excluded"))
            continue
        if entry.media is None:
            reviews.append(MediaBatchReview(entry, entry.inspection_status))
            continue
        selection = claim = request = None
        try:
            validate_direct_filename(entry.filename)
            if not directory.is_absolute() or ".." in directory.parts:
                raise ValidationError("Choose an absolute output folder.")
            path = directory / entry.filename
            if is_incomplete_media_path(path):
                raise ValidationError("Cannot save into an incomplete media staging directory.")
            ids = tuple(item.format_id for item in entry.media.formats)
            if len(ids) != len(set(ids)):
                raise ValidationError("Remote media contains duplicate format IDs.")
            # Bulk automatic selection must not select known protected streams.
            eligible = replace(entry.media, formats=tuple(
                item for item in entry.media.formats if item.has_drm is not True
            ))
            selection = resolve_download_selection(
                entry.url, eligible, extension=path.suffix, mode=mode, format_ids=format_ids,
            )
            claim = DestinationClaim.capture(path)
            if is_incomplete_media_path(claim.canonical):
                raise ValidationError("Cannot save into an incomplete media staging directory.")
            for key in claim.keys:
                if key in claim_rows:
                    duplicates.update((index, claim_rows[key]))
                else:
                    claim_rows[key] = index
            overwrite = claim.file_signature is not None
            if is_reserved(claim):
                status = "Output reserved by another task."
            elif overwrite and entry.replacement != claim:
                status = "Confirm replacement."
            else:
                request = DownloadRequest(
                    entry.url, path, mode, selection.format_ids, overwrite,
                )
                status = "Ready"
        except ValidationError as error:
            status = str(error)
        if entry.replacement is not None and entry.replacement != claim:
            entry = replace(entry, replacement=None)
        reviews.append(MediaBatchReview(entry, status, selection, claim, request))
    for index in duplicates:
        reviews[index] = replace(reviews[index], status="Duplicate output: rename or exclude.", request=None)
    return tuple(reviews)
