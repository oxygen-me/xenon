# Xenon 1.2.0 — basic media editor design

Status: standalone Qt Multimedia probe full pass reported by maintainer;
trim domain and validation implemented. Transform/UI review and actual export
execution pending. Final integrated Windows bundle acceptance is still required. See the [scope](scope.md).

## Product boundary

The editor is a quick, non-destructive, single-file tool for local audio
and video, not a project-based nonlinear editing application. The user
opens a file, previews it, sets a range, optionally applies approved simple
transforms, chooses an output, and exports. Source files are never modified
or deleted. No multitrack or multi-clip timeline, effects suite, transitions,
recording, or mandatory project format.

Edit owns content changes and visual/range interaction; Convert owns
advanced stream/container/encoding decisions. Both reuse FFprobe, FFmpeg,
the shared task system and validated output transactions. Minimal editor
export settings are necessary, but a second full encoder-options UI is not.

## Preview feasibility gate

The maintainer reported a full pass of the separate [preview probe](preview-probe.md).
Proceed with Qt Multimedia for preview; do not add another player dependency.
The actual integrated Xenon bundle, clean-client tests and third-party
distribution review remain release gates.

Evaluate Qt Multimedia available through the existing PySide6 distribution
on the target Windows environment and in the actual PyInstaller bundle
before committing to a playback implementation. Verify:

- Typical supported local video and audio play, pause and seek. Check
  representative MP4, MKV, WebM, common audio, variable frame rate, rotation
  metadata and files with multiple streams. Do not assume container support
  implies codec/decoder support.
- Timeline duration, seek behavior and reported position are sufficient for
  interactive editing, with clear unsupported or unavailable states.
  Native preview position is not authoritative proof of final export accuracy.
- Audio output, frame display, loading/failure/cancellation, repeated source
  changes, file-handle release and editor shutdown work without blocking
  the GUI or leaking workers/resources.
- The required Qt Multimedia modules, plugins and native dependencies can
  be bundled, distributed with the appropriate notices/source materials and
  exercised on a clean Windows client. Review actual wheels and binaries.

FFprobe/FFmpeg remain the authoritative inspection and export tools. A
preview failure must not imply the export format is unsupported or trigger
an unapproved download of tools. If Qt Multimedia cannot provide a viable
preview for the agreed media matrix, discuss the fallback (for example a
bounded local FFmpeg proxy for unsupported media) and associated dependency,
disk and maintenance costs before adding it. Do not substitute a new engine
or drop interactive preview without review.

## Proposed workspace

Prefer a lightweight audio/video editor arrangement rather than another
stack of conversion forms. Keep these layout priorities in the draft:

```text
  Edit                       Open file      Export
  ┌───────────────────────────────┬──────────────┐
  │                               │ Edit tools   │
  │        Video / audio preview  │ (compact)    │
  │                               │              │
  └───────────────────────────────┴──────────────┘
        Play / pause          Position / duration
  ────────[═══════│════════════]───────────────
        In          Playhead  Out
        In / Out time fields     Range duration
```

The highlighted range and playhead are independent. Audio-only sources
use an audio playback state on the same timeline; do not require an
artificial video frame. The tool area can move below the preview at
narrow sizes. This is a layout concept, not a rendered UI or a request
to change existing shell geometry.


Use the existing shell, themed components, focus behavior and sidebar
navigation. Add one dedicated Edit entry (placement and Lucide icon to
review). The editor should visually prioritize the preview and the single
source timeline rather than large forms:

- Source selection/open action and concise file/duration information.
  Support [cross-feature handoff](integration-design.md) without opening
  a duplicate source-selection dialog.
- Preview surface with play/pause, current position and duration, a scrubber
  and a simple in/out range. For audio-only inputs use an appropriate
  audio state rather than an empty video error; a generated waveform
  is optional and not needed for the core range interaction.
- Editable time fields or equivalent precise controls for start/end and
  range duration; provide clear reset and validation behavior.
- Compact, relevant controls for the approved video/audio transforms.
  Disable or hide operations that do not apply to the selected streams.
- Export action and destination controls, with output name suggestion
  and explicit copy-versus-re-encode feedback.

