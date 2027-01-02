"""Transactional management of downloaded media files."""

import logging
import re
import tempfile

from pathlib import Path
from types import TracebackType
from typing import Self

from xenon.features.downloads.domain.models import DownloadRequest
from xenon.features.downloads.validation.execution import (
    resolve_download_destination,
    validate_download_destination,
)
from xenon.features.downloads.validation.request import (
    validate_download_request,
)
from xenon.shared.errors import (
    FileOperationError,
    ValidationError,
)
from xenon.shared.tasks.destinations import DestinationClaim


logger = logging.getLogger(__name__)


_EXTENSION_PATTERN = re.compile(
    r"[A-Za-z0-9]{1,16}"
)


class DownloadOutputTransaction:
    """Stages downloaded media before committing it."""

    def __init__(
        self,
        request: DownloadRequest,
        *, reviewed_destination: DestinationClaim | None = None,
    ) -> None:
        validate_download_request(request)

        self._request = request
        self._reviewed_destination = reviewed_destination

        self._destination = (
            resolve_download_destination(
                request.output_path
            )
        )

        self._directory: (
            tempfile.TemporaryDirectory[str] | None
        ) = None

        self._temporary_path: Path | None = None

        self._destination_claim: DestinationClaim | None = None
        self._committed = False
        self._closed = False

    @property
    def destination(self) -> Path:
        return self._destination

    @property
    def staging_directory(self) -> Path:
        if self._directory is None:
            raise RuntimeError(
                "The download transaction "
                "has not started."
            )

        return Path(self._directory.name)

    @property
    def temporary_path(self) -> Path:
        if self._temporary_path is None:
            raise RuntimeError(
                "The download transaction "
                "has not started."
            )

        return self._temporary_path

    @property
    def committed(self) -> bool:
        return self._committed

    def __enter__(self) -> Self:
        if self._directory is not None or self._closed:
            raise RuntimeError(
                "The download transaction "
                "cannot be reused."
            )

        validate_download_destination(
            self.destination,
            overwrite=self._request.overwrite,
        )

        current = DestinationClaim.capture(self.destination)
        if self._reviewed_destination is not None:
            reviewed = self._reviewed_destination
            reviewed.verify()
            if (current.canonical != reviewed.canonical
                    or current.parent_identity != reviewed.parent_identity
                    or current.file_signature != reviewed.file_signature):
                raise ValidationError("The reviewed media download destination changed before staging.")
        self._destination_claim = current
        try:
            self._directory = tempfile.TemporaryDirectory(
                prefix=".xenon-download-",
                dir=self.destination.parent,
            )

        except OSError as error:
            raise FileOperationError(
                "Unable to create download "
                "staging directory."
            ) from error

        self._temporary_path = (
            self.staging_directory
            / f"output{self.destination.suffix}"
        )

        return self

    def source_path(
        self,
        index: int,
        extension: str,
    ) -> Path:
        """Generate a safe path for an intermediate source."""

        self._assert_active()

        if type(index) is not int or index < 0:
            raise ValidationError(
                "The download source index is invalid."
            )

        if not isinstance(extension, str):
            raise ValidationError(
                "The download source extension is invalid."
            )

        extension = extension.removeprefix(
            "."
        ).lower()

        if _EXTENSION_PATTERN.fullmatch(
            extension
        ) is None:
            raise ValidationError(
                "The download source extension is invalid."
            )

        return (
            self.staging_directory
            / f"source-{index}.{extension}"
        )

    def commit(self) -> Path:
        """Move successfully generated output into place."""

        self._assert_active()

        temporary_path = self.temporary_path

        try:
            if (
                temporary_path.is_symlink()
                or not temporary_path.is_file()
            ):
                raise FileOperationError(
                    "The temporary download output "
                    "is missing or invalid."
                )

            if temporary_path.stat().st_size <= 0:
                raise FileOperationError(
                    "The temporary download output "
                    "is empty."
                )

            validate_download_destination(
                self.destination,
                overwrite=self._request.overwrite,
            )

            assert self._destination_claim is not None
            self._destination_claim.verify()

            if self._request.overwrite:
                temporary_path.replace(
                    self.destination
                )

            else:
                temporary_path.rename(
                    self.destination
                )

        except OSError as error:
            raise FileOperationError(
                f"Unable to commit download output: "
                f"{self.destination}"
            ) from error

        self._committed = True

        return self.destination

    def _assert_active(self) -> None:
        if self._closed:
            raise RuntimeError(
                "The download transaction is closed."
            )

        if self._committed:
            raise RuntimeError(
                "The download transaction "
                "is already committed."
            )

        if self._directory is None:
            raise RuntimeError(
                "The download transaction "
                "has not started."
            )

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._closed = True

        if self._directory is None:
            return

        try:
            self._directory.cleanup()

        except OSError as error:
            if exc_value is not None or self._committed:
                logger.exception(
                    "Unable to clean up staged download: %s",
                    self._directory.name,
                )

            else:
                raise FileOperationError(
                    "Unable to clean up staged download."
                ) from error