# Xenon 2.0 — command-line interface

Status: headless entry point, exclusive profile ownership, local
inspection, single/batch conversion and single/batch direct HTTP(S)
downloads, remote inspection and single/batch media downloads implemented.
The Windows build includes a separate console executable; native bundle and
installer acceptance remain. The GUI entry point and file association
handling are unchanged.

Provide a real console entry point (a separate packaged
`xenon-cli.exe`) with help/version, documented argument and exit-code
contracts, noninteractive validated output and Ctrl+C cancellation.
Keep the current GUI executable and shell association contract compatible.
Do not require users to open GUI dialogs for ordinary CLI jobs.

Initial command families: inspect local media (including machine-readable
JSON), convert one or several local files with explicit destination/
configuration, direct/media download of authorized user-supplied URLs
(including a file/list of URLs), and task/batch status/cancellation where
supported. Define configuration/preset and dependency inspection commands
according to the application services. Do not promise full parity with
every GUI operation in the first CLI version.

Use typed requests and shared application services, task scheduling,
capabilities, settings and publication/collision validation. Parse data,
not arbitrary shell commands; quote/validate paths, reject invalid
requests and ambiguous destination rules. No silent overwrite or
dependency installation. Keep JSON stdout separate from progress and
diagnostic stderr; redact sensitive URLs/tokens. Specify exit behavior for
validation errors, partial batch success, cancellation and execution
failure. Test literal spaces, Unicode, noninteractive piping and paths.

Resolve whether CLI submits to a running primary's scheduler through a
bounded local IPC contract or runs with independent ownership when no
primary exists. Never allow two processes to concurrently mutate the same
profile/queue or bypass global resource limits. Preserve the permanent
profile lock, legacy migration and launch forwarding; do not turn the
existing external association server into an arbitrary command bridge.
Verify an actual frozen console executable, exit codes and cleanup
alongside GUI and installer acceptance.


## Initial checkpoint — headless inspection

Source checkout:

```powershell
python -m xenon.cli --help
python -m xenon.cli --version
python -m xenon.cli inspect "C:\Media\example.mp4"
python -m xenon.cli inspect "C:\Media\example.mp4" --json
```

The Python package exposes a separate `xenon-cli` console script. Help,
version and invalid command syntax are handled before importing Qt or
opening any profile. Operational commands parse and validate a regular
local input before acquiring ownership. They use a `QCoreApplication`
only, never the GUI bootstrap, splash, onboarding, library/torrent services,
or GUI association receiver. Relative local paths are resolved strictly;
normal Windows path validation and source identity verification are shared
with existing services. A JSON inspection emits the existing structured
`MediaInfo` document (`format` and `streams`) and no unrelated stdout.
Plain output is a concise summary. Diagnostics use stderr, terminal control
characters are sanitized in text output, and the console entry point
configures UTF-8 for redirected output as well as the terminal.

For 2.0's initial CLI, choose exclusive primary ownership, not remote job
submission. An operational command uses the canonical profile and permanent
legacy startup guards. If the GUI or another CLI has ownership, the command
refuses rather than opening state or forwarding arbitrary operations. If
legacy migration is required, the user must open the GUI and explicitly
complete that migration first. Help/version remain available concurrently.
The CLI does not mark onboarding complete, install dependencies, or rewrite
preferences. Previously consented staged managed tool operations recover
under the same locks as the GUI. Invalid saved settings are protected and
reported with a GUI recovery instruction.

Use the existing `TaskManager`, persisted scheduling limits, media probe
service, FFmpeg locator, checked source identity, and task lifecycle. The
CLI waits for both terminal state and worker/resource release, then shuts
down the scheduler before releasing ownership. Ctrl+C sets a cancellation
flag; the console event loop delivers cancellation to the running/queued
task and waits for cleanup. Repeated Ctrl+C does not skip cleanup. This
does not yet expose the GUI's queue or provide a durable cross-process
task history. Commands that submit multiple work items will reuse the same
owner-thread scheduler and cancellation contract.

### Exit status

| Code | Meaning |
| ---: | --- |
| 0 | Successful operation, help or version |
| 1 | Operation failed (including missing FFprobe or invalid media content) |
| 2 | Invalid command syntax or input validation |
| 3 | Profile/configuration/runtime unavailable; including another primary or required migration |
| 130 | Cancelled (Ctrl+C or cancelled task) |

