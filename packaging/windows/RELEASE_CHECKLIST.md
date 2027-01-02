# Xenon Windows release checklist

Complete on Windows x64 with Python 3.13 and the actual release artifacts.
A successful unit test run or build alone is not a release sign-off.

For the current stable release line, complete the common checks and the
Ed25519-authenticated release path. Preserve the stable application ID,
association registrations and embedded public key. Change deployment and
storage identities only through the tested migration contract. Follow the
[permanent legacy compatibility policy](../../docs/reference/legacy-compatibility.md). The 0.1.0 manual-only and optional
Authenticode sections are not prerequisites for this release line. For 1.1,
also complete the [Library release acceptance](../../docs/versions/1.1/release-checklist.md).
For the identity migration, complete the
[1.1.2 release acceptance](../../docs/versions/1.1/release-checklist-1.1.2.md).
For 1.2.0, also complete the [1.2 release acceptance](../../docs/versions/1.2/release-checklist.md), including the integrated Qt Multimedia bundle and editor export.

## Build and distribution

- [ ] Full pytest suite passes; record version and test result.
- [ ] Review third-party licenses and redistribution terms for every bundled
      runtime, including Qt/PySide6, libtorrent, Python, native libraries,
      PyInstaller, assets, and tools distributed or downloaded separately.
      Include applicable notices and satisfy the relevant distribution
      obligations before publishing. Review the actual build; the build
      script does not certify license compliance. See [third-party review](THIRD_PARTY_REVIEW.md).
- [ ] Confirm the GPLv3 license and corresponding source, including necessary
      build scripts, are available for the exact tagged release and any bundled
      dependencies that require source availability. Preserve notices.
- [ ] Use a fresh build output; confirm the version in the UI and installer.
- [ ] Smoke-test the standalone bundle before compiling the installer. Confirm
      `xenon.exe` launches normally and `xenon-cli.exe` runs from a terminal
      with the shared runtime, without a source checkout or installed Python.
      Test CLI help/version, invalid syntax, real inspection and JSON/exit
      codes, a conversion/download, overwrite decline and Ctrl+C cleanup.
      Verify help/version while the GUI is open and that operational commands
      refuse a busy profile.
- [ ] Verify both executables and the shared runtime are installed, updated
      and uninstalled together (including custom install locations); only
      the GUI receives shortcuts/associations. Confirm the installer does not
      alter PATH and does not silently restart a console job. Finish or
      cancel active CLI work before an installer upgrade/uninstall.
- [ ] Exercise saved restart-bound paths, the restart confirmation, and the
      packaged application's relaunch; verify the new process owns the same
      data directory and that staged managed tool replacements activate.
- [ ] Verify an installation upgrade from the previous published stable build
      without uninstalling it first. Check saved settings,
      indexed library, torrent state, managed tools, shortcuts and associations.
      Confirm one working installation and one active data directory; the
      documented legacy recovery copy and uninstall ownership files are retained.
- [ ] On a clean installation, verify the custom artwork in Windows light and
      dark modes and at normal/high DPI. Verify Start menu is selected and
      desktop is not by default; test opting out of Start menu and opting in
      to desktop. Verify the actual shortcuts match the choices.
- [ ] Upgrade an existing installation in a custom location, including from
      the previous version with its unconditional Start menu shortcut.
      After UAC, the first interactive setup page must be the Install
      confirmation, not Welcome, Destination or Shortcuts. Cancel once
      without installing; then complete the update. Check existing
      shortcut presence/absence, path, data, associations and uninstall
      registration. Repeat with neither shortcut present. Confirm Finish
      retains the optional unelevated launch.
- [ ] With no registered installation, confirm the normal fresh-install wizard
      is used. A stale or incomplete registration must block for recovery,
      not silently overwrite files or begin a parallel installation.
- [ ] If moving from the older per-user development installer, uninstall it
      without deleting the user's data. Install the new all-user build.
- [ ] On a separate standard Windows account, confirm the application is
      available and uses its own per-user data directory.
- [ ] Test startup, icons, file inspection, conversion, authorized downloads,
      torrent registration, library scans, settings, and managed dependency
      installation/replacement/recovery using local or authorized test files.
- [ ] Confirm normal user privileges after installation; only the installer
      requests elevation.
- [ ] Inspect keyboard navigation, focus, scaling, long errors and light/dark
      rendering where supported.

## Long-term legacy compatibility

- [ ] Keep the legacy-name installer discovery and startup migration
      regression fixtures for all future versions. Test actual on-disk
      layout and saved migration state, independent of release numbers.
- [ ] When installer, startup, data paths, locks, or persistence schemas
      change, test a direct upgrade from a released pre-migration
      machine-wide installation (1.1.1) to the current candidate, including
      a standard Windows account whose legacy profile has never migrated.
      Do not require any intermediate release to be installed.
