# Xenon 1.1.2 — deployment and data migration design

This document plans the work for the [1.1.2 scope](scope-1.1.2.md).
The previous [bridge plan](migration-1.1.1.md) records the contract already
published in 1.1.1. Do not treat the following design as implemented until
its Windows acceptance checks pass.

## 1. Identity inventory and release contract

Start with a tracked-source search for the old name, including capitalization,
hyphenated and unhyphenated forms. Current entry points are:

| Area | Principal files |
| --- | --- |
| Product identity | `xenon/metadata.py` |
| Development distribution | `pyproject.toml` |
| Windows build/filename validation | `packaging/windows/build_windows.py`, `xenon.spec` |
| Install integration | `packaging/windows/xenon.iss` |
| Releases | `xenon/features/updates/application/release_identity.py`, `service.py` |
| Runtime identity, paths and launch locking | `xenon/application/bootstrap.py`, `paths.py`, `launch/request.py`, `launch/local_server.py` |
| Documentation and notices | Root README, packaging docs, project-owned notice links, docs index |
| Regression tests | Application identity, launch, installer/build, signed release and updater suites |

Separate display, executable, package, bundle, asset, and persistence names
from compatibility keys. Build validation must check the actual canonical
bundle/executable/installer against the metadata, not infer names from the
display string. Keep `python -m xenon` working. For a development environment
installed under the old Python distribution, document removal of the old
editable install or recreation of the virtual environment; do not leave
duplicate generated launchers or uninstall an unrelated package.

### Final naming audit

The live metadata, GUI entry point, bundle, installer defaults, release API,
asset name, project links, and development package use the canonical Xenon
identity. The remaining legacy spellings are intentional:

| Location | Reason retained |
| --- | --- |
| `xenon/metadata.py` | Stable authenticated-release application ID and legacy per-user root discovery. |
| `packaging/windows/build_windows.py` | Stable application ID and rejection of old executables in new bundles. |
| `packaging/windows/xenon.iss` | Existing Inno AppId/uninstall registration, Windows ProgIDs and capabilities keys, original path/shortcut/executable discovery and safe retirement; the old uninstall ownership directory is retained only for migrated installations. |
| Application identity, startup and profile migration tests | Legacy roots, compatibility IDs, and verification that user-chosen external paths remain intact. |
| Windows packaging, release and update regression tests | Legacy rejection fixtures, stable AppId and ProgIDs, and published bridge-release compatibility. |
| Versioned historical documents and migration specification | Record the actual identities of prior releases; do not rewrite history. |
| Permanent legacy compatibility policy and 1.1.2 release notes | Explain the supported transition and intentional retained artifacts. |

The project-owned notice indexes now link to the canonical repository.
The original third-party license texts and supplier evidence are unchanged;
the actual release inventory and source availability still require the
[distribution review](../../../packaging/windows/THIRD_PARTY_REVIEW.md).

### Update interoperability

- 1.1.1 accepts the new repository and new filename for 1.1.2; use that
  published client unchanged as the compatibility baseline.
- 1.1.2 and future releases use the canonical API, canonical release page
  and canonical installer naming. The 1.1.2 client does not need to fetch
  older releases to update itself. Retire the legacy API/name fallback from
  the active new-client update policy after testing the bridge. Keep legacy
  fixtures and historical documentation as needed.
- The 1.1.2 published asset is
  `xenon-1.1.2-win-x64-setup.exe`. Do not attach a duplicate installer under
  the old name; 1.1.1 rejects ambiguous matches.
- The signed manifest uses the existing application ID, schema, public key,
  platform and matching canonical filename/version/digest. Preserve strict
  repository and asset checks and staged installer verification.
- Clients that missed 1.1.1 may need a manual update after the rename. Their
  existing authentication and URL policies cannot be changed retroactively.
- No published release asset is renamed, replaced, or re-signed.

## 2. Machine-wide installation migration

Keep the installer AppId and privilege scope. The installer owns program
files and Windows integration, not per-user data. Both installer detection
and the startup migration are permanent: follow the
[legacy compatibility policy](../../reference/legacy-compatibility.md), not
an equality or version-range test on the running or previously installed
release.

### Determine the installation target

