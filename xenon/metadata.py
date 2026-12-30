"""Product branding and stable deployment identifiers."""

# Public-facing display name. Never use it for persisted paths or release assets.
APPLICATION_NAME = "Xenon"

# Compatibility contracts for the installed 0.1.x base. Change independently
# only with an explicit migration; the previous updater expects the old asset.
APPLICATION_ID = "me.oxygen.xenon-122"
EXECUTABLE_NAME = "xenon-122"
DATA_DIRECTORY_NAME = "xenon-122"
LEGACY_RELEASE_ASSET_PREFIX = "xenon-122"
MIGRATED_RELEASE_ASSET_PREFIX = "xenon"
RELEASE_ASSET_PREFIX = LEGACY_RELEASE_ASSET_PREFIX
LAUNCH_SERVER_NAMESPACE = "xenon-122-launch"
ORGANIZATION_NAME = "oxygen-me"
VERSION = "1.1.0"
RELEASE_CHANNEL = ""

# 1.1.1 is published under the legacy name; the updater prefers the future
# repository while both identities remain supported during migration.
LEGACY_REPOSITORY_SLUG = "oxygen-me/xenon-122"
MIGRATED_REPOSITORY_SLUG = "oxygen-me/xenon"
REPOSITORY_URL = f"https://github.com/{LEGACY_REPOSITORY_SLUG}"
RELEASE_URL = f"{REPOSITORY_URL}/releases"

# SHA-256 of the trusted Authenticode signing certificate (DER).
# Leave empty when authenticating releases with the Ed25519 key instead.
UPDATE_SIGNER_SHA256 = ""

# Ed25519 raw public key (32 bytes as lowercase hex). Set before building the
# first trusted client; the encrypted private key never belongs in the repo.
UPDATE_RELEASE_PUBLIC_KEY = "6995e651c5128c012aa74b4fbadb4dcf19b1e75c52b08e4686d22fd72a1f1ca3"
