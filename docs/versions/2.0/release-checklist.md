# Xenon 2.0.0 — acceptance gates (initial)

Planning checklist; no feature implementation or release verification is
claimed. Refine with each approved design, retain the common
[Windows release checklist](../../../packaging/windows/RELEASE_CHECKLIST.md)
and [legacy compatibility policy](../../reference/legacy-compatibility.md).
Record tested commit, versions, actual artifacts, machine profile and
measurements; use local synthetic or authorized media.

- [ ] Source and packaged Windows regression suite passes for existing
      workspaces, task behavior, startup, locks, update authentication and
      migration. Do not require old users to install intermediate releases.
- [ ] Batch Downloads and Convert submit multiple inputs, validate failures
      independently, reserve outputs, report truthful queue/progress/
      results; cancel/reorder/retry safely, with recoverable partials.
- [ ] Verify simultaneous transfers and processing (including several
      conversions), global/per-category limits, fairness, lowered limits,
      shutdown/recovery and UI responsiveness on representative hardware.
- [ ] Preferences persist through restart; schema migrations/backups,
      invalid data, new defaults, resets, live/restart changes and settings
      search work. Preserve existing profile data, paths and custom tools.
- [ ] Fresh and upgrade onboarding, interruption/recovery, dependency
      consent, splash, launch forwarding and accessible navigation.
- [ ] Shared visual language and overlays in all applicable workspaces
      (including Images and Edit); valid/invalid/busy drops, min-size,
      scaling, contrast, customized accents, themes and reduced motion.
      Verify branding/icon at small and large Windows sizes.
- [ ] Catalogue shows verified managed/custom/staged tool states, explicit
      installation/update, compatibility/error handling and restart behavior;
      review actual bundled/managed tool notices and source obligations.
- [ ] CLI help/version, core inspect/convert/download batches, validation,
      paths, machine-readable output, cancellation, exit codes, safe
      profile/queue ownership and actual frozen console packaging. Check
      the console bootloader's stdout/stderr/exit codes and Ctrl+C from a
      normal terminal outside the repository, with no Python environment.
      Test real media operations, busy-profile refusal, GUI associations
      unchanged, no PATH modification, and both executables' installation,
      upgrade and uninstall.
- [ ] Editor separates source video/audio and edits each independently;
      linked/unlinked behavior, existing interactions, rotation/flip/crop,
      audio mute/controls, preview/export sync and verified output. Exercise
      media-only/multi-audio, gap, timestamp and cancellation cases.
      External sources are stretch: explicitly record shipped or deferred.
- [ ] Images adjusts and exports still images, renders finite static video
      and creates/edits basic GIFs; supported formats, transparency/color/
      timing, bounded resource use, preview consistency, errors and cleanup.
- [ ] Verify typed compatible handoffs across existing and new workspaces,
      batch multi-selection, replacement confirmation and no implicit work.
- [ ] Establish baseline before architecture changes; measure startup,
      large library/list interactions, UI latency while editing/queuing,
      memory and CPU/disk/network pressure under concurrency, and test
      suite durations. Resolve material regressions with measured changes;
      avoid artificial delays or fabricated performance claims.
- [ ] Clean and in-place upgrade from 1.2.0 on independent Windows clients;
      retain canonical identity, legacy migration, user data and restart/
      update behavior. Verify actual installer, bundle, Qt Multimedia,
      console entry point, dependencies and signed release artifacts.
- [ ] Finalize scope and explicitly record deferred stretch work. Bump to
      2.0.0 only for release-candidate builds; tag/publish after acceptance.