No need to imitate a particular proprietary editor. Work within Xenon's
existing theme and layout; review a draft before implementing the detailed
interaction or obtaining new icons. Keep the UI usable at minimum window
size, common display scaling and keyboard-only navigation.

## Operation matrix for review

| Operation | Initial proposal | Export implications |
| --- | --- | --- |
| Trim local audio/video using in/out times | Required | Stream copy where compatible and clearly labeled as approximate if boundaries are not valid cut points. |
| Precise trimming | Required | Decode/re-encode as needed; verify output against the source timeline. |
| Rotate by quarter turns and flip video | High priority, confirm before backend work | Pixel transformations generally require re-encoding; honor existing rotation metadata and don't double-rotate. |
| Crop video | High priority, confirm before backend work | Validate source/display mapping, bounds, aspect/sample aspect ratio and encoder alignment; re-encode. |
| Mute/remove audio | High priority, confirm exact semantics | Remove selected audio stream(s), rather than silently re-encoding video; clearly label the action if removal is intended. |
| Split into multiple outputs or concatenate clips | Deferred | Requires different output/transaction and multi-source UX contracts. |

Still-image editing, waveform editing, metadata replacement, subtitles,
normalization, compression targets and arbitrary stream manipulation
remain outside the editor's first scope. Confirm whether the proposed
transforms can be combined and define their deterministic ordering,
including crop coordinates, orientation metadata, flip and rotation.
No advanced format-specific codec controls in the editor.

## Model and validation

The foundation uses a feature-owned `xenon/features/editing/` package following existing
domain/validation/execution/presentation boundaries. Only domain and
validation are implemented in the current trim batch. Composition occurs in application bootstrap. The editing
domain owns a source identity, trim range, approved transform parameters,
export mode and absolute destination; it does not own Qt playback state,
ffmpeg processes or arbitrary command arguments. A successful result
describes the committed output and enables the existing task/handoff flow.

On source load, obtain an inspection result through the shared
`MediaProbeService`. Verify selected input is safe, present and really
contains supported local audio/video streams. Validate again before export;
if a source disappears or changes while editing, fail or reload instead of
applying old offsets to new bytes. Unknown/non-finite durations cannot
silently produce an unbounded trim.

Use an explicitly selected source timeline and consistent time units.
Validate nonnegative in/out, end greater than start, bounds within the
known duration, and finite numeric transform inputs. Keep range and
playhead distinct. Scrubbing cannot start an export. State changes from old
preview/probe requests must not overwrite a newer source.

### Implemented trim foundation

- Source identity is an immutable local path/file identity, length and
  timestamps captured before probing. Check it after inspection and again
  before planning export; the future worker must recheck before publishing.
  This detects ordinary replacement/change, not all possible same-metadata
  changes or malicious concurrent writes. Source bytes are not hashed.
- The source timeline uses integer milliseconds, relative to the media
  start; the inspected FFprobe container start time is retained separately.
  Duration is rounded **down** to full milliseconds. The interval is
  half-open: `0 <= in < out <= duration`. No fallback to unbounded trim
  or inferred preview duration. Test precise nonzero-start and VFR
  boundaries against real PTS in the execution batch.
- Retain one real video stream (if present) and all audio streams. Reject
  multiple real video streams instead of silently picking one. Attached
  artwork, subtitles, data and attachments are identified by stream index
  and cannot be omitted without explicit acknowledgement. The exporter
  must use explicit stream maps. Still-image-only and empty inputs are
  outside scope. Chapter and other metadata handling must be specified
  before execution; these are not presumed to be preserved.
- The request defaults to precise mode. Stream copy is labeled approximate;
  incompatible source codecs cannot silently trigger re-encoding.
- The first export plan uses a finite, deliberately simple set of profiles,
  not advanced encoder options. The exact listed encoder and muxer must
  be present; no silent fallback to a different encoder. Multiple audio
  tracks require a profile that deliberately retains them.
- Destination validation checks absolute ordinary paths, rejects direct
  download staging and linked ancestors, rejects the input by identity
  (including hard links), and requires explicit replacement intent for
  other existing files. This validation does not create or modify files.
  The eventual output transaction must revalidate and commit only verified
  output without following a changed destination.

