"""Application-owned paths, independent of display branding."""
from pathlib import Path

from platformdirs import user_data_dir

from xenon.metadata import DATA_DIRECTORY_NAME, LEGACY_DATA_DIRECTORY_NAME, ORGANIZATION_NAME


def user_data_directory() -> Path:
    """Resolve the canonical per-user data root without creating it."""
    return Path(user_data_dir(DATA_DIRECTORY_NAME, ORGANIZATION_NAME))


def legacy_user_data_directory() -> Path:
    """Resolve the known legacy per-user root for every future release."""
    return Path(user_data_dir(LEGACY_DATA_DIRECTORY_NAME, ORGANIZATION_NAME))
