# Bitmappy's and the Static Loader's Surfaces Were Built One `set_at` per Pixel

- **Description**: four places still wrote a surface one `set_at` call per pixel, found by the
  sweep of bugs/2026-12-28-sprite-frame-images-were-built-pixel-by-pixel.md ("not covered"):
  `BitmappySprite.inflate` (a static sprite's image), `AnimatedCanvasSprite.
  _build_surface_from_canvas_pixels` (the editor's frame image on every canvas edit) and
  `get_canvas_surface` (the film strip's surface), and `SliderManager.
  _draw_alpha_slider_gradient_border` (drawn on every hover over the alpha slider). They affect
  the editor's speed and a static sprite's load, never gameplay.
- **Status**: Fixed (a performance fix: results unchanged).
- **Root Cause**: the one-array builders (`write_rgba_rows`, `create_alpha_surface`) were made for
  the animated loader only; these four predate them and were left, by decision, until the owner
  asked for them (2026-12-28, "Yes, its own item").
- **Confirmed on the base** (bundle/10): counting `set_at` calls on the surface the builder makes
  (`CountingSurface`): 16 calls for a 4 x 4 canvas, 442 for the alpha slider's 204 x 18 border
  (both tests failed first, `16 == 0` and `442 == 0`); `inflate` asked the color map 2,304 times
  for a 48 x 48 frame of three glyphs (`2304 == 3`, failed first).
- **Fix**: `inflate` is `create_alpha_surface` (new keyword `unreached`, so a pixel no row
  reaches stays transparent black as before) and logs its unknown glyphs once as before
  (`_warn_unknown_glyphs`, shared with `_glyph_colors`); the canvas's two builders are
  `pixel_utils.create_surface_from_colors` (one number per pixel from a palette of its distinct
  colors, RGB or RGBA mixed, a short list leaves the rest transparent); the border is built as an
  array and written with `write_rgba_rows`.
- **Test gap**: nothing compared these surfaces with an independent builder (the pixel
  fingerprints see drawn frames; the editor tests spot-checked a pixel or two). New: the old loops
  kept as references (`tests/sprites/frame_surface_reference.py`), compared on synthetic cases
  (ragged, short, long, empty, mixed RGB/RGBA, lists as colors, zero size, one-pixel and
  one-column borders) and on every frame of every repository sprite
  (`test_every_frame_inflates_and_paints_as_the_per_pixel_loops_did`); count tests (no `set_at`
  call, lookups per glyph). Proven able to fail: reversing the pixel order in the builder failed
  160 of the 164 repository comparisons.
- **Defect class**: a per-pixel Python loop building a surface that has a whole-array form. Sweep
  (`git grep '\.set_at(' src`, tests and QuickLook excluded): after this change no production
  `set_at` remains (covered: the four above and the loader's two earlier). Still per pixel but not
  `set_at` (uncovered, the next speed item): the loader's plan stage (`extract_pixel_colors`,
  `needs_alpha_channel`, `convert_pixels_to_*`) and `BitmappySprite._inflate_from_toml_data`'s
  pixel list built from `_glyph_colors` (a Python list of tuples is what it returns).
  Invariant that catches the class: the `set_at_calls == 0` tests (a builder that writes per pixel
  counts its writes) and the lookup-count test.

## Timings, indicative (not queued)

`pytest --benchmark-only -n 0` median, dummy driver, the Mac while it was shared (load average
above 10); one run each, so read the ratios. Cases in
`tests/benchmarks/test_sprite_frame_benchmarks.py` and
`src/apps/bitmappy/tests/test_bitmappy_benchmarks.py`.

| Builder | Size | Per pixel (before) | One array write (after) | Faster |
|---|---|---|---|---|
| `BitmappySprite.inflate` | 32 x 32 | 118 us | 32 us | 3.7x |
| `BitmappySprite.inflate` | 320 x 180 | 6.4 ms | 1.4 ms | 4.5x |
| canvas surface (both builders) | 32 x 32 | 120 us | 42 us | 2.8x |
| canvas surface (both builders) | 320 x 180 | 7.0 ms | 2.1 ms | 3.4x |
| alpha slider border | 204 x 18 | 56 us | 20 us | 2.8x |
