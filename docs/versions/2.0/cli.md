# Xenon 2.0 — command-line interface

Status: headless entry point, exclusive profile ownership, and local
inspection implemented in the initial checkpoint. Conversion, download,
batch commands, and the frozen console executable remain. The GUI entry
point and file association handling are unchanged.

Provide a real console entry point (potentially a separate packaged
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

The frozen Windows console binary, installer inclusion and native
subprocess/Unicode/piping verification are later checkpoints. This initial
batch does not add conversion or download commands until their argument
contracts and shared batch submission are implemented, or claim they work.
