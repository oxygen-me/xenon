# Xenon 1.2.0 — downloads design

Status: feature scope frozen; direct-file mode and conditional resume are
implemented, media-download launch overhead reduced, and compatible result
handoffs connected. Final packaged Windows acceptance remains required. See the
[scope](scope.md). This document does not prescribe an exact widget layout.

## Existing architecture

Downloads already has separate yt-dlp extraction and download operations.
`xenon/features/downloads/domain`, `execution`, `adapters/ytdlp` and
`presentation` own the current media flow. The application bootstrap composes
services with the shared task manager. `xenon/infrastructure/network/https.py`
provides native certificate validation using truststore and controls redirects.

Keep the media flow intact. A direct transfer is a different use case with
different inputs and validation, not an additional yt-dlp format choice.

## Interaction

Use an explicit mode selector between **Media download** and **Direct file**
at the top of the existing Downloads workspace. Media remains the default.
Preserve the current media URL/format/destination workflow when media mode
is selected. Each mode retains its own inputs and results while switching;
switching modes must not start or cancel work. Both modes use the existing
single scrollable workspace; the direct mode does not depend on media tools.

For a direct file:

1. Enter the URL, choose a folder, and confirm or edit a suggested filename.
   Suggest a safe name from the final URL path segment (fall back to
   `download`); extensionless files are valid. Do not require a separate
   metadata lookup or HEAD request. If response metadata is later offered
   as a suggestion, it must not silently replace an already confirmed name.
2. Confirm a conflicting destination before any overwrite. The request
   contains the chosen absolute output path before the transfer starts.
   Never write outside the chosen directory.
3. Start the transfer. Show received bytes, expected size if known, progress,
   rate, ETA if calculable, and Cancel.
4. On completion, show the committed output and compatible
   [cross-feature actions](integration-design.md). Interrupted transfers
   appear in a retained-download selector with explicit selection for resume,
   discard and recovery-record removal when safe ownership cannot be proven.
   The user must supply the original URL again. Direct results initially
   offer Show in Explorer rather than launching arbitrary downloaded files.

Do not infer mode solely from URL suffix or hostname: a URL may have
queries, redirects, or no filename. Do not automatically download a media
page or silently switch to a different engine. Direct files may be non-media;
their size/name alone does not make them safe or editable. Never execute
a downloaded file automatically.

## Boundary and proposed domain contract

- A direct request contains a validated URL, absolute destination, an
  explicitly approved overwrite decision, a resume choice and a separate
  plain HTTP consent flag, separate from the existing `DownloadRequest`
  stream options. The URL is omitted from the request's representation
  to avoid leaking signed query parameters in routine diagnostics.
- A direct result contains the committed local path, byte count and elapsed
  time; use a shared completed-file handoff contract where useful rather
  than weakening the existing typed media result.
- A direct execution service submits work through `TaskManager` and
  `TaskContext`. The existing shared progress, detail, cancellation and
  terminal-state behavior remains authoritative. Add a typed transfer
  snapshot if necessary for byte counts, rate and ETA; no new independent
  task manager.
- HTTP response I/O and validation belong in an adapter/infrastructure
  boundary, not the Qt page. Reuse standard-library HTTP streaming and
  the existing native HTTPS context. Generalize only the transfer
  behavior that other features demonstrably need.
- Direct file mode operates without managed/external media tools; media
  mode retains its existing dependency availability and stream processing.

## Network policy

- Accept ordinary explicit HTTP(S) resource URLs for authorized downloads.
  Prefer HTTPS. For an explicitly selected plain HTTP URL, disclose that
  transport is unencrypted before transferring; never silently downgrade
  HTTPS to HTTP. A redirect may upgrade HTTP to HTTPS.
- Validate each redirect and bound redirect depth (five hops). Reject
  non-HTTP(S) destinations and embedded credentials. Do not forward sensitive
  authentication information across origins. Send range validators only to
  the same previously observed final resource, identified by a SHA-256
  fingerprint of its exact URL excluding the fragment. Do not persist or
  include signed query tokens in routine logs.
- For HTTPS, use native hostname and certificate verification with no weaker
  retry. The existing updater and managed-tool policies remain stricter
  HTTPS-only policies, including their repository, origin and port
  restrictions. Do not relax them to satisfy general file transfers.
- Set bounded connection/read timeouts (15 seconds by default per blocking
  operation), handle errors explicitly, check cancellation before/between
  reads, and close streams and handles on every terminal path. Do not spin
  on errors or retry indefinitely. The adapter requests identity encoding,
  accepts unambiguous length/chunked/close-delimited framing, and rejects
  inconsistent known response lengths. Read available bytes in bounded
  chunks rather than waiting for a full buffer; cancellation is checked
  before and after each read. A blocked network operation may still need
  to return or time out before cancellation finishes.
- Treat response names and headers as untrusted. Handle missing or malformed
  `Content-Length` and `Content-Disposition`, percent-encoded names,
  separators, Windows reserved names, alternate data streams and filename
  collisions. A server response cannot set an arbitrary local path.
- Do not add a general HTTP dependency, browser-cookie extraction, arbitrary
  request scripting, or multi-connection segmented transfers to this batch.

## Transfer and partial-file contract

Use bounded chunks, not an entire response buffered in memory. Count bytes
as they are written; use a monotonic clock and bounded-rate estimate for
speed. When total size or rate is unknown, show an indeterminate percentage
or no ETA instead of inventing one. A slow connection must not block Qt's
event loop. Treat end-of-stream as success only after verifying applicable
response length and completion semantics.

