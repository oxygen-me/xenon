# Xenon 2.0 — independent video/audio timelines

Status: required architecture and separate-track milestone approved.
External audio/video insertion is a stretch goal, not a release blocker.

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
