# Xenon 1.1.0 — release acceptance

Complete these checks on Windows with the intended 1.1.0 build, using
local or authorized test media and a test account or backed-up data.
This supplements the [common Windows checklist](../../../packaging/windows/RELEASE_CHECKLIST.md),
not a replacement for it. A source-suite pass does not validate an installed
or packaged build.

## Upgrade

- [ ] Start with the published 1.0.0 installer, populated Library (including
      missing entries and audio with album artwork), settings, managed tools
      and saved transfer state. Record counts, paths and settings.
- [ ] Install 1.1.0 over 1.0.0 without uninstalling or removing user data.
      Verify the existing data and deployment identities are retained, no
      catalog rebuild is required, and existing entries remain searchable.
- [ ] Check that new Library-only preferences do not alter other settings.
      Verify the default List view and thumbnails off on a fresh account.
- [ ] Confirm the new version is displayed and restart/relaunch still works.

## Library

- [ ] Import a mixed folder with video, audio, still images, code, documents,
      archives, binaries and unusual filenames. Compare default media-only
      folder imports, explicit file imports and opted-in mixed folder imports.
      Check deduplication, missing files, refresh and cancellation.
- [ ] Search for a filename and containing folder, including both slash
      directions. Combine category, extension, location, codec, availability,
      size, duration and modification dates. Reset and sort; check results
      and selection remain consistent in all three views.
- [ ] Verify mouse and keyboard navigation, Ctrl/Shift multi-selection,
      context menus, Copy paths, Show in folder and supported Inspect/Convert
      handoffs. Remove entries and confirm original files still exist.
- [ ] Verify persisted view, sort, Details column visibility/order/width and
      Grid thumbnail preference after restart. Check empty and missing states,
      long filenames, both themes, narrow window sizes and display scaling.
- [ ] Enable Grid previews with a mixed collection containing video, still
      images, audio with and without art, and non-media files. Check aspect
      ratios, fallback icons, scrolling and subsequent cache reuse.
- [ ] Switch to List/Details or another workspace, disable previews, change
      filters and close Xenon while generation is active. Check no thumbnails
      in List/Details, responsive UI and clean shutdown.
- [ ] Refresh a changed or missing file; verify a stale preview does not
      survive the refresh. Test with FFmpeg/FFprobe unavailable: uncached
      video/audio entries fall back to icons, still images and the catalog
      remain usable, and restoring the managed tools permits previews again.
- [ ] Exercise a sufficiently large real library; check full-list loading,
      filtering, resizing, view switches and scrolling remain practical.

## Build and publish

- [ ] Run the full Windows pytest suite at the exact candidate commit.
- [ ] Build a fresh standalone bundle with version 1.1.0; repeat the relevant
      Library and common-workspace smoke tests using the executable.
- [ ] Compile and test the installer, including the upgrade above and a clean
      account installation. Check relevant third-party notices and source.
- [ ] Once the build is accepted, finalize the exact installer with the
      established Ed25519 key; retain the same public key and asset naming.
      Follow the common checklist for authenticated updates and draft assets.
- [ ] Tag the exact accepted source, attach the installer, manifest and detached
      signature, verify their bytes, and use the [release notes](release-notes-1.1.0.md).
      Publish only when release checks pass; never overwrite a released build.
