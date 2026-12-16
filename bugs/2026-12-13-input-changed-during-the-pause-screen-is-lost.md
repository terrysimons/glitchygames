# Input Changed While the Pause Screen Is Up Is Lost to the Paused Game

- **Description**: A player holds a key, a button, a stick or a hat, pauses, and lets it go on
  the pause screen. After resuming, the game still holds it: an `ActionMap` action stays
  `is_held`, and a game that keeps a hat's position from its events still has it pushed. In
  PaddleSlap the paddle keeps moving after the resume until W is pressed and let go again. The
  reverse also holds: a stick or hat pushed on the pause screen and still pushed at the resume
  reads as at rest until it moves.
- **Status**: Fixed (2026-12-13, `fix/input-changed-while-paused-reaches-the-game`), with the
  owner's option 1 (presses stay out, mouse-button releases in). Triaged earlier the same day
  (`triage/pause-scene-held-input`), when the strict xfails below pinned it.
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

  (The table is the triage's; with the fix each row ends as "Expected after", and the xfail
  marks are gone.) The xfails carried `raises=AssertionError`, so a broken set-up (which calls `pytest.fail`)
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
- **Sibling sweep** (scenes that take over and hand back; status after the fix):
  - Pause screen (`PauseScene`, `PAUSES_PREVIOUS_SCENE`): this bug; covered (the invariant).
  - Dialog scenes (`ui/dialogs.py`: `InputConfirmationDialogScene` and its New Canvas, Load and
    Save dialogs, `DeleteAnimationDialogScene`, `DeleteFrameDialogScene`,
    `ConfirmationDialogScene`): covered, both hand-backs (`next_scene` and an immediate
    `switch_to_scene`), and a dialog opening another. The delete dialogs leave key repeat on:
    bugs/2026-12-13-input-box-leaves-key-repeat-on.md (not fixed here).
  - Device unplugged or plugged in while paused: covered (the invariant's unplugged cases, the
    plugged-in test and the arrival-order test).
    Zombies' `RosterScene.unpause` work-around (`_drop_pads_no_longer_connected`, #215) was
    removed on 2026-12-14 (the owner); its pause-unplug tests pass on the engine alone and fail
    with the engine's removals at hand-back planted off.
  - Frame-edge flags read in an event handler (the re-pause above): PaddleSlap was the only
    one (Mr. Muncher and Clockwork Keep read edges in `dt_tick`); guarded by
    `tests/test_frame_edge_reads_in_event_handlers.py`.
  - Playback scope (demo, instant replay): covered, `hold_latest_control`
    (`replay/playback.py`; bugs/2026-12-13-a-stick-let-go-during-a-playback-scope-stays-held.md).
  - Transitions: covered for releases. This line first called motion covered too
    (`is_discarded_during_transition` delivered motion back to rest). It was not: a trigger, a
    stick let go short of the binding's threshold, and any control still pushed ended wrong, also
    on a ride into the pause screen. Fixed 2026-12-15 with this same latest-value rule
    (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md).
    A hand-back through a transition (`transition_to` the paused scene) does not call
    `unpause()`: `_start_transition` hands the scene back through `_unpause_scene`, which
    delivers. Covered: the invariant's `pause-screen-then-transition-back` path (no takeover in
    the repository resumes that way today). A takeover begun by a direct `switch_to_scene` or
    `transition_to` registers through the same path as `next_scene` (covered).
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
- **Open question for the owner** (answered 2026-12-13): a key or button pressed on the pause
  screen and still held at the resume is not held in the game afterwards. The owner's rule:
  presses made during a takeover never reach the scene behind (the resume key itself is
  pressed there), as in transitions and scopes; sticks and hats end in the device's state.
