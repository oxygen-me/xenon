# Xenon 2.0 — Images workspace

Status: separate workspace required; working name Images. Choose final
icon, layout, supported formats and processing profiles during design.
Do not overload the audio/video editor or make it a generic photo suite.

## Required initial capabilities

| Workflow | Minimum target |
| --- | --- |
| Still image | Load one local supported image, preview, adjust brightness, contrast, saturation, exposure/light balance, hue and color/white balance; rotate/flip/crop/resize; save a distinct compatible image. |
| Static video | Turn a still image into a finite video with duration, dimensions/frame rate and a supported output profile; optional audio after validating fit and duration, if approved. |
| Basic GIF | Open/edit an existing GIF, create one from an image sequence or compatible local video; basic trim/frame selection, resize/crop, playback speed/frame rate and loop options, constrained to supported combinations. |

Define precise minimum adjustment behavior and GIF operation/format
matrix before execution work. Prefer non-destructive adjustments with
preview/reset and predictable export; consider reduced-resolution
preview for large inputs without changing final rendering. Preserve
orientation/transparency/color handling where supported and disclose
format-related quality/metadata/animation limitations. Bound decoded
image dimensions, frames, memory and temporary storage; validate source
and destination identities, progress/cancellation, and verified output.

Use compatible Qt/FFmpeg/FFprobe functionality where sufficient. Evaluate
an image-specific library/backend only against verified gaps and the
[dependency catalogue](dependency-catalogue.md); do not choose one solely
because image editing is new. Avoid broad EZGIF imitation: a comprehensive
animated-image toolbox is a later expansion.

## Integration

Images has a distinct sidebar entry, shared drop overlay, controls, export
dialog and task behavior. Library and Inspect expose compatible Image
actions; successful image/GIF/video results expose appropriate inspect/
convert/edit or Library actions based on verified type. Define clear
ownership of image representation conversion and video-to-GIF handoff;
do not duplicate conflicting image workflows in Edit and Convert.
Use typed local path handoffs and batch capabilities only after explicitly
defining supported inputs. No automatic import, overwrite or destructive
source edits.

## Still-image backend (first checkpoint)

The initial contract is deliberately smaller than the final workspace.
It uses the existing Qt image codecs and background task scheduler, without
adding another managed dependency. The supported input/output matrix is
PNG, JPEG (.jpg/.jpeg), WebP and BMP, conditional on the installed Qt
reader and writer. GIF, animated PNG/WebP and multi-picture JPEG are not
accepted as stills; TIFF, HEIF, SVG and other formats are not in the
initial matrix. Never silently edit frame zero of an animated file.

- Decode ordinary local files only, with an encoded-size limit of 128 MiB,
  a 24-million-pixel limit and a maximum edge of 16,384 pixels. The same
  dimension limits apply to the requested output. Check headers before
  decoding; use existing Qt allocation protection as an additional bound.
- Apply Qt's supported orientation metadata on import. Convert valid
  embedded color profiles to sRGB; treat untagged pixels as sRGB.
  Editing/export is 8-bit display-referred; arbitrary source metadata
  (including EXIF, comments and original DPI) is not carried forward.
- Apply crop in oriented source coordinates, clockwise quarter-turn
  rotation, horizontal/vertical flip, then exact output dimensions.
  Resizing uses smooth interpolation; aspect-ratio locking will be a UI
  convenience, not an implicit change to the requested output geometry.
- Apply exposure (-3 to +3 EV, hundredths of a stop) and independent red,
  green and blue gains (0–200%, default 100%) in linear light; apply
  brightness (-100 to +100) and contrast (0–200%, default 100%) in sRGB.
  Then apply luma-preserving chroma rotation (-180 to +180 degrees) and
  saturation (0–200%, default 100%). This is a basic RGB color-balance
  control, not a calibrated white-balance or HDR workflow.
- Preview and export use the same spatial and color operations. Preview
  can downsample to a selected edge up to 1,024 pixels before color
  processing; resampling means it is representative rather than a
  pixel-identical full-resolution rendering. Pixel adjustments run in
  bounded chunks with cancellation checks; native codec and spatial
  operations check cancellation between calls, not during each native call.
- PNG and WebP preserve the resulting alpha plane; check exact alpha
  values when verifying staged output. Require an explicit RGB background
  for an alpha-bearing source exported to JPEG or BMP. JPEG and WebP use
  encoding quality (1–100, default 90); PNG/BMP are lossless RGB outputs
  at the edited dimensions. WebP RGB may be lossy.
- Export never modifies its source. Bind inspection to filesystem identity
  and recheck before publication. Confirm a specific existing destination
  for overwrite, reject source aliases and linked paths, stage in a
  private same-directory folder, re-decode and verify the output before
  publishing. Share the editor's staging mechanism and incomplete-file
  exclusion rather than introduce another independently maintained
  transaction. Use the existing Images processing task category and
  input/output resource reservations.

This checkpoint implements contracts, processing, transactional still
export and service submission only. The actual Images page, preview
interaction, static-video profiles, GIF frame/timing operations and
cross-workspace handoffs follow separately. Their limits and format
combinations must be defined before implementation.
