"""Permanent, version-independent migration of the legacy user profile.

The caller must hold the common startup guard and, when migrating, the
legacy application's profile lock. This module never opens live services
or changes the source. On success the legacy tree remains a recovery copy.
"""

from collections.abc import Callable
import hashlib
import json
import os
import shutil
import stat
from enum import Enum
from pathlib import Path
from tempfile import mkdtemp

from xenon.shared.errors import ConfigurationError

MIGRATION_ID = "legacy-name-layout-v1"
COMPLETION_MARKER = ".xenon-profile-migration.json"
STAGING_PREFIX = ".xenon-profile-migration-"

# SQLite's WAL/rollback journal may contain committed or recovery data.
# Its shared-memory file, thumbnail caches, locks and staged updates are
# deliberately excluded. Unknown root entries stay in the legacy tree.
_FILES = (
    "settings.json", "appearance.json", "library.sqlite3",
    "library.sqlite3-wal", "library.sqlite3-journal",
    "library-preferences.json", "torrents.json",
)
_DIRECTORIES = ("torrents.json.resume", "tools")
_OWNED = frozenset((*_FILES, *_DIRECTORIES))
_MANAGED_SETTINGS = {
    "ffmpeg_directory": Path("tools/ffmpeg/bin"),
    "ytdlp_path": Path("tools/yt-dlp/yt-dlp.exe"),
}
_JSON_LIMIT = 256 * 1024


class ProfileMigrationError(ConfigurationError):
    """Startup must stop instead of opening an incomplete or conflicting root."""


class ProfileState(Enum):
    FRESH = "fresh"
    CANONICAL = "canonical"
    LEGACY = "legacy"


