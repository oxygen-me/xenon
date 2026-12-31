# Xenon 1.1.2 — scope

## Objective

Complete the identity migration started in 1.1.1. Xenon should be Xenon
everywhere a user encounters the product, rather than an application with
the new branding and the old development name in its filenames, shortcuts,
directories, and release links.

1.1.1 has been published and the repository has been renamed to
[oxygen-me/xenon](https://github.com/oxygen-me/xenon). It is the compatibility
bridge for authenticated upgrades to the new asset name.

This is a patch release. Deployment and migration work may be substantial,
with one small startup usability improvement: check for application updates
automatically and offer the existing authenticated update flow.

## Target identity

| Surface | 1.1.1 | 1.1.2 |
| --- | --- | --- |
| Product display name | Xenon | Xenon |
| GitHub repository and public links | oxygen-me/xenon-122 (redirect) | oxygen-me/xenon |
| Latest-release API | New repository with legacy fallback | Canonical Xenon repository |
| Stable installer asset | `xenon-122-1.1.1-win-x64-setup.exe` | `xenon-1.1.2-win-x64-setup.exe` |
| PyInstaller bundle | `bundle/xenon-122/` | `bundle/xenon/` |
| Windows executable | `xenon-122.exe` | `xenon.exe` |
| Python distribution and GUI entry point | `xenon-122` | `xenon` |
| Python import package | `xenon` | `xenon` (unchanged) |
| Default machine-wide install directory | `%ProgramFiles%\xenon-122` | `%ProgramFiles%\Xenon` |
| Default per-user data root | `%LOCALAPPDATA%\oxygen-me\xenon-122` | `%LOCALAPPDATA%\oxygen-me\Xenon` |
| Installer-managed shortcuts | `xenon-122.lnk` | `Xenon.lnk` |
| Default Apps and installed app display name | Xenon | Xenon |
| New local launch namespace | `xenon-122-launch` | `xenon-launch` |

Use **Xenon** for human-facing names and **xenon** for package, executable,
release asset and URL tokens. Paths provided above describe Windows defaults;
use the OS path resolver rather than hardcoding Windows directories.

## Compatibility exceptions

The goal is no legacy name in the active, user-facing identity. A global
search-and-replace is not safe. The following are deliberate exceptions,
not incomplete branding:

- Keep the Inno Setup AppId and signed release manifest application ID
  `me.oxygen.xenon-122` stable. Changing the former risks a second installed
  application; changing the latter breaks 1.1.1's manifest validation.
- Keep the release manifest schema, trusted Ed25519 public key and
  authentication requirements unchanged.
- Preserve the existing Windows ProgIDs and internal registered-application
  and capabilities identifiers used by existing Default Apps selections.
  Update their friendly metadata, icons and executable targets instead.
  Do not modify protected UserChoice values or take over other defaults.
- Retain explicit legacy path, shortcut and IPC identifiers wherever needed
  to discover and migrate prior installations. Keep these isolated in the
  migration implementation and covered by tests; do not use them as the new
  defaults.
- For relocated default installations, retain Inno Setup’s original uninstall
  ownership directory and recorded runtime files until normal uninstall. The
  active application, executable and managed shortcuts use the canonical
  names; the legacy entry point is retired.
- Do not rename a user-selected custom installation directory, external
  media path, download destination, or arbitrary user-owned file merely
  because it contains the old name. Preserve backups and unmigrated content.
- Historical release assets, tags, version documents, and license evidence
  must continue to describe their actual historical names. Update live links
  and current instructions without rewriting release history. Preserve the
  GitHub redirect by not reusing the old repository name.

## Deliverables

1. Normalize build, package, runtime and repository identities. Publish only
   one matching installer asset under the new filename.
2. Migrate existing machine-wide installations in place from the user's
   perspective, including the default install path, executable, setup launch,
   shortcut names, associations, and uninstall behavior. Preserve custom
   destinations and the existing install confirmation flow.
3. Migrate each user's application-owned data on their first normal launch,
   independent of installer elevation. Preserve the library, settings,
   managed dependencies, and saved torrent state.
4. Keep authentication and single-instance guarantees intact throughout
   the transition. Failure must leave a recoverable installation and
   recoverable data, never a silently empty replacement profile.
5. Update current README, packaging instructions, project notices and tests.
   Review every remaining legacy reference and classify it as a documented
   compatibility or historical exception.
6. Check for a newer stable application release once per primary startup.
   Keep the manual Settings check, use the same update state and
   authentication, and ask before downloading and before closing the app
   to install. No popup on an unsuccessful or up-to-date check.
7. Optionally refine the application icon once the migration is stable.
   The established Xe lettermark and full wordmark are not being redesigned.

## Permanent compatibility requirement

The identity migration is not a one-release upgrade routine. It is a
permanent, version-independent compatibility facility used by every future
installer and every application startup. Detect the actual legacy layout,
not an installed version number, and perform each applicable migration
exactly once per profile. A user may upgrade from a pre-migration release
straight to a much later release, or first launch a dormant Windows profile
years after the installer was upgraded.

Retain the migration implementation, legacy discovery identifiers and
regression fixtures as part of the supported upgrade contract. See the
[long-term legacy compatibility policy](../../reference/legacy-compatibility.md).

## Non-goals

- New workspaces, new library features, engine changes or a full UI redesign.
- Changing the signing key, replacing the signed-manifest scheme, changing
  installer privilege scope, or suppressing Windows security prompts.
- Migrating or deleting user media files, downloaded payloads, other
  applications' associations, or unrelated folders.
- Introducing a new installer or package manager solely to accomplish the
  rename. Old per-user development installs retain their documented manual
  uninstall/reinstall path; the automatic installer migration targets the
  existing supported machine-wide installation.

## Acceptance

A new installation, an authenticated update from 1.1.1 and a manual upgrade
from a supported earlier machine-wide build must converge on the new
identity without resetting user data or creating a parallel installation.
All remaining uses of the legacy name must be necessary and documented.

See the [migration design](migration-1.1.2.md) and
[release acceptance checklist](release-checklist-1.1.2.md).