The frozen Windows console binary and installer inclusion are later
checkpoints. Validate native Windows subprocess/Unicode/piping as each
command family becomes available.

## Conversion checkpoint

Convert one reviewed local input to an explicit, non-existing output:

```powershell
python -m xenon.cli convert "C:\Media\input.mp4" -o "C:\Media\output.mkv"
python -m xenon.cli convert "C:\Media\input.mp4" -o "C:\Media\output.mp3" --video discard --subtitles discard --audio encode:libmp3lame --json
```

Convert several inputs into one **existing** output directory:

```powershell
python -m xenon.cli convert "C:\Media\one.mp4" "C:\Media\two.webm" --output-dir "C:\Exports" --format mkv --json
```

Use `--output` (`-o`) for exactly one input; use `--output-dir` plus
`--format` (extension without or with the leading period) for a batch
of 1–256 inputs. Batch filenames follow the GUI's
`NAME.converted.EXT` convention. Input order is preserved in the report.
Output format is inferred from an explicit filename's extension.
No directory creation or collision renaming is performed. Existing
outputs are rejected unless the replacement consent described below
is supplied. Duplicate destinations, destination aliases, missing
sources and incomplete staging files are rejected before execution.

The shared GUI conversion review policy chooses per-stream-category
`auto` (copy compatible streams, otherwise use an available compatible
encoder), `copy`, `discard`, or `encode:ENCODER` via `--video`,
`--audio`, and `--subtitles`. Explicitly discard categories an output
container cannot retain; audio extraction therefore requires discarding
video when a video stream is present. Absent categories are discarded.
Metadata is preserved unless `--strip-metadata` is passed. No arbitrary
FFmpeg arguments, advanced encoding settings or saved presets are
exposed in this checkpoint. Use `convert --help` for supported formats
and the option syntax.

The complete input batch is inspected using the shared probe service, and
capabilities are discovered through the scheduler. Before conversion
submission every source and destination claim is reverified and a typed
conversion request is built using the existing compatibility policy.
An invalid row rejects the whole batch before conversion begins. The
shared conversion service atomically reserves all reviewed claims and
runs within persisted processing/conversion limits. Individual execution
failures do not prevent independent valid jobs from finishing. Original
files are never the output target; generated media is staged and verified
before publishing using the existing transactional engine.

Progress phase notices, periodic conversion progress and error diagnostics
are written to stderr; stdout contains only the terminal summary or one
JSON document. The conversion heartbeat displays elapsed time, finished
and queued counts, and active files' latest measured percentages (or
"waiting for progress" before an estimate is available). It is refreshed
at most once every two seconds, even when the percentage is unchanged.
The heartbeat indicates an active scheduler task, not proof that FFmpeg
is making progress. A task reporting 99% can still be encoding or
finalizing/validating output; only the completed result confirms success. After
conversion starts, the JSON report contains `results` in original
input order and an `interrupted` flag. Each result has
`input_path`, `output_path` (planned destination), `status`
(`completed`, `failed`, or `cancelled`), `output_size` and
`elapsed_time` (null unless successful), and `error` (null unless
failed). A failure before conversion submission produces no stdout.
Exit 0 means all conversions completed; 1 means at least one execution
failure or a failed inspection/capability query; 2 means validation
failure; 3 means profile/runtime unavailable; 130 means cancellation
(takes priority over failure). Ctrl+C cancels queued and running work
as a group, waits for all resources, and retains files already committed.
All submitted results remain visible in the summary even on partial
success or cancellation. No encoding quality or speed defaults are
changed by progress reporting.


## Direct download checkpoint

Use direct HTTP(S) URLs for files you are authorized to download. The
command does not require FFmpeg or yt-dlp and does not perform media-site
extraction (that is a separate command contract).

```powershell
python -m xenon.cli download "https://example.invalid/files/example.bin" -o "C:\Downloads\example.bin" --json
python -m xenon.cli download "https://example.invalid/files/a.bin" "https://example.invalid/files/b.bin" --output-dir "C:\Downloads"
python -m xenon.cli download --urls-file "C:\Downloads\links.txt" --output-dir "C:\Downloads" --json
```

