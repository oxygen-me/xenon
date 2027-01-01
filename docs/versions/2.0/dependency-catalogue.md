# Xenon 2.0 — managed dependency catalogue

Status: initial catalogue implemented in Settings → Dependencies. Final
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

Explicit removal and user-initiated rollback remain separate lifecycle work:
they must be restart-bound, verified, and account for active jobs and older
unrecorded recovery copies. Existing automatic rollback after failed activation
remains intact. Do not expose a destructive operation until its transaction and
recovery behavior is implemented.
