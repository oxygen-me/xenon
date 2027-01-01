# Xenon 2.0.0 — scope

Status: initial scope for review. The maintainer has approved the main
workstreams and the editor/Images boundaries below. Detailed contracts,
UI concepts, dependency choices and implementation batches still need
review. Baseline: released Xenon 1.2.0 on `main`. Development:
`develop/2.0`. Do not bump the candidate version or begin a public release
until the scope is implemented and verified.

## Product direction

2.0 is a major product and experience update, not a rewrite of the
established architecture. Xenon remains a local-first Windows media
toolbox. Prioritize the ability to submit and connect real workflows
without babysitting them, and make the entire application visually and
behaviorally consistent. Existing 1.x users' media, library, transfer
state, tools, deployment identity and authenticated updates remain intact.

## Required scope

| Workstream | Minimum user-visible outcome | Design |
| --- | --- | --- |
| Task scheduling and batching | Paste multiple download URLs; convert many files with shared configuration; inspect and control the queue; configure concurrent processing limits and use Library batch actions. | [Tasks and batches](task-scheduling.md) |
| Design system | Cohesive mature Light/Dark appearance, configurable accent, icon-forward controls, appropriate animations and consistent overlays across workspaces, including Edit. Refine application icon, retain lettermark/wordmark. | [Design system](design-system.md) |
| Settings and startup | Ground-up Settings presentation with overarching search; versioned persistent preferences; onboarding for fresh and 2.0-upgrade profiles, meaningful startup splash. | [Preferences and startup](preferences-and-startup.md) |
| Dependencies | Curated managed catalogue, installed/available tool state, contextual capabilities, explicit install/update and user-provided paths. | [Dependency catalogue](dependency-catalogue.md) |
| CLI | A first-class console entry point for core media operations and batching using the same validation and services. | [CLI](cli.md) |
| Edit | Multi-source-capable timeline model, independently editable video and audio timelines from a single source; rotation/flip/crop, audio mute and basic audio controls. | [Editor](editor-design.md) |
| Images | Separate Images workspace for still-image adjustment/format output, image-to-static-video and basic GIF creation/editing. | [Images](images-design.md) |
| Integration and quality | Extend typed handoffs to Images and batches, preserve existing functionality; performance baseline, profiling and packaged acceptance. | [Release acceptance](release-checklist.md) |

The editor milestone is deliberately precise: 2.0 must establish the
architecture required for multi-source editing and prove detached video
and audio can be manipulated and exported independently. It does **not**
require complete arbitrary external-source insertion, multi-video-track
compositing or professional editing features. External source insertion
is a stretch gate, not a condition on the minimum release.

## Stretch goals and later decisions

- Import external audio and video into the editor timeline. Approve each
  independently after the required separate-track workflow works;
  prioritize external audio, then video. If not ready, continue in 2.x
  or 3.0 rather than shipping experimental broken controls.
- Expanded audio tools (fades, mixing, normalization, processing) after
  confirming specific use cases and existing FFmpeg capabilities. Introduce
  a specialized backend only for a verified capability gap.
- Reusable presets beyond batch configuration, durable retry/history UX,
  richer workflow chaining, and individual workspace feature improvements
  (Library tags/watched folders/saved searches, Inspect comparisons,
  Downloads history/templates, Convert size targeting). Define and approve
  each expansion rather than implicitly accepting the whole backlog.
- Broader GIF operations and photo adjustments beyond the minimum Images
  workflow. A full EZGIF-like suite is an eventual direction, not 2.0 scope.

## Non-goals

No professional NLE, compositing/effects suite, unlimited multitrack
editing, layer-based photo editor, general file/package manager, mandatory
account or cloud service. No dependency or storage rewrite solely because
the public major version changes. Preserve the existing
[dependency policy](../../reference/dependencies.md) and
[permanent legacy compatibility](../../reference/legacy-compatibility.md).
Only process local, user-provided or otherwise authorized media.

## Development order

1. Inventory existing feature boundaries, baseline responsiveness and
   current configuration schemas. Design schedulable jobs and versioned
   preferences before changing individual pages.
2. Establish shared theme tokens, components, layout and drop overlay
   contracts. Review representative dark/light layouts and brand assets.
3. Implement settings/search, onboarding, splash and catalogue on the new
   foundations. Finalize the catalogue's location in navigation.
4. Implement batch scheduling, Downloads/Convert/Library surfaces and CLI.
   Verify queue and state sharing; build the console entry point.
5. Deliver the independent video/audio timeline, transforms and audio
   controls; assess the external-source stretch gate separately.
6. Implement the Images workspace, supported image/GIF/video workflows,
   compatible handoffs and reusable output/task handling.
7. Finish consistent workspace presentation, workflow integration and
   measured performance improvements; freeze remaining scope.
8. Run [release acceptance](release-checklist.md), package and verify the
   actual Windows artifacts and upgrade path before publication.

Use independently verified batches. At the end of each batch, update the
related document and acceptance criteria; do not mistake a planning
choice for completed implementation. Exact widgets, icons, presets,
concurrency defaults and tool providers are decisions within those
batches.
