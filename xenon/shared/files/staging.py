"""Reserved names for Xenon-owned direct-download staging directories."""

from pathlib import Path
import re


DIRECT_STAGING_PREFIX = ".xenon-direct-"
_DIRECT_STAGING_NAME = re.compile(r"\.xenon-direct-[a-z0-9_]{8}", re.IGNORECASE | re.ASCII)


def is_direct_staging_name(name: str) -> bool:
    return _DIRECT_STAGING_NAME.fullmatch(name) is not None


def is_direct_staging_path(path: Path) -> bool:
    return any(is_direct_staging_name(part) for part in path.parts)