These are placeholder URLs; substitute actual authorized direct file
URLs. Provide either URL arguments or `--urls-file` (UTF-8, optional BOM,
one URL per nonblank line), not both. The same 256-entry and 256,000
character limits as the GUI apply. Read the list with a bounded UTF-8
decode and validate each row before making any network request.
`--output` (`-o`) requires exactly one URL; `--output-dir` requires an
existing directory, deriving names from the decoded final URL path
segment using the GUI filename suggestion (with its safe fallback
`download`). The server's response is never allowed to change the
reviewed destination. There is no automatic directory creation, replacement, collision renaming,
or acceptance of incomplete staging destinations. Opt-in replacement
follows the same consent contract as conversion. Plain HTTP requires the explicit `--allow-http` flag;
HTTPS-to-HTTP redirects remain blocked, and credentials embedded in URLs
are rejected.

All entries must pass shared batch review and exact destination recovery
checks before atomic submission. The GUI and CLI share
`DirectResumeStore` under the same primary profile lock. Interrupted
downloads with a verified, resumable partial can be resumed explicitly:

```powershell
python -m xenon.cli download "https://example.invalid/files/example.bin" -o "C:\Downloads\example.bin" --resume --json
```

Resume requires exactly one original URL and an explicit original output
filename; `--allow-http` is required again if applicable. The existing
range/validator, partial identity, digest and publication validation
remain authoritative. A different URL, conflicting existing output,
or unreviewed recovery state is refused. Resume of a prior replacement
requires renewed replacement consent when the original output remains.
Recovery records requiring explicit discard can be managed through the
GUI; the CLI does not automatically delete them. Ctrl+C cancels queued and
running jobs, waits for worker release, retains only valid recoverable
partials and leaves completed files in place.

The existing scheduler applies persisted download concurrency limits.
The console heartbeat shows measured bytes, rate and estimated time
remaining when the service can determine them; unknown totals do not
produce a made-up percentage or ETA. Output remains stderr-only until
the final stdout summary or JSON document, as with conversion. The JSON
report has `results` (one entry per submitted URL, in original input
order) and `interrupted`. Each entry has `index` (one-based),
`output_path`, `status`, `output_size`, `elapsed_time`, `error` and
`retained` (whether a recovery registration remains, null if that state
could not be checked). Progress and result reports identify destinations
rather than raw URLs; URL text is redacted from unexpected worker
diagnostics. Explicit or URL-derived filenames are displayed normally.
Preflight errors return no stdout. After submission partial failures
return 1 with all outcomes, cancellation returns 130 with all outcomes,
and completed batches return 0. The other exit codes follow the
existing CLI contract. Network I/O runs only through the shared bounded
HTTP transport and existing transactional file publication.


## Explicit replacement consent

`convert`, `download` and `download-media` refuse existing files by default.
`--overwrite` permits the command to review an existing destination,
then displays every file that would be replaced and asks once:
`Replace these files? [y/N]`. Only an affirmative `y` or `yes`
authorizes replacement. Enter, EOF or any other answer declines it
and exits 130, with no output changes or job submission. The prompt
uses stderr and waits for input without holding the profile lock
(media downloads temporarily acquire it for prior metadata inspection);
JSON stdout stays clean. A noninteractive invocation is refused
rather than reading a piped response as consent. For automation
use both `--overwrite --yes` (the latter is invalid on its own).
The reviewed list is still printed to stderr. If there are no existing
outputs, no prompt is needed, and new destinations are not silently
replaced if they appear later.

```powershell
python -m xenon.cli convert "C:\Media\input.mp4" -o "C:\Media\output.mkv" --overwrite
python -m xenon.cli download "https://example.invalid/files/example.bin" -o "C:\Downloads\example.bin" --overwrite --yes --json
```

