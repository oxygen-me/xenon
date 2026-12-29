"""static application metadata."""

APPLICATION_ID = "me.oxygen.xenon-122"

APPLICATION_NAME = "xenon-122"
ORGANIZATION_NAME = "oxygen-me"
VERSION = "0.1.1"
RELEASE_CHANNEL = ""

REPOSITORY_URL = "https://github.com/oxygen-me/xenon-122"
RELEASE_URL = f"{REPOSITORY_URL}/releases"

# SHA-256 of the trusted Authenticode signing certificate (DER).
# Leave empty when authenticating releases with the Ed25519 key instead.
UPDATE_SIGNER_SHA256 = ""

# Ed25519 raw public key (32 bytes as lowercase hex). Set before building the
# first trusted client; the encrypted private key never belongs in the repo.
UPDATE_RELEASE_PUBLIC_KEY = "6995e651c5128c012aa74b4fbadb4dcf19b1e75c52b08e4686d22fd72a1f1ca3"
