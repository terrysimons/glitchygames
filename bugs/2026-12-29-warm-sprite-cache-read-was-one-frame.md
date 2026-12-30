# A warm sprite-cache read did a whole sprite's work in one frame

Found 2026-12-29 (the browser sprite cache's step 6 measurement), fixed 2026-12-29.

On a second visit with the sprite cache on (`--sprite-cache disk` in the browser), the Zombies
loading card had one frame of 97 ms against 41 ms with the cache off. Every warm run, headed and
headless. The frame was `FeatureCardScene`'s `update_scene` phase, about five seconds in.

- **Cause (measured):** `AnimatedSprite.compile_file_in_slices` read a cached file with
  `layers.read(...)`, which rebuilt every frame of the sprite in that one call, and then yielded
  the stored slice costs doing no work. A cold compile does its work a slice at a time (a frame
  built, a frame's drawn surface made), so no frame held more than one slice. Timed in the page
  (a temporary print around `DiskSpriteCache.read`, removed): `dex.toml` (94 frames) read in 93.2 ms
  of decode; the other eleven files read in 0.8-18 ms. Natively the same read is 31 ms, and a
  cProfile of it puts 48 of 77 ms in `freeze_frame_for_compile` (94 calls). It was a sprite's size,
  not a first-use cost (a second read of a small file is under 1 ms).
- **Test gap:** the tests proved a warm read yields the same costs as a cold compile (decision 11)
  and that its compile equals a fresh one, never how the work was spread: the replay-determinism
  test counts ticks, not the work in each. The speed claim for the cache (warm reads are cheaper)
  held in total, so only a per-frame view showed it.
- **Defect class:** a unit of sliced work that does all of its work before its first slice (or
  after its last) while still yielding the full count of ticks: it passes every test of totals
  and breaks the loading card's promise that no frame holds more than one piece.
- **Fix:** `DiskSpriteCache.read_in_slices` (and `SpriteDiskLayers.read_in_slices`): the file is
  checked and cut into frame rows before the first slice (every refusal happens there, so a read
  that has begun to yield is never a miss), then each slice builds one more frame, and slices left
  over do nothing. `read` is the same generator run to its end, so there is one path. The loading
  card's compile calls the sliced read. The ticks are unchanged (the stored costs are yielded one
  for one).
- **Test (failed first):** `test_a_file_read_by_the_loading_cards_slices_does_its_work_across_the_slices`
  (tests/sprites/test_sprite_disk_cache.py): before the fix all three frames were built before the
  first slice (`assert 3 < 3`).
- **Measured after (headed Chrome, three runs per variant alternating, Zombies title to first
  neighborhood):** the longest frame interval on a warm visit is 47.7-49.3 ms against 41.0-44.0 ms
  with the cache off (97.9 and 98.7 ms before; the figures are in
  docs/architecture/sprite_cache.md, "In the browser"). The slowest warm slice of any Zombies
  sprite is now 3.1 ms natively (the cold compile's is 7.8 ms).
- **Siblings:** the sound cache's reads and the font cache's are not sliced; they are not read
  during a loading card's ticks, but a warm sound read in one frame was not measured here
  (uncovered).
