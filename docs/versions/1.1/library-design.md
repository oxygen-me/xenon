# Xenon 1.1 — Library design

Status: implementation specification for the [1.1 scope](scope.md).
Preserve the feature ownership and platform boundaries of the
[1.0 architecture](../1.0/architecture.md).

## Catalog and import rules

The catalog is a flat set of indexed entries identified by their canonical,
case-insensitive Windows path key. It is not a folder tree. A location is a
search/filter attribute, not another level of navigation.

- Retain the library's SQLite storage, background import/refresh task
  orchestration, metadata reconciliation, duplicate handling and missing-file
  status. Existing library entries and canonical path keys are retained on
  upgrade; categories are derived from existing paths and metadata, so the
  initial implementation retains schema version 1. Later schema migrations,
  if needed, must be transactional and tested against a real version-1
  database. Do not silently recreate an incompatible
  or invalid database.
- Explicitly selected regular local files can enter the catalog regardless of
  their extension. Importing other files does not grant any permission to
  execute them, load a DLL, or open them using a shell handler.
- A folder import recursively includes recognized media by default (including
  supported still-image formats). Offer an explicit "Include non-media files"
  checkbox, initially unchecked, to index ordinary files of other types.
  Apply the same rule to dropped folders, and treat dropped individual files
  as explicit imports. Do not silently broaden a folder import.
- Keep existing local-path, reparse-point, regular-file, duplicate and
  changed-during-probe protections. Surface unreadable paths, probing failures
  and partial results without blocking the catalog or hiding errors.
- Known non-media files get filesystem metadata only: absolute path, filename,
  extension, size and modification time. Do not pass known non-media files to
  FFprobe. Unfamiliar explicit files can be indexed safely with basic metadata;
  probing failures for recognized media must not be conflated with successful
  inspection or a missing file.
  Ambiguous extensions such as `.ts` can receive a basic unknown-file record
  on explicit or opt-in mixed-folder imports if probing fails.
- Recognize media using a maintained extension mapping and successfully probed
  stream metadata when available. An attached picture alone does not make an
  audio file a video. Still images remain a separate category even if a media
  backend represents them as a video stream. Gate media actions on actual
  inspection/conversion support; a category icon or extension is not proof
  that an operation can succeed.
- Maintain missing-file status independently of category and technical
  metadata. Refresh updates existing records and reconciles missing files;
  it is not continuous discovery of new files in previously imported folders.

Categories are audio, video, image, subtitle, document, code, archive,
binary/system and other/unknown. This list is intentionally extensible. A
media file can have unknown duration, codec or dimensions; missing technical
values must not turn into zero values or make the entry unusable.

## Query and presentation state

Use one validated query and one ordered result set. Extend the current
`LibraryQuery` and parameterized database query rather than giving each view
its own filters or relying on formatted text for numeric comparisons.

- Text: case-insensitive matching across filename/full path and existing
  format and codec fields. Normalize slash direction for path search.
  E.g., `Downloads/Matroska` matches an indexed
  `C:\Users\Example\Downloads\Matroska\hello.mkv`.
- Filter by category, extension, location/path, codec, availability (including
  missing), file-size bounds, duration bounds and modification-date bounds.
  Location matching respects folder boundaries when used as a directory
  filter; text search remains substring matching. The advanced location
  field accepts an absolute local Windows folder (including a drive root)
  and matches its indexed descendants, even if the folder is currently missing.
  Extension and codec fields accept comma-separated literal values.
- Size inputs support decimal values with B, KB/MB/GB/TB, or KiB/MiB/GiB/TiB
  units (MiB when omitted). Duration accepts seconds or m:ss/h:mm:ss.
  Modification dates are inclusive local calendar dates (YYYY-MM-DD), not
  UTC day boundaries. Blank range bounds are unrestricted.
- Combine different active filters with AND. Multiple choices in one
  categorical filter, where exposed, match any selected value. Validate range
  limits and exclude unknown numeric/date values from an active range rather
  than treating them as zero.
- Maintain stable sort order by name, path/location, size, duration and
  modification date, with explicit ascending/descending selection and a
  deterministic canonical-path tie-breaker. Unknown values sort last.
  Category/extension sorting can use the same model when needed.
- Keep search and common category controls visible; expose less frequently
  used filters through an advanced control, show when filters are active,
  and provide one reset. Debounce text changes and avoid obsolete results
  replacing newer ones if query work is asynchronous.
