# Xenon 2.0 — independent video/audio timelines

Status: source-aware immutable timeline, independent lane planning and
single-source independent export backend, multi-lane editing UI and
timeline-aware native preview implemented. The synchronized renderer and
preview consume equivalent arrangements through a lossless compatibility
bridge. Independent playback uses separate native decoders and remains
an approximate preview, not frame-exact export timing. External audio/video insertion is a stretch goal, not a release
blocker.

## Required proof

The 1.2 editor is a single source, single track with trims, splits,
independent clip placement and composed export. The eventual editor
supports multiple source files, but 2.0's minimum is a source with video
and audio that can be separated into independently editable timelines.
Build a source-aware timeline model now rather than bind every clip's
coordinates to one global source. A beginner-friendly media toolbox,
not a professional NLE.

- Keep one visual video track and a separate audio timeline/lane. Support
  linked selection by default and an explicit detach/unlink workflow.
  Detached audio must be independently selectable, split, trimmed,
  movable and removable/mutable without implicitly changing video.
  Define synchronization, ripple/insert semantics and gap handling
  when linked vs unlinked. Preserve existing clip interactions where
  compatible; avoid unexpected audio drift.
- Retain support for audio-only/video-only sources and existing multiple
  audio streams: explicitly choose/preserve supported streams, define
  lane/mix mapping, and disclose omissions; never silently discard data.
- Rotate, flip and crop video; define orientation and crop coordinate
  rules, keep preview/output consistent. Mute/adjust audio gain as
  basic audio controls, and decide exact fades/mixing/normalization
  scope after checking native capabilities. Use an explicit undo/redo
  model for non-destructive editing if required by the expanded workflow.
- Preview the edited output timeline and export a verified new file with
  the expected synchronized/independently placed streams. Pure compatible
  trims may retain the existing approximate copy option; composed tracks
  or transforms require precise rendering as appropriate. Keep cancellable
  background processing and verified staging/publication.

## Source-aware timeline contract

A source inventory owns immutable local source identity, streams and
duration. Clip references identify source and stream, source in/out
points, output position and per-clip/link/group state; separate timeline
lanes own edit ordering, overlap/gap and mix policies. Playback and
export consume a common validated immutable snapshot. Distinguish
source-relative vs output-relative time and transformations; handle
variable frame rates, timestamps, audio alignment and time bounds.
The first milestone can contain a single source without pretending that
arbitrary source insertion already works.

### Timeline foundation checkpoint

`EditTimeline` owns an immutable source inventory (`TimelineSource`)
and at most one video and one audio `TimelineLane`. A `SourceClip`
has a unique clip ID, source ID, ordered stream indices, half-open
source range, and independent output position. Optional two-member
link groups are separate identities. They bind one video and one
audio clip from the same source with identical source ranges and output
positions. A source imported with existing trim/split/reorder state
converts from the current `ClipTrack` without dropping clips or gaps;
its video and audio clips start linked by default. Audio-only or
video-only sources get one unlinked lane.

The audio lane represents **all retained source audio streams in their
existing order**, not a mix or only the first stream. For this checkpoint,
the lane's clips move and split that stream set together. Per-stream audio
editing/mixing is a separate enhancement; preserving multiple streams
through export remains mandatory. The inventory and references are
source-aware, but the current UI still imports a single source and
the renderer rejects external/multiple source inventories.

Operations produce new validated snapshots instead of mutating an
existing edit. Selecting a linked clip selects its partner; split,
trim, move, reorder and remove then affect both. Unlink changes only
link state (no timestamp/range change); re-link is permitted only for
matching, synchronized detached video/audio clips of the same source.

- Free placement affects just the selection; overlap within a lane is
  rejected, while video and audio are allowed to occupy the same output
  time. Trimming or extending an edge preserves the output position of
  retained source media rather than shifting unrelated clips.
- Gapless insertion/reorder and ripple removal affect the selected
  lane(s). A gapless reorder requires an already gapless lane. Closing
  gaps is explicit and specifies the affected lane(s).
- An operation that would desynchronize any remaining linked pair is
  rejected atomically; unlink the affected pair first. This prevents
  implicit edits to another lane merely because it contains linked
  clips further along the timeline.
- Removing an entire lane intentionally omits its stream type.
  Removing all clips leaves an editable empty timeline that cannot
  be exported. Undo/redo can retain immutable snapshot references;
  no undo/redo UI is part of this checkpoint.

`plan_timeline` returns independent lane interval schedules sharing a
single output clock (the maximum retained clip end). Every active lane
covers the full output duration, with explicit leading, internal and
trailing gaps. Adjacent continuous ranges coalesce only when their source
and stream set match. Empty lanes are omitted rather than generating an
entirely fabricated stream. Audio edits do not create extra video seams.
The renderer materializes video gaps as black and audio gaps as silence;
the execution layer verifies formats, fingerprints, timing and stream
geometry, and bounds output duration to FFmpeg's supported range.

