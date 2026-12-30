# Xenon 1.0 — architecture and release gates

Status: Xenon [1.0.0](https://github.com/oxygen-me/xenon-122/releases/tag/v1.0.0) is released. Feature relocation, shared architecture, workspace redesign, repository cleanup and final visual polish are complete. This document records the 1.0 scope and serves as the architecture baseline for subsequent development. The migration gates below describe the release requirements, not a new verification of each individual check.

## Goals

- Public product identity: **Xenon**.
- Preserve all working backend behavior, including media processing, downloads, torrents, library, settings, task handling, managed dependencies and app updates.
- Replace broad technical buckets with coherent feature packages. Shared native technologies and genuinely shared domain contracts stay outside the features.
- Rewrite presentation incrementally into a coherent desktop utility with light and dark themes, visible semantic status, and natural capitalization.
- Maintain the test suite and Windows distribution/update compatibility throughout. No new feature scope (CLI, Nuitka, or new editing tools) is required for this release.

## Identity and compatibility contract

The public name is Xenon. `APPLICATION_NAME` is display-only; separate metadata constants retain deployed paths, release naming and installer identities.

| Identity | 0.1.2 | Migration rule |
|---|---|---|
| Display name | xenon-122 / Xenon | Xenon on all visible surfaces; official tool names retain their original spelling |
| Python package | xenon | Retain |
| Python distribution / launch command | xenon-122 | Retain for 1.0; decide compatibility aliases and transition separately |
| Inno Setup AppId / application manifest ID | me.oxygen.xenon-122 | Keep stable for the existing upgrade path |
| Windows per-user data directory | oxygen-me/xenon-122 | Retain initially; changing display name must not move or orphan it |
| Windows registered handlers | me.oxygen.Xenon122.Torrent and .Magnet | Preserve registration and existing user choices |
| Release repository and API | oxygen-me/xenon-122 | Preserve until a separately validated redirect/transition |
| Release asset naming | xenon-122-<version>-win-x64-setup.exe | Preserve the old updater's expected name for the 1.0 bridge release |
| Executable and installation directory | xenon-122.exe, existing Inno Setup path | Retain for the 1.0 bridge; defer physical rename until old executable cleanup, shortcuts, file associations and upgrades are proven |
| Update trust | Embedded public Ed25519 release key | Preserve key and exact signed-manifest validation; never store private key in the repository |

The installed base must upgrade directly from 0.1.2 without losing user data or creating a second installation. Preserve the bundle and release manifest schema, application ID, URL constraints, existing release assets, registry compatibility, lock/IPC behavior and user data root. A visible name change must not implicitly change any of these. Retain the existing release asset name even if the app UI and executable eventually have cleaner names. Don't bump the public version or publish an incomplete build until the compatibility tests are ready.

## Package organization

```text
xenon/
├── __main__.py
├── metadata.py
├── cli.py                         # placeholder, not shipped as a completed CLI
├── application/
│   ├── bootstrap.py
│   ├── paths.py
│   ├── launch/
│   ├── services/                 # cross-feature use cases, e.g. media probe
│   └── dependencies/             # availability and capability orchestration
├── shared/
│   ├── errors.py
│   ├── events/
│   ├── tasks/                    # Qt-independent task and context contracts
│   ├── files/
│   └── media/                    # shared media/capability models and rules
├── infrastructure/
│   ├── network/
│   ├── processes/
│   ├── tasks/                    # Qt scheduler / worker adapters
│   ├── dependencies/
│   └── media/
│       ├── ffmpeg/               # process, progress, capability discovery/parser
│       └── ffprobe/              # probe adapter and parser
├── features/
│   ├── conversion/
│   │   ├── domain/
│   │   ├── validation/
│   │   ├── execution/
│   │   └── presentation/
│   ├── downloads/
│   │   ├── domain/
│   │   ├── validation/
│   │   ├── execution/
│   │   ├── adapters/ytdlp/
│   │   └── presentation/
│   ├── inspection/
│   ├── torrents/
│   │   ├── domain/
│   │   ├── validation/
│   │   ├── application/
│   │   ├── persistence/
│   │   ├── adapters/libtorrent/
│   │   └── presentation/
│   ├── library/
│   ├── settings/
│   ├── updates/
│   └── tasks/                    # user-facing task management, not the worker pool
├── gui/
│   ├── shell/
│   ├── dashboard/
│   ├── components/
│   ├── presentation/
│   ├── platform/
│   └── theme/
└── assets/
```

See the historical [module migration inventory](module-migration.md) for the 0.1.2 baseline and migration destinations. Startup and shutdown coordination remain in the composition root and shell; further lifecycle extraction is optional, not a release requirement. Package subdivision should follow responsibilities. Small features need fewer subpackages; avoid empty layers, abstract classes with no benefit, generic `utils.py` dumping grounds and speculative duplication.

## Dependency and ownership boundaries

- `shared` provides stable data contracts, pure rules, errors and event/task contracts. It must not import GUI widgets, feature view code, or concrete infrastructure adapters.
- A feature's domain and validation code should not import its presentation or construct processes. A feature's execution/application layer coordinates work and uses shared contracts and adapters.
- Shared infrastructure implements platform/process/network/files/media operations. Feature-specific implementations stay under the owner feature. For example, the FFmpeg conversion command builder belongs to conversion; the download stream-copy builder belongs to downloads; the FFmpeg process runner belongs to shared infrastructure.
- Avoid feature-to-feature internal imports. Expose only the cross-feature use cases actually needed (e.g. remote extraction consumed by inspection), or extract truly shared policy. Start by documenting current exceptions instead of creating circular imports to chase a theoretical dependency rule.
- Qt widgets, interaction controllers, theme and formatting are presentation concerns. Widget classes must not run subprocesses, directly manage data stores or implement media/torrent business rules. A view holds widget state; a controller or presenter coordinates requests and updates view state.
- `application/bootstrap.py` is the composition root that wires adapters, services, event bus, task scheduler, persisted settings and GUI. Preserve the existing lifecycle ordering.
- Qt task scheduling is an infrastructure dependency, not pure core logic. Pure task/context contracts live in `shared/tasks`; QObject/QRunnable execution lives in `infrastructure/tasks`. Preserve queued signal delivery, cancellation, worker lifetime, and shutdown synchronization.
- For relocation, update imports and test patch/mock targets in the same commit. Use temporary re-exports only if callers genuinely need transitional compatibility and remove them once no callers remain. Do not duplicate code. Imports should use the canonical path; avoid import cycles, reusing obsolete empty packages, and import-time side effects.
- Avoid cross-cutting renames of model classes, serialization keys, event names or exception types during move-only batches. Clean up names only after behavior is covered in the new location.

## UI and design system

The rewrite should favor usability over the original all-lowercase, monochrome style.

- **Language:** natural sentence case for controls, headings and statuses; use proper product and tool names. Avoid long compound status labels using em dashes as separators; use individually labelled values, rows or brief descriptions.
- **Themes:** exactly two, Light and Dark. Use shared, semantic role-based tokens for surfaces, borders, text, selected/focus, accent and feedback. The default is Dark, and the user's explicit Light/Dark choice persists. Theme changes apply immediately, without restarting. No separate System mode or arbitrary accent-picker requirement.
  The implementation stores explicit preferences in a separate versioned `appearance.json` under the existing data directory. The strict legacy `settings.json` dependency schema and restart semantics remain unchanged, including for rollback to an older executable. An invalid appearance-only document falls back to Dark and can be replaced by an explicit theme choice without changing dependency settings.
- **Status:** success green, warning amber, failure red, information blue/neutral, with icon plus clear label/text rather than color alone. Reserve prominent warning/error containers for consequential states, not decorative noise. Keep feedback near the workflow that caused it, and background tasks visible through the task interface.
- **Restart:** if required, present a dedicated noticeable warning with its reason and a restart action when safe, not a tiny status-bar string. Distinguish active and saved dependency paths and pending managed replacements. Do not interrupt active work without confirmation.
- **Progress:** label operation phase, progress (determinate/indeterminate), transferred size, speed and ETA when available, cancellation and terminal result. Reuse a consistent task presentation instead of bespoke labels.
- **Accessibility:** maintain contrast in both themes, keyboard navigation and focus visibility, readable error text, scaling and resizing; preserve functionality without relying solely on color. No arbitrary hidden actions.
- **UI hierarchy:** a consistent shell, restrained spacing and content sections, clear primary actions, readable empty/loading/disabled/error states. The workspace extends to the window edges without a visible resize gutter. Navigation starts collapsed with accessible icon labels, and the title bar displays a Segoe UI Semibold Xe lettermark while the Windows title remains Xenon. Scrollbar thumbs are painted narrower than their interaction area. The title bar and status bar, navigation and workspace retain their distinct semantic surfaces. Resize edges use a narrow native Windows hit-test band rather than layout margins; custom navigation buttons and action tiles retain their own dimensions. Redesign each feature around its actual workflow; avoid unnecessary decorative text and panels.

## Migration sequence and gates

The first seven migration milestones were implemented before the 1.0 release. The final gate records the Windows verification and release acceptance criteria. “Move” means behavior-preserving relocation and import updates, not a simultaneous rewrite.

1. **Repository foundations (done):** remove tracked bytecode/IDE metadata, ignore generated files, keep main untouched. Record the working release as baseline.
2. **Identity contract (implemented):** add separate display/compatibility metadata and centralize existing data-root/release/installer identities. Update branding without changing the version or deployed identifiers. Document the intended 1.0 update bridge and incompatible changes explicitly deferred. Update tests for unchanged data root, asset names, signatures, AppId and associations.
3. **Shared modules (implemented):** migrate pure errors, event contracts, path/media models and process/network infrastructure in small dependency-ordered batches. Verify all imports and test patch targets. Move Qt task internals only after core abstractions and existing event/worker tests are understood.
4. **Feature relocation (implemented):** migrate inspection/probing, conversion and downloads (shared compatibility and remote extraction boundaries), torrents, library, settings, dependencies and updater as separate batches. Keep all existing workflows functioning. The exact order follows the actual import graph; do not move a package solely because it appears early in a diagram. Move presentation files intact if needed to keep imports valid until rewrite begins.
5. **Theme and shared UI (implemented):** implement semantic palette/token roles, Light/Dark persistence and live switching, feedback and progress components; add theme and state regression tests. Apply to shell and navigation.
6. **Workspace redesign (implemented):** rewrite each view around the unchanged services; first a smaller page for the reusable layout, then conversion/download, torrents, library, tasks, and settings/updates. Preserve keyboard, drag/drop, file/magnet associations, task semantics, restart and existing workflows. Compare against baseline and keep existing behavior tests unless a UI expectation is deliberately changed.
7. **Source and tests cleanup (implemented):** retire unused namespace packages and stale documentation; update README to represent implemented features, package identity and build instructions. Reorganize tests by feature and shared integration after functionality is stable; do not discard old regressions. Inspect clean Qt, headless/domain and Windows native test coverage.
8. **1.0 release gate (historical criteria):** full Windows pytest suite, standalone bundle, clean standard-user install, upgrades preserving existing 0.1.2 settings/library/torrents/managed tools, file associations/forwarding, both themes, restart handling, managed dependency cancellation/recovery, authenticated real in-app update, uninstall preserving user data, fresh notices and corresponding source. Use the existing stable release protocol for the bridge; do not make an unsigned or malformed production update executable. Review actual build/release artifacts before publishing.

For each code-moving batch record the before/after module paths, actual affected imports and tests. Perform static import/compile checks and focused tests, then full Windows tests before merging into the next milestone. No production release or tag is created by the documentation commits.

## Decision checkpoints

- The module inventory is historical. The canonical import locations are now the feature and shared packages; do not reintroduce the retired technical buckets.
- Consolidation is a follow-up decision after comparing overlapping responsibilities; no merger based merely on similar names.
- Keep the PySide6, libtorrent, FFmpeg/FFprobe, yt-dlp, PyInstaller, Inno Setup and authenticated release stack unless a separately scoped change is approved.
- The 1.0 release keeps the compatibility identifiers and trusted updater key. Any physical executable/installation rename is a separate migration.
- Document any intentional behavior change (including case/status label changes), rather than quietly weakening test expectations.

## Test layout

The regression suite follows the application's ownership boundaries rather than
one flat file list:

- `tests/architecture/`: source dependency and import boundary checks.
- `tests/application/`: bootstrap, instance ownership, launch and app services.
- `tests/features/`: conversion, downloads, inspection, library, settings, tasks,
  torrents and updates, including their unit, integration and view tests.
- `tests/gui/`: shared components, shell, theme and Windows GUI integration.
- `tests/infrastructure/`: media adapters, dependency management, native processes,
  networking and Qt workers.
- `tests/shared/`: domain contracts, events and validation.
- `tests/release/`: Windows build and release finalization checks.

Root fixtures remain in `tests/conftest.py`. Run `python -m pytest` from the
repository root on Windows. Pure boundary tests can also run via
`python -m unittest discover -s tests -t . -p "test_*boundaries.py"` without
Qt. Headless checks do not replace native Windows tests or packaged-app
acceptance. Keep all existing regressions when reorganizing the suite.

## Release scope

The 1.0 bridge is a user-facing and architectural rewrite, not a new
media-processing feature release. CLI implementation, new library view modes
and semantic file icons, additional media operations and physical executable
renaming are separate future work. The final visual polish and
[Windows release checklist](../../../packaging/windows/RELEASE_CHECKLIST.md) were release requirements.
