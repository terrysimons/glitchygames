# Parallax Layers Cleared and Blitted the Whole Screen, and Redrew Whole Layers

- **Description**: Every parallax layer is a full-screen SRCALPHA sprite, `dirty = 2`, cleared and
  blitted every frame, and a scrolling layer redraws its whole surface through the game's draw
  function whenever its offset changes (about 0.5 to 0.7 times a frame). Audit items #1 and #2 of
  the inter-frame tick audit (2026-12-28): about 25% of a Brave Adventurer frame is the blits and
  clears, about 22% the redraws (Brave's dunes 261 us, pyramids 116, near ground 103; Zombies'
  `draw_yard` 22% of its frame).
- **Status**: Part 2 (bands) fixed; part 1 (tile reuse): see below.
- **Root Cause**: a layer's surface is the screen's size whatever it draws: Brave's near ground
  draws 16 rows of 480, yet 800x480 was cleared and blitted every frame (an 800x480 SRCALPHA blit
  140 us against 32 us opaque; the clear 95 us).

## Part 2: bands (the owner, 2026-12-28: "Actually do all of them", "Compounding effects")

- **Fix**: `ParallaxLayer(band=...)` / `Camera2D.add_background_layer(band=..., verify_band=...)`:
  the rect the draw function ever draws into. Only the band is cleared, and the band is the
  layer's `rect` and `source_rect`, so LayeredDirty blits only the band. `verify_band=True` (the
  games pass strict mode, `--no-unhandled-events`, which the tests run in) raises ValueError when
  a draw leaves pixels outside the band. Brave declares pyramids rows 180 to the bottom, dunes
  305 to the bottom, near ground 384 to 400 (`brave_adventurer_core.drawing`, `*_BAND_ROWS`,
  measured by sweeping every camera x over each layer's repeat). Zombies' yard fills the whole
  screen, so its band would be the layer and it has none; Clockwork Keep's backgrounds are
  full-screen too.
- **Recorded difference (the owner's decision)**: a replay records each sprite's rect, and a
  banded layer's rect is its band (`[0, 0, 800, 480]` becomes `[0, 180, 800, 300]` for the
  pyramids). Accepted as a deliberate, explained difference: one `ExpectedDifference` per layer
  in `tests/world/test_golden_traces.py` (`BRAVE_PARALLAX_BAND_DIFFERENCES`: only
  `ParallaxLayer#1..3`, only the rect, only that layer's band; a planted dunes band one row off
  failed both Brave traces with 848 differences each) and the four Brave recordings rebaselined
  (`--replay-trace OLD --rebaseline NEW --headless`, which keeps inputs and dt); the
  tests/world baselines are not re-recorded.
- **Found by the full-repaint sweep (a latent dependency the bands exposed)**: Brave's `render()`
  filled the screen with the flat sky color and relied on the full-screen pyramids layer being
  dirty every frame to repaint the sky gradient (a static layer is blitted once) over all of it.
  With bands only the bands are dirty, so from frame 2 the rows above the pyramids showed the
  flat color, not the gradient (screen (100, 100) = (135, 180, 220), the repaint's
  (151, 182, 203); `tests/replay/test_frames_equal_a_full_repaint.py` failed on all 4 Brave
  recordings, 418 frames each). `render()` now draws the sky gradient (`draw_sky`, one opaque
  blit) instead of the flat fill; test
  `test_the_sky_shows_above_the_bands_on_every_frame` failed first (flat color) and passes.
  Defect class: a static layer or background that survives only because something larger is
  dirty over it. The sweep over every golden and demo is the invariant that catches the class.
- **Test gap**: nothing measured or bounded what a layer touches per frame; the benchmark tests
  had no layer benchmark and no test limited a layer's blit to what it draws.
- **Tests (failed first on the base: no `band` argument)**: `tests/test_camera.py::TestParallaxLayerBand`
  (banded and whole layers show the same pixels; the band is `rect` and `source_rect`; rows
  outside the band are never touched; the band is cleared before a draw; a draw outside it fails
  when verified, for static and scrolling layers; a band outside the layer is refused) and
  `TestParallaxLayerBands` in Brave's both-editions tests (three layers declare and verify a
  band; no camera x over 30000 draws outside; a planted wrong band is caught; banded frames equal
  whole-layer frames byte for byte). Benchmark:
  `src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py`.
- **Defect class**: per-frame work sized by the container, not by what is drawn. Invariant: a
  layer's cleared and blitted area equals the area its draw function can reach (the verified
  band).
