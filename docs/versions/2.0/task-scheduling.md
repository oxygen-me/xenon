# Xenon 2.0 — task scheduling and batching

Status: required workstream; design and defaults to review before coding.

## User workflows

- Downloads: paste multiple URLs (one per line, with blank lines ignored),
  explicitly choose Media download or Direct file mode; preview valid and
  invalid entries, destinations, and intended defaults before submission.
  For media sources, define how each item's available format is discovered
  and a chosen policy selects a compatible format; report exceptions
  instead of silently selecting unsuitable representations. No hidden
  extraction or download on paste.
- Convert: select several local files, inspect them and apply an explicit
  common output policy. Resolve format/stream compatibility per source,
  report incompatible entries, and reserve distinct output paths. Submit
  one batch without requiring manual reselection or per-file babysitting.
- Library: pass compatible multi-selection to Convert and other explicitly
  supported batch operations; never silently process just the first entry.
- Tasks: a unified queue with individual and batch progress, queued/running/
  cancelling/completed/failed/cancelled distinctions, reorder queued work,
  cancel individual/batch, and explicit retry where safe. Define durable
  history and restart/resume behavior as a separate contract.

## Scheduler

The 1.x Qt TaskManager marked submissions RUNNING before the pool
necessarily began work. The 2.0 scheduler now maintains its own FIFO queue
and admits work only when both resource budgets and a Qt worker slot are
available. Manually registered tasks retain PENDING; submitted operations
use QUEUED until admitted. Keep the worker, cancellation, event and
service contracts where practical. Use immutable
typed job requests and stable job/batch identities. The scheduler—not each
page—owns admission, resource accounting, cancellation and release.

Use a global processing budget plus feature/category limits for direct
network transfers, media transfers/extractions, conversions and editor/
image exports. Account for media post-processing and FFmpeg's per-process
parallelism; do not count an unlimited number of jobs as safe just because
they are not listed as Convert tasks. Avoid letting queued heavy work
starve lightweight probes and UI-critical work. Default conservatively
based on measured Windows behavior; allow explicit bounded increases
(e.g. several simultaneous conversions), not an unbounded worker count.
Determine how changes apply to active/queued work and how per-job FFmpeg
thread and hardware encoder limits interact. No forced termination solely
because the user reduces a limit.

Reserve destinations across queued/running jobs; validate source and
destination identity before execution/publication. Existing non-destructive
staging, explicit overwrite and cancellation semantics remain mandatory.
Individual failures do not destroy other jobs. Any proposed persistent
queue needs versioned records and safe interrupted-job recovery; never
blindly rerun destructive or stale jobs on startup. Keep secrets/signed
URL tokens out of routine logs/history.

GUI and CLI must share the same admission and validation rules. The
[CLI design](cli.md) must resolve profile ownership, IPC and scheduling
before simultaneous GUI/CLI usage is promised.

### Initial configuration contract

The version-2 settings document defines the following integer limits.
These are initial defaults for development and testing, not measured
performance recommendations.

| Preference key | Default | Allowed range |
| --- | ---: | ---: |
| `max_concurrent_downloads` | 2 | 1–16 |
| `max_concurrent_conversions` | 1 | 1–8 |
| `max_concurrent_editor_exports` | 1 | 1–8 |
| `max_concurrent_image_exports` | 1 | 1–8 |
| `max_concurrent_processing` | 1 | 1–8 |

Downloads have a combined category cap; media jobs that require
processing must also respect the shared processing budget. The global
processing budget is an additional cap, not a replacement for the
individual category limits. A category limit may exceed the shared budget;
the scheduler must enforce both. Changing limits should affect new
admissions, not interrupt running jobs. The task manager now enforces these values for submitted media/direct
downloads, conversion and editor exports; the image category is ready for
the future image service. The preferences are loaded at startup; successful
settings changes immediately alter admission without interrupting active
work. Settings → Tasks exposes all five limits with explicit Save limits,
Revert edits and Restore defaults actions. Settings and onboarding can
also prepare a hardware-specific recommended preset; all defaults and
bounds remain subject to Windows testing.

### Hardware-based recommended limits

These are advisory starting presets, not benchmarked optimal limits nor
a dynamic resource-control mechanism. Use Python's process logical CPU
count (system count if unavailable) and Windows usable physical RAM from
`GlobalMemoryStatusEx`. Using total physical memory rather than current
free memory avoids changing recommendations depending on which apps are
open. All measurements stay local, and no hardware inventory is saved.
Both CPU and memory must qualify for a higher tier; the thresholds allow
for hardware-reserved memory.

| Minimum logical processors | Minimum usable RAM | Downloads | Total processing |
| ---: | ---: | ---: | ---: |
| 16 | 28 GiB | 6 | 3 |
| 8 | 14 GiB | 4 | 2 |
| 4 | 7 GiB | 3 | 1 |
| Otherwise / incomplete detection | — | 2 | 1 |

