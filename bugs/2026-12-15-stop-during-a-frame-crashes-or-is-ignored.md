# Ending the Run During a Frame Crashes It or Is Ignored

- **Description**: A game that called `scene_manager.stop()` (or `terminate()`, or
  `switch_to_scene(None)`) while a frame ran crashed, or went on as if nothing was asked. Which one
  depended on where it asked:
  - in `dt_tick`, an event handler (a raw-event scene's too), a supervisor, `camera_target()`,
    `update()`, a sprite's `update()`, `render()`, or the pause screen's logic, the game ended with
    `MissingValueError: the scene manager's active scene is missing`, exit status 70;
  - in a `setup()` or `cleanup()` the stop was lost: the game went on, and the scene being left was
    cleaned up twice;
  - in a demo or an instant replay it was logged as "Playback failed", and it then closed the
    player's game too, not only the playback.
- **Status**: Fixed (2026-12-15). The owner chose that all three end the run after the frame in
  progress. The triage report is in the Ledger (`.ledger/briefs/item-stop-and-restart-report.md`).
- **Priority**: Medium. No workspace game calls `stop()`, but it is public and its name says what a
  game author wants.
- **Reproduction**: `tests/engine/test_engine_lifecycle.py`, `TestEndingTheRunFromAnywhere`: a real
  engine run for each place a game's code runs, with each way to end it. Before the fix all 50 cases
  failed: 35 with the error, 15 going on.
- **Root Cause**: `terminate` took the active scene away at once, while its callers (the frame, or
  the switch that was running the `setup()`) still needed one. The frame then drew no scene and
  raised; the switch carried on and made its own scene active, undoing the stop.
- **Test gap**: every test of `stop()` in a handler delivered the event with
  `GameEngine.process_events()`, outside a frame, so nothing needed the scene afterwards. No test
  ended a real run from inside a game's code except by `quit()`.
- **Defect class**: code that a frame or a scene switch calls tears down what its caller still uses.
  - `quit()`, a window close and `quit_requested` were never affected: they only ask.
  - **Still open**: a scene change a kept release asks for during `unpause()` is lost,
    `switch_to_scene(None)` included (plans/future-work.md, "A scene change asked for by a kept
    release is lost"). `sys.exit()` in a game ends the process without its scenes' `cleanup()`
    (plans/future-work.md, "`sys.exit()` in a game skips its scenes' `cleanup()`"). A played scene
    that sets `quit_requested` itself still closes the player's game, and a stop in the first
    scene's `__init__` does nothing (both in plans/future-work.md).
- **Fix**: while a frame runs, or a switch is being made, `SceneManager.terminate` and
  `switch_to_scene(None)` only mark the run as over (`_end_run_after_this_frame`); the frame loop
  stops after the frame and `end_frames` tears the run down, as for a quit. A scene played by a demo
  or an instant replay ends only its playback, as its quit does.
- **Regression tests**: the 50 cases above check that the frame that asked is the last, that it is
  presented, and that each scene set up is cleaned up exactly once. Beside them: the frame's later
  events (`tests/scenes/test_one_event_one_scene.py`), demos and instant replays from five places and
  from the playback's own cleanup (`tests/replay/test_playback_scope.py`), the browser's awaited loop
  (`tests/test_host.py`) and an inner game (`tests/engine/test_inner_game.py`).
- **Found in review, fixed with it**: a run that ended during a transition left it to the next run in
  the same process, which then played the last run's fade first (older; `SceneManager.begin_run`
  clears it now). Tests: `test_a_run_ended_during_a_transition_leaves_none_for_the_next_run` and the
  one before it.