The existing arranged-export path converts its linked `ClipTrack` to the
new snapshot and uses the common planner. It only accepts equivalent
single-source/all-stream arrangements; a detached change cannot be
silently rendered as a normal synchronized trim. The existing optimized
trim/copy path, editor UI, source verification and publication contract
are unchanged.

### Independent export checkpoint

`TimelineEditRequest` binds one inspected source to an immutable timeline
and a destination. The task service uses the same source/destination
reservations and cancellation contract. The exporter revalidates the
complete original source fingerprint and metadata, including unsupported
stream acknowledgement; removing a lane never rewrites that inspection.
Available output formats are resolved against the actual nonempty lane
set. Removing video permits audio-only profiles; removing audio permits
video-only output. Multi-audio formats remain required for multiple
retained audio streams. Timeline requests require precise export.

- Equivalent single-source arrangements retain the optimized legacy
  trim/sequence render path; genuinely independent arrangements render
  each lane separately. One FFmpeg subprocess operates at a time, writing
  checked lossless FFV1/video or PCM/audio NUT intervals to the private stage.
- Each active lane has its own safe relative-name concat manifest, with
  explicit millisecond durations. Gap material uses the lane's verified
  decoded stream template. Video gaps repeat black frames at a sparse
  fixed cadence (10 fps), bounded by the requested gap duration, so a
  final gap remains black until the end of the output instead of leaving
  a truncated video stream. Audio gaps preserve stream count, channel
  layout and sample rate and contain silence.
- One final FFmpeg invocation reads the separate concat inputs, explicitly
  maps the retained video and every retained audio stream in order,
  and encodes them into the selected container. It does not mix the audio
  streams, introduce cross-lane cuts, or use a shortest-stream cutoff.
  Intermediates are checked for geometry/stream parameters and identity;
  all reads and writes remain inside the existing staged publication
  contract. Original source and confirmed pre-existing output survive
  cancellation or failure before publication.
- Final verification checks the container, retained stream count/order,
  expected codecs and aggregate duration, plus individual lane durations
  when the output supplies them. Actual frame/sample timings are tested
  with generated fixtures; metadata checks alone cannot certify that every
  source cut or frame is exact. Very short source intervals with no
  decodable frame/sample may fail safely rather than fabricate content.
- Result identity retains the exact requested timeline. Preview and UI
  will consume the same snapshot; no independent playback or editing
  controls are exposed by this backend checkpoint yet.

### Independent editing UI checkpoint

The existing trim and arranged-clip workflows remain the default. For a
video source containing audio, the Tracks button reveals two aligned
rails without changing the existing trim or clip arrangement. Both
rails use the same time scale, playhead, cursor and placement mode.
The Single track control returns a synchronized arrangement to the
ordinary view (including the original in/out handles for a single
gapless range). A differing schedule cannot be losslessly represented
as one rail: the user must explicitly confirm retaining the active
nonempty lane and replacing the other lane's independent edits before
collapsing. Cancellation preserves the exact snapshot.
Selecting one linked clip highlights its partner; Unlink detaches just
that pair, and Link is available only for matching synchronized clips.
The audio rail represents all retained source audio streams.

- Split at the playhead on the active lane, regardless of the previously
  selected clip. Clicking a rail/clip or using its keyboard controls
  activates that lane; scrubbing the shared ruler keeps the active lane.
  Drag/reorder, delete, or enter an exact output start in free placement.
  Drag snapping considers the other lane's edges as well as the playhead.
  Invalid operations do not mutate the edit.
- Drag either clip edge or use source in/out fields to trim the selected
  clip (and its linked partner when linked). Arranged single-track clips
  also support edge trimming. Handles snap to the playhead and valid
  neighboring edges; Shift bypasses snapping. Dragging previews the
  candidate and commits one validated edit on release, retaining the
  opposite edge and the source/output alignment. Source bounds, minimum
  nonempty ranges and lane overlaps are enforced. If trimming creates
  gaps, switch to free placement to preserve retained media positions. Switching to Insert with gaps
  explicitly requests closing gaps on both lanes; the model can refuse
  a change that would break an existing link.
- Export configuration, capability checks, source/path reservation,
  modal replacement checks and completion validation bind the exact
  immutable multi-lane snapshot. Removing an entire lane changes the
  compatible formats and is disclosed in the export dialog. Empty
  timelines cannot export. Reset restores the original single-track
  state only after consent.
### Edited preview checkpoint

- Simple trims use the synchronized sequence transport against the full
  source ruler. The retained in/out interval is the only playable media;
  before In and from Out onward playback advances through black/silent
  context. This does not add padding to the exported trim. Scrubbing and
  playback use the transport clock rather than delayed raw source events.
