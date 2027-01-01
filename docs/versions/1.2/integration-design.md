# Xenon 1.2.0 — cross-feature actions design

Status: full action matrix implemented; native Windows UI acceptance pending. See the [scope](scope.md).

## Existing behavior and goal

Library previously exposed separate Inspect and Convert signals; the shell
registered pages, handled those signals, navigated and supplied the selected local path.
The shared typed request now replaces these two internal signals. The shell
remains the only dispatcher, preserving Library behavior and avoiding direct
feature-view dependencies.

The goal is an explicit handoff that begins a compatible operation with a
local file selected. No hidden jobs, automatic downloads or implicit
destructive edits.

## Handoff contract

- A source feature emits a small typed request: validated local path and
  target operation (Inspect, Convert or Edit; optional originating context
  only if useful to the consumer). No UI widget, executable command,
  remote URL, arbitrary callable or stream configuration in the contract.
- Route through the application/shell composition boundary that already
  owns registration and page navigation. The source feature does not
  construct the destination workspace or depend on its implementation.
- The destination owns loading and validating its input, including probing
  and capability checks. A known file category may determine whether to
  offer an action; extension/category is not proof that the file is valid.
- Revalidate file existence, type, safety and relevant tool availability
  at handoff/operation time. If it no longer exists or cannot be used,
  explain without clearing unrelated active state or submitting a task.
- An action loads the destination input without automatically starting
  conversion or export. Protect unsaved configurations and edits: if
  replacing a different active input would discard changes, ask first.
  Decline keeps the current state; concurrent running tasks remain in
  the shared task manager.
- Only hand off a committed, locally accessible result. Never offer Edit
  or Convert on failed, cancelled, partial or clearly unsupported files.
  Direct downloads of ordinary non-media files retain their normal
  destination/open-folder affordances. Never auto-execute an output.

## Action surfaces

| Source | Actions |
| --- | --- |
| Library available compatible selection | Inspect, Convert, Edit |
| Successful media or compatible direct-file download | Inspect, Convert, Edit |
| Inspect local supported file | Convert, Edit |
| Successful Convert output | Inspect, Edit |
| Successful Edit output | Inspect, Convert |

Implemented in the Inspect/Convert batch:
- Library retains its existing actions (including double-click Inspect).
- Media download results expose Inspect and Convert. Direct-file results use
  conservative shared extension hints: known audio/video may be inspected or
  converted, known probeable images may be inspected, and unknown/non-media
  or ambiguous extensions (including TypeScript/transport-stream .ts) have
  no direct media handoff. The destination still probes actual content.
- Successful inspection exposes Convert when a non-image input has real
  audio or video streams. Completed conversion exposes Inspect output.
- The dispatcher checks local absolute regular paths, excludes direct staging
  and reparse points, and checks the cached media-tool availability before
  changing pages. Busy destinations are left untouched. Inspection remains
  an explicit read-only action; Convert loads and probes but never starts a
  conversion automatically.
- A different existing Convert input triggers the shared confirmation popup
  even if it has not been modified. This intentionally protects configurations
  without trying to infer which changes the user considers important.
  The same input is reopened without resetting its configuration. The file
  and destination state are checked again after confirmation.

Edit handoffs are implemented across the action matrix. Library uses
known timed media metadata, Inspect checks duration, retained codecs,
still-image formats and at most one real video stream, and direct-file
downloads keep conservative extension hints. Committed media download
and conversion results can also offer Edit for supported media suffixes
(including known transport-stream output). Edit re-probes the local file
and performs authoritative validation; no export begins automatically.
The same loaded editor input reopens the workspace without resetting the
timeline. A different input requires confirmation; busy inspections,
exports and configuration dialogs block replacement. Revalidate the
input, editor snapshot and tools after confirmation. Completed editor
exports expose Inspect and Convert only for the verified committed file.
No placeholder buttons or automatic library imports are introduced.

Continue to support Library's current single-file context, view consistency,
and keyboard actions. Multi-selection conversion remains a future batch
processing feature; avoid silently processing only the first selected item.

Exact placement belongs to the UI pass: use existing result actions,
context menus and simple labelled buttons where natural rather than
adding the same action to multiple adjacent surfaces. Opening a file in a
different workspace is not the same as opening it in an external app.
Optional explicit Add to Library may be considered after the core matrix;
do not automatically index all output files as part of this release.

## Implementation and acceptance

1. Inventory existing Library signal and shell handlers, destination
   loading and output result presentations. (Done.)
2. Define the shared request/target contract and a single dispatcher.
   Preserve current Inspect/Convert behavior first, including failures. (Done.)
3. Add output actions for completed downloads and conversions and local
   Inspect handoffs without importing Edit before its implementation. (Done; native UI acceptance pending.)
4. Register Edit and expose its compatible inputs/results. (Done; native UI acceptance pending.)
5. Test valid and invalid actions, stale paths, unsupported categories,
   unsaved input replacement/decline, busy destination, completed output
   verification and no unintended task submissions. Verify context menus,
   keyboard navigation, both themes and packaged Windows behavior.