**Implementation checkpoint (default-path upgrade verified by the maintainer):**
the installer detects the registered layout and implements the relocation,
verification and retirement sequence below. The maintainer reported a
successful 1.1.1-to-internal-1.1.2 default-path upgrade, first-launch profile
migration, shortcut launch, repeat launch and combined uninstall. This is
not approval of the exact final artifacts or the full Windows test matrix;
complete the release acceptance checklist before publishing.

| Detected installation | Target |
| --- | --- |
| No registered live installation | Normal fresh install; default `Program Files\Xenon` |
| Registered prior install at the exact legacy default directory | Migrate to the new default directory |
| Registered prior install at a custom location | Retain that location; replace the executable name |
| Registered installation already using the new name | Ordinary abbreviated in-place upgrade |
| Missing executable, conflicting destination, ambiguous/stale registration | Explicit repair or recovery; do not guess or overwrite another install |

Resolve the previous machine-wide AppId registration and verify the existing
installation. Compare normalized Windows paths rather than substring matching.
Preserve the existing confirmation and shortcut choices; the Ready page must
show the actual target when the default location changes.

### Transfer ownership safely

The implementation uses Inno Setup's existing uninstall ownership log rather
than copying or synthesizing the binary log or executing the old uninstaller.
Inno appends to a compatible log belonging to the same AppId in the original
uninstaller directory. See its
[uninstall log documentation](https://jrsoftware.org/inno-setup/documentation/topic_appendnotes.htm)
and [UninstallFilesDir documentation](https://jrsoftware.org/inno-setup/documentation/topic_setup_uninstallfilesdir.htm).

- Read the machine-wide AppId registration and validate the registered
  directory, the recorded uninstaller and its corresponding data file.
  Reject missing or conflicting records, unregistered legacy applications,
  other privilege scopes, occupied relocation destinations, and reparse
  paths. The target is the new default only for the exact old default;
  custom locations remain unchanged.
- Preserve the original directory of the uninstaller with explicit
  `UninstallLogMode=append`. Subsequent canonical updates rediscover this
  same directory from the registration. Do not delete it, move the log,
  or invoke an independent old uninstaller after the upgrade. The
  retained legacy runtime and log are intentional ownership artifacts,
  **not** another active application. At final uninstall, the appended log
  must remove recorded program files in both locations while preserving
  untracked files. This is a compatibility exception to the user-visible
  naming goal; fresh installations never use that directory.
- Capture shortcut choices by inspecting the known managed link targets,
  without overwriting conflicting canonical shortcuts. Reject an unreadable
  legacy link instead of assuming it was deselected.
- At installation confirmation revalidate the paths and registration.
  Acquire an exclusive read/write handle without modifying the legacy
  executable. If its image is mapped or the file is in use (including
  another session), stop and ask the user to close Xenon. Keep that handle
  until post-install so the old application cannot start during the copy.
  Inno's normal close-applications behavior still handles current bundle
  files. Cancellation releases the handle without retiring the executable.
- Install files, links and association commands with Inno's own transaction.
  A pending legacy-uninstaller record is written with the registration.
  The installer embeds a file-by-file SHA-256 inventory from the validated
  bundle. After Inno's commit, verify all new bundle files, the actual
  registered target, the same uninstaller/log path, association commands
  and selected shortcuts before deleting only the legacy executable and
  recognized old managed links. Never recursively delete old folders or
  attempt to infer file ownership from a directory name.
- On post-commit failure, retain the pending record and report incomplete
  migration; suppress the finish-page app launch and return a nonzero
  custom exit code. A subsequent installer can retry when the current
  registration and original uninstaller agree. If registration is
  inconsistent or a pre-commit interruption leaves an occupied destination,
  stop for explicit recovery; back up both locations and the application
  data before repair. Do not blindly remove the old folder.
- Retiring the old entry point does not mean purging every old runtime file
  immediately. The remaining files are tracked for normal uninstall.
  This deliberately trades temporary disk use for accurate ownership and
  avoidance of destructive cleanup. It is essential to test the actual
  combined uninstall log on Windows, not only the script text.


### Windows integration

Capture the presence of the existing managed Start menu and desktop shortcuts
before modifying files. Create their canonical equivalents only when previously
present, or when a fresh installation requests them. Remove the recognized
obsolete managed links after successful replacement; do not edit unrelated or
manually created shortcuts. The existing AppId registration, uninstall display
icon, optional unelevated launch, Default Apps commands and associated icons
must point to the new executable. Keep the old registered ProgIDs and
compatibility registry keys so selected defaults still work. Do not set
UserChoice or change another application's defaults.

Windows may retain historical pins or custom shortcuts pointing to the old
executable. Do not manipulate protected taskbar pins; document the possibility
that manually pinned or user-created links need to be refreshed. A normal
uninstall must remove the installed program and its managed integration and
leave application data and original media intact.

## 3. Per-user data migration

This is an application startup concern, not an elevated installer action.
Every Windows account resolves its own old and new data root with the same
platformdirs author name. First launch must work from a standard user account
that was not the account used for UAC approval.

### Inventory

The current root is opened in `XenonApplication` before dependency recovery,
settings and other services. Migrate before any stateful service opens the
new directory.

- Settings and appearance (`settings.json`, `appearance.json`).
- Library database, any required SQLite state, and library preferences
  (`library.sqlite3`, `library-preferences.json`).
- Torrent registry and native resume files (`torrents.json`,
  `torrents.json.resume/`).
- Managed FFmpeg/FFprobe and yt-dlp, their verification records, and pending/
  backup replacement state under `tools/`. Preserve recovery invariants.
- Optional library thumbnail cache may be reused when valid or rebuilt;
  it is not the authoritative library catalog.
- Do not copy live application locks or reuse old staged update installers as
  trusted installations. An in-app update can itself be executing from
  `old-root/updates/`; do not move or delete a running installer or assume
  the old tree can be removed during setup's optional post-install launch.

Preserve external configured paths, indexed media paths and torrent payload
locations. Only rebase an application-owned dependency path if it is proven
to refer to the specific managed item that actually moved. Never perform
arbitrary substring replacement inside settings, SQLite, resume data, or
user files. Unknown or user-owned content within a legacy directory must be
preserved, not silently discarded.

### Permanent startup migration

Run a lightweight discovery/preflight before the application creates or
opens its canonical data root, on every normal launch of every future
version. The presence and state of the known legacy root and canonical root
are the inputs. A dormant user profile may need exactly the same migration
when first launching a 2.x or later build as when first launching 1.1.2.
No elevated installer activity or global search of other user profiles is
required. Discover only the known paths for the current Windows account.

Use a durable migration identity (for example, the legacy-name layout
migration), independent of the product version, and an idempotent completion
record. Never replay a completed migration over newer canonical state merely
because a backup or unrelated content remains at the legacy path. If the
record is missing or inconsistent, or both independent profiles contain
state, treat it as a recovery/conflict case, not a fresh profile or an
invitation to overwrite data. Subsequent data schema migrations run after
identity discovery/migration, in the correct order for the saved schemas.

The normal canonical-only path must remain inexpensive; no full copy or
recursive scan of an already migrated profile on each launch. Keep the
legacy implementation and fixtures when introducing new versions or other
storage migrations.

The layout engine lives in `xenon/application/profile_migration.py`. It
stages and byte-verifies recognized persistent entries in a uniquely named
sibling directory, then publishes that directory with a
`.xenon-profile-migration.json` completion record identified by
`legacy-name-layout-v1`. SQLite WAL/rollback journals are included; shared
memory, locks, update installers and thumbnails are excluded. The original
profile is retained as a recovery copy. Only exact, copied managed tool
paths in the known settings schema are rebased. An unmarked pre-existing
canonical directory is a conflict when legacy state exists, even when the
directory appears empty. An abandoned stage can be retried from the intact
source but is never opened as a profile; if it is the only remaining
potential recovery copy, stop instead of initializing an empty profile.
The caller must acquire the startup and legacy locks before invoking the
engine; the transaction is not a replacement for single-instance locking.
`application/startup/profile.py` owns the sibling startup guard and profile
locks, and `application/startup/notifications.py` owns startup dialogs. A
primary holds the legacy profile lock while its recovery copy remains; a
subsequent new-client launch forwards to the canonical IPC address. A
running legacy client blocks migration with an explicit close-and-retry
message. When migration is required, a themed modal popup appears before
opening the main shell. The user chooses Migrate profile or Close Xenon.
Closing leaves both profiles untouched and releases the locks. Accepting
runs the filesystem transaction on a background worker; its popup reports
verified copy progress and does not dismiss while the transaction is active.
Both locks remain held until the worker stops. The startup guard is released
after canonical ownership has been established, before opening services.

### State machine and locking

The old client uses a QLockFile at `old-root/application.lock` and derives
the IPC address from the resolved root plus the legacy namespace. Renaming
only the root or only the namespace is insufficient to coordinate old/new
processes.

- No old root and no new root: create a fresh canonical profile normally.
- Old profile only: acquire compatible ownership of the old profile before
  reading it, and exclusive protection of the new target before publishing.
  If the old app is running, do not migrate; forward/activate safely where
  appropriate or explicitly ask the user to close it. Do not open a second
  database or torrent session.
- Canonical profile only, or verified completed migration: use the canonical
  profile and normal single-instance IPC. The original backup is not another
  active profile and must not be automatically imported again.
- Both roots containing independent data, or an interrupted/ambiguous
  migration: distinguish a verified migration marker from a genuine
  conflict. Preserve both and show actionable recovery information. Do not
  pick based on modification timestamps or merge multiple databases
  automatically.

Design an idempotent migration transaction with staging, validation, a
completion record and recovery. Copy/relocate only owned data while the
necessary locks are held. Publish the new root only after verification,
including adequate disk space, safe paths, complete required state and
consistent SQLite/torrent/dependency records. Keep the legacy source or a
verified rollback backup until success is established. Cleanup must be
bounded to confirmed owned entries, not a blanket deletion of the old root.
A migration exception must not fall through to initialization of blank
settings or an empty library.

Coordinate legacy locks and canonical locks in a fixed order to avoid
deadlocks and races, and do not copy old lock files. Release locks on error,
shutdown and restart. New launches and file associations should forward to
the single canonical primary process once migrated. Older binaries launched
manually after a migration are unsupported as a rollback method; do not
pretend a previously shipped binary can understand the new profile. Provide
a documented recovery/backup path instead.

### Update checks and startup notifications

Once the primary shell is shown, start one background check through the
existing Settings update panel and task manager. The same panel owns the
check, download and verified installer state; manual checks never create
a second simultaneous update check. No automatic installer execution or
consent bypass is introduced. Offer a newer installable release only after
the authenticated check succeeds; defer the prompt while an association
request or another modal dialog is active. Accepting starts the existing
download/verification task and displays its progress in the same themed popup, with cancellation available. A successful
verified download transitions the popup to an Install update / Later
decision. Settings still reflect the same task and staged installer. Both
startup and manual installation use the same orderly shutdown path. A declined prompt leaves the manual update controls usable. Current
versions, connectivity failures and development builds that cannot install
in-app updates do not produce an intrusive startup dialog.

The reusable action/progress popup lives in
`xenon/gui/components/action_popup.py`; it owns presentation and dismissal
rules, not worker state, update authorization or migration policy. Other
feature confirmations can reuse it without creating new update/migration
paths.

## 4. Implementation sequence

Use separate reviewable batches, with source-suite and Windows checks after
each relevant change.

1. Canonical identity and release/build contracts. Add regression proof that
   the unchanged 1.1.1 authenticated updater recognizes the 1.1.2 asset.
2. Testable data-root migration and startup/IPC integration, independent of
   the eventual installer path relocation. Exercise conflicts and injected
   failures before opening stateful services.
3. Installer migration of program files, links, registration and user-facing
   paths. Verify clean install, in-place upgrade, cancellation and uninstall
   using real Windows fixtures. Do not declare this complete merely because
   the Inno script compiles.
4. Current documentation, final naming audit and optional icon polish.
   Archive existing docs rather than rewriting historical asset names.
5. Confirm the candidate version, exact signed build and the
   [1.1.2 release acceptance](release-checklist-1.1.2.md).

Use 1.1.2 as the candidate version once the published asset naming changes:
the released 1.1.1 bridge accepts the new name beginning at 1.1.2.
No batch is permission to publish an intermediate build whose migration is
incomplete. The release candidate must satisfy all gates together.
