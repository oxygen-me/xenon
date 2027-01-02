"""Reserved names for Xenon-owned incomplete media staging directories."""

from pathlib import PurePath
import re


DIRECT_STAGING_PREFIX = ".xenon-direct-"
_DIRECT_STAGING_NAME = re.compile(r"\.xenon-direct-[a-z0-9_]{8}", re.IGNORECASE | re.ASCII)


def is_direct_staging_name(name: str) -> bool:
    return _DIRECT_STAGING_NAME.fullmatch(name) is not None


def is_direct_staging_path(path: PurePath) -> bool:
    return any(is_direct_staging_name(part) for part in path.parts)

EDIT_STAGING_PREFIX = ".xenon-edit-"
_EDIT_STAGING_NAME = re.compile(r"\.xenon-edit-[a-z0-9_]{8}", re.IGNORECASE | re.ASCII)


def is_editor_staging_path(path: PurePath) -> bool:
    return any(_EDIT_STAGING_NAME.fullmatch(part) is not None for part in path.parts)


def is_incomplete_media_path(path: PurePath) -> bool:
    return is_direct_staging_path(path) or is_editor_staging_path(path)
