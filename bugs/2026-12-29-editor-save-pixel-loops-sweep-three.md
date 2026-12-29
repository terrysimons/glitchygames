# Save-From-Surface's Transparent-Key Step and the Canvas's RGBA Copies Worked One Pixel at a Time

- **Description**: the "not covered" list of
  bugs/2026-12-28-editor-per-pixel-loops-sweep-two.md, measured first: (1) `sprite_text_from_frames`
  applied `_canonical_pixel` (alpha 0 becomes the transparency key) to each pixel in a list
  comprehension, one Python call per pixel (144 for a 12 x 12 image); (2) the canvas's
  `get_pixel_data` (`canvas_interfaces.AnimatedCanvasInterface` and
  `animated_canvas.AnimatedCanvasSprite._get_current_frame_pixels`) each rebuilt every pixel as an
  RGBA tuple in a Python loop; (3) `frame_surface.filled_with_transparency` was measured and left.
  Editor and save speed only; no game runs any of these per frame.
- **Status**: Fixed (a performance fix: results unchanged, saved text byte for byte).
- **Root Cause**: no once-per-distinct-color form; both predate `pixel_utils.surface_rgba_pixels`.
- **Confirmed on the base** (bundle/12, b8d52f10b): the transparent-key step called
  `_canonical_pixel` 288 times for two 12 x 12 frames of three colors (the count test failed
  with `288 == 3` before it was reshaped; see Test gap). The RGBA copies are measured, not
  counted (below).
- **Fix**: `pixel_utils.surface_rgba_pixels(..., transparent_pixel=...)` decides the alpha-0
  case once per distinct color of the color table it already builds, so `sprite_text` has no
  per-pixel Python step left (`_canonical_pixel` is removed). `pixel_utils.rgba_pixels_of`
  converts each distinct pixel once; both canvas copies call it.
- **Test gap**: the transparent-key step had no test of its own (only whole-file text of a few
  images). New: the old loops kept as references in `tests/sprites/frame_surface_reference.py`
  (`canonical_pixels_per_pixel`, `rgba_pixels_per_pixel`), compared on synthetic pixels, on a
  mixed RGB/translucent/transparent real canvas, and on every repository sprite frame
  (`test_every_frames_save_from_surface_pixels_are_what_the_per_pixel_loops_made`).
  The Python-call count of the transparent-key step cannot be counted any more (no call is left):
  the fail-first evidence is the 288 calls above on the old code, and the new keyword, which
  the old code lacks.
- **Timing** (indicative, the machine was at load average 170, min of 5 runs, microseconds; old
  = the kept per-pixel form, three-color frames): transparent-key read, 32 x 32: 123 -> 92;
  320 x 180: 15,370 -> 14,280 (the read itself dominates; the saving is the per-pixel call, about
  a quarter at small sizes). RGB to RGBA copy, 32 x 32: 64 -> 67 (no gain); 320 x 180: 18,820 ->
  14,530 (1.3x). A first attempt for the key step (a dictionary of canonical pixels, looked up
  per pixel) was slower than the loop: tuple hashing per pixel costs more than the call, so the
  key is applied to the color table instead. These are small wins on rare editor actions, not a
  speed fix; the measure-first rule is why `filled_with_transparency` and the rest were left.
  Not the owner's 30-run method.
- **Defect class**: a per-pixel Python loop whose answer depends only on the distinct pixels or
  colors. Sweep (this branch): covered: the transparent-key step, the canvas's two RGBA copies.
  Measured and left: `filled_with_transparency` (a list concatenation in C, 2 us at 32 x 32,
  0.05 us when nothing is missing). Not covered (found now, left): `file_io`'s transparent-pixel
  count for a PNG import (`sum(1 for ...)`, a log line only), `sprite_inspection`'s two scans
  (`_pixels_have_alpha` stops at its first hit; the distinct-color count is a set build), the
  onion layer and canvas redraw loops in `canvas_interfaces` (each pixel draws a rect; the draw is
  the cost, not the lookup) and `masterhub_push`. Invariant that catches the class: the
  per-pixel reference comparisons on every repository sprite.
