# Xenon 2.0 — managed dependency catalogue

Status: catalogue and restart-bound lifecycle operations implemented in Settings → Dependencies. Final
visual treatment and placement remain part of the 2.0 UI polish pass.

Create a curated registry of tools and capabilities rather than hardcoded
special cases in Settings. Existing managed FFmpeg/FFprobe and yt-dlp
workflows form the initial catalogue. Preserve user-provided paths, pinned/
active versus staged versions, native trust, verified releases, update/
restart handling and recoverability. No general-purpose package manager.

## Tool contract

A registry entry defines stable identity, related features, purpose,
supported platform, compatible provider/version information, license and
source notices, discovery and verification, installation ownership and
available operations. Show observable installed/available/active/managed/
custom/staged status; separate declared availability from actual codec
or feature capabilities. Give clear dependency errors and contextual
installation guidance. Users explicitly authorize installation/update;
never execute arbitrary package instructions or download an unreviewed
tool because an input format requires it.

Generalize install/update/remove/repair and rollback only where the
provider's verified lifecycle permits. Never delete user-managed paths or
retire a version still in use by active jobs. Keep per-dependency settings,
restart requirements and operation status consistent with scheduler/task
ownership. Retain compatibility with the current managed directories.

## Additional tools

Assess FFmpeg's existing audio filters/codec support, Qt image handling
and available image-processing libraries against the exact editor/Images
requirements. Add a specialized tool only for a demonstrated capability
gap, with a clear redistribution/size/maintenance rationale and
verified installation contract. Follow the [dependency policy](../../reference/dependencies.md).
No new backend selection is assumed by this initial scope.

## Initial implementation

The built-in registry supplies trusted provider URLs, executable identities,
related features, release policy and verification information for the two
existing managed distributions. Settings searches the same metadata. The
catalogue shows the selected installation's discovery result, source, path
and reported version independently of managed directory metadata and staged
replacement records. Local managed observations do not hash or execute tool
files, and are not equivalent to verification. FFmpeg capability counts are
displayed only for the matching selected installation; availability does not
guarantee an encoder or hardware configuration will work for a specific job.

Install and update/repair use the existing verified installation task and
restart-safe replacement/recovery pipeline. Custom paths are never changed by
these operations. The catalogue rechecks managed state after user confirmation
and the installer retains its own final transaction checks. Unrecorded legacy
installations remain supported. No new managed tool is introduced.

## Restart-bound removal and rollback

Remove retires only the selected managed installation at the next startup,
before any locator or worker is created and under the existing exclusive
profile lock. A durable removal record identifies the exact managed directory
and a generated recovery-copy identity. Startup moves that directory to a
retained previous-installation location; interrupted moves are recoverable and
stale or malformed requests never retire replacement files. Conflicting
transactions are left intact and reported. A Windows sharing violation leaves
the operation pending for a subsequent launch. Removing a managed tool does
not change configured paths or uninstall external tools.

Removal deliberately retains the retired files, so it does not reclaim disk
space. Permanent cleanup of recovery copies is not part of this operation.
Unrecorded legacy copies and rejected installations are preserved, but are not
available for rollback.

Users can restore a specific retained copy with a readable installation
record and the expected executable paths. The list is a metadata observation,
not proof of integrity. After confirmation, rollback copies only known
executables and their record to a temporary staging directory, checks hashes
against the retained record, validates the copied tools and publishes them as
a pending replacement. Startup verifies again before activation. The existing
automatic recovery path preserves the current managed installation if
activation fails. The selected retained copy is not modified or executed
directly, and no download is required. A recorded copy can also be restored
after removal. In either case, a configured external tool retains discovery
priority over the managed installation.

The catalogue disables conflicting actions until restart, reports pending
removal and replacement independently, and rechecks the chosen archive after
confirmation and at task execution. No new dependency or arbitrary package
operation is introduced.
