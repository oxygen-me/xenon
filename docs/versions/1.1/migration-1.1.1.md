# Xenon identity migration

The public display name is already Xenon. The remaining legacy identifiers
are deployment contracts, not branding choices. Migrate in two releases
rather than breaking updates to the installed base.

## 1.1.1 — bridge release

- Adopt the new application artwork and chrome lettermark.
- Prefer the future GitHub release API at
  `oxygen-me/xenon/releases/latest` (under `https://api.github.com/repos/`).
  Fall back to `oxygen-me/xenon-122/releases/latest` only on HTTP 404.
- Accept exact release asset URLs under either repository. Fetch the signed
  manifest and signature from the same repository as the installer.
- Keep `xenon-122-<version>-win-x64-setup.exe` as the only accepted installer
  name before 1.1.2. From 1.1.2 onward accept that name or the new
  `xenon-<version>-win-x64-setup.exe`, but reject ambiguous releases with both.
- Customize the installer with the new artwork. On fresh installations both
  Start menu and desktop shortcuts are optional. On existing machine-wide
  installs preserve the actual shortcut choices and installation directory,
  skip the welcome/destination/tasks pages and require an explicit Install
  confirmation after elevation. The update launcher remains unchanged.
- Preserve the existing trust model: pinned release key, manifest schema and
  application ID, version, architecture, asset name, size, SHA-256 and
  installer verification before launch. No fallback on authentication,
  transport or metadata-validation errors.
- Keep the existing executable name, installer AppId, data location,
  single-instance namespace and associations. The website/release-page
  links continue to use the legacy repository until the rename.

## Publication sequence

1. Complete 1.1.1, including installer upgrade usability and Windows checks.
2. Refresh the root README and public repository branding using the new
   artwork, while keeping links valid before the repository rename.
3. Publish the authenticated 1.1.1 release on **oxygen-me/xenon-122** with the
   legacy installer filename, signed manifest and detached signature. Verify
   the in-app update from 1.1.0 before renaming the repository. Test the
   installed 1.1.1 update check while the old name still exists.
4. Rename the existing repository to **oxygen-me/xenon** (do not create a
   replacement repository). Update development remotes and public links.
   Do not reuse the old repository name; preserve GitHub's redirects.
5. Verify the installed 1.1.1 client can still check for updates under the new
   repository name. Publish 1.1.2 only when its migration is implemented and
   tested; verify an authenticated in-app upgrade from 1.1.1.

Users who miss the bridge release may need to download a newer installer
manually. Already-shipped versions before 1.1.1 require the exact old asset
URL and installer filename; a repository redirect alone does not change
that validation. Include this caveat in the migration release notes.

## 1.1.2 — follow-up migration (planned)

Review the application icon independently of the established lettermark and
wordmark. Keep both wordmarks unchanged unless a small adjustment is needed.

Switch public repository URLs, release filenames and remaining user-visible
legacy naming. Define and test the executable, install location, shortcuts,
file associations and per-user data migration before changing their
identifiers. Preserve the stable installer AppId, manifest application ID
and signing key. Preserve the user's data and existing installation; avoid
parallel installations or two app processes owning the same data. Any data
migration must work for non-administrator Windows accounts, including
accounts other than the one that installed the application. Plan recovery
from partial migration, and retain old data until migration succeeds.

The bridge does not implement these follow-up deployment changes.
