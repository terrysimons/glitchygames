# The Save Writer, Frame Pixel Reads and the Editor's Pan and ASCII Loops Worked One Pixel at a Time

- **Description**: the "not covered" list of
  bugs/2026-12-28-editor-glyph-decoders-looked-up-every-pixel.md, each a per-pixel Python loop
  whose answer depends only on the distinct pixels: (1) `AnimatedSprite._convert_pixels_to_toml_chars`
  (a frame written by color: one `lookup_pixel_char` per pixel, on every save of an edited frame);
  (2) `SpriteFrame.get_pixel_data` for a frame with no pixel list (one `get_at` per pixel), and
  `sprite_text.surface_rgba_pixels` (a loop over two numpy planes); (3) Bitmappy's
  `panning.shift_pixels` (one append per pixel, on every Ctrl+Shift+Arrow press),
  `pixel_ops._build_ascii_grid` and `_build_color_to_glyph_map` (the AI prompt's ASCII view), and
  `toml_processing.collect_unique_colors_from_pixels` / `build_pixel_string_from_pixels` (the PNG
  import and the AI frame writer). Editor and save speed only; no game runs any of them per frame.
- **Status**: Fixed (a performance fix: results unchanged, saved text byte for byte).
- **Root Cause**: no whole-array or once-per-distinct-pixel form; all predate the array builders.
- **Confirmed on the base** (bundle/11, d9d7fca65): counting reads, each test failed first: the
  save writer asked the color map 2,304 times for a 48 x 48 frame of three colors (`2304 == 3`);
  `get_pixel_data` called `get_at` once per pixel (`15 == 0` for a 5 x 3 surface). The editor's
  loops have no test of their own that fails on the old code (they were rewritten before their
  count tests): the same count tests were run against the kept old loops
  (`editor_pixel_loop_reference.py`) and give 2,304 map lookups for the ASCII grid and the
  pixel-string writer (want 3), and 20 pixel reads for a 7 x 5 pan (want at most 5, one per row).
- **Fix**: each distinct pixel is looked up once, in first-seen order (so a color the map lacks
  fails on the pixel it always failed on), and the rows are taken by slicing the joined glyphs.
  `pixel_utils.surface_rgba_pixels` reads a surface's color and alpha planes whole, finds the
  distinct colors with one `np.unique` over the packed pixels and shares one tuple per color;
  `sprite_text.surface_rgba_pixels` and `SpriteFrame.get_pixel_data` both call it (one path, not
  two). `shift_pixels` builds each row from a slice of the source row between transparent
  pixels; short pixel data still raises `IndexError` when the move reads past its end.
- **Test gap**: the by-color writer had no direct test (only the whole-save text of a few
  sprites), and no test counted reads for any of them. New: the old loops kept as references
  (`tests/sprites/frame_surface_reference.py`, `src/apps/bitmappy/tests/editor_pixel_loop_reference.py`)
  compared on ragged, short, long, empty, mixed RGB/RGBA, translucent, key and opaque-magenta
  pixels, every pan offset past the edges, and five surface formats (per-pixel alpha, opaque,
  8-bit palette, colorkey, surface alpha); read-count tests; and, on every repository sprite,
  `test_every_sprite_saved_by_color_saves_the_text_the_per_pixel_writer_saved` (every frame
  forced through the by-color writer: text byte for byte),
  `test_every_frames_pixels_read_back_from_its_surface_as_get_at_gave_them` and
  `test_every_frame_goes_through_the_editors_pixel_loops_as_the_per_pixel_loops_did`.
- **Timing** (indicative, unqueued, alternating two runs, median microseconds; the old loop is
  the kept reference, benchmarks in `tests/benchmarks/test_sprite_frame_benchmarks.py` and
  `src/apps/bitmappy/tests/test_bitmappy_benchmarks.py`):

  | Function | Frame | Old | New | Speedup |
  | --- | --- | --- | --- | --- |
  | `_convert_pixels_to_toml_chars` | 32 x 32 | 135-143 | 40-41 | 3.4x |
  | | 320 x 180 | 8,130-8,240 | 1,820-1,840 | 4.5x |
  | `SpriteFrame.get_pixel_data` (no pixel list) | 32 x 32 | 110-114 | 48-54 | 2.1-2.4x |
  | | 320 x 180 | 6,880-6,960 | 2,230-2,310 | 3.0-3.1x |
  | `shift_pixels` | 64 x 64 | 166-169 | 41.5-42.3 | 4.0x |
  | `_build_ascii_grid` | 64 x 64 | 266-271 | 139-142 | 1.9x |
  | `_build_color_to_glyph_map` | 64 x 64 | 146-147 | 53-55 | 2.7x |
  | `build_pixel_string_from_pixels` | 64 x 64 | 1,073-1,121 | 151-153 | 7.1-7.3x |
  | `collect_unique_colors_from_pixels` | 64 x 64 | 836-872 | 53-56 | 15.5x |

  Not the owner's 30-run method: the machine was shared and unqueued.
- **Defect class**: a per-pixel Python loop whose answer depends only on the distinct pixels or
  glyphs. Sweep (editor and loaders): covered: the load's plan and image builders, Bitmappy's
  canvas and border builders, the two glyph decoders (earlier items), and these. Not covered
  (found now, left with reasons): `sprite_text._canonical_pixel` is still applied to each pixel
  in a list comprehension (the save-from-surface path, not measured; it could take the distinct
  colors too); `frame_surface.filled_with_transparency` and the canvas's other `pixels`
  copies were not measured. Invariant that catches the class: the read-count tests.
