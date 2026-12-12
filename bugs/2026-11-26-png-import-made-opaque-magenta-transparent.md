# PNG Import Made Opaque Magenta Transparent

- **Description**: Bitmappy's PNG import and its AI frame writer turned a PNG's opaque magenta
  pixels into transparent ones, and dropped partial alpha: a half-transparent green pixel came out
  opaque. The AI frame writer also drew an alpha-0 pixel of any color other than magenta as an
  opaque one. Found while flipping our sprite format to version 2 (sprite clean-up Task 5b, step 5),
  where opaque magenta became a visible color.
- **Status**: Fixed (2026-11-26, `feature/mascot-demo`).
- **Priority**: Medium. Any imported drawing with magenta in it, or with soft edges, lost pixels or
  their translucency silently.
- **Root Cause**: Three faults, in both paths (`file_io.py`, `ai_manager.py`):
  - Colors were matched to glyphs by red, green and blue only, so alpha was lost.
  - The sprite text was written without a format header, so the loader read it as version 0 or 1
    and migrated it: that migration turns opaque magenta on any glyph into the transparency key.
  - The PNG import flattened the image onto white before reading its pixels.
- **Evidence**: A real four-pixel PNG, [(255, 0, 255, 255), alpha 0, (200, 10, 10, 255),
  (10, 200, 10, 128)], imported and drew [alpha 0, alpha 0, (200, 10, 10, 255),
  (132, 228, 132, 255)]. The same pixels through the AI frame writer lost the opaque magenta and the
  translucency the same way. Reproduction and logs: `.ledger/triage-tools/png-import-key/`
  (not in git).
- **Fix**: Both paths share one function, `sprite_text_from_pixels` (`toml_processing.py`). Only an
  alpha-0 pixel becomes the key (`TRANSPARENCY_KEY_COLOR`, glyph `█`); every other pixel keeps its
  color and alpha, and the text carries the current version's header. The PNG import reads its
  pixels with the engine's `surface_rgba_pixels`, as the film strip's PNG drop does.
  `MAGENTA_TRANSPARENT` (RGB-only magenta) was retired.
- **Test gap**: Colors were only ever tested by red, green and blue. No test combined opaque
  magenta, a non-magenta alpha-0 pixel and partial alpha, or compared the drawn pixels with the
  source. Regression tests (seen failing before the fix):
  - `src/apps/bitmappy/tests/test_bitmappy_file_io.py::TestConvertPngToBitmappy::test_only_alpha_zero_becomes_the_key_and_every_other_pixel_keeps_its_color`
  - `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py::TestGenerateFrameTomlContent::test_only_alpha_zero_becomes_the_key_and_every_other_pixel_keeps_its_color`
  - `src/apps/bitmappy/tests/test_bitmappy_toml_processing.py::TestSpriteTextFromPixels::test_every_pixel_draws_as_its_source_color`
- **Defect class**: an image turned into sprite colors by dropping alpha. Swept:
  - Covered: the film strip's PNG drop, `surface_rgba_pixels`, the engine save's `_color_entry`.
  - Uncovered: the terminal preview (`pixel_ops._build_color_to_glyph_map` and the ASCII renderer
    helpers) gives colors differing only in alpha one glyph (fixed 2026-11-26: one glyph per RGBA
    color, translucency shown over a checkerboard); `AIManager._check_current_frame_has_content`
    counts an all-opaque-magenta frame as empty (fixed 2026-11-26 with the Bitmappy eraser);
    `alpha.py _convert_colors_to_rgba` still keyed opaque magenta whatever the file's version
    (fixed with the AI prompt's move to version 2; the conversion was removed with the AI
    examples' `has_alpha` fix).
  - Invariant: `TestSpriteTextFromPixels::test_every_pixel_draws_as_its_source_color` checks, over
    many pixel sets, that what is drawn equals the source pixels.
- **Not verified**: a palette PNG with a transparent palette entry; pygame would not write one.
