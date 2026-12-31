"""Owned, destination-volume staging for a direct file download."""

from contextlib import contextmanager
import logging
import os
from pathlib import Path
import stat
import tempfile

from xenon.features.downloads.validation.direct import validate_direct_filename
from xenon.shared.errors import FileOperationError, ValidationError
from xenon.shared.files.validation import validate_local_path


logger = logging.getLogger(__name__)
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & _REPARSE
    )


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _signature(info: os.stat_result) -> tuple[int, ...]:
    return (*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _directory_info(path: Path) -> os.stat_result:
    info = path.lstat()
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise FileOperationError("The download staging path is not an ordinary directory.")
    return info


def _destination_signature(path: Path) -> tuple[int, ...] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if _is_link(info) or not stat.S_ISREG(info.st_mode):
        raise FileOperationError("The download destination is not an ordinary file.")
    return _signature(info)


class DirectPartialFile:
    """A private staged file owned by one transfer, including in-process retry.

    Callers must explicitly publish or discard it. They may retain the object
    after interruption; no untrusted path can be adopted as this partial.
    """

    def __init__(self, destination: Path, *, overwrite: bool = False) -> None:
        if (
            not isinstance(destination, Path)
            or not destination.is_absolute()
            or ".." in destination.parts
        ):
            raise ValidationError("The download destination must be an absolute path.")
        if type(overwrite) is not bool:
            raise ValidationError("Overwrite permission must be boolean.")
        validate_direct_filename(destination.name)
        if os.name == "nt":
            validate_local_path(destination)

        self._destination = destination
        self._writing = False
        self._closed = False

        try:
            # Do not follow symbolic links or Windows junctions in the
            # selected output directory or its ancestors.
            for ancestor in reversed(destination.parents):
                _directory_info(ancestor)
            self._parent_identity = _identity(_directory_info(destination.parent))
            self._original = _destination_signature(destination)
            if self._original is not None and not overwrite:
                raise FileOperationError("The download destination already exists.")

            self._directory = Path(tempfile.mkdtemp(
                prefix=".xenon-direct-", dir=destination.parent,
            ))
            self._directory_identity = _identity(_directory_info(self._directory))
            self._path = self._directory / "payload.part"
            try:
                with self._path.open("xb") as stream:
                    info = os.fstat(stream.fileno())
                self._file_identity = _identity(info)
                current = self._path.lstat()
                self._check_file_identity(current)
                self._file_signature = _signature(current)
            except OSError:
                # Only remove the file just created, not arbitrary entries.
                try:
                    self._directory.rmdir()
                except OSError:
                    logger.warning("Unable to remove unused direct-download staging.")
                raise
        except OSError as error:
            raise FileOperationError("Unable to create direct-download staging.") from error

    @property
    def destination(self) -> Path:
        return self._destination

    @property
    def staging_path(self) -> Path:
        """For display/diagnostics only; write through open_append instead."""
        return self._path

    @property
    def size(self) -> int:
        return self._checked_file().st_size

    def _check_directories(self) -> None:
        for ancestor in reversed(self._destination.parents):
            _directory_info(ancestor)
        if (
            _identity(_directory_info(self._destination.parent)) != self._parent_identity
            or _identity(_directory_info(self._directory)) != self._directory_identity
        ):
            raise FileOperationError("The download staging directory has changed.")

    def _check_file_identity(self, info: os.stat_result) -> None:
        if (
            _is_link(info)
            or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or _identity(info) != self._file_identity
        ):
            raise FileOperationError("The download partial is no longer owned by this transfer.")

    def _checked_file(self) -> os.stat_result:
        if self._closed or self._writing:
            raise RuntimeError("The download partial is closed or in use.")
        try:
            self._check_directories()
            info = self._path.lstat()
            self._check_file_identity(info)
            if _signature(info) != self._file_signature:
                raise FileOperationError("The download partial was modified externally.")
            return info
        except OSError as error:
            raise FileOperationError("Unable to inspect the download partial.") from error

    @contextmanager
    def open_append(self):
        """Append only to the same owned, unmodified ordinary file."""

        expected_info = self._checked_file()
        expected = _signature(expected_info)
        flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        self._writing = True
        try:
            fd = os.open(self._path, flags)
            try:
                # Compare identity and size against the opened handle.
                # Windows can report different timestamp metadata through
                # fstat and lstat, particularly after an append. Compare
                # timestamps path-to-path instead, once the handle is open.
                info = os.fstat(fd)
                self._check_file_identity(info)
                self._check_directories()
                current = self._path.lstat()
                self._check_file_identity(current)
                if (
                    info.st_size != expected_info.st_size
                    or _signature(current) != expected
                ):
                    raise FileOperationError("The download partial changed before opening.")
                # Closing this writer also closes the descriptor.
                stream = os.fdopen(fd, "ab")
                fd = None
                try:
                    with stream:
                        try:
                            yield stream
                        finally:
                            stream.flush()
                            os.fsync(stream.fileno())
                            info = os.fstat(stream.fileno())
                            self._check_file_identity(info)
                finally:
                    # Record our own writes even when cancellation or a
                    # network error interrupted the caller's write loop.
                    self._check_directories()
                    current = self._path.lstat()
                    self._check_file_identity(current)
                    self._file_signature = _signature(current)
            finally:
                if fd is not None:
                    os.close(fd)
        except OSError as error:
            raise FileOperationError("Unable to write the download partial.") from error
        finally:
            self._writing = False

    def publish(self, *, expected_size: int) -> Path:
        """Commit only a complete partial; never replace an unexpected target."""

        if type(expected_size) is not int or expected_size < 0:
            raise ValidationError("A verified download length is required.")
        if self._checked_file().st_size != expected_size:
            raise FileOperationError("The staged download length is incorrect.")

        try:
            if _destination_signature(self._destination) != self._original:
                raise FileOperationError("The download destination has changed.")

            if self._original is not None:
                # Overwrite was approved for this exact observed destination.
                os.replace(self._path, self._destination)
            elif os.name == "nt":
                # Windows rename does not replace a newly created destination.
                os.rename(self._path, self._destination)
            else:
                # POSIX rename can replace a destination; use an atomic
                # no-replace link on the same volume instead.
                os.link(self._path, self._destination, follow_symlinks=False)

            self._closed = True
            try:
                if self._original is None and os.name != "nt":
                    self._path.unlink()
                self._directory.rmdir()
            except OSError:
                logger.warning("Unable to clean up published direct-download staging.")

            return self._destination
        except OSError as error:
            raise FileOperationError("Unable to publish the downloaded file.") from error

    def discard(self) -> None:
        """Remove only the owned partial, never recursively delete a directory."""

        if self._closed:
            return
        self._checked_file()
        try:
            self._path.unlink()
            self._closed = True
            self._directory.rmdir()
        except OSError as error:
            raise FileOperationError("Unable to discard the download partial.") from error