A batch is reviewed as a whole; duplicate destinations, aliases of
conversion inputs and the download URL list itself cannot be replaced.
Consent applies to the exact reviewed existing file signatures and
parent directory identities, not every possible future collision.
The shared task scheduler rechecks the claims at submission and
worker start. Reviewed replacement claims also reach the conversion
transaction and both download staging boundaries so changes during
dependency discovery, inspection or recovery lookup cannot be silently
adopted. The existing transaction checks before publication remain in
effect. Original outputs stay intact on failure or cancellation before
publication. An interrupted direct-download replacement can be resumed
with its original URL and output using `--resume --overwrite`, subject
to the same fresh confirmation and retained-partial verification.


## Remote media inspection and downloads

Use media URLs you are authorized to download. These commands reuse the
configured, managed or PATH yt-dlp locator; FFmpeg is required when streams
must be remuxed or merged. The CLI does not install dependencies. Direct
file downloads remain a separate command.

```powershell
python -m xenon.cli inspect-url "https://example.invalid/media/clip" --json
python -m xenon.cli download-media "https://example.invalid/media/clip" -o "C:\Media\clip.mp4" --json
python -m xenon.cli download-media --urls-file "C:\Media\links.txt" --output-dir "C:\Exports" --format mkv
```

URLs above are placeholders. `inspect-url` accepts one URL and reports
title, duration, live status and format metadata (including format IDs,
stream types, codecs, dimensions, approximate size and known DRM status).
It performs no media download. A selectable format is a candidate; its
compatibility still depends on the intended output container and mode.

`download-media` accepts one or more URL arguments or a UTF-8 URL list,
using the same bounds as direct downloads. Use an explicit output filename
for a single item or an existing output directory plus `--format` for
a batch. Batch names derive from the inspected title, with the GUI's
safe filename fallback. Review rejects colliding outputs, including
aliases of the URL list. No automatic renaming is performed. The default
`--mode video-audio` selects both stream categories; `video-only` and
`audio-only` select just one. Optional repeated `--format-id ID` flags
select explicit compatible streams for one URL. Without IDs, the existing
GUI selection policy chooses appropriate compatible formats. There is
no transcoding, playlist or live-media support; known protected formats
are excluded during review and during execution. An initial unencrypted
HTTP URL requires `--allow-http`; remote retrieval otherwise follows
yt-dlp's existing network behavior.

The entire batch is inspected through the shared extraction scheduler
before download submission; a failed inspection or invalid selection
rejects the batch. The profile is released before any replacement
confirmation and reacquired afterward. Exact output claims are verified
again and destinations owned by retained direct-download partials are
refused. A typed batch is submitted under the configured download
concurrency limits. Media transfers have no CLI resume support.
Each successful output is staged and published by the existing media
download engine; original outputs survive failed or cancelled replacements.

Progress and diagnostics use stderr. Inspection writes only metadata to
stdout (one JSON object with `--json`); download reports use the same
ordered result schema and exit codes as direct downloads, with
`retained=false`. No raw source URLs or known signed query values are
included in the remote metadata and worker diagnostic summaries.


## Windows console packaging

The Windows one-folder build uses two PyInstaller analyses/entry points,
separate Python archives and bootloaders, and one shared collection of
external runtime files. `xenon.exe` remains windowed; `xenon-cli.exe`
uses the console bootloader and the headless entry point. Both use the
same `_internal` directory; neither can be distributed on its own.
The release bundle manifest requires both canonical executable names
and includes their file hashes. Finalization runs help, version, invalid
syntax and two invalid media requests against the actual frozen CLI before
writing the manifest. The last two exercise lazy imports while rejecting
the request before profile acquisition or external tool/network use.

The existing machine-wide installer includes both executables and the
shared runtime, with no extra installer asset, PATH changes, CLI shortcut,
or change to association registration, update authentication or profile
identity. Invoke the CLI using the full installation path (or configure
your own PATH). For the default installation:

```powershell
$cli = "$env:ProgramFiles\Xenon\xenon-cli.exe"
& $cli --help
& $cli inspect "C:\Media\example.mp4" --json
$LASTEXITCODE
```

Use the actual custom installation directory when applicable. Commands,
options, JSON and exit codes are identical to `python -m xenon.cli`.
Operational commands retain exclusive profile ownership. Close Xenon
and finish or cancel console jobs normally before upgrading/uninstalling.
A frozen bundle must be rebuilt if it lacks the command-line executable.
Native Windows build and install testing, including Ctrl+C and execution
with no development Python environment, is required for release.
