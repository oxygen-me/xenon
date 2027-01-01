# Xenon 1.2.0

Xenon 1.2.0 introduces direct file downloads, a basic media editor, and
expanded actions for moving local files between workspaces.

## Direct file downloads

- Downloads now has separate Media download and Direct file modes.
- Download files from direct HTTP(S) URLs without requiring yt-dlp or FFmpeg.
- View transfer progress, received bytes, speed and estimated time remaining
  when measurable.
- Cancel transfers and resume recoverable partials when the server confirms
  that the resource is unchanged. Incomplete files are not published as
  completed downloads.
- Existing media downloads avoid redundant FFmpeg capability queries and
  FFprobe inspection of unprocessed output.

## Edit workspace

- Preview local audio and video, scrub the timeline, set precise in/out
  times, and control preview volume and audio track.
- Split clips at the playhead, remove sections, reorder with Insert mode,
  or place clips independently with Free placement. Intentional gaps are
  preserved in composed playback and export.
- Export a new file without modifying the source. Precise export re-encodes;
  compatible stream-copy trim is available with approximate cut boundaries.
- Choose compatible formats and a destination, confirm replacement when
  necessary, monitor export progress, and cancel or retry.

The editor is intentionally lightweight: one source and one timeline track.
Rotation, flipping, cropping, audio muting/removal and multi-source projects
are not part of 1.2.0.

## Cross-feature actions

Send compatible local files directly from Library, Inspect, Downloads and
Convert to Edit. Completed editing exports can be opened, revealed in
Explorer, inspected or sent to Convert. Handoffs protect an existing edit
or conversion configuration and do not automatically start an export or
conversion.

## Upgrading

The Windows x64 installer is `xenon-1.2.0-win-x64-setup.exe`. Existing 1.1.2
installations can use the authenticated application updater. The canonical
installation and profile locations, managed shortcuts, stable application
identity and release authentication are unchanged. The permanent legacy
migration system remains available for supported older installations and
profiles; see the [legacy compatibility policy](../../reference/legacy-compatibility.md).

The application runs without administrator privileges; the machine-wide
installer requests elevation. The installer is authenticated by the signed
release manifest and does not carry a Windows Authenticode publisher signature.
