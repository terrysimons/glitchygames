# Parallax Layers Cleared and Blitted the Whole Screen, and Redrew Whole Layers

- **Description**: Every parallax layer is a full-screen SRCALPHA sprite, `dirty = 2`, cleared and
  blitted every frame, and a scrolling layer redraws its whole surface through the game's draw
  function whenever its offset changes (about 0.5 to 0.7 times a frame). Audit items #1 and #2 of
  the inter-frame tick audit (2026-12-28): about 25% of a Brave Adventurer frame is the blits and
  clears, about 22% the redraws (Brave's dunes 261 us, pyramids 116, near ground 103; Zombies'
  `draw_yard` 22% of its frame).
- **Status**: Part 2 (bands) fixed; part 1 (tile reuse) fixed for Brave's dunes and Zombies' yard.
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

## Part 1: tile reuse (`reuse_tiles`)

- **Fix**: `ParallaxLayer(reuse_tiles=TileAxes.X | TileAxes.BOTH, tile_cache_bytes=...)`: a layer
  whose drawing is a translation of itself composes each frame from cached tiles instead of
  calling the draw function whenever the offset changes. A tile is the draw function called once
  on a scratch surface at (the tile's origin + the offset's fractional part), cropped to the band;
  a frame clears the band and adds the 1 to 4 tiles it is cut from (`BLEND_RGBA_ADD` onto zero is
  an exact copy; a plain SRCALPHA blit is slower and not exact). Per-layer LRU in bytes. Opted in:
  Brave's dunes (`TileAxes.X`, 20 MiB) and Zombies' yard (`TileAxes.BOTH`, 8 MiB). Not opted in,
  by the measurements below: Brave's pyramids (composing their 300-row band costs 1.2x the redraw)
  and near ground (16 rows: 1 us either way).
- **Exactness, and where it stops (the finding)**: a tile is exact only where the draw function
  is given the very numbers a direct redraw gives it, shifted by whole pixels. Floating point
  breaks that in three places, each found by the sweep over real and generated offsets, and each
  answered by drawing that frame directly (the layer's `_offset_can_use_tiles` and
  origin-sum check), never by changing a pixel:
  1. a fractional part exactly 0.5 (round() ties to even, so the parity of the whole part
     matters): tiles are keyed by that parity;
  2. a fractional part within 1e-6 of 0, 0.5 or 1 without being on it (Brave's near ground at
     scroll 0.7, camera 85: offset 59.49999999999999): `world - offset` rounds differently at a
     tile's smaller coordinates, and 41 of 6000 camera positions differed by pixels until
     such offsets were drawn directly;
  3. a tile origin plus the fraction that is not exact (a second tile 800 px away from a small
     offset with fine fraction bits), and negative offsets (origins farther from zero).
  Bit-for-bit over every whole-pixel camera x from 0 to 30000 for Brave's three layers
  (0 of 30000 differ, each), and over the yard's whole camera range: the tests of each opted-in
  layer.
- **Test gap and tests (failed first: the draw function was called on every offset change)**:
  `tests/test_camera.py::TestParallaxLayerReusesTiles` (generic draw function: X and BOTH tiles
  equal a redraw at every position for odd and even widths and five scroll factors; the draw is
  called for misses only: a walk of 500 offset changes draws a handful of tiles; the byte cap
  holds and the oldest goes first; thresholds, negatives and inexact origins are drawn directly;
  a draw that does not translate is caught: a planted fixed marker makes the comparison fail),
  Brave's `TestDunesReuseTiles` and Zombies' yard tests (every camera x of the level and the
  yard's rows and columns plus 1500 scattered points equal a redraw; planted fixed marker caught;
  jittered walk hit rate and cap).
- **Defect class**: per-frame work repeated for a result that is a translation of one already
  made. Invariant: a tiled layer's image equals a direct redraw at every offset it can reach.

## Regression of this fix: Brave's AI behaviour recording was not rebaselined

- **What failed**: the whole-suite run found
  `tests/test_ai_behaviour.py::test_every_ai_behaviour_recording_replays_to_its_end[brave-adventurer-hazards.jsonl.gz]`:
  "Replay diverged at frame 0: sprite ParallaxLayer#1 rect expected [0, 0, 800, 480], got
  [0, 180, 800, 300]". The band difference is the owner's approved one, so the recording, not the
  game, was stale.
- **Cause**: the rebaseline (4fde8c7d9) worked from the goldens and bundled demos of Brave (four
  files). `scripts/ai_behaviour/recordings/` holds a fifth, neither a golden nor a demo, replayed
  only by `tests/test_ai_behaviour.py`; no list the item's checks used held it.
- **Test gap**: nothing tied "every recording of a game" together: each sweep names its own set
  (`every_golden_and_bundled_demo`, `committed_recordings`, `recordings_replayed`), and the item's
  targeted runs picked test files by name.
- **Fix**: rebaselined it the same way (`brave-adventurer --replay-trace OLD --rebaseline NEW
  --headless`: 2400 frames, 1488 differ, first at 0, sprites affected ParallaxLayer#1, #2, #3).
  Field by field, old against new: 157,834 sprite records, the only field that differs is `rect`,
  on ParallaxLayer#1..3; header differs in `measurement_runs` and `rebaselined_from` only; per frame
  `processing_seconds` and `content_hash` hold the new run in front and the old entries one
  deeper, unchanged, in all 2400 frames; frame 0 alone also holds new `audio_seconds` and
  `audio_work` (measured cache-read timings, not content).
- **Defect class**: a set of recordings kept in more than one place, each swept by a list of its
  own, so a deliberate re-baseline of one game misses the copy in the place nobody listed.
- **Invariant and sweep**: `tests/test_every_tracked_recording_has_a_known_home.py`: every
  tracked `*.jsonl.gz` is in one of five known homes (tests/world/golden, tests/fixtures/provenance,
  scripts/ai_behaviour/recordings, a member's `tests/fixtures/replays`, a package's `demos`), each
  with what replays it; a recording anywhere else fails naming it (planted
  `scripts/loose/x.jsonl.gz`: failed), and a home with nothing in it fails as a stale row. Covered:
  all 26 tracked recordings. Not covered: the AI behaviour recordings are replayed only by
  `tests/test_ai_behaviour.py`, which the per-item guard set does not include, so a future
  rebaseline checked by that set alone would still miss one (the common builder rules' guard
  command is the Ledger's to extend).
