# Xenon 2.0 — preferences, Settings and startup

Status: Settings navigation/search, scheduling, appearance, dependency catalogue
default output folders, one-time onboarding and startup splash implemented.

## Configuration

Xenon 1.2 has version-1 strict JSON settings (dependency paths), a separate
versioned appearance store, and feature-specific persistent preferences.
Inventory all stores and invariants, then define versioned, validated
schemas for the expanded preferences. Reuse atomic writes, bounded reads,
backup and recoverability. Define stable setting keys, types, defaults,
allowed ranges, scope, validation, description/search terms and whether
a change is live or requires restart. GUI, onboarding and CLI should use
the same application-level contracts; no widget-specific file writes.

Organize General/startup/update preferences, Appearance (theme, accent,
animations, reduced motion), directories, Downloads, Convert, Edit,
Images, Library, Tasks/concurrency, dependencies and About/diagnostics.
Determine which feature controls are persistent defaults vs per-job
settings vs separate workflow/state records. Individual and category
resets must be explicit. Don't reset preferences merely because a page
is constructed or a newer version is installed.

### Initial schema checkpoint

`settings.json` schema 2 adds a typed `scheduling` section, while
preserving the existing dependency path fields. Schema 1 remains readable:
missing scheduling preferences use defaults in memory, and opening the
app does not rewrite a legacy file. On the first successful settings save,
a byte-for-byte `settings.json.v1-*.bak` is retained before atomically
publishing schema 2. Invalid or unsupported documents remain protected
until explicit recovery. Older clients cannot read schema 2; restore the
backup (with Xenon closed) if testing a downgrade. Appearance and other
feature stores are unchanged at this checkpoint.

Scheduling preferences are live in the settings service after successful
persistence; existing dependency locators still require restart. Saving
or resetting dependency paths does not change scheduling preferences.
The scheduler now consumes these preferences at startup and after
successful saves; Settings exposes every scheduling limit in the Tasks category.
No automatic onboarding reset occurs in this checkpoint.

## Settings

Ground-up presentation with an overarching search bar that finds setting
names, descriptions, synonyms and categories, not just page titles.
Results navigate to the actual control and retain meaningful grouping.
Validate user input near the setting, distinguish applied vs saved/restart
required state, support keyboard navigation and clear reset affordances.

### Settings navigation and scheduling checkpoint

The initial categorized workspace exposes Appearance, Tasks, Dependencies
and Updates when their services are available. The fixed search field
matches setting names, descriptions, category names and synonyms across
all categories, ignoring case and punctuation. Results filter the existing
controls in their original sections, rather than duplicating editors;
searching for a custom path expands the path editor. Clearing search
returns to the selected category. Update handoffs select Updates directly.

Tasks exposes all five bounded scheduling preferences using the same
bounds as the validated schema. Save limits persists all task-limit edits
together and applies them to the live scheduler immediately. Revert edits
reloads the most recently saved limits; Restore defaults prepares a draft
without saving. An external scheduling change refreshes a clean editor but
does not silently replace an unsaved draft; conflicting drafts must be
reverted before being saved. Lowering limits permits running jobs to
finish and limits subsequent admission. For example, to allow five
simultaneous conversions, both the conversion and total processing limits
must be at least five; other processing jobs share that total.

Scheduling edits remain independent of custom tool-path edits and theme
changes. Configuration recovery and restart notices remain available
regardless of the selected category. This checkpoint does not change the
schema or default values, and retains the existing dependency/update
workflows. Additional preferences, visual refinement, onboarding and the
managed dependency catalogue are subsequent work.

### Appearance schema and accent checkpoint

`appearance.json` schema 2 contains `theme` (`light` or `dark`) and
`accent` (null for the current theme's built-in palette, or an opaque
six-digit RGB hex string). Default is dark with no override. Legacy
schema 1 loads without any write and preserves its theme. The first
explicit appearance change retains a byte-for-byte
`appearance.json.v1-*.bak` before atomically publishing schema 2.
Invalid documents use default appearance at startup without being
modified; explicit recovery through an appearance choice backs up the
original readable document first. A failed save leaves the current
appearance and other settings intact. Older clients require the legacy
backup for downgrade testing.

