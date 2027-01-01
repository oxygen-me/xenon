# Xenon 2.0 — design system and workspace consistency

Status: required direction; review visual concepts before changing the UI.

Create a coherent mature desktop application rather than a collage of
individually styled pages. Retain Xenon's custom shell and established
lettermark/wordmark. Refine the application icon for taskbar, Explorer and
installer sizes; use distinct master art and verify small-resolution ICOs.

## Foundations

- Central semantic palette and tokens for Light/Dark, configurable accent
  with derived accessible text, selected, hover, pressed and focus colors.
  Persist appearance via the preferences contract. Define reset/default
  behavior, contrast requirements and visible keyboard focus.
- Establish shared typography, spacing, borders, corner radius, control
  heights, icon sizes and semantic roles. Prefer Lucide for recognizable
  secondary actions with hover tooltips and accessible names. Primary
  and ambiguous operations retain clear text. Avoid redundant outlines
  and decorative copy; group related actions using subtle dividers.
- Shared popup/menu, feedback, progress, section, selector and toolbar
  styles. Distinguish disabled/read-only/error/busy states. Mouse activation
  should not add unnecessary focus rings; keyboard navigation must remain
  visible. Test dropdown corners and initial focus.
- Subtle purpose-driven UX transitions for navigation, feedback, overlay
  entry/exit and appropriate expand/collapse. Honor reduced-motion and an
  explicit animation setting. No forced wait, expensive per-frame layout,
  animation of every interaction or invisible input targets.

### Accent checkpoint

The built-in Light/Dark palettes remain untouched when no override is
chosen. Custom RGB seeds produce an accessible accent and focus color
with subtle derived hover, pressed, selected, text-selection and progress
surfaces. Adjust the displayed accent toward the readable end of the
theme as needed, without altering the saved choice. The custom palette
targets at least 4.5:1 accent contrast on base surfaces, 3:1 focus contrast
on interactive surfaces, and 4.5:1 primary/secondary text contrast on
derived interaction surfaces. Status and file-category colors, base
surfaces, typography and branding remain independent of user accent.
This is a functional foundation; overall visual polish, animation
implementation and final branding decisions remain separate checkpoints.

## Drop overlay

Library, Inspect and Convert currently disagree in appearance/coverage;
Edit lacks an overlay. Implement one shared visual component and common
behavior, with per-workspace acceptance policies and text/icons.

Cover the intended workspace consistently (including scrolled areas),
avoid intercepting the drag incorrectly, and reliably dismiss on leave,
drop, cancellation, navigation, busy state or shutdown. Validate actual
local paths using the feature's existing input rules; distinguish single
file, multiple file, directory and incompatible input. Do not silently
accept invalid data or replace an active edit. Include Images. Batch
destinations must support multi-file drops where appropriate.

## Workspaces

Review the shell, topbar, sidebar, Home and every feature for consistency
at minimum size, normal/high DPI, both themes and keyboard-only use.
Images is a separate workspace. Dependency catalogue placement (Settings
or sidebar) remains a design decision. Rework pages alongside the new
functionality rather than paint old layouts without accounting for
queues, settings search and multi-track interactions.

Design reference: the existing flat Edit timeline toolbar is a useful
starting point, not an immutable template. Establish a representative
prototype and approved visual direction first.
