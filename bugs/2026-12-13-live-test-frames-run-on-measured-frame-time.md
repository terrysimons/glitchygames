# Live Test Frames Run on the Measured Frame Time

- **Description**: `test_the_golden_plays_back_from_stage_2s_start` (Zombies Ain't My Neighbors'
  member tests, `test_zombies_aint_my_neighbors_golden_route.py`) drew a different last frame in
  some runs: the driver comparison of 2026-12-13 showed cocoa's frames 329-332 differing from
  dummy's, and on 2026-12-11 one dummy run's frame 332 alone differed. Triage:
  `.ledger/briefs/item-zombies-stage2-playback-nondeterminism-report.md`, probe and runs in
  `.ledger/triage-tools/zombies-stage2-driver-diff/`.
- **Status**: Fixed (2026-12-13, `fix/live-frames-run-on-a-fixed-frame-time`, test helpers only;
  the engine is unchanged). The guard for the whole class is written but held: it flags 483
  existing drawing tests (see Sibling sweep).
- **Priority**: Medium. No game defect, but a drawing test's frames changed about one run in four
  under load, which fails the driver comparison on whatever push it lands on.
- **Root Cause**: After the playback, the test ran 5 live frames through `step_finishing`
  (`tests/replay/playback_fixtures.py`), which ends each frame with `_finish_frame`. The live
  frame-time door (`LiveSources.frame_seconds`) returns the measured start-to-start time
  unchanged, and the test never pinned it, though `step_finishing`'s docstring said tests do. The
  live stage-1 scene starts at game time 0 and ticks its TVs with that dt; their static
  (`sprites/tv.toml`, 0.08 s a frame) moves on once the 5 frames' dt passes 0.08 s, which an
  idle machine never reaches and a busy one often does.
- **Evidence**: In the triage's 64 unpinned runs, the largest live dt sum that left the picture
  alone was 0.0798 s and the smallest that changed it 0.1094 s; alone (`-n 0`) 0 of 40 runs
  changed, beside the member's other tests (`-n 8`, a gate running elsewhere) 6 of 24 did
  (frames 330, 331, 332); with the live dt pinned 24 of 24 sequences were identical. Frames
  0-327 (the playback) had one digest sequence in all 64 runs. On this branch, before the fix,
  `tests/replay/test_playback_fixtures.py::test_slow_live_frames_draw_what_quick_ones_do`
  failed with `assert [3, 4, 5] == []` (the frames after two slow ones differed); after it, it
  passes, and the Zombies test under load (`-n 8`, 24 repeats) drew identical frames every time.
- **Fix**:
  1. `step_finishing` pins its live frames' frame time to `FRAME_SECONDS` by default, through
     the same live door the other callers patch, and puts the door back after (a test's own pin
     included). `live_frame_seconds=` gives another fixed time (the long-frame test of
     `tests/replay/test_playback_scope.py` now passes it instead of changing its mock's return
     value); `live_frame_seconds=LiveFrameTime.MEASURED` asks for the measurement. Its frame
     start reading now comes from `clock.raw_counter_seconds()` (it read `time.perf_counter()`,
     the same counter, so a test that patches the engine's counter moved only one end of the
     frame).
  2. Regression and branch tests: `tests/replay/test_playback_fixtures.py` (two slow live frames,
     made slow through a patched `glitchygames.clock.raw_counter_seconds`, draw what quick ones
     do; the fixed, given and measured branches; the door put back).
  3. The per-caller pins in `test_paddleslap_demo_plays_in_game`, `test_instant_replay.py` and
     `test_playback_scope.py` stay: each holds for its whole test, not only `step_finishing`'s
     frames, so removing them is not exactly equivalent.
- **Test gap**: `step_finishing` served live frames the measured time unless its caller
  remembered to pin it, and nothing checked that a drawing test's live frames ran on a pinned
  time. Every other caller pinned it; this one didn't.
- **Defect class**: a drawn frame must depend only on recorded or pinned inputs. A test that
  draws must never feed a measured frame time to scene logic unless it is marked
  `frames_vary(reason=...)`.
- **Invariant** (the guard, held): the draws_frames check
  (`glitchygames.testing.frame_fingerprints.DrawsFramesCheck`) wraps the live frame-time door
  from the setup of each test marked `draws_frames` and not `frames_vary` to the end of its
  teardown, counts the frames it answers with their measurement (a pin replaces the wrapper, so
  pinned frames are not counted), and fails the test when any were. It covers every live loop
  (`start()`, `run_async`, `step_finishing`). Proven on a planted pair of real-engine tests: the
  unmarked one failed ("ran 3 live frame(s) on the measured frame time"), the same marked
  `frames_vary` passed.
- **Sibling sweep**: every `step_finishing` caller is now covered by the default. Run across
  every `draws_frames` test (`--draws-frames-only`, dummy, `-n 8`), the guard flags 483 tests in
  25 files; every one's body passed, so each failure is the guard's alone. By the door's caller:
  169 only through a playback scope (`PlaybackSources.frame_seconds` asks the live door, then
  serves the recording's dt: the measurement never reaches logic, so these are the guard's false
  positives; `test_playback_scope.py`, `test_instant_replay.py`, PaddleSlap's instant replay), and
  314 through real live loops (`SceneManager.start`, `begin_frames`, `run_frame_step`,
  `GameHost.run_async`; 22 files, 175 of them in `tests/world/test_gameplay_replay.py`).
  Held for the owner's decision, as the brief asked when more than about 10 are flagged.
