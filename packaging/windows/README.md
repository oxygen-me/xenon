# Windows installer build

Build on x64 Windows using the project's Python 3.13 virtual environment.
The existing stable release line uses Ed25519-authenticated release manifests.
Retain the embedded public key and existing installer identity and
asset naming convention; follow [authenticated unsigned releases](#authenticated-unsigned-releases-recommended-for-this-project).
The 0.1.0 manual-only and optional Authenticode workflows below are separate
distribution modes, not the current release path.

## Build and test the standalone application

From the repository root:

```powershell
python -m pip install -e ".[release]"
python packaging/windows/build_windows.py bundle
```

The bundle is placed at:

```text
dist/windows/<version>/bundle/xenon/xenon.exe
dist/windows/<version>/bundle/xenon/xenon-cli.exe
```

Close any running Xenon instance or console job. Launch `xenon.exe` directly
from the bundle and verify startup, SVG icons, both themes, Qt, libtorrent,
media workflows, settings, restart and clean shutdown. Both executables share
the same `_internal` runtime directory; keep the entire bundle together.

Bundle finalization also runs the actual console executable with
`--version`, `--help`, invalid syntax and two invalid media requests.
It checks lazy runtime imports as well as the expected exit codes and
stdout/stderr contract before recording the bundle manifest.
This is a startup-only check; test an actual headless media operation before
compiling the installer:

```powershell
$cli = (Resolve-Path "dist/windows/<version>/bundle/xenon/xenon-cli.exe").Path
& $cli --help
& $cli --version
& $cli inspect "C:\Media\example.mp4" --json
$LASTEXITCODE
```

Substitute the actual build version and a local test file. For operational
commands the GUI must be closed; help and version work even while it is
running. See the [CLI contract](../../docs/versions/2.0/cli.md) for batching,
cancellation, dependency discovery and output replacement. On a clean Windows account, test the in-app
dependency installation buttons separately.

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

Install Inno Setup 7 or 6.6+ (including ISCC.exe) from the official publisher.
The installer uses PNG wizard artwork and the modern dynamic color mode:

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
dist/windows/<version>/installer/xenon-<version>-win-x64-setup.exe
```

The canonical machine-wide installation is Program Files\Xenon, with
`xenon.exe`, `xenon-cli.exe` and the existing GUI shortcuts. The console
executable is installed, updated and removed with the rest of the bundle.
Setup does not change PATH or add a console shortcut. For the default location,
run `& "$env:ProgramFiles\Xenon\xenon-cli.exe" --help` in PowerShell; for a
custom installation use that directory instead. Close or cancel running CLI
jobs normally before upgrading or uninstalling. The public display name and executable
name are supplied to the installer from the validated build identity.
The app ID, registered application identifiers, existing Default Apps
ProgIDs and authenticated-release identity remain unchanged. The release
asset prefix is `xenon`, independent of the executable name. The bundle
manifest records both executable identities and hashes every bundle file;
rebuild old GUI-only bundles rather than copying in a CLI executable or
reusing an old manifest.

**2.0.0 candidate:** complete the [2.0 release acceptance](../../docs/versions/2.0/release-checklist.md)
and common release gates before finalizing or publishing. The permanent
[legacy identity migration](../../docs/reference/legacy-compatibility.md)
remains supported. Verify actual frozen Qt Multimedia playback and editor
export, not just the standalone preview probe.
Test on a disposable Windows installation before upgrading your primary copy.
Windows requests administrator approval; Xenon itself runs normally without
elevation. **Before moving from a development per-user installer to this
machine-wide version, uninstall the old per-user application using Windows
Settings.** Do not delete its application data. The installer does not
automatically migrate installations across privilege scopes.
A fresh install offers both shortcuts: Start menu is selected by default,
desktop is not. Both can be deselected. It shows the branded welcome,
destination, shortcuts, confirmation, progress and completion pages.

When a supported machine-wide installation is registered, Setup preserves
its managed shortcut choices and custom location. It relocates an exact
legacy default-path installation to Program Files\Xenon, preserving the
same AppId and its original uninstall log. It goes directly to an explicit
Install confirmation after UAC, showing the actual target. Close all old
Xenon instances before confirming the migration. The installer verifies
the new bundle against its embedded file hashes and checks registration
and shortcuts before retiring the old executable and matching managed links.
The old default directory may remain until normal uninstall: its log and
remaining recorded runtime files are retained deliberately, not used by the
new Xenon executable. Do not delete this folder manually. Conflicting,
unsafe, or stale installations are blocked rather than overwritten.
A post-commit verification or retirement failure reports incomplete migration,
suppresses launch and leaves a retry record; rerun Setup after resolving the
reported problem. See the migration design for cases requiring manual repair.
The existing optional Launch Xenon action remains on completion.
Uninstall removes installed application files and shortcuts, not the
application data, downloads, library, or managed dependencies.

The installer advertises .torrent and magnet handlers in Windows Settings.
It does not take over existing defaults or edit UserChoice. Select Xenon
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

The build uses `xenon/assets/xenon.ico` for the executable and installer.
The same ICO is loaded at runtime, including source launches. Its editable
master is `xenon/assets/xenon-icon.svg`; when changing the master, regenerate
the single multi-resolution ICO (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72,
80, 96, 128 and 256 pixels). Render each size from the vector and retain
transparent pixels outside the silhouette. Inkscape and Pillow can do this
offline; neither is a required application dependency. The title bar uses
the separate theme-tinted `xenon-lettermark.svg` master.

### Installer artwork

The two replacement images live under `packaging/windows/artwork/`.
They currently use the existing Xenon wordmark and application icon; this
art can be replaced without editing the build script or application.

| File | Recommended export | Use |
| --- | --- | --- |
| `wizard-banner.png` | 656 × 1256 px (164:314 aspect ratio), opaque | Left panel of welcome and completion |
| `wizard-mark.png` | 256 × 256 px, transparent | Upper-right header on the other pages |

Inno Setup scales these images for the system DPI. Leave the square mark's
background transparent so it works with both light and dark system themes.
Both dynamic appearance modes explicitly reference the same artwork.
Use the same filenames and proportions when exporting replacement artwork
from the design source. No artwork tool or extra runtime dependency is needed
to compile the installer.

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
modified or stale output. Bundles produced before the canonical executable identity change
must be rebuilt, because the bundle manifest records the display and executable names.

Before public distribution, complete the applicable release checklist, including
third-party notices and source availability, clean-machine installation,
upgrade/uninstall behavior, accessibility, and file associations. Signing is
optional for manual releases; in-app installer execution requires release authentication.

## Application update releases

Xenon checks the canonical public GitHub repository's latest published
stable release once on primary startup. It asks before downloading and again
before closing to install; the Settings workspace also supports a manual
check through the same authenticated update flow. Set `xenon/metadata.py` VERSION to the new version, build and
test a fresh bundle and installer, and create a matching stable release tag
(e.g. `v1.2.0`). Upload the exact
`xenon-1.2.0-win-x64-setup.exe` asset with its signed manifest and signature.
Do not attach a second installer with the legacy filename; the 1.1.1 bridge
rejects such a release as ambiguous. The API must report its SHA-256
digest and size. The application compares versions, so older releases and
prereleases are not installed.

Windows Authenticode is optional: the application supports either a pinned
Ed25519 release public key or a pinned Authenticode certificate. Both pins
must not be configured at once. With neither pin, or when running from Python
source, in-app installation is disabled; checking and opening the official
release page still work.

### Authenticated unsigned releases (recommended for this project)

Use an encrypted Ed25519 key to authenticate a release without purchasing a
Windows code-signing certificate. This authenticates the installer bytes to
Xenon, not to Windows or SmartScreen. UAC and any OS warnings still apply.

**For 1.1 and subsequent releases, reuse the existing private key matching the public key in metadata.**
Do not run the one-time key generation step below for an already trusted release line.

One-time setup for a new trusted release line, in the development environment:

```powershell
python -m pip install -e ".[dev,release]"
python packaging/windows/build_windows.py generate-update-key --key-file "$HOME\xenon-update-key.pem"
```

Use a strong passphrase. Keep the encrypted private key outside the repository,
back it up privately, and never upload or commit it. Copy only the printed
`UPDATE_RELEASE_PUBLIC_KEY` value into `xenon/metadata.py`; leave
`UPDATE_SIGNER_SHA256 = ""`. Commit the public key before building.
Existing v0.1.0 installations must manually upgrade once to this trusted
client. Preserve the same public key in subsequent releases. Losing the private
key or replacing it requires a separately trusted client upgrade.

For each subsequent release, set VERSION, build and test the bundle and
installer as usual, and run:

```powershell
python packaging/windows/build_windows.py finalize-keyed-release --key-file "$HOME\xenon-update-key.pem"
```

Attach these three exact files to the matching v-prefixed stable GitHub
release, along with required notices/source materials:

- `installer/xenon-<version>-win-x64-setup.exe`
- `release-manifest.json`
- `release-manifest.sig` (raw 64-byte detached signature)

Do not edit the manifest, signature, or installer after finalization. The
finalizer validates the saved bundle and private/public key match. The client
verifies the manifest signature using its embedded key, compares the installer
name, version, size and SHA-256 against official asset metadata, verifies the
download bytes, and repeats the checks before installation. The installer is
not Authenticode-signed by this workflow.

### Authenticode-signed releases (optional alternative)

Set UPDATE_SIGNER_SHA256 in metadata.py to the lowercase 64-hex SHA-256 of
the independently verified signing certificate's DER bytes before building
the trusted client. Leave UPDATE_RELEASE_PUBLIC_KEY empty. The updater verifies
Windows Authenticode trust, the pinned certificate, and signed file version.
A certificate replacement requires a separately trusted client update.

Both methods use explicit installation and normal application shutdown before
opening the installer via the Windows shell. There is no silent installation
or elevation bypass.

Staging uses unique directories under the current user's Xenon data
directory / updates. Failed/incomplete downloads are removed. Completed
installers remain available for troubleshooting and may be removed after
closing Xenon and the installer. There is no automatic fallback/rollback of
a partially failed Windows installation.

Test with a separate authenticated release and clean Windows account before enabling
production update delivery. Verify a rejected signature, cancelled update,
successful version upgrade, normal privileges after relaunch, and preservation
of settings, library, torrent state, and managed dependencies.

## Finalize an unsigned manual release (historical 0.1.0 workflow)

For manual-only distribution, leave both `UPDATE_SIGNER_SHA256 = ""` and
`UPDATE_RELEASE_PUBLIC_KEY = ""` in
`xenon/metadata.py`. Build and test the installer normally. Run:

```powershell
python packaging/windows/build_windows.py finalize-manual-release
```

Use the same `--output` as the bundle and installer stages. The finalizer
rechecks the bundle and hashes the nonempty installer, then writes
`release-manifest.json`. It explicitly records manual distribution and that
publisher signing was not verified. The signed finalizer still refuses a
missing certificate pin. The manual finalizer refuses either configured pin.
Neither command modifies the installer. A checksum detects differences in
bytes; it is not a replacement for publisher authentication.

From the repository root, for the default v0.1.0 output (adjust for a custom
output directory):

```powershell
$out = "dist/windows/0.1.0"
$release = Get-Content "$out/release-manifest.json" -Raw | ConvertFrom-Json
$installer = Join-Path "$out/installer" $release.asset.name
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $installer).Hash.ToLowerInvariant()
if ($hash -ne $release.asset.sha256 -or (Get-Item -LiteralPath $installer).Length -ne $release.asset.size) {
    throw "Installer differs from release manifest."
}
```

The manifest contains the SHA-256 checksum to publish alongside the installer.
Complete the [release checklist](RELEASE_CHECKLIST.md), including
[third-party review](THIRD_PARTY_REVIEW.md) and corresponding source availability.
Use [the v0.1.0 release notes](../../docs/versions/0.1/release-notes-0.1.0.md) as a starting point for
the GitHub release description, and [the public README draft](../../docs/versions/0.1/public-readme-0.1.0.md)
if the top-level README needs updating. Tag the exact source used to build the
installer. Publish a **normal release** tagged `v0.1.0` (not GitHub's
"pre-release" flag), if it should be discoverable by the current stable-channel
checker. Clearly describe the software as alpha in the release title and notes.

Create a draft first and attach the installer, manifest, and reviewed license
notices/source materials as applicable. Verify the downloaded draft asset
against its local size and checksum, then publish. Users download the official
installer manually; no in-app installer execution is enabled. Never republish
a different installer under an already released version. A later trusted
updater requires recipients to manually install a client with a trusted
publisher identity configured.

## Finalize an Authenticode-signed release (alternative workflow)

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
validation and distribution review. Manual-only releases without independent authentication are never
automatically executable updates; this restriction is intentional.
