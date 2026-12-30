# Brave Adventurer's Sky Layer Was Per-Pixel Alpha, 4.3 ms of a Browser Frame

- **Description**: Brave Adventurer (both editions) keeps the browser's main thread 75-80% busy:
  11.7 ms of a 16.7 ms frame in headed Chrome, against 2.8 ms on the desktop. 8.9 ms of it is the
  blits of four per-pixel-alpha (`SRCALPHA`) `ParallaxLayer` surfaces: sky 800x470 4.3 ms,
  pyramids 2.78, dunes 1.63, near ground 0.16. A per-pixel-alpha blit is about 21 times slower in
  the browser's pygame build than on the desktop; an opaque same-format blit costs the same on both.
  The sky layer is redundant as a transparent layer: it fills every pixel with the opaque gradient
  `render()` already draws underneath it every frame.
- **Status**: Fixed for the sky; the other layers are future-work rows (a composed opaque
  pyramids and dunes band, the dirty-rect cover, a faster blit in the wasm build).
- **Root Cause**: every `ParallaxLayer` surface was `SRCALPHA`, with no way to say a layer is
  opaque. Triage: `.ledger/triage/brave-web-main-thread-load/` (headed Chrome, the frame probe's
  blit timings; a scratch run with the sky layer opaque took the frame from 11.7 to about 7.7 ms,
  busy 77% to 54%).
- **Test gap**: nothing measured a layer's surface format, and the browser's cost is not visible
  on the desktop (the sky layer's blit is cheap there), so no test or desktop measurement could
  show it. Defect class: a full-coverage drawing kept on a per-pixel-alpha surface.
- **Fix**: `ParallaxLayer(opaque=True)` / `Camera2D.add_background_layer(opaque=True)`: a surface
  with no per-pixel alpha, not cleared before a redraw, no `reuse_tiles`, no band verification
  (docs/glitchygames/camera/index.md, "Opaque layers"). Brave's sky layer passes it. Default
  `False`: every other layer and game is unchanged.
- **Regression tests**: `tests/test_camera.py::TestParallaxLayerOpaque` (the default stays
  transparent; an opaque layer has no per-pixel alpha and shows the pixels a transparent one
  shows; tiles refused; banded verification skipped) and
  `TestParallaxLayerBands::test_the_sky_layer_is_opaque_and_shows_the_skys_pixels` for both
  editions in `test_brave_adventurer_both_editions.py` (failed before the fix: the layer's flags
  included `SRCALPHA`). Golden replays and parallax pixel digests unchanged.
- **Sibling sweep**: the other `add_background_layer` users are Zombies' yard
  (`neighborhood.py`) and Clockwork Keep's backgrounds (`game.py`); both are full-screen layers
  that may cover every pixel, but neither was measured in the browser: left as they were
  (uncovered, listed in the owner questions). Brave's pyramids, dunes and near ground draw
  transparency by design.
- **Not merged (not tried)**: `render()`'s `draw_sky` and the opaque sky layer draw the same
  gradient. Dropping the layer would change the sprite numbering recordings hold (the layers are
  created first and numbered in creation order, the golden traces name `ParallaxLayer#N`), and
  dropping `draw_sky` would leave the rows above the bands to the flat background
  (`bugs/2026-12-28-parallax-layers-draw-less.md`); neither is shown pixel- and
  recording-identical, so both draws stay.
- **The measurer**: `scripts/measure_browser_frames.py` now records the game, edition, expected
  scene, the scenes measured and the load averages before and after in its JSON
  (`measured_run`), and fails a run that landed in another scene, so a title screen's frames
  never pass for the level's (the unexplained 44% reading of 2026-12-29 00:59 could not be
  traced for want of those facts).

## Measured result (2026-12-29, headed Chrome, overlay off, bundles built from this branch)

Base (the sky layer `opaque=False`) against the branch (`opaque=True`), alternating, five pairs
per edition, the triage's driver (`drive2.py`, 10 s of the player jumping, Chrome's own
`Performance.getMetrics` main-thread task time) with the overlay off; machine load (1 minute)
50-62 for nearly every run (two Papyrus runs at 93 and 122):

| Edition | Base busy | Branch busy | Base ms per frame | Branch ms per frame |
|---|---|---|---|---|
| Classic | 43.9% (43.1-44.0) | 29.5% (29.2-30.1) | 7.34 | 4.93 |
| Papyrus | 43.5% (43.3-43.7) | 29.4% (29.2-29.8) | 7.26 | 4.92 |

The present interval was 16.67 ms in every run. A second alternating session (three pairs,
Classic, load 24-43, `SHOT=1`) read base 42.0 / 43.3 / 43.5% (7.14 / 7.24 / 7.26 ms per frame) and
branch 28.0 / 28.1 / 28.6% (4.68 / 4.70 / 4.78 ms), on a visible, focused page: window
1100x813, devicePixelRatio 2, canvas 800x480 (CSS 800x480); the base's and the branch's
screenshots show the same Classic level scene (score 10, lives 3). The branch saves about 2.4 ms
of main-thread task time per frame (7.3 to 4.9), a third of the busy share. The triage's
75-80% (11.7 ms) was read at load 155-186 with the same driver; the base here is 43-44% at load
24-60, so the 75-80% is not explained (see plans/future-work.md; the sky's own blit saving in the
triage was 4.0 ms, here 2.4 ms in the same direction). Compare base and branch in one alternating
session, never across sessions. Native (the dummy driver's software blits, the
scene's `update` plus `render`, median of 300 frames, five alternations): Classic 0.360 ms
before, 0.293 ms after; Papyrus 0.444 before, 0.338 after: no native regression. Tools: the
triage's `drive2.py` (copied to scratch, panel phases cut), bundles built by
`scripts/build_browser_bundle.py`'s `write_bundle` from this tree with the sky toggled.
`scripts/measure_browser_frames.py --headed` itself did not complete in this session: its Chrome
has no `--disable-backgrounding-occluded-windows` and friends, so the loading page starved
under load (see the owner questions in the report).
