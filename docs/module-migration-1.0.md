# Xenon 1.0 — module migration inventory

Status: historical migration record. The 1.0 module relocation is complete and the retired namespace packages have been removed. The original baseline and planned destinations below are retained for traceability; consult the current tree and [architecture](architecture-1.0.md) for implementation details.

Baseline: Xenon 0.1.2, main `171df86f8bcaa36aa309347ff346e3d1f8319ee4`; development branch after repository cleanup. The inventory contains every one of the 129 tracked Python source modules under `xenon/` exactly once. It is based on the source tree and targeted source/import inspection. Before each migration batch, inspect all consumers and test mocks; the table is not a complete import graph.

Paths are relative to the repository root. A destination is the first behavior-preserving home for the existing module, not necessarily its final internal decomposition. Slash-separated actions mean **move intact first, then split/rewrite in a separate tested commit**. “Retire” refers only to old empty namespace initializers, after imports migrate. Create new package initializers as needed. Retain legacy paths while callers still use them; do not create permanent duplicate implementations. Do not discard existing tests. See [architecture and migration rules](architecture-1.0.md).

## Application, identity and package boundaries

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/__init__.py` | `xenon/__init__.py` | Retain | Keep the public Python package root. |
| `xenon/__main__.py` | `xenon/__main__.py` | Retain | Preserve python -m xenon and the installed GUI entry point. |
| `xenon/cli.py` | `xenon/cli.py` | Retain | Empty placeholder; CLI implementation is out of scope for the rewrite. |
| `xenon/metadata.py` | `xenon/metadata.py` | Retain / split responsibility | Canonical metadata remains at its existing path for build tooling; distinguish display and compatibility identifiers. |
| `xenon/core/application.py` | `xenon/application/bootstrap.py` | Split | Composition root, startup/recovery, instance ownership and shutdown; extract application/lifecycle.py and application/paths.py only after behavior-preserving move. |
| `xenon/core/launch_request.py` | `xenon/application/launch/request.py` | Move | Keep existing command-line and association input contract. |
| `xenon/core/local_launch.py` | `xenon/application/launch/local_server.py` | Move | Qt local IPC and forwarding; preserve existing lock and server protocol. |
| `xenon/core/__init__.py` | — | Retire | Empty old namespace initializer; remove only after import migration. |
| `xenon/engines/__init__.py` | — | Retire | Empty old namespace initializer; remove only after import migration. |
| `xenon/services/__init__.py` | — | Retire | Empty old namespace initializer; remove only after import migration. |
| `xenon/tools/__init__.py` | — | Retire | Empty old namespace initializer; remove only after import migration. |
| `xenon/gui/__init__.py` | `xenon/gui/__init__.py` | Retain | Keep reusable GUI namespace. |
| `xenon/gui/components/__init__.py` | `xenon/gui/components/__init__.py` | Retain | Keep reusable components package. |
| `xenon/gui/pages/__init__.py` | — | Retire | Replace old page namespace after feature view migration. |
| `xenon/gui/platform/__init__.py` | `xenon/gui/platform/__init__.py` | Retain | Keep UI platform integration namespace. |
| `xenon/gui/styles/__init__.py` | `xenon/gui/theme/__init__.py` | Move | Move theme package initializer. |

## Shared domain, events and task execution

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/errors.py` | `xenon/shared/errors.py` | Move | Preserve exception types and inheritance; later separate feature-specific errors only if justified. |
| `xenon/core/event_types.py` | `xenon/shared/events/types.py` | Split | First move event contracts intact; later distinguish task, dependency and feature events. |
| `xenon/core/events.py` | `xenon/shared/events/bus.py` | Move | Preserve delivery and unsubscribe semantics. |
| `xenon/core/tasks.py` | `xenon/infrastructure/tasks/qt_manager.py` | Split | Preserve the existing Qt scheduler; extract Task and TaskStatus into shared/tasks/models.py after a tested move. |
| `xenon/core/workers.py` | `xenon/infrastructure/tasks/qt_worker.py` | Split | Preserve QObject/QRunnable lifecycle; extract cancellation/progress TaskContext into shared/tasks/context.py when safe. |
| `xenon/core/local_paths.py` | `xenon/shared/files/validation.py` | Move | Shared path validation; preserve Windows path checks. |
| `xenon/core/media.py` | `xenon/shared/media/models.py` | Move | Shared local-media data contract. |
| `xenon/core/media_serialization.py` | `xenon/shared/media/serialization.py` | Move | Preserve serialized metadata schema used by library persistence. |
| `xenon/core/ffmpeg_capabilities.py` | `xenon/shared/media/capabilities.py` | Move | Capability models consumed by conversion, downloads and UI; no process calls. |
| `xenon/services/media_probe.py` | `xenon/application/services/media_probe.py` | Move | Shared inspection use case consumed by inspection and library; later invert concrete FFprobe dependency. |

