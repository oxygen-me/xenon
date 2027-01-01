# Xenon 1.2.0 — basic media editor design

Status: standalone Qt Multimedia probe full pass reported by maintainer;
trim domain, validation, transactional export and first playback/timeline
workspace implemented. Single-source clip timeline, selection, split, placement,
deletion, mapped scrubbing, continuous composed playback and arranged export
backend implemented. Maintainer verified composed playback on Windows.
Export UI, transform review and handoffs pending. Final integrated Windows
bundle acceptance is still required. See the [scope](scope.md).

## Product boundary

The editor is a quick, non-destructive, single-file tool for local audio
and video, not a project-based nonlinear editing application. The user
opens a file, previews it, sets a range or splits it into independently
movable clips, optionally applies approved simple transforms, chooses an
output, and exports. Source files are never modified or deleted. The
timeline contains one track referencing one source file, not multiple
independent sources/tracks. No effects suite, transitions, recording,
or mandatory project format.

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

### First workspace implementation

The Edit entry sits immediately below Convert, using a scissors icon.
The first pass contains an open/close source header, expandable preview,
play/pause and seek-to-start controls, preview volume and audio track
selection, a theme-aware timeline ruler and independently draggable
in/out handles, exact HH:MM:SS.mmm fields, set-in/out-from-playhead
buttons and range reset. It has no dormant export or transform buttons:
those are added when their workflows are connected.

Source loading uses the existing asynchronous MediaProbeService; bind
the returned media to a captured local source identity and reject stale
or invalid results. Replacing/closing a source cancels pending inspection,
releases the old Qt Multimedia player/outputs and resets the timeline.
Playback pauses on navigation away; shutdown retires the player before
waiting on background tasks. No playback backend is created on shell
startup. Preview uses the validated FFprobe timeline and requires
successful inspection; a decoder/preview failure does not invalidate a
successfully inspected range. Preview-only audio track/volume changes
do not modify exported stream selection or audio levels. The preview volume
slider retains keyboard/accessibility behavior while painting its own
light/dark rail and thumb to avoid native subcontrol rendering artifacts.

Use keyboard seeking (left/right 100 ms, Shift 1 second, Home/End) and
the editable boundary fields. The range stays independent of the
playhead. Ruler clicks seek even at overlapping boundary positions;
dragging in/out handles pauses playback and snaps the handle to the exact
playhead time within eight logical pixels, without moving the playhead.
Hold Shift to bypass snapping. A snap cannot collapse the selected range. At minimum workspace
size the preview can shrink to keep the timeline controls visible;
scrolling remains the fallback for long/error messages and scaling.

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

## Single-track cutting and placement (approved)

Cutting means splitting a clip at the timeline playhead, not simply removing
an in/out interval. It creates two pieces that keep their original source
times and can be selected, moved or removed independently. Split a target
clip first when insertion at an exact interior location is desired. Keep
the existing single-source audio/video stream mapping; video and its
retained audio tracks move together. No changes to the original media.

Two separate drag modes:

- **Insert** (default): pick a destination clip boundary and reorder
  the selected clip, shifting other clips to make space. The result stays
  contiguous and the duration is unchanged for a move.
- **Free placement:** set a clip's absolute timeline start independently,
  leaving other clips stationary. Allow gaps and extending the duration
  beyond the original source; forbid overlap rather than overwriting or
  transitioning existing clips. To switch a track with gaps back to Insert,
  explicitly ask whether to close the gaps; cancellation keeps Free mode.

Removal uses ripple deletion in Insert and leaves the other clips at their
positions in Free mode. Timeline duration is the end of the last remaining
clip; an empty track cannot export. Provide an explicit reset/restore path
and predictable selection, timecode entry and keyboard access. Continue
to snap trim edges to the playhead (Shift bypass); Free placement snaps either clip edge to the playhead or nearby clip
edges within eight logical pixels (Shift bypasses snapping).

The first model is implemented in `editing/domain/timeline.py`.
A `ClipTrack` is an immutable, validated list of `TimelineClip` objects
with stable identities, half-open source ranges and absolute timeline
start times. Cutting, reordering, free movement and deletion return new
tracks; reject overlapping, empty or out-of-bounds clip ranges and
overflowing positions. The track can map timeline positions to source
positions for Qt Multimedia, and can resolve source positions back to
timeline positions using the active clip identity. Gaps have no source
position.

The clip workspace uses compact icon-only Lucide controls (split, delete,
reset, Insert and Free placement) with hover tooltips and accessible names. The flat toolbar uses 14 px glyphs,
24 px hit targets, tint-only interaction states, a persistent accent on the
selected placement mode, and a vertical divider between actions and modes.
Keyboard focus remains visible.
The normal in/out controls remain available until the first split or explicit
Free placement; the retained range becomes the initial clip at output time
zero. Ruler clicks seek the arranged timeline; clicking a clip selects it,
and dragging moves it. Insert shows a destination marker; Free shows a
placement outline, rejects overlaps, and allows exact start-time entry.
The selected clip can also be chosen with the keyboard-accessible selector;
Insert has earlier/later icon buttons. The timeline supports S to split at
the playhead, Delete to remove the selected clip, and arrow/Home/End seeking.
Reset explicitly restores the original full-source trim workspace.

