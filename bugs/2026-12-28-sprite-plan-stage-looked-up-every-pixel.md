# A Sprite's Load Plan Looked Up and Converted Every Pixel in Python

- **Description**: `AnimatedSprite._frame_plan`, the "text to plan" half of a sprite load, asked the
  color map for every pixel (`extract_pixel_colors`), scanned every pixel for an alpha below 255
  (`needs_alpha_channel`) and rebuilt every pixel's tuple (`convert_pixels_to_rgba_if_needed` /
  `convert_pixels_to_rgb_if_possible`), three Python loops of one step per pixel. After the image
  builders became array writes (bugs/2026-12-28-sprite-frame-images-were-built-pixel-by-pixel.md)
  it was the largest cold-load cost: 90.7 ms of a 391 ms cold load for the games, apps and engine
  assets (111 sprites), 855 ms of 3,060 ms for mascot-demo's 43.
- **Status**: Fixed (a performance fix: results unchanged).
- **Root Cause**: no whole-array form of the plan; the helpers predate the array builders.
- **Confirmed on the base** (bundle/10): a color map that counts its lookups was asked 2,304 times
  for a 48 x 48 frame of three glyphs (`TestFramePlanLooksUpEachGlyphOnce`: `2304 == 3` failed
  first; the opaque palette variant too). On the shipped sprites the base's `plan` stage
  (`scripts/benchmark_sprite_cache.py`) was 90.7 ms.
- **Fix**: `pixel_utils.frame_pixels_from_rows` turns the rows into one array of code points
  (`_glyph_codes`, as the image builders do), reads the color map once per distinct glyph, decides
  alpha once per distinct color, converts once per distinct color (one tuple per color, shared by
  every pixel, as before: bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md) and takes the
  pixels by index. `_frame_plan` calls it; the loader's `ONE_PIECE` counts are untouched (the plan
  is still inside a frame's one piece). `extract_pixel_colors`, `needs_alpha_channel` and
  `convert_pixels_to_*` stay as public helpers, and as the references the tests compare with.
- **Test gap**: no test counted color-map lookups of the plan, and no test compared the plan's pixels
  with an independent planner. New: the lookup-count test above; `TestFramePixelsFromRows` (every
  rectangular and ragged case, opaque and alpha palettes, tuple sharing, empty frames); and every
  frame plan of every repository sprite file, through the whole load and through
  `compile_file_in_slices`, against the per-pixel plan
  (`tests/test_workspace_sprite_files.py`, `frame_pixels_per_pixel` in
  `tests/sprites/frame_surface_reference.py`).
- **Defect class**: a per-pixel Python loop whose answer depends only on the distinct glyphs or
  colors. Sweep (`git grep` for `extract_pixel_colors`, `needs_alpha_channel`, `convert_pixels_to_`):
  covered: the load's plan. Not covered: `AnimatedSprite`'s save-side check that a frame still
  matches its loaded rows (`animated.py`, `extract_pixel_colors` once per saved frame; editor path,
  not the load) and the Bitmappy editor's per-pixel loops (their own item). Both since done: bugs/2026-12-28-editor-glyph-decoders-looked-up-every-pixel.md and
  bugs/2026-12-28-bitmappy-pixel-loops-were-built-one-set-at-per-pixel.md. Invariant that catches
  the class: the lookup-count tests, which fail for any stage whose cost follows pixels.

## Cold load, before and after (indicative, not queued)

`scripts/benchmark_sprite_cache.py --runs 2` (best of 2 per file), run 6 times alternately on the
base's `animated.py` and on this branch's, dummy driver, the Mac. **Not queued**: the machine was
heavily loaded (load average 60-72 at every run, 12 runs, none dropped), so read the ratios, not
the milliseconds. Median, then the range over the 6 runs.

| Group | Stage | Before | After |
|---|---|---|---|
| games, apps, engine assets (111 sprites) | cold load | 391.3 ms (375.6-415.0) | **335.1 ms** (330.6-352.3) |
| | plan | 90.7 ms (88.3-97.5) | 46.3 ms (45.9-49.4) |
| | drawn surfaces | 115.9 ms | 113.2 ms |
| mascot-demo (43 sprites) | cold load | 3,060 ms (3,005-3,307) | **2,609 ms** (2,492-2,816) |
| | plan | 855.3 ms (844.5-918.2) | 420.9 ms (399.9-454.5) |
| | drawn surfaces | 707.0 ms | 715.9 ms |

The plan stage is 2.0x faster in both groups and the cold load 14-15% shorter. What is left of the
plan is building each frame's pixel list (one list entry per pixel, which every frame keeps) and
the row normalization.