## Shared native infrastructure

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/tools/https.py` | `xenon/infrastructure/network/https.py` | Move | Keep verified TLS and redirect policy; no relaxed security. |
| `xenon/tools/managed_process.py` | `xenon/infrastructure/processes/managed.py` | Move | Preserve native process lifecycle, handles and child cleanup. |
| `xenon/tools/managed_capture.py` | `xenon/infrastructure/processes/capture.py` | Move | Preserve capture bounds, timeout and cancellation. |
| `xenon/tools/process_cleanup.py` | `xenon/infrastructure/processes/cleanup.py` | Move | Preserve cleanup and reader joins. |
| `xenon/tools/output_limits.py` | `xenon/infrastructure/processes/output_limits.py` | Move | Preserve stream limits. |
| `xenon/tools/windows_job.py` | `xenon/infrastructure/processes/windows_job.py` | Move | Keep Windows Job Object behavior and native declarations. |
| `xenon/engines/ffmpeg_process.py` | `xenon/infrastructure/media/ffmpeg/process.py` | Move | Reusable FFmpeg runner (conversion and download processing). |
| `xenon/engines/ffmpeg_progress.py` | `xenon/infrastructure/media/ffmpeg/progress.py` | Move | Shared FFmpeg progress data/parser. |
| `xenon/engines/ffmpeg_capability_discovery.py` | `xenon/infrastructure/media/ffmpeg/capability_discovery.py` | Move | Actual executable probing, independent of feature workflow. |
| `xenon/engines/ffmpeg_capability_parser.py` | `xenon/infrastructure/media/ffmpeg/capability_parser.py` | Move | Shared FFmpeg capability parser. |
| `xenon/engines/ffprobe.py` | `xenon/infrastructure/media/ffprobe/engine.py` | Move | Shared media probing adapter. |
| `xenon/engines/ffprobe_parser.py` | `xenon/infrastructure/media/ffprobe/parser.py` | Move | Shared FFprobe JSON parser. |

## Managed dependencies

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/tool_availability.py` | `xenon/application/dependencies/availability.py` | Move | Currently references concrete locator installation types; do not claim it is a pure model yet. |
| `xenon/core/capability_availability.py` | `xenon/application/dependencies/capability_availability.py` | Move | Current FFmpeg capability availability record. |
| `xenon/tools/ffmpeg_locator.py` | `xenon/infrastructure/dependencies/ffmpeg/locator.py` | Move | Keep override, managed and PATH discovery precedence. |
| `xenon/tools/ytdlp_locator.py` | `xenon/infrastructure/dependencies/ytdlp/locator.py` | Move | Keep override, managed and PATH discovery precedence. |
| `xenon/tools/ffmpeg_discovery_worker.py` | `xenon/infrastructure/dependencies/ffmpeg/discovery_worker.py` | Move | Keep discovery worker execution and event semantics. |
| `xenon/tools/ffmpeg_capability_worker.py` | `xenon/infrastructure/dependencies/ffmpeg/capability_worker.py` | Move | Keep capability discovery worker and cancellation. |
| `xenon/tools/ytdlp_discovery_worker.py` | `xenon/infrastructure/dependencies/ytdlp/discovery_worker.py` | Move | Keep discovery worker execution and event semantics. |
| `xenon/tools/installer.py` | `xenon/infrastructure/dependencies/installer.py` | Split | Move intact first. Later isolate release resolution, download, extraction, and transaction/recovery without relaxing checksum, path or Windows lock protection. |
| `xenon/services/ffmpeg_availability.py` | `xenon/application/dependencies/ffmpeg_availability.py` | Move | Shared dependency availability orchestration. |
| `xenon/services/ffmpeg_capabilities.py` | `xenon/application/dependencies/ffmpeg_capabilities.py` | Move | Shared capability discovery and caching orchestration. |
| `xenon/services/ytdlp_availability.py` | `xenon/application/dependencies/ytdlp_availability.py` | Move | Shared availability orchestration. |
| `xenon/gui/tool_presentation.py` | `xenon/gui/presentation/dependency_status.py` | Rewrite | Semantic status presentation; no lowercased enum dumps. |
| `xenon/gui/components/ffmpeg_status.py` | `xenon/gui/components/dependency_status.py` | Rewrite | Shared status component for dashboard and relevant features; no installer logic. |