Settings → Appearance exposes a color picker, chosen-color hex value,
contrast-adjusted swatch and Use default action. Accepting a choice saves
and applies it immediately; cancelling does not save. The chosen seed is
preserved across Light/Dark switches; resetting only the accent preserves
the theme. Neither operation commits outstanding tool-path or task-limit
edits. Native Qt palette, stylesheet and themed icons are refreshed
through the existing live-theme pathway, including hidden pages.
Motion preferences will be exposed alongside working animation behavior
rather than as dormant controls.

## Default output directory checkpoint

`settings.json` schema 3 adds a `directories` object with
`download_directory` and `export_directory`. Each is null or a validated
absolute local Windows folder path. Null preserves existing behavior:
the system Downloads folder for media/direct downloads, download batches
and torrent registration; source folders for single and batch conversion
and editor exports. Schema 1 and 2 still load without rewriting the file.
The first explicit save backs up the original version before atomically
publishing schema 3. Unsupported, malformed and invalid documents remain
protected. The version-specific backup is required when downgrading to an
older client.

Settings → Directories exposes both folder preferences with searchable
rows, browsing, Save folders, Revert edits and Restore defaults. They are
restart-bound launch defaults, not automatic destinations for every new
job. Saving one category does not commit another category's unsaved draft,
and the restart action remains disabled while drafts are unsaved. Resetting
folders leaves scheduling, dependency paths and appearance unchanged.

A custom download folder seeds all four download forms and the torrent
registration dialog. A custom export folder seeds single conversion
suggestions (including collision avoidance), shared-folder batch conversion
and the editor export dialog. The future Images workspace should reuse this
export preference. All workflows retain their own per-operation overrides,
validation, confirmation and overwrite behavior. A folder preference does
not create directories, modify existing jobs or move files; missing or
unusable destinations are handled by the normal job validation. Keep
existing preference documents and load them before the future onboarding
dialog so its choices use this same schema.

## First-run and 2.0 upgrade onboarding

Fresh users and profiles upgrading to 2.0 should get a concise, one-time
welcome and preference setup. Establish theme/accent, relevant default
directories, managed dependency choices and sensible scheduling defaults.
Prepopulate valid existing choices where possible; allow deliberate use
of refreshed defaults. Back up prior preference documents before any
migration/reset; do not delete the library, transfers, retained partials,
media, download destinations, custom installed tools or legacy backups.
Preserve the permanent legacy profile migration even for users who skip
directly from older clients. Handle interruption/decline safely and record
onboarding completion only after a successful configuration commit.
Do not prompt on every normal startup.

The onboarding must be skippable or use valid defaults; optional managed
tools require consent before downloading. Provide a later settings path
to change any onboarding choice, not a separate permanent preference
store. Decide exact screen count and wording in UI design review.

### Onboarding checkpoint

Setup runs under primary profile ownership, after permanent legacy migration
and managed-tool recovery but before stateful services, locators, or shell
construction. Secondary launches never show setup. The first screen prefills
valid appearance and output folders; the second offers optional managed
FFmpeg/FFprobe and yt-dlp downloads and a hardware-based scheduling preset.
Theme and accent choices preview the actual application palette immediately,
including the second screen and native color picker; the preview is temporary
until completion and is restored on dismissal or skip. The accent button
shows a contrast-adjusted swatch and an explicit Change action; Reset to
default appears only for a custom accent. Use setup defaults prepares a
draft including the recommended task limits without changing custom dependency
paths. Existing valid preferences are preserved unless explicitly changed. Damaged or
unsupported preferences are protected and their affected controls disabled;
recover them in Settings. No library or transfer state is reset.