Stage in a uniquely created `.xenon-direct-*` directory on the destination
volume. Keep an existing output intact until a successful commit. The
staging owner checks directory/file identity, detects ordinary external
changes, rejects symlinks/reparse points and hard-linked partials, and
removes only the owned partial on discard. Recheck the destination before
publication, close and flush the staged file, and use atomic no-replace
publication for previously absent destinations. Approved overwrite uses an
atomic replacement after rechecking the existing file; this is not a
filesystem-wide lock against another process racing the replacement.
A closed, flushed partial can be registered in the application's recovery
directory and restored against the original filesystem identities. The
worker records a SHA-256 digest of the bytes it wrote and re-reads the
retained partial to verify that digest before appending. This is local
change detection, not a publisher-provided integrity guarantee. Library
imports skip the reserved `.xenon-direct-*` staging directories,
including when non-media imports are enabled. Explicit imports of incomplete
staged files are rejected.

Resume is conditional, not a guarantee:

- Track the partial byte length and enough trustworthy representation
  identity to establish that the resource is unchanged (prefer a strong
  ETag); verify the saved state belongs to the intended destination.
- Request the remaining range with an appropriate validator, and verify
  a `206 Partial Content` response has precisely the requested starting
  offset, a compatible total length, and the expected representation.
  Avoid content-encoding transformations that invalidate byte offsets.
- A server that ignores ranges and returns `200`, changes a resource,
  returns an inconsistent range or provides insufficient identity
  must not have its response appended to the partial. Offer a clean
  restart or a clear failure. Do not assume `416` proves completion.
- Persist only minimal resume metadata: destination, staging identities,
  byte count, local digest, strong ETag, known total length and hashes of the
  original/final URLs (not the URLs themselves). A matching URL must be
  supplied again after restart; changed signed URLs require a clean
  restart. A fresh download to a registered destination must explicitly
  resume or discard the existing partial first.
- Recovery is available only for a successfully recorded interruption
  (network failure or cooperative cancellation). A hard termination while
  writing may leave an unregistered or stale staging file; never guess its
  ownership or append to it. Invalid recovery records may be explicitly
  forgotten without deleting the referenced data. Do not masquerade
  forgotten or unregistered data as a completed file.
- Retain partial data on interruption only if a safe continuation can be
  established. Explicit discard and non-resumable partials are cleaned up.
  Retained partials are identified as incomplete, have a retry/discard
  affordance, and must never be indexed as completed results. The engine
  must verify ownership and representation identity before using any
  retained state.

A stored byte count is not a verified cryptographic checksum. Do not claim
integrity beyond the verified response and available user/publisher digest.

## Existing media-download improvements

The goal is reliability and usability, not a second download-engine
rewrite. Keep extraction, format selection, stream copy/merge, validation
and output transactions consistent with the released media workflow.

The first optimization pass removes two redundant native-tool workloads:

| Workload | Previous | Revised |
| --- | ---: | ---: |
| FFmpeg capability queries before merge/remux | 5 launches | 1 muxer query |
| FFprobe verification of an unprocessed staged output | 2 launches | 1 probe |

Merge/remux only uses the output muxer capability, so the worker performs a
fresh muxer-only query; full capability discovery for other workflows is
unchanged. An unprocessed source is already the final staged file. Both
source and output validation policies now run against the same fresh probe.
Processed sources and processed output still receive independent verification.

Local measurement (Linux FFmpeg/FFprobe 7.1.6, five runs per scenario,
median raw subprocess wall time, a three-second synthetic silent video):

| Workload | Previous | Revised |
| --- | ---: | ---: |
| Capability query launches | 1,340 ms | 260 ms |
| Unprocessed-file probe launches | 550 ms | 212 ms |

These are local tool-launch measurements, not Windows timings or an
end-to-end download throughput claim. A separate synthetic-video check
executed the media engine with local FFmpeg/FFprobe and a substituted
Windows process/path boundary; native Windows regression tests remain
authoritative. Fresh remote metadata extraction, transfer retries,
fragment policy, format selection, output verification and cancellation
are unchanged. Network concurrency/caching changes need controlled
measurements with authorized media rather than speculative tuning.

Playlist selection, generalized output templates, persistent download history,
global download queue/scheduler and parallel range acceleration need a
separate UX/maintenance decision. None are prerequisites for direct downloads.

## Proposed implementation batches

1. **Foundation:** establish direct request/result/transfer-state models, URL
   and destination validation, redirect policy (implemented).
2. **Transport and staging:** bounded response streaming adapter, conditional
   range validation, atomic publication and owned partial-file primitives;
   deterministic responses and loopback HTTP tests (implemented).
3. **Worker:** orchestrate streaming, progress, cancellation, final publication
   and safe conditional resume/restart, including retained-state registration
   (implemented). Tested with deterministic responses and an actual interrupted
   loopback HTTP stream followed by a new engine and range request.
4. Integrate the direct service with application bootstrap, shared tasks
   and dependency-independent mode UI. Keep current media mode working
   (implemented; native Windows full pass and functional verification reported).
5. Remove measured redundant media-download tool launches (implemented;
   native Windows full pass reported); preserve transfer policy. Completed
   media and compatible direct-file results now use the separate
   [handoff contract](integration-design.md) (implemented; packaged acceptance pending).

The [release acceptance checklist](release-checklist.md#download-checks)
covers failure cases and native verification.
