# Drawing Fire Walked the Line of Sight Twice to the Same Target

- **Description**: `computer_intent` and `_choose_target` (`drawing_fire/drivers.py`) both ran
  `_can_see` (a ground walk of up to ~110 `ground_y` calls) for the same soldier and the same
  target in one frame. The tick audit (2026-12-28, audit #5) measured 23 calls a frame, 76 us,
  20% of the frame.
- **Status**: Fixed.
- **Root Cause**: staying on the current target needs "can he see it", and the intent then asks
  the same question of the chosen target. The answer was not passed down.
- **Confirmed on the base**: `test_a_soldier_looks_along_the_line_to_each_target_once_in_a_frame`
  spies on `_can_see` for a soldier who keeps his target: 2 calls with identical points, expected 1.
- **Fix**: `_choose_target` returns `(target, can_see)`; `can_see` is the answer it already
  computed when the target is the current one (or the nearest is the current one), None when it
  was never asked, in which case `computer_intent` asks once. Results are identical: no random
  draw moved, `glitchygames verify` 19 PASS, all Drawing Fire tests unchanged.
- **Not changed**: `min(enemies, key=distance)` stays: it is O(enemies) per soldier, a handful
  of `hypot` calls (8 a side), tiny next to the ground walks; no change keeps ties identical for free.
- **Test gap**: no test counted the line-of-sight walks; only results were asserted.
- **Defect class**: the same pure question asked twice in one frame for the same inputs. Invariant:
  the count test (no `_can_see` pair repeats in a frame).
- **Timing**: `computer_intents` for 8 a side, steady state, 300 frames a run, 40 alternating
  runs per side, 4 dropped each end (fixed beforehand), median and range of us per frame,
  through the shared queue (gate_queue.py), 32 runs kept per side.

| | median | range |
|---|---|---|
| base | 340.5 us | 327.1-351.2 |
| after | 224.3 us | 219.8-231.2 |

About 34% less (1.52x faster) for the whole `computer_intents` frame.

Benchmark: `test_benchmark_every_computer_soldiers_intent_in_a_frame`
(`src/games/drawing-fire/tests/test_drawing_fire_benchmarks.py`).