`onboarding.json` has schema 1, setup generation 2, and a status of completed or
skipped. The generation is independent of patch versions. A valid record at
generation 2 or later suppresses setup; unreadable or unknown records are
retained and logged, not overwritten. Skip records completion without writing
either preference document. Dismissing the dialog without a decision exits
startup and leaves setup pending. Finishing saves only changed preference
documents through the existing stores; preflight checks detect changed
documents and byte-for-byte onboarding backups precede publication. Write
failures attempt to restore already-published preferences before reporting
failure. The completion record is published last. These are atomic individual
files, not a cross-file crash-atomic transaction: abrupt termination during
publication can leave a valid partial preference change, but the absent
completion record allows another setup attempt with those choices prefilled,
and the retained backups allow recovery.

The scheduling recommendation uses the current process's logical processor
count (system count if unavailable) and Windows usable physical RAM, not
transient free RAM. It performs no benchmarking, subprocesses, downloads,
network calls or hardware-data persistence. Fresh profiles have the
recommended-limits choice checked; upgrade profiles preserve their existing
limits unless the user selects it. The detected capacity and recommended
download/processing limits are visible on the second screen. Detection
failure uses the conservative baseline or a known constrained-system
preset. Settings → Tasks also exposes the same recommendation as an
explicit draft action, separate from Restore defaults; Save limits activates
it. The existing schema, default values and scheduler bounds are unchanged.
See [task scheduling](task-scheduling.md) for the preset thresholds.

Optional managed tools are unchecked by default. Existing managed installs,
pending lifecycle operations, configured overrides and protected dependency
preferences are excluded. The chosen tools start sequentially through the
normal managed catalogue and task manager once the shell is visible. There is
no second consent dialog. The existing dependency progress, cancellation,
errors and restart notice remain available; cancelling an installation
skips the remaining setup queue. The dependency view is opened unless the
initial launch was an external file/link handoff. A failed or interrupted
installation can be retried in Settings; setup itself is not repeated and
no unconsented downloads resume on later startups.

## Splash

Show a consistent branded startup surface only while useful work is
actually occurring, without fake percentage or artificial delay. Keep
startup responsive and use determinate feedback only for measured work.
Preserve required migration prompts and error states, secondary-launch
forwarding and profile ownership. Onboarding occurs after applicable
profile migration and safe initialization. Splash disappears before
interactive setup/shell content, with no duplicate top-level windows or
unexpected focus stealing. Measure time to useful UI; a splash must not
hide a regression in startup.


### Splash checkpoint

The primary client displays a non-interactive 480 × 270 logical-pixel
splash after profile ownership is established. The permanent legacy
migration prompt retains its own consent and progress UI; secondary
launches and profile acquisition failures never flash a splash. The user
artwork remains the master at `packaging/windows/artwork/splash.png`;
the PyInstaller spec copies it into `xenon/assets`, and bundle verification
requires it. Source checkouts read the master directly. If the artwork
cannot load, a plain dark backdrop is used. Art is center-cropped without
stretching, the original white SVG wordmark is rendered at native DPI,
and the version is taken from metadata. The splash remains dark under
either theme and does not adopt custom accents.

The status and thin progress track reflect completed startup groups:
managed dependency recovery, preferences, media initialization, library
opening, media workflows, transfer restoration, workspace construction
and the local launch server. Equal progress segments count completed groups,
not elapsed time, bytes, or estimated completion. No timer, minimum
display duration, artificial progress, or forced 100% hold is used. Stage
changes paint before the next synchronous group and pump Qt paint events
without accepting user input or socket activity. Long individual service
constructors still run on the owning thread; this checkpoint is not a
fully asynchronous startup refactor. Debug logging records actual splash
visibility time, excluding onboarding interaction.

The splash hides only when onboarding actually needs a dialog, resumes
when startup continues, and is dismissed before shell presentation,
startup warnings, cancellation or an initialization exception. Background
managed installs and update checks retain their existing post-shell
behavior. Verify actual startup visibility, timing and error handoff on
Windows source and frozen builds; fast startups may show the splash for
only a fraction of a second.
