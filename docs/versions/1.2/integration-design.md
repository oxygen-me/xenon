# Xenon 1.2.0 — cross-feature actions design

Status: proposed design. See the [scope](scope.md).

## Existing behavior and goal

Library already exposes Inspect and Convert actions through
`inspect_requested` and `convert_requested`; the shell registers pages,
handles those signals, navigates and supplies the selected local path.
Extend this pattern rather than replacing working Library functionality or
making each feature import every other feature's GUI.

The goal is an explicit handoff that begins a compatible operation with a
local file selected. No hidden jobs, automatic downloads or implicit
destructive edits.

## Proposed contract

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

## Expected action surfaces

| Source | Actions |
| --- | --- |
| Library available compatible selection | Inspect, Convert, Edit |
| Successful media or compatible direct-file download | Inspect, Convert, Edit |
| Inspect local supported file | Convert, Edit |
| Successful Convert output | Inspect, Edit |
| Successful Edit output | Inspect, Convert |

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
   loading and output result presentations.
2. Define the shared request/target contract and a single dispatcher.
   Preserve current Inspect/Convert behavior first, including failures.
3. Add output actions for completed downloads and conversions and local
   Inspect handoffs without importing Edit before its implementation.
4. Register Edit and expose its compatible inputs/results when available.
5. Test valid and invalid actions, stale paths, unsupported categories,
   unsaved input replacement/decline, busy destination, completed output
   verification and no unintended task submissions. Verify context menus,
   keyboard navigation, both themes and packaged Windows behavior.
