# The Editor's Two Glyph Decoders Looked Up Every Pixel in Python

- **Description**: the two per-pixel spots the sweeps of
  bugs/2026-12-28-sprite-plan-stage-looked-up-every-pixel.md and
  bugs/2026-12-28-bitmappy-pixel-loops-were-built-one-set-at-per-pixel.md left, both editor-only:
  (1) `AnimatedSprite._rows_kept_from_load`, the check that runs once per frame on every save
  (Bitmappy's save): it decoded the frame's loaded rows with `extract_pixel_colors` (one palette
  lookup per pixel) and then converted every pixel of both lists to its written form one call at
  a time; (2) `bitmappy_sprite._glyph_colors`, the legacy color-list builder behind
  `_sprite_data_from_toml_data`: a membership test and a read per pixel. Games load through
  neither; the editor's saves and the static fallback loader do.
- **Status**: Fixed (a performance fix: results unchanged, saved text byte for byte).
- **Root Cause**: no whole-array form of either decoder; both predate the array builders.
- **Confirmed on the base** (bundle/10 plus the earlier speed items): a color map that counts its
  lookups was asked 2,304 times for a 48 x 48 frame of three glyphs by `extract_pixel_colors`
  (`2304 == 3` failed first), by `_glyph_colors` (`2304 == 3`), and 2,307 times by the save check
  (`2307 <= 6`); the save check made 4,608 as-written conversions for three colors
  (`4608 <= 6`). All four tests failed first.
- **Fix**: `pixel_utils.colors_of_codes` turns the rows' glyphs into one array of code points
  (`glyph_text_codes`), asks for each distinct glyph's color once and takes the colors by index;
  `extract_pixel_colors` (character outside width x height and unmapped glyph: the key; every
  pixel of a color the palette's own tuple) and `_glyph_colors` (unknown glyphs still logged once,
  sorted) are built on it. The save check's two as-written conversions go through
  `animated._as_written_pixels`, which converts each distinct color once.
- **Test gap**: no test counted the lookups of either decoder, and the save check's decision was
  compared only on a few hand-made frames. New: the lookup-count tests above; the old loops kept
  as references (`extract_pixel_colors_per_pixel`, `glyph_colors_per_pixel` in
  `tests/sprites/frame_surface_reference.py`) compared on ragged, short, long, empty, non-ASCII
  and unknown-glyph rows; and, for every frame of every repository sprite,
  `test_every_frames_glyph_colors_are_the_per_pixel_lookups` and
  `test_every_sprite_saves_the_text_the_per_pixel_check_saved` (the saved TOML text with the new
  check equals the text with the per-pixel decode and conversion put back).
- **Defect class**: a per-pixel Python loop whose answer depends only on the distinct glyphs or
  colors. Sweep (editor and loaders): covered: the load's plan, the image builders, Bitmappy's
  canvas and border builders (earlier items), and these two. Not covered (found now, not in this
  item): `AnimatedSprite._convert_pixels_to_toml_chars` (a frame written by color looks up each
  pixel's glyph in Python), `SpriteFrame.get_pixel_data`'s `get_at` loop for a frame that holds no
  pixel list, and the editor's own pixel loops in `bitmappy/panning.py`, `pixel_ops.py` and
  `toml_processing.py` (not measured). Invariant that catches the class: the lookup-count tests.