- **Solution** (option 1, in the base `Scene`, the owner's shape):
  - One registration path, `Scene.wait_behind_takeover`: the `next_scene` setter calls it when
    set to a takeover scene (`PAUSES_PREVIOUS_SCENE`), and `SceneManager._leave_current_scene`
    as it switches or transitions to one (a second call for the same takeover does nothing;
    the owner's ruling, review round 1). It makes the scene the waiting one and the takeover
    its keeper (`_scene_behind`); a takeover opening another (a confirmation dialog opening an
    input dialog) passes on the scene behind it and the presses it has seen. The scene behind
    always records the latest takeover it waits behind, a dialog gone back to included.
  - While a takeover is active, `SceneManager` shows each input event to
    `Scene.keep_input_for_scene_behind` before the takeover's own handler (key down explicitly,
    before the debug overlay's F3/F4, every other `on_*_event` through `__getattr__`), and
    device changes to `keep_device_change_for_scene_behind`. Kept: the release of a key, mouse
    button, joystick button or controller button whose press the takeover never saw; the latest
    value of each stick axis and hat (`replay/playback.py`'s `hold_latest_control`, the playback
    scope's rule, now public and shared, not copied); each device added or removed. Presses are
    only noted (since 2026-12-16 by the scene manager, `HeldPresses`, so a key the game holds that
    repeats there is still the game's:
    bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
  - The waiting scene gets them once, through `Scene.receive_input_kept_while_away`, which
    ends the registration and takes what was kept before delivering it, in arrival order
    (device changes in their place, so nothing of a device comes after its removal).
    `Scene.unpause()` calls it before `switch_to_scene(self)` (since 2026-12-15 through
    `SceneManager.unpause_scene`, which in an event handler does both once the event is over);
    `SceneManager._unpause_scene`
    calls it for a dialog that switches back itself or a transition back, naming the takeover
    it leaves, so after `unpause()` it delivers nothing, even when a delivered event asked for
    a new takeover (which registered anew and keeps its own). A kept mouse release reaches the
    button's own handler, then the generic one, as `MouseEventManager` gives it, but the base
    scene does not hit-test it against its sprites (the pointer's position was the takeover's:
    the owner's ruling, review round 1), and no drop event is made. Every `unpause` override
    must call `super().unpause()` (`tests/test_unpause_overrides_call_super.py`).
  - Recordings stay deterministic: what is kept is computed from the dispatched events, which
    a replay serves the same, so nothing new is recorded and every golden and bundled demo
    replays unchanged (`uv run glitchygames verify`: 19 of 19, 8 goldens and 11 demos).
  - PaddleSlap paused again at every resume that delivered a key-up: its `on_key_up_event`
    read `just_released('pause')` alone, an edge that stays set from the pausing release until
    the next `dt_tick`'s `begin_frame`. It now pauses only when the event is the pause key's
    own release; the pause tests' stand-in `Game` does the same.
- **Tests** (each shown failing before the fix):
  - `TestInputChangedWhileThePauseScreenIsUp`: the 9 strict xfails now pass, marks removed; the
    "pressed during" test's docstring states the owner's rule.
  - `TestEveryHandBackEndsInTheDevicesRealState`: the class invariant. Every hand-back path
    (the pause screen, resumed or left by a transition back; the input, delete-animation,
    delete-frame and confirmation dialogs; a confirmation dialog then an input dialog; and a
    confirmation dialog with an input dialog over it that goes back to it, then back to the
    game, review round 1's R1-1) times every input kind (key, mouse button, joystick and
    controller buttons, both sticks, the hat) times let go / pushed / unplugged during, 152
    cases. The R1-1 path failed 18 tests before `wait_behind_takeover` kept the latest takeover
    on its early return, and fails them again with the old early return planted. Each change is several events (a
    button let go, pressed and let go; a stick through four values; moves, then the device
    unplugged), and the game's view after the hand-back (held actions, the stick action's
    value, each axis's and hat's raw value, the mouse buttons, the devices) must equal that of
    a new game run through the same input with no takeover, without the presses made during it
    and their releases. Plants (review round 1): "first value wins" fails 63, "wrong axis value"
    (a delivered joystick value halved) fails 21, "devices first" fails the 21 unplugged stick
    and hat cases; "skip the delivery" fails 144 tests of the file. The first version (114 cases, one event each, a yes/no check) failed 90
    under "skip the delivery".
  - `TestTheHandBackDelivery` (review round 1, each failing before its fix): each hand-back
    path delivers once; a takeover a delivered release asks for (the review's probe) keeps its
    own input (it fails only with both guards planted off: the takeover named at
    `_unpause_scene` and the registration at the switch, which also re-registers); a stick
    moved then its pad unplugged arrive in that order; a direct
    `switch_to_scene` and a `transition_to` to the pause screen keep input; F3 and F4 pressed on
    the pause screen have no release delivered; a kept mouse release is not hit-tested against
    the game's sprites. The F3/F4 test passed before the change: the keyboard manager's chord
    event (`on_key_chord_down_event`, through `__getattr__`) already noted the press. Its plant
    (note after the overlay and no chord note) fails it.
  - `test_a_device_plugged_in_during_is_the_games_after`, on every hand-back path: a stick
    plugged back in during the takeover is the game's after. Plant "drop device additions":
    all 6 fail.
  - `TestAMouseReleaseHandedBack`: left, middle, right and an extra button's kept release reach
    the button's own handler, then the generic one.
  - `TestAHandBackReplays`: a recording of hold, pause, let go, resume replays without
    divergence. Plant "deliver only in live runs": it diverges at frame 9.
  - PaddleSlap (`TestPaddleslapPauseAndResume`): W let go on the pause screen, the paddle stops
    after the resume; a key-up in the resuming batch does not pause again. Plant PaddleSlap's
    old check: both fail.
  - `tests/test_frame_edge_reads_in_event_handlers.py`: no `on_*_event` handler reads
    `just_pressed(action)`/`just_released(action)` unless joined by `and` to the handler's event
    being that action (`get_action(event) == action`, `action in get_actions(event)`, or a
    local name assigned one). Plants: PaddleSlap's old check, and the review's
    `get_action(event) is None or just_released('pause')`, each fail it; the old, looser rule
    accepted the `or`, another action and another event's lookup.
  - `TestAPausedSceneStaysSetUp`: unpausing forgets key presses, checked by its effect (a
    recorded Q's release does not quit), not by call count. Plant: remove both forgets, it fails.
- **Reporter**: the round-1 re-review of the route-events branch (suspected by reading, in the
  playback-scope bug's sweep); reproduced by Claude
- **Date Reported**: 2026-12-13
- **Files**: `src/glitchygames/scenes/scene.py` (`Scene.next_scene`,
  `keep_input_for_scene_behind`, `receive_input_kept_while_away`, `unpause`;
  `SceneManager.__getattr__`, `on_key_down_event`, the device notifications, `_unpause_scene`),
  `src/glitchygames/replay/playback.py` (`hold_latest_control`),
  `src/games/paddleslap/src/paddleslap/__init__.py` (`on_key_up_event`),
  `tests/scenes/builtin_scenes/test_pause_screen.py`, `tests/test_unpause_overrides_call_super.py`,
  `tests/test_frame_edge_reads_in_event_handlers.py`,
  `src/games/paddleslap/tests/test_paddleslap.py`
