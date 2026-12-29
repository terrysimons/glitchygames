# The Small Scenes Paid for the Speed Round

- **Description**: Bundle 10's speed fixes made every scene faster except two small ones: the
  combined tree measured PaddleSlap's golden replay 2.1% slower (138 to 141 us a frame) and
  Zombies' 2.5% slower (85 to 87 us), and Zombies' mean `process_events` time was reported 68%
  up (19.4 to 32.5 us). Each fix pays back per sprite, and each also adds a fixed cost to every
  frame; in a scene of four sprites the fixed costs are all there is.
- **Status**: Fixed (a performance fix: results unchanged; goldens 19 PASS).
- **Root Cause** (measured on a tree per fix state, not reasoned: 13 of the 33 first-parent states of
  `bundle/10` after the base were built as detached trees and PaddleSlap's golden was replayed
  in each, alternating, 8 runs; the step where a stage's median jumped names the fix):
  1. **Busy-frame cover** (`DirtyAreaGroup._find_dirty_area`, `Scene.render` +1.1 us): the
     override built a list of the dirty sprites, called `_merge_into_pending` (keyword
     arguments) once or twice per dirty sprite and `typing.cast` five times, where pygame's own
     step is one loop with nothing called. Counted: 7 Python calls for one dirty sprite, 155 for
     75.
  2. **Fixed images** (`sprite_opaque_bounds`, `tick_sprites` +0.7 us): every hitbox of every
     frame asked a sprite that does not declare `IMAGE_IS_FIXED` for its fixed bounds, a method
     call to be told "not fixed" (15 times a frame in PaddleSlap, 0.05 us each: 0.7 us of the 1.1 us that stage rose at the
     merge that brought it).
  3. **World positioning** (`position_world_sprites`, +0.3 us): the once-a-frame read of the
     default snap mode ran even when every world sprite names its own mode (PaddleSlap's do).
  4. **Per-class plans** (`Scene.update`, `Scene.tick_sprites`, +0.2 to +0.5 us): every pass
     opened a removal log (a list, a registration, a close in a `finally`) before looking at a
     sprite, though most frames' nested-sprites pass finds no sprite with the handler; `update`
     also asked the plans for the animated-class table and called `typing.cast` every frame.
     Microbenchmark, `Scene.update` with 1 / 2 / 4 sprites: base 0.38 / 0.59 / 0.95 us, bundle
     0.56 / 0.68 / 0.87 us; the plans win from about four sprites up.
- **Zombies' `process_events` +68%: not a regression.** Replayed 12 times on both trees the mean is
  26.8 against 27.1 us and the median 8.4 against 8.5 us. Five frames (frame 245: 3.3 ms, 290:
  1.2 ms, 277, 310, 0) are 62% of the mean on both trees, the same frames at the
  same cost; a mean over 342 frames moves with how loaded the machine is when they land. The
  earlier 19.4 to 32.5 us compared runs made at different loads. No change made for it.
- **Fix**:
  1. `_find_dirty_area` is pygame's loop, written out as pygame writes it, with its seven
     arguments unpacked as `Any` (no `cast`) and no helper; a group of at most
     `dirty_sprite_limit` sprites is not even counted (it cannot hold more dirty ones). Past
     that, the dirty sprites are listed and the busy-frame cover applies as before.
  2. `sprite_opaque_bounds` reads the plain `IMAGE_IS_FIXED` attribute first and asks for fixed
     bounds only a sprite that says it.
  3. `position_world_sprites` resolves each sprite's mode itself (own mode, else the default,
     which it reads when the first sprite without a mode needs it, and once);
     `_screen_position_with_terms` takes the resolved mode.
  4. The engine group's walk (`SpriteHandlerPlans._call_each_noting`) opens its log at the first
     sprite that runs code (a sprite whose class has no handler runs nothing, so nothing can
     leave before that), `RemovalNotingGroup.end_walk` closes the innermost walk without a
     search, and `Scene` keeps the animated-class table it was handed once and types its update
     list by annotation, not `cast`.
- **Test gap**: the speed fixes were tested for what they computed and for the work they saved
  per sprite, never for the work they added per frame, so a fixed cost was invisible to every test
  and showed only on a replay of a small scene. New tests count the added work (calls, not time),
  each failing first on the Bundle 10 source (run against a copy of it):
  `test_a_quiet_frames_dirty_area_step_calls_no_python_function` (7, 13, 155 calls),
  `test_a_sprite_that_does_not_declare_it_is_never_asked_for_fixed_bounds` (10),
  `test_frame_reads_no_default_snap_mode_when_every_sprite_declares_its_own` (1),
  `test_a_walk_no_sprite_answers_opens_no_walk_log` (2),
  `test_a_frames_update_makes_no_per_frame_typing_or_lookup_calls` (1); and, passing before and
  after, the two that hold the refactored paths to the old rules:
  `test_a_walk_opens_its_log_before_the_first_sprite_that_runs_code` and
  `test_a_walk_closed_out_of_order_closes_only_itself`. Three small-scene benchmarks join
  `tests/benchmarks/test_benchmarks.py` (tick, update, quiet render, four sprites).
- **Defect class**: a fix whose cost is per frame, not per sprite, that a small scene pays in full.
  Invariant: the count tests above; the golden replays are the small scenes, and the table below
  is the check to repeat for any later speed fix.
- **Sweep** of what the other Bundle 10 fixes add per frame (covered / uncovered):
  covered: the four above. Measured and left: the mouse hit test (`note_rect_replaced` on a rect
  assignment) is called 75 times in PaddleSlap's whole golden, 43 in Zombies' first golden: no frame
  cost; `RootSprite.image`'s extra store (0.05 us, a few a frame); the collision memoization
  (`_memoized_collision_rect`, 10 calls a frame in PaddleSlap, paid back by 2.2 us less in
  `check_overlap`). Not covered: the replay tracer's `_apply_sprite_change` (+2.6 us a frame in
  a profile, replay-only, not a game cost); the rest of `tick_sprites` +0.8 us, spread over
  many functions of the sprites' own code (profile, not isolated to one).
