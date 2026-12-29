# Bitmappy's AI manager gave different colors the same glyph

Found 2026-12-29 while sweeping the terminal-preview glyph wrap (fixed by #346).

`AIManager._get_glyph_for_color` returned `SPRITE_GLYPHS[:64][hash(color) % 64]`, so colors could
share a glyph: `(2, 0, 0)` and `(14, 0, 0)` both got `l`. It was never limited to distinct glyphs
(introduced in "Fix drag and drop png support", 2025-10; moved in #111). Nothing in the source
calls it today; two test files do.

- **Test gap:** its tests only checked "a single character" and "the same color gives the same
  glyph"; one said different colors "may differ".
- **Defect class:** an assignment of glyphs to colors that is not one-to-one (a modulo or a hash
  into a short list). Sweep: `git grep "% len(.*GLYPH"` and `hash(` near glyph code finds no other
  site (pixel_ops, animated.py, toml_processing.py already use the shared generator).
- **Fix:** each manager remembers a color-to-glyph map filled in first-asked order from
  `glyphs_for_color_count`; past the glyph list it raises `SpriteGlyphLimitError`, as the shared
  generator does (the old 64-glyph cap is gone).
- **Tests:** `TestSmallHelpers` in `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py` (the
  colliding pair, 65 colors, the limit), each failing before the fix.
