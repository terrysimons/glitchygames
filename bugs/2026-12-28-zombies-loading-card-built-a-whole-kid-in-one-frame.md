# Zombies' Loading Card Built a Whole Kid in One Frame

- **Description**: the feature card builds the coming stage's sprites ahead, "a sprite a frame"
  (`sprite_kit.py`, feature plan 9). One of those sprites, a kid, compiles its 94-frame sprite
  file inside that frame: 109 ms in the golden's frame 291 (35 and 24 ms for the next kids)
  where a normal frame takes under 1 ms, a visible hitch (speed round, 2026-12-28). The names
  the profile gave (`FeatureCardScene.dt_tick` -> `_build_ahead` -> `SpriteKit.build_one_toward`
  -> `_build_kid`) are all Zombies' (`src/games/zombies-aint-my-neighbors/`).
- **Status**: Fixed (owner, 2026-12-28: "Both: A now, B planned"; B is the persistent compile
  cache, planned separately).
- **Root Cause**: the unit of building was a whole sprite, and a sprite's cost is its file's
  compile, which varies 60 times between parts (a kid 60-100 ms, a zap 1 ms). Confirmed on the
  base: one `build_one_toward` call built 102 frames (`_create_toml_frame` calls) for one kid.
- **Fix**: the engine's loader is written once as slices (a generator yielding each piece's cost:
  the parse, the checks, each frame built, each frame's drawn surface made, the finish), a plain
  load runs them all, and `AnimatedSprite.compile_file_in_slices` runs them for a game and keeps
  the compile under the key a load uses. The kit compiles every file a part loads
  (`_sprite_files`) `PIECES_PER_SLICE` (12) pieces at a time, then makes the part from the
  cache (3 pieces). A slice is a count of pieces, never a time, so slicing is the same on every
  machine and replay. Result on this machine: the largest slice is a kid file's parse (8-10 ms,
  `tomllib` is uninterruptible); every other slice is about 5 ms. The built sprites are the same
  (every frame's pixels, drawn bytes, duration and hitbox compared; sliced and whole compiles of
  every shipped sprite compared).
- **Test gap**: nothing measured the largest slice of the card's work, so one slice could hold a
  whole file. `test_no_slice_of_building_a_kid_builds_or_draws_more_than_a_dozen_frames` failed on
  the base (102 > 12); `test_no_tick_of_the_card_builds_more_than_a_dozen_frames` covers the card.
- **Defect class**: spread-out setup whose unit of work is not bounded (a slice sized by item, not
  by work). Invariants: the slice-size tests above, and
  `test_every_sprite_file_a_part_loads_is_compiled_in_slices` (no part compiles a file whole, so a
  part that gains a file the kit does not list fails).
- **Sweep**: other time-sliced setup in the repository: the stage's own build takes from the kit
  (nothing compiled), and the Arcade/other games do not slice loads (covered: grep for
  `build_one_toward`, `dt_tick` builders found only this card). Uncovered: other games' scene
  setup compiles files whole inside `setup()` (not frame-sliced by design; their cost is the
  persistent compile cache's, plan B).
- **Not fixed**: a kid file's parse (8-10 ms) stays one slice; the cache (plan B) removes it.
