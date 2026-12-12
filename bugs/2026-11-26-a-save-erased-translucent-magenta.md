# A Save Erased Translucent Magenta

- **Description**: A sprite color of magenta with a partial alpha, such as (255, 0, 255, 128), drew
  half pink when loaded, but any save that wrote the frame by color wrote it with the transparency
  key's glyph, so after the save the pixel was invisible. Found by the light-data plan's audit
  (round 2, B1; `plans/2026-11-24-sprite-light-data.md`, section 1).
- **Status**: Fixed (2026-11-26, `feature/mascot-demo`, sprite clean-up Task 5b step 2).
- **Priority**: Low. No shipped sprite has a translucent magenta color; a drawing made in Bitmappy
  or by code could lose one silently.
- **Root Cause**: The save treated magenta as the key whatever its alpha.
  `normalize_pixel_for_color_map` (`src/glitchygames/sprites/pixel_utils.py`) mapped any RGBA
  magenta to (255, 0, 255, 255), `lookup_rgba_pixel_char` looked every magenta pixel up as the key,
  and `_build_reverse_color_map` (`src/glitchygames/sprites/animated.py`) filed a loaded translucent
  magenta entry under the key's colors. Drawing, by contrast, already showed it: a frame with a
  translucent pixel draws with per-pixel alpha.
- **Evidence**: The regression test below, run against the code before the fix, saved the frame
  [(255, 0, 255, 128), (10, 20, 30, 255), key] and loaded back [(255, 0, 255), (10, 20, 30),
  (255, 0, 255)]: the half-pink pixel had become the key.
- **Fix**: The key is magenta at alpha 0 (`TRANSPARENCY_KEY_COLOR`), and a save resolves every pixel
  by its exact color: only a form of the key (`is_transparency_key_form`: magenta at alpha 0, or
  opaque magenta, which version 1 files read as the key) takes the key's glyph. Translucent magenta
  is a color of its own, saved with its alpha.
- **Test gap**: The save tests covered opaque magenta (the key) and translucent colors other than
  magenta, never the two together. Regression test:
  `tests/sprites/test_animated_sprite.py::TestTransparencyFollowsAlpha::test_translucent_magenta_survives_a_save_and_draws_half_pink`
  (seen failing before the fix).
- **Defect class**: one color with two meanings. Swept: every place that compared a pixel's red,
  green and blue with magenta without its alpha now goes through `is_transparency_key_form` or
  `is_color_transparent` (alpha 0 only); the sprite baseline (`scripts/audit_hitboxes.py --compare`)
  is the invariant over every repository sprite: drawn pixels unchanged.