- Report result count and collection statistics using consistent meanings.
  Distinguish empty catalog, no matches, indexing, missing files and errors.

## Model/view and workflow

Replace the item-per-entry QTreeWidget approach with a shared Qt item model
over library results (e.g. a QAbstractTableModel), not separate copies of
the catalog in each view. Keep domain records independent of Qt. The
presentation layer owns view state, roles, formatting, selection restoration
and themed rendering. The store owns queries; the service owns file indexing
and validation.

| View | Presentation | Default visual asset |
| --- | --- | --- |
| List | Compact single-line rows: icon, filename and concise secondary metadata where space permits | Category icon |
| Details | Resizable/reorderable table, name, category/format, duration, size, modified date, availability, path and optional technical codecs/dimensions | Category icon |
| Grid | Uniform, responsive multi-column tiles with large category glyph or optional preview, filename, format label and concise metadata | Category icon or Grid preview |

Start with List for new or invalid preferences. Switching modes preserves
the selected path keys, query, sort and action state. When data refreshes or
filters change, preserve selection for entries still visible and clear it
for entries removed or excluded. Use canonical path keys instead of row
positions to avoid acting on stale selections. Keep selection handling
consistent for keyboard, mouse, Ctrl and Shift multi-selection. Avoid a
separate QWidget per file and never scan/probe files merely to display them.

The available vertical space should belong primarily to the file view;
avoid nesting the view in a second competing scroll area. Keep selection
details and actions compact and accessible at minimum supported window size.
The exact layout and category palette will be refined during implementation
and Windows visual verification, not fixed in this document.

### Actions

- **Inspect / Convert:** a single compatible available media file, delegated
  to the current shell/service workflows after revalidating the source.
  Unsupported images and non-media files do not get conversion actions.
  Double-click an inspectable item to inspect; other items do not execute.
- **Show in folder:** reveal the validated local file in its containing folder,
  not open the file with its default handler. Report missing/unavailable files.
- **Copy path:** copy selected path(s) as text, including missing entries.
- **Remove from library:** explicit catalog-only removal with the existing
  confirmation and safety behavior, including multiple entries. No
  filesystem deletion. The shared trash icon may be used only with the explicit
  catalog-removal label and confirmation.
- Preserve file/folder selection, drag and drop, refresh, indexing progress,
  task cancellation and feedback. Disable conflicting mutations during
  indexing as appropriate without losing the current view or query.

## Preferences

Persist Library-specific preferences in a separate versioned document under
the existing per-user Xenon data directory, using atomic writes and validated
defaults. Do not alter the strict legacy dependency or appearance documents
or mix presentation state into media records.

Persist view mode (List default), thumbnail preference (off default), detail
column visibility/order/width and sort field/direction. Keep transient query
text, filters and selection in session state. Apply/recover individual
settings predictably if a preference is missing or invalid; a preference
failure must not prevent catalog access or corrupt the catalog.

## Semantic icons

Use bundled Lucide SVGs with the current icon loader and semantic
Light/Dark color roles. Use standalone, readily distinguishable category
glyphs: waveform for audio, clapperboard for video, picture for images and
so on, rather than the same file outline containing tiny symbols. Reserve
the generic file outline for other/unknown entries.

Resolve a category from the extension and inspected media classification,
not from an installed application's executable or file shell-handler icon.
Keep the category shape recognizable independently of color.
Selected/disabled rendering and missing status remain accessible. Use the
actual extension as an optional rendered format label in Grid, including
unfamiliar extensions, rather than maintaining extensions as SVG assets or
adding technology/brand logos. At smaller sizes, the category icon and
filename convey identity. Missing or unknown items always have a fallback.

### Asset manifest

Save original Lucide SVGs in `xenon/assets/icons/lucide/` using the semantic
filenames below, retaining `currentColor`, 24px view box, and default stroke.
Xenon supplies colors and rendered sizes. Keep existing Lucide license
notices.