Mapped scrubbing and continuous sequence preview are available. The transport
uses the active clip's source clock to advance the output playhead; seek
across a discontinuous source interval and keep playing without a seek
across source-contiguous splits. Gaps pause the native player, show the
black preview surface and advance the timeline with a monotonic clock.
Playback stops at the output end; Play from there restarts the arrangement.
Scrubbing, editing, navigation away and source replacement pause playback.
A delayed seek, unexpected clock, early EOF or decoder failure is bounded
and reported rather than silently playing unrelated source media. Native
decoder seeks and position granularity can make preview cuts approximate;
the arranged export backend uses a separate immutable sequence request.
The trim export range is unavailable once the clip workspace is active;
the export action uses the complete clip arrangement instead.

Next implementation gates:

1. Implemented: selection, split-at-playhead, deletion, clip dragging,
   mode choice, exact placement, and mapped scrubbing. Windows acceptance
   remains required.
2. Implemented: composed timeline preview, including discontinuous seeks,
   source-contiguous playback, black/silent gaps, pause/resume and output
   end/restart. Verify with real audio/video on Windows, including reordered
   ranges, very short clips, repeated seeks, output duration beyond source
   duration and performance on slow drives. Qt preview remains
   nonauthoritative for export timing.
3. Implemented: immutable sequence export requests and sequential composition,
   precise encoding, explicit black/silent gaps, ordered stream preservation,
   shared progress/cancellation and checked publication. Decoded synthetic
   Linux fixtures verified reordered CFR/VFR video, nonzero source timestamps,
   distinct audio tracks, leading/internal gaps and lossless PCM sample
   counts. Native Windows execution and integrated export UI acceptance
   remain required; no additional copy mode for arranged timelines.

## Operation matrix for review

| Operation | Initial proposal | Export implications |
| --- | --- | --- |
| Trim local audio/video using in/out times | Required | Stream copy where compatible and clearly labeled as approximate if boundaries are not valid cut points. |
| Precise trimming | Required | Decode/re-encode as needed; verify output against the source timeline. |
| Rotate by quarter turns and flip video | High priority, confirm before backend work | Pixel transformations generally require re-encoding; honor existing rotation metadata and don't double-rotate. |
| Crop video | High priority, confirm before backend work | Validate source/display mapping, bounds, aspect/sample aspect ratio and encoder alignment; re-encode. |
| Mute/remove audio | High priority, confirm exact semantics | Remove selected audio stream(s), rather than silently re-encoding video; clearly label the action if removal is intended. |
| Split at playhead and independently move/delete same-source clips | Required (approved) | Compose all retained clips in timeline order; preserve deliberate gaps. |
| Split into multiple output files or concatenate separate source files | Deferred | Requires different output/transaction and multi-source UX contracts. |

Still-image editing, waveform editing, metadata replacement, subtitles,
normalization, compression targets and arbitrary stream manipulation
remain outside the editor's first scope. Confirm whether the proposed
transforms can be combined and define their deterministic ordering,
including crop coordinates, orientation metadata, flip and rotation.
No advanced format-specific codec controls in the editor.

## Model and validation

The foundation uses a feature-owned `xenon/features/editing/` package following existing
domain/validation/execution/presentation boundaries. Domain, validation and
trim execution and initial presentation are implemented. Export service
composition in application bootstrap is pending. The editing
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
  before planning export; the worker rechecks before publishing.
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
  uses explicit stream maps. Still-image-only and empty inputs are
  outside scope. All exports omit chapters rather than retaining stale
  chapter timestamps. Global tags are copied where supported; preservation
  of all metadata is not guaranteed. Surface chapter omission in the UI.
- The request defaults to precise mode. Stream copy is labeled approximate;
  incompatible source codecs cannot silently trigger re-encoding.
- The first export plan uses a finite, deliberately simple set of profiles,
  not advanced encoder options. The exact listed encoder and muxer must
  be present; no silent fallback to a different encoder. Multiple audio
  tracks require a profile that deliberately retains them.
- Destination validation checks absolute ordinary paths, rejects direct
  download/editor staging and linked ancestors, rejects the input by identity
  (including hard links), and requires explicit replacement intent for
  other existing files. This validation does not create or modify files.
  The output transaction revalidates and commits only verified output,
  refusing changed destinations.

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

### Implemented export execution

- Re-inspect the exact source with the selected FFprobe executable and
  compare the resulting timeline/stream plan to the inspected source before
  execution. Resolve capabilities using the same FFmpeg installation.
- Seek relative to the container start with accurate seeking for precise
  mode; encode to the agreed profile and retain variable frame timing
  rather than forcing constant frame rate. Copy mode seeks to available
  packet/keyframe boundaries and reports the measured exported duration.
  H.264 uses CRF 20/medium and VP9 CRF 30 without a fixed bitrate; audio
  uses the selected encoder's defaults. Precise exports use FFmpeg's
  default autorotation; copy retains metadata as supported by its muxer.