Known single-logical-processor systems or systems with less than 4 GiB
usable RAM get one download and one processing job, even if the other
measurement is unknown. Per-category conversion limits equal the
recommended total processing limit; editor and image limits are capped
at two. Even high-end systems recommend at most three processing jobs
because FFmpeg processes can already use many internal threads, and
logical processor count does not measure CPU speed, GPU encoder capacity,
disk bandwidth, or actual job cost. Manual bounded limits remain available.

Fresh setup proposes the preset, upgrades preserve existing choices
unless selected, and Settings → Tasks → Use recommended prepares a draft
without saving. Restore defaults still selects the fixed baseline above.
Neither probing hardware nor opening settings alters saved preferences.
The actual Windows API call and performance tiers must be verified on
representative systems; no benchmark result is claimed.

Media transfers are conservatively charged against both the download cap
and processing budget for their entire operation, not just post-processing.
Local inspection probes, remote extraction, and general background
operations each have an independent two-slot auxiliary cap; the default
pool budget accommodates these lanes as well as the configured limits.
Explicit thread caps still bound all admissions. Blocked jobs do not
prevent eligible work in other categories from starting; ordering remains
FIFO among eligible jobs. Resources are retained through worker completion
and released before the next eligible admission.

Queued cancellation never invokes the operation. It produces one terminal
event and one worker-release event (discarding its prepared worker), and
shutdown freezes admission before cancelling all queued/running jobs.
Queue reordering and durable history/resume are subsequent work, as is finer-grained post-processing
accounting. Existing independent torrent and preview infrastructure is
not governed by these limits.

### Batch submission and file safety checkpoint

Conversion, media download and direct download services expose typed
multi-item submission methods. A batch has a stable ID and ordered member
IDs (1–256 jobs); all requests are structurally validated and file claims
acquired before any member is registered or admitted. Existing
destinations require explicit overwrite consent for batch submissions.
An invalid request or conflicting claim rejects the entire submission.
A failure after admission affects only that member.

Single and batch jobs share exclusive output reservations across Convert,
Downloads and Edit. Paths are matched conservatively using canonical
case-insensitive entry names and available directory/file identities
(including existing hard-link aliases). Conversion and editor sources are
shared read reservations: several jobs may read the same source, but no
submitted job may target it as an output. Source and destination snapshots
are checked again immediately before the worker calls its engine; a changed
file fails that job without entering the engine. Conversion and media
download staging transactions also recheck their captured identities
before publishing. These are in-process reservations and best-effort
filesystem identity checks, not OS-level locks against external programs.
Direct and editor transactions retain their own publication checks.

Batch cancellation freezes admission while it requests cancellation
for all remaining members. In-memory summaries count each state, including
terminal members removed from the Tasks page, until the last member is
removed. No percentage is fabricated from unknown job durations or sizes.
No queue is persisted or rerun after restart in this checkpoint. The
next submission UI must preview and resolve compatibility per item,
expose conflicts and explicit overwrite choices before submitting, and
keep existing single-item workflows available.

## Batch-specific decisions

- Validate initial limits and defaults; determine fairness, priority, and
  separate limits for extraction and post-processing if needed.
- UI for batch editing, per-file exceptions, output naming and reusable
  presets; default media-format policy.
- What pause/resume means per engine; only expose when supported.
- Queue persistence, bounded task history and explicit retry rules.
- Aggregate progress when sizes/durations are unknown, worker cancellation,
  exit/restart behavior and concurrency tests on modest computers.

### Direct download batch workspace

Direct file downloads now offer independent Single file and Batch modes.
Batch mode accepts up to 256 nonempty URL lines and one output folder.
Review is local-only: editable proposed filenames are derived from URL
paths, invalid links and duplicate destinations are flagged, and rows
can be explicitly excluded. Unencrypted HTTP and replacement of existing
files require separate per-row consent. A changed replacement destination
invalidates consent; reviewed claims are compared again during atomic
admission. Retained partials are not implicitly resumed or discarded;
use Single file recovery or choose a different filename.

Submitting a batch registers all included, valid rows or none of them.
The panel shows per-member status and known progress, an aggregate count
of finished jobs (not a byte percentage), and whole-batch cancellation.
Individual jobs remain available in Tasks. Switching modes preserves the
current draft and does not cancel either workflow. Drafts and batch
summaries are session-only; review again to start another batch. The
existing single-file recovery and saved-file handoff remain unchanged.

### Media download batch workspace

