# Xenon 1.1.2

Xenon 1.1.2 completes the transition from the old development identity
to Xenon and adds automatic checks for new releases on startup.

## What's changed

- Canonical executable, installer, installation directory, application data
  directory and managed shortcut names.
- Permanent migration of supported older machine-wide installations and
  per-user profiles, including users who skip releases. No intermediate
  version is required for the migration itself.
- Existing custom installation locations and managed shortcut preferences
  are preserved.
- A first-launch profile migration prompt with progress feedback and a
  retained recovery copy of the original profile.
- Automatic checks for newer stable releases at startup, with confirmation
  before downloading and installing. Manual checks remain in Settings.
- Shared themed popups with draggable headings and compact, content-aware
  layouts.

## Upgrading

Users on 1.1.1 can use its existing in-app updater. Users who skipped the
1.1.1 repository transition may need to download the installer manually
from [GitHub Releases](https://github.com/oxygen-me/xenon/releases/latest).

The new Windows x64 installer is `xenon-1.1.2-win-x64-setup.exe`.
Close existing Xenon instances before installing. A default-path legacy
installation is relocated to the new canonical directory; custom locations
are retained. On first launch, accept the profile migration to retain your
settings, library, managed tools, and saved transfer state. Your media files
and download destinations are not moved.

The old program directory may remain after an upgrade because the installer
keeps its original uninstall records and owned runtime files for safe
uninstallation. Do not manually delete it. The old user-data directory
is retained separately as a recovery copy. Historical taskbar pins or
manually created shortcuts pointing to the previous executable may need
to be refreshed.

The existing release authentication key and compatible Windows integration
identifiers are unchanged. The installer is authenticated by the signed
release manifest; it does not carry a Windows Authenticode publisher signature.