## Conversion

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/conversion.py` | `xenon/features/conversion/domain/models.py` | Move | Conversion requests, results and stream option contracts. |
| `xenon/core/conversion_compatibility.py` | `xenon/features/conversion/domain/compatibility.py` / `xenon/shared/media/compatibility.py` | Split | Shared container profiles and codec/encoder queries are consumed by conversion and downloads. Conversion-specific stream recommendations and request validation remain in the feature. |
| `xenon/core/encoder_policy.py` | `xenon/features/conversion/domain/encoder_policy.py` | Move | Encoder options policy and validation. |
| `xenon/core/conversion_validation.py` | `xenon/features/conversion/validation/request.py` | Move | Request validation. |
| `xenon/core/conversion_execution_validation.py` | `xenon/features/conversion/validation/execution.py` | Move | Execution/destination validation. |
| `xenon/core/conversion_media_validation.py` | `xenon/features/conversion/validation/source.py` | Move | Inspected input/media validation. |
| `xenon/core/conversion_output_validation.py` | `xenon/features/conversion/validation/output.py` | Move | Output verification. |
| `xenon/engines/ffmpeg.py` | `xenon/features/conversion/execution/engine.py` | Move | Despite its name this is a conversion workflow, importing conversion requests and validators; keep shared process/probe operations in infrastructure. |
| `xenon/engines/ffmpeg_command.py` | `xenon/features/conversion/execution/ffmpeg_command.py` | Move | Feature-specific conversion command construction. |
| `xenon/engines/ffmpeg_encoder_options.py` | `xenon/features/conversion/execution/encoder_arguments.py` | Move | Feature-specific FFmpeg encoder argument translation. |
| `xenon/engines/ffmpeg_output_formats.py` | `xenon/features/conversion/execution/output_format.py` | Move | Conversion request to output format mapping. |
| `xenon/services/conversion.py` | `xenon/features/conversion/execution/service.py` | Move | Conversion task submission and orchestration. |
| `xenon/tools/output_transaction.py` | `xenon/features/conversion/execution/output_transaction.py` | Move | Conversion-specific request and destination validation; keep under conversion. Consider shared mechanics only after comparing download transactions. |
| `xenon/gui/conversion_presentation.py` | `xenon/features/conversion/presentation/formatting.py` | Rewrite | Preserve result meanings and compatibility feedback; redesign formatting and labels. |
| `xenon/gui/components/stream_options.py` | `xenon/features/conversion/presentation/widgets/stream_options.py` | Rewrite | Split complex stream controls only when there are independently reusable widgets. |
| `xenon/gui/pages/convert.py` | `xenon/features/conversion/presentation/page.py` | Split / rewrite | Extract controller, state/view model and source, output, stream and result sections; keep behavior covered by existing tests. |

## Downloads and remote extraction

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/remote_media.py` | `xenon/features/downloads/domain/remote_media.py` | Move | Remote format models and extraction metadata. |
| `xenon/core/download.py` | `xenon/features/downloads/domain/models.py` | Move | Download request, mode and result contracts. |
| `xenon/core/download_selection.py` | `xenon/features/downloads/domain/selection.py` | Move | Format/stream selection policy. |
| `xenon/core/download_validation.py` | `xenon/features/downloads/validation/request.py` | Move | URL and format selection request validation. |
| `xenon/core/download_execution_validation.py` | `xenon/features/downloads/validation/execution.py` | Move | Destination and execution checks. |
| `xenon/core/download_output_validation.py` | `xenon/features/downloads/validation/output.py` | Move | Download output media verification. |
| `xenon/engines/download.py` | `xenon/features/downloads/execution/engine.py` | Move | Native download pipeline and orchestration. |
| `xenon/engines/download_media_processor.py` | `xenon/features/downloads/execution/media_processor.py` | Move | Download-specific postprocessing. |
| `xenon/engines/ffmpeg_stream_copy.py` | `xenon/features/downloads/execution/stream_copy.py` | Move | Download-specific FFmpeg stream copy command builder; use the shared media compatibility profiles. |
| `xenon/tools/download_output_transaction.py` | `xenon/features/downloads/execution/output_transaction.py` | Move | Download-specific staging and output transaction. |
| `xenon/engines/ytdlp.py` | `xenon/features/downloads/adapters/ytdlp/engine.py` | Move | Remote extraction/download adapter; currently imports feature URL validation. |
| `xenon/engines/ytdlp_command.py` | `xenon/features/downloads/adapters/ytdlp/command.py` | Move | Feature-specific downloader command construction. |
| `xenon/engines/ytdlp_format_selector.py` | `xenon/features/downloads/adapters/ytdlp/format_selector.py` | Move | Format selector argument generation. |
| `xenon/engines/ytdlp_parser.py` | `xenon/features/downloads/adapters/ytdlp/parser.py` | Move | Remote extraction parsing; preserve input validation. |
| `xenon/engines/ytdlp_process.py` | `xenon/features/downloads/adapters/ytdlp/process.py` | Move | Feature-owned process runner using shared managed-process infrastructure. |
| `xenon/engines/ytdlp_progress.py` | `xenon/features/downloads/adapters/ytdlp/progress.py` | Move | Progress parsing for yt-dlp. |
| `xenon/services/remote_extraction.py` | `xenon/features/downloads/execution/extraction_service.py` | Move | Extraction service currently consumed by downloads; remains the public use-case interface if remote inspection later needs it. |
| `xenon/services/download.py` | `xenon/features/downloads/execution/service.py` | Move | Download task orchestration. |
| `xenon/gui/remote_extraction.py` | `xenon/features/downloads/presentation/extraction_controller.py` | Move | Existing reusable controller used by downloads; preserve its lifecycle and public extraction interface. |
| `xenon/gui/pages/download.py` | `xenon/features/downloads/presentation/page.py` | Split / rewrite | Separate extraction state, selection, submission and results from widget construction. |

