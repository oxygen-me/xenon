"""Application-owned paths, independent of display branding."""
from pathlib import Path

from platformdirs import user_data_dir

from xenon.metadata import DATA_DIRECTORY_NAME, ORGANIZATION_NAME


def user_data_directory() -> Path:
    """Resolve the existing per-user data root without migrating it."""
    return Path(user_data_dir(DATA_DIRECTORY_NAME, ORGANIZATION_NAME))