- [ ] Check that an already migrated profile does not replay migration or
      overwrite newer state when the legacy source/backup still exists,
      and that conflict/failure remains recoverable without blank data.

## Windows launch associations

- [ ] Start Xenon; start it again from the Start menu. The existing window
      activates and only one instance owns the data directory.
- [ ] Select Xenon in Windows Default apps for .torrent and magnet. Confirm
      installing it did not change the user's existing defaults.
- [ ] Double-click a known local test .torrent with Xenon closed; confirm the
      import dialog appears and cancellation registers no transfer.
- [ ] Repeat with Xenon running and minimized. Confirm the original window
      opens the same dialog and the forwarding process exits.
- [ ] Repeat with a valid magnet for an authorized test distribution. Confirm
      the existing configuration/registration flow is used.
- [ ] Open multiple requests in quick succession; dialogs must not nest.
      Cancel each and ensure requests are processed in order.
- [ ] Exercise invalid/missing source, extra launch switches, unavailable
      primary, and a launch during shutdown. Confirm clear failure without a
      second data owner or silent transfer registration.
- [ ] Uninstall Xenon. Confirm its shortcuts and advertised handlers are
      removed, other applications' handlers remain, and Xenon data remains.
- [ ] Repeat on each Windows version actually advertised as supported.

## Unsigned manual release (initial public alpha)

- [ ] Confirm both UPDATE_SIGNER_SHA256 and UPDATE_RELEASE_PUBLIC_KEY are empty in the built client and check
      for updates and the official release-page action work. In-app installer
      download and execution must remain unavailable.
- [ ] Run build_windows.py finalize-manual-release on the exact tested installer.
- [ ] Review the manifest: manual distribution, publisher signature not
      verified, correct asset name, exact size, SHA-256 checksum and version.
- [ ] Test a manual upgrade from an earlier installer with preserved settings,
      library, torrent state and managed dependencies. For a first release
      with no public predecessor, use the existing development installer.
- [ ] Tag the exact build source and prepare the GitHub draft. Include the
      installer, manifest, reviewed notices, required source materials and
      release notes that disclose the unsigned status.
- [ ] Verify the uploaded asset's size and SHA-256 before publishing.
- [ ] Publish as a normal release if the stable-channel checker should discover
      it. Label its maturity as alpha in the notes. Verify discovery from an
      older client. Do not overwrite a published asset with a different build.

## Authenticated unsigned release (Ed25519 manifest)

- [ ] Preserve the embedded public key used by earlier trusted releases; keep
      the matching encrypted private key and passphrase outside Git. Leave
      the Authenticode pin empty.
- [ ] Review cryptography and bundled transitive dependencies and their
      actual wheel/native library notices and source requirements.
- [ ] Run build_windows.py finalize-keyed-release with the private key.
      Verify the exact installer, release-manifest.json and release-manifest.sig
      match the signed release. Attach all three to the stable v-prefixed tag.
- [ ] Verify the previous trusted stable client accepts and installs the new
      authenticated release using the same embedded public key. A legacy
      v0.1.0 client needs the documented manual transition to a trusted client.
- [ ] Test missing/modified manifest, invalid signature, wrong key, altered
      installer, downgrade, interrupted download, cancelled UAC and failed
      install. No untrusted or corrupt installer should execute.
- [ ] Verify explicit installation requests normal Windows approval, the
      installed version changes, and user data and normal privileges survive.
- [ ] Check the actual uploaded draft files before publication. Preserve the
      original bytes and never overwrite a released version.

## Authenticode-signed release (optional alternate trust mode)

- [ ] Use an authorized trusted Authenticode signing identity, with its
      SHA-256 public certificate fingerprint embedded in the client before
      creating the bundle; keep private credentials outside Git.
- [ ] Sign and timestamp the installer; verify the signature. Review signing
      the other application executables and uninstaller as appropriate.
- [ ] Run build_windows.py finalize-release on the exact signed installer.
- [ ] Use a real earlier signed client and a newer release with the same
      trusted signer. Test a complete update with preserved settings, library,
      torrent state, and managed dependencies.
- [ ] Test network failures, cancellation, digest mismatch, invalid signer,
      older version, missing asset, cancelled UAC, and failed install. Confirm
      no unsigned or corrupt update is executed. Test manual reinstall as the
      recovery path; there is no automatic installer rollback.
- [ ] Reopen the upgraded application and check the displayed version.
- [ ] Compare the GitHub draft asset name, size and SHA-256 with
      release-manifest.json. Download the draft asset using an authorized
      account and check its signature again before publishing.
- [ ] Publish the stable release matching the manifest tag and confirm the
      public update check sees it. Do not overwrite a published asset with a
      different build of the same version.

Complete the common checklist and the applicable distribution path before
publishing. The signed path is not a prerequisite for an unsigned manual
release. Do not advertise in-app installation until the selected authentication
method and end-to-end update acceptance tests pass.
