"""Canonical release identity for Xenon after the repository rename."""

from xenon.metadata import RELEASE_ASSET_PREFIX, RELEASE_URL, REPOSITORY_SLUG


API_URL = f"https://api.github.com/repos/{REPOSITORY_SLUG}/releases/latest"


def installer_name(version) -> str:
    return f"{RELEASE_ASSET_PREFIX}-{version}-win-x64-setup.exe"


def asset_url(tag: str, name: str) -> str:
    return f"{RELEASE_URL}/download/{tag}/{name}"
