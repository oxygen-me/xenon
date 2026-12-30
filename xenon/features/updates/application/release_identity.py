"""Explicit release identities accepted across the Xenon repository rename."""
from packaging.version import Version

from xenon.metadata import (
    LEGACY_RELEASE_ASSET_PREFIX, LEGACY_REPOSITORY_SLUG,
    MIGRATED_RELEASE_ASSET_PREFIX, MIGRATED_REPOSITORY_SLUG,
)


UPDATE_REPOSITORIES = (MIGRATED_REPOSITORY_SLUG, LEGACY_REPOSITORY_SLUG)
RELEASE_API_URLS = tuple(
    f"https://api.github.com/repos/{repository}/releases/latest"
    for repository in UPDATE_REPOSITORIES
)
MIGRATION_VERSION = Version("1.1.2")


def installer_names(version: Version) -> tuple[str, ...]:
    """Keep bridge and earlier releases compatible with the installed base."""
    prefixes = (LEGACY_RELEASE_ASSET_PREFIX,)
    if version >= MIGRATION_VERSION:
        prefixes += (MIGRATED_RELEASE_ASSET_PREFIX,)
    return tuple(f"{prefix}-{version}-win-x64-setup.exe" for prefix in prefixes)


def asset_url(repository: str, tag: str, name: str) -> str:
    if repository not in UPDATE_REPOSITORIES:
        raise ValueError("Unrecognized release repository.")
    return f"https://github.com/{repository}/releases/download/{tag}/{name}"


def asset_repository(tag: str, name: str, url: str) -> str | None:
    """Recognize only exact canonical asset URLs, not arbitrary GitHub paths."""
    return next(
        (repository for repository in UPDATE_REPOSITORIES
         if url == asset_url(repository, tag, name)),
        None,
    )
