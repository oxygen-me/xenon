# Xenon 1.2.0 — release acceptance

This checklist supplements the
[common Windows release gates](../../../packaging/windows/RELEASE_CHECKLIST.md),
the [permanent compatibility policy](../../reference/legacy-compatibility.md),
and the [1.2 scope](scope.md). Use synthetic/local or authorized test media,
local controlled HTTP servers and backed-up/disposable installations. Record
the exact tested build and commit. Do not mark a gate complete solely because
a source contract test passed.

## Scope freeze

- [x] Maintainer approved shipping the editor with trim, clip splitting,
      insert/reorder and free placement, composed preview and export.
- [x] Rotation/flipping, cropping and audio muting/removal explicitly
      deferred to proposed 2.0 editor work. They are not 1.2 release gates.
- [x] Candidate version set to 1.2.0; canonical identity, embedded release
      authentication key and migration policy unchanged.

All unchecked gates below still require verification on the relevant build.

## Download checks

- [ ] Direct mode accepts regular explicit file URLs and behaves independently
      of yt-dlp, FFmpeg and FFprobe; existing media mode continues to work.
- [ ] Test known/unknown content length, chunked responses, very small/large
      files, response filenames, URL encodings, redirects and HTTP errors.
      Unknown totals do not fabricate progress or ETA.
- [ ] Validate output path, unsafe filenames, existing destinations,
      reparse/alias conflicts, two transfers targeting the same path and
      overwrite decline. Existing files remain intact on failures.
- [ ] Verify HTTP preference/warning, HTTPS native trust and certificate and
      hostname failure, redirect depth and no HTTPS downgrade. Existing
      authenticated updater and managed dependency policies are unchanged.
- [ ] Use a controlled throttled/aborted server to test bounded timeouts,
      responsive cancellation, byte counts, plausible speed/ETA, interrupted
      download cleanup and recoverable partials. Incomplete files never
      appear as a successful result.
- [ ] Test safe `206` resume with matching identity, no range support,
      mismatched/changed validator, `200`, malformed content range and
      `416`. No invalid append or accidental publication. Repeat across
      restart if resume metadata is retained.
- [ ] Verify commit and destination collision/changes, insufficient disk
      space, read-only output and shutdown. Partial ownership is explicit;
      discard never deletes unrelated files.
- [ ] Measure the baseline and agreed existing media download improvements
      using permitted test sources; preserve extraction, format selection,
      merging, cancellation, postprocessing and useful diagnostics.
- [ ] Successful compatible completed downloads expose the selected
      handoff actions. Non-media or incomplete outputs do not offer
      invalid processing or automatic execution.

## Cross-feature actions

- [ ] Existing Library Inspect and Convert actions still load the correct
      selected path in List, Details and Grid. Add Edit for compatible media.
- [ ] Completed compatible Download/Convert/Edit outputs and Inspect inputs
      open the intended other workspace without manual reselection.
- [ ] Missing, changed, unsafe, unsupported, non-media, incomplete and failed
      inputs are rejected appropriately. No operation is implicitly submitted.
- [ ] Decline replacement of unsaved destination configuration, then accept
      and load explicitly. Existing running/queued tasks remain intact.
- [ ] Repeated handoffs, multiple selection, disabled capabilities and tool
      readiness are consistent. Sidebar, keyboard focus, context menus,
      Light/Dark and common scaling work as intended.

## Editor checks

- [ ] Validate the proposed Qt Multimedia preview backend in a packaged
      Windows build (including plugins/DLLs and applicable notices) and
      record the actual tested file/codec matrix. Resolve any feasibility
      blockers before committing to the editor UI.
- [ ] Load representative local video/audio, unsupported and damaged files.
      Verify preview/play/pause/seek, position and time range, no stale
      results from source changes, no leaked locks, and responsive controls.
- [ ] Timeline and time fields agree; enforce finite valid in/out times,
      zero/negative/reversed/out-of-duration ranges and unknown duration.
      Test short, long, variable-frame-rate and nonzero timestamp sources.
- [ ] Verify split at the playhead, independent clip selection, Insert
      reorder, Free placement/gaps, deletion and explicit mode changes.
      Check non-overlap, precise time entry, source-relative mapping and
      empty-track handling.
- [ ] Verify edited-sequence preview and export using synthetic clips with
      recognizable changing frames and timed calibration tones. Validate
      reordered source intervals, black/silent gaps, joins, duration,
      retained audio tracks and cancellation/non-destructive publication.
      Exercise the staged FFV1/PCM path with leading/internal gaps, audio-only
      and video-only inputs, native paths containing spaces, missing
      intermediate codecs, sufficient disk/failure cleanup and the fast
      path for an unchanged contiguous arrangement.
- [ ] Use keyframed fixtures to verify stream-copy behavior and honest
      keyframe/accuracy disclosure, including unsupported stream/container
      combinations. No silent re-encoding.
- [ ] Verify precise trim against the approved timing tolerance using decoded
      timestamps/frames and audio/video alignment. Check first/last frame,
      duration and playback of committed outputs.
- [ ] Test multiple audio/video tracks and additional streams/metadata;
      unsupported/dropped streams are disclosed or rejected, not silently
      removed. Missing tool/capabilities show an actionable state.
- [ ] Exercise the editor Export dialog for trim and arranged timelines.
      Verify format filtering, omitted-stream acknowledgement, destination
      extension, existing-file confirmation (including a destination changed
      between consent and worker start), task progress/cancel/retry,
      measured result duration and Open/Reveal/Inspect/Convert actions.
- [ ] Validate source/destination aliases, changes, overwrite decline,
      cancellation, insufficient disk, FFmpeg failure and shutdown. Original
      files remain unchanged; only successful verified outputs are published.
- [ ] Edit workspace remains usable at minimum window size and common/high
      DPI, in Light and Dark, with keyboard navigation, long names and
      error states. Preview and export progress remain responsive.

## Regression, compatibility and publication

- [ ] Full Windows pytest suite passes, including architecture boundaries,
      existing Library, Convert, Inspect, Downloads, Torrents, Settings,
      task management and startup behavior.
- [ ] Confirm canonical identity and release authentication unchanged;
      test direct upgrade from 1.1.2 and retain supported legacy
      pre-migration installation/profile coverage, including a dormant
      standard-user profile. Verify startup update prompts and manual checks.
- [ ] Review actual direct transfer and preview dependencies, licenses,
      source availability and size. Confirm the frozen application includes
      Qt Multimedia/MultimediaWidgets, the active multimedia backend and
      its required native codec libraries; review the actual binaries and
      corresponding notices/source, not just the preview probe. Managed
      FFmpeg/FFprobe and yt-dlp remain separately installed tools.
- [ ] Build a fresh standalone 1.2.0 bundle and install the exact Windows
      candidate. Test all three workstreams, combined workflows, restart,
      cleanup and uninstall. Verify on independent Windows installations.
- [ ] Finalize and verify the exact authenticated installer and detached
      manifest/signature; publish the one canonical
      `xenon-1.2.0-win-x64-setup.exe` under `v1.2.0` with release notes and
      required notice/source materials.
- [ ] Verify live authenticated 1.1.2 → 1.2.0 upgrade using an unchanged
      1.1.2 client, preserving data, integration and normal user privileges.
