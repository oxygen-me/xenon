"""Serialize discovery/migration and acquire primary profile ownership."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import stat

from PySide6.QtCore import QLockFile

from xenon.application.profile_migration import (
    ProfileState, inspect_profile, migrate_profile, validate_profile_roots,
)
from xenon.shared.errors import ConfigurationError

STARTUP_LOCK_NAME = ".xenon-profile-startup.lock"
PROFILE_LOCK_NAME = "application.lock"
STARTUP_LOCK_TIMEOUT_MS = 15000


def _lock(path: Path) -> QLockFile:
    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ConfigurationError(f"Unsafe Xenon lock path: {path}")
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)
    return lock


@dataclass
class ProfileOwnership:
    """Own the canonical lock and, if present, the old client's lock."""

    directory: Path
    canonical_lock: QLockFile | None = None
    legacy_lock: QLockFile | None = None

    @property
    def forward_only(self) -> bool:
        return self.canonical_lock is None

    def unlock(self) -> None:
        if self.legacy_lock is not None:
            self.legacy_lock.unlock()
            self.legacy_lock = None
        if self.canonical_lock is not None:
            self.canonical_lock.unlock()
            self.canonical_lock = None


def _acquire_legacy(legacy: Path) -> QLockFile | None:
    if not legacy.exists():
        return None
    lock = _lock(legacy / PROFILE_LOCK_NAME)
    if not lock.tryLock(0):
        if lock.error() == QLockFile.LockError.LockFailedError:
            raise ConfigurationError(
                "The legacy Xenon profile is in use. Close the old Xenon application "
                "and start Xenon again."
            )
        raise ConfigurationError(f"Unable to lock the legacy Xenon profile: {legacy}")
    return lock


class MigrationDeclined(ConfigurationError):
    """The user chose to exit rather than migrate their profile."""


def acquire_profile(legacy: Path, canonical: Path, *,
                    perform_migration: Callable[[Path, Path], bool] | None = None) -> ProfileOwnership:
    """Run before dependency recovery, persistence or torrent initialization.

    The sibling startup lock serializes new clients even before either
    profile exists. A forwarding-only client never acquires the legacy
    lock or opens mutable profile state. The primary holds the old lock
    too when a legacy directory remains, preventing a supported old
    process from using the recovery copy concurrently.
    """
    owner = ProfileOwnership(canonical)
    guard = None
    guard_acquired = False
    try:
        validate_profile_roots(legacy, canonical)
        canonical.parent.mkdir(parents=True, exist_ok=True)
        guard = _lock(canonical.parent / STARTUP_LOCK_NAME)
        guard_acquired = guard.tryLock(STARTUP_LOCK_TIMEOUT_MS)
        if not guard_acquired:
            raise ConfigurationError(
                "Another Xenon startup or migration is in progress, or the startup lock "
                "is unavailable. Retry after it finishes."
            )

        state = inspect_profile(legacy, canonical)
        if state is ProfileState.CANONICAL:
            # Existing primary holds both profile locks. Test the canonical
            # lock before trying the legacy one so second launches forward.
            lock = _lock(canonical / PROFILE_LOCK_NAME)
            if not lock.tryLock(0):
                if lock.error() == QLockFile.LockError.LockFailedError:
                    return owner
                raise ConfigurationError(f"Unable to lock the Xenon profile: {canonical}")
            owner.canonical_lock = lock

        validate_profile_roots(legacy, canonical)
        owner.legacy_lock = _acquire_legacy(legacy)
        # Old clients don't know the sibling guard. Recheck after obtaining
        # their compatible lock, before publishing or opening any state.
        state = inspect_profile(legacy, canonical)
        if legacy.exists() and owner.legacy_lock is None:
            raise ConfigurationError("The legacy Xenon profile appeared during startup. Retry.")
        if state is ProfileState.LEGACY:
            if owner.legacy_lock is None:
                raise ConfigurationError("Unable to obtain legacy profile ownership.")
            migration = perform_migration or migrate_profile
            if not migration(legacy, canonical):
                raise MigrationDeclined("Profile migration declined.")
            if inspect_profile(legacy, canonical) is not ProfileState.CANONICAL:
                raise ConfigurationError("Migration did not publish a complete Xenon profile.")
        elif state is ProfileState.FRESH:
            canonical.mkdir()

        if owner.canonical_lock is None:
            lock = _lock(canonical / PROFILE_LOCK_NAME)
            if not lock.tryLock(0):
                raise ConfigurationError(f"Unable to lock the new Xenon profile: {canonical}")
            owner.canonical_lock = lock
        return owner
    except OSError as error:
        owner.unlock()
        raise ConfigurationError(f"Unable to prepare the Xenon profile: {error}") from error
    except BaseException:
        # Even an unexpected startup exception must not leave a held lock.
        owner.unlock()
        raise
    finally:
        if guard_acquired:
            guard.unlock()
