# Xenon — product roadmap and backlog

Xenon is a unified, local-first, free and open-source media toolbox.
Prefer features that solve real problems, connect existing workflows
and make technically demanding utilities accessible. This backlog is
adapted from the maintainer's post-1.0 planning notes; it is a source of
ideas, not a commitment to ship everything or assign future version numbers.

The current release plan is [2.0.0 scope](../versions/2.0/scope.md).
The [1.2.0 scope](../versions/1.2/scope.md) describes the released baseline.
The [dependency policy](dependencies.md#dependency-policy) applies to
every proposed feature.

## Near-term feature groups

- Direct HTTP(S) downloads, progress, cancellation and safe resumability
  (1.2 scope).
- Single-file basic editing using existing media infrastructure
  (1.2 scope).
- Expanded cross-feature actions connecting acquisition, inspection,
  editing, conversion and indexed files (1.2 scope; basic Library
  Inspect/Convert actions shipped in 1.1).
- Batch processing across compatible operations and reusable conversion
  presets.
- Persistent task history, useful diagnostics and retry of compatible jobs.
- Media download improvements: playlist selection, output templates and
  download history for authorized media. Only agreed targeted improvements
  belong to 1.2; the rest remain ideas.

## Proposed 2.0 experience refresh

For the proposed 2.0 release, review control density and visual consistency across all
workspaces: reduce redundant outlined buttons, favor compact Lucide icons
for recognizable secondary actions, group related controls with dividers,
and use hover/pressed/checked tints. Retain clear text for ambiguous or
primary actions, hover tooltips, keyboard navigation, visible focus and
light/dark contrast. The editor's flat clip toolbar is a reference point;
do not expand the 1.2.0 implementation scope for an app-wide redesign.

- Shared drag-and-drop overlay design and behavior across workspaces,
  including consistent coverage, spacing, icons, text, accepted/rejected
  states, hit testing and dismissal. Review editor file-drop support and
  preserve feature-specific validation (one file vs multiple files/folders).
- Consistent UX animation and reduced-motion behavior; palette refresh and
  potential customizable accent color.
- Refine the application icon while preserving the established lettermark
  and wordmark.
- Partial workspace reworks, a ground-up Settings review and a curated
  managed dependency catalogue.

The approved required workstreams and stretch gates are documented in
[2.0 scope](../versions/2.0/scope.md); per-feature details still require review.

## Media tools

Prefer FFmpeg/FFprobe capabilities before introducing processing engines.
The 1.2 editor ships time-based trimming, splitting and single-source clip
arrangement. The maintainer deferred rotation/flipping, cropping and audio
muting/removal to 2.0 editor work. Independent video/audio lanes are a
required 2.0 milestone; external source insertion is stretch. Images gets
a separate workspace. Other proposed operations:

- Multi-source concatenation and multi-output splitting.
- Stream extraction, replacement and remuxing; assess what Convert already
  supports before adding duplicate controls.
- Video/audio compression with approximate target-size workflows.
- Audio normalization and silence detection.
- Image conversion, resizing and frame extraction.
- Subtitle extraction and format conversion.
- Metadata editing and removal within supported formats.

## Inspect and Library

- Side-by-side comparison, expanded stream/container information,
  structured metadata export and media integrity checks.
- Library tags, saved searches, watched folders and incremental indexing.
- Exact duplicate detection with file hashes; consider perceptual
  comparison separately if feasibility justifies it.
- Batch actions on selected entries.
- Grid-only optional thumbnails, generation and bounded caching already
  shipped in 1.1; track subsequent preview refinements as improvements,
  not a missing foundational feature.

## Torrents

Improve queue/transfer management, bandwidth and seeding preferences,
transfer diagnostics and status reporting. Keep the existing boundaries
and lawful user-provided content workflow.

## Dependency catalogue

Review a dedicated catalogue as part of the proposed 2.0 refresh,
including whether current and future external tools justify it. It should be curated, not a general-purpose package manager.
Show each tool's purpose, associated features, installed version, upstream
source, license, verification information and installation status.
Preserve managed vs user-provided installations and independent updates.

Potential improvements: contextual installation of optional tools,
per-dependency update preferences, installation repair and rollback,
capability and compatibility diagnostics.

## Longer-term possibilities

- Reusable workflows connecting acquisition, inspection, processing and
  library organization.
- Conditional batch processing based on media properties.
- Encoding comparisons and quality metrics supported by the installed tools.
- CLI access to stable services and additional Windows shell integration.

## Product limits and release approach

No professional nonlinear editor, general-purpose file or package manager,
media hosting/streaming platform, mandatory cloud account, advertisements,
unwanted bundled software or artificial processing limits. Do not add a
feature solely to justify a dependency.

Ship coherent, independently verified increments. Maintenance,
feasibility and architectural compatibility govern what becomes a release
commitment. Major versions should reflect a substantial product or
architectural evolution; minor versions significant feature additions;
patches maintenance and compatibility refinements. Preserve the
[legacy compatibility contract](legacy-compatibility.md).
