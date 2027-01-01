# Xenon 2.0 — managed dependency catalogue

Status: required workstream. Location undecided: a section within Settings
or a dedicated sidebar destination.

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