## Inspection

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/gui/pages/inspect.py` | `xenon/features/inspection/presentation/page.py` | Rewrite | Preserve existing local inspection and shared probing. If remote inspection is introduced later, use the downloads extraction boundary. |

## Torrents

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/torrent.py` | `xenon/features/torrents/domain/models.py` | Move | Torrent identifiers, selection, request and transfer models; preserve persisted representation. |
| `xenon/core/torrent_validation.py` | `xenon/features/torrents/validation/request.py` | Move | Torrent and magnet validation contract. |
| `xenon/core/torrent_metadata_validation.py` | `xenon/features/torrents/validation/metadata.py` | Move | Torrent metadata/file paths and selection checks. |
| `xenon/core/torrent_destination.py` | `xenon/features/torrents/validation/destination.py` | Move | Destination resolution and path safeguards. |
| `xenon/core/torrent_lifecycle.py` | `xenon/features/torrents/application/lifecycle.py` | Move | Transfer save/restore and shutdown orchestration. |
| `xenon/core/torrent_persistence.py` | `xenon/features/torrents/persistence/store.py` | Move | Keep registry, resume-data and metadata on-disk formats compatible. |
| `xenon/engines/torrent.py` | `xenon/features/torrents/adapters/libtorrent/engine.py` | Move | Keep the native libtorrent adapter intact first; review its private persistence validator dependency after migration. |
| `xenon/engines/torrent_metadata.py` | `xenon/features/torrents/adapters/libtorrent/metadata.py` | Move | Metadata extraction from libtorrent. |
| `xenon/services/torrent.py` | `xenon/features/torrents/application/service.py` | Move | User-facing torrent use cases. |
| `xenon/gui/pages/torrent.py` | `xenon/features/torrents/presentation/page.py` | Rewrite | Transfer list, actions, details and state presentation. |
| `xenon/gui/pages/torrent_import.py` | `xenon/features/torrents/presentation/import_dialog.py` | Rewrite | Preserve file/magnet import, file selection and cancellation behavior. |

