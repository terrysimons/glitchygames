# Live Test Frames Run on the Measured Frame Time

- **Description**: `test_the_golden_plays_back_from_stage_2s_start` (Zombies Ain't My Neighbors'
  member tests, `test_zombies_aint_my_neighbors_golden_route.py`) drew a different last frame in
  some runs: the driver comparison of 2026-12-13 showed cocoa's frames 329-332 differing from
  dummy's, and on 2026-12-11 one dummy run's frame 332 alone differed. Triage:
  `.ledger/briefs/item-zombies-stage2-playback-nondeterminism-report.md`, probe and runs in
  `.ledger/triage-tools/zombies-stage2-driver-diff/`.
- **Status**: Fixed (2026-12-13, `fix/live-frames-run-on-a-fixed-frame-time`, test harness and
  tests only; the engine is unchanged). The owner chose a harness-wide fixed frame time
  (2026-12-13) over a per-helper default and a guard counting measured frames.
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
  0-327 (the playback) had one digest sequence in all 64 runs. On this branch, before each fix,
  the regression tests failed: `step_finishing`'s frames after two slow ones differed
  (`assert [3, 4, 5] == []`), and so did the live loop's (`begin_frames`/`run_frame_step`:
  `assert [1, 2, 3, 4, 5] == []`); after it both pass, and the Zombies test under load (`-n 8`,
  24 repeats) drew identical frames every time.
- **Fix**:
  1. The test harness pins the live frame-time door (`LiveSources.frame_seconds`) to
     `FRAME_SECONDS` (1/60 s) for every test, from the start of its setup to the end of its
     teardown (`tests/live_frame_time.py`, called from `tests/harness.py`'s
     `pytest_runtest_setup`/`teardown`), so every live loop a test runs in process takes it:
     `start()`, `begin_frames`/`run_frame_step`, `GameHost.run_async` and `step_finishing`. A
     replay's frames still take the recording's dt; a test's own pin goes over the harness's.
  2. A test about real frame timing opts out with `@pytest.mark.measured_frame_time(reason=...)`.
  3. `step_finishing` (`tests/replay/playback_fixtures.py`) has no frame-time default of its own
     now (one mechanism: the harness's, which also covers every other live loop);
     `live_frame_seconds=` still pins its frames to another time (the long-frame test of
     `tests/replay/test_playback_scope.py` passes it, instead of changing its mock's return
     value). A measured time is the marker's, not a `step_finishing` argument. Its frame start
     reads `clock.raw_counter_seconds()` (it read `time.perf_counter()`, the same counter, so a
     test that patched the engine's counter moved only one end of the frame).
  4. Regression and branch tests: `tests/test_harness_serves_a_fixed_frame_time.py` (the live
     loop, slow in two frames through a patched `glitchygames.clock.raw_counter_seconds`, draws
     what a quick one does; the measured branch; the door pinned during a test; the guard in an
     inner run) and `tests/replay/test_playback_fixtures.py` (the same through `step_finishing`;
     a given time; the door put back; the measured branch).
  5. The seven per-test pins of the door to `FRAME_SECONDS` became exactly redundant and were
     removed: PaddleSlap's demo-in-game test, two in `test_instant_replay.py`, two in
     `test_playback_scope.py`, two in Brave Adventurer's modes tests.
- **Test gap**: live loops in tests served the measured frame time unless each test (or helper)
  remembered to pin it, and nothing checked that a drawing test's live frames ran on a pinned
  time. Every other `step_finishing` caller pinned it; this one didn't.
- **Defect class**: a drawn frame must depend only on recorded or pinned inputs. A test that
  draws must never feed a measured frame time to scene logic unless it is marked
  `frames_vary(reason=...)`.
- **Invariant** (the guard): no test's live frames take a measured time unless it is marked
  `measured_frame_time(reason=...)`, which the harness enforces by serving every other test the
  fixed time; and a test marked `measured_frame_time` and `draws_frames` must also be marked
  `frames_vary`, and give a reason, or the harness fails it at setup. Proven by a planted pair
  of real-engine tests (unmarked: "is marked measured_frame_time and draws_frames ... mark it
  frames_vary(reason=...) too"; marked: passed) and by the inner run in
  `tests/test_harness_serves_a_fixed_frame_time.py`.
- **Sibling sweep** (the full dummy suite with the harness change): 13 tests changed behavior,
  all about the measured frame time itself:
  - `tests/world/test_finish_frame.py` (10 failed): the module checks the start-to-start time
    `_finish_frame` measures, on a fake clock; marked `measured_frame_time` for the module.
  - `tests/scenes/test_scene.py::TestFinishFrameMeasurement` (1 failed:
    `test_paced_frame_of_fractional_target_records_exact_fps`): the measured time on a patched
    counter. The class is marked; its two other tests expected 60 FPS from a 1/60 s
    measurement, so they passed whatever was measured under the 1/60 s pin (found in review);
    each now fails under a planted wrong measurement (`_set_frame_time` given 1.5 times it).
  - `tests/world/test_gameplay_recording.py::...::test_recording_holds_header_dt_and_events`
    (draws): it asserted the recorded dts differ, which the fake clock's measurements did. It
    now pins the live door to frame times that differ (`VARYING_LIVE_FRAME_SECONDS`), keeping
    its claim and its frame comparison; marking it would have needed `frames_vary`.
  - `tests/test_recording.py::...::test_everything_else_is_delegated`: it checks that the
    recording doors pass the measurement on, so it is marked and expects the measurement
    (0.25); comparing with the inner door's own answer passed under any pin, and it now fails
    when `RecordingSources.frame_seconds` drops the measurement (a planted defect).
  Besides those, the change dropped seven test pins of the door to `FRAME_SECONDS`, which the
  harness now serves (`test_instant_replay.py`, `test_playback_scope.py`, the Brave Adventurer
  modes tests and the PaddleSlap demo-in-game test), and moved `test_playback_scope.py`'s
  long-frame pin into `step_finishing(live_frame_seconds=...)`.
- **Vacuous-pass sweep** (defect class: a test passes whatever is measured because the pin
  equals what it expects): the whole dummy suite ran with the harness pin planted at 1/37 s
  (a scratch plugin outside the tree). Three tests failed, each truly about 1/60 s:
  `test_harness_serves_a_fixed_frame_time.py::test_slow_live_loop_frames_draw_what_quick_ones_do`
  and `test_playback_fixtures.py::test_live_frames_take_the_fixed_frame_time` (they check the
  harness serves `FRAME_SECONDS`), and
  `test_instant_replay.py::...::test_fps_events_posted_before_the_scene_began_play_back[3-0]`
  (its FPS events fall every other frame at 60 FPS). A pin at an odd value cannot catch a test
  that compares with the door's own answer (the delegation test's old form), so tests that ask
  a door directly (`frame_seconds(measured=`) were read too: none other compares with a door's
  answer.
- Earlier, a guard that counted measured frames in drawing tests (the
  reverted commit) flagged 483 drawing tests, 169 of them false positives (a playback scope asks
  the live door and discards the answer): the harness-wide pin made it unnecessary.
- **Not covered**: a game a test runs in a child process measures its own frames. Tests marked
  `frames_vary` for "each frame moves by its measured frame time"
  (`tests/replay/tools/test_scripted_sessions.py`, `tests/world/test_gameplay_replay.py`) may no
  longer vary where their session runs in process: a follow-up, not checked here.
