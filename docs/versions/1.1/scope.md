# Xenon 1.1 — scope

Status: agreed development scope. Baseline: released Xenon 1.0.0 on `main`.
Implementation takes place on `develop/1.1`. Keep the 1.0 release version and
deployment identities until release preparation.

## Goal

Make the Library a useful, responsive way to find and act on indexed local
files. It remains a media-first catalog, not a filesystem browser or media
player. Preserve the workflows and compatibility established in 1.0 while
extending the catalog to non-media files.

The [Library design](library-design.md) describes implementation boundaries,
interaction requirements, preferences and the icon asset manifest. The
[1.0 architecture](../1.0/architecture.md) remains the baseline for the rest
of the application.

## In scope

- **Three interchangeable views:** compact List, sortable Details and
  larger Grid. Share the same query, ordered result model, selection and
  action handling across them. The view preference survives restarts.
- **Search and filters:** case-insensitive full filename/path search, including
  folder names and Windows or forward-slash separators. Support file category,
  extension, location, codec, availability, size, duration and modified-date
  filtering. Combine filters, sort deterministically and offer a reset.
  Keep frequently used controls accessible; advanced filters are collapsible
  or otherwise secondary.
- **Semantic icons:** Lucide category glyphs with theme-aware colors and a
  generic fallback. Grid can display an explicit format label; small list
  and details icons do not need tiny embedded text. Do not build logos for
  individual languages, companies or codecs.
- **Optional previews in Grid only:** representative video frames, embedded
  audio artwork, and supported local still-image previews where applicable.
  The persistent "Show media thumbnails" preference is off by default.
  List and Details never display thumbnails, even when the preference is on.
  Generate previews on demand without blocking the GUI, cache locally within
  a bound, and fall back to the category icon.
- **Non-media indexing:** explicit imports accept ordinary local files,
  recording basic filesystem metadata when media inspection is not applicable.
  Folder imports remain media-first with an explicit, default-off option to
  include other file types. Preserve cancellation, refresh, deduplication,
  validation and missing-file handling.
- **Contextual actions:** Inspect and Convert only when appropriate for the
  selected available media; show in containing folder, copy path, and remove
  from the catalog. Support keyboard navigation, context menus and multiple
  selection. Removing a catalog entry never deletes the underlying file.
- **Compatibility and responsiveness:** retain the existing per-user catalog
  and 1.0 media entries, settings, and managed dependencies. Avoid redundant
  scans, probes, item creation and work on the UI thread.

## Not in scope

- Navigable directory trees, filesystem browsing, watch folders or becoming
  a replacement for Windows File Explorer.
- Moving, renaming, deleting, running or editing imported files.
- Playback, media hosting, remote artwork retrieval or cloud synchronization.
- New conversion targets or media operations, a CLI, a new packaging stack,
  a physical product/installer rename, or a redesign of other workspaces.
- Per-format logo collections, codec-specific icons or thumbnails in List
  and Details.

## Delivery sequence

1. Define catalog categories, import policy, persisted metadata and any required
   backward-compatible database migration; extend query and indexing tests.
2. Build a shared result model and compact List/Details presentations without
   changing the existing inspection, conversion or task service boundaries.
3. Introduce Grid, semantic icons, view switching, selection restoration,
   contextual actions and persistent Library preferences.
4. Extend filters, verify combined queries and keyboard interaction across
   views, and refine empty, missing, busy and error states.
5. Add opt-in Grid preview workers and bounded local cache; validate fallback,
   cancellation, cache invalidation and scrolling responsiveness.
6. Complete Windows regression and upgrade checks, verify the actual packaged
   application, and prepare a 1.1 release only when the feature is complete.

Batches should remain independently testable. Do not expand the release
into unrelated features mid-implementation; bug fixes to the 1.0 release line
remain a separate hotfix concern.

## Acceptance

- Existing 1.0 library databases open without rebuilding or losing records.
- Explicit non-media imports and opt-in mixed-folder imports add valid local
  entries without probing or executing known non-media types.
- Default folder imports retain the media-focused policy. Files rejected by
  existing path and reparse-point checks remain rejected.
- Full path search, filtering, sorting and selection behave consistently in
  all three views; no view switch triggers a filesystem scan or media probe.
- Actions use the current selected entry's validated path and capabilities,
  with missing files clearly identified. Removing entries leaves originals
  untouched.
- View preferences persist; invalid preferences recover to safe defaults.
- Thumbnail generation is visibly absent from List and Details and disabled
  when the preference is off, even after restart. Grid remains usable without
  FFmpeg, during background generation and after a preview failure.
- Light and Dark, scaling, keyboard focus, accessibility, long names,
  scrolling, empty results, errors and indexing cancellation are covered.
- Full Windows pytest and real-device verification, including upgrade from
  1.0, standalone bundle and installer validation, before release.
