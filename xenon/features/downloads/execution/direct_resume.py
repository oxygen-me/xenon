"""Persistent recovery records for interrupted direct downloads."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import stat
import tempfile

from xenon.features.downloads.adapters.http.transport import ResumeRange
from xenon.features.downloads.execution.direct_partial import (
    PartialCheckpoint,
    validate_staging_destination,
)
from xenon.shared.errors import ConfigurationError, ValidationError


logger = logging.getLogger(__name__)
_MAX_RECORD = 64 * 1024
_HEX = re.compile(r"[0-9a-f]{64}")
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def destination_key(path: Path) -> str:
    validate_staging_destination(path)
    return sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RetainedDirectDownload:
    """Only closed, validated partial data can be registered for recovery."""

    destination: Path
    request_key: str
    checkpoint: PartialCheckpoint
    condition: ResumeRange
    digest: str

    def __post_init__(self) -> None:
        validate_staging_destination(self.destination)
        if (
            not isinstance(self.request_key, str) or _HEX.fullmatch(self.request_key) is None
            or not isinstance(self.digest, str) or _HEX.fullmatch(self.digest) is None
            or self.condition.offset != self.checkpoint.size
        ):
            raise ValidationError("Invalid retained download record.")


def _ordinary(info: os.stat_result, *, directory: bool = False) -> bool:
    return (
        not getattr(info, "st_file_attributes", 0) & _REPARSE
        and (stat.S_ISDIR(info.st_mode) if directory else
             stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    )


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate recovery record field.")
        result[key] = value
    return result


def _decode(data: bytes) -> RetainedDirectDownload:
    if len(data) > _MAX_RECORD:
        raise ConfigurationError("The retained download record is too large.")
    try:
        doc = json.loads(data, object_pairs_hook=_unique_fields)
        if type(doc) is not dict or type(doc.get("version")) is not int:
            raise ValueError("Invalid version.")
        if doc.pop("version") != 1 or set(doc) != {
            "destination", "request_key", "checkpoint", "condition", "digest",
        }:
            raise ValueError("Invalid fields.")
        if not isinstance(doc["destination"], str):
            raise ValueError("Invalid destination.")
        checkpoint = doc["checkpoint"]
        for key in ("parent_identity", "directory_identity", "file_signature"):
            if not isinstance(checkpoint[key], list):
                raise ValueError("Invalid identity.")
            checkpoint[key] = tuple(checkpoint[key])
        if checkpoint["original_destination"] is not None:
            if not isinstance(checkpoint["original_destination"], list):
                raise ValueError("Invalid destination identity.")
            checkpoint["original_destination"] = tuple(checkpoint["original_destination"])
        return RetainedDirectDownload(
            Path(doc["destination"]), doc["request_key"], PartialCheckpoint(**checkpoint),
            ResumeRange(**doc["condition"]), doc["digest"],
        )
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, ValidationError):
        raise ConfigurationError("The retained download record is invalid.") from None


class DirectResumeStore:
    """One atomic record per destination in the application's data directory.

    No raw URL, query string or arbitrary staging path is persisted.
    """

    def __init__(self, root: Path) -> None:
        if not isinstance(root, Path) or not root.is_absolute() or ".." in root.parts:
            raise ValidationError("An absolute recovery directory is required.")
        self._root = root

    def _prepare_root(self, *, create: bool) -> bool:
        # Check each component before creating or reading anything below it.
        for directory in (*reversed(self._root.parents), self._root):
            try:
                info = directory.lstat()
            except FileNotFoundError:
                if not create:
                    return False
                directory.mkdir(exist_ok=True)
                info = directory.lstat()
            if not _ordinary(info, directory=True):
                raise ConfigurationError("The download recovery directory is unsafe.")
        return True

    def _path(self, destination: Path) -> Path:
        return self._root / (destination_key(destination) + ".json")

    def _read(self, path: Path) -> RetainedDirectDownload:
        info = path.lstat()
        if not _ordinary(info):
            raise ConfigurationError("The retained download record is not an ordinary file.")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            opened = os.fstat(fd)
            if not _ordinary(opened) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                raise ConfigurationError("The retained download record changed during opening.")
            with os.fdopen(fd, "rb") as stream:
                fd = None
                data = stream.read(_MAX_RECORD + 1)
        finally:
            if fd is not None:
                os.close(fd)
        record = _decode(data)
        if self._path(record.destination) != path:
            raise ConfigurationError("The retained download record belongs to another destination.")
        return record

    def load(self, destination: Path) -> RetainedDirectDownload | None:
        path = self._path(destination)
        try:
            if not self._prepare_root(create=False):
                return None
            try:
                return self._read(path)
            except FileNotFoundError:
                return None
        except OSError as error:
            raise ConfigurationError("Unable to read the retained download record.") from error

    def save(self, record: RetainedDirectDownload) -> None:
        path = self._path(record.destination)
        document = asdict(record)
        document["destination"] = str(record.destination)
        document["version"] = 1
        data = json.dumps(document, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        if len(data) > _MAX_RECORD:
            raise ConfigurationError("The retained download record is too large.")
        temporary = None
        try:
            self._prepare_root(create=True)
            # Refuse to replace an invalid or unrelated existing record.
            if path.exists() or path.is_symlink():
                self._read(path)
            fd, name = tempfile.mkstemp(prefix=".resume-", dir=self._root)
            temporary = Path(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            temporary = None
        except OSError as error:
            raise ConfigurationError("Unable to save the retained download record.") from error
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Unable to clean up a temporary recovery record.")

    def remove(self, destination: Path) -> None:
        """Remove only the registry record, never a referenced download file."""

        path = self._path(destination)
        try:
            if not self._prepare_root(create=False):
                return
            try:
                info = path.lstat()
            except FileNotFoundError:
                return
            if not _ordinary(info):
                raise ConfigurationError("The retained download record is not an ordinary file.")
            path.unlink()
        except OSError as error:
            raise ConfigurationError("Unable to remove the retained download record.") from error

    def list_records(self) -> tuple[RetainedDirectDownload, ...]:
        """Discover valid registrations after restart without a directory scan of media."""

        try:
            if not self._prepare_root(create=False):
                return ()
            return tuple(
                self._read(path) for path in sorted(self._root.glob("*.json"))
                if _HEX.fullmatch(path.stem)
            )
        except OSError as error:
            raise ConfigurationError("Unable to enumerate retained downloads.") from error
