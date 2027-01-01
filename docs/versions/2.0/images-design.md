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
