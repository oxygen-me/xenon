# Xenon 1.2.0 — scope

Status: proposed development scope; review before implementation. Baseline:
released Xenon 1.1.2 on `main`. Implementation branch: `develop/1.2.0`.
Keep the released deployment identities and permanent migration system.
Set the application version to 1.2.0 before release-candidate builds.

## Goal

Expand Xenon as a unified, local-first media toolbox by making it easier to
acquire files, act on them across existing workspaces, and perform basic
non-destructive edits. This is a minor release, not another rewrite or a
professional nonlinear editor.

The three workstreams share an application and user workflow, but are
independently implementable and testable:

| Workstream | User outcome |
| --- | --- |
| Downloads | Save direct HTTP(S) files without requiring media extraction; improve the existing media download experience. |
| Cross-feature actions | Send an existing or newly produced local file straight to another compatible workspace. |
| Edit | Preview and quickly edit a single local audio or video file, then export a new file. |

See the [downloads design](downloads-design.md),
[cross-feature design](integration-design.md), [editor design](editor-design.md),
and [release acceptance](release-checklist.md). Other ideas remain in the
[product backlog](../../reference/roadmap.md).

## In scope

### Downloads

- Add an explicit direct-file download mode within Downloads. It accepts a
  user-provided HTTP(S) file URL, a destination and a filename. It downloads
  the resource itself, not a video-page representation extracted by yt-dlp.
- Retain existing yt-dlp-based media discovery, format selection and authorized
  media downloads. Direct files do not require yt-dlp, FFmpeg or FFprobe.
- Stream responses to disk with byte counts, known-size percentage or
  indeterminate progress, transfer rate and time remaining when measurable.
- Support cancellation, bounded I/O timeouts, useful failures, safe destination
  collision handling and retry/resume where a server can validate the partial
  resource. Do not publish incomplete files as successful outputs.
- Improve existing download progress, feedback and responsiveness. Profile
  redundant extraction, copying, polling and processing before changing the
  download engine's behavior. Define any further media-download optimizations
  before adding them to this release.

### Integration

- Preserve the existing Library-to-Inspect and Library-to-Convert actions.
- Add compatible handoffs to Edit from Library, Inspect and successful local
  download/conversion results, and to Inspect/Convert from new editor results.
  Successful direct-file downloads participate when the file is supported.
- Centralize the local-file handoff contract without coupling feature
  presentations or execution engines. A handoff opens the destination's
  input configuration, not an implicitly submitted operation.
- Revalidate local files at the destination; do not offer operations for
  ineligible, missing, failed or incomplete files. Preserve queued tasks
  and ask before replacing unsaved input configuration.

### Basic editor

- Introduce a dedicated Edit workspace with single-source local video/audio
  selection, responsive preview/playback, scrubbing and an in/out range.
- Support splitting a single source into independently movable clips on one
  timeline track. Insert/reorder is the default drag mode; free placement
  permits gaps without overlap. Both modes are explicitly approved.
  Export the composed track as one new file in timeline order.
- Export a new file; the original is never modified. Use FFmpeg for export
  and FFprobe for technical source information.
- Offer stream-copy trimming when compatible, with explicit keyframe and
  stream/container limitations, and a precise re-encoded trim mode. Avoid
  misleading claims of losslessness or frame accuracy outside supported cases.
- Proposed simple transforms for the first editor: video rotation/flipping,
  crop and audio muting. Finalize the operation matrix and preview/export
  mapping before the editor batch. Trim is the core acceptance requirement;
  these high-priority transforms must be explicitly confirmed or deferred
  rather than silently broadening the release.
- Provide a straightforward export configuration with predictable output
  naming, appropriate encoder/container selection, validation, progress and
  cancellation. Reuse existing conversion and capability infrastructure.

## Boundary between Edit and Convert

Edit changes **what is in the media**, such as its time range, orientation,
visible area or audible content. Convert changes **how it is represented**,
such as its encoding, container, stream configuration or bitrate.

The editor owns interactive input, range and simple transform controls.
Convert retains advanced encoding/stream configuration. The editor may expose
the minimal export settings its operations require, but does not duplicate
the Convert workspace. Shared FFmpeg, media probing, output safety and task
logic can be factored without introducing circular feature dependencies.

## Explicitly deferred

- Multitrack or multi-source timelines, transitions, effects, keyframes,
  project editing, compositing and professional nonlinear workflows.
- Multi-source concatenation, multi-output splitting, still-image editing, compression
  target-size workflows, advanced audio tools and subtitle editing.
- General batch processing, reusable conversion presets, persistent task
  history, watched folders, tagging and duplicate detection.
- Segmented/multi-connection HTTP acceleration, download scheduling,
  arbitrary custom headers/authentication/cookie management, scraping or
  circumvention of access restrictions.
- Playlist selection, complex output templates and general download history
  unless explicitly moved into the scope after evaluating the download batch.
- New package managers or dependencies solely for redundant functionality.
  No broad shell redesign, repo rename, installer identity change or
  destructive profile migration.

## Dependency and compatibility rules

Prefer the standard library and the existing verified networking layer for
direct downloads; evaluate Qt Multimedia already distributed with PySide6
for editor preview in a real Windows bundle. Do not add requests, aria2,
a second media inspection engine or a new player dependency by default.
Follow the [dependency policy](../../reference/dependencies.md#dependency-policy).

Keep the existing AppId, authenticated-update trust configuration, canonical
paths, and [permanent legacy compatibility](../../reference/legacy-compatibility.md).
Use feature-owned models/services and shared task and infrastructure
boundaries. New settings or partial download metadata must have safe defaults
and must not overwrite existing user state.

## Delivery sequence

1. Agree on direct download mode, transfer and partial-file contracts.
2. Implement direct transfer backend, tests, task integration and Downloads
   UI; refine existing media download behavior against measured problems.
3. Generalize the existing cross-feature handoff infrastructure and add
   compatible actions. Add Edit-specific registrations with the editor.
4. Prototype the preview backend in the installed Windows environment;
   confirm editor operation matrix, timestamp/stream policy and export UI.
5. Implement editor domain, validation and FFmpeg export backend with
   regression fixtures independent of Qt playback.
6. Build the Edit workspace, integrate playback/scrubbing and handoffs,
   exercise the approved transforms and finish the UI.
7. Run full regression, native Windows device/bundle/installer and
   authenticated-upgrade checks. Freeze scope and prepare the release.

A completed download batch does not require the Edit workspace to exist.
Do not publish a partly integrated 1.2.0 as the final release.

## Decisions to resolve before their implementation batches

- The precise Downloads mode selector and how resume/discard appears in
  the UI; the measured improvements to existing yt-dlp downloads.
- The supported editor format/stream matrix, exact simple transforms,
  crop coordinate rules, default export choices and preview feasibility.
- The final placement and wording of compatible handoff actions and the
  Edit entry in the sidebar/Home workspace. Avoid redundant controls.

If a proposal would require expanding beyond this scope, discuss it before
coding. See the [release acceptance checklist](release-checklist.md) for
validation gates.
