# A One-Frame Escape Quits the Game After a `next_scene` Switch

- **Description**: A scene that leaves on Escape's press through `next_scene` stayed the active scene
  until the frame's end, so Escape's release, in the same frame, reached its `on_key_up_event`, which
  quits on Escape by default. Measured: an input dialog opened over another dialog quit the game on a
  quick Escape that should only go back to the first dialog.
- **Status**: Fixed (2026-12-29, `fix/a-one-frame-escape-never-quits-after-a-switch`). Follow-up to
  bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md, which fixed
  only a takeover's hand-back to the scene waiting behind it.
- **Priority**: Low to medium: it needs both halves of a key press in one frame, and a scene that
  leaves on Escape and calls the base `on_key_down_event`. It ends the run.
- **Reproduction**: `tests/scenes/test_one_event_one_scene.py`,
  `TestALeavingSceneNeverGetsTheFramesLaterEvents`: a scene goes to another on Escape's press, and
  Escape's release is posted in the same frame. Before the fix `quit_requested` was True.
- **Root Cause**: `SceneManager.deliver_event` made only a takeover's hand-back as the event ended;
  every other `next_scene` waited for the frame's end, with the scene left still receiving events.
- **Test gap**: the 2026-12-15 tests covered the takeover cases only; none put a press and its release
  of an ordinary scene switch in one frame.
- **Defect class**: a scene that has asked to leave still gets the frame's later events (the same
  class as the 2026-12-15 record).
- **Fix**: the owner chose (2026-12-29) that a scene which asked to leave in an event gets none of the
  frame's later input, while the switch itself still waits for the frame's end, so the pinned
  two-changes rule (a takeover first; of two departures the later wins) is untouched. `Scene.ask_for_change`
  tells `SceneManager.note_departure_asked`, and `_drops_outside_transition` (the engine's per-event
  discard hook, which already holds `HeldPresses`) drops the frame's later key and button *releases*
  for that scene (`_withholds_release_from_leaving_scene`). `HeldPresses` notes each release before
  it is dropped, so the next scene never gets one as a stray, lone release.
  - Narrowed from "no later input" to "no later releases": the instant-replay pause test
    (`test_the_games_end_waits_through_an_instant_replay_from_the_pause_screen`) pins that a pause
    pressed in the frame the game ends still reaches the game, so presses and motion still arrive.
    The quit comes only from a release.
  - Only changes asked for during an event count (`dt_tick`'s keep their frame, releases included),
    and a takeover being opened from a non-takeover does not (the takeover keeps the releases for the
    scene behind it). A dialog opening the next one, or going back to the one under it, is withheld
    too, so every scene that leaves on an event follows one rule (the owner, 2026-12-29). The four
    Bitmappy Save and replace-question tests (`test_bitmappy_file_io.py`) post Return or Escape press
    and release in one frame there; they declare the withheld release with `ExpectedDiscards`
    (`_press_and_settle_leaving_the_dialog`) and still check which dialog comes up.
    `test_a_dialog_leaving_for_another_dialog_withholds_the_release_from_both` pins the
    dialog-to-dialog case: neither dialog gets the release. The measured dialog-over-dialog quit was
    not reproducible with a real input box (its focus consumed the key), so the plain-scene case is
    the reproduction.
- **Sweep**: every `next_scene = ...` in the workspace: Brave Adventurer's title (Enter starts the
  chosen game) and death, Mr. Muncher and Clockwork Keep's level changes, PaddleSlap's game over, the
  Zombies scenes' title, intro, attract, feature card, game over and neighborhood switches, Bitmappy's
  dialogs and prompts, the pause and confirmation dialogs. Press-driven ones are covered by the one shared path; the golden replays and `glitchygames verify` are unchanged.
- **Not covered**: "A scene change asked for by a kept release is lost" (plans/future-work.md) is a
  different mechanism (the hand-back overwrites a switch made inside the kept release) and stays open.
