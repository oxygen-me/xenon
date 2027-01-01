"""In-process exclusive destination reservations and queued-start verification."""

from dataclasses import dataclass
from pathlib import Path
from os import name as os_name, stat_result
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path


def _validate_path(path: Path) -> None:
    if os_name == "nt":
        validate_local_path(path)


def _identity(info: stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _signature(info: stat_result) -> tuple[int, int, int, int, int]:
    return (*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _linked(info: stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


@dataclass(frozen=True)
class DestinationClaim:
    requested: Path
    canonical: Path
    parent_identity: tuple[int, int]
    file_signature: tuple[int, int, int, int, int] | None
    keys: frozenset[tuple]

    @classmethod
    def capture(cls, path: Path) -> "DestinationClaim":
        if not isinstance(path, Path) or not path.name or path.name in (".", ".."):
            raise ValidationError("A local output filename is required.")
        _validate_path(path)
        try:
            expanded = path.expanduser()
            _validate_path(expanded)
            parent = expanded.parent.resolve(strict=True)
            _validate_path(parent)
            parent_info = parent.stat()
            if not stat.S_ISDIR(parent_info.st_mode):
                raise ValidationError("The output directory is invalid.")
            canonical = parent / expanded.name
            _validate_path(canonical)
            identity = _identity(parent_info)
            # Conservative Windows case-insensitive matching, including the
            # directory identity for alternate paths to an existing parent.
            keys = {("path", str(canonical).casefold())}
            if identity[1]:
                keys.add(("entry", *identity, canonical.name.casefold()))
            signature = None
            try:
                info = canonical.lstat()
            except FileNotFoundError:
                pass
            else:
                if _linked(info) or not stat.S_ISREG(info.st_mode):
                    raise ValidationError("The output destination must be a regular, non-linked file.")
                signature = _signature(info)
                if signature[1]:
                    keys.add(("file", *signature[:2]))
                # Resolve an existing filename as well, to catch Windows
                # short-name aliases even when its file identity is replaced.
                resolved_leaf = canonical.resolve(strict=True)
                _validate_path(resolved_leaf)
                keys.add(("path", str(resolved_leaf).casefold()))
            return cls(path, canonical, identity, signature, frozenset(keys))
        except (OSError, RuntimeError, ValueError) as error:
            raise ValidationError(f"Unable to inspect output destination: {path}") from error

    def verify(self) -> None:
        current = self.capture(self.requested)
        if (
            current.canonical != self.canonical
            or current.parent_identity != self.parent_identity
            or current.file_signature != self.file_signature
        ):
            raise ValidationError("The output destination changed since it was prepared. Review and submit it again.")


@dataclass(frozen=True)
class SourceClaim:
    requested: Path
    file: DestinationClaim

    @classmethod
    def capture(cls, path: Path) -> "SourceClaim":
        if not isinstance(path, Path):
            raise ValidationError("A local source filename is required.")
        _validate_path(path)
        try:
            resolved = path.expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError) as error:
            raise ValidationError(f"Unable to inspect source file: {path}") from error
        file = DestinationClaim.capture(resolved)
        if file.file_signature is None:
            raise ValidationError(f"Source file does not exist: {path}")
        return cls(path, file)

    def verify(self) -> None:
        current = self.capture(self.requested)
        if current.file != self.file:
            raise ValidationError("A source file changed since it was prepared. Review and submit it again.")


class DestinationReservations:
    """Exclusive writers and shared readers for submitted local file operations."""

    def __init__(self):
        self._claims: dict[str, DestinationClaim] = {}
        self._sources: dict[str, frozenset[tuple]] = {}
        self._owners: dict[tuple, str] = {}
        self._readers: dict[tuple, set[str]] = {}

    def conflicts_with_output(self, claim: DestinationClaim) -> bool:
        return any(key in self._owners or key in self._readers for key in claim.keys)

    def conflicts_with_source(self, claim: SourceClaim) -> bool:
        return any(key in self._owners for key in claim.file.keys)

    def reserve_many(self, claims: dict[str, DestinationClaim],
                     sources: dict[str, tuple[SourceClaim, ...]] | None = None) -> None:
        sources = sources or {}
        proposed_writes = {}
        proposed_reads = {
            task_id: frozenset(key for source in items for key in source.file.keys)
            for task_id, items in sources.items()
        }
        for task_id in claims.keys() | proposed_reads.keys():
            if task_id in self._claims or task_id in self._sources:
                raise RuntimeError("Task already holds a file reservation.")

        for task_id, claim in claims.items():
            for key in claim.keys:
                if key in self._owners or key in proposed_writes or key in self._readers:
                    raise ValidationError(f"Output destination is already reserved: {claim.canonical}")
                proposed_writes[key] = task_id
        for task_id, keys in proposed_reads.items():
            if any(key in self._owners or key in proposed_writes for key in keys):
                raise ValidationError("A task source is also reserved as an output destination.")

        # Nothing changes until all claims pass, including within-batch
        # conflicts. No placeholder files or filesystem mutations.
        self._claims.update(claims)
        self._owners.update(proposed_writes)
        self._sources.update(proposed_reads)
        for task_id, keys in proposed_reads.items():
            for key in keys:
                self._readers.setdefault(key, set()).add(task_id)

    def release(self, task_id: str) -> None:
        claim = self._claims.pop(task_id, None)
        if claim is not None:
            for key in claim.keys:
                del self._owners[key]
        for key in self._sources.pop(task_id, ()):
            self._readers[key].remove(task_id)
            if not self._readers[key]:
                del self._readers[key]
