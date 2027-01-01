# Xenon documentation

Version-specific specifications, scope, migration plans and release records
live under `versions/<major.minor>/`. Shared reference material lives under
`reference/`. Keep platform-specific build instructions beside the build
scripts in [packaging/windows](../packaging/windows/README.md).

## Reference

- [Dependencies and policy](reference/dependencies.md)
- [Product roadmap and backlog](reference/roadmap.md) — proposed future work, not release commitments.
- [Legacy compatibility policy](reference/legacy-compatibility.md) — permanent installer and startup migration guarantees.
- [Windows build instructions](../packaging/windows/README.md)
- [Windows release checklist](../packaging/windows/RELEASE_CHECKLIST.md)

## Versions

### 2.0 — Product and experience expansion (planning)

- [Scope](versions/2.0/scope.md) — required workstreams, stretch gates and sequence.
- [Task scheduling and batching](versions/2.0/task-scheduling.md) — queues, concurrency and batch actions.
- [Design system](versions/2.0/design-system.md) — theme, branding, interactions and shared overlays.
- [Preferences and startup](versions/2.0/preferences-and-startup.md) — schemas, Settings search, onboarding and splash.
- [Dependency catalogue](versions/2.0/dependency-catalogue.md) — managed tool lifecycle.
- [CLI](versions/2.0/cli.md) — console interface and shared services.
- [Editor design](versions/2.0/editor-design.md) — separate audio/video tracks and source-aware model.
- [Images design](versions/2.0/images-design.md) — separate still-image/GIF/video workspace.
- [Release acceptance](versions/2.0/release-checklist.md) — verification and compatibility gates.

### 1.2 — Direct downloads and basic editing (released)

- [Scope](versions/1.2/scope.md) — release boundaries, priorities and batch order.
- [Downloads design](versions/1.2/downloads-design.md) — direct-file transfers, resumability and media download improvements.
- [Cross-feature actions design](versions/1.2/integration-design.md) — local-file handoffs across workspaces.
- [Editor design](versions/1.2/editor-design.md) — preview feasibility, edit/export contract and operation proposals.
- [Release acceptance](versions/1.2/release-checklist.md) — feature, compatibility and Windows release gates.
- [1.2.0 release notes](versions/1.2/release-notes-1.2.0.md) — published release notes.

### 1.1 — Library and identity migration

- [Scope](versions/1.1/scope.md) — Library release boundaries and acceptance.
- [Library design](versions/1.1/library-design.md) — indexing, views, filters,
  interaction, preferences, icons and preview architecture.
- [Release acceptance](versions/1.1/release-checklist.md) — Windows verification
  specific to the Library and upgrade from 1.0.0.
- [1.1.0 release notes](versions/1.1/release-notes-1.1.0.md).
- [1.1.1 release notes](versions/1.1/release-notes-1.1.1.md) — branding, installer and update bridge.
- [1.1.1 identity migration bridge](versions/1.1/migration-1.1.1.md) — bridge release and repository rename.
- [1.1.2 release notes](versions/1.1/release-notes-1.1.2.md) — canonical deployment, permanent migration and startup updates.
- [1.1.2 scope](versions/1.1/scope-1.1.2.md) — canonical product and deployment identity.
- [1.1.2 migration design](versions/1.1/migration-1.1.2.md) — installer, per-user data, launch and updater compatibility.
- [1.1.2 release acceptance](versions/1.1/release-checklist-1.1.2.md) — Windows migration and authenticated upgrade gates.

### 1.0 — released

- [Architecture and release gates](versions/1.0/architecture.md) — architectural
  baseline for subsequent development and the scope of the 1.0 rewrite.
- [Module migration inventory](versions/1.0/module-migration.md) — historical
  record of the original module paths and their migration.

### 0.1 — historical

- [Initial design](versions/0.1/initial-design.md) — original project vision,
  not a current specification.
- [0.1.0 release notes](versions/0.1/release-notes-0.1.0.md)
- [0.1.0 public README draft](versions/0.1/public-readme-0.1.0.md)

For subsequent releases, add the version's scope and design records to a new
directory when that work is defined. Do not carry an old release's planned
features forward as commitments.
