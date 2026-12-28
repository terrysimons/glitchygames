# The Collision Pass Asked Every Pair Whether Sprite B Was Alive

- **Description**: Follow-on to `2026-12-28-collision-pass-rescanned-the-layers-after-every-callback.md`.
  Bundle 9's rule "a removed or killed sprite is skipped for the rest of the pass" was kept cheap
  by asking `sprite_b.alive()` for every remaining pair after the first callback. That left passes
  WITH hits at about 1.3x the cost they had before Bundle 9 (10 bullets vs 300 enemies, all hitting:
  1,382 us then, 1,779 us after the rescan fix), though in nearly every pass nothing dies.
- **Status**: Fixed (owner, 2026-12-28: "Build it", the kill hook). Confirmed on the base first:
  `TestAPassHearsOfRemovalsInsteadOfAskingPerPair` counts `alive()` questions with a counting sprite
  subclass: 144 questions for 3 bullets x 20 enemies in which nothing dies (expected 0); the two
  `check_single` count test failed first too (2 failed, the count tests). The result tests (below)
  pass on the old and the new code, as they must: the results are unchanged. The walk-lifecycle
  test (a walk is open during every callback, closed after a pass and after a raise) fails on the
  old code on the open-during-callback half.
- **Root Cause**: the pass could not tell that something died, so it asked each sprite each time.
- **Fix**: sprites say so, through the removal hook that already exists. `RemovalNotingGroup`
  (`sprite_calls.py`), whose `remove_internal` is the one door of every `kill()`, `remove()` and
  `empty()`, already notes who leaves during an open walk (`begin_walk` / `end_walk`). `_PassWatch`
  (`collision/layers.py`) opens such a walk on each engine group its watched sprites are in, just
  before the first callback, reads the logs after each callback, and closes them in a `finally`
  (a callback may raise; passes nest). No new mechanism and no class-level state (the first
  version had a class-level listener list; the process-state guard rightly flagged it). Per sprite,
  once, at that moment (`engine_groups_that_hear_every_removal_of`):
  - every group it is in is an engine group: *heard*. It is asked `alive()` only after a walk has
    noted it leaving a group (it may be in another group still, so the answer is still
    `alive()`'s, as before). `kill()` through ANY of its groups is heard, a collision layer or not.
  - alive in some other group (a plain pygame group says nothing): *asked* as before, per pair.
  - in no group: never killed (as before).
  Also `_PassWatch.may_skip` (False until something might be gone) so the pair loop does not call
  `is_gone` at all until then, `before_callback` is called once instead of per callback, and
  `after_callback` compares versions without building a list. The test suite's results are the same
  on both paths: each case is a test parametrized on an engine group and a plain pygame group.
- **Test gap**: Bundle 9 and the rescan fix pinned what is skipped and counted walks and rect
  reads, but nothing counted `alive()` questions.
- **Class**: a question asked per item (cost = pairs) about something that changes rarely and
  could announce itself (cost = changes). Swept: `check_overlap`, `check_single` (both fixed);
  `skipping_removed*` / `call_on_each_present` already use the removal log
  (`2026-12-28-removal-hook-marks-who-left-during-a-walk.md`); other `alive()` callers in
  `src/` (paddleslap's ball check, once per ball per collision, not per pair) are not a pass-sized
  cost. Invariant: the `alive()` count of a pass where nothing died is 0 on engine groups.
- **Semantics** (unchanged, each tested on both paths): kill from the group the sprite is in; kill
  through a second group that is no layer; leaving one of two groups is not dying; killed and put
  back is tested again; removed from its layer; `clear()`; never in a group; mixed engine and plain
  groups; joining a plain group mid-pass then `kill()`; nested passes; a raising callback.
  Not covered by the hook, by design: a sprite only in plain groups (asked, as now).
- **Timings**: `bench.py` in the item scratch dir (one process, four `layers.py` versions loaded side
  by side: BASE = origin/main, Bundle 9 = the shipped skip, rescan fix = bundle/10 before this item,
  heard = this item; 31 alternating rounds with rotating order, 3 dropped from each end by a rule
  fixed beforehand, median per call in microseconds). NOT the quiet-machine queue (owner said no
  queued timing for this item): load average 11-16 at the start, so indicative only. Sprites are
  `DirtySprite`s in a `RemovalNotingGroup` (engine), a plain `Group`, or in no group (as the earlier
  record's table).


sprites in the engine group (RemovalNotingGroup): the hook path (median us per call; heard/BASE):

| case | BASE | Bundle 9 | rescan fix | this item | item / BASE | item / rescan fix |
|---|---|---|---|---|---|---|
| 10 vs 300 miss | 1533 | 1742 | 435 | 436 | 0.28x | 1.00x |
| 10 vs 60 hit | 308 | 456 | 482 | 401 | 1.30x | 0.83x |
| 10 vs 300 hit | 1544 | 2137 | 2360 | 1972 | 1.28x | 0.84x |
| 10 vs 1000 hit | 5230 | 7096 | 7859 | 6444 | 1.23x | 0.82x |
| dense 10 vs 300 | 1610 | 115058 | 5258 | 4681 | 2.91x | 0.89x |
| check_single dense 300 | 171 | 11256 | 539 | 536 | 3.13x | 0.99x |
| same-layer 100 | 2609 | 9026 | 4388 | 3615 | 1.39x | 0.82x |
| same-layer 300 | 23038 | 102949 | 38531 | 30702 | 1.33x | 0.80x |

sprites in a plain pygame Group: the asked path (median us per call; heard/BASE):

| case | BASE | Bundle 9 | rescan fix | this item | item / BASE | item / rescan fix |
|---|---|---|---|---|---|---|
| 10 vs 300 miss | 1508 | 1724 | 430 | 436 | 0.29x | 1.01x |
| 10 vs 60 hit | 316 | 458 | 482 | 505 | 1.60x | 1.05x |
| 10 vs 300 hit | 1542 | 2135 | 2343 | 2399 | 1.56x | 1.02x |
| 10 vs 1000 hit | 5234 | 7079 | 7798 | 8011 | 1.53x | 1.03x |
| dense 10 vs 300 | 1579 | 114661 | 5210 | 5580 | 3.53x | 1.07x |
| check_single dense 300 | 168 | 11195 | 524 | 592 | 3.52x | 1.13x |
| same-layer 100 | 2561 | 8768 | 4271 | 4308 | 1.68x | 1.01x |
| same-layer 300 | 23634 | 105828 | 38393 | 38436 | 1.63x | 1.00x |

sprites in no group (median us per call; heard/BASE):

| case | BASE | Bundle 9 | rescan fix | this item | item / BASE | item / rescan fix |
|---|---|---|---|---|---|---|
| 10 vs 300 miss | 1558 | 1755 | 433 | 436 | 0.28x | 1.01x |
| 10 vs 60 hit | 303 | 410 | 414 | 380 | 1.25x | 0.92x |
| 10 vs 300 hit | 1517 | 2003 | 2050 | 1892 | 1.25x | 0.92x |
| 10 vs 1000 hit | 5091 | 6621 | 6854 | 6283 | 1.23x | 0.92x |
| dense 10 vs 300 | 1574 | 84259 | 4677 | 4540 | 2.88x | 0.97x |
| check_single dense 300 | 158 | 7858 | 433 | 432 | 2.74x | 1.00x |
| same-layer 100 | 2499 | 7282 | 3803 | 3468 | 1.39x | 0.91x |
| same-layer 300 | 22563 | 78699 | 33417 | 30556 | 1.35x | 0.91x |

Load average at the end of the run: 21.6 / 20.6 / 30.1 (1/5/15 min); another builder's static analysis and tests ran during it. Indicative only.

Reading: a pass with hits on engine-group sprites went from about 1.5x BASE with the rescan fix to about 1.25-1.30x; the rest of the cost over BASE is the owner's fresh-rect-after-a-callback rule (the rect memo is cleared and read again after every callback) and one `before/after_callback`, not `alive()`. Plain-group sprites keep the per-pair question (about the same as the rescan fix; the plain-group difference is run noise).

