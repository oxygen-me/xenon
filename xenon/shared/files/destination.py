"""Validate ordinary local non-destructive media destinations."""

from pathlib import Path
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import inspect_ordinary_local_path, validate_absolute_local_path


def validate_media_destination(source_path: Path, destination: Path, *, overwrite: bool,
                              expected_identity: tuple[int, int, int, int, int] | None = None) -> None:
    """Reject input aliases, linked ancestors, incomplete paths and unsafe overwrites."""
    validate_absolute_local_path(destination)
    if source_path == destination:
        raise ValidationError("The original file cannot be overwritten.")
    try:
        parent = inspect_ordinary_local_path(destination.parent)
        if not stat.S_ISDIR(parent.st_mode):
            raise ValidationError("The output directory is invalid.")

        try:
            info = inspect_ordinary_local_path(destination)
        except FileNotFoundError:
            if expected_identity is not None:
                raise ValidationError("The confirmed export destination changed. Configure export again.")
            # A new filename in an ordinary existing directory is valid.
            return
        if not stat.S_ISREG(info.st_mode):
            raise ValidationError("The output destination is not a regular file.")
        if source_path.samefile(destination):
            raise ValidationError("The original file cannot be overwritten through an alias.")
        if expected_identity is not None and expected_identity != (
            info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        ):
            raise ValidationError("The confirmed export destination changed. Configure export again.")
        if not overwrite:
            raise ValidationError("The output already exists. Confirm replacement first.")
    except OSError as error:
        raise ValidationError("Unable to validate the output destination.") from error