| Lucide source | Save as | Purpose |
| --- | --- | --- |
| [audio-lines](https://lucide.dev/icons/audio-lines) | `audio.svg` | Audio |
| [clapperboard](https://lucide.dev/icons/clapperboard) | `video.svg` | Video |
| [image](https://lucide.dev/icons/image) | `image.svg` | Image |
| [captions](https://lucide.dev/icons/captions) | `subtitle.svg` | Subtitle |
| [notebook-text](https://lucide.dev/icons/notebook-text) | `document.svg` | Document |
| [code-xml](https://lucide.dev/icons/code-xml) | `code.svg` | Code |
| [archive](https://lucide.dev/icons/archive) | `archive.svg` | Archive |
| [binary](https://lucide.dev/icons/binary) | `binary.svg` | Executable, library binary, system file |
| [file](https://lucide.dev/icons/file) | `file.svg` | Other/unknown |
| [list](https://lucide.dev/icons/list) | `view-list.svg` | List view |
| [table](https://lucide.dev/icons/table) | `view-details.svg` | Details view |
| [grid-2x2](https://lucide.dev/icons/grid-2x2) | `view-grid.svg` | Grid view |
| [copy](https://lucide.dev/icons/copy) | `copy.svg` | Copy path |
| [list-filter](https://lucide.dev/icons/list-filter) | `filter.svg` | Filter |
| [arrow-down-up](https://lucide.dev/icons/arrow-down-up) | `sort.svg` | Sort |
| [trash](https://lucide.dev/icons/trash) | `delete.svg` | Remove from library (not delete) |

Reuse the existing `library.svg` (folder-open) for Show in folder and
`convert.svg` (refresh-cw) for Refresh. No duplicate assets are needed.
Also reuse `add.svg`, `search.svg`, `inspect.svg`, `convert.svg`, `more.svg`
and other common shell assets where appropriate. Prefer visible action labels
or accessible names and tooltips; icons alone must not be the only explanation
of ambiguous controls.

## Optional Grid thumbnails

The view preference controls generation and rendering. List and Details
never request or show thumbnails; Grid with thumbnails disabled only uses
category icons and labels. Leaving Grid, disabling previews, changing query
or closing the app cancels or deprioritizes no-longer-needed generation;
completed valid cache entries remain reusable.

The persistent **Show media thumbnails** checkbox appears only in Grid.
Enabled Grid tiles reserve a consistent, aspect-ratio-preserving preview area.
The implementation starts with two workers, up to 128 visible entries,
256 × 160 pixel preview bounds, and a disposable `library-thumbnails/`
cache limited to 128 MiB and 1,024 files. Still image decoding supports
common raster formats; unsupported files retain their semantic icons.

- Generate previews only for visible Grid entries and, if useful, a small
  bounded adjacent prefetch window. Deduplicate jobs and limit concurrency.
  Keep tasks, GUI interaction and shutdown responsive.
- For video use a representative local frame through the existing managed
  FFmpeg path. For audio use embedded album artwork when present. For still
  images use bounded local decoding of supported image types. Do not fetch
  images or artwork from network sources or decode arbitrary non-media files.
  Use existing runtime dependencies and process safety/cancellation contracts.
- Bound preview dimensions and decoding work; deliver rendered pixmaps on
  the GUI thread. Cache locally under the per-user data directory, with bounded
  memory and disk sizes and eviction. Exact limits and dimensions are
  implementation-tuned against measured Windows behavior; no unbounded jobs
  or cache permitted.
- Cache keys include canonical source path, size, modification time and preview
  recipe/version. Verify the current source before and after generation;
  reject stale results, invalidate changed sources, and never display a
  preview from a different entry. Missing records show the missing indicator
  and category icon rather than a misleading old preview.
- When a preview is missing, unsupported, cancelled, invalid, or the managed
  tool unavailable, show the category icon. Avoid retry loops; retry on a
  relevant source/tool change or explicit refresh.
- Preview caches are disposable derived data, not part of the authoritative
  library index. Failure to read/write the cache must not prevent import or
  use of the catalog.

## Regression and acceptance testing

Add focused tests in `tests/features/library/` for category resolution,
import/refresh policy, query validation and combinations, unchanged databases
and migration, preference recovery, shared model roles and stable selection,
enabled actions, icon assets, Grid-only preview gating, cache bounds,
deduplication, stale jobs, missing file fallback and safe shutdown.
Update existing presentation tests to exercise user behaviors rather than
asserting obsolete QTreeWidget internals; keep backend and native safety
regressions.

Verify on Windows with a mixed folder (representative audio/video/image,
document/code, DLL or unknown file, unavailable files and duplicate names),
the old 1.0 database, both themes, several window/scale sizes and a library
large enough to expose scrolling/search latency. Test each view with sorting,
filters, keyboard navigation, multiple selection and the thumbnail setting.
Test missing FFmpeg/FFprobe, cancellation, reboot/relaunch and packaged
operation; preserve the existing [Windows release checks](../../../packaging/windows/RELEASE_CHECKLIST.md).
