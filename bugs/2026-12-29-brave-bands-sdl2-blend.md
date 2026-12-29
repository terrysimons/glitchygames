# Brave Adventurer's Hard-Edged Bands Took pygame's Slow Blit Path in the Browser

- **Description**: After the sky layer went opaque (bugs/2026-12-29-brave-sky-layer-per-pixel-alpha.md),
  Brave Adventurer's three band layers (pyramids 800x300, dunes 800x175, near ground 800x16) were
  still blitted with pygame's default per-pixel-alpha blend, which takes a slow path in the
  browser's pygame build: 1.58, 0.93 and 0.08 ms per blit in headed Chrome, 2.6 ms of a 5.1 ms
  moving frame. `pygame.BLEND_ALPHA_SDL2` on the same surface is about 8 times faster there.
- **Status**: Fixed for Brave's three band layers (both editions). Other games' layers are
  future-work rows (not measured, not known hard-edged).
- **Root Cause**: no way to choose a layer's blend. The design triage (scratch `brave-band/`,
  `equiv.py`) showed the SDL2 blend gives the same pixels as the default for art whose alpha is only
  0 or 255 (Brave's: identical over 4,686 camera positions), and rounds by up to 1 per channel for
  partial alpha, so it has to be a per-layer opt-in, not a default.
- **Test gap**: the browser's blit cost is invisible on the desktop (native: 0.52 ms either way),
  and nothing could set or check a layer's blend. Defect class: art whose pixels a cheaper blend
  reproduces exactly, blitted by the general slow path.
- **Fix**: `ParallaxLayer(hard_edged=True)` / `Camera2D.add_background_layer(hard_edged=True)` sets
  the layer's `blendmode` to `pygame.BLEND_ALPHA_SDL2` (LayeredDirty blits each sprite with its
  `blendmode`). It composes with `band` and `reuse_tiles` (the dunes use tiles); with
  `opaque=True` it raises `ValueError` (no alpha to blend). `verify_band=True` also checks that a
  hard-edged layer drew no pixel with alpha 1 to 254 (two mask counts: pixels above alpha 0 against
  pixels above alpha 254), with or without a band, so strict mode (the tests) catches a layer that
  stops being hard-edged. Default `False`: every other layer and game is unchanged
  (docs/glitchygames/camera/index.md, "Hard-edged layers"). Brave's pyramids, dunes and near-ground
  layers pass it; the shared scene serves both editions.
- **Regression tests**: `tests/test_camera.py::TestParallaxLayerHardEdged` (default blend by
  default; the SDL2 blend when set; the layer's screen pixels over a gradient equal the default
  blend's at every camera x over a sweep, plain and banded with tiles; partial alpha refused when
  verifying, with and without a band, and unchecked otherwise; opaque refused) and
  `test_brave_adventurer_both_editions.py::TestParallaxLayerBands`
  (`test_the_three_band_layers_are_hard_edged_and_the_sky_is_not`, which failed with the blend left
  at the default, and `test_the_sdl2_blend_shows_the_default_blends_screen_pixels_at_every_camera_x`
  over 3,300/7 + 26,700/53 camera positions, both editions). The strict-mode sweep
  `test_no_camera_position_draws_outside_a_band` now also proves every camera x draws only alpha 0
  or 255 in the three layers. Golden replays and parallax pixel digests unchanged.
- **Sibling sweep**: the other `add_background_layer` users are Zombies' yard
  (`neighborhood.py`) and Clockwork Keep's backgrounds (`game.py`): not measured in the browser and
  not known to be alpha 0/255 only, left default (uncovered; a future-work row). Brave's
  `title.py` draws `draw_pyramids` straight onto its own surface (no layer). The invariant that
  catches the class (a hard-edged layer's pixels equal the default blend's) is the sweep tests above.

## Measured result (2026-12-29, headed Chrome, `scripts/browser_probe.py run --headed --frame-probe --blit-timing`, scene BraveAdventurerScene, 5 s settle, 10 s of play)

Base (HEAD of bundle/12: bands default blend) against the branch, alternating (the order flipped
each pair), four pairs in one session, bundles built from this tree (the base is the same bundle
with HEAD's `camera.py` and `scene.py` swapped in), machine load (1 minute) 25-121:

| Pair | Base busy | Branch busy | Base 800x300 / 800x175 blit (ms) | Branch 800x300 / 800x175 blit (ms) |
|---|---|---|---|---|
| 1 | 30.9% | 16.6% | 1.579 / 0.926 | 0.173 / 0.107 |
| 2 | 30.5% | 23.2% (load 36, noisy) | 1.539 / 0.894 | 0.283 / 0.170 |
| 3 | 30.9% | 16.7% | 1.519 / 0.888 | 0.176 / 0.107 |
| 4 | 30.1% | 16.9% | 1.511 / 0.883 | 0.172 / 0.110 |

Main-thread busy is a share of a 16.7 ms frame: about 5.1 ms per frame on the base against about
2.8 ms on the branch (3.9 ms in the noisy pair); the three band blits went from 2.6 ms to 0.3 ms
per frame. The presents stayed 16.7 ms. Native (dummy driver, camera step plus `LayeredDirty.draw`,
median of 300 frames, five alternations toggling the blend on one scene): Classic 0.522 ms base,
0.523 ms branch; Papyrus 0.563 and 0.559: no native regression. The probe's `--frame-probe` refuses
`--serve`, so the variants were run through a scratch driver that gives `browser_probe` a prebuilt
bundle in place of `write_measurement_bundle`.
