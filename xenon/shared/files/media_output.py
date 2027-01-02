"""Shared same-directory staging and checked, non-destructive publication."""

import logging
import os
import re
from pathlib import Path
import stat
from tempfile import mkdtemp

from xenon.shared.errors import FileOperationError, OperationCancelledError
from xenon.shared.files.staging import EDIT_STAGING_PREFIX
from xenon.shared.files.validation import inspect_ordinary_local_path


logger = logging.getLogger(__name__)


def _directory_identity(info):
    if not stat.S_ISDIR(info.st_mode) or _linked(info):
        raise FileOperationError("The export directory changed.")
    return info.st_dev, info.st_ino


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _file_identity(info):
    if not stat.S_ISREG(info.st_mode) or _linked(info):
        raise FileOperationError("The export file is not an ordinary file.")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class StagedMediaOutput:
    """Never publish until inspection succeeds; retain an existing output on failure."""

    def __init__(self, request, validate_request, *, auxiliary_pattern: str | None = None):
        self.request = request
        self._validate_request = validate_request
        self._auxiliary_pattern = auxiliary_pattern
        self.destination = request.output_path
        self._directory = None
        self._stage_identity = None
        self._auxiliary = set()

    def __enter__(self):
        self._validate_request(self.request)
        try:
            self._parent_identity = _directory_identity(
                inspect_ordinary_local_path(self.destination.parent)
            )
            self._destination_identity = self._inspect_destination()
            if (self.request.expected_destination_identity is not None
                    and self._destination_identity != self.request.expected_destination_identity):
                raise FileOperationError("The confirmed export destination changed before staging.")
            if self._destination_identity is not None and not self.request.overwrite:
                raise FileOperationError("The export destination appeared before staging.")
            self._directory = Path(mkdtemp(prefix=EDIT_STAGING_PREFIX, dir=self.destination.parent))
            self._stage_identity = _directory_identity(self._directory.lstat())
            self.path = self._directory / ("output" + self.destination.suffix)
            self._check_paths()
            return self
        except BaseException:
            self._cleanup()
            raise

    def _inspect_destination(self):
        try:
            return _file_identity(inspect_ordinary_local_path(self.destination))
        except FileNotFoundError:
            return None

    def _check_stage(self):
        if _directory_identity(inspect_ordinary_local_path(self.destination.parent)) != self._parent_identity:
            raise FileOperationError("The export parent directory changed.")
        if _directory_identity(self._directory.lstat()) != self._stage_identity:
            raise FileOperationError("The export staging directory changed.")

    def _check_paths(self):
        self._check_stage()
        if self._inspect_destination() != self._destination_identity:
            raise FileOperationError("The export destination changed. Try again.")

    def check_ready(self):
        self._validate_request(self.request)
        self._check_paths()
        try:
            self.path.lstat()
        except FileNotFoundError:
            return
        raise FileOperationError("The staged export already exists.")

    def reserve_auxiliary(self, name: str) -> Path:
        """Register one generated intermediate name inside the private stage."""
        if (self._auxiliary_pattern is None or not isinstance(name, str)
                or not re.fullmatch(self._auxiliary_pattern, name, flags=re.ASCII)):
            raise FileOperationError("Invalid media staging filename.")
        self._check_paths()
        path = self._directory / name
        if path == self.path or path in self._auxiliary:
            raise FileOperationError("The media staging filename is already reserved.")
        try:
            path.lstat()
        except FileNotFoundError:
            self._auxiliary.add(path)
            return path
        raise FileOperationError("A media intermediate already exists.")

    def capture_auxiliary(self, path: Path):
        if path not in self._auxiliary:
            raise FileOperationError("Unknown media intermediate.")
        return self._capture_file(path)

    def capture_output(self):
        """Capture a regular, private, nonempty staged output before/after probing."""
        return self._capture_file(self.path)

    def _capture_file(self, path):
        self._check_paths()
        try:
            info = path.lstat()
        except OSError as error:
            raise FileOperationError("The staged export is missing.") from error
        identity = _file_identity(info)
        if info.st_size <= 0 or info.st_nlink != 1:
            raise FileOperationError("The staged export is empty or linked.")
        return identity

    def commit(self, verified_identity, *, is_cancelled=None):
        """The publication itself is the final operation, not a cancellable phase."""
        self._validate_request(self.request)
        if self.capture_output() != verified_identity:
            raise FileOperationError("The staged export changed during verification.")
        if is_cancelled is not None and is_cancelled():
            raise OperationCancelledError("Media export was cancelled.")
        try:
            if self._destination_identity is not None:
                os.replace(self.path, self.destination)
            elif os.name == "nt":
                # Windows rename fails if the destination already exists.
                os.rename(self.path, self.destination)
            else:
                # POSIX rename would replace a newly appeared destination.
                os.link(self.path, self.destination)
        except OSError as error:
            raise FileOperationError("Unable to publish the verified export.") from error

    def __exit__(self, exc_type, exc, traceback):
        self._cleanup()

    def _cleanup(self):
        if self._directory is None or self._stage_identity is None:
            return
        try:
            self._check_stage()
            for path in (*self._auxiliary, self.path):
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode) and not _linked(info):
                    path.unlink()
            self._directory.rmdir()
        except Exception:
            # Never recursively delete paths that might no longer belong to us.
            logger.warning("Unable to remove media staging directory: %s", self._directory)
