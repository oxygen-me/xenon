# Windows installer build

Build on x64 Windows using the project's Python 3.13 virtual environment.
This is an unsigned development installer, not yet a public release.

## Build and test the standalone application

From the repository root:

```powershell
python -m pip install -e ".[release]"
python packaging/windows/build_windows.py bundle
```

The bundle is placed at:

```text
dist/windows/<version>/bundle/xenon-122/xenon-122.exe
```

Close any running Xenon instance, launch the EXE directly from the bundle and
verify startup, SVG icons, Qt, libtorrent, media workflows, settings, and clean
shutdown. Keep the entire bundle directory together; the EXE alone is not
standalone. On a clean Windows account, test the in-app dependency installation
buttons separately.

The build does not copy FFmpeg, FFprobe, or yt-dlp executables from your machine.
Xenon continues to discover and manage those dependencies at runtime.
Managed tool downloads and application updates use truststore and the native
Windows certificate verification policy. TLS hostname and certificate
verification remain mandatory; a verification failure never causes an
unverified retry. The release environment must include the pinned truststore
dependency from pyproject.toml.

If PyInstaller reported a successful build but post-build validation failed
before creating the manifest, correct the validation problem and run:

```powershell
python packaging/windows/build_windows.py finalize-bundle
```

Use this only for a completed build of the current application version in the
same release environment. The command rechecks the existing files and creates
the missing manifest without rebuilding; it cannot prove runtime compatibility
or replace launching and testing the EXE. Existing manifests are never replaced.

## Build the installer

Install Inno Setup 7 or 6 (including ISCC.exe) from the official publisher:

https://jrsoftware.org/inno-setup/downloads

Then run:

```powershell
python packaging/windows/build_windows.py installer
```

If the compiler is not found automatically, specify its installed path:

```powershell
python packaging/windows/build_windows.py installer --iscc "C:\Program Files\Inno Setup 7\ISCC.exe"
```

The installer is placed at:

```text
dist/windows/<version>/installer/xenon-122-<version>-win-x64-setup.exe
```

The default install is machine-wide under Program Files\xenon-122.
Windows requests administrator approval; Xenon itself runs normally without
elevation. **Before moving from a development per-user installer to this
machine-wide version, uninstall the old per-user application using Windows
Settings.** Do not delete its application data. The installer does not
automatically migrate installations across privilege scopes.
It creates a Start menu shortcut and offers an optional desktop shortcut.
Uninstall removes installed application files and shortcuts, not the
application data, downloads, library, or managed dependencies.

The installer advertises .torrent and magnet handlers in Windows Settings.
It does not take over existing defaults or edit UserChoice. Select xenon-122
under Settings > Apps > Default apps (or use Open with for .torrent files).
Uninstall removes only Xenon's advertised handlers, not other applications'
associations. A clean-machine test is required to confirm the protocol appears
in the supported Windows versions.

Opening a file or link launches the existing import dialog. When Xenon is
already open, the new process forwards the request via a local user-scoped
Qt socket and exits without opening a second data store or torrent session.
The existing process queues at most eight pending requests and processes them
after modal dialogs close; pending requests are not persisted across shutdown.
The executable also accepts `--open` plus a single valid magnet URI or local
.torrent path. Other arguments are rejected.

If you supply a Windows application icon at `xenon/assets/xenon.ico`, the
build uses it for the application executable and installer. The build works
without a custom icon too.

## Rebuilding

The script refuses to overwrite existing bundle or installer artifacts.
For another build of the same version, select a fresh output directory and
use the same directory in both stages:

```powershell
python packaging/windows/build_windows.py bundle --output dist/windows/retry
python packaging/windows/build_windows.py installer --output dist/windows/retry
```

Installer compilation rechecks the bundle manifest and file hashes. If the
bundle changed after building, create a new bundle rather than packaging
modified or stale output.

Before public distribution, verify third-party notices and redistribution
terms, code signing, clean-machine installation and upgrade/uninstall behavior,
accessibility, and any intended file associations.

## Application update releases

The Settings workspace checks the public GitHub repository's latest published
stable release. Set `xenon/metadata.py` VERSION to the new version, build and
test a fresh bundle and installer, and create a matching stable release tag
(e.g. `v0.1.1`). Upload the exact
`xenon-122-0.1.1-win-x64-setup.exe` asset. The API must report its SHA-256
digest and size. The application compares versions, so older releases and
prereleases are not installed.

Development installers remain unsigned. The in-app download/install buttons
are intentionally disabled while UPDATE_SIGNER_SHA256 is empty (or while
running from Python source). Checking and opening the official release page
still work. A matching download checksum alone is not publisher authentication.

For production updates, sign each installer using an Authenticode signing
identity trusted by Windows. Before building the initial trusted client,
set UPDATE_SIGNER_SHA256 in metadata.py to the lowercase 64-hex SHA-256 of
the signing certificate's DER bytes, obtained from the independently verified
certificate. Do not copy this pin from a downloaded release. A trusted
certificate replacement requires a separately trusted client update.

The updater checks the download size and digest, then Windows Authenticode
trust, the pinned certificate, and signed Windows file version. Install is
explicit and uses normal application shutdown before opening the installer
through the Windows shell. There is no silent installation or elevation
bypass. Reopening Xenon is offered by Inno Setup or via Start menu; cancelling
the UAC prompt leaves the old installation intact.

Staging uses unique directories under the current user's Xenon data
directory / updates. Failed/incomplete downloads are removed. Completed
installers remain available for troubleshooting and may be removed after
closing Xenon and the installer. There is no automatic fallback/rollback of
a partially failed Windows installation.

Test with a separate signed release and clean Windows account before enabling
production update delivery. Verify a rejected signature, cancelled update,
successful version upgrade, normal privileges after relaunch, and preservation
of settings, library, torrent state, and managed dependencies.

## Finalize a signed release

The bundle manifest records the publisher certificate pin in effect when
the bundle was built. Changing the pin requires a new bundle. The development
build and installer commands still work with an empty pin.

After obtaining access to an independently trusted Authenticode signing
identity, configure its SHA-256 public certificate fingerprint in
`xenon/metadata.py` **before building the trusted client**.

Build the bundle and installer normally. Sign and timestamp the final
installer with your signing provider or the Windows SDK SignTool using the
authorized certificate. Follow the provider's instructions; keep private keys
and signing credentials out of the repository. For SignTool instructions:
https://learn.microsoft.com/en-us/windows/win32/sec-crypto/using-signtool-to-sign-a-file

For example, after signing the installer and verifying it with your signing
provider, run:

```powershell
python packaging/windows/build_windows.py finalize-release
```

Use the same `--output` directory as the bundle and installer stages if you
overrode it. This verifies the original bundle manifest, checks the signed
installer using the same publisher and version verifier as the updater, and
writes `release-manifest.json` with the exact filename, size, SHA-256, signer
fingerprint, version and GitHub tag. It refuses an unsigned installer, wrong
signer, changed bundle, changed installer, or non-stable version. It never
uploads or publishes a release. Do not modify the verified installer afterward.

Once the release checklist passes, create the matching GitHub release as a
draft, attach the installer and optionally the release manifest, and verify
the asset's size and digest. Publish as a stable release only when the
downloaded asset matches the manifest. The updater uses the official release
asset metadata; it does not trust an unsigned release manifest as a signature.

See [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) for the remaining real-device
validation and distribution review. Unsigned development builds are not
automatically executable updates; this restriction is intentional.