def _info(path: Path, *, directory: bool | None = None):
    """Check an entry without following a symlink or Windows reparse point."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (directory is not None and stat.S_ISDIR(info.st_mode) != directory)):
        raise ProfileMigrationError(f"Unsafe profile entry: {path}")
    return info


def validate_profile_roots(legacy: Path, canonical: Path) -> None:
    if (not legacy.is_absolute() or not canonical.is_absolute()
            or legacy == canonical or legacy.parent != canonical.parent
            or ".." in legacy.parts or ".." in canonical.parts):
        raise ProfileMigrationError("The profile roots must be distinct absolute siblings.")
    _info(legacy.parent, directory=True)
    _info(legacy, directory=True)
    _info(canonical, directory=True)


def _owned_entries(root: Path) -> tuple[str, ...]:
    return tuple(sorted(
        [name for name in _FILES if _info(root / name, directory=False) is not None]
        + [name for name in _DIRECTORIES if _info(root / name, directory=True) is not None]
    ))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _read_json(path: Path):
    with path.open("rb") as stream:
        data = stream.read(_JSON_LIMIT + 1)
    if len(data) > _JSON_LIMIT:
        raise ValueError("Oversized JSON document.")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)


def _write_json(path: Path, document: dict, *, mode: str) -> None:
    data = json.dumps(document, indent=2, ensure_ascii=True).encode("utf-8") + b"\n"
    with path.open(mode) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _check_marker(root: Path) -> bool:
    marker = root / COMPLETION_MARKER
    if _info(marker, directory=False) is None:
        return False
    try:
        document = _read_json(marker)
        if (not isinstance(document, dict)
                or set(document) != {"migration", "entries"}
                or document["migration"] != MIGRATION_ID
                or not isinstance(document["entries"], list)
                or not document["entries"]
                or any(not isinstance(name, str) or name not in _OWNED
                       for name in document["entries"])
                or len(set(document["entries"])) != len(document["entries"])):
            raise ValueError("Invalid completion record.")
    except (ValueError, RecursionError) as error:
        raise ProfileMigrationError(
            f"Invalid migration completion record at {marker}. Preserve both profiles for recovery."
        ) from error
    if not _owned_entries(root):
        raise ProfileMigrationError(
            f"Migration record exists but the canonical profile has no recognized state: {root}"
        )
    return True


def inspect_profile(legacy: Path, canonical: Path) -> ProfileState:
    """Discover the layout without creating, deleting or recursively scanning it."""
    try:
        validate_profile_roots(legacy, canonical)
        canonical_exists = _info(canonical, directory=True) is not None
        if canonical_exists and _check_marker(canonical):
            # The source is now a backup, not a second active profile.
            return ProfileState.CANONICAL
        if _owned_entries(legacy):
            if canonical_exists:
                raise ProfileMigrationError(
                    f"Conflicting profiles: {legacy} and {canonical}. "
                    "Neither will be overwritten; resolve the conflict before starting Xenon."
                )
            return ProfileState.LEGACY
        if not canonical_exists and _info(legacy.parent, directory=True) is not None:
            # With no source or published target, an abandoned stage may be
            # the only remaining recovery copy. Never start a blank profile.
            if any(path.name.startswith(STAGING_PREFIX) for path in legacy.parent.iterdir()):
                raise ProfileMigrationError(
                    f"Unpublished profile migration data remains in {legacy.parent}. "
                    "Recover the legacy profile before starting Xenon."
                )
        return ProfileState.CANONICAL if canonical_exists else ProfileState.FRESH
    except OSError as error:
        raise ProfileMigrationError(
            f"Unable to inspect the Xenon profiles: {legacy} and {canonical}: {error}"
        ) from error


def _inventory(root: Path, entries: tuple[str, ...]) -> dict[Path, os.stat_result]:
    result = {}

    def visit(relative: Path, *, directory: bool | None = None) -> None:
        info = _info(root / relative, directory=directory)
        if info is None:
            raise ProfileMigrationError(f"Profile entry disappeared: {root / relative}")
        result[relative] = info
        if stat.S_ISDIR(info.st_mode):
            for child in sorted((root / relative).iterdir()):
                visit(relative / child.name)

    for name in entries:
        visit(Path(name), directory=name in _DIRECTORIES)
    return result


def _signature(info: os.stat_result) -> tuple:
    # Ignore access time, which hashing/copying may change.
    return (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            info.st_dev, info.st_ino)


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _copy_verified(legacy: Path, stage: Path, inventory: dict[Path, os.stat_result],
                   progress: Callable[[int | None, str], None] | None = None) -> None:
    # Measure verified bytes, not time elapsed. Count zero-byte files and
    # directories too so a small/empty profile still advances.
    total = sum(max(1, info.st_size) if stat.S_ISREG(info.st_mode) else 1
                for info in inventory.values())
    completed = 0
    for relative, before in inventory.items():
        source = legacy / relative
        destination = stage / relative
        current = _info(source)
        if current is None or _signature(current) != _signature(before):
            raise ProfileMigrationError(f"Profile changed during migration: {source}")
        if stat.S_ISDIR(before.st_mode):
            destination.mkdir()
        else:
            # Flush each staged file before publishing the completion record.
            # Never copy source permissions, hardlinks, or reparse points.
            with source.open("rb") as reader, destination.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())
            if _digest(source) != _digest(destination):
                raise ProfileMigrationError(f"Profile copy verification failed: {source}")
        completed += max(1, before.st_size) if stat.S_ISREG(before.st_mode) else 1
        if progress is not None:
            progress(95 * completed // total, "Copying and verifying profile data…")


def _rebase_managed_settings(legacy: Path, stage: Path, canonical: Path) -> None:
    settings = stage / "settings.json"
    if not settings.is_file():
        return
    try:
        document = _read_json(settings)
    except (ValueError, RecursionError):
        # Preserve an invalid/unsupported settings file verbatim. The existing
        # settings recovery UI owns recovery; migration must not reset it.
        return
    if (not isinstance(document, dict)
            or set(document) != {"version", *_MANAGED_SETTINGS}
            or type(document["version"]) is not int or document["version"] != 1
            or any(value is not None and (not isinstance(value, str) or not value)
                   for key, value in document.items() if key != "version")):
        return

    changed = False
    for key, relative in _MANAGED_SETTINGS.items():
        value = document[key]
        is_directory = key == "ffmpeg_directory"
        # Path equality respects Windows casing and separators, but does
        # not rewrite arbitrary paths or normalize a traversal into a match.
        if (value is not None and Path(value) == legacy / relative
                and _info(stage / relative, directory=is_directory) is not None):
            document[key] = str(canonical / relative)
            changed = True
    if changed:
        _write_json(settings, document, mode="wb")


def migrate_profile(legacy: Path, canonical: Path, *,
                    progress: Callable[[int | None, str], None] | None = None) -> bool:
    """Publish a verified profile if needed; return whether one was migrated.

    The caller provides exclusive startup/legacy ownership. An interruption
    before publication leaves the source intact; an abandoned private stage
    is never used as an active profile. A later launch can retry from source.
    """
    if inspect_profile(legacy, canonical) is not ProfileState.LEGACY:
        return False

    stage = None
    try:
        if progress is not None:
            progress(None, "Inspecting legacy profile…")
        entries = _owned_entries(legacy)
        if not entries:
            raise ProfileMigrationError("Legacy profile changed during migration.")
        inventory = _inventory(legacy, entries)
        if ("library.sqlite3" not in entries
                and any(name in entries for name in ("library.sqlite3-wal", "library.sqlite3-journal"))):
            raise ProfileMigrationError("Legacy SQLite recovery data has no matching database.")
        if ("torrents.json" not in entries
                and any(path.parts[0] == "torrents.json.resume" and len(path.parts) > 1
                        for path in inventory)):
            raise ProfileMigrationError("Legacy torrent resume data has no matching registry.")
        required = sum(info.st_size for info in inventory.values()
                       if stat.S_ISREG(info.st_mode))
        if shutil.disk_usage(legacy.parent).free < required:
            raise ProfileMigrationError("Insufficient disk space for a safe profile migration.")

        stage = Path(mkdtemp(prefix=STAGING_PREFIX, dir=legacy.parent))
        if progress is not None:
            progress(0, "Copying and verifying profile data…")
        _copy_verified(legacy, stage, inventory, progress)
        if progress is not None:
            progress(97, "Checking profile consistency…")
        # Recheck the complete inventory before publishing, including SQLite
        # sidecars or recovery directories that could appear during copying.
        after = _inventory(legacy, _owned_entries(legacy))
        if ({path: _signature(info) for path, info in after.items()}
                != {path: _signature(info) for path, info in inventory.items()}):
            raise ProfileMigrationError("Legacy profile changed during migration.")

        _rebase_managed_settings(legacy, stage, canonical)
        if progress is not None:
            progress(99, "Publishing migrated profile…")
        _write_json(stage / COMPLETION_MARKER,
                    {"migration": MIGRATION_ID, "entries": list(entries)}, mode="xb")
        if _info(canonical, directory=True) is not None:
            raise ProfileMigrationError(f"Destination appeared during migration: {canonical}")
        # Staging and the destination are siblings, on the same filesystem.
        # Windows rename will fail instead of replacing an existing target.
        stage.rename(canonical)
        stage = None
        if progress is not None:
            progress(100, "Migration complete.")
        return True
    except (OSError, ProfileMigrationError, RecursionError) as error:
        cleanup = ""
        if stage is not None:
            try:
                shutil.rmtree(stage)
            except OSError:
                cleanup = f" Unpublished staging data remains at {stage}."
        raise ProfileMigrationError(
            f"Unable to migrate {legacy} to {canonical}. "
            f"The legacy profile was left intact: {error}.{cleanup}"
        ) from error
