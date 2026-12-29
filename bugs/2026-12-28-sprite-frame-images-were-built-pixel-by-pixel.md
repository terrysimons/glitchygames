# A Sprite's Frame Images Were Built One `set_at` per Pixel

- **Description**: `pixel_utils.create_indexed_surface` and `create_alpha_surface`, which make
  each loaded frame's own image, looked each pixel's glyph up in the color map and wrote it with
  its own `set_at` call. The drawn surface had had an array write since sprite clean-up Task 5b;
  the image had not. Measured on 2026-12-28 (plans/2026-12-28-persistent-sprite-compile-cache.md),
  that loop was 36-41% of every cold sprite load (186 ms of 517 ms for the shipped game and app
  sprites; 1.8 s of 4.4 s for mascot-demo's 43), and it is paid on every launch and every first
  browser visit.
- **Status**: Fixed (a performance fix: results unchanged).
- **Root Cause**: no array builder for the image; the one that existed (`frame_surface.
  build_frame_surface`) served the drawn surface only.
- **Confirmed on the base** (bundle/10): a color map that counts its lookups was asked 2,304 times
  for a 48 x 48 frame of three glyphs (`TestSurfaceBuildersLookUpEachGlyphOnce`: `2304 == 3`
  failed first, alpha and opaque); on the repository's shipped sprites the base's `image` stage
  (`scripts/benchmark_sprite_cache.py`) was 164.6 ms of a 440 ms cold load for 41 game sprites.
- **Fix**: `glyph_codes_to_rgba` turns the rows into one array of code points, reads the color map
  once per distinct glyph and takes the colors by index; `write_rgba_rows` (moved from
  `frame_surface`) writes the frame in one array write. The load is split into text to plan
  (`AnimatedSprite._frame_plan`, `FramePlan`) and plan to frame (`frame_plan.frame_from_plan`),
  both inside the sliced loader's one piece per frame (`ONE_PIECE` counts unchanged).
- **Test gap**: the sprite pixel fingerprints see the drawn surface, never a frame's own image, and
  no test compared the image with an independent builder. New: every frame of every repository
  sprite file, through the whole load and through `compile_file_in_slices`, against the old per-pixel
  loops kept as references (`tests/sprites/frame_surface_reference.py`); synthetic ragged, short,
  long, empty, missing-glyph, padding and non-ASCII rows
  (`TestArrayBuildersMatchThePerPixelOnes`). Proven able to fail: one planted pixel (`rgba[-1, 0] ^= 1`)
  failed all 190 (then 164) comparisons.
- **Defect class**: a per-pixel Python loop building a surface that has a whole-array form. Sweep
  (`git grep '\.set_at('` in src, QuickLook excluded): covered: the loader's two image builders.
  Not covered, by decision (not in the load path or editor-only, owner's call): `BitmappySprite`'s
  image from pixels (`bitmappy_sprite.py`), `animated_canvas.py` (two loops) and the slider
  manager's border lines. Still per pixel in the loader but not `set_at`: `extract_pixel_colors`,
  `needs_alpha_channel`, `convert_pixels_to_*` (the "plan" stage, now the largest cold-load cost).
  Invariant that catches the class: the lookup-count test, which fails for any builder whose cost
  follows pixels instead of glyphs.

## Regression of this fix: frame durations became floats (fixed 2026-12-28)

- **Description**: the new `FramePlan` declared `duration: float`; pydantic's lax mode turned a
  file's `frame_interval = 1` into `1.0`. Two QuickLook golden frames
  (`tests/test_quicklook_golden_frames.py` `[ragged-animated.toml]`, `[rows-edge-cases.toml]`,
  `"duration": 1` vs `1.0`) failed on bundle/10, and saving an edited sprite wrote
  `frame_interval = 1.0` where the base wrote `1`. Timing and replays were unaffected (1 == 1.0).
- **Owner's decision** (2026-12-28): keep the value as read.
- **Confirmed on bundle/10 (6f445e82e)**: `TestFrameDurationsKeepTheFilesNumber` (int loads as
  int; save writes `frame_interval = 1`) and the two QuickLook goldens failed first.
- **Fix**: `FramePlan.duration` is `int | float`: in pydantic's smart mode an exact-type match
  wins, so an int stays an int and a float a float, and the field stays validated (a string or
  None is still refused), with no `SkipValidation`.
- **Test gap**: no test compared a loaded frame's duration with the file's number by type; the
  repository sprite files declare only floats (the whole-number case lives in QuickLook's edge-case
  fixtures, which `ACTUAL_SPRITE_FILES` leaves out). New:
  `test_every_loaded_frame_keeps_the_durations_number_in_type_and_value` (every animated repository
  sprite plus QuickLook's golden sprites, the whole load, the sliced compile and the cache's
  second load; failed first on the two fixtures).
- **Defect class**: a pydantic numeric field fed from a file or user value that silently changes
  the number's type, then is written back or compared by type. Sweep (every `BaseModel` with a
  float-typed field in `src/`, non-test): sprite fields fixed: `FrameStateCopy.duration` (a sibling,
  failed first: a Bitmappy undo/redo turned an int duration into a float; `TestAnimationStateCopy
  KeepsTheDurationsNumber`), `AnimatedSpriteStateCopy.frame_intervals` and `CompiledSprite.
  animation_frame_intervals` (annotations only: neither converts, they hold the dict as given).
  Not sprite, left as is (none is read from a file and written back, or compared by type, as far as
  read): the sound models (`audio/mix.py` `MixPart.volume`, `loop_seconds`, `live_controls.py`
  parameter ranges and defaults, `audio/library.py` `pan`), `lighting/*` parameters, `tint.py`
  `strength`, `scene_start.py`, `events/sprite_spawn.py` `world_x`/`world_y`,
  `api/models/sprite_models.py` `animation_duration`, the games' `sound_rig`/`levels`/`music`, the
  replay and recording-history models. Uncovered by a test: all of those (listed for the owner;
  a sound or level file with a whole-number float field would show the same `1` to `1.0` change
  if it is ever written back).

## Cold load, before and after (indicative, not queued)

`scripts/benchmark_sprite_cache.py --runs 2` (best of 2 per file, 154 shipped sprites in two
groups), run 10 times alternately on the base (bundle/10) and on this branch, dummy driver, the
Mac. **Not queued** (the machine was shared; load average 11.5-13.1 across the 20 runs, recorded
per run), and no run was dropped: read the ratios. Median, then the range over the 10 runs.

| Group | Stage | Before | After |
|---|---|---|---|
| games, apps, engine assets (111 sprites) | cold load | 510.0 ms (506.7-515.3) | **371.1 ms** (365.2-375.2) |
| | frame image (`image`) | 184.2 ms (182.4-188.2) | 44.9 ms (43.2-46.9) |
| | TOML parse | 69.5 ms | 68.2 ms |
| | drawn surfaces | 110.1 ms | 109.6 ms |
| | warm load (memory-cache hit) | 6.2 ms | 5.5 ms |
| mascot-demo (43 sprites) | cold load | 4323 ms (4291-4381) | **2940 ms** (2902-2964) |
| | frame image (`image`) | 1787 ms (1770-1843) | 411 ms (403-420) |
| | TOML parse | 514.0 ms | 513.5 ms |
| | drawn surfaces | 674.8 ms | 675.6 ms |
| | warm load | 27.2 ms | 26.6 ms |

The cold load is 27% (games, apps, assets) and 32% (mascot-demo) shorter; the image step is 4.1x
and 4.3x faster. Parse, drawn surfaces and the warm hit are unchanged, as expected. The
plan stage (`plan`) has no "before" column: the old tree did not split it out. The microbenchmark
(`tests/benchmarks/test_sprite_frame_benchmarks.py`, 32 x 32 opaque plus alpha frame) is 57 us
against 286 us, and 2.5 ms against 15.9 ms for a 320 x 180 one.
