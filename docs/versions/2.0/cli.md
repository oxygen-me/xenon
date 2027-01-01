# Xenon 2.0 — command-line interface

Status: required workstream; command syntax and process/IPC contract to
review. The 1.2 entry point always creates a Qt GUI application; existing
file association handling is not a general CLI.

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
