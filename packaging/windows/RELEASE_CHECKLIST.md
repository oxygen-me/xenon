# Xenon Windows release checklist

Complete on Windows x64 with Python 3.13 and the actual release artifacts.
A successful unit test run or build alone is not a release sign-off.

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
- [ ] Smoke-test the standalone bundle before compiling the installer.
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

- [ ] Set the public key before building; keep the encrypted private key and
      passphrase outside Git. Leave the Authenticode pin empty.
- [ ] Review cryptography and bundled transitive dependencies and their
      actual wheel/native library notices and source requirements.
- [ ] Run build_windows.py finalize-keyed-release with the private key.
      Verify the exact installer, release-manifest.json and release-manifest.sig
      match the signed release. Attach all three to the stable v-prefixed tag.
- [ ] Manually install the first trusted client (v0.1.0 cannot authenticate
      this new format). Test a later release with the same embedded public key.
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
