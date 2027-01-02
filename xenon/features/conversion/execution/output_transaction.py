"""Transactional management of media output files."""

import logging
import tempfile

from dataclasses import replace
from pathlib import Path
from types import TracebackType
from typing import Self

from xenon.features.conversion.domain.models import ConversionRequest
from xenon.features.conversion.validation.execution import (
    validate_output_destination,
)
from xenon.shared.errors import FileOperationError, ValidationError
from xenon.shared.tasks.destinations import DestinationClaim, SourceClaim


logger = logging.getLogger(__name__)


class OutputTransaction:
    """Stages conversion output before committing it."""

    def __init__(
        self,
        request: ConversionRequest,
        *, reviewed_destination: DestinationClaim | None = None,
    ) -> None:
        if (
            not request.input_path.is_absolute()
            or not request.output_path.is_absolute()
        ):
            raise ValueError(
                "Output transactions require absolute paths."
            )

        self._request = request
        self._reviewed_destination = reviewed_destination

        self._directory: (
            tempfile.TemporaryDirectory[str] | None
        ) = None

        self._temporary_path: Path | None = None

        self._destination_claim: DestinationClaim | None = None
        self._source_claim: SourceClaim | None = None
        self._committed = False
        self._closed = False

    @property
    def destination(self) -> Path:
        return self._request.output_path

    @property
    def temporary_path(self) -> Path:
        if self._temporary_path is None:
            raise RuntimeError(
                "The output transaction has not started."
            )

        return self._temporary_path

    @property
    def committed(self) -> bool:
        return self._committed

    @property
    def execution_request(self) -> ConversionRequest:
        """Return a request targeting the staged output."""

        self._assert_active()

        return replace(
            self._request,
            output_path=self.temporary_path,
            overwrite=False,
        )

    def __enter__(self) -> Self:
        if self._directory is not None or self._closed:
            raise RuntimeError(
                "The output transaction cannot be reused."
            )

        validate_output_destination(
            self._request.input_path,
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
                raise ValidationError("The reviewed output changed before conversion staging.")
        self._destination_claim = current
        self._source_claim = SourceClaim.capture(self._request.input_path)
        try:
            self._directory = tempfile.TemporaryDirectory(
                prefix=".xenon-",
                dir=self.destination.parent,
            )

        except OSError as error:
            raise FileOperationError(
                "Unable to create temporary output directory."
            ) from error

        self._temporary_path = (
            Path(self._directory.name)
            / self.destination.name
        )

        return self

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
                    "The temporary output is missing "
                    "or invalid."
                )

            if temporary_path.stat().st_size == 0:
                raise FileOperationError(
                    "The temporary output is empty."
                )

            validate_output_destination(
                self._request.input_path,
                self.destination,
                overwrite=self._request.overwrite,
            )

            assert self._destination_claim is not None and self._source_claim is not None
            self._source_claim.verify()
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
                f"Unable to commit output: "
                f"{self.destination}"
            ) from error

        self._committed = True

        return self.destination

    def _assert_active(self) -> None:
        if self._closed:
            raise RuntimeError(
                "The output transaction is closed."
            )

        if self._committed:
            raise RuntimeError(
                "The output transaction is already committed."
            )

        if self._directory is None:
            raise RuntimeError(
                "The output transaction has not started."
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
                    "Unable to clean up temporary output: %s",
                    self._directory.name,
                )

            else:
                raise FileOperationError(
                    "Unable to clean up temporary output."
                ) from error