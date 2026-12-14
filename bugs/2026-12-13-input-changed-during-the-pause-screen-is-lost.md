# Input Changed While the Pause Screen Is Up Is Lost to the Paused Game

- **Description**: A player holds a key, a button, a stick or a hat, pauses, and lets it go on
  the pause screen. After resuming, the game still holds it: an `ActionMap` action stays
  `is_held`, and a game that keeps a hat's position from its events still has it pushed. In
  PaddleSlap the paddle keeps moving after the resume until W is pressed and let go again. The
  reverse also holds: a stick or hat pushed on the pause screen and still pushed at the resume
  reads as at rest until it moves.
- **Status**: Open. Triaged and pinned by strict xfails (2026-12-13,
  `triage/pause-scene-held-input`); the fix is the owner's choice (Fix options below).
- **Priority**: Medium. Every example game that reads movement through `ActionMap.is_held`
  (PaddleSlap, Clockwork Keep, Brave Adventurer, Mr. Muncher) keeps a character or paddle moving
  after a pause until the player presses and lets go of the control again. Nothing is lost or
  saved wrong. Games that read movement from polled input (Zombies Ain't My Neighbors,
  `controls.py`) are not affected.
- **Reproduction**: `tests/scenes/builtin_scenes/test_pause_screen.py`,
  `TestInputChangedWhileThePauseScreenIsUp`. A stand-in game (`HeldInputGame`: an `ActionMap` fed
  from its events, as PaddleSlap's is, and a hat position kept from its events) runs on the real
  harness engine through real frames with posted events and stand-in devices
  (`tests/input/stand_in_devices.py`, hot-plugged). SPACE pauses it (the real `PauseScene`
  arrives at the end of that frame), the input changes in a frame of its own while the pause
  screen is up, SPACE resumes, and one more game frame runs. Results, each failing at its final
  assertion (`--runxfail`):

  | Input kind | Before the pause | On the pause screen | Expected after | Got after |
  | --- | --- | --- | --- | --- |
  | key (RIGHT) | pressed | released | not held | held (strict xfail) |
  | joystick button (3) | pressed | released | not held | held (strict xfail) |
  | controller button (X) | pressed | released | not held | held (strict xfail) |
  | joystick stick (x axis) | full right | 0.05, at rest | not held | held (strict xfail) |
  | controller stick (x axis) | full right | 0, at rest | not held | held (strict xfail) |
  | hat 0 | (1, 0) | (0, 0) | (0, 0) | (1, 0) (strict xfail) |
  | joystick stick | at rest | full right | held | not held (strict xfail) |
  | controller stick | at rest | full right | held | not held (strict xfail) |
  | hat 0 | (0, 0) | (1, 0) | (1, 0) | (0, 0) (strict xfail) |
  | key, joystick button, controller button | not pressed | pressed | see open question | not held (passes) |

  The xfails carry `raises=AssertionError`, so a broken set-up (which calls `pytest.fail`)
  cannot pass for the bug. A real game, run once as a scratch check and not kept (PaddleSlap's
  `Game` under `tests/world/frame_harness.running_scene`): W pressed, paddle 1 moving up (y 190
  to 170 in 3 frames), SPACE pauses, W let go on the pause screen, SPACE resumes. After the
  resume `p1_actions.is_held('up')` is still True and the paddle moves on, y 163 to 97 in 10
  frames.
- **Root Cause**: the engine dispatches each event to the active scene only
  (`GameEngine.process_events` through the joystick, controller and keyboard managers to
  `scene_manager.active_scene`). While the pause screen is active the paused scene is set up
  but receives nothing, and `SceneManager._unpause_scene` (`scenes/scene.py`) hands it back
  "as it was": it calls `forget_key_presses()` and nothing else. Nothing tells the paused scene
  what changed while it was behind the pause screen, so state it keeps from events (an
  `ActionMap`'s `_held`, a hat position) stays as it was at the pause.
  - Evidence (instrumented, a scratch pytest plugin wrapping both scenes' input handlers): in
    the key case the game's handlers received RIGHT down, SPACE down and SPACE up; then
    `PauseScene.on_key_up_event` received RIGHT up, followed by SPACE down and up on the pause
    screen. The joystick-stick case is the same shape: the game got the 1.0 motion,
    `PauseScene.on_joy_axis_motion_event` got the 0.05 one. The test also logs the input events
    the game received between the pause and the resume: none, in every case.
  - The pause screen passes what it does not use to the base `Scene` handlers, which drop it.
  - Polled input (`current_input()`, `InputSnapshot`) is read fresh each frame, so polled
    readers are not affected (by reading and by Zombies' design; not measured here: the dummy
    driver's keyboard state does not follow posted events).
- **Test gap**: the pause tests (`TestPauseScreen`, `TestPauseSceneBehaviour`,
  `TestAPausedSceneStaysSetUp`) called the scenes' handlers directly and checked switching and
  the scene's lifecycle; "handed back as it was" was tested as a virtue. No test ran a pause
  through real frames with a game that keeps held state from its events, and the transition
  and playback-scope held-input tests (`tests/world/test_transition_input.py`,
  `tests/replay/test_playback_scope.py`) were not mirrored for the pause.
- **Defect class**: a scene handed back after another scene took the event stream gets none of
  what changed meanwhile. As a property: for every hand-back (unpause, end of a playback scope,
  a dialog closing), each release, each control's latest motion and each device change that
  arrived while the scene was away reaches it once, before its first frame back.
- **Sibling sweep** (scenes that take over and hand back):
  - Pause screen (`PauseScene`, `PAUSES_PREVIOUS_SCENE`): this bug.
  - Dialog scenes (`ui/dialogs.py`: `InputConfirmationDialogScene` and its New Canvas, Load and
    Save dialogs, `DeleteAnimationDialogScene`, `DeleteFrameDialogScene`,
    `ConfirmationDialogScene`): uncovered, the same path (`PAUSES_PREVIOUS_SCENE`, returned to
    through `_unpause_scene`). Their one user, Bitmappy, reads modifier keys from polled input
    (`current_input().key_pressed`) and starts and ends a canvas drag on the canvas's own mouse
    down and up, so no stuck state was found there (read, not run).
  - Device unplugged while paused: uncovered in the engine, the same class
    (`SceneManager.on_input_device_removed` tells only the active scene). Zombies works around
    it in its own `RosterScene.unpause` (`_drop_pads_no_longer_connected`); other games do not.
  - Playback scope (demo, instant replay): covered, `_hold_latest_control`
    (`replay/playback.py`; bugs/2026-12-13-a-stick-let-go-during-a-playback-scope-stays-held.md).
  - Transitions: covered for the arriving scene (`is_discarded_during_transition` delivers
    releases and motion back to rest). The trigger flaw stays a to-do (plans/future-work.md).
    An unpause through a transition delivers the ride's releases to the paused scene, but not
    the pause screen's.
  - Game-over screens and every game's scene switches (PaddleSlap, Brave Adventurer, Clockwork
    Keep, Mr. Muncher, Zombies): covered by construction. Each switches to a new scene instance
    with a new `ActionMap`, so nothing held is carried over (grep of `switch_to_scene` and
    `next_scene =` in src/games and src/demos).
  - AI console (`ai_console.py`): covered. When it opens it gives the game a KEYUP for each key
    the game saw pressed, and hides those keys from polled input until released. It takes only
    keyboard events, so gamepads pass through.
  - Window focus loss while a key is held: not examined.
- **Fix options** (each by what happens in the reproduction):
  1. **Hold for the scene behind, as a playback scope does** (recommended). While a scene that
     pauses the previous one is active, the engine keeps for the paused scene each release
     (key, mouse and gamepad button up), the latest motion of each stick axis and hat (the
     scope's `_hold_latest_control` rule, the same code, shared), and device changes. The pause
     screen still gets every event as now. When the paused scene is handed back
     (`_unpause_scene`), the kept events reach it once, in order, before its first frame. In
     the reproduction: RIGHT up, the button ups and the 0.05 and 0 stick motions reach the game
     at the resume, so nothing is held; the hat ends at (0, 0); a stick or hat pushed on the
     pause screen ends pushed; a key pressed on the pause screen is still dropped (presses are
     never kept, as in scopes and transitions). In PaddleSlap the paddle stops at the resume.
     It covers the dialogs and the unplugged pad too, so Zombies' `unpause` override could go.
     A recorded session stays deterministic: the kept events come from the recorded live
     events through the same rule on replay.
  2. **Release everything at the pause, as the AI console does.** When the pause screen
     arrives, the engine gives the paused scene a release for each key and button the polled
     snapshot shows held and a rest motion for each stick and hat. In the reproduction the
     let-go cases pass (the game saw the release before the pause). But a stick pushed through
     the whole pause reads as at rest after the resume until it moves, a hat ends centered while
     pushed, and the stick and hat "pushed on the pause screen" cases still fail. Simpler, but it
     trades a stuck control for a dead one.
  3. **Re-read polled input at the resume.** A new hook (`Scene.resume_input(snapshot)` or an
     `ActionMap.sync(snapshot)` the game calls from `unpause`) rebuilds held state from the
     polled snapshot. In the reproduction the `ActionMap` cases pass if every game wires it,
     but the hat position a game keeps itself stays stuck, each game must remember to call it
     (Zombies' override shows how it spreads), and joystick-layer triggers need the game's
     bindings to read right. A patch per game, not a fix in the engine.

  Recommendation: option 1. It is the root-cause fix (the paused scene learns what changed),
  it reuses the scope's latest-value rule instead of a second copy, it fixes every
  hand-back path at once, and it ends in the devices' real state. Add with it the class's
  invariant: one parametrized test that runs each hand-back path (pause, each dialog, a
  scope, an unpause through a transition) with each input kind, and checks the scene ends in
  the devices' state.
- **Open question for the owner**: a key or button pressed on the pause screen and still held
  at the resume is not held in the game afterwards (it passes today, and option 1 keeps it).
  That matches transitions and scopes (presses made elsewhere never act), but it differs from
  sticks and hats, which end in the device's state. The test pins today's behavior as observed.
- **Reporter**: the round-1 re-review of the route-events branch (suspected by reading, in the
  playback-scope bug's sweep); reproduced by Claude
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/scenes/scene.py` (`_unpause_scene`, `_switch_to_scene`
  path, `PAUSES_PREVIOUS_SCENE`), `src/glitchygames/scenes/builtin_scenes/pause_scene.py`,
  `src/glitchygames/ui/dialogs.py`, `src/glitchygames/replay/playback.py`
  (`_hold_latest_control`), `tests/scenes/builtin_scenes/test_pause_screen.py`