- Linked or temporally equivalent arrangements use the single native
  player. At output EOF and in any gap the picture is black and audio
  is muted. The native player never deliberately runs into an excluded
  interval; resume only after seeking to the next retained clip.
- Independent schedules consume the same coalesced lane intervals as the
  export planner. The common output clock divides them at cut/gap
  boundaries from either lane. The video endpoint's audio output is
  muted throughout independent playback; a separate lazily loaded
  audio-only endpoint follows the selected source audio stream. A gap,
  an omitted lane or a completed lane remains paused and blank/muted
  without stopping the other lane. Only a source audio stream selected
  for listening is previewed; export still retains all included streams.
- At a discontinuity, pause both endpoints, seek lane-specific source
  positions and resume only when the required decoders report ready.
  The clock freezes while seeking. Native positions are monitored for
  excessive drift, with one bounded resynchronization attempt before
  stopping safely. Native preview is approximate and may briefly pause
  between intervals; it is not a sample- or frame-accurate realtime
  compositor. Decoder errors do not prevent editing or export.
- Returning to a synchronized view or replacing/closing the source
  retires the separate audio endpoint and restores preview-only
  volume/track selection. In a gap, changing volume cannot unmute
  the endpoint. The terminal screen is black, including audio-only
  content, and native output stops at the end of the timeline.

### Media adjustment backend checkpoint

- Store an immutable adjustment snapshot alongside each trim, sequence or
  independent-timeline export request. The current scope is one retained
  video lane and gain/mute per retained source audio stream, not clip
  effects or keyframes.
- Crop coordinates are even integer pixels in the FFmpeg auto-oriented
  source frame. Crop first, then rotate clockwise in quarter turns,
  then flip in the resulting output axes. Spatial edits require known
  dimensions and orthogonal display orientation. Reject crops outside
  the frame; check the resulting encoded dimensions and orientation
  before publishing.
- Gain is linear amplitude (0–200%, default 100%); mute retains the
  stream with zero amplitude. Gain above 100% can clip. Audio settings
  bind to source stream indices, not the changing output map ordinals.
  Active adjustments require precise export: never silently discard
  them in stream-copy mode.
- Apply adjustments once at the final encode step. Preserve independent
  lane intervals, silence, black frames, timing and the original file.
  The result identifies the exact adjustment snapshot.

### Adjustment controls and preview

- The source row opens a collapsible, independently scrollable panel
  next to the preview. Video and Crop controls describe the single
  retained source video lane. Rotation and flips update immediately;
  crop coordinates use even source pixels and require an explicit
  valid Apply crop. Clear removes only cropping. Unknown geometry
  disables spatial controls without disabling trim/export.
- Audio controls select one retained source stream by its inspected
  ordinal/index. Gain and mute affect that stream in the rendered
  output; the preview track selector and monitor volume remain
  listening-only. A muted stream remains present on export.
- Non-destructive adjustments follow the source across splits, trims
  and track mode changes. When an entire lane is removed, its stored
  adjustments become dormant and are excluded from preview/export; if
  the lane is restored its adjustments return. Reset adjustments
  clears all settings without changing the timeline; Reset edit
  discards both after confirmation when adjustments are active.
  Closing or replacing a source clears its adjustments. Export binds
  the effective retained adjustment snapshot, disables stream copy
  for active settings and locks the panel until the task completes.
- Normal/native preview stays on the existing video surface when
  spatial adjustments are off. With adjustments enabled, the latest
  decoded frame is converted and presented in source display
  orientation, then cropped/rotated/flipped using the same ordering
  as FFmpeg; preserve the inspected sample aspect ratio. Coalesce
  frame updates to approximately 30 fps. No extra video decode or
  temporary render. Gaps remain black, including when the user changes
  adjustments while in a gap. If the backend cannot supply a usable
  frame with matching geometry, show black with a preview warning;
  verified export is still available.
- Apply selected-stream gain to monitor volume, cap native volume at
  100%, and keep gap muting and the independent video endpoint's
  silence authoritative. If the native track inventory differs from
  inspection with active audio adjustments, silence the preview and
  report the mismatch rather than applying gain to an unknown track.
  Preview remains approximate (native frame/seek timing, software
  conversion, and native volume cap); FFmpeg owns the rendered result.

External source insertion remains separate work; do not treat the
complete Edit workstream as done.

## Stretch: external sources

First consider additional external audio; then independent video
sources if feasible. Each needs source validation, distinct identities,
common timing and A/V capability handling, preview switching and
composition/export tests (including different codecs/resolutions/sample
rates, gaps and cancellation). Only expose supported combinations after
verification. If not ready, leave this architecture extensible for 2.x
or 3.0; do not describe the required milestone as complete multi-source
editing unless the stretch actually ships.

Defer multiple visual tracks, transitions, effects/keyframes, full
project persistence, professional compositing and unlimited audio mixing.
Image editing belongs in the separate [Images workspace](images-design.md),
not another editor mode.
