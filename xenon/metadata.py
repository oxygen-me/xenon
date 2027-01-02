"""Product branding and stable deployment identifiers."""

# Public-facing display name. Never use it for persisted paths or release assets.
APPLICATION_NAME = "Xenon"

# Stable installer/manifest identity, independent of release asset naming.
APPLICATION_ID = "me.oxygen.xenon-122"

# Canonical physical names, independent of display branding.
EXECUTABLE_NAME = "xenon"
CLI_EXECUTABLE_NAME = "xenon-cli"
DATA_DIRECTORY_NAME = "Xenon"
LAUNCH_SERVER_NAMESPACE = "xenon-launch"

# Permanent pre-migration profile discovery, independent of release version.
LEGACY_DATA_DIRECTORY_NAME = "xenon-122"

# 1.1.1's published updater accepts this asset prefix for 1.1.2 and later.
RELEASE_ASSET_PREFIX = "xenon"
ORGANIZATION_NAME = "oxygen-me"
VERSION = "1.2.0"
RELEASE_CHANNEL = ""

REPOSITORY_SLUG = "oxygen-me/xenon"
REPOSITORY_URL = f"https://github.com/{REPOSITORY_SLUG}"
RELEASE_URL = f"{REPOSITORY_URL}/releases"

# SHA-256 of the trusted Authenticode signing certificate (DER).
# Leave empty when authenticating releases with the Ed25519 key instead.
UPDATE_SIGNER_SHA256 = ""

# Ed25519 raw public key (32 bytes as lowercase hex). Set before building the
# first trusted client; the encrypted private key never belongs in the repo.
UPDATE_RELEASE_PUBLIC_KEY = "6995e651c5128c012aa74b4fbadb4dcf19b1e75c52b08e4686d22fd72a1f1ca3"