| Format | Precise video | Precise audio | Multiple audio |
| --- | --- | --- | --- |
| MP4, MKV | H.264 (libx264) | AAC | Yes |
| WebM | VP9 (libvpx-vp9) | Opus | Yes |
| MKA | — | FLAC | Yes |
| M4A | — | AAC | No |
| MP3 | — | MP3 | No |
| WAV | — | PCM 16-bit | No |
| FLAC | — | FLAC | No |
| Opus | — | Opus | No |

Precise refers to the intended timing behavior, not lossless re-encoding.
A future UI can default to MP4 for video, FLAC for single-track audio
and MKA for multiple audio tracks, and offer copy only when the chosen
profile is compatible. These profile choices are implementation defaults,
not a claim of output quality or native encoder availability.

Command construction, timing tolerances, output verification/transactions
and export tasks are separate work. The initial model does not contain
pixel transforms or audio removal; those require explicit review before
their backend is implemented. The local synthetic fixture set resolved
both precise and stream-copy plans using real FFprobe metadata and local
FFmpeg encoder/muxer listings (with Windows path syntax substituted on
Linux). No actual media edit was executed in this batch.

### Stream copy versus precise export

- Stream-copy trimming is only offered when the selected streams and
  container support the operation. Keyframe/GOP boundaries and stream
  timestamp behavior can make the resulting start/end approximate. Show
  the limitation and allow the user to choose precise export instead.
  Never call it frame-accurate or silently fall back to transcoding.
- Precise trimming re-encodes streams as necessary. Define accuracy using
  actual presentation timestamps/decoded frame boundaries (including
  variable frame-rate material), and preserve audio/video sync. Test
  known synthetic timing fixtures and declare tolerances; don't promise
  sample-perfect boundaries in all formats.
- Crop, rotate/flip and other pixel changes require a supported encode
  path. Use existing capability discovery and compatible encoder/container
  rules. Make the requested mode and resulting processing explicit.
- Account for multiple audio/video streams, subtitle streams, attachments,
  rotation and metadata; do not silently drop tracks. Prefer retaining
  compatible streams or provide an explicit warning and choice/rejection
  for unsupported combinations. Define the supported track selection
  policy before implementing the exporter.
- Validate output destinations with the same non-destructive guarantees
  as Convert. Suggest a distinct filename (e.g. an edited suffix); never
  overwrite the input or publish partial/corrupt exports. Resolve
  symlink/junction/alias hazards before writing. Explicit confirmation is required for replacing
  other existing outputs.

Build FFmpeg arguments from typed validated requests, not concatenated
user-supplied command strings. Reuse the existing native process runner,
capability discovery, media validation, encoder/container selection and
output transaction patterns. If conversion helpers need to be shared,
move only the common behavior into appropriate shared or infrastructure
boundaries instead of importing another feature's presentation or creating
a second FFmpeg orchestration stack.

## Export lifecycle

Export is a normal shared task. Load/probe and preview are asynchronous;
opening a source or dragging the timeline must not block the GUI. During
export display meaningful phase/progress and cancellation, handle FFmpeg
failures and clean up staged output, and leave the source available for
another attempt. Commit the verified output only after success; show
result actions using the common handoff contract. Editor state replacement,
navigation and shutdown need predictable resource release and task
ownership.

Dependency availability follows existing settings and managed-tool
install/restart behavior. Preview may be available without FFmpeg; export
requires the actual supported FFmpeg/FFprobe capabilities. Avoid silently
installing optional tools.

## Implementation sequence

1. Complete the preview feasibility probe and decide the exact operation,
   stream mapping, timing tolerance and export contract. Review a simple
   UI concept and select the minimum required icon(s).
2. Add feature-owned models, validators, stream-copy and precise trim
   command construction, output transaction and task-backed export.
3. Add integration tests using synthetic local audio/video fixtures with
   known timing, keyframes and multiple streams. Test errors and cancel.
4. Compose the Edit workspace, loading/preview and scrub/range controls,
   then connect export and the agreed simple transforms.
5. Register cross-feature actions and exercise the full acquisition-to-edit
   workflow. Inspect UI in Light/Dark, native Windows playback and packaged
   export. Complete the [release acceptance](release-checklist.md).
