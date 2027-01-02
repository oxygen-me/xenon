"""Identity binding and stale-source checks for non-destructive media work."""

from dataclasses import dataclass
from pathlib import Path
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path


@dataclass(frozen=True)
class SourceIdentity:
    """Filesystem fingerprint captured before inspection.

    Used to detect changes across inspection and export; not a content hash.
    """

    path: Path
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int


def capture_source_identity(path: Path) -> SourceIdentity:
    """Capture an ordinary nonempty file without following linked paths."""
    try:
        before = inspect_ordinary_local_path(path)
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0:
            raise ValidationError("Choose a nonempty regular media file.")
        resolved = path.resolve(strict=True)
        after = inspect_ordinary_local_path(resolved)
        first = identity_from_stat(resolved, before)
        if first != identity_from_stat(resolved, after):
            raise ValidationError("The source changed while opening. Try again.")
        return first
    except (OSError, RuntimeError) as error:
        raise ValidationError("Unable to access the selected media file.") from error


def identity_from_stat(path, info) -> SourceIdentity:
    return SourceIdentity(
        path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
    )


def verify_source_identity(expected: SourceIdentity) -> None:
    """Refuse a stale timeline if the original file has changed or disappeared."""
    if not isinstance(expected, SourceIdentity):
        raise ValidationError("Invalid editor source identity.")
    try:
        current = capture_source_identity(expected.path)
    except ValidationError as error:
        raise ValidationError("The source is no longer available. Reopen it.") from error
    if current != expected:
        raise ValidationError("The source changed. Reopen it before editing or exporting.")


