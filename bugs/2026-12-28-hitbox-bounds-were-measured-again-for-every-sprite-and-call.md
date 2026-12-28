# Hitbox Bounds Were Measured Again for Every Sprite and Every Call

- **Description**: A sprite's visible-pixel hitbox bounds (`collision.bounds.opaque_bounds`) were
  measured by pygame's `get_bounding_rect` again each time they were asked for, though the
  image never changed.
- **What was seen**: Performance audit #7 (Bundle 10). Brave Adventurer's golden replay
  (`golden-classic`, 472 frames) made 32,290 measures through `get_collision_rect`: Player 3,541,
  Scarab 6,726, Cobra 2,100, Scorpion 1,260, and GoldScarab 18,663 on 46 surfaces that are drawn
  once. Sprites loaded from one file each measured the same shared compiled frame (four sprites,
  three frames: 12 measures where 3 are needed).
- **Status**: Fixed for the two cases the engine can know are unchanging. (GoldScarab's special
  case was replaced by the general opt-in: bugs/2026-12-28-sprites-could-not-declare-a-fixed-image.md.)
- **Root Cause**: `opaque_bounds` is deliberately uncached per surface (Clockwork's and Brave's
  sprites redraw their pose into one surface, so a cache keyed by the surface keeps a stale pose).
  The two places that are safe were not using that: `SpriteFrame.opaque_bounds` cached per frame
  object, so frames sharing one compile's never-changed surface (`ENGINE_SPRITE_CACHE`) measured
  it once each; and Brave's `GoldScarab`, drawn once, went through the generic per-call path.
- **Fix**: A frame still sharing the compile's surface keeps its bounds on the compile's
  `SharedFrameSurfaces` (`opaque_bounds_cache`, keyed by the surface), so one sprite's measure
  serves all; a frame that stops sharing measures its own copy. `GoldScarab` measures its image
  when made and answers `get_hitbox_world_rect` with it. Everything else is measured as before.
- **Test gap**: nothing counted measures, and no collision-rect test redrew a sprite in place
  (only `opaque_bounds` itself was tested for that).
- **Tests**: `TestSharedFrames.test_sprites_of_one_compile_measure_each_frame_once_between_them`
  (failed first: 12 != 3), `test_a_frame_that_stops_sharing_measures_its_own_surface`;
  `test_gold_scarab_measures_its_drawn_image_once` (failed first: 3 calls != 0);
  `TestVisiblePixelCollisionRect.test_a_sprite_redrawn_in_place_collides_where_it_is_drawn_now`
  guards the trap: with a planted `id(surface)` cache it fails with the 4 `TestOpaqueBounds`
  in-place tests. Benchmarks: `test_benchmark_hitbox_bounds_of_sprites_sharing_one_compile`,
  `test_benchmark_a_gold_scarabs_collision_rect`.
- **Class**: a value derived from data that cannot change is recomputed per consumer or per
  call. The invariant: caching is allowed only where the engine owns the data's immutability
  (compiled frames), never by surface identity.
- **Sweep**: SpriteFrame (covered, fixed); GoldScarab (covered, fixed); Brave's Player, Scarab,
  Cobra, Scorpion and Clockwork's Tinker redraw in place (correctly measured every call, left);
  Zombies' collision rects never reach `opaque_bounds` in its golden (AnimatedSprite path, already
  per frame); Clockwork, Mr. Muncher, Drawing Fire, Paddleslap: not counted (uncovered).
- **Timing** (30 alternating runs per side, 3 dropped per end, median and range, shared queue):
  see the table below (pending when committed: queued run output at
  `/private/tmp/claude-501/s/879923648656/scratchpad/hitbox/timing-output.txt`; unqueued
  loaded-machine preview: gold scarab rect 0.94 us -> 0.39 us per call; frame bounds, 32 sprites
  of one file, 0.386 us -> 0.074 us per frame).