## Library

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/library.py` | `xenon/features/library/domain/models.py` | Move | Entries, queries and statistics. |
| `xenon/core/library_scanning.py` | `xenon/features/library/application/scanning.py` | Move | File discovery and scan behavior. |
| `xenon/core/library_persistence.py` | `xenon/features/library/persistence/store.py` | Move | Preserve SQLite schema and query behavior. |
| `xenon/services/library.py` | `xenon/features/library/application/service.py` | Move | Library scan/index/query orchestration through shared media probe. |
| `xenon/gui/pages/library.py` | `xenon/features/library/presentation/page.py` | Rewrite | Search, filtering, actions, scan feedback and empty states. |

## Settings and updates

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/core/settings.py` | `xenon/features/settings/domain/models.py` | Move | Extend with theme preference later using backward-compatible defaults. |
| `xenon/core/settings_persistence.py` | `xenon/features/settings/persistence/store.py` | Move | Preserve existing settings file; add schema handling for theme only during theme milestone. |
| `xenon/services/settings.py` | `xenon/features/settings/application/service.py` | Move | Keep dependency changes deferred until restart; theme changes are a separate live preference. |
| `xenon/gui/pages/settings.py` | `xenon/features/settings/presentation/page.py` | Split / rewrite | Appearance, dependencies and update sections; dedicated actionable restart notice, separate active/saved fields. |
| `xenon/services/application_update.py` | `xenon/features/updates/application/service.py` | Move | Move the verified updater unchanged first; later split manifest verification, transport and staging if warranted. Preserve keys, release schema and old-client upgrade protocol. |
| `xenon/gui/pages/application_update.py` | `xenon/features/updates/presentation/panel.py` | Rewrite | Explicit check, download, verified install and confirmation states. |

## Shell, shared GUI and dashboard

| Current module | Proposed destination | Action | Notes |
|---|---|---|---|
| `xenon/gui/shell.py` | `xenon/gui/shell/window.py` | Split / rewrite | Shell navigation, page hosting, application events, external requests and shutdown; keep platform-specific handling separate. |
| `xenon/gui/navigation.py` | `xenon/gui/shell/navigation.py` | Move | Stable page identities and navigation. |
| `xenon/gui/components/sidebar.py` | `xenon/gui/shell/sidebar.py` | Rewrite | Sentence case navigation and meaningful selected/focus states. |
| `xenon/gui/components/navigation_item.py` | `xenon/gui/shell/navigation_item.py` | Rewrite | Navigation-specific component, not a generic widget. |
| `xenon/gui/components/title_bar.py` | `xenon/gui/shell/title_bar.py` | Rewrite | Public product identity; evaluate native/custom window chrome without breaking window behavior. |
| `xenon/gui/components/status_bar.py` | `xenon/gui/shell/status_bar.py` | Rewrite | Concise readiness/background activity; surface critical notices near relevant workflows. |
| `xenon/gui/components/workspace.py` | `xenon/gui/components/workspace.py` | Rewrite | Shared workspace spacing and content hierarchy. |
| `xenon/gui/components/drop_overlay.py` | `xenon/gui/components/drop_overlay.py` | Rewrite | Keep drag/drop behavior, make valid and invalid targets clear in both themes. |
| `xenon/gui/components/media_details.py` | `xenon/gui/components/media_details.py` | Rewrite | Shared media info view; preserve copy/serialization and stream details. |
| `xenon/gui/components/metric_card.py` | `xenon/gui/components/metric_card.py` | Rewrite | Keep only useful dashboard metrics. |
| `xenon/gui/formatting.py` | `xenon/gui/presentation/formatting.py` | Move | Shared size, time and human-readable values. |
| `xenon/gui/icons.py` | `xenon/gui/icons.py` | Retain | Existing icon resource loading; check icon colors for both themes. |
| `xenon/gui/tree_text.py` | `xenon/gui/presentation/tree_text.py` | Move | Reusable Qt tree serialization. |
| `xenon/gui/platform/windows.py` | `xenon/gui/platform/windows.py` | Retain | Keep native window management until a deliberate chrome change is tested. |
| `xenon/gui/styles/tokens.py` | `xenon/gui/theme/tokens.py` | Rewrite | Semantic role-based light/dark palettes, common typography and spacing. |
| `xenon/gui/styles/stylesheet.py` | `xenon/gui/theme/stylesheet.py` | Rewrite | Generate stylesheet/palette from theme tokens; use shared component styles. |
| `xenon/gui/pages/home.py` | `xenon/gui/dashboard/page.py` | Rewrite | Dashboard summary and shortcuts; no extra feature-domain package for a composition view. |
| `xenon/gui/pages/tasks.py` | `xenon/features/tasks/presentation/page.py` | Rewrite | Job list, progress, cancellation, terminal states and task detail. |
| `xenon/gui/task_presentation.py` | `xenon/features/tasks/presentation/formatting.py` | Move / rewrite | Task status presentation; other screens consume shared status components or formatter rather than copy string logic. |

