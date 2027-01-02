"""Shared explicit console destinations; no implicit directory creation."""

from pathlib import Path

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_absolute_local_path, validate_local_path
from xenon.shared.tasks.destinations import DestinationClaim


def resolve_directory(value: str) -> Path:
    if not value.strip():
        raise ValidationError("An output directory is required.")
    try:
        path = Path(value)
        validate_local_path(path)
        expanded = path.expanduser()
        validate_local_path(expanded)
        resolved = expanded.resolve(strict=True)
        validate_absolute_local_path(resolved)
        if not resolved.is_dir():
            raise ValidationError("The output directory must already exist.")
        return resolved
    except (OSError, RuntimeError, ValueError) as error:
        raise ValidationError(f"Unable to resolve output directory: {value}") from error


def resolve_output_path(value: str) -> Path:
    try:
        path = Path(value)
        validate_local_path(path)
        path = path.expanduser()
    except (OSError, RuntimeError, ValueError) as error:
        raise ValidationError("Unable to resolve output filename.") from error
    validate_local_path(path)
    if not path.name or path.name in {".", ".."}:
        raise ValidationError("An output filename is required.")
    output = resolve_directory(str(path.parent)) / path.name
    validate_absolute_local_path(output)
    return output


def review_destination(path: Path, *, overwrite: bool = False) -> DestinationClaim:
    validate_absolute_local_path(path)
    claim = DestinationClaim.capture(path)
    validate_absolute_local_path(claim.canonical)
    if claim.file_signature is not None and not overwrite:
        raise ValidationError(f"Output already exists: {claim.canonical}. Use --overwrite to review replacement.")
    return claim
