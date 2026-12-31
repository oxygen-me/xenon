"""Validation of ordinary local Windows filesystem paths."""

from pathlib import Path, PureWindowsPath
from os import stat_result
import stat

from xenon.shared.errors import ValidationError
from xenon.shared.files.staging import is_direct_staging_path, is_editor_staging_path


_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "CONIN$",
        "CONOUT$",
        *(
            f"COM{number}"
            for number in "123456789¹²³"
        ),
        *(
            f"LPT{number}"
            for number in "123456789¹²³"
        ),
    }
)

_INVALID_CHARACTERS = frozenset('<>:"|?*')


def validate_local_path(path: Path) -> None:
    """Reject unsupported Windows path syntax."""

    windows_path = PureWindowsPath(path)

    if windows_path.drive.startswith("\\"):
        raise ValidationError(
            "Network and device paths are not supported."
        )

    if windows_path.drive and not windows_path.root:
        raise ValidationError(
            "Drive-relative paths are not supported."
        )

    if windows_path.root and not windows_path.drive:
        raise ValidationError(
            "Root-relative paths are not supported."
        )

    for part in windows_path.parts:
        if part == windows_path.anchor:
            continue

        if part in {".", ".."}:
            continue

        if any(
            character in _INVALID_CHARACTERS
            or ord(character) < 32
            for character in part
        ):
            raise ValidationError(
                f"Invalid Windows path component: {part}"
            )

        if part.endswith((" ", ".")):
            raise ValidationError(
                "Path components cannot end "
                "with spaces or periods."
            )

        name = part.partition(".")[0].rstrip().upper()

        if name in _RESERVED_NAMES:
            raise ValidationError(
                f"Reserved Windows device name: {part}"
            )


def validate_absolute_local_path(path: Path) -> None:
    """Require an explicit absolute path outside incomplete media staging."""
    if not isinstance(path, Path):
        raise ValidationError("Expected a local file path.")
    validate_local_path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValidationError("Expected an absolute local path.")
    if is_direct_staging_path(path):
        raise ValidationError("Incomplete downloads are not supported.")
    if is_editor_staging_path(path):
        raise ValidationError("Incomplete editor exports are not supported.")


def inspect_ordinary_local_path(path: Path) -> stat_result:
    """Inspect the leaf and reject symbolic links/reparse points in every component."""
    validate_absolute_local_path(path)
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValidationError("Linked paths are not supported for media actions.")
    return info
