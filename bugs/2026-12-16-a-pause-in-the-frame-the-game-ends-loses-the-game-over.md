# A Pause in the Frame the Game Ends Loses the Game Over

- **Description**: A scene that asked for two scene changes in one frame got only one of them:
  - Brave Adventurer (both editions), Esc in the frame of the last death: PAUSED, and after the
    resume a still picture with "Lives: 0". The game-over screen never came; only quitting got the
    player out.
  - PaddleSlap, SPACE let go in the frame the last ball dies: the game over came after the resume,
    but the score was in the table twice.
  - Zombies Ain't My Neighbors, start and P in one frame: the start was lost. The last player's pad
    unplugged and P in one frame: the neighborhood played on with nobody in it.
  - Clockwork Keep, a pause or a lost window focus in the frame the elevator leaves: the pause was
    lost, and the next floor played on while the player was away.
- **Status**: Fixed (2026-12-16). The owner chose that the engine keeps both changes, over ignoring
  the pause once a scene is leaving, and over a guard in each game.
- **Priority**: Medium. The window is one frame (about 20 ms), but a frozen game must be quit.
- **Reproduction**: `tests/scenes/test_two_scene_changes_in_one_frame.py`: every two kinds of change
  in every pair of places of a frame, and every three in its logic. Before the fix 84 of the 150
  pairs and 98 of the 125 triples failed.
- **Root Cause**: `Scene.next_scene` holds one scene, and the last one set won. The logic put the
  game-over screen there; the pause, asked for in the frame's events, wrote over it. A transition
  has a slot of its own that always beat `next_scene`, so beside a fade it was the pause that was
  lost, and an earlier fade beat a later plain change.
- **Test gap**: tests checked that `pause()` fills `next_scene`, and that a game's end does, but
  never both in one frame. Clockwork Keep and Mr. Muncher test guards of their own against it, so the
  hole was seen twice and closed for one game each time.
- **Defect class**: one slot for two requests that don't exclude each other: a takeover (a pause
  screen, a dialog), which hands back, and a departure, which does not.
  - The same slot's other victim is fixed with it:
    `bugs/2026-12-16-a-transition-asked-for-on-arrival-is-lost.md`.
  - **Still open**: `switch_to_scene` acts at once, so it still drops a takeover asked for in the same
    frame, and in an event handler it drops what the handler asks for after it (16 of the triage's
    125 pairs; plans/future-work.md, "A direct switch drops a pause asked for in the same frame").
    A switch a kept release asks for is lost as before (the same file).
- **Fix**: each scene holds the two requests apart (`Scene.takeover_asked_for` and
  `change_after_takeover`), transitions included. The takeover is shown, and the departure waits on the
  scene until it is handed back. It then leaves without running another frame of logic, which is
  what saved PaddleSlap's score twice. Of two takeovers, or two departures, the later wins, fades
  included. Both requests are forgotten when the scene is cleaned up, so they go when the
  scene is left for good, the run ends or a demo stops. That also ends an older fault: a transition
  asked for in the `cleanup()` of a scene left by a plain switch played from the next scene. The
  rules are in docs/architecture/event_system.md, "Two scene changes in one frame".
- **Regression tests**: beside the matrix, the same file checks every way back from a takeover, a run
  that ends meanwhile, and a later request. Each game above has its own, with the input posted in the
  frame. Others cover a demo and an instant replay (`tests/replay/`), the elevator's motor, paused
  while it waits (`tests/audio/test_audio_engine_integration.py`), and the next run in the same
  process (`tests/engine/test_engine_lifecycle.py`).
- **Recordings**: a recording that holds the bug stops matching at the frame where the missing change
  now comes. None of the 19 golden recordings holds it.
