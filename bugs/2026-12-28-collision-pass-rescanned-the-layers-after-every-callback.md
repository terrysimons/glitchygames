# The Collision Pass Rescanned Both Layers After Every Callback

- **Description**: Bundle 9's removed-sprite skip (`2026-12-28-collision-pairs-used-a-moved-sprites-old-rect.md`,
  follow-up) rebuilt "who was removed or killed" after every callback by walking both layers and
  asking every snapshot sprite `alive()`, so a pass cost callbacks x layer size. 10 bullets all
  overlapping 300 enemies went from 1.4 ms to 78-108 ms; `check_single` against 300 from 0.14 to 7.4 ms.
  No-callback passes also paid +14-16% for building the alive set up front. PaddleSlap, Clockwork Keep
  and Brave Adventurer all call this path (their goldens have few overlaps, so it cost 0.6-2% there).
- **Status**: Fixed. Confirmed on the base first: `TestAPassDoesNotRescanTheLayersAfterEveryCallback`
  counts walks of a layer (a counting list as the layer's storage): 201 walks for 4 x 50 callbacks
  against 9 for 4 x 2 on the Bundle 9 tree (2 of its 3 tests failed first; the third guards the
  removal case).
- **Root Cause**: removal state was recomputed unconditionally after each callback instead of when
  something changed.
- **Fix** (`collision/layers.py`): `CollisionLayer.version` counts membership changes (add, remove,
  clear that changed it). `_PassWatch` walks the layers again only when a version changed; `alive()`
  is asked when a sprite is about to be tested (equal to asking after the last callback, since only a
  callback changes it); the alive set is built once, just before the first callback, so a pass with no
  callback pays nothing; the pair loop asks nothing until a callback has run. Also (owner,
  2026-12-28, audit finding 3): `check_overlap` memoizes each sprite's collision rect for the pass
  and clears the memo after every callback, so rects are read fresh after a callback exactly as before
  and read once between callbacks (a same-layer pass read each sprite's rect once per earlier sprite).
  Every semantic the collision tests pin is unchanged (removed mid-pass skipped, removed and added
  back, a callback killing a third sprite, moved sprites seen, `clear()`).
- **Test gap**: Bundle 9's tests pinned what is skipped, not what the pass costs; wall-clock
  claims cannot be in the suite, so nothing counted work. Now counted in walks and rect reads
  (`test_each_sprite_rect_is_read_once_between_callbacks_and_fresh_after_one` fails on the shipped
  code on the read count), plus benchmarks (`test_benchmarks.py`: dense 10x300, same-layer 300).
- **Class**: derived state recomputed per event instead of per change (cost = events x state size).
  Swept: `check_single` (same defect, fixed); `CollisionLayer.sprites` returns the live list, so a
  caller that edits it directly instead of add/remove/clear does not bump the version (grep: only
  reads in `src/`: paddleslap, debug panels); the scene dispatch loops from the earlier sweep walk
  snapshots without a rescan (not affected). The invariant is the walk-count test.
- **Timings** (`bench.py` in the item scratch dir: one process, the three `layers.py` versions loaded
  side by side, 31 alternating rounds with rotating order, 3 dropped from each end by a rule fixed
  beforehand, median [min-max] of per-call microseconds; NOT the quiet-machine queue: load 15-17 at
  start, indicative; the perf round measures properly). BASE is origin/main's `layers.py`, shipped is Bundle 9's.

| case | BASE | Bundle 9 | fixed | fixed / BASE |
|---|---|---|---|---|
| 10 vs 60 miss | 276.6 | 316.3 | 81.7 | 0.30x |
| 10 vs 300 miss | 1382 | 1561 | 392 | 0.28x |
| 10 vs 1000 miss | 4596 | 5197 | 1325 | 0.29x |
| 10 vs 60 hit (1 each) | 275.7 | 390.4 | 365.1 | 1.32x |
| 10 vs 300 hit | 1382 | 1856 | 1779 | 1.29x |
| 10 vs 1000 hit | 4629 | 6110 | 6035 | 1.30x |
| check_single 1 vs 300 miss | 139.1 | 177.9 | 142.0 | 1.02x |
| check_single dense 60 | 29.3 | 399.3 | 75.3 | 2.57x |
| check_single dense 300 | 146.7 | 7712 | 373 | 2.54x |
| dense 10 vs 60 | 277.6 | 4570 | 787 | 2.84x |
| dense 10 vs 300 | 1434 | 82044 | 3968 | 2.77x |
| same-layer 30 | 209.6 | 418.4 | 298.5 | 1.42x |
| same-layer 100 | 2294 | 6988 | 3315 | 1.45x |
| same-layer 300 | 20783 | 74760 | 28774 | 1.38x |

  Misses are 0.3x of BASE (the rect memo). The remaining cost over BASE on hit cases is the owner's
  Bundle 9 semantic itself: after the first callback every pair asks whether sprite_b was removed or
  killed (one `alive()` per pair for sprites in a pygame group; 1.35x BASE on hit10 with grouped sprites,
  equal to Bundle 9). A cheaper kill check would need the sprites to say when they die. The owner chose to build it
  (2026-12-28): bugs/2026-12-28-collision-pass-asked-every-pair-if-sprite-b-was-alive.md.
