# Xenon 1.1.2 — release acceptance

This supplements the [common Windows checklist](../../../packaging/windows/RELEASE_CHECKLIST.md).
Use disposable test installations or backed-up user data and local or
authorized test media. Record the exact tested commit, installer and
Windows environment. Source tests alone cannot validate a Windows migration.

## Identity and update authentication

- [ ] The full Windows pytest suite passes; pure-Python migration tests cover
      missing, stale, conflicting, interrupted and already migrated state.
- [ ] The standalone bundle is `bundle/xenon/xenon.exe` and the installer
      is `xenon-1.1.2-win-x64-setup.exe`. New builds, metadata, file versions,
      usage text, settings links and project URLs agree.
- [ ] Development install in a fresh virtual environment exposes the
      `xenon` entry point and `python -m xenon` works. Document cleanup of
      the old editable install.
- [ ] Build and sign using the existing release key and manifest application
      ID; verify the exact installer size, digest, filename, signature and
      version. Before publication, test the unmodified 1.1.1 release parser
      and verifier against the candidate metadata and signed bytes.
- [ ] Current-client update tests reject unrelated repositories, malformed
      or ambiguous assets, bad signatures, incorrect hashes and downgrades.
      Do not weaken validation or publish both filename variants.
- [ ] All active README, packaging, release-page and project links use the
      new repository. Audit old-name occurrences and explicitly account for
      every compatibility or historical reference.

## Fresh install and installer upgrade

- [ ] Clean install into the new default directory, with each shortcut
      option selected and deselected. Verify the executable, Start menu,
      taskbar icon, installed application name and Default Apps presentation.
- [ ] Upgrade a released 1.1.1 default-path installation using the new
      installer. The abbreviated install confirmation displays the correct
      target; no uninstall/reconfiguration is required.
- [ ] Repeat from a supported older machine-wide version with the manual
      installer; preserve the user's data and avoid duplicate installations.
- [ ] Repeat from a custom directory (including spaces and non-ASCII
      characters); preserve its location while using the new executable.
- [ ] Check each prior shortcut combination, including neither and a
      manually removed shortcut. Only installer-managed links are migrated;
      no duplicate or obsolete managed shortcuts remain.
- [ ] Exercise cancellation, an occupied destination, locked old files,
      another running Windows session, and interrupted replacement. Verify
      the existing installation is recoverable, no unrelated files are
      removed, and rerun has a safe outcome. Exercise a junction in either
      location and an unrelated shortcut occupying the canonical name.
- [ ] Confirm one Apps & features/installed-app entry, correct uninstall
      target, and no runnable old installed executable. Reinstall 1.1.2;
      it recognizes the canonical path without rerunning relocation and
      appends to the same original uninstaller log. Confirm a fresh install
      has no legacy uninstaller directory and a migrated install retains
      only old ownership artifacts, not the old application executable.
- [ ] Test .torrent and magnet launches when closed, running and minimized,
      including an account other than the installer administrator. Previously
      selected Xenon defaults still work; other defaults remain unchanged.
- [ ] Uninstall after a migrated install, not only a fresh install. Confirm
      program files and owned registration/shortcuts are cleaned correctly
      without deleting per-user application data or original media. In a
      default-path migration, confirm both old and new recorded files are
      removed by that single uninstall. Place an unrelated file in the old
      installation directory before migration and confirm it survives both
      upgrade and uninstall.

## Per-user data and lifecycle

- [ ] Starting from a populated legacy root, compare appearance, settings,
      configured external paths, library records and preferences, managed
      tools, torrent registry and resume state before and after migration.
      Existing media and download locations are unchanged.
- [ ] Decline the migration prompt and confirm Xenon exits without creating
      the canonical profile or leaving locks. Accept on the next launch
      and verify the themed progress popup, successful publication and
      normal shell startup; inject a copy failure and confirm completion
      is never reported.
- [ ] A separate standard Windows account with its own legacy data migrates
      on first normal launch, without administrative privileges or access to
      another user's profile. A genuinely new account gets a fresh root.
- [ ] Test managed dependency recovery/pending replacement and launch via
      the installer's completion screen when the old staging installer may
      still be running from the legacy data root.
- [ ] Test missing legacy root, populated canonical root, independent data
      in both roots, inadequate disk space, inaccessible or reparse paths,
      database/staging failure, and interrupted/repeated migration. The old
      state remains recoverable; no silently empty replacement profile
      appears and no user content is lost.
- [ ] Test simultaneous launches and an active legacy primary, external
      launches during migration, restart-required settings and clean
      shutdown. Exactly one process owns the active profile and no
      second torrent session or database opens during migration.
- [ ] Verify restart, inspection/conversion using authorized local test
      media, library search, managed tool discovery and saved transfer
      restoration after migration. Check that the legacy root is no longer
      actively used (aside from documented archival/recovery artifacts).

## Startup update prompts

- [ ] A primary launch runs one background application update check; a
      secondary launch only forwards. Current releases, offline startup
      and failed verification produce no startup update prompt.
- [ ] Simulate a newer authenticated release on a packaged Windows build:
      decline and confirm the prompt, confirm/decline the installation
      after verification, and check cancellation and failure paths.
      The same popup reports real download and verification progress and
      presents the install decision. Verify the shared action popup heading
      is draggable during decisions and progress, its wrapped text fits at
      normal/high DPI, and hidden buttons do not reserve an empty row.
      Settings reflect the same task state
      and manual updates remain usable.
- [ ] A pending association import or another modal dialog defers the
      update prompt. Closing Xenon stops pending prompts and safely
      cancels background work; no installer launches without consent.

## Permanent skip-version coverage

- [ ] Prove installer detection and startup migration depend on layout/state,
      not a specific previous or current application version. Exercise the
      same legacy fixture with a simulated later product version.
- [ ] Install the candidate over a supported legacy deployment that has
      never run 1.1.2, including a separate previously unused Windows
      profile containing legacy data. Its first subsequent launch migrates
      directly; no intervening releases are required.
- [ ] Verify repeated launches after migration are cheap and idempotent,
      including an old backup still present and newer canonical state.
- [ ] Keep these fixtures and the [permanent compatibility policy](../../reference/legacy-compatibility.md)
      in the shared release gates for future versions.

## Publication

- [ ] Test the exact final bundle and installer on Windows; review source
      and third-party notices as in the common checklist.
- [ ] Publish `v1.1.2` in oxygen-me/xenon as a normal stable release, attaching
      the one canonical installer, exact signed manifest and detached
      signature. Never replace a published binary.
- [ ] Verify the live authenticated 1.1.1 → 1.1.2 in-app update on a real
      Windows client after publication, including its new path, first-run
      data migration and subsequent update check.
- [ ] Release notes explain that pre-bridge versions may require manual
      installation, and that historical or manually pinned shortcuts may
      need refreshing. Identity migration is complete only when the live
      upgrade has been verified.