Media download now has separate Single media and Batch modes, independent
of the Direct file workspace. Batch inspection starts only on **Inspect
links**, never on paste. Up to 256 nonempty lines are shown in order;
invalid URLs are kept visible without making extraction requests. The
metadata-only inspection batch uses the scheduler's remote-extraction
lane. Cancel inspection stops queued and running work, and Retry
unresolved reuses successful metadata without inspecting it again.
Transient inspection tasks are released after copying their results; the
actual download tasks remain in Tasks.

The batch has a common content mode, default output container and output
directory. Each row resolves its own compatible format IDs using the
existing stream-copy selection policy; known DRM-protected formats are
excluded from automatic batch selection. No transcoding or silent
container substitution is introduced. Filenames are proposed from titles,
and editable including the extension so a row can use another compatible
container. Changing the global output policy reapplies the default
extension and clears replacement consent. Hover on the format cell to see
the selected IDs, quality, size when known, and merge/remux requirements.

Uninspected, incompatible, duplicate and reserved outputs prevent
submission unless resolved or explicitly excluded. Existing files require
per-row replacement consent bound to the reviewed destination snapshot.
The actual batch submits concrete selected IDs and reviewed destinations
atomically; execution revalidates them using the existing engine. Mode
switches do not cancel inspection or downloads. The panel displays
per-job state and completed-job counts; whole-batch cancellation and
individual Tasks cancellation use the same scheduler. Drafts and results
are in-memory; detailed manual stream selection remains in Single media.

### Batch conversion workspace

Convert now has independent Single file and Batch modes. Add files or
drop multiple local files to build a draft of up to 256 distinct paths;
a multi-file drop switches to Batch, and a drop while Batch is selected
adds to that list. Adding files does not start processing. Inspect files
uses the bounded local-probe lane with shared input reservations. Failed
or cancelled inspections can be retried without reprobe of successful,
unchanged sources. Source claims are captured before inspection, compared
when its worker releases and at review, and compared again during atomic
conversion admission. A changed source must be inspected again.

Choose one installed output container and either the source folders or a
shared output folder. Video, audio and subtitle policies independently
offer Automatic (copy compatible streams, otherwise use the recommended
installed encoder), Copy, Discard, or a compatible installed encoder.
Absent stream categories are omitted. Unsupported categories visibly
use Discard; the row's stream plan shows which existing streams are
copied, encoded or discarded. Codec-specific options remain in Single
file mode. Output names default to `.converted` plus the chosen
extension and can be edited per row; the extension must match the common
container. Output conflicts, incompatible stream choices, missing inputs
and stale source or destination claims are blocked. An output cannot
refer to any listed input, including an excluded entry.

Once every selected row is ready, Convert batch submits the complete
reviewed request set with source and destination snapshots. The shared
conversion and processing caps govern concurrency; the panel shows
actual per-member status and aggregate completed-job counts. Cancel batch
requests cancellation of every remaining member. Switching modes leaves
both workflows independent. Transient probe tasks are removed on release;
conversion tasks and their outcomes remain in Tasks. Adding files after
completion starts a new draft.

### Library batch handoff

Select multiple indexed audio/video files with usable metadata in List,
Details or Grid to reveal Convert batch, also available in the selection
menu. The whole selection is required: marked-missing files, unsupported
or uninspected entries, and selections over 256 files block the action.
A stale selection or a file that disappears before dispatch is rejected
without navigating. The shell validates every path and tool availability
before appending the selection in Library display order to the current
Convert batch draft. Existing draft paths are deduplicated. An active
batch or a selection exceeding remaining draft capacity rejects the
whole handoff; no partial additions are made. A completed batch can be
replaced by a new draft. Neither inspection nor conversion is started
implicitly. The single-file configuration remains independent, and
single-file handoffs reveal Single file mode. Inspect and Edit remain
single-selection actions.


### Unified Tasks workspace

The Tasks tree now groups batch members under an expandable parent with
the original batch name, overall status and number of finished jobs.
Standalone operations continue to appear as individual top-level rows.
Groups retain submission order, stable row identity and user expansion
state during task updates. The selected batch's progress bar counts
terminal jobs, not bytes, frames or an average of member percentages.
Completed, failed and cancelled outcomes are separately identified; a
finished batch is not necessarily a successful one. Per-member percentages,
errors and cancellation remain available on individual child rows.

Filters apply to retained individual records, with a batch header shown
when at least one member matches. Header and selection summaries always
describe the entire original batch, including previously cleared members.
The page-wide active/finished counters count retained tasks only, without
double-counting group headers. Cancel batch requests cancellation through
the scheduler's atomic batch cancellation method, including members hidden
by the filter. Remove batch records is available after every retained
member has finished and released its worker, and only removes records.
Clear finished and individual removal can clear terminal members from
an active batch without discarding its historical outcome counts. The last
removed member also removes its group. Batch and task records remain
session-only. Replaying or retrying submitted operations is not implied
by this UI; a safe retry requires a fresh review of the original request
and current source/destination claims.