- FFmpeg runs through the existing managed process runner with explicit
  stream maps, no interactive input, no overwrite, local-file protocol
  restriction and failure on empty output/streams. Progress is estimated
  from the selected range and capped at 95% until verification and commit.
- Stage in a unique sibling `.xenon-edit-*` directory excluded from library
  discovery and shared media handoffs. Validate the source, parent, staged
  file and destination before commit. Replace an existing output only
  when replacement was requested and its worker-start identity remains
  unchanged. Publish new outputs using no-replace semantics. Cancellation
  or failure cleans owned staging without recursively deleting unknown
  files. These filesystem identity checks detect ordinary changes; they
  cannot eliminate every malicious concurrent filesystem race.
- FFprobe checks container family, ordered retained track types/codecs and
  positive duration. Precise duration tolerance is 250 ms or two nominal
  frame intervals, capped at 1 s; copy may be longer than the selected
  range but not substantially longer than the source. These are aggregate
  sanity checks, not exhaustive decoding or a guarantee of exact frame or
  sample boundaries for arbitrary media. A source whose actual playable
  coverage does not match the requested range may fail verification.
- Synthetic integration tests exercise explicit multi-audio mapping,
  actual decoded frame identity across CFR/VFR and nonzero presentation
  timestamps, a calibration-tone onset within 100 ms, and copy pre-roll.
  They use native managed processes on Windows when FFmpeg is on PATH;
  elsewhere the test substitutes subprocess and Windows path syntax only.
  Integrated Windows and packaged acceptance remain required.

### Implemented arranged export execution

- `SequenceEditRequest` captures the immutable `ClipTrack` with source,
  destination and confirmation settings. Reject empty tracks, mismatched
  source durations, and stream copy in an arranged request. Results retain
  the actual requested track rather than misreporting a single trim.
- Adjacent source-contiguous clips coalesce without changing the request.
  An arrangement equivalent to a single trim takes the existing precise
  trim path. Otherwise, render one interval at a time into an owned local
  NUT file (FFV1 video, uncompressed signed 32-bit PCM for each audio track).
  Check the required muxer, demuxers and codecs before rendering. This
  avoids opening every source decoder at once or building a command whose
  length grows with the number of clips; intermediates can require
  substantial temporary disk space in the destination directory.
- For explicit gaps, use a verified real interval as the geometry and audio
  format template. A black VFR frame holds until the next clip; every audio
  stream receives silence for the full interval. Leading and internal gaps
  are retained, including for audio-only/video-only sources. Render real
  intervals before gaps, then assemble in timeline order.
- The private safe concat manifest uses only generated basenames and exact
  millisecond interval durations. Preserve stream order and reject
  inconsistent intermediate stream geometry/parameters. Encode once into
  the selected final profile, preserve variable timestamps at millisecond
  resolution and verify the final container/streams/duration before commit.
  Audio is padded/trimmed to the requested interval lengths with timestamp
  correction. Video cut accuracy remains bounded by real frame spacing;
  intervals with no decodable video frame or incompatible media may fail.
  The final encoding is not necessarily lossless.
- Reuse the existing output transaction. Check intermediate identities
  before/after inspection and concatenation, cancellation between phases
  and through the managed runner, and source/destination identity before
  publication. Clean only known staged files; maintain monotonically
  increasing estimated progress (render 0–50%, encode 50–95%, final
  verification/publication). If a stage fails, preserve existing output
  and source bytes. Check low-disk behavior during Windows acceptance.

Pixel transforms and audio removal remain pending explicit review.

### Implemented export configuration and lifecycle

The editor header's Export button opens a compact themed modal with mode,
format and destination. Precise is the default; stream copy is available
only for compatible trim requests and explicitly labeled approximate.
Clip arrangements always export precisely. The format list is constrained
by cached FFmpeg capabilities and the retained streams, including
multi-audio compatibility and the intermediate formats for composition.
Defaults use a distinct sibling filename with an `-edited` suffix.
Unsupported streams require acknowledgement, chapters are omitted, and
replacing a file requires explicit consent. The confirmed destination's
identity is rechecked in the worker before staging and publication.

Submitting the immutable request pauses preview and locks source/clip
mutations while its background task runs. The editor displays the task's
phase, determinate or indeterminate progress, and cancellation. On success,
the measured duration and output filename appear with actions to open,
reveal or inspect the committed file. Failed/cancelled tasks retain the
current edit and allow a retry; the output is never published on failure.
Native Windows and packaged acceptance remain required.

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
4. Compose the Edit workspace, loading/preview and scrub/range controls.
   Implement the approved single-track clip interactions, composed preview
   and sequence export, then connect export and the agreed simple transforms.
5. Register cross-feature actions and exercise the full acquisition-to-edit
   workflow. Inspect UI in Light/Dark, native Windows playback and packaged
   export. Complete the [release acceptance](release-checklist.md).