- **Timing** (indicative: UNQUEUED, the shared gate queue had four runs waiting; alternating
  rotated order, one fresh process per run, `.ledger/perf-round/replay_stage_worker.py` and
  `stress_worker.py`; median of each run's per-frame median, then median over runs; load average
  10 to 30 during it; BASE = `eac3557ac`, BUNDLE = `b744815df`, FIX = this change):

| Scene (runs) | BASE us | BUNDLE us | FIX us | FIX vs BASE | BUNDLE vs BASE |
| --- | --- | --- | --- | --- | --- |
| PaddleSlap golden (20) | 135.0 | 136.2 | 133.2 | -1.3% | +0.9% |
| Zombies golden (20) | 86.4 | 87.7 | 86.5 | +0.1% | +1.5% |
| Drawing Fire golden (20) | 425.8 | 394.7 | 385.8 | -9.4% | -7.3% |
| frame-300-scroll (8) | 639.2 | 390.1 | 390.7 | -38.9% | -39.0% |
| frame-300-still (8) | 416.6 | 354.3 | 353.4 | -15.2% | -15.0% |
| frame-1000-scroll (8) | 2898.1 | 1097.6 | 1091.4 | -62.3% | -62.1% |
| frame-1000-still (8) | 1459.2 | 986.4 | 989.6 | -32.2% | -32.4% |

  The large scenes keep every gain of the bundle (differences inside the runs' range).
  PaddleSlap per stage (us, median of frame medians): `tick_sprites` 24.6 / 26.0 / 25.7,
  `render_scene` 11.4 / 12.5 / 11.7, `Scene.update` 2.1 / 2.4 / 2.2, world positioning
  5.3 / 5.6 / 5.3, `check_overlap` 16.4 / 14.3 / 14.0. Zombies: `Scene.update` 1.6 / 2.1 / 1.6,
  `render_scene` 36.6 / 37.8 / 36.8. Re-run through the queue before citing as final:
  `~/.claude/tools/gate_queue.py run --label "glitchygames small scenes timing" -- <bench_run.py ...>`.
