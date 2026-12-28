# Future Work Backlog

Suggested during the `feature/debug-overlay`, `feature/engine-world-space` and
`feature/gameplay-replay` sessions (2026-10-17 to 2026-10-20) and not done yet. One line per item, with where it is detailed. Review, then promote items into
`plans/engine-audit.md`, a plan, or BUGS.md, or delete them.

## Game samples, phase 0: re-audit before planning (2026-10-28)

Phase 0 of the game samples feature (plans/2026-10-25-game-samples-design.md, section 0) was to
remove the layer crossings found by plans/2026-10-26-layer-audit.md, taken at `a97efbe9`. PR #111
(Part 3: members' packages under `src/`, the demos as members, engine tests that borrow no member
and import no `scripts.*`, the engine owning every replay tool in `glitchygames.replay.tools`)
removes much of that audit and changes the ground under the rest, so the phase 0 plan waits.
Branch `feature/samples-phase-0-layers` holds no phase 0 work yet. In order:

- [x] **Land #111.** Its Windows CI job fails (Linux and macOS pass); find out why and fix it, or
  confirm another session has it. **Done**: #111 merged 2026-10-28 (checked 2026-11-08).
- [x] **Rebase `feature/samples-phase-0-layers` onto `main`** once #111 is merged. **Done**
  (nothing to rebase): the branch's two commits beyond main only added future-work notes, and
  every one of the 49 lines they added was checked on 2026-11-11 against main's future-work (41
  verbatim, the other 8 reworded or updated there). Its worktree was removed on 2026-11-11; the
  local branch `feature/samples-phase-0-layers` still exists.
- [ ] **Re-run the layer audit** against the new tree, and record what #111 resolved, what is
  left and anything new, against the 2026-10-26 audit (update that file, dated, rather than
  writing another).
- [ ] **Write the phase 0 plan from what is left.** Expected: public controls (`_create_action_map(s)`
  made public, a `Controls` record), the `Game` descriptor and registration by composition (section
  5a), and each game's robot-player script moved into its game as its `cpu.scripted` player,
  built on #111's `record-golden-trace` rather than a new harness.
- [ ] **Coordinate the test-isolation API with engine context sub-plan 2**
  (`feature/engine-context-2-engine-state`; since 2026-11-08 Arcade sub-plan 1, rebased onto main
  as `arcade-1-engine-state`), which rewrites the same resets in `tests/harness.py`: one of the
  two owns them, not both.
- [ ] **Bring the samples design up to date with what landed meanwhile:** #111's seed rule
  (decision 17: `--random-seed` defaults to None and a recording logs the seed it rolled) against
  the design's fixed per-target default seed, and the player roster design
  (`plans/2026-10-28-player-roster-design.md`, moved from `feature/player-roster` on 2026-11-08;
  its open question on players that are not people is this item's) against the design's human
  and ai players.

Carried from the Part 2 session (#109), to settle in the re-audit or the phase 0 plan:

- [ ] **Delete the multiple-console-script selection** in `recording_console_script`
  (`glitchygames.testing.replays` then; `glitchygames.replay.tools.children` since; ruling R1 of
  Part 2): it picks a member's command by the
  recording's game, and nothing outside its tests uses it since the Brave Adventurer launcher
  replaced the per-game commands. Registration by composition (design section 5a) reaches a
  wrapped game through its wrapper, so no target needs a command of its own. Check first that #111
  did not change or start using it.
- [ ] **The moved recordings' stale module fields, and the ledger's key, in this order**: re-key the
  run ledger by sample identity (`<target>:<kind>:<role>`, design section 5) before the samples move
  the recordings again, so that move needs no rename lines; then convert each recording's header
  once so it stops naming the old module (its `game_module` names the deleted examples package)
  and the first frame stops storing the raw module, which is why every moved recording reports a one-frame
  difference when re-measured (or stop recording the raw module: future-features #55); then move the
  recordings into each package's `samples/`. #111 migrated 7 golden headers' stored paths: check
  what it left.
- [ ] **Package data for every game**: a check that each member's wheel carries the data its game
  reads (sprites, sounds, demos, and later `samples/`). #111 added import declarations and sprite
  round-trip checks for every member: see whether it covers this.
- [x] **`plans/future-features.md` has two entries numbered 54 and two numbered 55** (Docs deploys and
  Drawing Fire after the MVP; Recording naming and Swatches). Ask the user whether to renumber;
  other documents may cite the numbers. **Done**: main has no duplicate numbers (checked
  2026-11-08).

## Per-game binaries and CI builds (the owner, 2026-12-06: a to-do for now)

Asked: fix `bitmappy.spec`, give every game a `.spec`, and build each game's per-platform binary in
CI from its spec. Design approved by the owner (2026-12-06); held as a to-do, no branch yet (when
started: `feature/game-binaries`, stacked on `fix/bitmappy-bundle-listening-tunes`, which changes
the Bitmappy spec and its packaging guard).
- The stamp: `bitmappy.spec` never bundles `src/glitchygames/_build_info.json`, so a frozen app reports
  no source revision. The shared engine data includes it; it exists only during a build.
- One thin spec per game beside its project (`src/games/<game>/<game>.spec`; Bitmappy's moves to
  `src/apps/bitmappy/`), the engine data defined once in a shared build helper, each spec adding
  its entry script (`freeze_support()` first) and its own sprites, sounds and demos. Demos
  (`src/demos`) not included unless the owner asks.
- `nox -s build-binary -- <game>...` (no names: all) inside one stamp; `build` follows.
- CI: the existing build steps (Linux, Windows, macOS) build every spec, store each binary, and run
  each headless to replay its golden and print its revision; split into one build job per platform
  if the test jobs grow too long.
- Guards: every game in `src/games` has a spec; the packaging sweep runs on every spec.
- Run-time data stays in the engine's cache locations, never paths into the bundle.
- Verify on macOS and Linux (`nox -s test-linux-ci`) locally; Windows only once pushed.

## Gameplay replay wrap-up (done)

Merged 2026-10-22: `feature/engine-world-space` as PR #94 (`cd5e5f97`) and
`feature/gameplay-replay` as PR #95 (`bb51239d`), both with GitHub's "Squash and merge"; the
local branches are deleted. The decisions made on the way, for the record:

- ~~**Decide `--rebaseline`'s exit code when input was not delivered.**~~ **Done** 2026-10-20
  (the user chose a new code): `ExitCode.REBASELINE_INPUT_LOST` (7); NEW is still written, and
  differing frames alone still exit `SUCCESS` (`ReplayResult.has_lost_input`).
- ~~**Delete the stale `glitchygames.egg-info/`**~~ **Done** 2026-10-20 (BUGS.md #78).
  `game_entry_point`'s search of every installed distribution in
  `src/glitchygames/testing/replays.py` is kept as a guard against the next stray egg-info.
- **The final review fix round's behaviour decisions** (reviewed with the user 2026-10-20):
  - A game's own `sys.exit(0)` during `--rebaseline`: **changed**; it writes NEW and exits
    `REBASELINE_INPUT_LOST` (a plain replay still exits `REPLAY_DIVERGED`).
  - Held keys record their key codes, no format bump (BUGS.md #83): **kept**; `ActionMap`
    gained scancode bindings (see Input).
  - Saves snapshotted as first opened only for `--record-trace` runs: **kept**.
  - Unwritable outputs refused before the run with `CANNOT_WRITE_OUTPUT`: **kept**, and a
    mid-run write failure now exits `CANNOT_WRITE_OUTPUT` too (BUGS.md #82, fixed).
  - Rumble caching joystick handles per count, and playbacks never rumbling: **kept for now**;
    the user chose the rumble door (Gameplay replay, below), which replaces both.
  - A recorded run's wall clock is `recorded_at` plus the frame clock: **kept**; the
    processing-time comparison was built instead (below).
  - Live supervisors' posts made during a scope are re-posted after it, behind the events the
    scope held: **kept** (it is what lets a supervisor end a playback and then post).
- ~~**Push the branch, open the PR and merge it with GitHub's "Squash and merge"**~~ **Done**
  2026-10-22 (PR #95). The branch's commit hashes that BUGS.md, this file and the plans cite
  (`fead138`, `77ed933` and others) stay on PR #95's Commits tab (and on
  `origin/feature/gameplay-replay` until it is deleted).
- ~~**Delete the plan workspace**~~ **Done** 2026-10-20, after an audit put everything worth
  keeping into the plans, docs and module docstrings (the plans stay in `plans/`).
- ~~**Review and commit the close-out fixes**~~ **Done** 2026-10-21 (`34c99ff`): BUGS.md #79,
  #82 and #84, the scope's joystick rumble, `REBASELINE_INPUT_LOST` and
  `PROCESSING_SLOWER`, content hashes and measurement history, scancode bindings (the golden
  fixtures and bundled demo patched and rebaselined), and certifi 2026.10.19 for
  PYSEC-2026-4320.
- Bugs logged on the branch: BUGS.md #83 (a documented limitation; won't fix, 2026-10-31).

## Input

- **Decide the 25 sprite input handlers no dispatch reaches** (2026-12-18, the owner's call
  pending): listed as "dead: to decide" in `UNREACHED_HANDLERS`
  (`tests/test_sprite_input_handlers_are_reachable.py`): `Sprite`'s enter/exit, mouse chords,
  joystick and system-event handlers, `BitmappySprite`'s mouse chords and wheel, the menus'
  enter/exit chain (its `has_focus` outline draws nothing new) and wheel, and `InputDialog`'s
  `on_input_box_cancel_event` and `on_input_box_submit_event`. Delete each (and its
  does-not-raise test) or wire it; the list then shrinks. Also a removal candidate:
  `InputDialog.on_mouse_button_up_event`, reachable but superseded in every dialog scene by
  `_give_the_box_back_the_keys`.
- **The unreached-handler guard checks names** (2026-12-18, a limitation for the owner to decide):
  `tests/test_sprite_input_handlers_are_reachable.py` counts a handler name as reached for every
  class once any sprite's dispatch reaches it, so a `MenuBar.on_key_down_event` (a menu bar is never
  focused) passes, and `InputDialog`'s key handlers and `MenuItem`'s motion and left drag are
  hidden behind other classes' names. It scans only the engine package (`src/glitchygames`):
  Bitmappy's and the games' sprites are not checked. Per-class probing (each widget on the stage,
  driven as a player would) would close the first; adding member packages, the second.
- ~~**Move the example games' positional keys to scancode bindings**~~ **Done** 2026-10-21:
  every control of PaddleSlap (paddles W/S and Up/Down, pause Space), Clockwork Keep and both
  Brave Adventurer editions (movement, jump, interact, run, pause Esc, quit Q) binds a physical
  position (`scancode=pygame.KSCAN_*`; pause and quit too, at the user's call: Q is then the key
  in QWERTY's Q place, A on AZERTY). Fabricated key events (the golden scripts' `press`/`release`, tests)
  take their key's US QWERTY position from `glitchygames.testing.keys.qwerty_scancode`
  (name-based, the same on every machine; it matched this machine's keymap for every key the
  scripts use). The golden replay fixtures and the bundled demo were patched in place (each
  recorded key event given its position; a one-off check proved nothing else changed), not
  re-recorded, and `ScriptedInputSupervisor` posts with `post_input_event`. Later: a rebind
  screen saving `ActionMap.to_dict()` (it already round-trips scancodes).
- **Per-device axis deadzones** (2026-11-01, from the `--axis-deadzone` discussion): the engine
  option is one value for every device and both event layers (a deadzone belongs to the
  physical stick, which `--input-mode` can read on either layer). A player with a drifting pad
  and a precise flight stick plugged in together needs one per device: a saved setting keyed by
  the device's GUID (stable across sessions; instance ids are not), set from a controls screen,
  with `--axis-deadzone` as the fallback. Per-layer options (`--controller-deadzone`,
  `--joystick-deadzone`) were considered and rejected: the same stick would get two deadzones
  depending on the input mode.
- ~~**Name event 1543: SDL's joystick battery update**~~ **Done** 2026-12-07 (the owner;
  `fix/engine-names-joystick-battery-event`; bugs/2026-12-07-joystick-battery-event-counted-as-unhandled.md).
  1543 is 0x607, `SDL_JOYBATTERYUPDATED`; pygame-ce 2.5.8 has no name for it and passes it with no
  fields. It is now `events.JOYBATTERYUPDATED` (`SDL_ONLY_EVENT_TYPE_NAMES`, events/base.py),
  handled as a no-op, recorded under its name, blocked during replays; the "Unknown" debug block
  and `UNKNOWN_SDL2_EVENT_TYPE_1543` are gone. Still to do, only if wanted: re-read the level
  (`Joystick.get_power_level()`, which `JoystickEventProxy` reads once at setup) through the
  devices door and tell the scene (a feature, not built). Other SDL types pygame-ce does not
  name that reached the engine unnamed in a real-SDL probe (pushed with `SDL_PushEvent`):
  `SDL_DISPLAYEVENT` 0x150, `SDL_TEXTEDITING_EXT` 0x305, `SDL_SENSORUPDATE` 0x1200,
  `SDL_DOLLARGESTURE` 0x800, `SDL_DOLLARRECORD` 0x801; each is counted as unhandled if it ever
  arrives. Name and route them (one line each in `SDL_ONLY_EVENT_TYPE_NAMES`) when a hand test
  shows one.
- ~~**Route the monitor-change, clipboard, locale and keyboard-layout events**~~ **Done**
  2026-12-13 (`feature/route-display-clipboard-keymap-events`; the 2026-12-13 pygame event
  audit's gaps 1, 3 and 5). WINDOWDISPLAYCHANGED reaches `on_window_display_changed_event`,
  CLIPBOARDUPDATE `on_clipboard_update_event`, LOCALECHANGED `on_locale_changed_event` and
  KEYMAPCHANGED the scene's `on_keymap_changed_event`; `Scene` handles each silently. On a
  display change the engine re-reads only the desktop the window is checked against
  (docs/architecture/event_system.md, WindowEvents). Open, each the owner's call if wanted:
  re-fit a `FitScreen` window on a new display (it would resize the window mid-run); follow a
  new display's refresh rate in pacing (pacing reads none today; see "Refresh-aware rendering"
  below); hand KEYMAPCHANGED to sprites too (a key-name label sprite; today the scene must pass
  it on). Either display reaction needs a recorded display door first: the desktop and refresh
  reads (`screen_fit.py`) go straight to pygame, which is acceptable only while they drive a log
  line; a reaction that changes what is drawn would make replays differ by machine. The review
  round (2026-12-13) also made the three new notifications held during a playback scope, with
  the APP_* events the held set's comment always named (`PLAYBACK_HELD_EVENT_TYPES`), followed
  the window's display from live events only, and dropped CLIPBOARDUPDATE and LOCALECHANGED in
  the golden-trace harness (`ENVIRONMENT_EVENT_TYPES`; no committed recording held either).
- ~~**ACTIVEEVENT gets a silent `Scene` default**~~ Done 2026-12-15, with the key chords
  (bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md); the raw device events
  got theirs 2026-12-14. Still left to the stubs though they arrive whatever the game does:
  APP_* and DROP* (the owner's call; mouse, MIDI, stick and hat events stay strict on purpose).
- ~~**A stick or hat let go during a demo or instant replay stays held**~~ Fixed 2026-12-13 on
  `feature/route-display-clipboard-keymap-events`: a playback scope holds the latest value of
  each stick axis and hat (`PLAYBACK_LATEST_HELD_EVENT_TYPES`) and delivers it after the scope,
  so the live game ends in the device's real state. The owner, 2026-12-13: the latest value per
  axis and hat replaces the first fix (hold only motion back to rest);
  bugs/2026-12-13-a-stick-let-go-during-a-playback-scope-stays-held.md.
- ~~**A transition takes a joystick-layer trigger's half-way point for rest**~~ Fixed 2026-12-15
  (the owner's option A): a transition holds each axis's and hat's latest value and delivers it as
  the transition ends (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md).
- ~~**`is_discarded_during_transition` still has the rest check nothing uses**~~ Done 2026-12-16 (the
  owner): the function looks at the event's type only, and the test that pinned its old answers is
  `test_motion_of_any_value_and_presses_are_not_delivered_at_once`.
- **A control held since before a transition or a scene switch is unknown to the new scene** (found
  2026-12-15): with no event during the transition or at the switch, a scene with its own
  `ActionMap` reads a stick or trigger that is still pushed as at rest until it moves. (A shared
  `ActionMap` already knows.) Reading the devices again as the scene arrives is not enough by
  itself: an untouched trigger may poll 0.0 on the joystick layer, half pressed, and would fire on
  arrival. Reproduced with stand-ins for transitions; the plain switch is by reading.
- **Stand-in pads' triggers start half pressed in scripted sessions** (found 2026-12-15):
  `PostedPolledInput` (`replay/tools/scripted_sessions.py`) starts every joystick-layer axis at 0.0,
  a stick's rest, but a trigger rests at -1.0 there (BUGS.md #248). A game that polls such a trigger
  in a scripted session sees it half pulled until it moves. Tools and tests only. A
  `DeviceDescriptor` does not say which axes are triggers, so the fix needs each axis's rest value,
  and changing it can change recorded snapshots.
- ~~**Input changed while the pause screen is up is lost to the paused game**~~ Done
  2026-12-13 (bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md): a takeover
  scene keeps releases, the latest stick and hat values and device changes for the scene
  behind it, delivered at the hand-back (the owner's option 1; presses stay out).
- ~~**Zombies' `RosterScene.unpause` work-around is now redundant**~~ Done 2026-12-14 (the
  owner): the override and `_drop_pads_no_longer_connected` (#215) are removed; the engine
  tells a handed-back scene of every device added or removed while it waited, and Zombies'
  pause-unplug tests now guard the engine.
- **A kept key release skips the chord-up handler** (2026-12-13, review round 1): a scene handed
  back after a takeover gets a key let go there through `on_key_up_event` only; live, the
  keyboard manager also calls `on_key_chord_up_event(event, keys held now)`. Delivering it needs
  the keys held at the hand-back as the game saw them (not one line), so it waits until a game
  listens to chord-ups (none does today). docs/architecture/event_system.md names the gap.
- ~~**A scene switching away at once mid-event sends the rest of that event to the next scene**~~
  Fixed 2026-12-15 (the owner): scenes change between events, never during one
  (`SceneManager.deliver_event`), and a closing takeover hands back as its event ends. The kept-key
  item above stays open.
- ~~Any mouse button ends a stroke in Bitmappy~~ Fixed 2026-12-16 (a stroke and a slider drag end at
  the left button's release only), with its sub-item:
  bugs/2026-12-16-another-mouse-button-ends-a-stroke-in-bitmappy.md.
  - ~~In the Delete Animation and Delete Frame dialogs a click beside the text box takes its keys for
    good~~ Fixed 2026-12-16: the five dialogs with a text box give it back at any release, one path.
- ~~A press held still before a drag makes the stroke two undo steps in Bitmappy~~ Fixed 2026-12-17:
  any stroke over 0.1 s was split (moving or not); the single click timer is removed, and one press
  to its release is one undo step:
  bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md.
- **Should the engine send releases for presses held through a focus loss or a transition?** (found
  2026-12-17, review of the hold-still undo fix): SDL sends no release for a key or button held as
  the window loses the focus, and a transition drops the releases of presses made before it
  (`HeldPresses`, `src/glitchygames/scenes/scene.py`). Every game that acts at a release must end
  its own gesture at those moments (Bitmappy does: `AnimatedCanvasSprite.end_stroke`). An engine
  answer (a synthesized release, or one "input lost" call to the scene) would cover every game;
  it touches recording and replay (a synthesized event must be recorded as the engine's own).
- **Shoulder+A with no controller drag active paints pixels nothing submits in Bitmappy** (found
  2026-12-17 in review, predates the hold-still fix; `controllers/strategies.py`, the shoulder
  line fill): with A pressed while the selected frame is hidden, no controller drag starts, so a
  later Shoulder+A line goes into the canvas's pending changes, where only the next mouse stroke's
  end (or a focus loss) submits it, joined to that stroke's step. Reproduce first: hide the
  selected frame, hold A, show the frame, press a shoulder button, then click once with the mouse
  and Ctrl+Z.
- **A mouse click while a controller holds A records its pixel in no undo step in Bitmappy** (found
  2026-12-17, by reading, not reproduced): `AnimatedCanvasInterface._is_controller_drag_active` is
  True while any controller holds A, and the canvas interface then records no pixel, the mouse
  press's included. A mouse drag's later pixels still reach undo (the canvas's drag pixels), so the
  stroke's first pixel is not undone with it. Reproduce first: a pad holding A on the canvas, then
  a left click elsewhere on it, then Ctrl+Z.
- **A left drag with another button's click in it gets no drop** (found 2026-12-16): the mouse
  manager keeps one `mouse_dragging` flag and ends it, with a drop, at any button's release, so the
  left release after it drops nothing unless the mouse moved in between. No Bitmappy code uses a
  drop. Belongs with the mouse manager's release work (who gets a release).
- **Tests post input straight to pygame** (the owner's rule, 2026-12-17: a test's input goes
  through the engine's proxy, `recording.post_input_event`, delivered by the engine's own frame,
  and no test calls an input handler itself). Bitmappy's tests moved first: `RunningEditor` posts
  every event, drop included, with `post_input_event`; the 154 test functions that called a mouse,
  keyboard, controller or joystick `on_*_event` handler themselves, and the helpers that did for
  about 80 more (panning, painting, clipboard, frame clicks, a pad's presses and every file drop),
  run on the real editor, but for 14. `tests/test_tests_post_input_through_the_engine.py` fails
  any use of `pygame.event.post` (and `recording.post_event` of a player's input) under a
  `tests/` folder outside its `ALLOWED_DIRECT_POSTS`, and any Bitmappy test calling an input
  handler outside its `ALLOWED_HANDLER_CALLS`; both lists only shrink. `RunningEditor.run_frame`
  fails any frame whose posted input was not delivered, but for a wheel notch's release and
  discards a call declares with its reason.
  Left:
  - Outside Bitmappy, the 34 listed files (152 posts): the games' and the UI widgets' tests to
    move (`NOT_YET_MOVED`), and the engine's event-path tests (`ENGINE_EVENT_PATH`, the recording
    tests' `post_event` posts among them), whose reason was assigned from a look at each file,
    not an audit: review which truly need an event in pygame's own queue. Their tests that call
    a handler themselves are not scanned yet: only Bitmappy's are.
  - 14 Bitmappy tests still call a handler, each saying why in its docstring. 11 test a handler's
    own contract in a state the running editor never reaches: 5 presses outside a sprite's bounds
    that the engine never hands it, 3 `BitmapPixelSprite` clicks (the editor places none), 2
    controller presses from an instance that is no device (the engine delivers none), and an
    unassigned slot with no selection (the frame's drawing sets one up again). 3 expect what the
    running editor does not do, the owner's decision: 2 film strip clicks expect the frame shown
    once (it is shown three times: the row below), and a slider click expects a film strip drag
    (no place is both: rewrite it as "a slider click starts no strip drag", or drop that half).
  - `DeviceDrivenEditor.unplug` and `plug_in` hand device events to the engine's own
    `process_*_event`, not through the event queue.
  - The scene callbacks a widget or dialog calls once the input reached it (`on_text_submit_event`,
    `on_menu_item_event`, `on_slider_event`, `on_load_file_event`, ...) are not input, and were not
    in scope.
- **One film strip click shows the frame three times** (found 2026-12-17): in the running editor a
  click on a frame reaches the canvas's `show_frame` through the coordinator
  (`film_strip_events.py:68`, `editor.py:1678`, `film_strip_coordinator.py:1150`), then the strip
  sprite's own `show_frame` (`film_strip_sprite.py:170`), then the sprite's scene notification again
  (`film_strip_sprite.py:174`). The result is right, the work three times over, and a selection
  step may be recorded per call. No test counts the shows on the real path: a fix needs a "one
  selection, one show" test on the running editor, and two handler-contract tests in
  test_bitmappy_film_strip_sprite.py expect one show on a strip with no scene.
- **The BUGS.md #120 release route is reached only by strokes begun off the canvas** (found
  2026-12-17): with real input, a press on the canvas gives it pointer capture
  (`hand_release_to_pressed_sprites`), so the canvas gets the release anyway, and
  `test_a_drag_released_outside_the_canvas_is_finished` (test_bitmappy_editor_scene.py) passes
  with the route at `editor.py:764` removed; its docstring describes the old path. Three
  animated-canvas tests still reach the route, none naming #120. Give #120 a test whose stroke
  starts off the canvas (or name it in those tests), and decide whether the route is still needed.
- **Each sprite load adds another up scroll arrow** (bugs/2026-12-17-each-load-adds-another-up-scroll-arrow.md):
  `_create_scroll_arrows` makes a new one per load and never kills the old; one left visible by a
  scrolled strip list stays drawn. Fix with the sweep the record names.
- **A wheel notch is still a click in every scene but Bitmappy's and the dialogs** (found 2026-12-16):
  one off a text box being edited ends the edit, and the text input demo's box opens on it. Setting
  `Scene.WHEEL_NOTCHES_ARE_CLICKS` to False by default would end that for all. It changes what a game
  sees and how a saved recording with the wheel in it replays, so it is the owner's decision; no game
  here uses buttons 4 and 5.
- **Mouse focus outlives a scene switch** (found 2026-12-15): the mouse manager keeps the sprite
  under the pointer (`current_focus`, `events/mouse.py`) when the scene changes, so the next motion
  calls `on_mouse_unfocus_event` on the old scene's sprite. Clearing it at a switch also removes the
  named exception in `tests/scenes/test_one_event_one_scene.py` (`OLD_SPRITE_LOSES_FOCUS`).
- **A controller leaves a slider's box and the rename box in editing** (found 2026-12-16): only a
  mouse press takes the keyboard focus. With a value typed and not committed, A paints with the old
  color, and the box goes on showing the typed text; with a name being typed, A selects a frame or
  paints and the name stays open. Decide whether a controller's button should commit, as a press does.
  - Closing the window commits neither box (run 2026-12-16), and the typed text is no unsaved change.
    With nothing else unsaved the editor quits without asking, and the name or value is lost. With
    other changes it asks; canceling leaves the box open with its text. Decide both together.
- **A right-button drag can leave two text boxes open in Bitmappy** (found 2026-12-16 in review,
  reproduced): press the right button on the name being typed, or in the slider box being edited, and
  let go on another strip's name. The release opens that strip's rename box
  (`FilmStripSprite.on_right_mouse_button_up_event`), but only a press takes the keyboard focus, so
  both have it and the keys go to only one of them. The next click elsewhere ends both.
- **The film strip's rename box lets keys through, and Tab does not commit** (found 2026-12-16,
  reproduced): a slider's box takes every key and commits on Enter, the keypad's Enter and Tab.
  While a name is typed, the keypad's Enter and Tab do nothing, Ctrl+Z undoes a step, and the up and
  down arrows change the animation. If the step undone is an earlier rename of the same animation, the
  typed name is lost: the box is gone from the screen, still holds the keys, and renames nothing.
  `FilmStripEventHandler.handle_keyboard_input` returns False for a key it does not use, so the editor
  goes on to its shortcuts.
- ~~A plain scene raises on a mouse release under `--no-unhandled-events`, even one a widget took~~
  Fixed 2026-12-16 (the owner's choice: `Scene` hands it to the sprites under it, and one over
  nothing still raises): bugs/2026-12-16-a-plain-scene-raises-on-a-release-its-widget-took.md.
- **A mouse release kept for a plain scene raises under `--no-unhandled-events`** (found 2026-12-16 in
  review, reproduced with buttons 1, 4 and 6): a widget's press handler opens a dialog with
  `switch_to_scene`, so the button is let go on the dialog. The release is kept for the scene, and at the
  hand-back `Scene.on_mouse_button_up_event` reports it as over nothing, since a kept release is not
  hit-tested. Off by default for players. Fix: don't report a kept release.
  - The same with no dialog (found 2026-12-17 in the review of
    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md; on main too): a press made
    in the game and let go while the pause screen is up is a kept release. No sprite gets it, so at
    the resume it falls to the stub and raises (`Scene._receive_kept_mouse_release` in
    `src/glitchygames/scenes/scene.py`; `test_the_generic_handler_does_not_hit_test_a_kept_release_either`
    in `tests/scenes/builtin_scenes/test_pause_screen.py` is marked `unhandled_events_allowed` for
    it). Letting go during a pause is a normal player action, so a kept release should count as
    consumed, as a lone release does (`Scene.release_is_lone`).
- ~~Bitmappy's editor raises on the mouse wheel under `--no-unhandled-events`~~ Fixed
  2026-12-16: the editor says it ignores the wheel's turn, and is given no press of buttons 4 and 5
  (`Scene.WHEEL_NOTCHES_ARE_CLICKS`). The engine's own scenes already did; a game's plain scene
  still raises, by design. `tests/ui/test_widgets.py` and `tests/sprites/test_sprite_events.py` hold
  every widget and sprite class to taking a press, its release and the wheel.
- ~~A wheel notch in Bitmappy acts as a mouse release~~ Fixed 2026-12-16
  (`Scene.WHEEL_NOTCHES_ARE_CLICKS`): bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md.
- ~~**The wheel never scrolls a `MultiLineTextBox`**~~ Fixed 2026-12-16: the mouse manager gives the
  turn to the box under the pointer in every scene (`TAKES_MOUSE_WHEEL`), and its notch's press and
  release reach no scene: bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md.
- ~~**A widget pressed and let go elsewhere stays dragging or pressed**~~ Fixed 2026-12-16: pointer
  capture, the sprites under a press get its release wherever it is, once, and no other sprite does
  (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md). Left open there, for the
  owner:
  - A release kept while a takeover was up reaches no sprite (the owner's ruling of 2026-12-13), so a
    slider pressed, paused while held and let go of on the pause screen still drags after the resume.
  - A scene switched away from with a widget held forgets the press at its cleanup, but the widget
    stays drawn pressed.
  - Three hit tests that should agree: `RootSprite.is_release_over_sprite`, `Scene.sprites_at_position`
    and the replay-ghost fix's `sprites_under_pointer` (#408, landed): phrase the click test through
    its rule.
  - ~~`ConfirmationDialogScene` chooses the button under any left release, wherever its press was.~~
    Fixed 2026-12-17 (bugs/2026-12-17-a-confirmation-dialog-chooses-the-button-under-any-release.md).
  - Bitmappy's right release samples a color or toggles onion skin on the film strip under it,
    wherever its press was; its editor's own `on_mouse_button_up_event` still hit-tests.
  - ~~Motion is not captured: a slider dragged off its track stops following until the pointer is
    back.~~ Fixed 2026-12-18: every button's drags and the drop go where the press went, and a text
    box's hover ends at its unfocus (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md).
    Motion itself still goes only to the sprite under the pointer (the owner's option 1).
  - Bitmappy's editor hands every motion and every generic drag to every visible sprite
    (`BitmapEditorScene.on_mouse_motion_event`, `on_mouse_drag_event`) and its left drag to the
    sprites under the pointer (`on_left_mouse_drag_event`). With drags captured in `Scene`, those
    broadcasts could go: kept unchanged on purpose (2026-12-18); a cleanup candidate.
  - The mouse manager keeps one `mouse_dragging` flag for every button (`events/mouse.py`): with
    the left button held and moved, a right click with no motion gets the drop, and the later
    left release gets none. Keep one per button (review of
    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md, Minor 5). (The scene's
    note of where each release went is cleared at the button's next press, which needs no such
    flag: Minor 1, fixed.)
  - Owner's call: a drag of a press the active scene never got (after a switch, on a takeover)
    still goes to the sprites under the pointer, while its release and drop go nowhere. Make it
    strict? The reviewer recommends it (Minor 2).
  - `MultiLineTextBox.on_mouse_motion_event` writes `dirty = 1` on a hover change, which unpins a
    box at dirty 2: use `mark_dirty_for_redraw`, as its unfocus handler does (Minor 3,
    pre-existing).
- ~~**A mouse release or drag over a replay's ghost raises `AttributeError`**~~ Fixed 2026-12-16: the
  same as "A mouse release, drag or drop over a replay's ghost crashes the game" below
  (bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md).
- ~~**A press only a takeover had, let go after the hand-back, reaches the game as a lone release**~~
  Fixed 2026-12-17: a release whose press the scene never saw goes nowhere, quietly
  (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md). Found 2026-12-16 in the
  review of bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md.
- **A press in one scene let go in the next** (found 2026-12-15): the mouse manager's button state
  also outlives a switch, so a scene switched to with a button held gets the drag, the release and
  the drop of a press it never saw. Decide whether a new scene should get only the release, as a
  transition delivers it, or nothing.
- ~~**A press made and let go during a transition reaches the new scene as a lone release**~~ Fixed
  2026-12-16 (the owner): a transition drops the release of a press it dropped (bugs/2026-12-16-a-press-made-during-a-transition-arrives-as-a-lone-release.md). Left open
  there, for the owner:
  - Widgets act on a release alone: a `CheckboxSprite` ticks on any left button release over it.
    Since 2026-12-16 only on the release of its own press, or of one pressed before the scene began
    (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md).
  - A finger or touchpad press made during a transition still arrives as a lone release (`FINGERUP`
    reproduced; `CONTROLLERTOUCHPADUP` by reading).
  - A key pressed and let go during a demo or instant replay reaches the live game as a lone release at
    its end (reproduced): the playback scope drops the press and holds the release.
- ~~**Key repeat on a pause screen or dialog leaves the game's key held**~~ Fixed 2026-12-16: one record
  in the scene manager of who was given each press that is down
  (bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md).
- ~~**A held key repeats its action (a held jump re-jumps on every landing)**~~ Fixed 2026-12-19:
  an ActionMap acts on a key's press only, never on SDL's repeats, unless a binding asks for them
  (`bind(key_repeats=True)`); the repeat answer is the scene manager's delivery-scoped one, shared
  with the quit gate (bugs/2026-12-19-a-held-key-repeats-its-action.md). Its siblings, found in
  the same sweep and not fixed:
  - **Space held into the pause or game-over screen acts on its release** (by reading, not
    reproduced): `PauseScene` and `GameOverScene` note Space on its key-down (`_space_pressed`) and
    resume or restart on the release, so Space held since before the screen opened (PaddleSlap
    pauses on Space's release; a jump held as the player dies) counts as pressed there on its
    first repeat, and its release resumes or restarts unasked. The screens should count only a
    press made while they are up (not a repeat: `is_key_repeat_in_the_current_context`).
  - **`ConfirmationDialogScene` chooses on a repeat** (by reading): Enter, Space or Esc held as the
    dialog opens chooses a button on the key's first repeat there. Same answer as above.
  - **The mascot demo's emotes, switch and toggles act again on each repeat** (by reading): its
    `on_key_down_event` (`src/demos/mascot-demo/src/mascot_demo/game.py`) reads keys directly. The
    demo never turns key repeat on, so it matters only where another context did (a tile).
  - **Bitmappy's Ctrl shortcuts repeat (Ctrl+Z, Ctrl+Y, ...): the owner's call.** Arrow keys
    repeating is wanted in an editor; a held Ctrl+Z undoing step after step may be too (most
    editors do), or may not.
  - ~~**Menus may opt into repeats: the owner's call.**~~ Done 2026-12-19, the owner's decision:
    Brave Adventurer's title (previous/next on the arrows) and the sound board's rows (up/down) bind
    their movement arrows with `key_repeats=True`, so a held arrow keeps moving the selection; their
    choose, quit and note keys still act once. Zombies' roster and feature card bind no arrows in
    their ActionMaps. The invariant (tests/replay/test_held_keys_act_once_per_press.py) follows each
    binding's setting.
- ~~**A key held since before a demo's scene, which repeats in a ride or on a pause screen, ends the demo
  early**~~ Fixed 2026-12-16: the playback counts what the recording's polled input says was down as a
  scene's (the bug record above). A recording from before key codes were recorded plays as it did.
- ~~**A mouse release, drag or drop over a replay's ghost crashes the game**~~ Fixed 2026-12-16: the hit
  test leaves out a sprite with no mouse handlers
  (bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md).
- ~~**A ghost takes the mouse focus from the widget below it**~~ Fixed 2026-12-16 (the owner): the mouse
  manager uses the same hit test (the bug record above).
- ~~**Bitmappy's editor calls every sprite's mouse handlers unguarded**~~ Fixed 2026-12-19: its right release,
  left drag, drag, release and motion ask each sprite first (`sprite_calls`), and the left drag no longer hides a
  handler's own `AttributeError` (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).
- ~~**Games call `dt_tick` on every sprite of their scene unasked**~~ Fixed 2026-12-19: Paddle Slap, Brave
  Adventurer and Clockwork Keep ask each sprite first (`sprite_calls.call_sprite_handler`), and a scan holds every
  member's loops to it (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).
- **No dispatcher hands a menu an enter or exit** (found 2026-12-19, by the review of the plain-sprite fix):
  `MenuBar.on_mouse_enter_event`, `MenuBar.on_mouse_exit_event` and `MenuItem`'s own (`src/glitchygames/ui/menus.py`)
  are called only by the menus themselves on their sub-items, and by tests by hand; no engine input reaches the
  bar's. Either wire them to the mouse manager's focus (`on_mouse_focus_event`, `on_mouse_unfocus_event`) or
  retire them.
- **A key held since a pause screen ends a demo early** (found 2026-12-16, reproduced, a strict xfail:
  `test_one_pressed_on_a_pause_screen_left_for_the_scene_is_let_go_unseen` in
  `tests/replay/test_instant_replay.py`): pressed on a pause screen that is left for a new scene, and let go on a
  pause screen over that scene. The live scene rightly gets no release. A demo or instant replay that starts at
  it doesn't know the press was a takeover's, gives it the release and ends as diverged. The live game goes on
  untouched. Rare: the shared pause screen only resumes or quits.
  - The fix would be a field in the scene's start, written only when needed, as `presses_dropped_before`
    is: the controls down then that only a takeover was given. An engine from before it refuses those
    starts only, but the key that leaves the pause screen is often still down then, so a game with such a choice
    would write it often. The owner decides.
  - Not the way without a field (count a takeover's keys as the scene's when a new scene begins): it
    brings the lone release back to the live game.
- **A pause screen over a pause screen never resumes the game** (found 2026-12-16, reproduced, a strict
  xfail): bugs/2026-12-16-a-pause-screen-over-a-pause-screen-never-resumes-the-game.md.
- ~~**A run stopped in mid-transition leaves its held stick, trigger and hat motion for the next run
  on the same scene manager**~~ Fixed 2026-12-16: `SceneManager.begin_run` clears it, with the
  leftover transition (`test_a_run_ended_during_a_transition_leaves_no_motion_for_the_next_run`).
- **An ordinary `next_scene` switch can still quit on a one-frame Escape** (found 2026-12-15): a scene
  that leaves on Escape's press through `next_scene` stays active until the frame's end, so a release
  in the same frame reaches its `on_key_up_event`, which quits by default. Only a takeover's hand-back
  to the scene waiting behind it was fixed
  (bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md).
  Measured: an input dialog opened over another dialog quits this way when Escape takes it back to
  the first one (no workspace app opens one so). The games' own `next_scene` switches on a press are
  not swept.
- **A scene change asked for by a kept release is lost** (found 2026-12-15 in review; older than
  `SceneManager.deliver_event`): a key is held, a takeover opens, the key is let go there, and the
  takeover closes. The release is delivered during the hand-back, and if the game's release handler
  calls `switch_to_scene` for another scene, the hand-back overwrites it. Reproduced with RIGHT held:
  - the pause screen, resumed in an event (`unpause()`): the game resumes (or the switch asked for
    after the `unpause()` is made) and the other scene is never set up (pinned by
    `test_a_switch_a_kept_release_asks_for_is_not_made`). Outside an event, and before 2026-12-15
    always: the game is cleaned up, the other scene set up and cleaned up, and the game set up again;
  - a delete dialog (`switch_to_scene`) and an input dialog (`next_scene`): the dialog is cleaned up
    twice, and the other scene is set up and never cleaned up, while the game is active. Whatever
    its `setup()` started goes on.
  A handler that sets `next_scene` instead works in all three. No workspace game does it. One way
  out: make the change the release asked for once the hand-back is done. `switch_to_scene(None)`
  asked for during an `unpause()` in an event is lost the same way; a `stop()` is not, however the
  takeover closes (bugs/2026-12-15-stop-during-a-frame-crashes-or-is-ignored.md).
- ~~**A transition asked for in the `setup()` of a scene a transition leads to is lost**~~ Fixed
  2026-12-16 (bugs/2026-12-16-a-transition-asked-for-on-arrival-is-lost.md).
- **`switch_to_scene` in a scene's `setup()` is ignored** (found 2026-12-16, older than that): a title
  switches to an intro whose `setup()` calls `scene_manager.switch_to_scene(level)`, and the intro
  stays. Reproduced on the real engine for each way to arrive (`next_scene`, a fade,
  `switch_to_scene`). `next_scene = level` and `transition_to(level, ...)` in the same `setup()` work.
  Nothing is logged, and the level was set up and is never cleaned up (run): the switch being made
  sets its own scene active after the `setup()`, over the level. What to decide: make that switch once
  the first one is done (`SceneManager._switch_in_progress` knows), or raise an error that names
  `next_scene`. No workspace game does it.
- **A direct switch drops a pause asked for in the same frame** (found 2026-12-16): `switch_to_scene`
  acts at once, or as its event ends. So PAUSED never shows if `pause()` or a dialog was asked for
  earlier in the frame, and whatever a handler asks for after calling it is lost (16 of the 125 pairs
  in the triage; pinned by `test_a_direct_switch_is_made_at_once_and_alone` and
  `test_what_a_handler_asks_for_after_a_direct_switch_is_lost` in
  `tests/scenes/test_two_scene_changes_in_one_frame.py`). With `next_scene` or `transition_to` both
  changes are kept (docs/architecture/event_system.md, "Two scene changes in one frame"). What to
  decide: hold a direct switch back too when a takeover was asked for in its frame, or leave it as
  documented.
- **`sys.exit()` in a game skips its scenes' `cleanup()`** (found 2026-12-15, older than that): the
  `SystemExit` leaves the frame loop, and `GameEngine.start` shuts pygame down without
  `end_frames`, so no scene is cleaned up (run from 17 places; none was cleaned up). BUGS.md #52
  worked around it for Bitmappy's signal handler. What to decide: clean the scenes up on the way out
  (a `cleanup()` that saves or blocks would then run on a signal's exit too), or only say in the docs
  that a game ends with `scene_manager.quit()`.
- **`quit_requested = True` in a played scene closes the player's game** (found 2026-12-16 in review,
  older than that): in a demo or an instant replay, `quit()` and `stop()` end only the playback, but
  the attribute is the run's own flag (run). Likewise a `switch_to_scene(None)` by the live game's
  control event handler, set off by a played scene's event handler, ends only the playback, where the
  same handler's `stop()` ends the run. No shipped game does either. One way out: make
  `quit_requested` read-only for games, with a method the harness and the engine set it through.
- **`stop()` in the first scene's `__init__` is ignored** (found 2026-12-16 in review, older than
  that): no frame or switch is running, so it tears down a run that has not begun, and the game then
  starts. In its `setup()` it works. To decide: end the run before its first frame, or refuse the call
  with an error that says where to call it.
- **A recording of a run that ended before its first frame replays as diverged** (found 2026-12-15):
  a game that ends its run in its first `setup()` writes a recording with no frames, and replaying it
  reports "diverged at frame 0: length recording frames expected 0, got 0", exit status 1, though
  nothing differs (run). Replaying no frames should match, or such a recording be refused by name.
- **A delete dialog whose handler raises after Confirm can delete twice** (found 2026-12-15 in
  review): the Delete Frame and Delete Animation dialogs (`ui/dialogs.py`, `on_confirm_event`) run
  the delete callback, then ask for the switch, which a later handler of the same click that raises
  drops. The dialog stays open with its text still typed, so a second click on Confirm runs the
  callback again (reproduced in both dialogs). Before 2026-12-15 the dialog was already gone, so its
  later handler never ran. It needs a subclass whose handler raises and a caller that survives the
  error; the engine's own dialogs do not raise there.
- ~~**A `stop()` is lost in an instant replay when its handler then raises**~~ Settled 2026-12-15: a
  played scene's `stop()` now ends only the replay, which the error ends too, so nothing is lost
  (bugs/2026-12-15-stop-during-a-frame-crashes-or-is-ignored.md). As found in review: the error drops what the event asked for, and the playback swallows the error, so the live
  game goes on. Before 2026-12-15 the run ended. Outside a playback the error itself gets out.
- ~~**`stop()` in an event handler ends a real frame with `MissingValueError`**~~ Fixed 2026-12-15:
  `stop()`, `terminate()` and `switch_to_scene(None)` end the run after the frame in progress, from
  any place (bugs/2026-12-15-stop-during-a-frame-crashes-or-is-ignored.md).
- ~~**The game-over screen guesses which game to restart**~~ Fixed 2026-12-15: it is told the game, or
  looks behind pause screens, dialogs and other game-over screens
  (bugs/2026-12-15-game-over-screen-restarts-the-pause-screen.md).
- ~~**Turn `--no-unhandled-events` on for every real-engine test**~~ Done 2026-12-15 (the owner's
  yes the same day): the harness sets it for every game a test starts
  (`tests/unhandled_events_raise.py`), and a replay follows its own flag, never the recording's
  (`REPLAY_LOCAL_OPTIONS`). It stays off by default for players.
- **Live play with `--no-unhandled-events` still stops many games on the mouse** (measured
  2026-12-15): tests check only the events they send. Mouse, MIDI, stick and hat events are strict
  by design, so a person running almost any game with the flag loses it at the first mouse
  movement. Of 16 workspace scenes probed (not Bitmappy, nor Brave Adventurer's play scenes), 9
  raise on mouse motion, 8 on a button and 10 on the wheel; only Zombies' six screens take all three
  (bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md). Each scene handles the
  event or declares that it ignores it.
- ~~Child games that tests start with their own command run without `--no-unhandled-events`~~ Done
  2026-12-15: the full suite had 89 tests in 20 files, and the four stand-in goldens the inner
  pytest runs of `tests/replay/test_replay_plugin.py` replay. In 18 of the 89 no scene is ever built
  (a tool runs in place of the game, or the test only makes the engine), so no event can arrive. A
  stand-in game turns the option on itself (`UNHANDLED_EVENTS_RAISE_SOURCE`,
  `tests/stand_in_games.py`), a real game's command names it, no scene raised, and
  `tests/child_games_raise.py` fails a test whose child game runs without it. Left without the flag:
  one of the 18, `tests/test_workspace_sound_peaks.py`, whose children run `--sound-cache-fill`.
- **A scene a test builds by hand runs without `--no-unhandled-events`** unless the test's own
  options have it (measured 2026-12-15): `Scene()` with no options gets `no_unhandled_events: False`
  (`src/glitchygames/scenes/scene.py`), and the harness leaves a test's options alone, so such a test
  passes when its scene drops an event. Two runs that overlap in
  `tests/world/test_gameplay_replay.py`, so their counts don't add up to a total:

  | Run | Tests that build a scene | Have one without the flag | Dropped an event silently |
  | --- | --- | --- | --- |
  | engine, scenes, events, replay, four games | 2948 | 584 | 21 |
  | ui, world, demos, Bitmappy, two games | 2637 | 1727 | 0 |

  The 21 are all in `tests/scenes/test_scene.py` and call a `Scene` handler directly; no other
  silent drop was found in those folders. The others were not measured.

## Sprite QuickLook (`src/quicklook`, 2026-10-29)

- Check the real QuickLook panel and Finder by eye: the automated checks rendered the preview
  offscreen and asked for thumbnails through QLThumbnailGenerator, but no screenshot of the real
  panel was possible from the agent session.
- Film strip preview (spec goal 6) ~~Done~~ 2026-10-29: every frame of every animation, with
  the live animation beside each strip. Check it by eye in the real panel with the rest.
- Idea, brainstormed 2026-10-29, not decided: give sprites their own extension so macOS can tell
  them from other `.toml` files. macOS types a file by its last extension only, so
  `sparkle.gg.toml` is still `public.toml`; `sparkle.toml.ggsprite` (or `.ggsprite`) would work,
  with an exported "GlitchyGames Sprite" type conforming to `public.toml`. Then the extensions
  would see only sprites, other `.toml` files would get Apple's own preview back, and sprites could
  have their own Finder kind, icon and default app (Bitmappy). Costs: every `*.toml` glob in the
  engine, Bitmappy and tools; `Path.stem` becomes `sparkle.toml`; editors and taplo need an
  association. Still open: one extension for static and animated sprites, or two.
- Finder thumbnails can't animate (Finder shows still images only). Options if the thumbnail
  should say more: a better-chosen frame, a small grid of frames, or an "animated" corner badge.
  Not checked yet: whether Finder's preview pane plays the full animated preview.
- **To do (the owner, 2026-11-23): show each frame unshaded and shaded, and the light source.**
  The animated preview draws "both the unshaded and shaded versions of each frame", side by side,
  and marks "the light source in the swift preview from the top-left corner". **No format changes**
  ("just draw it with both in the animated preview"). The owner then decided that sprite files store
  the *unshaded* art and the engine lights it ("the sprite should store the un-shaded version and be
  shaded by the engine", with real physics and multiple light sources; see the engine lighting
  plan). So the preview shows the stored frame as it is, beside the engine's shading of it under a
  default sun from the upper left, and the light marker is a small sun or arrow in the top-left
  corner pointing down and right. The Swift preview cannot call the engine, so it needs the
  lighting's default-sun case in Swift, kept equal to the engine's by a shared golden test.
- Later ideas, not built: hitbox and frame-anchor overlays in the preview; a swatch (palette-swap)
  picker; `[[transition]]` playback; syntax highlighting in the plain-text fallback for
  non-sprite `.toml` files.
- ~~When the engine's `frame_index` bug (below) is fixed, update `Sources/SpriteCore` and
  regenerate the golden frames in the same change.~~ Done 2026-10-31 (BUGS.md #232). (The
  row-normalization one was, 2026-10-30.)

## Bugs found and not fixed yet

| Item | Where | Notes |
|---|---|---|
| ~~A refused dropped sprite file carries on as if it had loaded: its first frame is copied into the canvas's own pixel list, also when another frame is shown, and an AI request reads that list for the current frame (the sprite, its saved file, the picture and undo stayed right in a probe)~~ | `src/apps/bitmappy/src/bitmappy/file_io.py` (`_load_into_canvas`, named `_load_toml_into_canvas` until 2026-12-17) | **Done** 2026-12-16 (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md): the canvas's load answers whether it finished, and the drop and the AI answer stop when it says no; a picture a film strip can't read is shown. |
| ~~A sprite too large to fit the canvas area is not refused by a load~~ | `src/apps/bitmappy/src/bitmappy/canvas_fit.py` | Fixed 2026-12-17: one rule for the New dialog and every load (bugs/2026-12-17-a-load-did-not-refuse-a-sprite-too-large-for-the-canvas-area.md). Open: the start-up `--size` option still sizes its own way. |
| A load that fails after the canvas took the file's sprite (none can from a file's content; only a bug of the editor's own) leaves the editor inconsistent: it is shown, not taken as loaded, and a quit asks (fixed 2026-12-16), but the earlier sprite is not put back. With a failure in `_setup_animation_state` the canvas's current animation is one the new sprite lacks (reading the shown frame raises KeyError); in `_update_ui_components` the film strips are the old sprite's; in `_finalize_sprite_loading` the strips are new but the pixel list is not the frame shown | `src/apps/bitmappy/src/bitmappy/animated_canvas.py` (`_load_file_into_canvas`) | Found 2026-12-16, measured in review (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md). The way forward: a transaction. Snapshot what the load changes (the sprite, the current animation and frame, the size, the pixel list), put it back on a failure and rebuild the film strips for the old sprite; never rerun `_setup_animation_state` on the old sprite (it rewrites its looping flags). |
| A dropped file of a kind its target does not take (a sprite file on a film strip, a text file on the canvas) is ignored without a word | `src/apps/bitmappy/src/bitmappy/file_io.py`, `film_strip_sprite.py` (`on_drop_file_event`) | Found 2026-12-16 (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md); as before. A film strip's other refusals (no current animation, a frame out of range) are logged only too. |
| After a good drop, `FileIOManager` repeats what the canvas load already did: `_transfer_loaded_sprite_pixels` copies the first animation's first frame into the pixel list and `_finalize_sprite_load` the mini view and redraws, the same as the load left them (the review tried two animations, the first not first alphabetically, and transparency) | `src/apps/bitmappy/src/bitmappy/file_io.py` | Found 2026-12-16 (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md). Removing both changes three stand-in tests' expectations in `test_bitmappy_file_io.py` (`TestLoadDroppedFile`, named `TestLoadConvertedSprite` until 2026-12-17); no real-editor test notices. Needs the owner's yes. |
| ~~A PNG dropped on the canvas, or opened with Load, the browser's file picker or `--file` (all reach `convert_png_to_bitmappy`, the last three through the canvas's `_load_sprite_from_file`), is converted to `NAME.toml` beside it, overwriting a file of that name without asking: reproduced in a temporary folder, a hand-written `hero.toml` was replaced by the conversion of `hero.png`~~ | `src/apps/bitmappy/src/bitmappy/file_io.py` (`_save_and_validate_toml`, removed 2026-12-17) | Found 2026-12-16 in review of bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md. **Done** 2026-12-17 (bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md): every way in converts the picture in memory and opens it with no file name, as after New; nothing is written until Save, which asks before replacing a file (bugs/2026-12-17-save-replaces-a-file-without-asking.md). |
| A picture a film strip can't read is shown, but the strip answers the drop as not taken, so it goes on to the canvas (ignored there while the mouse is not over it; handled twice if a strip ever overlapped the canvas) | `src/apps/bitmappy/src/bitmappy/film_strip_sprite.py` (`on_drop_file_event`, `_convert_image_to_sprite_frame`) | Found 2026-12-16 in review (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md). A "refused" answer (taken, not loaded) changes three tests' expectations (`test_unreadable_image_is_not_dropped`, `test_replace_fails_when_the_image_cannot_be_converted`, `test_insert_fails_when_the_image_cannot_be_converted`): the owner's call. |
| `CollisionManager.check_overlap` computes each sprite's rect once per pass, so a callback that moves a sprite leaves later pairs using its old rect | `src/glitchygames/collision/layers.py` (documented in the docstring) | Harmless in PaddleSlap; matters for generic reuse. |
| Frame-anchor reference cache doesn't notice a frame hitbox edited in place (only frame add/remove/replace) | `src/glitchygames/sprites/animated.py` (documented) | Nothing edits in place today. |
| Frames loaded from TOML keep magenta (255, 0, 255) opaque (no colorkey, alpha 255), so the visible-pixel hitbox fallback of a magenta-keyed sprite is its whole frame (ghosty: `Rect(0, 0, 32, 32)`) | `src/glitchygames/sprites/animated.py` (loader), `src/glitchygames/collision/bounds.py` | Found while testing the viewport-save hitbox rule; confirm whether games rely on explicit hitboxes or set a colorkey themselves. |
| A real AI request has not been run in the packaged binary (needs an API key or network) | `dist/bitmappy` | Do once by hand to fully close BUGS.md #47. |
| The browser wheel's build runs `uv venv` on its cached toolchain folder whenever the cached venv's `bin/python` doesn't run (likely a link into uv's managed-Python folder, which the cache doesn't hold: unverified), and uv asks on the terminal whether to replace it: deploy-docs hung to its 60-minute no-output limit (jobs 4431, 4443, 2026-11-20). #257 set `UV_VENV_CLEAR=1` on the step (closing stdin doesn't stop uv's prompt, tried 2026-11-21) | `third_party/pygame-ce/buildconfig/glitchygames/build_pyodide_wheel.sh` lines 39-41 (submodule); `.circleci/config.yml` deploy-docs | Fix in the submodule: `uv venv --clear`, and check the venv's python actually runs before reusing it. Then shorten the step's `no_output_timeout` to just above the build's longest silent stretch, so a stuck step fails in minutes. |
| `scripts/raw_sprite_loader.py` cannot start: `BitmappyLegacySprite` calls `Sprite.__init__` without x and y, and `inflate` draws zero-size rects (nothing) | `scripts/raw_sprite_loader.py:~41, ~84` | Found while deleting `legacy_sprite_loader.py` (BUGS.md #46). Tests use only its `deflate`; fix or fold into Galimore import (sub-plan E). |
| ~~`FrameAddCommand._add_frame` copies pixels through `PixelArray.flat` (pygame-ce has no `.flat`), so undoing a frame delete / redoing a frame add fails whenever the frame has pixels~~ | `src/apps/bitmappy/src/bitmappy/history/commands.py` | Same bug fixed in `AnimationAddCommand` for BUGS.md #51 (use `SpriteFrame.set_pixel_data`). **Done** (#93, `606fa59b`): `FrameAddCommand._insert_frame` (the method's name now) uses `set_pixel_data` on an SRCALPHA frame and restores an explicit hitbox. |
| `_animation_order` (a second order list, set only for a loaded file) drifts from `animation_data`'s order: adding an animation does not append it, a delete's undo or redo inserts a name that was never listed, an add's undo leaves a stale name, and positions differ after renames. Read only for a sprite's default animation and by tooling; the saved file is unaffected. Same class as the old undo-capture claims: state kept as a hand-picked list. Fix at the root: derive the order from `animation_data` and drop the second list (touches the engine's `sprites/animated.py`) | `src/glitchygames/sprites/animated.py` (`_animation_order`, `restore_animation_settings`, `forget_animation_settings`), `src/apps/bitmappy/src/bitmappy/history/commands.py` | Found by the undo triage (2026-12-16); `TestSeededRandomWalks` leaves it out of what it compares until this is fixed. |
| Ctrl+V onto a frame with the same pixels and duration pushes an undo step that changes nothing, so one Ctrl+Z looks like it did nothing | `src/apps/bitmappy/src/bitmappy/frame_operations.py` (`handle_paste_frame`) | Found by the undo triage (2026-12-16). Fix: push no step when nothing changes. |
| After `--file` (or any load), only the first film strip has its delete-animation tab until another strip is clicked: the tabs are built before the strip count is final | `src/apps/bitmappy/src/bitmappy/film_strip_layout.py` (`create_film_tabs`) | Found by the undo triage (2026-12-16). |
| The unsaved-changes check (`AnimatedCanvasSprite.content_fingerprint`) covers each frame's size, duration and pixels and the animation names, but not hitboxes, loop flags, frame intervals, transitions, animation order or the frame anchor, so a change to only those never asks to save | `src/apps/bitmappy/src/bitmappy/animated_canvas.py` | Found by the undo triage (2026-12-16). Bitmappy cannot edit most of these today (a hitbox only comes from a loaded file), so it matters when it can. |
| A film strip the editor is not on can end with no current animation of its own (`FilmStripWidget.current_animation == ''`, set by `_update_film_strip_selection` after a delete, an undo or a redo that moves the selection): `create_film_tabs` then builds it no tabs (no add-frame, add-animation or delete tab until it is clicked), and anything that reads the widget's current animation as the strip's own name misses it (the frame counters did: fixed, bugs/2026-12-16-a-strip-after-a-delete-counted-its-frames-as-one.md). The widget's `current_animation` is both the strip's name and the selection flag | `src/apps/bitmappy/src/bitmappy/film_strip_coordinator.py` (`_update_film_strip_selection`), `film_strip_layout.py` (`create_film_tabs`) | Found by `TestSeededRandomWalks` (24-step walks; 2026-12-16): the walk selects such a strip before it uses its tabs. Fix at the root: keep the selection in its own field. |
| Deleting an animation never clears its onion skinning marks, so a new or renamed animation that takes the name shows them | `src/apps/bitmappy/src/bitmappy/onion_skinning.py` (marks are kept by animation name) | Found by the review of the rename fix (2026-12-16). Fix: the delete drops the marks, and its undo brings them back. |
| A copied frame remembers the animation it came from (`FrameOperationManager._frame_clipboard['animation']`, `['frame']`) by its name at copy time; a rename does not move it, and nothing reads the field (a paste uses pixels, size and duration only; an existing test asserts the stored values) | `src/apps/bitmappy/src/bitmappy/frame_operations.py` (`handle_copy_frame`) | Left out of the rename's one place (`FilmStripCoordinator._move_name_keyed_state`) because `EditorContext` is at ruff's limit of 20 public methods and the field is unread. Remove the two unread keys (and the assertions on them) or start reading them. |
| ~~A sprite of one animation with one frame is saved as a still picture, so its animation's name and its frame's duration are lost~~ | `src/glitchygames/sprites/animated.py` (`_still_form_gives_this_sprite_back`) | **Done** 2026-12-16 (bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md): the still form is written only when loading it gives the sprite back. Left: `AnimatedCanvasSprite._is_single_frame_animation` and `_save_as_static_sprite` have no caller but their tests, and nor does `AnimatedSprite.copy_sprite_metadata_from`; remove them with those tests. ~~The shared hitbox check (`testing/sprite_files.py`, `check_hitboxes_survive_a_save_round_trip_unchanged`) still skips one-frame animations~~ (done 2026-12-16: it checks them). |
| `_frame_rebuilt_from` (`history/commands.py`) and the `frame_data` pixel captures of the frame-add and animation-add commands are a fallback for a command with no frame object; it is reachable only by a redo before any undo, which the undo triage (2026-12-16) did not find reachable (a probe of 100 random walks never ran it) | `src/apps/bitmappy/src/bitmappy/history/commands.py` | Code-only; remove when a refactor of the commands makes it certain. |
| An undo or redo step that fails stays the latest step for good: `UndoRedoManager.undo_latest_step` puts its timeline entry back, so every later Ctrl+Z retries the same failing step and the history behind it cannot be reached. Today only a defect makes a step fail (the new-animation frame list one did: bugs/2026-12-16-a-new-animations-added-frames-were-only-in-its-film-strip.md). Options: keep (history is never lost, the owner's earlier choice), or drop the failed step, with its redo, and tell the player | `src/apps/bitmappy/src/bitmappy/history/undo_redo.py` (`undo_latest_step`, `redo_latest_step`) | Found by the undo triage (2026-12-16); not changed: it reverses a documented choice ("history is never lost"). The owner decides. |
| PaddleSlap's `_separate_overlapping_balls` runs after wall and paddle handling, so a ball can sit 1–3 px inside a paddle or past a wall for one frame | `src/games/paddleslap/src/paddleslap/__init__.py` | Pre-existing, self-correcting next frame. |
| ~~Papyrus sprites keep their unscaled native rect size~~ | BUGS.md #59 | Latent; fixing it needs its own golden expected-difference class. **Done** 2026-10-31 (bug sweep, golden changers): rects sized to the scaled image, a new `ExpectedDifference`, golden-papyrus rebaselined. |
| ~~Brave Adventurer's ground and walls stay drawn only because the parallax layers dirty the whole screen~~ | BUGS.md #60 | Fragile; make the terrain `dirty = 2` or document the dependency. **Done** 2026-10-31 (bug sweep 2): the terrain is `dirty = 2`. |
| Brave Adventurer's and Papyrus's enemies (Cobra, Scarab, Scorpion) still draw in `update()` | `src/games/brave-adventurer/src/brave_adventurer/enemies.py`, `src/games/brave-adventurer/src/brave_adventurer_papyrus/enemies.py` | Harmless while their hitboxes do not depend on the pose (the scarab's bounds are the same at every roll angle); move drawing into `dt_tick` (the pose rule) if they ever do. |
| ~~Static and animated sprites normalize ragged pixel rows differently: static (`_convert_static_sprite`) strips only the whole string, pads to the longest row with the sprite's most common glyph and never truncates; animated frames (`parse_toml_pixel_lines` + `_validate_toml_frame_dimensions`) strip each line, drop empty lines, use the most common row length, truncate longer rows and pad shorter ones with their own last glyph. Unify on one rule (do it **on its own branch**, the owner, 2026-10-29)~~ | `src/glitchygames/sprites/animated.py` | Found 2026-10-29 while writing the sprite QuickLook design (`docs/specs/2026-10-29-sprite-quicklook-design.md`), which copies both behaviors; update the QuickLook parser and its golden frames in the same change. **Done** 2026-10-30 (`feat/unified-pixel-rows`): one rule, `normalize_pixel_rows`, for both and for QuickLook; design `docs/specs/2026-10-30-unified-pixel-rows-design.md`, BUGS.md #239. |
| ~~Bitmappy's AI clean-up (`_normalize_escaped_newlines`, `toml_processing.py`, used by the alpha path and `ai_manager`) turns a `\` glyph followed by an `n` glyph into a line break, splitting the row~~ | `src/apps/bitmappy/src/bitmappy/toml_processing.py` | Found 2026-10-30 in the pixel-rows review (BUGS.md #243). Won't fix (the owner, 2026-11-01): `\n` is always a line break. Resolved 2026-11-28: the backslash is never a glyph. |
| ~~`scripts/foo.toml` has pixels and no `[colors]`, so every pixel draws transparent; nothing checks `scripts/`~~ | `scripts/foo.toml` | Found 2026-10-30 by the pixel-rows audit (BUGS.md #244). Deleted (the owner, 2026-11-01); the demos load `scripts/animated.toml`. |
| ~~`BitmappySprite.inflate` raises `KeyError` for a glyph missing from the palette, while `AnimatedSprite` draws it transparent; the fallback loader and the engine still disagree on missing glyphs~~ | `src/glitchygames/sprites/bitmappy_sprite.py` | Found 2026-10-30 moving the fallback onto `normalize_pixel_rows` (its padding is mapped, so padding is safe). Fixed 2026-11-01 (BUGS.md #178.2): both static loaders draw an unknown glyph magenta, with a warning. |
| `normalize_pixel_rows` counts a trimmed `\r` back in when deciding whether a row is short, so raw (non-TOML) text like `"abcd\r\nabc\r\nabcd"` pads `abc` without reporting it. Files are unaffected (`tomllib` turns CRLF into LF) | `src/glitchygames/sprites/pixel_utils.py` | Found 2026-10-30 by the pixel-rows final review (minor). Count back only spaces and tabs. |
| `namespace` is written unescaped by the sprite writers, so a namespace containing `"` or `\` writes broken TOML | `src/glitchygames/sprites/animated.py`, `src/apps/bitmappy/src/bitmappy/ai_manager.py`, `src/glitchygames/ai/sprite_generator.py` | Found 2026-10-30 by the pixel-rows final review (minor; predates the branch). Use `toml_basic_string`. |
| Bitmappy's repair notice counts a palette-key problem as a "block" ("Repaired the pixel rows of 2 block(s)") | `src/apps/bitmappy/src/bitmappy/animated_canvas.py` (`pixel_row_repair_notice`) | Found 2026-10-30 by the pixel-rows final review (minor; wording only). |
| Each AI response runs `_prepare_ai_content` twice (the pixel-row check, then the load), repeating its parse, rewrite and logs | `src/apps/bitmappy/src/bitmappy/ai_manager.py` | Found 2026-10-30 by the pixel-rows final review (minor). |
| ~~A refused or failed AI sprite request logs only the reason ("the response is not valid TOML: ... line 10, column 3", "Max retries (2) reached", "error/apology message"), never what was asked or what came back, so the line and column point into text nobody can see; the service logs only the reply's length, at debug~~ | `src/apps/bitmappy/src/bitmappy/ai_manager.py` (`self.log.warning('AI response validation failed: ...')`, `_handle_ai_error_response`), `src/glitchygames/services/sprite_generation_service.py` | The owner, 2026-12-17, from a real run (three invalid replies, then an apology): each failed attempt, retries included, must also log the request sent to the AI, the whole reply received and the seed each attempt used. No seed reaches the AI today: draw it from a named stream (`random_stream`, so `--random-seed` repeats a request), send it with each attempt (a retry's own seed derived from it), and add `seed` to the AI service's request (`services/ai-service/.../schemas.py`) and to the fields `app.py` forwards to the model server, which today are `max_tokens`, `temperature`, `top_p` and `response_format`; then check the model server really repeats an answer for one seed and say so where it doesn't. Done 2026-12-17: each failed attempt logs the request, the whole reply and its seed; seeds come from the `ai.sprite_request` stream and reach the model server (docs/architecture/bitmappy.md, "AI requests: seeds and failure logs"). Whether one seed repeats an answer is unverified (no real model run). |
| The AI console and the API's sprite requests take no `--random-seed`, so the seed `SpriteGenerationService` draws and logs for a failed request (stream `ai.sprite_request`) cannot be replayed; only Bitmappy's can | `src/glitchygames/services/sprite_generation_service.py`, `src/glitchygames/ai_console.py`, `src/glitchygames/api/` | The owner, 2026-12-17: add a seed option there (fix/ai-request-logs-request-reply-and-seed, review finding I4), so a logged seed can be sent again. |
| The AI worker's log lines go only to its own stderr, not to the game's logging: the worker is a `spawn` child, so it inherits none of the game's handlers, and `_setup_ai_worker_logging` gives logger `game.ai` its own `StreamHandler` | `src/apps/bitmappy/src/bitmappy/ai_worker.py` (`_setup_ai_worker_logging`), `src/glitchygames/engine/game_engine.py:1596` (`logging.basicConfig`) | The owner, 2026-12-17: route them into the game's log. Evidence: `multiprocessing.get_start_method()` is `spawn` here; a spawned child using `_setup_ai_worker_logging` under a parent with `basicConfig(filename=...)` wrote its warning to the child's stderr only (`game.ai - WARNING - ...`), the parent's file held only the parent's line, and the child's root logger had no handlers. |
| ~~`qlmanage -t -s 256 -o <dir> <sprite.toml>...` hangs with no output and the sprite thumbnail extension never launches~~ | `src/quicklook/tools/make_thumbnails.swift` | Found 2026-10-29 (`feat/sprite-quicklook`, plan Task 7). **Done** (explained, not an extension bug): on this macOS `qlmanage -t` only uses old generator plug-ins (its log says "missing or invalid generator for thumbnail" and its `com.apple.quicklook.thumbnail` discovery finds 0 extensions), and it hangs on any type without one (an unknown `.qqqzz` file hangs too). Through `QLThumbnailGenerator`, the API Finder uses, the extension draws sprites and declines other `.toml` files, which keep the plain document icon they had before (checked with the extension switched off). Check thumbnails with `swift tools/make_thumbnails.swift`. |
| The multi-ball simulation tests write `ball.rect.x/y` for start positions and separations, which never took effect (the ball's position is `world_x`/`world_y`; rect was rebuilt from it, now by the engine), so every ball starts at its `reset()` serve position, not the drawn random one | `tests/game_objects/test_multi_ball_*.py` | Pre-existing test weakness found in feature/engine-world-space Task 9; set `world_x`/`world_y` instead and re-check the thresholds. |
| CoreAudio flake: `AudioQueueStart -66681` stalled two of three full `uv run pytest` runs on the native (cocoa + coreaudio) driver on 2026-11-11, in `test_crt_power_on_sound` and `test_sound_cache`; the named tests pass alone | `tests/` (native driver child run), SDL's coreaudio driver | Found during Arcade sub-plan 2's verification. Same error as BUGS.md #266 (a held audio device), but no orphaned process was found this time; find what holds or starves the device under the full parallel run. |
| ~~The channel-fade device tests' live recordings can merge two trials under load: `test_the_crt_skip_fade_on_the_device_is_a_plateau_or_two_then_a_halt` failed `assert 5 == 6` (`len(recorded_trials) == TRIAL_COUNT`) on CircleCI's Windows job for #179, 2026-11-11; the bus-fade test has the same check~~ | `tests/audio/test_channel_fades.py` (the `recordings` fixture, `trial_chunks` in `tests/audio/channel_fade_analysis.py`) | The exact count is deliberate (a merged trial would be analysed as one), so the fix belongs in the recording, not the assertion: a gap between trials that survives a stalled real-time disk-driver run (longer, or detected by marker tones rather than silence length), or a re-record when the count is short. Present since the tests landed in #147; #179 loosened only the report test, whose subject is the report. **Done** 2026-11-13, after the bus-fade test failed the same way (CircleCI job 3303, Windows, `feat/instrument-catalog-batch-9`: trials 4 and 5 recorded as one 30-chunk trial; a re-run passed): `record` records a case again when a trial was lost, up to `RECORDING_ATTEMPTS` (3), and only a recording of every trial is moved into place; three short ones fail it naming each count. The exact count assertions stay. |
| `TextSprite.update_text` renders with `FontManager.get_font()` and ignores `self.font`, so the `.font` Bitmappy sets on its slider labels does nothing | `src/glitchygames/ui/text_widgets.py` (`TextSprite.update_text`), Bitmappy's slider labels | Found in Arcade sub-plan 2 (Task 6, Bitmappy's demo). Use `self.font` when set, or stop setting it. |
| ~~The New Canvas, Load and Save dialogs call `on_new_file_event`, `canvas.on_load_file_event` and `canvas.on_save_file_event` on an untyped `previous_scene`, and Save looks up `debug_text` on it by name~~ | `src/glitchygames/ui/dialogs.py` (`previous_scene: Any`) | Give each dialog a typed callback for its confirmed value (Save has `on_saved` already), as the sliders, the tab control and `MultiLineTextBox` have, and type `previous_scene` as `Scene`. Over any other scene they raise: bugs/2026-12-15-file-dialogs-raise-over-a-scene-without-a-canvas.md. Found 2026-12-15 in the widget callbacks review. **Done** 2026-12-16: typed callbacks (`on_new_canvas`, `on_load`, `on_save`, `on_error`). |
| `sprite.callbacks` is an untyped dict keyed by handler names: a misspelled key is never called and nothing says so, and a dict with any key also stops the sprite's default handling of the mouse buttons it does not name | `src/glitchygames/sprites/sprite.py` (`callbacks: dict[str, Any]`), read there for four mouse events, in `ui/menus.py` (`on_menu_item_event`) and in Bitmappy's `pixel_sprite.py` (`on_pixel_update_event`); the dialogs' buttons are wired with it | Replace it with typed, keyword-only callbacks on the widgets that use it (`ButtonSprite` first). Found 2026-12-15 in the widget callbacks review. |
| `MultiLineTextBox` never draws its selection and keeps it after typing, pasting, Backspace, a click or a new text, so a later Delete, Cut or Copy takes the wrong text | `src/glitchygames/ui/text_widgets.py` (`MultiLineTextBox`) | Draw the selection, replace it when typing or pasting, and clear it when the cursor moves or the text is assigned: bugs/2026-12-15-multi-line-text-box-keeps-a-stale-selection-it-never-draws.md. Found 2026-12-15 in the widget callbacks review. |
| A click in a scrolled `MultiLineTextBox` puts the cursor too high by the lines scrolled | `src/glitchygames/ui/text_widgets.py` (`on_left_mouse_button_down_event`) | Add `scroll_offset` to the clicked line: bugs/2026-12-15-a-click-in-a-scrolled-multi-line-text-box-lands-on-the-wrong-line.md. Found 2026-12-15 in the widget callbacks review. |
| The dt demo's square keeps moving off screen after it crosses: nothing clamps or wraps it | `src/demos/dt-demo/src/dt_demo/__init__.py` | Found in Arcade sub-plan 2 (Tasks 4-5). Clamp or wrap it, then re-record `timing.jsonl.gz` (a reviewed step). |
| Stand-in pads log a misleading WARNING "Device enumeration ... is not in the recording" on a second `joystick_count` or on `name_for_index` | `src/glitchygames/input/stand_in_devices.py`, `src/glitchygames/input/devices.py` (~1371) | Found in Arcade sub-plan 2 (Task 7, the joystick demo's `pad`). The answer is right; the warning is noise. A stand-in registry should answer repeated enumerations without falling to the "not recorded" path. |
| The joystick demo would raise if a device connected while another scene was active | `src/demos/joystick-demo/src/joystick_demo/__init__.py` | Found in Arcade sub-plan 2. Matters once the Arcade hosts the demo beside other scenes. |
| ~~Bitmappy's Arcade tile diverges at frame 0: it sizes its film strip from `pygame.display.get_surface()`, which inside a tile is the Arcade's window, not the tile's 800x480 render target (`FilmStripSprite#0` rect expected `[350, 24, 450, 124]`, got width 6914 or 930)~~ | `src/apps/bitmappy/src/bitmappy/film_strip_coordinator.py:348` (also `animated_canvas.py:1628`, `controllers/visual_indicators.py:326`) | Found 2026-11-12 by the ten-tile check of the full-Arcade spike ported to main (Arcade sub-plan 3); the other nine tiles match their solo replays exactly. Left failing for now (the owner, 2026-11-12). The two fixes on the table each bend a rule: an engine answer for `get_surface` while a tile's context is active (no pygame shims), or Bitmappy reading its scene's screen (no game changes). Held by a strict xfail in `tests/test_every_recording_replays_inside_an_inner_game.py` (Arcade sub-plan 3, Task 4), which runs the tiles inside a 1280x720 outer window: the test display (800x600) is as wide as the demo and hid it (width 930 there). **Fixed** 2026-11-20 (`fix/bitmappy-reads-its-own-screen`; bugs/2026-11-20-bitmappy-tile-read-the-hosts-window.md): the owner chose Bitmappy reading its own screen through the engine's `display_surface()` ("this particular situation warrants fixing bitmappy not to use pygame calls directly"); no pygame function is replaced. The strict xfail is removed, and a guard keeps every game, demo and app off `pygame.display.get_surface()`. |
| **Key repeat and text input fixed 2026-12-14** (`ui/input_settings.py`: every call does nothing in an inner context; bugs/2026-12-13-input-box-leaves-key-repeat-on.md). Still open: text input is on at the display setup as SDL starts it, which a platform with an on-screen keyboard (a phone or tablet build) must be checked for before it is targeted; a tile game has no key repeat of its own (the text-input demo's 350 ms and a box's 200 ms do nothing in a tile, so a held Backspace deletes once: the outer game owns SDL's settings; a per-context repeat emulated from held keys would give it back), the mouse cursor's visibility, which Bitmappy's canvas hides in a tile too (`animated_canvas.py` `hide_mouse_cursor`), and `SDL_MOUSE_FOCUS_CLICKTHROUGH`. Original entry: A tile changes the outer game's key repeat (and other window and process settings): the text-input demo's tile leaves SDL's key repeat at `(200, 200)` where the outer game had `(0, 0)` (`pygame.key.get_repeat()`, one per process). The demo's `setup()` calls `pygame.key.set_repeat(350)` and the engine's `InputBox.on_key_up_event` calls `pygame.key.set_repeat(200)` on every key release while the box is active; the outer game (the Arcade) would then get repeated KEYDOWNs for its own held keys. A replay is unaffected (it serves recorded events). The same holds, unmeasured, for SDL's other one-per-process settings an inner game can still reach (found by the branch's final review, 2026-11-12): text input start and stop (the engine's text widgets, `src/glitchygames/ui/text_widgets.py:1218, 1260, 1274, 1328, 1503, 1509`: a tile's active text box would turn the outer game's IME text input on or off), the mouse cursor's visibility (Bitmappy's canvas, `src/apps/bitmappy/src/bitmappy/animated_canvas.py:1153, 1175`) and `os.environ.setdefault('SDL_MOUSE_FOCUS_CLICKTHROUGH', '1')` (`src/glitchygames/engine/game_engine.py:1571`, harmless once the outer engine set it) | `src/glitchygames/ui/inputs.py:195` (the engine's), `src/demos/text-input-demo/src/text_input_demo/__init__.py:69` (the demo's; no game changes), also `src/glitchygames/ui/text_widgets.py` (1220, 1262, 1275, 1329, 1504, 1511) | Found 2026-11-12 by Arcade sub-plan 3's Task 4 (the plan's Review Focus 4): `test_a_tile_leaves_the_outer_key_repeat_as_it_was[text-input-demo/typing.jsonl.gz]`, a strict xfail naming this entry; every other recording leaves it. The repeat belongs to the context that owns the window: an inner context should keep its own (a slot) and never call SDL's, the way it keeps no caption and never changes SDL's blocked event types (`events.set_event_types_allowed`); the same for text input, the cursor's visibility (a Bitmappy call: the engine would need a door for it, since no game file changes). pygame's default font resolution, once on this list, is no longer set by the engine (#346). The engine's own widgets setting the repeat on every key release is worth a look on its own. |
| ~~`InputBox` looks up `on_input_box_submit_event`, `on_confirm_event` and `on_cancel_event` by name on an untyped `parent`~~ | `src/glitchygames/ui/inputs.py` (`parent` is typed `object` for that reason) | Give it explicit `on_submit`, `on_confirm` and `on_cancel` callbacks, so a parent is no longer needed for them (the text-input demo's scene would pass its handler). Found 2026-12-14 in the key repeat review. **Done** 2026-12-15 (`feature/input-box-explicit-callbacks`): the by-name lookup is gone; `InputDialog` and the text-input demo pass their handlers, and `parent` is typed as a scene, a sprite or None, used only to find the scene whose cleanup lets go of the focus. |
| The pending replay ledger is rewritten in place, its only copy of unpublished rows, so a crash or a full disk mid-write loses them | `src/glitchygames/replay/tools/measure.py` (`pending_path.write_text`) | Found 2026-11-17 sweeping for siblings of bugs/2026-11-17-ai-console-history-seen-part-written.md. Write it aside then into place (`output_files.write_aside_then_replace`). |
| Zombies' neighborhood golden does not follow its planned route exactly: the route planner plans open-loop at exactly 1/60 s with no input lag, while the recorder keeps real frame times and input reaches the kids a frame after it is posted | `scripts/plan_neighborhood_route.py`, `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_golden_route.py` (`test_the_committed_route_is_still_the_plan`) | Found 2026-11-19 by feature 13's Task 3 (plans/2026-11-19-zombies-aint-my-neighbors-13-attract-demo.md), where the same flaw made the demo's first recording rescue one neighbor and never clear (the demo now steers live). The golden still reaches stage 2 (tested), but the route test checks only the plan, not the recording. Steer it live as the demo does, or model the lag and frame times, then re-record (a reviewed step). |
| `test_the_trimmer_hands_freed_heap_back_to_the_system` released too little heap twice on CircleCI's Linux machine 1, fixed order: 13.8 MB and 11.7 MB against the 32 MB it requires, at an RSS of about 470-480 MB (jobs 4720 and 4726, #269 and #270, 2026-11-22). It passed in the 37 Linux runs before it and on #269 once main was merged in (1386fcb2) | `tests/test_garbage_collection.py` | Not reproduced. Machine 1's whole file sequence (with the extra `tests/sprites/test_compiled_sprites.py`) replayed serially in a fresh `cimg/python:3.15.2` container (arm64, 2 GB, coverage on), with the test instrumented to record RSS, `mallinfo2`, the brk and the 16k blocks' addresses at four steps (start, allocated, freed, trimmed): 16302 of 16384 blocks sat back to back and the trim released 64.4 MB, so heap holes left by earlier tests did not scatter them (the fragmentation hypothesis). Not measured: CI's amd64 heap layout, its host's transparent huge pages and its kernel. If it fails again: replay under amd64 emulation, or print the same four-step record from CI's machine itself. |
| `clear-published` deletes the pending ledger's unreadable lines when it rewrites the file (found 2026-12-13 in the sweep of the performance store's Task 3; reproduced by a probe) | `src/glitchygames/replay/tools/measure.py` (`clear_published`) | bugs/2026-12-13-clear-published-drops-unreadable-pending-lines.md. Its own branch: keep the lines (filter the file's lines, or refuse and name them), regression test first. |
| The caller's environment can change which code or packages most nox sessions run (found 2026-12-16 in test-ai-service, fixed there and in lint-ai-service by `_AI_SERVICE_ENVIRONMENT`). `UV_NO_SYNC` and `UV_NO_PROJECT` leave packages the lock doesn't name, `UV_NO_EDITABLE` runs a copy built earlier, `UV_PROJECT_ENVIRONMENT` and `UV_PROJECT` use another environment or project, and `PYTHONPATH` another copy of the code | `noxfile.py`, its `uv run` calls: `_glitchygames` (unsets `VIRTUAL_ENV` and `UV_NO_EDITABLE` only), measure-on-raspberry-pi, measure-staged, performance-upload, docs-serve, test-random (`SHUFFLED_RUN_ENVIRONMENT`), build-sdl-x11, compare-drivers and its helpers (`_run_fingerprinted_tests`, `_plan_driver_configurations`, `_prepare_driver_configurations`, `_compare_driver_configurations`, `_split_audio_failures`), browser, `_build_stamp`, infra-test, site-publish; and the pre-push hooks' own `uv run ... nox` (`.pre-commit-config.yaml`) | Read from the code, not reproduced there; docs-serve and test-random pass `--isolated`, so a stale environment can't reach them. Also infra-test (and site-publish) pass `--frozen`, so `infra/uv.lock` can lag `infra/pyproject.toml` unseen: `--locked` fails instead, and leaves the lock as it is. |
| `--record-trace PATH` replaces an existing file without asking: `TraceWriter.__init__` opens the path with `path.open('wb')`, which truncates it at once (not even written aside), and the engine's pre-run check (`GameEngine` refuses an unwritable output through `output_refusal`) opens for append, so it accepts a file that is there. It should refuse with `CANNOT_WRITE_OUTPUT`, as sound-migrate now does | `src/glitchygames/tracing.py` (`TraceWriter`), `src/glitchygames/engine/game_engine.py` (`_start_requested_trace_recording`, the output check before it) | Owner's to-do, 2026-12-17, not fixed on the sound-migrate branch. Found in the sweep of `TOOLS` in bugs/2026-12-17-sound-migrate-replaces-a-file-already-there.md. Decide first whether re-recording over a golden or demo (`record-golden-trace`, `record-session`, `--rebaseline`, `--replay-digest`, which reach the same writers) should still replace: those may need an explicit option. |
| `sound-render --sound-output` replaces an existing file without asking; it should refuse, as sound-migrate now does (the check before the write is `output_refusal`, which opens for append and accepts a file that is there; `render_to_file` then publishes with `write_aside_then_replace`, which replaces) | `src/glitchygames/replay/tools/sound_tools.py` (`sound_render`, the `output_refusal` call, line 116), `src/glitchygames/audio/offline.py` (`write_aside_then_replace`, line 411) | Owner's to-do, 2026-12-17. Found in the sweep in bugs/2026-12-17-sound-migrate-replaces-a-file-already-there.md. The fix can reuse `write_aside_then_replace(replace_existing=False)` and the sound-migrate message and exit code (`CANNOT_WRITE_OUTPUT`). |

## Engine roadmap (already in `plans/engine-audit.md`)

- ~~Engine world space (#6) with the `_finish_frame()` consolidation (#15)~~ **Done** on
  `feature/engine-world-space` (see `plans/engine-audit.md`).
- **Solid collision (#1) with balls on `CollisionManager` (#7): phase 1 done** 2026-11-02
  (`feat/solid-collision`): the side rule, flush placement and swept landing are engine
  primitives (`src/glitchygames/collision/solids.py`) used by Brave Adventurer, Clockwork Keep and the
  ball, with no behavior change (the editions' duplicated helpers had already been merged on
  2026-10-26). **Next:** phase 2, solids as data on the tilemap format's property layers
  (`plans/2026-11-02-solid-collision.md`).
- **Level tools / Glitchy Studio (#11):** `plans/2026-10-18-level-tools.md` and sub-plans A–E
  (tilemap format with object layers, Mapsmith, Tilesmith, Bitmappy updates, Galimore import). Each
  needs a brainstormed spec before implementation.
- ~~BUGS.md #19 (ruff PLW0717, overly broad `try` blocks; rule temporarily disabled) is still active:
  62 sites left, all in Bitmappy (see Lint ignores cleanup below).~~ **Done** 2026-10-22
  (`8dc652f2`): every site narrowed, the ignore removed, BUGS.md #19 resolved.

## One flag for legacy file formats (the owner, 2026-11-26)

- **TODO: `--legacy-formats` / `--no-legacy-formats`.** The owner: "Feature flag to only enable
  the latest version from each file format. Just one flag. It would throw an error if a version
  that isn't the latest format for a loaded file format." The default, `--legacy-formats`, keeps
  today's behavior: an older version loads through its format's migration chain.
  `--no-legacy-formats` refuses any file not at its format's current version (sprites, sounds, and
  every later versioned format), the error naming the file, its version and the current one. One
  flag in `feature_flags.py`, read at load time (never a constant), documented in the same branch
  (the owner's rule for new options), and tested both ways: an old file loads with the flag on and
  is refused with it off, for each format.

## Sprite file-format detection (2026-10-26, workspace packages part 4)

- **Two `detect_file_format`s remain.** `src/glitchygames/sprites/file_format.py` (moved out of
  Bitmappy; case-insensitive; returns `'toml'` for a `.toml` extension or none and raises
  `ValueError` for any other) serves `AnimatedSprite` and Bitmappy's `AnimatedCanvasSprite`.
  `SpriteFactory.detect_file_format` (`src/glitchygames/sprites/factory.py`; case-sensitive;
  returns `'toml'`, `'yaml'` for `.yaml` or `.yml`, and `'unknown'` instead of raising) answers
  differently for the same file name, though only TOML is supported. Unify them (and their
  callers: `SpriteFactory.load_sprite` and `src/glitchygames/sprites/bitmappy_sprite.py`) in one
  slice.

## Engine tests after Part 3 (2026-10-26, workspace packages part 3)

Part 3 stopped the engine's tests borrowing members (decision 7) and measured the engine's
coverage from the root `tests/` alone before and after each of C2, C3 and C4 (decision 11): no
arc was lost. What follows is left.

- ~~**Engine arcs reached only by root tests that run members.**~~ **Done** (checked
  2026-10-31 with `pytest tests/` alone): every arc listed here is now reached by root tests.
- ~~**Root-only engine gaps.**~~ **Done** 2026-10-31 (`test/engine-root-gaps`): engine tests
  for `CollisionLayer.clear`, `SceneManager.live_audio` reuse, `rename_animation` of an
  animation not playing, and `restore_animation_settings` with a loop flag and interval.
- ~~**Member tests import helpers from root test modules.**~~ **Done** 2026-10-31: `running_scene`
  moved to `tests/world/frame_harness.py`, `make_ball` and `VISIBLE_SIZE` to
  `tests/game_objects/ball_helpers.py`.
- ~~**The import guard's blind spots.**~~ **Done** 2026-10-31: `tests/ast_scanning.py`'s
  `STRING_LOADS` adds `importlib.__import__`, `builtins.__import__`, `pytest.importorskip` and
  `importlib.util.find_spec`; the member-test naming check already required a separator
  (`test_bitmappyx.py` is refused).
- **A member's own folder measures coverage differently from the root (found 2026-11-22).**
  `uv run pytest` run from `src/apps/bitmappy/` doesn't read the root `pyproject.toml`'s
  `[tool.coverage.report] exclude_lines`, so it reports `editor.py:1674` (the
  `if __name__ == '__main__':` call) as missed, while the same tests run from the root give 100%.
  CI and the gate measure from the root, so neither is affected; it misleads anyone checking a
  member from its folder. Member runs should read the root's coverage settings.

## Engine context (2026-10-28, sub-plan 2)

- **A failed engine build still changes the process** (found 2026-12-19 in the failed-build
  sweep; the context's own slots are put back since
  bugs/2026-12-21-failed-engine-build-left-its-writes-in-the-context.md, but the owner,
  2026-12-21, left these for later). Read from `GameEngine.__init__`, not measured: a build that
  raises after the step leaves it changed.
  - SDL's driver variables set by `_choose_sdl_drivers` (`--headless`, `--video-driver`):
    `_restore_sdl_driver_variables` runs only in `start()`'s `finally`.
  - `pygame.register_quit(self.quit_game)` (`_register_quit_with_pygame`): the failed engine
    stays registered, and pygame cannot unregister it.
  - `GameEngine.USE_FASTEVENTS` (class state), `os.environ.setdefault` of
    `SDL_MOUSE_FOCUS_CLICKTHROUGH` and the no-signal-handlers hint, `sys.setswitchinterval`,
    faulthandler and `pygame.init()`.
  - A failed live build's own doors: its `LiveSources` (open device registry, MIDI ports) and its
    AI link (`create_link`), which nothing closes once the earlier doors are put back.
  - A subclass's `__init__` that fails after `GameEngine.__init__` returned is past the
    capture: the earlier run's audio engine and journal are closed by then and nothing is put
    back.
  - The display's size (re-review of 2026-12-21): a game flag tool's engine, built inside a
    build that then fails, reopens the display at its own size (the reviewer's probe: an earlier
    engine's 320x240 window came back 800x480). The display surface is the process's, the same
    object, so the earlier run's screen and scene images change size with it; the failed-build
    invariant compares the display surface by identity only.
  - The earlier run's doors (review of 2026-12-21, M4): `reset_sources` calls their
    `on_uninstalled` during the build (a replay's real-input block lifted, its rebuild's music
    no longer followed, a playback scope's fast-forward silence ended), and a failed build puts
    the same objects back without undoing it. `on_installed` is not the inverse (a playback
    scope's restarts its pump state; a replay's takes another internal-post owner), so the fix
    is to detach them as the journal is: `reset_sources` leaves the `on_uninstalled` calls on
    the pending list, run once the outermost build has succeeded.
  - A host built right after an engine whose sound plays (review of 2026-12-21, M5): the earlier
    voices fade over 50 ms as the build begins, so a window that opens faster (headless) meets a
    sounding channel at the host's partition and the build fails with `MixerBusyError` (as
    before this change; measured). Stopping the earlier voices at once, not fading them, would
    free the mixer; the owner's call, since it cuts a sound short.

- **Process-wide pygame settings the leaked-state guard does not watch yet** (found 2026-12-10,
  #346, when it began watching `pygame.freetype`'s default resolution). The guard is
  `tests/leaked_state_guard.py` (`watch_process_state`, its `SETTINGS`; tested by
  `tests/test_leaked_state_guard.py`'s `PLANTED_LEAKS`); what running an engine changes is reset by
  `tests/engine_written_state.py` instead. Not yet watched or reset, so a test that changes one
  passes it to every later test on its worker: `pygame.mixer.set_reserved` (`audio/voices.py`),
  `pygame.mouse.set_visible` (Bitmappy's `animated_canvas.py`), `pygame.mouse.set_cursor` and
  `pygame.display.set_icon` (`engine/game_engine.py`), and text input start and stop
  (`pygame.key.start_text_input` / `stop_text_input`, `ui/text_widgets.py`). Each needs a reader, a planted-leak case, and a
  check that no current test leaks it. pygame-ce 2.5.8 reads only the mouse's
  (`mouse.get_visible`, `mouse.get_cursor`); text input, the icon and the reserved channel count
  have no reader (`set_text_input_rect`, `set_icon` and `set_reserved` only), so for those the
  guard would track its own record of the calls, or the reset would set them back each test.

- **Dig into the scene manager's `options` versus `engine_options`** (the owner, 2026-10-28:
  "dig into options vs engine_options on the manager later on"). Sub-plan 2
  (`plans/2026-10-27-engine-context-2-engine-state.md`, C7) names the scene manager's copy of the
  engine's options `engine_options`, not `options`, because the event managers are built with the
  scene manager as their `game` and `unhandled_event` reads `getattr(game, 'options', None)`
  (`src/glitchygames/events/base.py:249`): an `options` attribute there would switch on
  unhandled-event checks that are off today. Decide whether that `getattr` duck-typing is the
  right contract (what should `game` be for an event manager, and where should it find the
  run's options?), and whether the two names should become one.
- **C16 (`MultiControllerManager`'s process-wide singleton) belongs to the player roster** (the
  owner, 2026-10-28: "makes sense for bitmappy"). Sub-plan 2
  (`plans/2026-10-27-engine-context-2-engine-state.md`) leaves audit row C16 of
  `plans/2026-10-25-engine-context.md` to the player-roster work: design
  `plans/2026-10-28-player-roster-design.md` on branch `feature/player-roster`, which moves the
  generic multi-controller code into the engine as a per-context roster and deletes the
  singleton (`src/apps/bitmappy/src/bitmappy/controllers/manager.py:69`). Until it lands,
  `tests/test_process_state_guard.py` lists the singleton under C16. Bitmappy's two other pieces
  of process state are settled (2026-11-21, `fix/bitmappy-context-slots`): the onion skinning
  manager is a slot (`bitmappy.onion_skinning.manager`, reset per test by the autouse
  `fresh_onion_skinning_manager` in `src/apps/bitmappy/tests/conftest.py`), and the AI training
  data is a frozen library installed once (`bitmappy.training_library`, audit row S21).
- **The performance gate could compare the FPS slice summaries too** (the controller,
  2026-10-29). Sub-plan 2's Task 17 gate (a) compares each recording's p50 and p99 processing
  times, base against branch; it could later also compare the mean and the "5% low"/"5% high"
  slice means #116 added to `RunSummary` (`src/glitchygames/recording_history.py`).
- **Process-wide state sub-plan 2 left open** (Task 16, 2026-11-10; the audit in
  `plans/2026-10-25-engine-context.md`). S20: `_warned_hertz_values`
  (`src/glitchygames/audio/pitch.py:79`) is not yet per context, so a second context never warns
  about a frequency the first did; it has no owning sub-plan yet. (S3, `release_channels`
  clearing the partition when any one context shut down, is resolved by Arcade sub-plan 4: an
  inner context never partitions the mixer nor calls it; only the outer engine's teardown
  does.) S8: `FontManager.__init__` sets pygame's one default font
  resolution from its context's `--font-dpi`, so the last `FontManager` made wins (sub-plan 7's,
  the inner engine, which keeps an inner context off the process services).

## Engine tools after Stage D (2026-10-27, workspace packages part 3)

Stage D moved every recording, replay and measurement tool into the engine
(`src/glitchygames/replay/tools/`, `plans/2026-10-26-workspace-packages-3-demos.md`). Left:

- **Paint `--compare-trace`'s ghost layer by layer** (decision 20 of
  `plans/2026-10-26-workspace-packages-3-demos.md`; the user, 2026-10-27, no half measures).
  OLD's items are blended over NEW's finished frame, so OLD's uneaten dot under NEW's Mr. Muncher
  draws over him. Interleave the games' draw layers in one frame (each layer: OLD's at the alpha,
  then NEW's), which needs OLD in the same process: do it when the engine context work makes an
  in-process OLD possible (`plans/2026-10-25-engine-context.md`, the Arcade spike's wrapper in
  `.superpowers/arcade-spike/`), replacing the child process and the per-pixel item rule
  (`replay/tools/compare.py` rule 10, `GhostCompositor`) rather than adding to them.
- **Logical-name collisions with outside packages.** `MEMBER_LAYERS`
  (`src/glitchygames/logical_names.py`) still names our members' packages, so an outside game
  whose package happens to be called `paddleslap` is labelled `games.paddleslap...` in its
  recordings. Kept because a frozen binary or a wheel install has no `pyproject.toml` to read
  the layers from; only `bundled_demos`' default stopped using it (Task D5). Fix: label a package
  by its layer only when it is the installed workspace member (its distribution's name).
- **`--profile` is ignored with a tool that runs in place of the game.** Since D4b, a game-flag
  tool with a game handler (`--record-golden-trace`, `--record-session`, `--measure`,
  `--report`, ...) runs from `GameEngine.__init__` (`registry.run_game_flag_tool`), before
  `GameEngine.start` starts the profiler, so `--profile` prints nothing; before D4b a profile
  was printed. Profile the handler too, or refuse `--profile` with such a tool.
- **Restarting a game through its console script on Windows is untested.** `--verify`,
  `--measure` and the onion skin start the running game again
  (`children.running_game_command`), which on Windows sees a launcher `.exe` in `sys.orig_argv`.
  Verify on Windows.
- **A launcher package's identity.** `console_script_identity`
  (`src/glitchygames/replay/tools/identity.py`, around lines 182-189) takes a console script's
  entry-point package as the game's. For a launcher (one package's script starting another
  package's game), `unmeasured` and the pre-commit hook then judge a different package's demos
  and revision than that game's own `--measure` does. Our nine console scripts are pinned by a
  test; resolve the launched game's package instead.
- **Tool option names are reserved in every game.** Every tool's flag and option is added to every
  game's parser (`registry.add_game_flags`), including generic names such as `report`'s
  `--threshold`, `--minimum-ms` and `--spans`, so a game defining one of them is refused at
  startup, on every run. Since the final Stage D review's fixes the refusal is clear
  (`GameEngine.initialize_arguments`, `reserved_flag_refusal`: exit 64, naming the flag and
  saying the engine reserves it, not an argparse traceback). Ours are pinned by
  `test_no_tool_option_clashes_with_any_of_our_games_arguments`, and the reserved names are
  documented (docs/architecture/gameplay_replay.md, "Tools for any game"). Still deferred: the
  rename to tool-prefixed names (`--report-threshold`) before outside games depend on these.
- **`tests/replay/tools/test_an_unseen_game.py` is slow:** about 94 s serial (20 s under
  `-n auto`), against a 60 s target. Share the built project and installed console script
  between cases, or run fewer `GAME` forms per tool.
- **The debug overlay draws under OLD in `--compare-trace`.** `ReplaySources.draw_overlay` draws
  the onion skin, and `SceneManager` draws the debug overlay before the doors' overlay, so OLD
  covers it. A correct fix is a new doors hook called before the debug overlay, say
  `EngineSources.draw_under_overlays(*, surface)`, implemented by the five `EngineSources`
  (`LiveSources` as a no-op; `HostSources`, `RecordingSources` and `PlaybackSources` forwarding;
  `ReplaySources` drawing the onion skin), with the onion skin moved from `draw_overlay` to it.
- **`--compare-trace` in the browser.** It is not refused up front under Pyodide, where there are
  no child processes; today a browser path has no options to give it. If one ever does, add
  `sys.platform == 'emscripten'` to `compare.compare_trace_refusal`.
- ~~**The browser guard's import closure and namespace packages below the top level.**~~ **Done**
  2026-12-12 (branch fix/browser-guard-nested-namespace, after the follow-up tidies, #360).
  `tests/ast_scanning.py`'s `module_source` looks each level up by its bare name, so a namespace
  level (no `__init__.py`) needs no imported parent; `import_closure` chains an entry point only
  through parents with source (real `a`, namespace `a.b`, real `a.b.c`; or namespaces `m` and
  `m.n` over real `m.n.o`), and any lookup error names the entry point and the module. Checked: the
  430 modules the guard reaches today have no namespace parent, so nothing changed for them.

From the final Stage D review (`.superpowers/sdd/2026-10-26-workspace-packages-3-demos/
final-review-stage-d.md`, Minors the controller deferred, 2026-10-27; I1-I4, M1, M3, M4, M6 and
the reserved-flag refusal were fixed):

- **M2: children find the project again for themselves.** `glitchygames verify|measure
  --project-root DIR` starts `GAME --verify|--measure` with `DIR` as its working directory
  (`traces.run_game_with_tool`), and the child runs `verify.verify_project_root` (through
  `settings.find_project_root`) again from there. If `DIR` has no `[tool.glitchygames]` and an
  ancestor has one, the parent reads `DIR`'s settings but the child works on the ancestor's
  (other goldens, another pending ledger). Fix: pass the resolved root to the child, through an
  environment variable `verify_project_root` honors (say `GLITCHYGAMES_PROJECT_ROOT`) or a
  hidden option (as `--replay-frame-stream` is hidden: `ToolOption(hidden=True)`).
- **M5: half of decision 17's seed rows run only through the game flag.** The command runs rows
  2, 4 and 6 and the audit refusal (`tests/replay/tools/test_an_unseen_game.py`, `SEED_ROWS`);
  rows 1, 3, 5 and 7 run only as flags, there and in `tests/replay/tools/test_random_seed.py`.
  The command forwards the seed verbatim (`Tool.child_arguments`), so the risk is low, but the
  "every tool, both front ends" constraint is not literally met for the seed table. Fix:
  parametrize `SEED_ROWS` over both front ends (mind the file's run time, above), or record
  there why one front end is enough.
- **M7: "no installed console script" misleads a pipx user.** `children.resolve_game` searches
  only this interpreter's distributions (`game_entry_point`), so a game installed with pipx (its
  console script on `PATH`, in another environment) is refused with "no installed console script
  or importable module has that name". Fix: say "in this Python environment" with
  `sys.executable`, and suggest the script-path or `MODULE:CALLABLE` form
  (`children.unknown_game_message`).
- **M8: game arguments without `--` get no hint.** `glitchygames record-trace mygame
  run.jsonl.gz --resolution 640x480` (no `--`) fails with argparse's "unrecognized arguments".
  Fix: in `command.main`, parse with `parse_known_args` and, for unknown arguments on a tool that
  runs the game, refuse with "(arguments for the game go after a bare --)" (exit 2, argparse's,
  or 64 to match the other usage refusals: decide with the user).
- **M9: `report` on a directory says "no such recording"** (exit 66, `MISSING_INPUT`), which is
  wrong about why (`src/glitchygames/replay/tools/report.py`). A path that exists but is not a
  file is unusable input (65; src/glitchygames/exit_codes.py says so), or say "is a directory".
- **M10a: `compare._accept`'s post-deadline race** (from the D10 review;
  `src/glitchygames/replay/tools/compare.py`, `_accept`, around lines 662-670). When a stranger's
  connection is refused after the connect deadline, the wait ends at once
  (`_never_connected`), though OLD's real child may already be in the listener's backlog. Fix:
  before giving up, accept once more without blocking and check that connection's token.
- **M10b: "behaviour" in `report`'s help** (`registry.TOOLS`, the `report` tool's `help`, from
  scripts/recording_report.py; accepted earlier). The project's prose is American: "behavior".
  Its help text is pinned by the tests that compare it with the script's old parser.

Found while fixing that review (2026-10-27):

- **The command's SIGTERM kills a recording child outright.** `glitchygames record-trace`,
  `record-session` and `replay-trace` wait on their game through `process.run_command`
  (`children.launch_game` with no timeout), so when the command is stopped by a signal,
  `subprocess.run` SIGKILLs the game: its recording is left unclosed (it still reads up to its
  last full frame). `verify` and `measure`'s games are stopped gently
  (`process.run_command_stopped_at_timeout`: SIGTERM, then the kill after the grace period),
  which lets the game's engine close what it writes. Consider the gentle stop for every launch.
- **`unmeasured`'s child has no timeout.** `measure.child_unmeasured` starts a game named
  otherwise than by its console script with `--unmeasured` and `timeout_seconds=None`; a script
  that is no game would hang it as `verify` and `measure` did before `game-timeout-seconds`
  (games from the settings are console scripts, read without starting them, so only `--game`
  names reach it). Give it the same timeout.
- **A rebaseline carries OLD's old absolute paths into NEW** (review m5 of D15, 2026-10-27).
  Every path the tools write into a file is stored relative to the project root
  (`src/glitchygames/replay/tools/settings.py` `stored_path`), but `rebaseline_header`
  (`src/glitchygames/replay/rebaseline.py`, near `header = dict(original_header)`) keeps OLD's
  header as it is: OLD's `options` (its `record_trace` and other path options) and its earlier
  `measurement_runs[*].rebaselined_from`. Rebaselining a recording made before D15 item 4, or
  one recorded elsewhere, so carries absolute paths into NEW; only
  `tests/test_our_stored_paths.py` catches them, and only in tracked files. Fix: pass the
  inherited `options` through `stored_options` and each earlier run's `rebaselined_from`
  through `stored_path`. `stored_options` lives in `src/glitchygames/engine/game_engine.py`,
  which imports `rebaseline.py`, so it must first move below the engine (beside `stored_path`,
  with `registry.path_option_destinations`, whose import would then have to stay light).
- **The startup options block is CRITICAL "for now"** (Part 3 Stage D, Task D18, 2026-10-28;
  the owner: "Log that at critical" ... "Do it for now").
  - Every engine start logs the run's whole options dictionary at CRITICAL
    (`GameEngine._log_the_startup_options`, `startup_options_block` in
    `src/glitchygames/engine/game_engine.py`), so it shows at every level. It prints on every
    launch, and in every engine the test suite starts: a serial `CI=true` run with the WARNING
    live log (as CircleCI's Linux job runs, `PYTEST_WORKERS=0`) printed 408 blocks, 29406 of its
    59466 lines (macOS, 2026-10-28). Under xdist (`nox -s test` locally, `-n 8`) the live log
    shows none; a failing test's captured log still holds its block.
  - Revisit: a direct startup line (stderr, not the log) that tests and the headless tools turn
    off, or CRITICAL only beside a crash (the options logged with the exit-70 traceback).

## World space follow-ups (feature/engine-world-space final review)

- **Clockwork Keep's start-of-scene camera swoop (game design decision):** at scene start the
  camera eases down from world y=0 to the tinker instead of starting on it. It was preserved on
  purpose during the migration so the golden traces match the baseline. A
  `self.camera.snap_to(...)` (or `snap_followed_axes_to`) at the end of `ClockworkKeepScene.setup()`
  would remove it; that changes every floor's opening frames, so it needs a golden
  expected-difference entry. Decide whether the swoop is wanted.
- **Review focus 3 gap:** no shipped game calls `snap_to` in `setup()`, so "a game that snaps in
  setup keeps doing so" is pinned only by `tests/world/test_camera_follow.py::TestSnapToThenAim`
  (function level) and, per game, by the golden traces. Add a frame-level test with a scene that
  snaps in `setup()` if a game starts doing it.
- **Review focus 4 gap:** int `world_x`/`world_y` and the missing-`world_y` `TypeError` are tested
  at function level (`tests/world/test_positioning.py`), not through `_run_scene_frame`
  (positioning calls the same function; acceptable, noted).
- ~~**Review focus 5 gap:** pacing re-anchor after a hitch proven only in the timer tests~~ Done:
  `tests/world/test_finish_frame.py::TestPacingAfterAHitch` runs `SceneManager.start()` with the
  real deadline policy and checks every frame after a 2 s hitch takes exactly one period.
- **WORLD shake, misuse ordering:** a game that calls `camera.update()` in the render phase
  (`update()`) while the engine also aims advances the shake twice that frame and gets no
  double-update warning (the aim ran first and saw no game update). Calls in `dt_tick` are
  handled (one advance, one warning). Remove such calls; consider warning from `update()` itself.

## Gameplay replay

- [ ] **Stale `frames_vary` marks** (2026-12-13, live frames on a fixed frame time): ten tests
  carry `frames_vary(reason='the session runs the real frame loop: each frame moves by its
  measured frame time')`, but the harness now serves their live frames `FRAME_SECONDS`
  (`tests/live_frame_time.py`), so the reason no longer holds and their frames may now match
  across drivers. Run the driver comparison on them with the marks dropped; drop each mark whose
  frames match, and restate the reason of any that still vary.
  - `tests/replay/tools/test_scripted_sessions.py`: `test_scripted_session_records_and_replays`,
    `test_a_polled_input_session_shows_the_posted_keys_held`,
    `test_a_session_drops_events_left_queued_before_it`,
    `test_a_session_with_a_stand_in_pad_records_and_replays_it`,
    `test_a_session_with_no_stand_in_devices_has_no_devices_at_all`,
    `test_a_tail_whose_quit_does_not_quit_fails_the_recording`.
  - `tests/world/test_gameplay_replay.py`:
    `TestRecordedAxisDeadzone::test_the_recording_holds_the_raw_stick_position_and_the_deadzone`,
    `TestRecordedAxisDeadzone::test_a_replay_given_another_deadzone_plays_the_recorded_one`,
    `TestRecordedAxisDeadzone::test_without_the_recorded_deadzone_another_one_diverges`,
    `TestRecordedDisplaySize::test_a_recording_on_a_window_of_another_size_replays_at_that_size`.

- [ ] **A replay touches nothing real** (clipboard, the player's files, the sound cache): decided, not
  built: [the plan](2026-11-24-replays-touch-nothing-real.md).
- [ ] **In-process replays: review leftovers** (fix/shared-in-process-replay-helper, 2026-12-07;
  bugs/2026-12-07-in-process-replays-discarded-their-exit-code.md):
  - A mirror measurement child cut short (`ReplayCutShortError`) exits Python's 1, whatever the
    replay's code was (MISSING_INPUT reads as `failed (1)`; the name is only in the traceback
    tail). Catch it at each `--child`/`--once` entry (`churn`, `clone_loop`, `clone_speed`,
    `state_size`) and exit with `error.exit_code` after printing the message.
  - `tests/replay/tools/test_children.py::test_in_process_replays_one_after_another_each_end_with_their_own_exit_code`
    proves the third replay still matches, but asserts nothing direct about the child's state
    after the runs (no current engine context left, signal handlers restored): add those checks
    so a future leak is named where it happens.
  - Not yet run by anyone: `scripts/ai_behaviour/capture.py` on a real diverging recording end
    to end (its tests patch the entry point), and `scripts/frame_phase_probe.py` on a desktop
    run that ends with an exit code other than SUCCESS.
- [ ] **Every format's version number is a member of a string enumeration** (the owner, 2026-11-25: "Any
  formats we create need to have their integer based version #s in a string enumeration for
  ease-of-refactor"). Members named for what changed; files keep the same integers, so nothing committed
  is rewritten. Today: `tracing.TRACE_FORMAT_VERSION` and `READABLE_FORMAT_VERSIONS`, its copy
  `replay/driver.CONTROL_EVENTS_FORMAT_VERSION`, `state/manager.SAVE_FORMAT_VERSION`,
  `audio/assets` (current and legacy sound files), `audio/spec.AUDIO_RENDER_VERSION`,
  `ai_link.PROTOCOL_VERSION` and the service's own copy (separate code: a test that they agree). Found by
  name; formats without a `VERSION` constant still need a search.

- **Rumble door** (the user chose option c, 2026-10-20): rumble goes through the doors like
  events, saves and devices. Live sends to the real controllers; a recording also writes each
  send (`rumble_sent`: low/high levels, duration, target device) into its frame; a replay
  compares the sends with the recorded ones (a rumble regression is a divergence, as a sprite's
  is) and sends them to nothing or, in a watched replay, to the viewer's controller; a playback
  scope's policy decides per kind (instant replays may rumble, demos stay silent). The door
  owns the device mapping, which replaces the per-count joystick cache
  (`ConnectedRumbleDevices`) and the scope's asked-but-unused counts
  (`SceneManager._rumble_devices_for_scope`).
- **TODO (plan later): physical outputs as recorded events.** The user's direction
  (2026-10-20): an output such as rumble is both an event and a per-frame output record, so it
  can drive more than pygame/SDL (an Arduino over serial, other programmable devices) and leave
  a record of the physical behaviour for playbacks, devices and tools that post-process a
  session. Shape to plan:
  - Command events: a request to do something physical (rumble this controller at these
    levels for this long). Game code, or the game wrapper (the external control API), posts
    one; the engine intercepts the kinds it knows and translates them into the calls (the
    rumble door, a serial sink) instead of handing them to the scene. A wrapper's injected
    commands are input from outside the game, so they go through `post_input_event` and a
    replay serves them (BUGS.md #84's API).
  - Output record: what the engine actually did, per frame (`outputs`: kind, target, payload),
    written by the recorder, compared by a replay (an output regression is a divergence) and
    read by playbacks, devices and tools. A notification event of the same output lets game
    code or a wrapper react to it.
  - Sinks: pluggable per kind (SDL rumble, serial, MIDI out, OSC, DMX); a playback's policy
    picks which sinks it drives (rumble door, above). MIDI out's ports and their writes (not
    recorded until this record exists) are built: `plans/2026-11-24-midi-devices.md`.
  Other candidates worth recording the same way:
  - Haptics beyond rumble: trigger rumble and adaptive triggers (DualSense).
  - Controller lights: DualSense/DualShock light bar colour, player LEDs.
  - Audio cues: which sound or music started or stopped, on which channel, at what volume (audio
    regression checks; syncing lights or video to the game's sound).
  - Speech: text-to-speech lines and the DualSense speaker's audio.
  - Screen effects: shakes and flashes as they start (synced external lights; highlight reels).
  - Game milestones: score changes, lives lost, level start and end, achievements (`GAMEEVENT`
    today; analytics, highlight reels, the external control API's notifications).
  - Save writes: what was written and when (they are sandboxed in a replay; recorded, they could
    be compared).
  - Presentation changes: fullscreen, resolution and window changes.
  Input from such devices (an Arduino's buttons) would come back through the input door as
  device events, recorded as external input like a controller's. MIDI in already does
  (`plans/2026-11-24-midi-devices.md`).
- ~~**Content hashes and measurement history in recordings**~~ **Done** 2026-10-21 (design doc
  `plans/2026-10-20-recording-content-hash-and-history.md`, hashing option "Better"; plan
  `plans/2026-10-21-recording-content-hash-and-history-implementation.md`). The golden fixtures
  and bundled demo were rebaselined (the plan's Task 5, 2026-10-21) and carry one run each.
  Follow-ups: C12 through `recording_content_hash`; a git commit per run if the user decides
  for it; a CI processing-time check needs a baseline rebaselined on its runner (the fixtures'
  times are the developer machine's). A per-frame
  `content_hash` of everything the game did (times left out), and newest-first history lists
  across rebaselines (`processing_seconds`, `content_hash`, a header `measurement_runs`; depth
  constants starting at 10), so the baselines in the repo record behaviour and speed over time.
  The recording-level hash is derived from the frame hashes, not stored.
- ~~**Processing-time comparison**~~ **Done** 2026-10-20: `processing_seconds` per recorded
  frame, `--compare-processing` and `--max-processing-slowdown PERCENT` (exit
  `PROCESSING_SLOWER`, 8); contract in `src/glitchygames/replay/processing.py`, user docs in
  `docs/architecture/gameplay_replay.md`. Follow-ups: a CI job that keeps a baseline recording
  per runner and checks it; the golden fixtures and bundled demo hold no processing times until
  they are re-recorded (the scancode TODO's re-record would add them).
Design: `plans/2026-10-19-gameplay-replay.md`. Master plan:
`plans/2026-10-19-gameplay-replay-implementation.md`, with one sub-plan per part. User docs:
`docs/architecture/gameplay_replay.md`; engine summary in CLAUDE.md ("Clocks", "Gameplay Recording
and Replay").

- ~~**Part 1, replay core**~~ **Done** on `feature/gameplay-replay`
  (`plans/2026-10-19-gameplay-replay-core.md`): the doors (`src/glitchygames/sources.py`,
  `live_sources.py`, `RecordingSources`, `ReplaySources`), the clocks (`src/glitchygames/clock.py`,
  `Scene.game_time`), input snapshots, the devices and saves doors, the supervisor hook and
  control events, trace format 3, `--replay-trace`, `--replay-fps`, `--audit`, golden replay
  fixtures and the doors guard (`tests/test_engine_doors.py`). This replaces the old "Gameplay
  replay" entry; its items (wall-clock reads in gameplay, polled input, reference mapping) are all
  done.
- ~~**Part 2, replay tooling**~~ **Done** (`plans/2026-10-19-gameplay-replay-tooling.md`):
  `--headless` (Task 1: any run on SDL's dummy drivers; replays then run unpaced, print the
  divergence report and exit with `ExitCode` members; it replaced the private `--replay-unpaced`);
  watched replays (Task 2: the `ReplayViewer` outer loop at 60 Hz real time running the recorded
  game's frames from an accumulator, `ReplayControls` for Space pause / `.` step / `]` `[` speed /
  Esc quit with one action per press, the status bar, pausing at a divergence or the end with the
  debug overlay on, and the "Press Spacebar to Start Game Replay" start screen after frame 0 with
  the F3/F4 hint, drawn by the pause screen's `MessageScreen`; KEYDOWN/KEYUP stay unblocked at SDL
  and reach only the replay controls and the debug overlay); step back (Task 3: `,`, Home and D
  restart the replay process at a pause frame, `--replay-pause-at-frame N` rebuilding there
  unpresented and muted, the first process supervising later restarts through a handoff file).
  bookmarks (Task 4: B bookmarks the frame shown, S saves `x.bookmarked.jsonl.gz` with
  `breakpoint` control events that pause a watched replay of the copy; a restart with bookmarks
  saves and replays the copy); the pytest plugin for recordings (Task 5:
  `src/glitchygames/testing/replays.py`); `--rebaseline` (Task 6: `--replay-trace OLD --rebaseline NEW
  --headless` replays OLD's inputs on the current code without stopping at divergences, writes
  NEW atomically with OLD's inputs and the current sprites, prints a summary of the frames and
  sprites that changed and exits `SUCCESS`; `src/glitchygames/replay/rebaseline.py`).
- ~~**Part 3, in-game playback**~~ **Done** (`plans/2026-10-19-gameplay-replay-playback.md`):
  scene starts (`src/glitchygames/scene_start.py`, `replay_arguments`, `CAPTURES_SCENE_START`), the
  playback scope (`src/glitchygames/replay/playback.py`; does not block real input at SDL; real
  input reaches only its "exit playback" check), demos (`play_recording` and the bundled
  PaddleSlap demo, played by its game-over screen when idle, replay-tested by
  `tests/replay/test_bundled_demos.py`), instant replay (`src/glitchygames/instant_replay.py`,
  `INSTANT_REPLAY_SECONDS`, `end_playback` from a supervisor, repeated replays through the
  resume bridge) and ghosts (`src/glitchygames/replay/ghosts.py`).
- **Plain recording over a replay (`--record-trace` with `--replay-trace`) stays refused**
  (`ExitCode.OPTIONS_REFUSED`, 64; `GameEngine._refuse_an_unsound_recording_over_the_replay`),
  pointing at `--rebaseline NEW --headless`, which wires `ReplaySources.last_batch_origins()` and
  `ReplaySources.recording.recorded_frame_fields()` into `RecordingSources` (`replayed=`). A
  watched rebaseline (or `--record-trace` over a watched replay) would need the viewer's held
  frames and keys kept out of the recording; open it only if a use appears.

Follow-ups (not in any plan yet):

- **State snapshots:** serialize game state for fast step-back and instant replay of long
  scenes; today both re-simulate from the scene's start (spec, out of scope). A watched replay's
  step back restarts the process and rebuilds every frame up to the pause frame; an instant
  replay re-simulates the whole scene, so it is refused past
  `MAX_INSTANT_REPLAY_FAST_FORWARD_SECONDS` (60 s) and its journal (about 0.5-1.5 MB per minute)
  is dropped then. Snapshots every N seconds would bound both to N seconds of re-simulation and
  let the journal drop frames before the latest snapshot; rollback netcode needs the same.
- **Cheat device spec:** cheatable-field declarations, codes and UI. It plugs into the supervisor
  hook (`SceneManager.add_supervisor`: it runs after the frame's logic and events, so a change
  is drawn that frame and seen by collision on the next) and records each action as a control
  event (`record_control_event(kind='cheat', data=...)`), which a replay must re-apply on the
  same frame: add its kind to `REAPPLIED_CONTROL_EVENT_KINDS` (src/glitchygames/supervision.py),
  as `breakpoint` is, and apply it in a control event handler. Its reads should go through the
  same named fields the external control API would expose (spec section 2, out of scope).
- ~~**Supervisor posts outside a playback scope** (BUGS.md #84)~~ **Done:**
  `recording.post_input_event` (recorded as external input; every replay serves it). Left: a
  `--replay-trace` of a session whose live supervisor posted during a scope still needs that
  supervisor in the replay (`replay/playback.py` Limits): the scope's pump would have to use
  the installed replay's batch origins to tell a served input post from a scope post.
- ~~**Joystick-mode rumble inside a scope**~~ **Done:** each send asks the scope's devices door
  (a device cache of its own, so the live one is untouched) and rumbles no device. Left: the
  scope's rumble controller starts fresh, so its sends can fall on other frames than the
  recording's (documented in `replay/playback.py` Limits).
- **"Take over" handover:** let the player take control part way through a replay. It must end or
  suspend the SDL input block at the handover and switch the doors from recorded to live input.
- ~~**Audit test helper suppressions**~~ **Done:** every child process, the tests' included,
  starts through `glitchygames.process.run_command`, the one `subprocess` suppression.
- Deferred review notes still open: no test pins the first FPS log waiting one interval;
  `selection.get_state_summary` can return `-inf` for `last_update_time` (not strict JSON);
  `ControlEvent` is unhashable; `tests/test_tracing.py`'s `test_unknown_version_is_refused`
  duplicates `test_unknown_format_version_is_rejected_on_open`; `src/glitchygames/tracing.py` uses
  `cast('int', format_version)` where narrowing would do; `open_controller`'s
  `controller.quit()` inside its `except` (`src/glitchygames/input/devices.py`) could hide the
  original error if `quit` itself raises; a save's metadata `version` 1.9 is accepted as 1
  through `int()` (`src/glitchygames/state/manager.py` `_metadata_version`, pre-existing). Resolved by Part 3: `push_scoped_sources` refuses the installed
  sources (`SourcesAlreadyInstalledError`), so `reset_sources` never uninstalls one object
  twice; `start_trace_recording` can only run before the first frame (`install_sources` raises
  `SourcesAlreadyRunningError` after it), when no playback scope can be active, so it always
  wraps the installed doors.
- Bugs found during the replay core and not fixed (BUGS.md, Active): #67 (Bitmappy's
  joystick-event trigger conversion assumes pygame 1's integer axis scale; resolved
  2026-10-31, bug sweep 2), #68
  (`ControllerEventManager` keys controllers by device index but routes events by instance id;
  resolved 2026-10-22 with #181),
  #72 (`BitmappyMultiControllerEnhancements` stores a duration where a timestamp is expected;
  resolved 2026-10-31, bug sweep 2), #73
  (PaddleSlap sets the `game` logger to INFO at import; resolved 2026-10-31, bug sweep), #74 (`debug_events` is always False;
  resolved 2026-10-23: it is the `--debug-events` flag now),
  #75 (`pygame_needs_fastevents` compares major and minor separately; resolved 2026-10-31,
  bug sweep 2).

## Headless capture to raw files and a frame/audio ready latch — groundwork for an external control API

User request (2026-10-19). Not planned yet; needs a brainstormed spec. Each part below is a
candidate ticket. The fuller design notes (lossless A/V streaming as its own API separate from the
event/state stream, the packet format, transports, and what to reuse from the replay engine) are in
[`plans/2026-10-20-av-capture-and-streaming.md`](2026-10-20-av-capture-and-streaming.md).

### Headless capture (`--headless DIR`)

- `video.raw`: every presented frame appended as raw RGBA, plus a small sidecar (for example
  `video.json`) giving width, height, pixel format and frame count, so it can be piped to
  `ffmpeg -f rawvideo -pixel_format rgba -video_size WxH -framerate N -i video.raw ...`.
- `audio.raw`: the mixer's final output as raw PCM, 44100 Hz, signed 16-bit, stereo (the engine's
  mixer format). The dummy audio driver plays nothing, so this needs a capture tap on the mix (see
  the latch section below for why a tap alone is not enough in lockstep mode).
- To consider: aligning the two streams by frame number; disk size (a 640×480 RGBA frame is
  about 1.2 MB, so about 74 MB per second at 60 FPS); frame-skip and downscale options.
- Builds on `--headless` (any run, not only replays; Part 2 Task 1 of the replay plans).

### One ready latch per frame (the frame is a packet)

Amended (user and controller decision): one latch tied to the frame, not separate "frame ready"
and "audio buffer ready" flags.

- Each frame is one packet: the presented picture plus exactly the audio that plays during that
  frame. The sample count comes from that frame's duration (about 735 stereo samples at 60 FPS;
  44100 / 60.01 = 734.9), with the fractional sample carried forward to the next frame so the
  stream never drifts.
- The engine sets the latch to 1 when the packet is written; the consumer reads the picture and
  the audio and writes 0.
- **Lockstep mode** (the engine waits for the 0 before the next frame; deterministic and complete,
  which is what an AI consumer needs) requires the engine to render each frame's audio slice
  itself: an offline, per-frame mixing path. pygame's mixer runs on its own real-time thread even
  with the dummy driver, so it cannot simply be tapped while the engine waits. The synth and
  live-voice code (`src/glitchygames/audio/synth.py`, `live.py`) already generates samples; sounds
  played through `pygame.mixer` (`SoundBank`, loaded sound files) would need the offline path too.
  **This is the main design question.**
- **Free-running mode** (the engine never waits): the latch covers frames only. Audio is a
  continuous stream in a ring buffer that the consumer reads at its own pace, with no audio latch.
- Transports to compare: shared memory or an mmap'd file, a local socket, the API. Exposing the
  latch through an API is a later ticket.

### External control API (brainstorm)

- **Observe:** raw pixels (full or downscaled); sprite state as data (the trace sample,
  `glitchygames.tracing.sample_scene_frame`); declared game state such as score, lives and level
  (shared with the future cheat device's named fields); the frame's audio packet and the sounds and
  voices started this frame; frame hashes (`src/glitchygames/replay/audit.py`'s `frame_digest`).
- **Act:** input injection through the doors, as an "external input" source alongside live and
  replay (`src/glitchygames/sources.py`); scripted supervisor actions at the existing hook
  (`src/glitchygames/supervision.py`); time control (pause, step, speed, reset with a seed); save and
  load state (needs state snapshots); scene control.
- **Output:** draw pixels, lines, rects, text and sprites to an overlay layer that is never in
  traces unless asked for; play a voice from a waveform equation or a preset, with duration, pitch
  curve and envelope, through the synth toolkit and live voices; speech through TTS; rumble and
  LEDs.
- **Recording:** start and stop `--record-trace`, fetch the recording, replay it, run `--audit`.
- **Shape:** a Gymnasium-style environment wrapper, `reset(seed)` and
  `step(actions) -> (observation, reward, done, info)`, built on lockstep mode and the seeded
  doors. Transports: shared memory locally, WebSocket or HTTP remotely. Check what
  `src/glitchygames/api/` already provides (today a FastAPI server and client for AI sprite
  generation, `glitchygames-server` / `glitchygames-client`). Security: authentication for remote
  input, rate limits, a read-only spectator mode.

### Where it leads (later epics)

- AI players and testers, whose runs are replayable and auditable.
- Twitch Plays: chat mapped to input, with voting or anarchy modes and per-viewer cooldowns,
  streamed from `video.raw` / `audio.raw` through ffmpeg.
- Remote multiplayer: lockstep input sync on the deterministic doors, checked with frame hashes.
  Rollback netcode needs state snapshots, the same prerequisite as fast step-back and long instant
  replays.
- Spectating by streaming recorded inputs.

### Prerequisites already built (replay Part 1)

The doors, deterministic simulation, recordings, the supervisor hook, the input-blocking helper
(`src/glitchygames/replay/input_blocking.py`), the golden fixtures and `--headless` (any run, not
only replays; Part 2 Task 1).

## Website (glitchy.games)

Design: `docs/specs/2026-10-27-glitchy-games-website-design.md` (2026-10-27/28).

- **Build and host PyScript and Pyodide ourselves** (the owner, 2026-10-28; needs a brainstorm
  first).
  - Today `browser/index.html` loads PyScript's `core.js` / `core.css` from `pyscript.net` (and
    Pyodide comes from its CDN), so `play.glitchy.games` depends on third-party CDNs being up
    and unchanged, and can't send cross-origin isolation headers (COOP/COEP): COEP would block
    those CDN files.
  - Self-hosting them (built or vendored, served from our own S3/CloudFront) removes that
    dependency and makes COOP/COEP (SharedArrayBuffer, threads) and a strict
    Content-Security-Policy possible.
  - To brainstorm: build from source or vendor release files; where the build runs (CircleCI
    beside the pygame-ce WebAssembly wheel); version pinning; the bundle size it adds to the site.
- **Ideas from pygodide** (the owner, 2026-11-22; PyPI 0.1.0, github.com/Elan456/pygodide; we
  don't need the tool itself: it is build tooling over Pyodide, which we already run on through
  PyScript, and its 2.5x frame-rate claim is against pygbag's runtime, not Pyodide's).
  - Done (2026-12-19): a headless-browser check that every browser build loads and reaches its
    first frame, `nox -s browser-load-check` (`scripts/check_browser_games_load.py`, on the
    measurement's own loading path), run by CircleCI's deploy-docs before it publishes and,
    since 2026-12-19 (the owner), by the browser-load-check job in a branch's pipeline when
    the change touches a browser bundle's input (`scripts/ci_change_scope.py`).
    Follow-ups: the page loads PyScript and Pyodide from their CDNs, so the check needs the
    network (offline it fails naming the address; vendoring them would make it, and the site,
    work offline); the check answers only a one-page font download prompt (a game whose
    prompt pages, or that asks for a fetch-only face's consent, fails it until it pages or
    answers those too); each game loads in a fresh profile, so Pyodide is fetched seven times a
    run (about a minute on a Mac); a game's expected first-visit prompts are listed by hand in
    `GAMES` (`first_visit_loader_screens`), not derived from the font catalog's bundled and
    fetch-only faces.
  - itch.io packaging (a zip of the bundle), if wanted.
- **Website follow-ups from the build's final review** (2026-10-28; minors, deferred). Done with
  the games on the website (2026-12-19; `infra/README.md`, Publishing): the 404 page for missing
  files, and the publisher's fixes (pages after other files, `delete_objects` errors raised,
  unchanged files skipped, delete markers expired, `.well-known/` published, a clear message for
  a missing `CIRCLE_OIDC_TOKEN_V2`). Left:
  - The redirect regroups repeated query keys and drops `=` on empty values (harmless today).
  - Weak cross-stack references: after replacing the site's bucket or distribution, deploy
    `GlitchyGamesSiteDeployRole` with `--force` or its role keeps the old ARNs.
  - CircleCI: give `test-website-aws-infrastructure`/`deploy-site` a uv cache key with
    `infra/uv.lock`.
  - The `glitchygames.ai` redirect distribution sends no HSTS (found at go-live, 2026-11-20:
    the `glitchy.games` hosts' 301s carry `strict-transport-security`, the `.ai` ones don't), so
    a browser's first `http://glitchygames.ai` request isn't upgraded by the browser itself.
    Give `GlitchyGamesAiRedirect`'s behavior the same security headers policy as the site's.
- **The docs' "Play in the Browser" link** (`zensical.yml`, `mkdocs.yml`) still points to
  GitHub Pages `play/`; the spec (Publishing) says to point it at `play.glitchy.games` once live
  (the games are at `/games/` since 2026-12-19). Whether `play/` keeps publishing is the spec's
  later cleanup.
- **Protect the CircleCI OIDC provider from deletion** (final review of performance data in S3,
  sub-plan 1, 2026-12-13). The provider lives in `GlitchyGamesSiteDeployRole` and the deploy
  role and both performance roles trust it, the performance stack through a cross-stack output.
  Replacing or deleting that stack (or the provider) would cut all three off; give the provider
  a retain policy, or move it to a stack of its own, and say which in `infra/README.md`.
- **One CircleCI job publishes the docs and the site** (the owner, 2026-11-20). `deploy-docs`
  and `deploy-site` are two jobs, each under its own serial-group lock (`ci/deploys-in-parallel`);
  since the games joined the site (2026-12-19) `deploy-site` waits for `deploy-docs`, whose
  games it publishes (handed over in the workspace), so they no longer run side by side. The
  owner wants them as one job, with the two publishes in parallel inside it as far as they can
  be: the games build (inside the docs build's post-build hook today) must come before the site
  upload, so only the rest of the docs build and the upload can overlap. Keep what the two jobs
  guarantee today:
  - the docs deploy waits for no test job;
  - the site publish waits for `test-website-aws-infrastructure`;
  - two back-to-back merges cannot race gh-pages;
  - a deploy whose main is already published stops.
- **The site deploy stops when main is already live** (2026-11-20, the follow-up to
  `ci/deploys-in-parallel`). `deploy-site` now moves to main's tip before publishing, but it
  publishes again even when that commit is already live, unlike the docs deploy, which reads
  gh-pages and stops. Since 2026-12-19 it stops when main moved past the games it was handed
  and when `deploy-docs` built none, and the published games carry their stamp at
  `play.glitchy.games/games/site_build.json` (the commit they were built from). When
  `deploy-docs` built none, `deploy-site` already reads that stamp over HTTPS and fails unless it
  names the commit (the owner, 2026-12-19). Proposed, for a deploy that did build the games:
  - the marker: the games' stamp serves, as long as every publish carries the games (a
    `--without-games` publish removes it); or `glitchy_site.publish` writes its own;
  - the job's first step reads it back, over plain HTTP from play.glitchy.games so no IAM
    change is needed, and halts when it matches;
  - if IAM must change after all, that stack deploy is the owner's.
- **The infra tests patch with `mocker`** (the owner, 2026-12-19, queued). `infra/` gained
  pytest-mock in its dev group with the games-on-the-website branch, whose new tests
  (`infra/tests/test_glitchy_site_games_site.py`) use `mocker`. The older ones still use
  `monkeypatch`: `infra/tests/test_glitchy_site_publish.py` and
  `infra/tests/test_glitchy_site_stacks.py`. Convert them to `mocker.patch` / `mocker.patch.object`
  (autospecced where the patched name is a function, so a call its real signature refuses
  fails), and keep each test's subject unchanged.
- **Email at the domains** (the owner, 2026-10-28: "a later task"; needs a plan). The Route 53
  move drops Namecheap's email forwarding (unused today); a provider (e.g. Amazon SES) would
  add MX, SPF, DKIM and DMARC records to the zones.

## Trace format ideas (pending a user decision)

- **A later trace format version (v4; v3 is the replay format):** record each world sprite's world position and snap mode, and the camera
  position and WORLD shake offset, in every frame. Today traces hold only rect and visibility, and
  the golden test samples world and camera positions from the live run (`WorldSampler` in
  `tests/world/test_golden_traces.py`), so a baseline cannot be checked against its own world
  state.
- **Camera-relative traces:** record world sprites in world coordinates (or relative to the
  camera) instead of screen rects, so a change to camera smoothing alone shows up as one camera
  difference rather than as a difference on every sprite.

## Bitmappy

- All Galibmap/GEDIT-derived features (hitbox editor, mirror/rotate, replace colour, colour wells,
  directional templates, tile mode, frame alignment, metadata panel, magenta-key decision):
  `plans/2026-10-18-level-tools-d-bitmappy-updates.md` (D1–D10).
- `plans/future-features.md` (the older feature roadmap, moved from the repo root on 2026-10-18):
  its item 38 (frame alignment command) duplicates plan D's D8.
- A changed-pixels-only canvas redraw (the canvas repaints every pixel on each redraw). The old
  `dirty_pixels` list was removed unread (BUGS.md #178.15, 2026-11-01); a new design must also
  mark everything on pan, frame switch, hover and onion-skin changes.
- **In the browser, Save works like Load** (the owner, 2026-11-20). Load already skips the in-game
  dialog and opens the browser's file picker (`editor.py` `on_load_dialog_event`, through
  `glitchygames.user_files`), but Save still opens the in-game dialog, asks for a typed name
  (on a phone, with no keyboard) and then downloads (`ui/dialogs.py` `on_confirm_event`). In the
  browser, Save skips the dialog: Chromium browsers get the real "Save as" dialog
  (`showSaveFilePicker`) with a suggested name; Safari and Firefox get a download with that
  name (on iPhone, the share sheet's Save to Files). The suggested name is the name the sprite
  was loaded with, or `sprite.toml`. The desktop keeps its dialog. Check in Chrome, Safari and
  on a phone. The phone keyboard for other text input is in
  `plans/2026-11-20-window-owner-events.md` (question 8).
- **Multi-line text box: more of what text editors do** (2026-12-16, from
  bugs/2026-12-15-multi-line-text-box-keeps-a-stale-selection-it-never-draws.md; not approved yet).
  Left or Right with a selection moves one step from the cursor (existing tests pin it); most
  editors jump to the selection's start or end. Also: drag to select, double-click to select a
  word, Shift+click to extend, Shift+Up and Shift+Down to extend, Home and End, undo. Cmd on macOS
  (`KMOD_META`) is handled as Ctrl for every shortcut (select all, copy, cut, paste, clear, submit):
  fine on macOS, but on Windows and Linux the Windows or Super key does it too. A line drawn
  through the shaping helper (Arabic, Thai) highlights whole when any of it is selected, and the
  cursor and the click still use unshaped measurements for it; per-character places need the
  helper to report them. A glyph that overhangs its advance (a `j`'s hook) sticks one pixel out of
  its highlight.
- **Multi-line text box: wrapping leftovers** (2026-12-16, from the review of
  bugs/2026-12-16-multi-line-text-box-loses-a-newline-after-a-dropped-space.md; not approved yet;
  all in `src/glitchygames/ui/text_widgets.py`, `MultiLineTextBox`):
  - A typed line loses its indent once it wraps: `'    indented text that wraps'` is drawn as
    `indented text` and `that wraps`, while a line that fits keeps it.
  - ~~Changing the box's width or font does not wrap its text again until the text changes.~~ Fixed
    2026-12-16, with the mouse wheel, which did nothing over the box
    (bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md).
  - The scrollbar covers the ends of long lines (found 2026-12-16): the text wraps to the box's whole
    width, so in a box that scrolls up to 8 pixels of a full line are under the scrollbar, and a
    click on them is the scrollbar's.
  - `tests/ui/test_widgets.py`'s `test_map_cursor_pos_stops_at_the_end_of_a_shorter_wrapped_text`
    sets `_text` by hand to a state no wrap makes, and is the only reason for the `min(...)` in
    `_map_cursor_pos_to_wrapped_text`: the record is always as long as the drawn text. Retire the
    two together (changing the test is the owner's call).
- **Tell the player when a save may not survive a reload in the browser** (2026-12-13, from
  bugs/2026-12-13-browser-failed-file-open-is-silent.md). `browser/browser_storage.py` `flush()`
  now logs a write-back IndexedDB refuses (a warning on `game.browser`), but the player is not
  told: the save is in the page's memory and is lost on reload. Telling them needs a hook from the
  page's storage to the game (no such hook exists; the flushes run after the save returned), and a
  message where the game shows such things (Bitmappy's debug text). Owner's call on the design.
- **AI sprite generation failed with "Mixed static and animated format (invalid)"** (the owner's
  screenshot, 2026-11-28; set aside on the owner's word, not triaged). The retry reached attempt
  2/3 with the same error. The message is `src/glitchygames/ai/sprite_generator.py`'s line scan
  (a `pixels` line under `[sprite]` when the response also has `[[animation]]`), not a TOML
  parse, so it may be the model mixing formats (then the prompt and the retry text are at fault)
  or the scan misreading a valid response (a pixel row starting with `[` reads as a section).
  Needs the prompt and the model's response: Bitmappy's AI worker logs only to its terminal,
  and nothing on disk keeps the response.
- ~~**Quitting can hang for good when the AI worker is stopped with requests unread**~~ (found and
  fixed 2026-12-15; bugs/2026-12-15-bitmappy-quit-hangs-with-ai-requests-unread.md).
- **Force-killing the editor leaves its AI worker running** (found 2026-12-15;
  bugs/2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md). Likely fix: the worker
  watches its parent process. Not tried.

## AI (Lucid Circuit; plans/lucid-circuit.md)

- **A flow chart the AI follows for every query** (the owner, 2026-11-07): does it already have the pieces to answer,
  or must it infer them? For example, PaddleSlap tracks no longest rally and Mr. Muncher doesn't record which chaser
  caught you, yet both can be worked out by rewinding and replaying history. The chart decides, in order: is it in the
  cached opening (mechanics, controls)? Can a tool read it now (`get_scene`, `get_sprite`, `get_game_facts`)? Can it be
  computed from history (`history`, replaying to a frame) or found by experiment in a copy (`try_in_copy`)? Or is it
  impossible, a false premise, or something to refuse? When it infers, it says how (what it counted, over which
  frames). Draw it as a diagram for review, turn it into the system prompt's instructions, and add a behaviour test per
  branch (plans/lucid-circuit-5-load-harness.md, Part 2b).

- **A `/gist` mode in the AI console** (the owner, 2026-11-07): `/gist enable` and `/gist disable`. While
  enabled, the AI considers what each request most likely means and answers that. When it can't
  reasonably choose between readings, it says so instead of guessing: it explains the ambiguity,
  lists the readings, and asks which was meant. Show the mode in `/ai` and the AI debug panel, keep
  it per game like the history, and add behaviour tests (plans/lucid-circuit-5-load-harness.md,
  Part 2b) with deliberately ambiguous questions: one with a clear likeliest meaning, which should
  be answered, and one with no clear winner, which should be asked about.

- **Stop the AI at the start of a Pi CI job** (plans/lucid-circuit-linux.md 8.4, 2026-11-18): the pre-push
  measurement already stops the local AI models after taking its lock (`measure_script`), but no workflow runs
  the Pi jobs yet (`ansible/raspberry_pi_runner.yml`'s header). When one does, add the same guarded stop
  (`/opt/glitchygames/ai/bin/ai-service.sh stop || true` when the file is executable) at the start of that job,
  so its timings and its 1750 MiB test memory guard have the models' memory and cores.

- **AI tests that wait on a deadline instead of the work's event**
  (bugs/2026-12-11-ai-link-stop-reported-stopped-with-its-thread-alive.md, its sweep). Done
  2026-12-12 (`fix/ai-tests-wait-on-the-works-event`): `test_a_refusal_stops_the_link_for_good`
  waits for the link's thread to end (no sleep); `tests/test_ai_console.py`'s waits share one
  `wait_until` with a 60 s hang backstop failing as "hung"; the voice tests' thread waits
  (`tests/events/test_voice.py`, `tests/events/test_voice_miniaudio.py`,
  `src/apps/bitmappy/tests/test_bitmappy_voice.py`) are 60 s hang backstops. Still open, each a
  product change: `AiLink` signals no event per pong, so `test_a_round_trip_completes` still polls
  `round_trips` under the 60 s "hung" backstop (the owner, 2026-12-12: stays as it is, no product
  change). `VoiceEventManager.stop_listening`'s join is now `voice.STOP_JOIN_SECONDS` (2.0 s, named
  as `ai_link.STOP_JOIN_SECONDS`); the voice tests patch it to a 60 s backstop. Other real-thread
  waits against a deadline outside AI and voice: done 2026-12-12 on
  `fix/tests-wait-on-the-works-event` (stacked on the AI branch): the audio tests (`test_live.py`,
  `pending_callback.py`, `test_sound_cache.py`), the fatal-signal test, `test_compare_trace.py`,
  and the child, thread and hook tests of `tests/test_child_process_guard.py`,
  `test_per_test_limit.py`, `test_reproduce_process_stop_under_load.py`,
  `test_patch_pre_push_hook.py`, `test_mirror_measurements.py`, `test_memory_guard.py`,
  `test_measure_on_raspberry_pi.py`, `test_generate_complexity_graphs.py`,
  `test_import_failure_threads.py`, `test_import_load_probe.py`, `test_module_removals.py` now
  wait on the work's event (shared `tests/wait_for_work.py`), the deadline only a "hung" backstop.
  Done 2026-12-13 (`fix/process-tests-wait-on-the-works-event`, after the SIGINT branch merged):
  `tests/test_process.py`, `tests/replay/tools/test_command_crash_boundary.py`,
  `tests/test_reproduce_orphaned_test_processes.py` and `tests/test_driver_comparison.py` wait on
  the child's line, pid file or exit (`wait_until`, `wait_for_exit`), the 60 s deadline only a "hung" backstop. Left as
  they are (not waits on work): the audio probes (`channel_fade_probe.py`, `live_pan_probe.py`,
  `channel_fade_analysis.py`), the timer benchmarks, the stall-latency bounds in
  `test_compare_trace.py` (they bound how fast the product stops a child; replacing them needs an
  injectable clock in the product), the one-second hold in `test_per_test_limit.py`'s stand-in test
  and the 0.3 s "asleep" pause in `test_reproduce_process_stop_under_load.py` (no event shows a
  child inside its sleep).

- ~~**A game that quits during its link's launch still starts the AI service**~~ **Done**
  2026-12-12 (`fix/ai-link-launch-after-quit`; bugs/2026-12-12-ai-service-models-stay-loaded-when-no-session-opens.md):
  measured on the real service (models stayed loaded, 5.9 GB resident, 175 s with no session), and
  the service now stops models no session claims within `UNCLAIMED_MODELS_SECONDS` (120 s) of
  their being ready.

- ~~**A streamed AI request whose client leaves before the stream starts keeps its upstream
  open**~~ **Done** 2026-12-12 (`fix/ai-service-close-upstream-stream`, stacked on
  fix/ai-link-launch-after-quit; review R9): `ClaimedStreamingResponse` now owns the model's stream
  as well as the claim and closes it when its ASGI call ends, whether the client left before the
  response started, mid-stream or never (a client leaving mid-stream also left it to the garbage
  collector). Test: `test_every_upstream_stream_opened_is_closed`.

- **The AI service refuses a session while its stop script runs** (review of
  fix/ai-link-launch-after-quit, M1): a game connecting while `ai-service.sh stop` runs ends with
  the models and then the API stopped under it, and its link never runs `start` again (rule 3 of
  `ai_link.py`). Predates the 120 s window, which adds a second trigger. Close the session with a
  "stopping" code and let the link run `start` once more after it; this changes rule 3 (the owner).

- **Does the AI service's 5 s `/health` poll interact with `--sleep-idle-seconds`?** (review, I3):
  llama-server's `--help` says nothing. When the service can be measured again, record one sleep
  cycle: whether `/health` counts as activity (a connected but idle game would then never let a
  model sleep), and what it returns while a model sleeps (a 503 would read as "gone" to the
  watcher, which cancels a pending wait; the next poll arms it again).

- **Ctrl-C is slow to end a browser measurement whose Chrome never starts listening** (found
  2026-12-16): `scripts/measure_browser_frames.py` reads Chrome's standard error in a thread, and
  `asyncio.run` waits for that thread before the `finally` that stops Chrome runs. `--timeout` waits
  the same way. Stop Chrome first, which ends the read.

- **Keep the game, the mirror and the AI apart on macOS too** (the owner, 2026-11-18), as
  plans/lucid-circuit-linux.md 6.2 does on Linux (game on the fastest core, mirror on the next, the
  AI on the rest). macOS has no hard CPU affinity: `thread_policy_set` with
  `THREAD_AFFINITY_POLICY` is only a hint and does nothing on Apple Silicon. The levers it has are
  quality-of-service classes: launchd's `ProcessType` (`Interactive`, `Standard`, `Adaptive`,
  `Background`) in each agent's plist, `taskpolicy -c utility|background` or `setpriority` with
  `PRIO_DARWIN_BG` for a process, and per-thread QoS (`pthread_set_qos_class_self_np`). On Apple
  Silicon a background-class thread runs only on the efficiency cores, and the user-interactive
  class prefers the performance cores, so: the game's threads user-interactive, the mirror
  utility, the model agents utility or background. Measure first: on a Mac, llama.cpp computes on
  the GPU (Metal) and uses little CPU, so the game may not suffer at all; compare its frame times
  with the models busy against `--no-lucid-circuit` before changing anything, and check that a
  background-class llama-server doesn't slow the GPU work it feeds. Same rule as Linux: one record
  of the placement (`setup.sh`), the engine applying the game's part itself, only for a live run with AI.

- **x86_64 Linux support for the AI service** (plans/lucid-circuit-linux.md 9.2, 2026-11-19): designed for, not
  supported until an x86_64 host is in the inventory (`linux` group, with its `host_memory_gb`) and has had the
  Ansible run, the `.deb`'s package tests and an 8.3-style validation (speed, answers, memory, the variant loaded,
  the game's frame times); its own measured reserved-memory figures if they differ from ARM's; and a check of
  Bonsai's known AVX-512 crash on load (Prism's `KNOWN_ISSUES.md`, `PQ2_0` files) against the `skylakex` and later
  variants.
- **Driver difference on main: the power-on idle-time sound test** (found 2026-11-19 by the Linux
  port's gate, reproduced on origin/main decdd379): `tests/audio/test_audio_engine_integration.py::
  test_the_declared_sounds_compile_in_the_power_ons_idle_time` differs between the dummy and the
  native (cocoa) driver at present 12 (4 of 76,800 pixels; the frame index and the two runs'
  frame counts vary with load, because the idle-time compile follows wall-clock time), passing on
  both. Either a real rendering difference in the CRT power-on
  frames or a test whose frames legitimately vary and lacks `@pytest.mark.frames_vary`: triage on a
  quiet machine (the pixels in test-results/driver-comparison/pytest/differences/).
- **GPU backends for the AI service** (plans/lucid-circuit-linux.md 9.2 step 5, 2026-11-19): Vulkan on capable
  Linux GPUs, then CUDA (and ROCm), as runtime-loaded llama.cpp backends that load only when their device works, so
  the CPU path stays as is. Needs its own design: which backends, how the picker counts GPU memory, and how the game
  and the AI share the GPU.

- **Deferred: choosing 2B's context by free memory** (the owner, 2026-11-07: "we're just going to
  stick with the 2B model for the foreseeable future"). Every run already uses 2B
  (`ai_service_default_bonsai_size`, plans/lucid-circuit.md section 5), at its full context, or
  nothing when that doesn't fit. Agreed earlier and deferred: step down instead, full context, then
  32K, then 8K, then none, with Qwen starting with the game as it does today.

- **`glitchygames-client` minors** (#216's final review, deferred; plans/2026-11-16-console-sprite-generation.md,
  "Part 1: execution record"):
  - The test guard against HTTP patches `httpx2.Client`, so a call through `httpx2.post` gets past it:
    patch the transport or the socket instead.
  - `RendererService` is built even for the TOML-only default, which logs one "Pygame initialized" line.
  - `sprite_requests.ALLOWED_OUTPUT_ROOT = Path.cwd()` runs at import, so a deleted current folder
    kills the client at import: compute it when first needed.
  - `tests/api/test_sprite_requests.py` installs the AI stand-in through `generation_service._client`,
    not `create_chat_client`.
  - `output_format == ['png']` misses `-f png -f png` (older than the branch): compare as a set.
- **Keep or remove `glitchygames-server`** (the owner's call, still open): nothing uses it since #216,
  and it keeps `fastapi` and `uvicorn` in the engine's core dependencies.

## Arcade (sub-plan 2 follow-ups, 2026-11-11; plans/2026-11-11-arcade-2-demos.md)

- **Longer attract scripts for Clockwork Keep and Brave Adventurer.** Their demos (`climb`, 330
  frames; `classic` and `papyrus`, 400 each) reuse their golden scripts' frames and stop where
  each script's first placement comes (a session may not run a placement's frame), so they are
  short loops (Ruling 3). Write demo-only scripts in `scripts/demo_inputs.py` (as Mr. Muncher's
  chase has) and re-record with `scripts/record_bundled_demos.py`.
- **The game demos keep the golden scripts' pause** (the owner's question). Mr. Muncher's chase
  pauses at frames 31-34 and Brave Adventurer's two at frames 80-93, so a looping tile briefly
  shows the pause screen. Keep the pause, or trim or replace those scripts' pauses for the demos.
- **The Sound Board's tile and demo** (the owner's question). It is not one of the mockup's ten
  tiles, so it got no demo (Ruling 2). If it becomes a tile, its demo is one more recipe in
  `DEMO_RECIPES`; note a replay compares sprites and events, so what it plays must be shown by
  sprites or posted as events to be checked.
- **The text-input demo's replay doesn't compare the typed text** (Ruling R10). Its submit
  handler only logs the text and the `InputBox` rect never changes, so `typing.jsonl.gz` would
  replay clean if typing broke. Post an internal GAMEEVENT on submit
  (`glitchygames.recording.post_event`, as Drawing Fire does per death) or draw the typed text as
  sprites, then re-record the demo (`src/demos/text-input-demo/src/text_input_demo/__init__.py`
  `on_input_box_submit_event`).
- **Bitmappy starts its AI worker process on every run** (Ruling R11). With no AI service
  installed, `ai_worker.py` logs "AI features disabled" at ERROR with a traceback
  (`log.exception`), though that is a normal case. In the one-process Arcade, Bitmappy's tile
  would start a worker on every loop. Start no worker, and log no error (INFO at most), when the
  service is absent, in a replay or in a demo (`src/apps/bitmappy/src/bitmappy/ai_worker.py`).
  Measured by Arcade sub-plan 5's benchmark (2026-11-20): each Bitmappy tile build starts the
  worker and then joins it at once, because `main()`'s `finally` (`shut_down_running_ai_workers`,
  `src/apps/bitmappy/src/bitmappy/editor.py`) runs as soon as an inner game's `engine.start()`
  returns from its build: about 275 ms of a 355-450 ms build is that join, and the join can wait
  up to `AI_WORKER_JOIN_TIMEOUT_SECONDS` (2 s) plus 1 s after terminating (a likely reading of
  the 3.1 s build first seen). The worker also prints the traceback to the host's terminal.
- ~~**Convert the joystick demo (and the dt demo) to sprites**~~ (the owner, 2026-11-11). **Done**
  in sub-plan 2's Task 4 (`40576db5`, `8c5dcf61`), which removed the entry from Games: both draw
  with sprites (the joystick demo's gauges, a column rebuilt when a pad's mapping changes), so
  their `timing` and `pad` demos compare what they show.
- **Fold both demos' `TextLine` into the engine's `TextSprite`.** The dt and joystick demos each
  carry a near-identical `TextLine(TextSprite)` subclass because `TextSprite.update_text`
  ignores `self.font` (the bugs table). Fix that, then delete both copies; text showing a
  measured value (the dt demo's FPS line, Ruling R14) keeps a fixed size.
- **Say why each demo's frame count was chosen in `scripts/record_bundled_demos.py`** (final
  review, minor 2). Only the rally's is explained there (Mr. Muncher's in
  `scripts/demo_inputs.py`); Clockwork Keep's 330, Brave Adventurer's 400 and Drawing Fire's 1600
  are explained only in the plan (Ruling 3) and the entry above.
- **The text-input script copies the demo's starting text** (final review, minor 3).
  `scripts/demo_inputs.py` `TEXT_INPUT_DEMO_ORIGINAL_TEXT_LENGTH = len('Test')`, and
  `test_the_text_input_script_types_and_submits` builds its own `InputBox(text='Test')`, so a
  change to the demo's starting text is not caught. Read it from the demo (by AST, as
  `keys_read_by` does, or a shared constant).
- **`record_scripted_session` swaps the supervisor's `PostedPolledInput`** (final review, minor
  4). The supervisor builds one, then the recorder replaces it with one that knows the stand-ins'
  descriptors (`scripted_sessions.py`). Pass `descriptors` to `ScriptedInputSupervisor.__init__`
  and drop the swap and its comment.
- **Plan checkboxes.** `plans/2026-11-11-arcade-2-demos.md` says DONE, but the steps of Tasks 2-8
  are still `- [ ]` (only Task 1's are ticked).
- **Small clean-ups left from sub-plan 2's task reviews** (kept from the progress ledger, Ruling
  R16; each harmless today):
  - `tests/test_record_bundled_demos.py` `held_at_end` sees only `InputScript.key_events`, so it
    is near-vacuous for per-frame input; the recordings' own guard
    (`tests/replay/test_bundled_demos.py` `test_no_bundled_demo_ends_with_input_held`, Rulings R6
    and R12) superseded it. Delete it or make it read per-frame input.
  - `scripts/record_bundled_demos.py` sets `SDL_VIDEODRIVER`/`SDL_AUDIODRIVER` with
    `os.environ.setdefault` at import time (so importing it from a test sets them too).
  - `scripts/record_bundled_demos.py` `main` prints the recipe's frame count, not the recording's
    frame count.
  - `scripts/demo_inputs.py` `ReleaseHeldKeyOnFinalFrame` assumes "call n is frame n" and writes
    `steering.held_key` directly; only the end-to-end held-input guard checks it.
  - `scripts/demo_inputs.py` `bitmappy_demo_script`: the unused `_channel` unpacking in the two
    colour-pick loops, the stroke-to-canvas-points comprehension written twice, and
    `BITMAPPY_DEMO_FRAMES_BETWEEN_PICKS` doing double duty (the pause after each click and the
    pause after the face's strokes).
  - `scripts/demo_inputs.py` `typed_key_events` sets Shift in `mod` without a Shift press.
  - `tests/test_record_bundled_demos.py` `scripted_events_in_frame_order` reads
    `InputScript.key_events` internals; the hat test asserts only the four cardinals; the dt test
    pins only the Space press, not the crossing or the record line.
  - The held-input guard (R12) reads `JOYAXISMOTION` and `JOYHATMOTION` but not `JOYBALLMOTION`
    (no shipped demo has a ball), and only external events (the supervisor's posts are
    external, so every scripted input is read).
  - A new demo must be `git add`ed before the every-recording-checked test sees it.
  - Every text line of the dt and joystick demos is rendered again each frame.
  - `nox -s test` reported 30 skips to `uv run pytest`'s 8 at Task 8: confirm the extra 22 are
    optional-dependency skips (the voice tests) that main has too.

## Arcade (sub-plan 3 follow-ups, 2026-11-12; plans/2026-11-12-arcade-3-inner-game.md)

The two bugs it found are in the bugs table: Bitmappy's tile diverges at frame 0 (fixed
2026-11-20), and a tile changes the outer game's key repeat (the plan's Review Focus 4).

- **A cursor show/hide event, so games stop calling `pygame.mouse.set_visible` (the owner,
  2026-11-20).** Bitmappy hides the cursor when the mouse enters its canvas and shows it again on
  leaving (`src/apps/bitmappy/src/bitmappy/animated_canvas.py`, `on_mouse_motion_event`).
  SDL's cursor visibility is one per process, so a Bitmappy tile can hide the Arcade's own
  cursor whenever its recorded mouse crosses the canvas. The owner's idea: an engine event a
  game posts to show or hide the cursor, handled by the engine, which applies it to SDL only in
  the context that owns the window. A tile's events stay in its private queue
  (`recording.private_event_queue`), so the Arcade never applies them, the same way a tile sets
  no caption and changes none of SDL's blocked event types. A recorded event also replays.
  Bitmappy then posts the event instead of calling pygame (the owner allows this change to
  Bitmappy, as for its screen). Build it with the key-repeat event below (one mechanism).
  **Planned: plans/2026-11-20-window-owner-events.md** (one event type, a context slot, replay
  compatibility for old recordings, the guard widening). Tests:
  a tile that hides its cursor leaves the outer cursor as it was; a game in the default context
  still hides and shows it; the event is recorded and replayed; and the workspace guard
  (`tests/test_workspace_config.py`) widens to `pygame.mouse.set_visible` once Bitmappy no
  longer calls it.
- **A key-repeat event, the same way (the owner, 2026-11-20).** SDL's key repeat is one per
  process: the text-input demo's `setup()` calls `pygame.key.set_repeat(350)`
  (`src/demos/text-input-demo/src/text_input_demo/__init__.py:69`) and the engine's own
  `InputBox` calls `pygame.key.set_repeat(200)` on every key release while it is active
  (`src/glitchygames/ui/inputs.py:195`), so a tile running either leaves the Arcade with
  repeated KEYDOWNs for its held keys (the key-repeat row in the bugs table, held by a strict
  xfail in `tests/test_every_recording_replays_inside_an_inner_game.py`). A game posts a
  key-repeat event (delay, interval); the engine keeps the context's own repeat and applies it to
  SDL only in the context that owns the window. The engine's `InputBox` goes through the same
  engine path rather than calling SDL (engine code needs no event: it can set the context's
  repeat directly), and the demo posts the event (a change to the demo, as for Bitmappy's).
  Planned with the cursor event: plans/2026-11-20-window-owner-events.md. Worth deciding with it: the text widgets' text input start and stop
  (`src/glitchygames/ui/text_widgets.py`), the same class. Tests: the text-input demo's tile
  leaves the outer repeat at `(0, 0)` and its strict xfail is removed; a game in the default
  context still gets its repeat; the event is recorded and replayed; and the workspace guard
  widens to `pygame.key.set_repeat`.
- **A game's own window-setting defaults, and its last active settings, for when it is wrapped
  (the owner, 2026-11-20).** First step, in plans/2026-11-20-window-owner-events.md: a launched
  game starts from SDL's values from before any game wrote them, so a game behaves the same
  launched from the Arcade as alone (example: the Arcade hides the cursor for its own; Paddle
  Slap, launched from it and never naming the cursor, starts with the normal cursor). Next:
  1. A game declares a set of default window settings (cursor shown or hidden, cursor shape, key
     repeat, text input), applied when it starts or becomes the window's owner, instead of SDL's
     defaults.
  2. The engine records each game's latest active settings (what it last applied), so when the
     game is wrapped again (launched from the Arcade, or its tile becoming live) the host swaps
     to that game's own settings, its defaults overlaid by what it last had, rather than SDL's.
  Decide with it where the latest settings live (the game's saves, or the host's state) and how
  a replay serves them (recorded at start, like the save snapshot), so a replay matches.

- **The hosted start skips `_begin_start` (and `_begin_run`).** An inner game's `start()`
  builds the game and returns (`render_target.hosted_start_requested()`), so the startup options
  block is never logged for it, and `--profile` (`_begin_start`) and `--list-input-devices`
  (`_begin_run`) are refused by `InnerGame` (`REFUSED_FLAGS`) rather than silently ignored. Log the options block for an
  inner game (at INFO, under its context's name) if a tile's options are ever needed in a bug
  report; profiling one tile would be a host's job (sub-plan 6).
- **The proof's runtime.** `tests/test_every_recording_replays_inside_an_inner_game.py` runs
  sixteen pairs (two child replays and, since Arcade sub-plan 4, six inner replays each: the
  pair silent, the pair with one tile switched heard and back, and each alone) and sixteen
  key-repeat replays: about 32-40 s of wall time under `-n 8` on an Apple M4 Max (about 180-200
  s of CPU, 2026-11-13), the longest case 24.5 s (Drawing Fire beside Mr. Muncher). Watch it as
  recordings are added.
- **`--replay-digest` is allowed in an inner game on purpose** (a ruling during Task 3,
  (from the sub-plan's run ledgers, archived outside the repository on 2026-11-14)): the proof test gives each `InnerGame` its own digest path. Nothing stops a host giving
  two tiles the same path, and then both write one file. Refuse it, or give each tile its own
  path, if a host ever passes it through.
- **A watched inner replay would drop real key presses.** An inner context's replay never sets
  `_has_blocked_real_input`, so every drain is treated as the first and real keys are dropped as
  stale. It does not matter today: `InnerGame` replays only headless. Fix it before a watched
  inner replay is ever allowed.
- **`InnerGameOutcome.diverged` follows `ReplayReport.is_failure`, so two cases read as not
  diverged**: a replay given another `--random-seed` (the reseeded summary), and a truncated
  recording that matched up to its cut-off (alone it exits UNUSABLE_INPUT, but `diverged` is
  False). Say so in `inner_game.py`'s docstring, or make `diverged` cover them.
- Minor, from the same ledgers: refusal by prefix can over-refuse (a game's own flag that is a
  strict prefix of a refused one, such as `--rec`, would be refused; no engine flag is one), and
  an empty run is not handled specially (`step()` checks `should_run_frames()` only after each
  frame, so a game already stopped after its build still runs one `run_frame_step`; replays
  refuse empty recordings first).

## Arcade (sub-plan 4 follow-ups, 2026-11-13; plans/2026-11-13-arcade-4-sound.md)

- **The leaked-live-voice check sees only the test's own context** (found 2026-11-24 with
  bugs/2026-11-24-pygame-mixer-frees-a-queued-sound-twice.md). `tests/harness.py` reads the
  current engine context's live-stream registry (`audio/live.py`, `LIVE_STREAMS_SLOT`), so a
  stream an inner game's context leaves holding chunks is named only by the unheld-queue check
  (the dangerous case, still caught) or by its finalizer's report, not by its own "never released"
  line. The cheapest fix is test-only: an autouse harness fixture keeping a weak set of every
  `EngineContext` made during the test and checking each one's registry; no engine surface. Do it
  if inner-context leaks show up in practice.
- **The owner's listening check: clicks when the heard game changes.** Switching a heard tile
  silent stops its plain `Sound.play()` sounds and mutes its live chunks at once
  (`voices.stop_plain_plays_and_mute_the_live_pool`), and a finished tile's live pool is
  stopped (`release_inner_context_channels`); a heard set still sounding when it is taken again
  (heard games switched faster than the 50 ms fade) is stopped too (`take_heard_set`). Each is a
  hard cut, which may click; only the voice table's voices fade (50 ms, stepped per mixer chunk,
  as the impl spec's risks R4 and R5 say). A `Channel.fadeout(50)` for plain plays is possible
  (only a channel the game itself already fades ignores it, its own fade then running on), but
  it would keep the channel busy for about 50 ms after the switch, so the proof's invariant (no
  unreserved channel plays while no tile is heard, `assert_no_tile_is_heard`) and a quick switch
  back would both have to allow a channel still fading out, and SDL_mixer steps that fade once
  per 11.6 ms chunk, so it is a few plateaus, not a ramp. Live chunks would need their fade
  rendered in. Listen while switching quickly; the fallback is the owner's decision.
- **`Scene.INNER_GAMES` declares only the default sizes** (two heard sets of 32 library
  channels, 4 live channels per inner game). A host needing more (a tile recorded with
  `--sound-channels` above 32 replays silent and refuses to be heard; one with
  `--live-voice-pool` above 4 fails) calls `reserve_inner_game_channels(games=...,
  heard_set_channels=..., live_channels_per_game=...)` after `GameEngine(...)` and before
  `start()`. A class attribute for the sizes (or a model) would let a scene say it too.
- **A host-context `FrameSilencer` would cut every inner game's sound.** In the default
  context (not inner) `FrameSilencer.silence_frame` (`src/glitchygames/replay/silence.py`)
  still calls `pygame.mixer.stop()`, which would stop the heard set, every tile's live pool and
  the tiles' plain plays, not only the host's own sounds. Unreached today: the Arcade host
  never rebuilds frames or plays an instant replay. Before a host does, give the default
  context's silencer the inner one's rule (stop only its own channels: the outer partition's
  live and library channels and the plain plays it started).
- **The host must finish every inner game it drops** (`InnerGame.finish()`; rule 6 of
  `src/glitchygames/inner_game.py`). Nothing gives a dropped game's live pool back (no
  `__del__`), so an Arcade looping tiles that drops them unfinished exhausts its declaration;
  the next build then fails naming the contexts still holding pools. A host-side registry (or a
  weak-reference finaliser that only logs) could catch the mistake earlier.
- **`pygame.mixer.music` is still one per process** (row S4 of
  `plans/2026-10-25-engine-context.md`): a silent inner game's music would be heard, and its
  `pause`/`unpause` reach the host's. No game uses music today; `FrameSilencer` in an inner
  context already leaves it alone. Route music through the audio route when a game first
  plays it.
- **A heard tile's live voices are heard from their next chunk.** Going audible starts nothing
  already under way (decision 3); a live voice queues its next chunk by real time (every 100 ms),
  so a tile switched heard is silent for up to 200 ms of its projector. Re-render the queued
  chunk at the switch if that gap is ever heard.
- Minor, (from the sub-plan's run ledgers, archived outside the repository on 2026-11-14):
  - `_partition_with_the_current_engine` (`audio/voices.py`) trusts the current context's engine:
    a stale engine, constructed but never started, would lend its options. Engines clear the slot
    at shutdown and the suite shows no leak, but a host must not leave a dead engine current.
  - After `release_channels()` without a mixer restart, a re-declaration's `legacy_count` is the
    mixer's whole remainder above the partition, so the mixer can grow by much more than needed
    (only a process reusing a grown mixer, as tests do).
  - Nested inner games: an audible inner game stepping its own audible inner game would count
    the grandchild's plays as both games' (`plain_plays_followed`). Nothing does this today.
  - A review minor about real-time margins in the tests (M5) was parked without detail beyond
    its name; the archived ledger holds the review.

## Arcade (sub-plan 5 follow-ups, 2026-11-20; plans/2026-11-20-arcade-5-playback-core.md)

- **The replay viewer's inner game in its own context** (engine context sub-plan 8): moved by the
  owner to a later Arcade sub-plan, not done. Its design questions (where the outer viewer game
  lives, the dropped real key presses above, where the viewer's controls and frame sink live,
  and what an in-process step back replaces) are in that plan, "The viewer's own context".
- **A loop's build runs past decision 7's 9 to 40 ms for four of the eleven bundled demos**
  (measured warm 2026-11-20, docs/architecture/engine_context.md, Performance): Bitmappy 355 to
  450 ms (its AI worker, above, and about 147 ms of `load_ai_training_data` rendering 71 sprite
  files as text for a log line at any log level), Zombies Ain't My Neighbors 100 to 176 ms warm
  (about 160 ms of it reading and decoding its 1,538-frame recording again) and 860 ms cold, and
  Brave Adventurer's two demos 33 to 71 ms. A cold first build is longer (Mr. Muncher: 24 ms
  warm, 207 ms cold).
  The build is one indivisible call charged to the budget (decision 7), so a looping Bitmappy
  tile holds the whole Arcade for about 22 frames (the benchmark's worst round, 376 ms). Options
  for sub-plan 6: keep the decoded recording across a player's loops (an engine change: the
  recording is read whole by every `InnerGame.replay`), build the next game ahead of time
  (a second context for a moment, which the channel declaration must allow), and Bitmappy's own
  fixes (no worker in a replay; no ASCII rendering unless its log level is on).
- **Not measured:** a Raspberry Pi (the budget will bind; slow motion is the answer, but nine or
  ten tiles at 60 Hz there are not promised) and a restart's build in the browser (Pyodide).
- **The proof's demo-player runs use a fake budget clock** (`FrameCostClock`), so their frames
  per tick are the same on every machine; what a real clock does to the frames' timing (not
  their content) is the benchmark's and `tests/test_demo_player.py`'s. A recorded Arcade session
  replays its inputs, not its tiles' progress (the owner's decision 5): if sub-plan 6 ever wants
  its golden replay to compare tile pixels, option B of that plan's audit (the frames each tile
  ran per tick recorded as an internal event) is what it needs.
- **Playback scopes do not serve a recording's gameplay options** (found 2026-12-19, feature
  flags Task 2, `plans/2026-12-19-feature-flags.md`). Since that task a demo serves its
  recording's gameplay feature flags, but not its other recorded gameplay options: the scope
  rebuilds its scene with the live run's options (`SceneManager._enter_playback` passes
  `self.engine_options` to `rebuild_scene`), so a demo recorded with `--firefly-flight` plays in a
  live run without it with still fireflies, and diverges. A `--replay-trace` replay applies them
  (`apply_recorded_options`). To do: give the scope the recording's options (less
  `REPLAY_LOCAL_OPTIONS`) for its scene, the way the flags are served, restored as it ends.
- **The ten-tile set leaves one bundled demo out.** There are eleven bundled demos (Brave
  Adventurer has two, and Zombies Ain't My Neighbors' `neighborhood_four_kids` is one); the
  benchmark leaves out the text-input demo (its key repeat). Sub-plan 6 decides the real ten.
  (2026-11-20: the gameplay replay page now lists all eleven, instead of "ten in all".)

## Games

- **Game code that belongs in the engine (the owner's overnight audit, 2026-11-20).** A platformer kit
  shared by Brave Adventurer and Clockwork Keep, the high-score table (four copies), shadowed HUD
  text, an idle-to-demo loop, and the font helpers in Mr. Muncher and Zombies. Planned, ordered by
  golden risk: plans/2026-11-20-game-code-into-the-engine.md (approved 2026-11-20; HUD labels
  become sprites with one checked re-record between Arcade sub-plans 5 and 6).
- **Player names on high scores** (the owner, 2026-11-20). No game records who set a score today:
  each entry is the score and, for Clockwork and Mr. Muncher, the floor or level. Arcade games
  ask for three initials; ours could take the name from the player roster
  (plans/2026-10-28-player-roster-design.md) when the player is known, and offer an initials
  entry when not. Decide with the roster and per-player tables. An optional `name` on the
  high-score entry models keeps today's save files loading.

- **Convert Drawing Fire to sprites** (the owner, 2026-11-07). It draws its soldiers, sandbags and bullets straight
  onto the screen, so it has no sprites: the AI's sprite tools see nothing, the stable ids name nothing, and replays
  compare nothing of it, which is why it posts a GAMEEVENT per death and seat change to give its replay something to
  compare. As sprites (one per soldier, sandbag and bullet; its soldiers are already drawn from `sprites/soldier.toml`
  with palette swaps), it gets ids, sprite comparison, hitboxes in the debug overlay, and the AI's tools for free.
  Its golden replay will change, so re-recording it is a reviewed step, and the GAMEEVENTs can stay or go once the
  sprites carry what they did. Check the per-frame cost against the run ledger, since it draws many soldiers.
- **Drawing Fire on college-ruled paper, then its scenery** (the owner, 2026-11-20, from an Arcade
  mockup; take only these, and not verbatim). Today the battle is drawn on a plain page.
  1. **The paper:** a college-ruled sheet behind everything: an off-white page, evenly spaced
     faint horizontal rules, and the red margin line near the left edge. Drawn once into the
     background (a cached surface, never per frame), opaque (CLAUDE.md, Opaque frames), and sized
     from the screen so the rule spacing scales with the window.
  2. **The ground:** a clean, single ink line for the hill contour (not the wobbled pencil stroke
     the ground uses today, `drawing.py` `draw_terrain`), with the dirt below it filled a slightly
     off colour from the paper (a warm beige), so the ground reads as solid against the page.
     Soldiers, sandbags and bullets keep their pencil look.
  3. **Then the scenery:** more than one hill shape, details on the ground and in the sky, in
     the same notebook style; designed with the owner when it starts.
  Replays: Drawing Fire draws to the screen, not sprites, so its golden compares its posted
  events, not pixels; the look can change without re-recording, but `compare-drivers` and
  `--audit` digests see the new pixels (check both). The terrain's shape (`Terrain.ground_y`,
  what soldiers stand on and the line of sight) must not change in steps 1-2: only how it is
  drawn. Pairs well with converting it to sprites (above), but neither waits on the other.

## Performance and pacing

- **Performance data in S3, sub-plan 2b (tool placement): in progress on its own branch, draft PR
  to come** (the owner deferred it on 2026-12-15 and resumed it on 2026-12-27, merging main into
  the branch first). Branch `feature/performance-data-in-s3-2b-tool-placement` (tip `02deddae6`
  before that merge, 18 commits from 2026-12-13, 25 files, +1629/-559): it removes the
  git-history placement code (`landed_row_files`, `landed_rows`) and adds `LandedHistoryError` for
  a shallow clone or a missing landed ref, with plan alignments for sub-plans 2, 4 and 5. Not on
  origin until its draft PR; the merge of main into it conflicts in 9 files. Still waiting with
  it: #382's infra deploy and the S3 sync exit code. Master plan:
  `plans/2026-12-12-performance-data-in-s3.md`.
- **Performance data in S3, sub-plan 4 (the migration script): built, not pushed, waiting for the
  owner's run** (2026-12-27, branch `feature/performance-data-in-s3-4-migration`;
  `plans/2026-12-12-performance-data-in-s3-4-migration.md`). Waiting items:
  - The owner's run (Task 5), after the stack is deployed: it needs the `--worktree` list.
  - Three placement rules where the plan and today's page differ (a row file that did not land
    but is published takes the published commit; a row only on gh-pages takes its published
    commit even when that is not on main, 7 of 23; a history row off main or with no commit, 12
    rows, goes unplaced where today's page shows it): decide before the run, because the manifest
    is written once.
  - The script and its tests use `landed_row_files`, `landed_rows` and `merged_ledger`'s git
    path, which sub-plan 2b retires: run the migration (and keep the tests' pre-cutover
    commit) before 2b lands.
- **The performance store's waiting items** (sub-plan 3's final review, 2026-12-13;
  `plans/2026-12-12-performance-data-in-s3-3-store.md`):
  - `measure-on-raspberry-pi` sends each Pi's `history-*` rows again on every run. The store
    answers "already there", so the cost is bandwidth only; sending only the code tree's rows
    would remove it.
  - Check the account (`performance_store.check_account`) at the start of `measure-staged` and
    `measure-on-raspberry-pi`, not only at upload, so a logged-out owner learns it before a long
    measurement, not after it. The rows are safe either way (they wait in the outbox).
  - The outbox is per checkout (`.cache/performance-outbox`), so `git worktree remove` deletes a
    worktree's leftovers (docs/quality/performance.md says to upload first). Anchoring it at the
    git common directory would share one outbox between worktrees.

- **Sprites that still redraw every frame** (2026-11-21, after `fix/static-sprites-full-screen-update`
  stopped every scene marking every sprite dirty each frame; the rule is in
  docs/architecture/playback/how-a-frame-runs.md, "What is drawn again"). Dirty sprites at draw,
  per frame, before and after, from every golden and demo: Bitmappy 35 to 14, Clockwork Keep 19 to
  7, the joystick demo 42 to 26, Zombies' neighborhood 59 to 42 (all from the engine fix). What is
  left is each game's own marks:
  - Mr. Muncher: 255 of 255 (its sprockets, pictures and side panels; dev session 53's stacked
    `perf/mr-muncher-dirty-sprites`).
  - Brave Adventurer: 92 to 91 (classic) and 83 (papyrus): its own sprites are `dirty = 2` or
    re-marked every frame, the same shape as Mr. Muncher's. Not triaged.
  - Zombies Ain't My Neighbors' title: its five `TextPicture`s are `dirty = 2` (about 66,600
    pixels alpha-blended a frame, 0.35-0.4 ms in Chrome); `dirty = 1` with a mark in
    `show_image`, after the font helpers move into the engine
    (plans/2026-11-20-game-code-into-the-engine.md, sub-plan 1).
  - The wall-clock win was not measured: the load average was about 70 on 2026-11-21 and draw
    times swung by 30%. Measure on a quiet machine or from the replay ledger.
  - The full-repaint sweep excludes Brave Adventurer's and Clockwork Keep's HUD strip (score text
    blitted straight onto the screen, moved into sprites by the game-code plan) and all of Drawing
    Fire (its conversion to sprites, in this file); drop each exclusion when its work lands.

- **Give the replay-ledger rows a home outside git** (the owner, 2026-11-22: "We're pushing too
  many large-ish files up, and I really don't want to use lfs - we'll push them to s3 or
  something"). By then `quality/replay-ledger/` held 7,368 row files (17.6 MB, about 2.4 KB each)
  and grew by about 19 per commit plus each Pi push's, so the `replay-metrics` pre-commit and
  `raspberry-pi-replay-metrics` pre-push hooks were removed; `nox -s measure-staged` and
  `measure-on-raspberry-pi` still measure by hand and, since sub-plan 3, upload their rows to the
  store (the Pis measure with `--no-upload`; the rows come back through this machine's outbox).
  - Design first (brainstorm): an S3 bucket beside the site's (infra/, CDK), uploaded by whom
    (a session by hand, the Pis, or a CircleCI job; CI never measures, its machines vary),
    keyed by code tree and machine as the row files are now; the docs build
    (`scripts/generate_performance_graphs.py`, `scripts/mkdocs_hooks.py`) reading the bucket
    instead of the directory, and how a landed row is still told from an unlanded one (today:
    the commit that added the row's file).
  - Then: move the 7,368 rows (or leave them as frozen history), point the measuring scripts at
    the new home instead of staging, and rewrite their docstrings, which still speak of "the
    hook".
- **Re-measure the requirements page** (the owner, 2026-11-09). `docs/requirements.md` gives each
  measured machine's verdict per game from runs of November 5 to 9, 2026 (Raspberry Pi 4,
  Raspberry Pi 5, Apple M4 Max). The owner expects the numbers to improve once the in-flight work
  lands: the Arcade's engine-context sub-plans, Lucid Circuit Stage 4b and the Raspberry Pi
  speedups below. Then re-measure every machine, regenerate `docs/data/requirements.json` from the
  replay ledger (the page's tables and verdicts are drawn from it), and update the page's prose
  and dates. The page also has a claude.ai doc copy, "GlitchyGames Requirements"; update it or
  retire it then.
- **Test the docs explorers in a browser** (2026-11-09). The requirements, Replay Performance and
  Code Complexity pages draw their pickers and charts in JavaScript (`docs/js/requirements.js`,
  `performance.js`, `complexity.js`); the suite tests the data files the generators write, but the
  pages themselves were only checked by hand in headless Chrome. A small browser test (a built
  site, each page loaded, each picker clicked, no console error) would keep them working. The
  frame x commit heatmaps stay on each recording's own page; they could join the performance
  explorer as a chart of their own.
- **Automated browser testing: Playwright for desktop, Appium for phones and iPads** (the owner,
  2026-11-20). Today the play pages and docs explorers are checked by hand or by scratch
  Playwright scripts. Recommended split:
  - **Playwright** (Python), as a nox session and in CI: desktop Chromium, Firefox and WebKit,
    plus mobile emulation (screen sizes, touch events, device profiles). Covers each game's play
    page booting to its title with no Python or console error, the touch controls
    (`browser/touch_controls.js`), Load and Save (including Save working like Load,
    Bitmappy above), the IndexedDB sound cache across a reload, and this item's docs explorers.
  - **Appium** for real devices: Safari on iPhone and iPad (XCUITest; the iOS simulator in CI
    where it runs, real devices by hand or on a schedule) and Chrome on Android (UiAutomator2).
    It covers what emulation cannot: the on-screen keyboard raised by text input
    (`plans/2026-11-20-window-owner-events.md`, question 8), the iOS share sheet's Save to Files,
    iOS audio unlock on the first tap, and the touch layout on real screens.
  - **Selenium**: not planned. It would add only real desktop Safari (`safaridriver`), which
    Playwright's WebKit approximates; add it if a bug shows in desktop Safari that WebKit misses
    (Appium speaks the same WebDriver protocol, so it is a small step then).
- **A per-game AI sweep of performance bottlenecks** (the owner, 2026-11-07). For each game, have the AI
  read what our benchmarks record (the run ledger in `quality/replay-ledger/`, each recording's
  `processing_seconds` and `FrameProfile`, the slowest frames and scenes in each `RunSummary`, and
  `nox -s performance-test`), find where that game spends its frame time, and suggest fixes, each
  with the evidence behind it. Suggestions are a report for the owner to choose from, not changes
  made by the sweep. It can use Stage 4b's churn measurements (garbage collector pauses,
  allocations by type) once they exist (plans/lucid-circuit-4b-mirror.md, step 1).
- **Raspberry Pi hardware runners** (the user, 2026-11-02; do this on its own branch, separate from
  the sound engine work). Self-hosted CI runners on the user's Raspberry Pis, so the replay ledger
  and the sound benchmarks (`docs/specs/2026-11-02-sound-engine-implementation-spec.md` §11) are
  measured on real hardware, each board its own line on the performance pages. The user has two
  boards of each tier:

  | Tier | Board | Storage | Cooling | Clocks |
  | --- | --- | --- | --- | --- |
  | Worst case (sets the gates) | Raspberry Pi 4 (RAM TBD; 2 GB preferred) | SD card | Passive (case TBD) | stock |
  | Mid | Raspberry Pi 5 (RAM TBD) | SD card | Official Raspberry Pi 5 case with its fan | stock |
  | High | Raspberry Pi 5 16 GB | NVMe SSD (PCIe) | Thrml Neo 5 NVMe PCIe case: direct-contact heatsink and fan | overclocked within the warranty |

  - **Operating systems:** Ubuntu 26.04 and the latest Raspberry Pi OS. Suggestion: in each tier,
    one board runs each OS, so the two compare on identical hardware. Swapping the two SD cards
    between the boards once separates board-to-board variance from the OS.
  - **One interpreter on both:** Python 3.14 from uv (python-build-standalone) on both OSes, not
    the distribution's Python, so the OSes differ only in kernel, audio stack and libraries.
  - **Passive case for the Pi 4** (to choose; validate before buying the second):
    - The EDATec aluminium passive cooler has an independent test. Tom's Hardware measured a Pi 4
      at 54.5 °C under stress at stock clocks, but only for a five-minute stress run.
    - Pimoroni's Aluminium Heatsink Case is the most widely recommended, but has only the maker's
      claim of 10–15 °C cooler.
    - Neither has a published sustained test, so validate the chosen one with our own 30-minute
      soak that logs `vcgencmd get_throttled` and the ARM clock.
  - **Provenance per row:** extend `src/glitchygames/machine_state.py` (today: CPU, memory, power,
    the macOS thermal report, CI) with what a Pi needs:
    - board model and revision, and RAM;
    - OS release and kernel;
    - boot storage device and model;
    - cooling (a label from the runner's config);
    - overclock settings read from `config.txt`;
    - SoC temperature and ARM clock at the start and end;
    - `vcgencmd get_throttled` at the end. A run during which throttling occurred is marked.
  - **Thermal protocol:** measure after a warm-up (a soak run before the timed run), so the passive
    tier reports its steady-state worst case. Optionally also record a cold run.
  - **The gates** come from the worst-case tier, from the slower of its two OSes.

  Things to settle first:
  - **Wheels:** numpy has a Linux ARM64 wheel since 2.x. miniaudio 1.71 has no Linux ARM64 wheel,
    so it still compiles. pygame-ce 2.5.8 has one (`manylinux2014_aarch64`).
  - **Audio output:** the Pi 5 has no 3.5 mm jack (HDMI, USB or I2S audio only); the Pi 4 has one.
  - **The SD card** is the worst-case tier's boot storage on purpose, so the disk cache is
    measured there as is. Record the card's model, since cards differ a lot.
  - **Runner registration:** CircleCI self-hosted runners for ARM64, and the `(CI)` marking on the
    performance pages.

- Cull pickups by distance before `check_overlap` (Brave Adventurer checks all 46 collectibles per
  frame; each now measures visible pixels, ~0.15 ms/frame). Final review M5.
- Vsync-locked presentation to remove the remaining beat between 60.01 FPS and a 60 Hz display.
- Bitmappy frame cost (measured 2026-10-22, headless, mouse sweeping with the button held half
  the time, `time_bitmappy_drag`-style harness): median 0.88 -> 0.55 ms, mean 1.25 -> 0.70 ms per
  frame after caching the slider gradients (a dirty slider update 120-160 -> 3.3 us), cheaper
  canvas redraws (595 -> 124 us: per-pixel lookups hoisted, the grid as 1 px fills, no empty
  onion layer) and dropping per-frame debug logging. Next steps for the canvas: cache the
  background and grid and draw only pixels on top; then a changed-pixels-only redraw (needs real
  dirty tracking: BUGS.md #178 item 15, hover cells, onion layers, controller boxes wider than
  small cells). `_has_active_controllers_in_canvas_mode` in `canvas_interfaces.py` is now used only
  by its own tests (dead code to remove after a look). `_redraw_animated_sprite` and
  `_get_current_frame_pixels` still build debug-log arguments (`list(frames.keys())`,
  `frame_pixels[:3]`) on every redraw.
- Cache parsed sprite TOML by path: Brave Adventurer Papyrus parses `PapyrusGoldScarab`'s TOML
  once per collectible while building a level (46 times, 3 frames each; found counting log calls,
  2026-10-22). Load time only; every instance gets the same frames.
- **Audit defensive attribute lookups for CPU (user request, 2026-10-21), the engine first.**
  Look for `getattr(self, 'name', default)` / `hasattr` on the engine's own attributes, values
  computed when they may go unused, and conditional chains re-evaluated every frame. Declare
  each attribute once in `__init__` and read it directly: a direct read is cheaper than a
  `getattr` with a default, and it says which state really exists. `GameEngine.measurement_run`
  was one (the rebaseline names its run before `self.timer` was declared; `self.timer` is now
  declared first). Counts on 2026-10-21: `getattr(self` 17 times in `scenes/scene.py`
  (per-frame code), 3 in `engine/game_engine.py`, 4 in `sprites/animated.py`, 6 in
  `sprites/bitmappy_sprite.py`. Measure the per-frame paths (`SceneManager._run_frame_steps`,
  the event dispatch) before and after; keep a lookup only where an attribute really may not
  exist (a duck-typed game object), with a comment saying so.
  Done 2026-10-22: the engine's own state is declared and read directly (SceneManager's
  `_initialized`, jitter and pacing fields, the engine's `timer`, `controller_manager`,
  `live_voice_channels` and `game`; AnimatedSprite's `_animation_order` (None until a file is
  loaded; `has_own_animation_order`), `_color_order` and `_colors_with_per_pixel_alpha`;
  BitmappySprite's `pixels`, `pixels_across` and `pixels_tall`), which also fixed BUGS.md #167.
  Kept, with comments: lookups on game-optional attributes (`player`, `TARGET_FPS`, `args`,
  `icon`, `hidden`, `draw_offset`, `pixel_snap_mode`, `TRIM_TRANSPARENT_HITBOX`), on any sprite
  in a group. The scene lookups went too (the user's choice, 2026-10-22, "Require Scene"): the
  active scene must be a `Scene` (`switch_to_scene` and `request_transition` refuse anything else
  with a TypeError, `scenes.scene.required_scene`), so `scene_start_capture`, `debug_subject`,
  `camera`, `MAX_FRAME_SECONDS`, `PIXEL_SNAP_MODE`, `INSTANT_REPLAY_SECONDS` and the key-press
  journal (`record_key_press`/`forget_key_presses`, now public for the scene manager) are read
  directly, as are the recorder's scene start and `world.aim_camera`'s scene. The gain is a few tens of nanoseconds per frame (a `getattr` with a
  default costs ~16-25 ns, a direct read ~5-17 ns); the per-sprite helpers (`resolve_snap_mode`,
  `is_world_positioned`, `screen_position_for`, collision) make about 1,200 lookups per Brave
  Adventurer frame, ~20 us of ~2 ms, and need their defaults for foreign sprites.
- **FPS figures follow-ups (2026-10-28, feature/fps-metrics).** (1) `verify` prints no times (a
  plain headless replay measures none), so it shows no FPS; it could append the recording's
  newest run's headroom from its header. (2) The live runs' ledger rows (`history-...` files)
  were written before the figures and are never rewritten, so the FPS chart's live line stays
  empty until a live recording is measured again. (3) The goldens and the rally demo were
  rebaselined (their frame-0 scene starts now name the members' modules) and the two member
  tests that only checked the migration from the old names were removed (the owner,
  2026-10-28); the engine code that reads and converts recordings made before logical names or
  before the move stays, with its own stand-in tests, until the owner decides (the FPS metrics
  report lists it: `replay/driver.py` `modules_not_compared` and `check_recorded_game`'s
  header-without-`game` branch, `replay/playback.py` `find_scene_class`'s branch without a
  logical name, `replay/tools/children.py` `recorded_game_module`'s refusal, Brave
  Adventurer's launcher message).
- Deferred from the screen-shake spec (see its known follow-ups in
  `plans/2026-10-17-screen-shake-and-synth.md`): the audio probe capture mode and the spin-window
  power idea.
- **pygame's clock through the door too** (left from `feature/clock-door`, 2026-10-28: "move the
  calls behind the door"; the `time` module, `datetime`'s now and pygame's ticks are read only in
  `src/glitchygames/clock.py` now). **Done** 2026-12-01 (plans/2026-11-26-ty-checks-the-tests.md,
  `tests/timing`; the owner's call): `PygameTimer` (`--timer-backend pygame`) takes `get_ticks`
  and `delay` as `FastTimer` takes `read_counter_ns`/`sleep`, None resolving at call time to
  `clock.raw_ticks_milliseconds()`/`raw_delay()`; before, it called `pygame.time` through its own
  `self._pg`, a path the doors scan could not follow. **Also done** 2026-12-05 (the owner's call):
  `SceneManager`'s pacing fallback `pygame.time.Clock` is gone. Pacing without an engine timer
  (a bare manager, or a timer that failed to start) uses the manager's `fallback_pacing_timer`, a
  `PygameTimer`, and its allowlist entry in `tests/test_engine_doors.py` is removed. Triage found a
  bug: an uncapped run (`--target-fps 0`) with a timer still ticked the pygame clock every frame,
  a real-time read nothing used. `test_uncapped_target_never_sleeps` had pinned that tick. Not
  fenced: `asyncio.sleep` (the package has none today; its async loops wait for the host's tick)
  and third-party code's own clock reads (tenacity stamps each retry's start with
  `time.monotonic()`; only its sleep is ours, through `sleep=`).

## Sprite tags (user request, 2026-11-02)

- **Done** 2026-11-02 (`feat/sprite-tags`, design and plan `plans/2026-11-02-sprite-tags.md`):
  `[sprite] tags`, normalized as below (casefold, single spaces, repeats dropped), through every
  reader and writer, the sprite-file checks, Bitmappy's AI (asked for tags, examples carry and
  show them, +8 per tag word in example choice) and `glitchygames.sprites.catalog` (fuzzy search
  with difflib, JSON lines export). **Still open:** editing tags in Bitmappy's UI (its only text
  box is the AI prompt) and merging plurals.
- **A `tags` list in the sprite file, saying what kind of thing the sprite is**, for fuzzy string
  matching and for wiring sprites into an LLM or a vector database. Today a sprite carries only
  its `name` and a free-text `description` (`[sprite]`; Bitmappy's AI writes the prompt there),
  and Bitmappy's AI picks its example sprites by guessing from names
  (`ai_worker._score_training_example`: +5 per word of the request found in an example's name).
  Sketch: an optional `[sprite] tags = ["item", "weapon", "sword"]` (a TOML array of strings),
  kept in order and written back as loaded, so files without it are unchanged. Decided
  (2026-11-02): plain free-form tags for now, one list per sprite; no controlled vocabulary or
  separate kind field, and no per-animation tags yet (either can come later on top of the list).
  Still to decide in the design: normalization (lowercase, one spelling, singular). Touches every
  reader and writer:
  `AnimatedSprite` load/save (single-frame and animated), `BitmappySprite`'s static loader, the
  sprite-file checks (`glitchygames.testing` sprite files), QuickLook's Swift reader
  (`src/quicklook`), Bitmappy (show and edit tags; the AI writes tags for what it generates), and
  the AI's example scoring (tags before name words). Then the search side: fuzzy matching on
  tags, name and description (a library such as rapidfuzz, or the standard library's difflib),
  and an export of each sprite's text (name, description, tags) for embedding into a vector
  store, with the sprite's path as its key. Design first, then a plan.

## Assets and art

- Ghosty sprite: frames 1–7 have inferred outer outlines; canvas screenshots of each frame would
  make them exact (`src/apps/bitmappy/src/bitmappy/resources/sprites/ghosty.toml`).
- Papyrus player art could be redrawn bottom-aligned, after which `frame_anchor` is unnecessary.
- Mascot Demo owls: details Athanor's drawing code draws but no shipped frame shows. The code is
  in the tree, in `src/demos/mascot-demo-art/src/mascot_demo_art/owls/athanor/`, and a test draws
  each one on a canvas where it shows (2026-11-24). Owner to decide: make them show (Athanor's
  file changes) or remove them. (Cantrip's sad lid, reported here earlier, is not one: see last.)
  - The "thinking" sparks, `emotes_b.py` `draw_sparks`: each paints only over the key, and in the
    thinking emote every spark lands on the body.
  - The hip-band rivets (`owl.py` `_iron_band_glyph`, `HIP_RIVETS`, `HIP_RIVET_COLUMN`) and the
    ash-door rivets (`owl.py` `_ash_door_glyph`, `DOOR_RIVET_COLUMN`): their condition is never
    met by the body's columns.
  - Cantrip's sad eyelid does draw (`lid_slant=-1`, in the sad emote and in `triage pose`); only a
    steeper slant (-2 or below) lids nothing, by `eyes.py` `lidded_glyph`'s formula.

## Galimore

- Summary of the 1998–2001 Galimore code and tools: `docs/galimore.md`.
- Review the survey's read-only decoder (`galimore/tools/galimore_decode.py`) before reusing it in
  sub-plan E.
- Not extracted: the Mac sound resource forks, three nested 2000-04-17 editor zips, and a few files
  with non-ASCII names.
- Do not redistribute the FF3 reference tile rips or the third-party sound samples from the archives.

## Developer environment

- ~~**Measure `browser/` in the 100% coverage gate**~~ **Done** (the owner, 2026-12-13; branch
  `feature/browser-under-coverage`). `--cov=browser` is in pytest's `addopts` and `"browser"` in
  `[tool.coverage.run] source`; every browser/ module is at 100% line and branch (the stand-in page,
  `tests/browser_page_stand_ins.py`, loads `browser/<module>.py` on the desktop). The one omission,
  approved by the owner, is `browser/boot.py` (PyScript's top-level await, which coverage cannot
  parse), under `[tool.coverage.report] omit`: `coverage report` ignores a `[tool.coverage.run]`
  omit for it.
- **`on_message` in `browser/masterhub_bridge.py` has no origin check** (security, pre-existing;
  found in review 2026-12-13, the owner to decide). It accepts a message from any window whose data
  says `source: 'masterhub-hub'`, so any page that frames Bitmappy can turn the knobs and move the
  faders (`apply_knob_delta`, `apply_fader`). Options: check `event.source` is `window.parent` and
  `event.origin` is an allowed origin (a setting for the portal's origin).
- **The local x11 Docker image on Ubuntu 26.04** (the owner, 2026-11-20: "use the latest 26.04
  images, since that's our target OS for Raspberry Pi"). `scripts/linux_x11/Dockerfile`
  (`nox -s test-linux-x11`, compare-drivers' x11-linux) is `python:3.15-slim`, Debian 13
  (trixie), since #96 for convenience only. Rebuild it on `ubuntu:26.04` with Python 3.15.2
  from uv, keeping its X11 and PulseAudio client libraries. Already on 26.04 (checked
  2026-11-20): `test-linux-ci` (`cimg/python:3.15.2` is Ubuntu 26.04.1, the same image CircleCI
  runs) and `deb-package` (`ubuntu:26.04`; its older release `ubuntu:24.04` stays, #237's check
  that the .deb installs on the oldest supported release).
- **A leaner CLAUDE.md through path-scoped rules** (the owner, 2026-11-20; after #117, which
  moved the Website section to `.claude/rules/website.md`). CLAUDE.md sits at
  `tests/test_claude_md.py`'s 360-line limit. Sections that matter only in their own folders
  become `.claude/rules/<area>.md` with `paths:` (loaded only when Claude reads or edits a
  matching file): Sound Synthesis (~30 lines, `src/glitchygames/audio/**`), sprite files and
  the compiled-sprite cache (~10), the Local AI service (~10, `services/ai-service/**`,
  `ansible/**`, `src/glitchygames/ai_*.py`), Bitmappy (~8), Browser (~6), Docs (~6). The
  engine-wide rules (doors, randomness, clocks, world space, engine context, sprites as game
  objects), Testing Guidelines and the commands stay in CLAUDE.md.
  - One CLAUDE.md line indexes the rules (a rule loads only once a matching file is touched,
    so a question asked first wouldn't see it), and a test holds every rule file to the index.
  - Worktrees: a rule's `paths` are relative to the folder holding its `.claude/`, so a session
    started in the main checkout that edits `.claude/worktrees/<name>/...` matches nothing.
    Mitigations: start sessions in the worktree (or `/cd` there); write patterns as
    `**/infra/**` so they also match worktree paths (unverified: test with the
    `InstructionsLoaded` hook, which logs each rule that loads, before relying on it), and give
    `.claude/rules/website.md` the same patterns.

- **Name the CI jobs for what they run** (the owner, 2026-11-18: "so it's more obvious what's
  running in CI"). The 3.15 jobs are `test-python-3-15-linux` and `-windows`, but the 3.14 ones are
  `build-and-test-linux` and `-windows`, which name no Python. In order:
  1. The owner changes `main`'s required status checks to the workflow's own check,
     `build-and-test` (the owner: "I'll take care of changing that"). It fails when any job in the
     workflow fails, and its name never changes, so renaming or adding jobs never touches branch
     protection again. Required per-job checks (`ci/circleci: build-and-test-linux`) would block
     every PR the moment a job is renamed.
  2. Rename the jobs inside the workflow: `test-python-3-14-linux` and `-windows`, and the
     coverage jobs to match. Touches: the job definitions, the workflow's list and every
     `requires:`, `noxfile._CIRCLECI_LINUX_JOB` (`test-linux-ci` reads that job), and the names in
     `tests/test_ci_config.py`, CLAUDE.md and the docs. **Done another way (2026-11-18 and 19):**
     the jobs are `test-python-3-15-macos`, `-linux` and `-windows`, and the 3.14 jobs are gone
     (the owner: "let's get rid of Python 3.14 altogether"); only the coverage jobs
     (`coverage-combine-linux-test-3-15`, `-windows-`) keep their own pattern.
  3. ~~Move the wheel and binary build out of the 3.14 jobs into a job of its own.~~ **Done
     differently (2026-11-18, the owner: "Switch the builds over to 3.15"):** the builds run in
     the 3.15 jobs, on machine 0 of each split job, and in the macOS job; none is in a 3.14 job.
     (Since 2026-11-19 on each job's last machine: machine 1 of a split job; item 3 below.)

- **Move the code's oldest Python to 3.15 when a Pyodide on 3.15 ships.** Python 3.14 is gone from
  the tests, CI, the pre-push hooks and every nox session (the owner, 2026-11-19: "let's get rid of
  Python 3.14 altogether"); it stays only as the oldest the code must parse and type-check as,
  because the browser builds run on PyScript's Pyodide 314 (`scripts/build_browser_bundle.py`,
  Python 3.14). Nothing tests on 3.14, so a 3.14-only break would show first in the browser
  games; ruff and the type checkers catch 3.15-only syntax and standard-library names. When
  Pyodide (and the PyScript release that pins it) moves to 3.15: rebuild our pygame-ce wheel for
  it, then move `requires-python` (the root's and every member's), ruff's `target-version`, ty's
  `python-version` and pyrightconfig.json's `pythonVersion` to 3.15, and the generated SBOM's
  supported environments (`scripts/generate_sbom.py`).

- **Small follow-ups from the int16 sounds and the 3.15-only CI (found 2026-11-19):**
  1. **DONE 2026-11-19 (feature/zombies-finish-level-1).** The tool resolves the source through
     a `CacheMode.NONE` library and compiles one copy itself (`compile_sound` on a
     `fresh_copy()`, inside the lookup's `try`), which keeps its float samples for
     `render_to_file`. `CacheMode.NONE` alone was not enough: a recorded file's `sample_rate` is
     read by decoding it under `none`, so a WAV still decoded twice. Tests in
     `tests/replay/tools/test_sound_tools.py`: a sound file's sound compiles once, a WAV decodes
     once, an OGG (refused only while compiling) exits `UNUSABLE_INPUT`. Left as it is: the
     public `render_to_file(library_sound, ...)` still compiles a copy, by design
     (`Sound.release_float_samples` trades that for memory). Original note:
     **`glitchygames sound-render` compiles every sound twice.** `replay/tools/sound_tools.py`
     (around line 118) gets the sound from a `CacheMode.RAM` library, which now keeps int16
     samples only (`Sound.release_float_samples`), so `render_to_file` compiles a fresh copy for
     the float samples (`offline._samples_at`): the first compile is wasted. Fix: the tool's
     library uses `CacheMode.NONE` (it resolves the source and checks it, but compiles nothing),
     so `render_to_file` compiles once. Then a compile-time failure (`SoundRenderError`,
     `SoundAssetError`) surfaces in `render_to_file`, so catch it there too and exit
     `UNUSABLE_INPUT` with its message, as the lookup's failures do. Tests first: the tool
     compiles a sound exactly once (a spy on `compile_sound`; two calls today), the WAV equals
     the compiled int16 samples, a sound that fails only while compiling exits `UNUSABLE_INPUT`.
  2. **A CI test compares a job with itself.** `tests/test_ci_config.py::
     test_every_linux_job_installs_the_linux_jobs_system_packages` checks each Linux test job's
     apt line against the Linux job's, and there is one Linux test job now. Say that it guards a
     second Linux job added later, or fold it into `test_the_linux_job_installs_what_hidapis_
     source_build_needs`. **DONE 2026-11-19:** kept as that guard, its docstring says so, and it
     now asserts the Linux job is among the test jobs it finds (never an empty pass).
  3. **The Linux job's headroom.** `test-python-3-15-linux` took 53m 22s of CircleCI's 60 on
     66df986e, split across two machines; machine 0 also builds after its tests (`nox-build`,
     guarded to machine 0). Find which machine is slow (CircleCI's step timings); if it is the
     build, move it to machine 1 or a job of its own. **Build moved 2026-11-19** (the owner:
     "move building the binary and wheel over to machine 1 for windows and linux"): `nox-build`
     and `nox-build-windows` build on a job's last machine (`CIRCLE_NODE_TOTAL` - 1), so machine
     1 of the split Linux and Windows jobs and the macOS job's only machine; the guards are run
     under each layout by `test_a_job_builds_on_its_last_machine_only` (bash) and
     `test_a_windows_job_builds_on_its_last_machine_only` (PowerShell). The owner, 2026-11-19:
     "It does make it faster." (step timings not read from this session).
  4. `tests/audio/library_support.float_render` is annotated `np.ndarray`; the engine's
     `FloatArray` is exact. **DONE 2026-11-19** (`audio.synth.FloatArray`).

- Dropbox syncing test artefacts made the suite run in 10 minutes instead of 46 s. If Dropbox stays
  on, mark `test-results/`, `.coverage*`, `.venv` and cache directories as ignored
  (`xattr -w com.dropbox.ignored 1 <path>`).
- Optional: lazy-import `speech_recognition` so the audio import chain doesn't load `aifc` (its
  deprecation warning is already filtered in `pyproject.toml`).
- [ ] An `aifc` `DeprecationWarning` was seen once under `-W error` while the `standard-aifc`
  package was installed (2026-12-27, while testing `tests/audio/test_live.py`; not reproduced
  since). Investigate: which import reached `aifc` (`speech_recognition`, as above?), why the
  `pyproject.toml` filter did not catch it, and whether `standard-aifc` should be a dependency.
- **Bundle the dependencies' license texts into the Bitmappy binary** (found 2026-10-28 writing
  README.md's license obligations). `bitmappy.spec` freezes one executable and collects no
  license files, so a distributed build does not carry pygame-ce's LGPL-2.1, the MPL-2.0 and
  Apache-2.0 notices, or the permissive copyright notices the README lists. Collect them (each
  bundled distribution's `dist-info` license files, e.g. PyInstaller's `copy_metadata`) into the
  build, then remove README.md's "Not yet met" note.
- **Lift the `pytest<=9.1.1` cap** (the owner, 2026-10-28; `pyproject.toml`'s `dev` group). pytest
  9.2.0 removed the private `Node._nodeid`, which pytest-benchmark 5.3.0 (the newest) still reads
  (`pytest_benchmark/fixture.py:88`), so every `benchmark` test errored at setup. Lift it once a
  pytest-benchmark release works with 9.2, then re-run the benchmarks and the memory guard's
  check that pytest still keeps each test's class instance (`tests/garbage_collection.py`).
- **The serial suite's two memory leads still open** (found 2026-10-28 by the test-memory-reduction
  work, #112; its report, kept 2026-11-11: plans/2026-10-28-test-memory-reduction-report.md,
  BUGS.md #237). Neither is needed for the 1600 MiB limit (CircleCI's Linux peak was 1121 MiB,
  `tests/memory_guard.py`); they are where the next savings are.
  - `tests/world/test_golden_traces.py` adds about 116 MiB to the pytest process: `record_trace`
    holds the whole current run in memory. Reading the baseline with shared records
    (`share_records`) did not change it.
  - The serial job's peak is `tests/test_driver_comparison.py::TestEndToEnd`: pytest at about
    685 MiB plus an inner pytest with two worker processes (about 100 MiB each). Where the inner
    run gets its workers in a serial job was not found. Next after it: the golden replays near the
    end (pytest about 850 MiB plus a 150-185 MiB child).
- **The SBOM's scope** (found 2026-10-28 when syft and grype replaced safety and pip-audit).
  The license decisions are in `scripts/check_licenses.py`'s `EXCEPTIONS`. The SBOM
  (`docs/sbom.cyclonedx.json`) is everything `uv.lock` pins, development and docs tools included,
  so dev-only tools (yamllint, pyinstaller) need exceptions under a policy written for what
  ships. A runtime-only SBOM for the policy is the other option. (Its platform half is done:
  since the cleanup branch, 2026-10-28, syft scans `uv.lock`, so the SBOM is the same on every
  platform; `scripts/generate_sbom.py`'s docstring.) Done 2026-12-19: the license check covers
  every lock file git tracks (`scripts/lock_files.py`; infra/, services/ai-service/ and
  src/quicklook/'s locks were never checked before), and done 2026-12-21: grype scans every lock's
  SBOM too, by the same `.grype.yaml` (the other locks' SBOMs are written in the session, not
  committed). Left: lock files inside the git
  submodule third_party/pygame-ce are not seen, since `git ls-files` does not descend into a
  submodule and the submodule is its own project (not checked out in every checkout, so
  `--recurse-submodules` would cover it only in some). Check its locks, if it has any, when the
  submodule's own dependencies are bundled.
- **Stamp each game's build with its own revision** (found 2026-10-26, Part 3 Stage D, Task D3
  review).
  - Since D3, every recorded run names its game's source revision
    (`MeasurementRun.game_source_revision`). It is looked up in the game's package directory
    (`glitchygames.replay.tools.identity.game_source_revision` →
    `build_info.package_source_revision`), in this order: a git checkout that tracks it, then
    `_git_archival.txt`, then `_build_info.json`, else unknown. A ledger row's commit is that
    revision's, the engine's only when no game revision was recorded.
  - The builds stamp only the engine: `noxfile.py` `_build_stamp` (around line 1408) runs
    `scripts/write_build_stamp.py`, which writes `src/glitchygames/_build_info.json` alone.
  - So an installed member wheel (`nox -s build-wheel`, or nox's own non-editable test install)
    and the frozen Bitmappy binary (`build-binary`) have a game package with no checkout, archive
    or stamp. Their recordings now name an unknown game commit; before D3 they showed the engine
    stamp's commit.
  - No ledger row is affected today: every path that writes rows runs editable members from the
    checkout (`uv run`).
  - Fix: write a stamp into each game package as well, with `build_info.write_build_stamp` per
    package directory. Either `write_build_stamp.py` takes the members' package directories, or
    `_build_stamp` loops over them. Remove the stamps afterwards, as for the engine's, and ship
    `_build_info.json` in each member's wheel (hatch `artifacts`, as the engine's
    `pyproject.toml` does).
  - Then test that a built member wheel's recording names its game commit with source
    `build-stamp`.
- **Make the pre-push driver comparison faster** (the owner, 2026-11-13). A push runs the suite
  four times: `test-random` once (shuffled, `-n auto`: 80 s for 26,007 tests) and
  `compare-drivers --drivers native --fail-on-difference` three times in file order, one run
  after another at `_COMPARE_DRIVERS_WORKERS = 4` (dummy twice, cocoa once: 396 + 309 + 450 s,
  about 19 minutes). The 4 workers were chosen "so the machine stays usable"
  (`docs/quality/driver_comparison.md`), for the by-hand matrix with Docker and XQuartz. CI runs
  neither: each CircleCI job runs `nox -s test` once. Steps, cheapest first:
  - ~~**Every core for the hook's comparison.**~~ **Done** 2026-11-13 (branch
    `perf/faster-pre-push-comparison`): `compare-drivers -- --workers N|auto` (default 4, the
    by-hand matrix), and the hook passes `--workers auto`. Measured 2026-11-13 on this Mac (16
    logical cores), `nox -s compare-drivers -- --drivers native -n auto`: 185 + 190 + 228 s, 10
    minutes; every configuration agreed on all 26,114 compared tests, nothing nondeterministic
    on dummy (as at 4 workers), the `frames_vary` list unchanged but for a test #185 added.
  - **Why a run is still 2.3x the shuffled run** at the same width (185 s against 80 s; CPU
    averaged 521% of 1600%). Profiled 2026-11-13: not the frame-fingerprint plugin. It
    fingerprints about 57,000 frames per run (31,281 presented plus each test's final frame) at
    about 3.8 ms each (half the display's RGB conversion, half SHA-256), and a dummy run with it
    took 1,032 CPU-seconds against 964 without (about 7%). The runs are short of parallelism, not
    CPU: about 4 of 16 cores busy, so time goes to waiting (sleeps, child processes, timeouts).
    The wall times of that profile (253 s with the plugin, 628 s without) were taken on a
    loaded machine (load average about 60: another session's comparison, another project's
    suite) and say nothing about the plugin. Next: on a quiet machine, the slowest tests by
    wall time against their CPU time (`--durations`), and the xdist distribution's tail.
  - ~~**Skip the comparison on a push that cannot change a frame**~~ **Done** 2026-11-13 (same
    branch): the hook passes `--skip-when-frames-cannot-change`; a push whose every path is
    under `plans/`, `docs/`, `quality/`, `.circleci/` or `.github/`, or is root Markdown
    (`_path_cannot_change_frames`, an allowlist), skips the comparison and says why; a push
    whose range git cannot read, and any run outside a push, is compared.
  - Not done: folding `test-random` into the comparison (shuffling one dummy run). The comparison
    passes on failing tests (`_PYTEST_FINISHED_CODES = [0, 1]`), and order-dependent frames would
    read as "varies between runs" rather than fail; little to save (80 s).
- ~~**Upgrade every locked dependency, then generate sounds on first use: one branch,
  `chore/upgrade-and-sounds-on-first-use`**~~ **Done**: the upgrade and the disk sound cache in
  #213 (2026-11-15), the cache subcommands (`sound-cache-{list,size,verify,clear,fill}`) and the
  listening WAVs in #214; a later upgrade on `chore/dependency-upgrade` (2026-11-20) moved 18
  packages, none major. (The owner, 2026-11-14: one upgrade, not a
  tornado-only branch; sounds and the instrument and demo WAVs made on first use, never stored
  in the repository; the two combined). The upgrade lands first, as its own commit with every
  gate green, so a replay or sound that changes afterwards points at the cache code alone.
  - The upgrade: `uv sync --upgrade --all-extras --all-groups --all-packages`, then the gates in order (ruff, basedpyright and ty, the suite) and
    `nox -s security-scan`, committing the regenerated `docs/sbom.cyclonedx.json` with `uv.lock`.
    A trial run on 2026-11-14 (main at c3beb0a8, not kept) changed 31 packages, none added or
    removed: tornado 6.6 -> 6.6.1 closes Dependabot alert 196
    (bugs/2026-11-14-dependabot-alert-196-tornado-open-redirect.md); two major versions to check,
    pymdown-extensions 12.3 -> 13.1 (the docs build) and python-dateutil 2.9.0.post0 -> 4.0.0; ruff
    0.17.3 -> 0.17.5 and ty 0.0.95 -> 0.0.104 may report new findings.
  - Sounds on first use (an installed wheel runs no code at install time, so first use is the
    earliest point):
    - Runtime sounds: compiled samples are cached only in memory, per process
      (`ENGINE_SOUND_CACHE`, `src/glitchygames/audio/library.py`), so every launch compiles them
      again (the CRT power-on sound included). Add a disk cache in the user's cache folder
      (`src/glitchygames/state/paths.py` finds the platform folders), keyed by the engine version
      and the sound's identity, so a machine compiles each sound once. Replays must still get the
      same samples (a cached sample equals a fresh compile; test it), and a corrupt or old-version
      entry is compiled again and replaced, never trusted.
    - Listening WAVs: done 2026-11-16 (branch `feat/sound-cache-subcommands`):
      `glitchygames listening-instruments [--family] [--only]` and `listening-pipes [--only]`
      render into `<cache root>/listening/<render version>/`, only what is missing; the code is
      `glitchygames.audio.listening`, the scripts are gone.
    - A subcommand to fill the cache ahead of time (the nearest thing to "on install"), one to
      clear it, and its size in the debug overlay's Audio panel or the subcommand's output.
- ~~**Make the driver comparison's image re-run stop at the frames it needs**~~ **Done**
  2026-11-23 (the owner, 2026-11-22; branch `perf/image-rerun-stops-at-needed-frames`). The image
  request (`frame_comparison.image_request_for`) now names a window of `IMAGE_WINDOW_PRESENTS`
  (5) frames on each side of each test's first difference (the owner: `...bbbbbdaaaaa...`), and,
  when every frame of the window is a present on both drivers, where the re-run may stop
  (`FrameImageRequest.stop_after_by_test`). The recorder ends that test right after that present
  with `pytest.skip` (a skip fails no run, and passes `except Exception`); its record has
  `stopped_after` and no final frame. The images report compares the first difference, then the
  window's other frames, and plays the window as one side-by-side animation (native | dummy |
  difference) at game speed and at 250 ms a frame, with captions of each run's recorded facts
  (`frame_comparison.write_window_animations`, Pillow; docs/quality/driver_comparison.md). A
  window reaching the final frame runs the test to its end, as before. Measured on a 900-frame
  test differing at present 20 (dummy against cocoa, the local run): the re-run took 9.2 s
  before, 2.5 s after (1.9 s with a window of two).
  Left:
  - **A golden replay's re-run starting near its difference: not possible as things stand**
    (measured 2026-11-23). A trace keyframe holds sprite rects only, not the game's state
    (logic, random streams, timers), so no replay can start from one; a replay starts mid-way
    only at a scene start (`ReplayOptions.start_frame`, the playback scope of driver rule 18,
    which applies no recorded options or seed), and a step back rebuilds from frame 0
    unpresented (rule 15). The re-run also replays pytest tests, not recordings. It would need
    the game's state saved at keyframes first.
  - **The monitor's name in the captions** (the owner, 2026-11-23): SDL 2's
    `SDL_GetDisplayName` answers "0", "1", "2" on this Mac (three displays), so no name is
    recorded. A real name needs a per-OS source (macOS `system_profiler SPDisplaysDataType`,
    about a second, or AppKit's NSScreen through pyobjc, not a dependency); the refresh rate is
    already the window's own display's.
  - **Game speed for most tests**: a test without an engine has a frame clock that never moves,
    so its game-speed animation shows every gap at the 17 ms minimum; only engine runs and
    replays have served frame times (and a live engine's are measured, so they vary with load).
  - **Fingerprints before the window** (small): the re-run still fingerprints every present
    before its window (about 0.75 ms each at 800x600), which it uses to confirm the difference
    reproduced; skipping them would need another way to tell.
- ~~**Move the games onto the new sound library (sound engine M2's migration), in
  `chore/upgrade-and-sounds-on-first-use` with the upgrade and the disk cache**~~ **Done**
  2026-11-15 (plans/2026-11-14-sound-migration.md, steps 1-9, and its two measurements: ten
  Arcade tiles hold one copy of a game's sounds, about 16 KB more per tile; every start-up
  compile fits the CRT power-on).
- **A first launch's long sound stalls the CRT power-on on a slow machine** (measured
  2026-11-15, `scripts/measure_sound_start.py`): a start-up slice compiles at least one whole
  sound, and Clockwork Keep's victory jingle takes 117 ms on a Raspberry Pi 4 (Mr. Muncher's
  film snap 81 ms), so the power-on stalls once for about 7 frames there (about 2 on a Pi 5).
  Once per machine: later launches read the disk cache. Remedies, in order: `sound-cache-fill`
  (built 2026-11-16: `glitchygames sound-cache-fill`, or a game's `--sound-cache-fill`, so even a
  first launch reads; nothing runs it yet: an installer, a packaged build's first run or the
  sound editor would); rendering a long effect tone by tone across slices and mixing at the end (keeps the
  no-thread design; the longest tone bounds the stall). Not a background thread (the plan's
  decision 6; the mixer's callback needs the GIL, BUGS.md #27).
  (the owner,
  2026-11-14: "Update the games to use it"; "I want to do the migration here in this branch. All
  together."; live instruments built as part of it; "make them all compile at the init of each
  game, so we cache from the start"). Plan: `plans/2026-11-14-sound-migration.md`. Found while building the disk cache: no golden or bundled demo makes
  a sound through `scene_manager.audio` today, so the disk layer has nothing to cache in them
  (a PaddleSlap golden under `--sound-cache disk` wrote no file; the `disk_sound_cache` fixture
  failed the test). Spec: `docs/specs/2026-11-02-sound-engine-implementation-spec.md` §10.4.
  - Clockwork Keep and Mr. Muncher: `SoundBank(ALL_RECIPES)` to `audio.sounds.add_recipes` and
    `audio.sound(name)`; version 0 recipes compile through the same renderer, so a test proves
    the samples bit-identical.
  - Brave Adventurer: `GameSounds` and its five `_generate_*_sound()` functions re-authored as
    `Instrument(...)` requests, within 1 LSB or by RMS spectrum within 0.5 dB, then the owner's
    listening check.
  - Live instruments (M2's first item: `Instrument(..., live=True)`, `start(parameters=...)`),
    then Clockwork Keep's elevator motor and Mr. Muncher's projector on them; the Arcade's live
    pools and heard-tile switching must hold (the inner-game proof).
  - Every game compiles all its sounds when it starts, so the cache is warm from the first frame
    (measure the first launch's cost; compiling during the CRT power-on would hide it; measure
    the memory of ten Arcade tiles each holding their game's set).
  - Then the clean-up: `SoundBank`, `live_audio`/`create_voice`, `GameSounds`, `load_sound` and
    `add_recipes` (once the recipes are TOML) removed, with their tests.
  - ~~The proof the disk branch could not have: every golden and bundled demo replays under
    `--sound-cache disk` cold and warm with the `disk_sound_cache` fixture (writes, then hits,
    nothing compiled twice, digests equal).~~ **Done** 2026-11-15 (migration step 8,
    `tests/audio/test_audio_engine_goldens.py`): all 16 recordings, cold then warm, digests
    equal; the 8 that cache sounds write into their game's folder (written down per recording)
    and read every one back with nothing compiled or written again; the 8 that cache none write
    nothing. A planted warm recompile, and a planted write on a hit, each fail the 8.
- **The rest of sound engine M2's live instruments** (not built with the migration, which built
  what the two live sounds need: parameters, routes, curves, smoothing, tremolo, `start`/`set`;
  plans/2026-11-14-sound-migration.md): the state-variable filter and its resonance, pink noise,
  `note_on`/`note_off` and the retrigger rules, bit and rate reduction, `at_frame` and
  `unschedule`, the Audio panel's live-voices section (AUD-DIAG-003), `--live-chunk-ms`, the
  loudness budget and device-loss handling. Spec: the feature spec's 5.3-5.4 and 6, the
  implementation spec's M2. A live voice (`src/glitchygames/audio/live_instrument.py`, rule 3)
  also refuses, for now: waves other than sine, square, saw and triangle (pulse, mixes,
  blends, drawn and registered waves; it renders the plain oscillator, not the PolyBLEP
  tables a baked sound uses), LFSR noise and a noise seed, a source's own pitch, glide,
  envelope and filter, and drive; and it applies no envelope (a live sound sustains until
  stopped, then fades). Sound files (`src/glitchygames/audio/assets.py`) take a live
  instrument's `live`, `tremolo`, `parameters` and `routes`, but not yet note names in a
  route's `output` (they need the game's tuning at start, not the default at load) nor a
  `[sounds.<name>]` entry's own starting `parameters` ("arrives in M2").
- **Replace `assert` outside tests with explicit raises, and turn ruff's S101 back on** (the
  owner, 2026-11-15: "Make a TODO for later"; its own branch). The owner's global rule: never
  `assert` outside tests, since `python -O` strips them and bandit flags them (B101). This
  project turned S101 off repository-wide in #71 (2026-03-21: "assert is used intentionally for
  type narrowing and runtime invariant checks", `pyproject.toml`'s ignore list), so no lint,
  hook or CI step ever flags one and the conflict went unseen. Counted 2026-11-15 (with
  `git grep -E '^[[:space:]]+assert '`; `\s` matches nothing in git grep): 203 outside tests,
  the same on `main` and on `chore/upgrade-and-sounds-on-first-use`, 154 in shipped code (51
  files: engine core 77, Bitmappy 38, audio 26, games and demos 13; most in `scenes/scene.py`,
  24) and 49 in `scripts/` (18 files). 200 are type narrowing (`is not None`, `isinstance`).
  Each becomes an explicit check raising an error with a real message; the 100% coverage gate
  may need a test per new branch. Then remove S101 from the ignore list so none returns.
  Decide with the owner whether `scripts/` (hand-run tools, never shipped) is in scope.
  - The owner's decisions (2026-11-20): a None-check is `glitchygames.checks.required(value,
    what=...)`, which raises `MissingValueError` ("<what> is missing"); any other condition is an
    explicit raise of the error that fits. One branch per package, each by one session:
    engine (`fix/assert-replacement-engine`), engine `scenes/` (dev-glitchygames-97), Bitmappy
    (`fix/assert-sweep-bitmappy`), then games and demos, and `scripts/` (in scope). Last, as its
    own step after every package: remove S101 from ruff's ignore list (the per-file ignores keep
    asserts allowed in tests only), so any assert in a non-test file fails, and tighten bandit
    past B101's filter. No list of files still to do is kept in the code (a saved ratchet guard
    was in the gitignored `build/assert-sweep-final-step/` of the
    `glitchygames-assert-replacement-engine` worktree, removed on 2026-11-24; archived to
    `.ledger/archive/worktree-leftovers-2026-11-24/glitchygames-assert-replacement-engine/build/assert-sweep-final-step/`, on the owner's Mac).
  - Progress (2026-11-21): done are `InnerGame`'s three (#246), 78 in 27 engine files (#259;
    one, in `audio/assets.py`'s pitch check, could fire in normal use, a `Note` or `Midi` pitch
    in a Python-built table, and is now a `ValueError`), Bitmappy's (#258) and `scripts/` 43 in
    17 files (`fix/assert-replacement-scripts`; `ai_query_inspector.py`'s button labels had
    never shown: each was centred on the button's screen position, then drawn on the button's
    own small image, so it fell outside it). Left (counted on main, 2026-11-21): `scenes/` 25
    (its `_run_scene_frame` assert fires when a scene ends before `run_frame`), games and
    demos 14 (Drawing Fire 4, Brave Adventurer 4, Paddle Slap 2, Clockwork Keep 2, Mr. Muncher
    1, the text-input demo 1).
  - To do, found in the `scripts/` sweep: `scripts/gen_ref_pages.py`'s
    `load_workspace_packages` and `scripts/mkdocs_hooks.py`'s `load_script` are two copies of
    one "load a sibling script as a module, once" function (each now raises `ImportError` for a
    file that isn't a module). Make it one shared function; both run inside a docs build, so
    the shared home must be importable there.
- **Stereo synthesis** (the owner, 2026-11-15: "couldn't we make them stereo since we own the
  sound waves?"; its own branch, after the sound migration). The renderer makes mono samples
  and every sound, live and baked, pans by the constant-power law (`voices.constant_power_gains`,
  centre 3 dB down on each side). An instrument could render two channels: a pan per source
  (the feature spec's Game Boy-style profile has channels "hard-panned in stereo", M4), width
  (detuned copies left and right, a short one-sided delay), later stereo chorus and ping-pong
  delay (with M4's delays); live voices already play stereo chunks (their pan is rendered in).
  A stereo sound pans by the balance law (centre at full, the far side turned down), chosen by
  what the sound is (mono or stereo), as mixing desks do, never by a per-sound setting. Cost: a
  stereo sound holds twice the samples in memory and in the disk cache; mono sounds, their keys
  and files, unchanged.
- ~~**CLAUDE.md carries its old long Architecture Overview again**~~ **Done** 2026-11-14
  (#211, `chore/claude-md-and-hook-speedups`): the block is gone (CLAUDE.md is 333fcc0d's again
  plus later edits), and `tests/test_claude_md.py` fails on a repeated heading or component name
  or past 360 lines; both checks failed on the 1476-line file.
- **Time each pre-push hook before splitting `lint` into hooks of its own** (the owner asked,
  2026-11-14, whether one hook per lint step would be faster). pre-commit runs hooks one after
  another; it runs in parallel only inside a hook given file names, and every hook here has
  `pass_filenames: false`, so separate hooks alone gain nothing. Each lint nox session also
  installs from the lock file (`reuse_venv=False`): split, `lint`'s one install becomes eight.
  What splitting would buy is skipping: a `files:` filter per hook (`lint-toml` on `.toml`
  changes only, `lint-yaml` and `lint-ci-config` on YAML; the docs build reads docstrings, so it
  needs any `src/` change). First time every hook of one full gate run (pre-commit prints no
  times: wrap each session in `time`); the two suite runs, `test-random` and `compare-drivers`,
  are the likely bulk of the gate's ten minutes and more, and would come first.
- **The docs deploy always publishes the latest `main`** (the owner, 2026-11-17: "break the
  deploy docs job out into a triggered pipeline job so that when a subsequent branch is landed
  and we re-trigger a main pipeline we can have that pipeline branch be pre-empted by the latest
  one so the docs are always up-to-date with the latest main that successfully raced the docs";
  "Then the docs job should always pull main right before it builds"). Today `deploy-docs`
  (`.circleci/config.yml`) is a job in the `build-and-test` workflow on `main`, after
  `build-and-test-macos`, in a `serial-group`: a second merge's deploy waits behind the first and
  both run, each building its own pipeline's commit (`nox -s docs-deploy` refuses unless HEAD is
  on `origin/main`). Wanted:
  - its own pipeline, triggered by the main workflow once the macOS job passes (a pipeline
    trigger through CircleCI's API, or a separate workflow), so a newer trigger cancels an older
    deploy still waiting or running (CircleCI's auto-cancel of redundant builds, or a check at
    the start of the job);
  - the job fetches `origin/main` and checks out its tip right before it builds, not the commit
    its pipeline started on, so whichever deploy runs publishes the latest `main`;
  - no serializer queueing every merge's deploy (the owner, 2026-11-17: "remove the serializer -
    just have it so we can only ever have one docs job running, and it fetches the latest main
    always"; it makes the macOS usage more efficient). Only one docs job ever runs, and a deploy
    whose work is already done costs almost nothing: before building, the job compares
    `origin/main`'s tip with the commit `gh-pages` was last built from (recorded on publish) and
    stops when they match. So two quick merges cost one build, never two, and the first never
    publishes a commit that is already stale.
  - To settle when built: the tip may be a merge whose own macOS job has not passed yet (the
    deploy then publishes a commit only its pull request tested). That is the race the owner
    describes ("the latest main that successfully raced the docs"); the alternative is to deploy
    the newest `main` commit whose macOS job passed (ask CircleCI's API), at the cost of the docs
    lagging a merge behind.
- **After the hybrid test split's first CI runs (2026-12-10, `ci/hybrid-test-split`), check
  three things** (`tests/circleci_test_split.py`; the bug record's addendum,
  `bugs/2026-11-23-heavy-tests-share-one-ci-machine.md`):
  - The Linux machines' memory-guard peaks: about 320 MiB less a machine is expected (macOS
    measure). Whether to lower `GLITCHYGAMES_TEST_RSS_LIMIT_MB` from 1500 is the owner's call.
  - The six Linux and three Windows machines' test times, against each other: the balance is
    per file now, measured only by splitting CircleCI's past per-file timings largest first.
    A file that unbalances a machine joins `DEALT_TEST_FILES` (and needs a `heavy_replay`
    test, or the static guard's rule widened).
  - That `circleci tests split --timings-type=filename` finds timings for the names given (no
    "no timing" lines in `test-results/test-split-messages-<pid>.txt`), on Linux and Windows.
- **The offline gates disagree: compare-drivers refuses at once, test-random fails at the end**
  (2026-12-11, the host-sleep triage's pushes). With no network, `nox -s compare-drivers` fails
  at once, while `nox -s test-random` runs the whole suite and only then fails. Both need the
  font cache filled first. Make them behave alike: both refuse at once, and the refusal names the
  font-cache fill as what needs the network.
- **basedpyright's `reportUnnecessaryTypeIgnoreComment` is off in every test environment**
  (2026-12-11). `pyrightconfig.json` turns it on at the top level and off in each
  `executionEnvironments` entry for tests (`tests`, each member's `tests`), so a `# type: ignore`
  that no longer silences anything stays in the tests unnoticed. One was seen in the dt_demo
  tests near line 58 on another branch; main's dt_demo tests hold none today. Owner call (it is
  type-checker configuration): turn it on for tests and delete the dead ignores it finds, or
  keep it off and say why in the config.
- **Lift the cap on coverage when a release counts branches truly** (2026-12-16). Coverage is held at
  7.17.0 (pyproject.toml's `[tool.uv]`): from 7.17.1 its default core on Python 3.14+ can count a
  branch no test takes, depending on test order
  (bugs/2026-12-16-coverage-counted-branches-that-never-ran.md). 7.18.0 still does. At a dependency
  upgrade, raise the cap and run
  `tests/test_workspace_config.py::test_coverage_never_counts_a_branch_no_call_took` with the
  default core (no `COVERAGE_CORE` set): if it passes there, the cap can go. The owner, 2026-12-09: do not report it upstream.
- **Close the drawing-test seed guard's blind spots** (2026-12-16,
  bugs/2026-12-16-driver-comparison-compared-two-different-games.md). The guard that rejects a
  drawing test drawing its own seed (`tests/test_unseeded_randomness_guard.py`) misses, none of
  them in the tree today: a seed drawn in a support module a drawing test imports (it reads test
  modules and conftests only); a seed from the clock (`time.time_ns()`) or from
  `hash(object())`; an instance reseeded from the system (`random.Random(7).seed()`); a mark
  spelled `getattr(pytest.mark, 'draws_frames')`; and Hypothesis in a drawing test (`nox -s
  compare-drivers` pins `--hypothesis-seed=0`, the local comparison does not). Also left by
  that fix: Bitmappy's walk seeds stay a JSON list, apart from `SeedFixtures`' map of vectors.

## Upstream issues to file

`docs/quality/upstream_issues.md` holds each one with its evidence, reproduction, workaround and
drafted issue text. Not posted yet:

- griffe's `_dataclass_parameters` and mkdocstrings-python's `_test_existing_template` caches
  keep every `mkdocs serve` rebuild alive (BUGS.md #213; worked around in
  `scripts/mkdocs_hooks.py`'s `on_post_build`).
- pygame-ce's mixer frees a queued Sound while it is still referenced (re-entrant
  `endsound_callback`; worked around in the engine's live voices). The owner, 2026-11-24: fix it
  upstream too, with a test that proves it: a pull request to pygame-ce that reorders
  `endsound_callback` (both slots updated before the old Sound is released) and adds the
  reproduction as a regression test in pygame-ce's own mixer tests, failing before the fix and
  passing after; the same PR, or a second, can fix `chan_play`'s unchecked `-1` and
  `chan_queue`'s leaked reference, each with its own test. Evidence, reproduction and the drafted
  issue text are in `docs/quality/upstream_issues.md`. Posting anything upstream waits for the
  owner's yes.
- basedpyright reports a false `reportUnusedImport` on a dotted submodule import
  (`import importlib.util`) after emptying its caches in the middle of a check under heap
  pressure (bugs/2026-12-11-basedpyright-false-unused-import-under-heap-pressure.md; worked around
  by the gate's fixed heap, `noxfile.BASEDPYRIGHT_HEAP_MEGABYTES`). Reproduction: this project at `--max-old-space-size=2048`,
  2 runs in 6; a minimal reproduction is not built, and neither is the entry in
  `docs/quality/upstream_issues.md`. Posting waits for the owner's yes.

## Documentation scrub (user request, 2026-11-02)

- **Scrub every document against the code, across the whole stack.** Much has changed since the
  `src/` layout scrub: workspace packages, the bug sweeps (#127-#135: input devices and
  `--axis-deadzone`, named custom event types, the measured rows' landing rules, the build
  stamp), and the BUGS.md audit (2026-11-02) found code comments and docs ahead of or behind
  the tracker. Scope: the root's Markdown (`README.md`, `CLAUDE.md`, `ANIMATION_README.md`,
  `API_README.md`, `BITMAPPY_ARCHITECTURE.md`, `CONTROLLER_CONTROLS_README.md`,
  `LOADER_README.md`: is each still current, or merged into `docs/`?),
  the 51 pages under `docs/` (architecture, playback, games, quality), every member's README
  (`src/games/*`, `src/demos/*`, `src/apps/bitmappy`, `src/quicklook`), and module docstrings
  that describe behaviour (the engine's especially). For each claim: check it against the code
  (paths, option names and defaults against `--help`, BUGS.md numbers against their entries'
  status, named functions and classes still existing), fix or remove it, and keep American
  spellings. Finish with `mkdocs build --strict` and the docs guard tests. Plan it as its own
  branch (design, then plan), split by area so each piece is reviewable.
  **Where it stands (2026-11-09):** #145 landed the scrub's design and plan
  (`plans/2026-11-02-whole-stack-docs-scrub.md`), `scripts/docs_claims.py` with its worklist, the
  `game_packages.md` recipe, the stale member counts, the Material theme and the explorers. Left:
  the plan's steps 3-7 (root files keep/fold/retire; `docs/` by area; audio; member READMEs and
  module docstrings; promoting the cheap checks to tests; the closing build and suite), after the
  Material formatting below. The plan's "Status and handoff (2026-11-09)" has the next step,
  the claims left to clear and the working notes.
- **Root files: consider retiring or folding each into `docs/`** (step 3's reading, 2026-11-22).
  The owner's decision: retire nothing yet, because some of these files are the only
  architecture record of features and tools still to be ported. What the reading found, for
  when that is reconsidered:
  - `BITMAPPY_ARCHITECTURE.md`: a seven-line pointer to `docs/architecture/bitmappy.md`, which
    holds every diagram; nothing outside `plans/` cites it. Candidate to retire.
  - `CONTROLLER_CONTROLS_README.md`: `docs/multi_controller_system.md` has the colors,
    architecture and usage and sends readers here for the bindings (its line 37); only the
    per-mode buttons, trigger threshold and debounce and keyboard shortcuts are unique.
    Candidate to fold into a Controls section there. Stale: its line 87 says no button toggles
    the fill direction, but a left-stick click does (`bitmappy/controllers/strategies.py`
    `_handle_left_stick_click`, `ControllerSelection.toggle_fill_direction`). Its "Advanced
    Features" and "Future Improvements" sections describe nothing the code does. Cited by
    `CLAUDE.md` (the Bitmappy section).
  - `ANIMATION_README.md` and `LOADER_README.md`: the only prose spec of the sprite TOML format
    (keys, color modes, timing, troubleshooting) and the only guide to adding a format.
    Candidates to fold together into one "Sprite files" page under `docs/architecture/`, with
    the API listings left to the mkdocstrings page. Stale or missing: the `[sprite]` keys omit
    `profile` and `color_space` (`sprites/sprite_toml.py` `SPRITE_KEYS`; the color-profiles
    plan part 2 already plans that update), and the add-a-format steps omit the load-time
    schema every format must pass (`sprites/sprite_file_schema.py`), `sprite_toml.py`,
    `sprite_text.py` and `SpriteFactory.load_sprite_from_text`. Cited by `CLAUDE.md` (the
    sprites section) and by eight docstrings ("See LOADER_README.md": `sprites/animated.py`,
    `factory.py`, `bitmappy_sprite.py`).
  - `API_README.md`: current (every route, variable, limit and client flag checked) and the
    only full reference for the AI sprite API; `README.md` keeps a summary. Candidate to fold
    into a `docs/architecture/` page, or keep at the root.
- **Format the docs site in Material** (the owner, 2026-11-09: goes first, page by page, ahead of
  the scrub's reading pass). The pages stay markdown, written with Material's markdown
  conventions (admonitions, content tabs, titled and annotated code blocks, collapsible
  reference sections), and the theme's configuration turns on what is off (light/dark palette,
  code copy buttons, search suggestions, edit links, footer navigation, last-updated dates, a
  glossary of abbreviations). Material stays, with mkdocs pinned below 2.0. Plan:
  `plans/2026-11-09-docs-material-formatting.md`.
- **Smaller docs items left from #145** (2026-11-09):
  - Done (2026-11-10, `docs/material-formatting`): `docs/index.md` said the engine "aims to
    support 20-25FPS minimum games on Raspberry Pi", while the requirements page's minimum is a
    typical p99 under 16.7 ms (60 FPS). index.md now follows the requirements page (60 FPS; the
    Pi 5 runs every game, the Pi 4 all but Brave Adventurer, which fits 30 FPS there). The owner
    may still choose the other wording.
  - Done (2026-11-10): the event system diagrams' click links (`js/mermaid-config.js` sets
    Mermaid's `loose` security level so they work under Material): all 74 `click` lines reach the
    built page, and their 8 targets on pyga.me answer 200.
  - Done (2026-11-10), without a browser: every docs build checks the three explorers' built
    pages (requirements, replay performance, code complexity) hold their explorer and that every
    local script, stylesheet and `data-source` they name is a file of the site
    (`scripts/mkdocs_hooks.py` `missing_explorer_files`, `tests/test_mkdocs_hooks_browser_games.py`).
    The explorers' JavaScript itself still has no automated test (the browser test under
    Performance and pacing).
  - The requirements page and its claude.ai doc copy are re-measured later (under Performance and
    pacing).
- **Move the docs site to Zensical** (the owner, 2026-11-09: later, after the Material
  formatting). Material for MkDocs reaches end of life on 2027-05-05; Zensical is its successor
  from the same team and reads the same markdown and configuration (`zensical.yml` is already
  named for it, `mkdocs.yml` a link to it). Before moving, check that Zensical supports every
  plugin the site uses (mkdocstrings, gen-files, macros, section-index, autorefs, search) and the
  hook in `scripts/mkdocs_hooks.py` (the complexity and performance generation, the caches it
  clears), then drop the `mkdocs<2.0` pin and the link, and update `CLAUDE.md`'s documentation
  note and `tests/test_workspace_config.py`'s link test. The plan, written 2026-11-13 after a
  trial build (hooks, gen-files and `gh-deploy` unsupported, page dates only planned, no strict
  mode): `plans/2026-11-13-zensical-migration.md`. Not started (the owner, 2026-11-13).

## Raspberry Pi speedups (user request, 2026-11-04)

Try each on the Pi 4 with and without, a few runs apiece, one change at a time:
`nox -s replay-metrics -- --allow-dirty --force` writes to the pending file, so trials are never
published. Adopt what helps through `ansible/raspberry_pi_runner.yml`, and note when: an adopted
change moves the Pi's line on the Performance page. As found 2026-11-04 unless marked.

Engine time (today's rows):

- **OpenBLAS.** `numpy` has no BLAS here (`show_config`). Needs `libopenblas-dev` and `pkg-config`,
  and a rebuild past uv's cached `numpy`. Expected to do little: no linear algebra found in shipped
  code.
- **CPython's JIT: `PYTHON_JIT=1`.** Ubuntu's 3.14 has it built in but off
  (`--enable-experimental-jit=yes-off`). The cheapest trial here.
- **uv's managed Python** against Ubuntu's: the venv uses `/usr/bin/python3.14`, while CI's
  `install-deps-posix` installs uv's.
- **CPU governor and power profile.** Now `ondemand` and `balanced`; try `performance`. May help the
  slowest frames more than the medians, as the clock ramps less.
- **`pygame-ce` and SDL built for the Cortex-A72** (`-mcpu=cortex-a72`), not the generic ARM wheel. Most
  work to keep up; only if the profile points there.
- **Garbage collection pauses.** Single slow frames (Drawing Fire: p99 6.8 ms, max 48 ms). Unconfirmed:
  check the frame heatmap first, then try `gc.freeze()` after loading.
- **Cooling and clocks.** A heatsink or fan if `vcgencmd get_throttled` reports throttling under a
  run. Overclocking last: it needs cooling, and the machine stops being a stock Pi 4.

Driver time (needs present timing, `plans/2026-11-04-raspberry-pi-ci-runner.md`):

- **SDL's render driver:** `SDL_RENDER_DRIVER` of `opengles2`, `opengl` and `software`, as the engine
  asks for `SCALED`, which uses a renderer.
- **Video path:** the desktop's `wayland`, against `x11`, fullscreen, and `kmsdrm` with no compositor
  (a one-off from a console: the desktop stays).

Loading and memory:

- **USB 3 SSD** against the SD card, for start-up and asset loading (the runner plan's storage decision).
- **Background services and `vm.swappiness`** (60 now): fewer services, less swapping onto the card.

## The Raspberry Pi OS Pi's memory cgroup (the owner, 2026-11-16)

- [ ] **Decide whether to enable the memory cgroup on Raspberry Pi OS.** Its firmware boots the
  kernel with `cgroup_disable=memory` (in its own boot arguments, ahead of `cmdline.txt`'s: read
  2026-11-16 on `raspberry-pi-5-16gb-raspberry-pi-os`; not read on
  `raspberry-pi-5-8gb-raspberry-pi-os`, added 2026-11-21), so the runner's `MemoryMax=2G` and
  `MemorySwapMax=0` are written and not enforced there; the Ubuntu Pis enforce them. Left alone
  for now (the owner: "Leave boot arguments alone but make a todo"). It matters only once a Pi's
  CircleCI job is switched on: no workflow runs one, and the push-time measuring logs in over SSH,
  outside the runner's service. To enable it, append `cgroup_memory=1 cgroup_enable=memory` to
  `/boot/firmware/cmdline.txt` (https://docs.k3s.io/installation/requirements, Raspberry Pi), a
  reboot applying it, and have a play check every Pi's `/sys/fs/cgroup/cgroup.controllers` holds
  `memory`. Details: plans/2026-11-04-raspberry-pi-ci-runner.md, "The first Raspberry Pi OS Pi".

## HDMI audio on Raspberry Pi OS (the owner, 2026-11-20)

- [ ] **Test the HDMI audio procedure on Raspberry Pi OS before publishing OS-specific steps.**
  The `raspberry_pi_audio` role (plans/2026-11-04-raspberry-pi-ci-runner.md, "HDMI audio on the
  Ubuntu Pi 5s") is proven only on the Ubuntu Pi 5s and refuses any other OS. On
  `raspberry-pi-5-16gb-raspberry-pi-os`, record the release, desktop or Lite image, audio stack,
  card and sink discovery, HDMI0 and HDMI1 playback, hotplug behaviour, and the settings after a
  reboot (the owner's procedure, its "TODO: Raspberry Pi OS"). Then widen the role's OS check and
  set `raspberry_pi_hdmi_audio_volume_percent` on that host.

## Sprite color profiles and a glyph generator (the owner, 2026-11-16)

### Waiting for the next sprite format change (remind the owner then)

The owner asked (2026-11-23) to hold these until the sprite format changes for other reasons, and
to be reminded at that time:

- **Per-sprite lighting opt-in in the file.** Engine lighting (`plans/2026-11-23-engine-lighting.md`)
  starts with every animated sprite in a lit scene lit and a code-side opt-out; the alternative the
  owner saved is a key in the sprite file saying whether the sprite takes lighting.
  **Taken up (2026-11-24)** by `plans/2026-11-24-sprite-light-data.md`: `mode = "unlit"` in the
  file's `[lighting]` section, sprite format version 2, with heights, glow and shininess.


Being built: the approved master plan is `plans/2026-11-17-sprite-color-profiles.md`, on
`feature/sprite-color-profiles` (what ships first, the converter and the AI's tools, and in what
order). Part 1, sprites as text, is done (2026-11-17); what it left is in the master plan's
Follow-ups. This entry keeps the full tables it refers to.

Its own branch after `feature/zombies-aint-my-neighbors`. Decided in conversation:

- **Two separate settings: a profile (how many colors one sprite may use) and a color space
  (which colors exist).**
- **Profiles are counts only, named by era with "+": each sprite may use as many colors as the
  console's largest color table** (the owner: "Oh nice, I like that").
- **Every profile's count is per sprite, never a total** (the owner: "Make sure to clarify that the
  + variants are per-sprite, not total"). 16-bit+ lets each sprite use up to 256 colors of its
  own; two such sprites may use 512 different colors between them, and a scene has no limit on
  the colors on screen at once. The consoles capped the screen too (a NES showed at most 25
  colors at once, a SNES's sprites shared 128 slots); no profile models that.

  | Profile | The console gave a sprite | "+" gives it | Bits per pixel | Colors |
  |---|---|---|---|---|
  | 8-bit+ | 3 + transparent (one of 4 sprite palettes) | the NES's whole 64-entry master palette | 6 | 64: today's format |
  | 16-bit+ | 15 + transparent (one of 8 sprite palettes) | the SNES's whole 256-entry palette RAM | 8 | 256 |

  Neither console's sprites could reach that much, which is the "+": a NES sprite never used all
  64 master colors, and SNES sprites reached only the top half of palette RAM (palettes 8 to 15,
  128 entries; the bottom 128 were the backgrounds', all 256 only in its 256-color background
  modes). Rejected: the era's number as bits per pixel (16-bit+ would allow 65,536 per sprite,
  more than a 32x48 sprite has pixels, so no limit at all; and the NES was 2 bits per pixel, its
  "8-bit" the processor's word). Rejected: a "16-bit+ 64" profile for the Genesis (the owner:
  "Isn't 64 colors per sprite just 8-bit+?"; the count is the same, only the colors differ).
- **Strict profiles, below today's format** (the owner agreed to a 4-color profile, then to its
  name and the 16-color one, 2026-11-16: "All of it, love it"). No "+" is the console's real budget
  for one sprite, "+" its largest color table, each per sprite, as above:

  | Profile | Colors per sprite | Bits per pixel | The real budget of |
  |---|---|---|---|
  | 8-bit | 4 (3 + transparent) | 2 | the NES and the Game Boy |
  | 16-bit | 16 (15 + transparent) | 4 | the SNES and the Genesis (every Zombies sprite today) |

  The mono color spaces need the 4-color profile: `8-bit+ · 2-bit mono` would allow 64 colors
  chosen from 4 shades, so the profile would limit nothing.
- **Direct-color profiles: High Color and True Color** (the owner agreed, 2026-11-16). Era names
  cover the palette years, where the era defined what a sprite got; established color-depth names
  cover the direct-color years, where the depth is the whole story.

  | Profile | Colors per sprite | Bits per pixel | Era |
  |---|---|---|---|
  | High Color | 32,768 | 15 | the PlayStation's and Saturn's direct-color sprites |
  | True Color | no budget | 24 | the N64 onward; how every existing file reads |

  High Color is the 15-bit flavor (32,768), not the 16-bit one (65,536, 6 bits of green): its
  description says so. It barely limits anything (more than a sprite has pixels until about
  181x181). It fits the glyph list: past the single-cell glyphs the list continues into
  double-width printable characters (the owner, 2026-11-23, below), well over 32,768 of them. True Color is no `profile` key, or `profile = "true-color"` written out; both read alike.
  Rejected: "32-bit+" (PCs read "32-bit color" as RGB with alpha; the PlayStation's and Saturn's
  sprites were 15-bit, their "32-bit" the processor), a "24-bit" profile (no console era had the
  name, and "24-bit RGB" is already the full-color color space), and a strict "32-bit" (their
  largest indexed mode, 256, is 16-bit+'s count; 16-bit+'s description says it is also those
  consoles' 256-color sprites).
- **Color spaces: a bit depth ("N-bit RGB") or a named fixed palette.** Off means 32-bit RGBA
  (below), as today. The NES's needs the named kind: its 54 colors were a hand-picked list, not a
  grid of levels (`color/resources/nes.palette` holds 55).
- **Alpha** (the owner agreed both rules, 2026-11-16):
  1. Each distinct color with its alpha is one entry of a profile's budget, as the file already
     stores it: a half-transparent red and a solid red are two of 8-bit+'s 64. The magenta key
     counts too, as the consoles counted their transparent slot (8-bit is exactly 4 entries).
  2. Only 32-bit RGBA has partial alpha; every other color space is on/off (the magenta key), as
     the consoles were until the N64: the NES, Game Boy and Genesis had one transparent slot, the
     SNES blended whole layers ("color math"), the PlayStation and Saturn whole sprites by a few
     fixed modes.

  | Color space | Colors | Alpha | Use |
  |---|---|---|---|
  | 32-bit RGBA | any | any (0 to 255) | the default, no `color_space` key |
  | 24-bit RGB | any | on/off | full color the console way: solid or invisible |

  32-bit RGBA is the owner's ("we should consider adding 32bit RGBA in that case, yes?"). The
  default must allow partial alpha: of 104 sprite files, Bitmappy's `toadstool.toml` has 14
  colors at alpha 137 or 128 (counted 2026-11-16). "32-bit" belongs here, with "RGBA" spelled out,
  rather than in a profile's name.
  - 9-bit RGB: the Genesis's 512 (3 bits a channel, 8 levels). Its levels weren't evenly spaced
    (a non-linear output stage), so snap to a published measured table, credited, not to even
    steps. Its shadow and highlight mode (half a step darker or brighter, about 1,500 colors on
    screen) would be another color space name, never a third setting.
  - 15-bit RGB: the SNES's 32,768 (5 bits a channel, 32 levels).
  - Mono: one hue at even brightness levels, named by bits like the RGB ones (the owner: "2-bit
    gray should probably be like... 4-mono or something"; "2-bit mono" matches "9-bit RGB", which
    names its bits, not its 512). 1-bit mono (2 shades: the original Mac, terminal screens), 2-bit
    mono (4: the Game Boy), 4-bit mono (16: grayscale LCDs and Macs). Plain mono is even grays
    (the Game Boy Pocket's look); a tint is a named palette of particular colors, like the NES's,
    never a third setting: a Game Boy green from the commonly cited emulator values (`#0f380f` dark
    to `#9bbc0f` light; credit the source used), an amber terminal, a green phosphor.
  - Also agreed (the owner, 2026-11-16: "All of it, love it"): 6-bit RGB (64: the Master System,
    the PC's EGA), 12-bit RGB (4,096: the Amiga, Game Gear, Neo Geo), and named palettes for the
    C64's 16, the CGA's 4-color sets, the ZX Spectrum's 15 and the web-safe 216. Community
    palettes too (DawnBringer's DB16 and DB32, Endesga 32 and 64, Sweetie 16, PICO-8's 16;
    collected on Lospec), each only after its author's license is checked, recorded and credited
    in its palette file.
- **The notation.** For people (menus, descriptions, docs): `profile · color space`, the color
  space left out when it's full color.

  | Written | Colors per sprite | Chosen from | Matches |
  |---|---|---|---|
  | `8-bit+` | 64 | any (32-bit RGBA) | |
  | `8-bit+ · NES palette` | 64 | the NES's 54 | the NES, every color for every sprite |
  | `8-bit+ · 9-bit RGB` | 64 | 512 | the Genesis's whole 64-entry palette |
  | `16-bit+` | 256 | any (32-bit RGBA) | |
  | `16-bit+ · 15-bit RGB` | 256 | 32,768 | the SNES's whole palette RAM |
  | `High Color` | 32,768 | any (32-bit RGBA) | |
  | `High Color · 15-bit RGB` | 32,768 | 32,768 | the PlayStation's and Saturn's sprites |
  | `True Color` | no budget | any color, any alpha (32-bit RGBA) | today's default |
  | `True Color · 24-bit RGB` | no budget | any color, alpha on/off | |

  8-bit+'s description says it is also the Genesis's whole palette, so Genesis-minded artists
  aren't steered to 16-bit+. In a sprite file, two plain keys, neither parsed out of the other:
  `profile = "8-bit+"` and `color_space = "rgb9"` (or `"nes"`, `"rgb15"`) in `[sprite]`. No
  `profile` means no budget and no `color_space` means full color, which is how every existing
  file reads today, so none changes. Console names (NES, SNES, Genesis) are trademarks: use them
  in descriptions ("like the Genesis"), not as profile names.
- **One format, a longer glyph list, not a second format** (the owner: "keep the current format,
  but clamp on the glyph map but make it a robust generator that returns printable characters in a
  savory order"; and 2026-11-23: "Rather than 2-characters we can use 2-byte unicode printable
  characters. This would not require a format change"). Readers already take any character: `zap.toml` with three glyphs swapped for
  `#`, `é`, `Ŧ` loaded pixel for pixel identical (2026-11-16). Only the writers stop at
  `SPRITE_GLYPHS`' 64 (Bitmappy's save raises above it, `bitmappy_sprite.py:555`). Rejected: a
  hex-pair format (an extra reader and writer and conversions, rows twice as wide, still 256).
  One character is always one pixel, whatever its width, so no count of colors needs a second
  format: past the single-cell glyphs come double-width ones (2026-11-23). A sprite can never use
  more colors than it has pixels, which bounds True Color too. PNG stays an import, not a fallback.
- **The generator's rules:**
  - The first 64 are `SPRITE_GLYPHS` in its order, so every writer's output today is unchanged
    and a re-save changes nothing in git. "Core glyphs" in code and docs; possibly "the Crayon Box"
    as 8-bit+'s friendly name (64, the big crayon box; not the brand name).
  - Then a savory order, every tier free of lookalikes of anything earlier (Cyrillic `а о р с х`,
    Greek `Α Β Ο`, from Unicode's `confusables.txt`, credited), so the glyphs stay highly
    differentiated (the owner, 2026-11-23, of what the AI may write: "Accented characters, highly
    differentiated multi-byte characters"):
    1. the rest of safe ASCII punctuation, all 27 marks (91 glyphs in ASCII);
    2. accented Latin grouped by base letter (`à á â ä`), Latin-1 and Latin Extended A/B;
    3. Greek and Cyrillic;
    4. other single-cell printable letters and symbols that read apart;
    5. then double-width printable characters (CJK ideographs, Hangul syllables), so a sprite
       meets one only after every single-cell glyph is used, past about a thousand colors, where
       nobody reads rows by eye (a row holding one misaligns in a terminal or a diff).
  - Every glyph is a printable character, left to right, not a combining mark, unchanged by NFKC
    (which drops the CJK compatibility ideographs), and not `"`, `\`, `'`, whitespace or a control
    character. Width: tiers 1 to 4 are one cell in Western terminals, ambiguous width included
    (the owner, 2026-11-23: `à é ö ü ß ø` are in, though some East Asian terminals draw them two
    cells wide); tier 5 is wide on purpose. Counted 2026-11-16 (Python 3.14, Unicode 16): 91 in
    ASCII, 429 with Latin-1 and Latin Extended A/B (16-bit+ fits in characters every common font
    has), about 24,000 single-cell in all; the double-width tier adds over 30,000 more.
  - **One list, `SPRITE_GLYPHS`** (the owner, 2026-11-23): it becomes the long list, its first 64
    unchanged; every caller that treats its length as 64 changes to say which limit it means (the
    core 64, a profile's budget, or the list).
  - **How a writer assigns glyphs** (the designer's call, 2026-11-23, open to the owner): a color
    that already has a glyph keeps it through a re-save or a conversion (merges keep the
    survivor's, as the converter plan says); a new color takes the first unused glyph in list
    order; a brand-new sprite gives its most-used colors the earliest glyphs. Diffs stay small and
    the busiest parts of the art use the most readable characters.
  - **The key glyph is `█`** (the owner, 2026-11-23: "I think it's the square block not the
    period"): the transparency key, magenta (255, 0, 255), is `█` (U+2588), the engine's
    `TRANSPARENCY_KEY_GLYPH` (`sprites/animated.py`), which ANIMATION_README.md calls reserved and
    preferred; a save already assigns it when a palette has no magenta glyph. Shipped sprites
    disagree today (counted 2026-11-23: 67 use `.`, 17 `█`, 11 `0`, 5 `@`, about a dozen other
    letters and digits, 18 have no magenta); the Mascot demo's 33 owls move to `█` on
    feature/mascot-demo. To do (the owner, 2026-11-23: "for our internal sprites I do want to clean
    those files up"): the rest of the shipped sprites' files are rewritten to `█` (a glyph rename,
    pixels unchanged), a repository check
    refuses any other glyph for magenta, and ANIMATION_README.md stops offering `.` as an
    alternative ("mapped to `█` or `.`").
  - **Normalize the key glyph on load, never in the file** (the owner, 2026-11-23: "remap that
    character for any sprite read (leave the original file alone) but (255, 0, 255) is special.
    Maybe swap the character(s) in memory on load and that way there's a normalized representation
    that the engine uses, but we don't mess with the sprite files"). This is for files the engine
    reads but does not own (a player's or another project's sprites, anything dragged into
    Bitmappy); our own shipped sprites are cleaned in the files themselves (the item above). When
    any sprite is read
    (`parse_sprite_toml`, and every path that builds frames from a file: compile, Bitmappy's load,
    the QuickLook preview's Swift parser too), whatever glyph the file maps to (255, 0, 255) becomes
    `█` in memory, rows and color table together. If the file uses `█` for some other color, the
    two glyphs swap, so no color is lost. The engine then only ever sees `█` as the key. The file
    on disk is never rewritten by reading it. Open questions for the owner when this is built:
    what a save writes (the normalized `█`, which changes a legacy file the first time it is
    saved, or the file's original glyph, which needs the load to remember the swap); how
    `tests/test_workspace_sprite_files.py`'s save-keeps-the-parsed-document check reads it; and
    whether alpha-0 colors other than magenta count as the key (today only magenta is special).
    Tests: a file keying magenta with `.`, `0` or `@`, and one using `█` for another color, all load
    to the same normalized frames with pixels unchanged, and the files stay byte-identical.
  - **Built in chunks by several generators, stitched together** (the owner, 2026-11-23: "make a
    couple of glyph generators for the various included ranges that generates the glyph list in
    chunks and stitches the final list together. The original static list stays static"). The
    core 64 stay a static literal; each later tier is a generator over its own explicit, frozen
    code-point ranges and exclusion lists, and `SPRITE_GLYPHS` is the core followed by each
    chunk in tier order. The designer's conditions, so the old import-time helper's faults do not
    return:
    - The generators are pure arithmetic over the frozen ranges: they never ask Python's Unicode
      database at run time, since another Python's data (the browser's 3.14, a future 3.16) could
      change which characters pass, and one sprite would then save differently on two machines.
      The ranges and exclusions are derived once by a dev script that does use the Unicode data,
      and a test proves every generated glyph still meets every rule.
    - Nothing is built at import: the list is built on first use and cached (the old helper walked
      every code point at import, about 90 ms).
    - Appending is the only change ever allowed (a new chunk, or a range extended at its end), so
      no existing file's glyphs change.
  - Clamped by profile: more colors than the profile or the list allows raises, naming both.
- **A bug it fixes: Bitmappy's terminal preview gives two colors one glyph above 64.**
  `_build_color_to_glyph_map` (`src/apps/bitmappy/src/bitmappy/pixel_ops.py:264`) picks
  `SPRITE_GLYPHS[char_index % len(SPRITE_GLYPHS)]`: reproduced 2026-11-16, 65 colors gave
  `(0,0,0)` and `(64,0,0)` both `.`, so `sprite_inspection.py`'s preview draws one in the other's
  color (preview only: saving refuses above 64). The test gap: nothing renders a preview with more
  colors than glyphs; write that test first. Sweep the same assignment at `animated.py:2037`,
  `bitmappy_sprite.py:709` and `toml_processing.py:828` (not checked yet) and move all of them to
  the generator.
- **Palette features: what the indexed format makes cheap.** A sprite file's pixels are glyphs and
  its `[colors]` map says what each means, so changing the map recolors the art. In order of
  value (my recommendation; the owner agreed to record them, 2026-11-16, order not decided):
  1. Palette swaps: one drawing, many color maps (the NES's enemy variants). For Zombies, one
     lawn-zombie drawing as green, gray and glowing zombies, or each neighbor's zombie keeping
     their shirt, with no new art and the sprite kit building variants. Drawing Fire's
     `recolor_surface` (its swatch schemes) does a version for one game: the engine's swap becomes
     the one shared path and Drawing Fire moves onto it, so the two don't drift.
  2. Color cycling: a range of colors rotates over time while the pixels stay put (16-bit
     waterfalls, fire, lava, signs). For Zombies, the TV's glow or the laser's shimmer.
  3. Palette fades and flashes: a fade steps each color down its color space's levels (the NES's
     way); a hit flash swaps to an all-white map for a frame.

## Engine lighting follow-ups (plans/2026-11-23-engine-lighting.md)

- **What is left of the flying-firefly jitter after the light pools** (the light pool cache,
  2026-11-25; its report in the lighting core's records). The floor light is lit from light pools
  (`glitchygames.lighting.pools`, `--forest-light-pools floor`): with one flying firefly at
  1920x1080, frames over budget fell from 21% to 2.6%, each over by about 2.5 ms. The rest is the
  other lit sprites missing the lit-frame cache at each throb level while a firefly flies (about
  1,000 misses in 288 frames), coinciding with a floor relight. Options, ranked:
  - **Pool every lit sprite, with a reach measured on a surface facing the light.** Measured with
    the floor's settings: no frame over budget (0.0%, as standing), and the owl's lit side follows
    the firefly exactly instead of stepping up to 36 screen pixels. But the floor's reach is where
    the light on a surface facing the viewer falls to the cutoff, and an upright sprite facing the
    light takes several times that there: up to 66 levels darker than keyed lighting where a pool
    fades. A reach on a surface facing the light (the inverse square, not its cube) is about twice
    as far (329 native pixels for the brightest firefly), so a pool four times the size (about
    10 MB each in float64; float32 halves it): the byte budget and the cost need measuring first.
  - **The bell-curve falloff's cutoff** (5.3b): sprites beyond three radii keep their key while
    the light moves; about a third of the non-floor relights.
  - **Finer position steps for the owl's key** (`LightSteps`: 256 angle steps and 16 bands per
    doubling make its stepping about a quarter, near 9 screen pixels) at about four times the
    owl's relights while a firefly flies, each about 0.9 ms.
- **A water puddle that mirrors whatever walks over it** (the owner, 2026-11-24: "With our physics
  and work there build a puddle of water that can show a mirror of whatever is walking over top of
  it"). A puddle is a game object (a sprite, per the every-object-is-a-sprite rule) whose surface
  shows the sprites standing on or above it, upside down. What it would build on, and what it needs:
  - **The reflection:** each sprite over the puddle drawn flipped top to bottom, its feet at the
    puddle's surface line, clipped to the puddle's shape, and dimmed and tinted toward the water's
    color. The engine owns horizontal mirroring (`AnimatedSprite.mirrored`, applied when the image
    is built); a vertical flip is a new look option of the same kind, or the puddle draws it.
  - **Lit like everything else:** the reflected sprite is the lit frame (the pre-repaint lighting
    step, so it matches what is drawn above it), and the water's own surface can take the lighting
    stages: a flat-plate height with a ripple height field gives normals, so a torch makes a
    highlight on the water and the reflection follows it.
  - **Ripples from the physics:** a sprite stepping into or moving over the puddle disturbs it (its
    speed from the physics body); the ripples distort the reflection (rows shifted sideways by the
    ripple's slope) and fade. Ripple state is gameplay-visible art, so it advances from served time
    (`dt`) and named random streams, never the wall clock, so replays draw it the same.
  - **Order and cost:** the reflection is drawn after the sprites move and before the repaint (the
    lighting step's place in the frame), only for sprites whose rect overlaps the puddle, and cached
    while nothing over it changes, like the lit-frame cache.
  - **Replays:** the reflection is drawn, not state: recordings compare rects and visibility, so it
    changes no golden; a test checks the drawn pixels instead.
  - **First home:** the Mascot demo's lit scene (sub-plan 3 of the lighting plan): an owl walking
    and flying over a puddle under a moving light.
- **Presentation options a replay viewer can choose** (found 2026-11-24 by the forest's Task 4
  review; lighting master plan 5.8b). A replay applies the recorded options, so a viewer can't switch
  a presentation knob (the Mascot demo's `--forest-floor-light`) when watching a recording: the
  per-machine fidelity knob is unusable where it matters most (bundled demos, Arcade tiles, Pi
  playback). Recordings are unaffected either way, so this is a to-do, not a defect. The change:
  - options marked presentation (an engine helper such as `add_presentation_argument`, or a per-scene
    `PRESENTATION_OPTIONS` the engine gathers, so the engine never names a member's option; precedent:
    `--sound-cache` in `REPLAY_LOCAL_OPTIONS`, `replay/driver.py:379`);
  - the replay's recorded-options loop (`replay/driver.py` around :3091) and inner games
    (`inner_game.py`) take presentation options from the viewer, not the recording, which still
    stores them for diagnosis;
  - recorded toggles (the demo's F key) still fire: decide whether the toggle stays relative or a
    pinned option ignores its recorded toggles;
  - the invariant: `glitchygames verify` (or a shared check) replays every golden and bundled demo
    with each presentation option at each value and requires no divergence, so a gameplay option
    mislabeled as presentation is caught.
- **Light key frames in sprite files** (the owner, 2026-11-25: designed, built "eventually"): the sprite
  light-data plan's 2.9d: `[animation.frame.lighting]` glyph = level per key frame, frames between
  computed once at load, `keyframe_blend` (`linear`, `hold`) and `keyframe_rounding` (`nearest`, `up`,
  `down`, `earlier`, `later`); the file's key frames sit below game logic's `set_level` (its 2.9c).
- **A level's lighting in its scene or map file** (the owner, 2026-11-25, the sprite light-data
  plan's 10b question 5: "Agree"). The scene's ambient and `brightness_scale` live in the scene's code
  (`LightSet`) for now; when the engine gets map or scene files (the tilemap plan's map file kind), they
  move there (for example a `[lighting.ambient]` table), so a level's lighting ships with its map.
  Per-sprite `set_ambient` stays in code.
- **Light as a true physics source that can affect gameplay** (the owner, 2026-11-24: "a TODO that
  makes light a true physics source that can affect gameplay").
  - **Today:** lighting (`src/glitchygames/lighting/`) only draws: it changes a sprite's pixels just
    before the repaint, never `rect`, `visible` or any state, so recordings and goldens ignore it.
    Its math is floating point and its result lives in rendered frames.
  - **The idea:** light becomes a quantity the game can read and react to, beside temperature and
    wind in the physics plan (`plans/2026-11-24-physics-particles-and-fields.md`, approach D):
    - a light level per cell of the environment's integer grid, written by light sources (the
      firefly, the Zombies TVs, a lamp, the sun, glowing materials) and read by rules and agents;
    - gameplay that follows from it, emergent rather than scripted: moths and other creatures
      drawn to or fleeing light (agents), stealth (an enemy sees the player only where it is lit),
      plants growing toward light, ice melting faster under a warm light (with the temperature
      field), solar-charged machines, zombies that only wake in the dark, darkness hiding pickups.
  - **Determinism, the key constraint:** gameplay must replay identically on every platform, so the
    gameplay light level is never read from rendered pixels or the floating-point lighting model. It
    is its own integer quantity on the cell grid (the physics plan's rule for gameplay effects),
    computed from the same light sources: an integer falloff (a lookup table, as the dew point is)
    plus occlusion by solid cells if wanted. The drawn light and the gameplay light come from one
    source description (each light's position, color, intensity and reach), so they never disagree
    about where a light is; only their arithmetic differs.
  - **Recording:** gameplay outcomes that depend on light (a creature reaching the lamp, the player
    seen) are recorded as the physics plan's gameplay events.
  - **Order:** with the physics plan's cell grid (sub-plan 2) and its rules (sub-plan 3), after
    lights attached to sprites (lighting master plan 5.4). The Zombies TV item below is a likely
    first gameplay use (a dark yard where TVs light the way).
- **Zombies' TVs as true light sources** (the owner, 2026-11-24: "update the TVs in zombies to
  produce a true light source, maybe even make them the only (current) illumination in the game, and
  when they're completely burnt out, they show no light at all").
  - **Today:** each TV (`src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/tv.py`,
    `Tv`) shows static and spawns Lawn Zombies; zaps break it through intact, cracked, smashed and
    destroyed (3 hits a stage, master plan decision 19), and a destroyed TV smokes and spawns
    nothing. The yard is drawn as stored; nothing is lit.
  - **The idea:** each TV carries a point light from its screen, its glow the static's color,
    flickering with the static (quantized to a few levels, as the firefly's throb is, so the
    lit-frame cache fills once). The light weakens stage by stage (cracked, smashed) and goes out
    entirely when the TV is destroyed. Possibly the TVs are the yard's only light: a dark night
    yard where the player sees by the TVs' glow, so breaking TVs darkens the yard around them.
  - **What it needs from the lighting work:** lights attached to sprites (lighting master plan 5.4;
    one light per TV, following it), a dark ambient for the yard, the TV screen's pixels declared
    emissive (no sprite format change), and Zombies' sprites moved to unshaded storage (lighting
    master plan, sub-plan 5: "Zombies first: its rig already has the flat art"). Several lights at
    once: the cache and cost per light are measured in the forest's Task 6 first.
  - **Gameplay and replays:** lighting draws pixels, not state, so goldens are unaffected; if the
    dark yard hides zombies, that is a gameplay change for the owner to judge (it changes how the
    game plays, not what is recorded).
  - **Order:** after the forest proves lighting and after lights attached to sprites; with or after
    Zombies' move to unshaded sprites.
- **A budget for the lit sprites' scaled stores** (found 2026-11-24 by the core's Task 10, the
  Lighting debug panel). Each lit sprite keeps its lit frames as drawn, at its scale, for its
  current light key (`AnimatedSprite._lit_surface_cache`), with no budget, unlike `SHAPE_CACHE`
  (64 MiB) and `LIT_FRAME_CACHE` (128 MiB). In the Mascot demo's forest at 1728x972 (scale 6, mode
  B), 21 lit sprites held 24 entries, 7.46 MiB, already more than the two process caches together
  (2.85 and 0.21 MiB). It is emptied on every new light key, so it does not grow without limit,
  but it grows with the scale squared and the sprite count. The forest's Task 6 measures it per
  mode on the Mac and the Pi 5 (`plans/2026-11-24-engine-lighting-3-owl-forest-implementation.md`,
  Task 6 Step 3), and its Task 7 (keeping 8 light keys per sprite) would make it about 8 times as
  large, roughly 60 MiB in today's forest; decide then whether it needs a budget, or sharing
  across sprites of one compile at one scale.
- **Kelvin's fog as an environmental effect, not part of his sprite** (the owner, 2026-11-24:
  "Kelvin's fog is clipping outside of the sprite area - perhaps that should be an environmental
  physics affect that gets applied to the sprite, similar to how we are looking to handle lighting
  with the firefly demo? So the Kelvin sprite wouldn't contain the fog, the fog gets added as a
  physics emergent property due to how absolutely frigid Kelvin compared to the air around him").
  - **Today:** the fog is drawn into Kelvin's frames by his generator
    (`mascot_demo_art/owls/kelvin/owl.py`, `fog_plume` and `fog_noise`; the idle and emote frames
    age it per frame), so it is bounded by his frame and clips where the plume reaches past it.
  - **The idea:** Kelvin's art keeps only the owl. The fog comes from the environment: Kelvin has a
    temperature far below the air's, and the difference makes fog around him (condensing on the
    cold side, drifting, thinning with distance), the way the firefly's light comes from the scene
    and not from the lit sprite's file. It is then unbounded by his frame, follows him as he moves,
    trails behind him, and would react to the scene (wind, warmth near a light, a puddle freezing).
  - **What it would build on, and needs:** a per-sprite property the engine reads (a temperature,
    or a general "environment emitter" description beside the glow declarations, so no sprite
    format change); a particle or field effect drawn as sprites (every game object is a sprite),
    driven by served time (`dt`) and a named random stream so replays draw it the same; ordered in
    the frame like the lighting step (after movement, before the repaint), and lit by the scene's
    lights. The physics module (`src/glitchygames/physics/`) has bodies and behaviors but no fields
    or particles yet: the effect is the first user of either.
  - **Order:** after the forest and firefly part of lighting sub-plan 3
    (`plans/2026-11-24-engine-lighting-3-owl-forest.md`), whose per-frame environment pass (the
    firefly's light built from its position) is the same shape. Removing the fog from Kelvin's
    generator then changes his committed sprite file (its regeneration test is updated with it).

## Refresh-aware rendering and fixed simulation (the owner, 2026-11-17)

The owner's brief, verbatim: plans/2026-11-17-refresh-aware-rendering-and-fixed-simulation.md.
A to-do while two branches are in flight (the zombies PR and the color profiles branch). What
discussing it found and decided:

- **Measure one thing at a time** (the owner). First today's loop as it is, on the Pi (frame
  intervals at median, p95, p99 and p99.9, how often each frame spins, CPU use); then one change
  (for example sleeping instead of spinning), measured again under the same display and power
  settings. The kernel page-size comparison (the Raspberry Pi OS Pi's 16 KB pages, the Ubuntu Pis'
  4 KB) is a separate experiment, never mixed with a pacing change.
- **Today's engine (read 2026-11-17).** No refresh-rate query and no VSync request anywhere
  (`get_current_refresh_rate`, `vsync=`); no fixed timestep, accumulator or interpolation. One loop
  iteration is one frame is one step: scenes get one variable `dt` per frame (`Scene.dt_tick`).
  The pacer busy-waits by default: `--timer-backend auto` (`timing.py`) sleeps to just before each
  deadline and spins the rest, spinning whole waits where the OS delays sleeps. The brief says not
  to default to that on the Pi.
- **Why a fixed simulation is architectural, not local.** At 120 Hz frames over 60 Hz steps, half
  the frames run no step and an overloaded one runs several. The engine leans on frame = step:
  32 `dt_tick` implementations in the games, demos and Bitmappy (38 with the engine's) mix per-step
  and per-frame work; event dispatch hands each event to the scene in the frame it arrives, so a
  one-shot event on a frame with no step would act between steps; world sprites are positioned per
  frame (camera, culling, pixel snapping), and blending needs two copies of the world; every clock
  (game time, frame clock, tweens, shake, rumble, sound voices ending by played time) needs a
  per-step or per-frame answer; the Arcade drives inner games by the outer game's frames. The
  engine's rules shape it: time only through `src/glitchygames/clock.py` (not
  `time.perf_counter()`), and world sprites' `rect` the engine's alone.
- **Steps are the recorded unit; frames are only drawing (the owner's idea, 2026-11-17).** A
  recording stays a list of steps, each with its `dt`. Existing recordings replay as they are, each
  recorded frame one step of its recorded `dt`, drawn at any refresh rate by blending between steps,
  so the 19 golden replays and demos (8 goldens and 11 bundled demos, counted in
  `tests/workspace_expectations.py`, 2026-11-20) and the 4 golden-trace baselines
  (`tests/world/golden/`) keep their meaning and are
  never re-recorded for this. New live play steps at the fixed rate. One stepping path: live, the
  accumulator decides when to step; in a replay, the recording does. The game logic always replays
  at exactly the steps it was recorded with: re-stepping it at another rate changes outcomes
  (collisions land at other points, timers such as the zap's 0.25 s cooldown cross on other steps,
  random streams draw per step), so only drawing is resampled.
- **Drawing above the step rate:** positions and the camera blend between steps; a discrete change
  (a spawn, an animation frame, score) shows from the first frame after its step, not a middle one,
  which would add half a step of delay. Teleports and respawns reset both copies and draw as jumps.
- **Drawing below the step rate: nothing vanishes (the owner: "design a smarter algorithm that
  can't let something vanish ... do it at the end of the last frame").** Between frames the engine
  lists what happened since the last drawn one: sprites that appeared, sprites removed (their last
  image, position and layer), and marked states entered and left. Each frame draws the latest step,
  then, once each, every sprite that appeared and was removed unseen, at its last state, and every
  marked state entered and left unseen, in place of the current one; then the list is cleared, so
  nothing is ever more than one frame late and a slow device never piles them up. Drawing only:
  never game state, collisions, recordings or replays. Existence is guaranteed for every sprite;
  marked states (a hit flash, not an idle blink) are the game's opt-in. Skipped animation frames
  stay skipped. Example, 30 Hz frames over 60 Hz steps: a zap hits a zombie on step 1 (its struck
  flash) and it crumbles on step 2; the frame shows the zap at its last position and the zombie
  struck, once, rather than the zombie blinking out of existence.
- **Inputs:** read once per frame and handed to the first step after; below the step rate their
  timing is as coarse as the frames. Two presses within one step keep their order but not their
  timing inside it; a game needing finer timing (a rhythm game) chooses a faster step rate.
- **A cheaper first change, nothing architectural:** pace to the display's detected rate with
  variable `dt` as today (120 game steps a second at 120 Hz). Every contract stays and replays
  still serve their recorded `dt`; the cost is twice the game work and no smoothing of uneven
  frames. The measurements decide whether that alone fixes the hitching before the fixed
  simulation is paid for.
- **The pacer's wait also serves the AI** (2026-11-17): `--ai-stepping idle` services the AI's
  network during that wait instead of only at the frame's fixed point. Designed, with valid uses
  for `frame` and `idle`, in `plans/2026-11-17-sprite-color-profiles.md`, "Follow-ups"; built with
  this pacer work.

## World shake: presentation or gameplay (the owner, 2026-11-24)

A to-do: write a proper plan for the world shake. Found by the quantity inventory
(`.ledger/triage-tools/quantity-inventory/inventory.md`): the WORLD shake's intensity is
documented as a player setting, yet its offset moves recorded rects (`effects/shake.py:121,150,193`,
snapped into rects at `world.py:111-116`), and it is computed with `pow`/`exp`/`sin`/`cos`, whose
last bits can differ between macOS, Linux, Windows and the browser build. Under the owner's rule
(presentation versus gameplay, `plans/2026-11-23-engine-lighting.md` 5.8b) it must be one or the
other:

- **Presentation:** the shake moves only the view (the camera's draw offset), never a world
  sprite's rect; a player setting may scale or switch it off; recordings and replays identical
  with it on or off (the identical-recordings test).
- **Gameplay:** the shake is part of the world (hitboxes move with it); deterministic integer math
  (fixed point, no transcendental functions on the recorded path); no player switch, or a switch
  saved with the recording.

The plan answers which (possibly both: a gameplay quake and a presentation camera shake as two
effects), measures today's goldens and the camera-follow traces first, checks the SCREEN shake
and rumble against the same rule, and covers the follow-ups already listed in this file (the
misuse ordering above, traces holding the shake offset). The camera smoothing (`camera.py:459`)
and clockwork-keep's elevator easing share the transcendental-math risk and are planned with it
or beside it.

## Input and timing follow-ups from the friction fix (2026-11-24)

From `bugs/2026-11-24-friction-ignores-dt.md`'s sweep and the deadzone check (the deadzone itself
replays correctly: recordings save it and it is not replay-local; a test guards that):

- ~~**Transitions filter sticks with the default deadzone**~~ Fixed 2026-12-15: transitions no
  longer filter by value (see "A transition takes a joystick-layer trigger's half-way point for
  rest" under Input).
- **`gamepad_choice.py:50` builds a bare `ActionMap()`,** ignoring the options (the deadzone among
  them).
- **Frame-counting gameplay:** PaddleSlap's `BALL_COLLISION_COOLDOWN_FRAMES` counts frames, so the
  cooldown is shorter at 120 Hz. Moves to ticks with the simulation tick (physics plan 3.7).
- **Two 60 Hz constants:** `camera.REFERENCE_FPS` and `physics/behaviors.py`'s
  `REFERENCE_FRAMES_PER_SECOND`; both go when the simulation tick lands (physics plan 3.7).

## The pre-push gate runs pytest with stdout/stderr capture on (the owner, 2026-11-25)

The owner's shell exports `PYTEST_ADDOPTS` with `-s` (capture off), and pytest runs launched from
it inherit that, so a test that only passes without capture looks green locally and fails in CI
(which captures). Seven mascot-demo-art tests did exactly that: their helper redirected
`sys.stderr` and pytest's live logging overwrote the redirect (fixed with `capsys`; the class is
guarded by `tests/test_stream_redirect_source_guard.py`). To-do: the pre-push gate (and any nox
session the gate runs) clears `-s`/`--capture=no` from the inherited `PYTEST_ADDOPTS`, or sets
`--capture=fd` explicitly, so it always tests the way CI does; document it beside the gate, and
prove it with a planted capture-dependent test that fails the gate. Memory:
`local-pytest-addopts-turns-capture-off`.

## One TOML writer: tomlkit (the owner, 2026-11-25)

The owner: "I think we should also eventually migrate sound and saved state - basically use one
kit for writing toml everywhere - one dependency." Every TOML the engine writes goes through
`tomlkit`, which keeps comments, blank lines and ordering by editing a document rather than
dumping a dict (the owner: "We should retain comments in our writes"). Reading stays on the
standard library's `tomllib`. In order:

1. **Sprites first (done, 2026-11-25):** one sprite writer, `write_sprite_toml(*, data,
   original_text=None)` (`sprites/sprite_toml.py`, whose docstring holds the rules). A new file
   (no `original_text`) is today's engine layout, byte for byte: every actual sprite file but the
   header-less `colors.toml` is its parsed document's new-file text, comment lines left out
   (`tests/test_workspace_sprite_files.py`). A save over an existing file edits that file's text
   as a tomlkit document and changes only what changed, so comments, blank lines and order
   survive and an unchanged document saves byte for byte. A loaded `AnimatedSprite` saved to a new
   file keeps its loaded text's comments too (the owner, 2026-11-25; one text per compile, shared
   by its sprites); over another file, that file's comments win; a one-line edit of every actual sprite
   file changes that one line. `AnimatedSprite.save` passes the replaced file's text
   (`sprite_toml.text_to_save_over`), and `BitmappySprite`'s save is `AnimatedSprite.save` of the
   sprite it loaded (bugs/2026-11-25-bitmappy-sprite-load-leaves-pixels-empty.md); QuickLook's `player` and `soldier` goldens left the writer
   round-trip known-failure list. Report:
   `.superpowers/sdd/2026-11-23-engine-lighting-1-core/tomlkit-writer-report.md`.
2. **Then every other TOML the project writes** (surveyed 2026-11-25), so `tomli_w` leaves the
   dependencies and every write keeps comments:
   - **sound files:** `replay/tools/sound_tools.py:230` (the version 1 migration; now
     `tomlkit.dumps` of a dict, so comments are not kept yet);
   - **saved state:** `state/serializers.py:115` (now `tomlkit.dumps` of a dict);
   - **text-editing scripts:** `scripts/audit_hitboxes.py:386` (`insert_hitbox_into_toml`, string
     insertion into sprite files): an edit through tomlkit instead;
   - **the browser bundle's config:** `scripts/build_browser_bundle.py:877` (`pyscript.toml`,
     generated text);
   - **sprite text passed through as written:** Bitmappy's AI temp files and saves
     (`bitmappy/ai_manager.py:1021`, `bitmappy/file_io.py:382`), the AI console's generated sprites
     (`ai_console.py:1100`), the API's sprite requests (`api/client.py:486`,
     `api/sprite_requests.py:178`). These write text produced elsewhere (the writer or a model);
     they follow once that text comes from the one writer, and model text is normalized through it
     before it is saved;
   - **the generators** (`mascot_demo_art/owl_sprite.py:481`, Zombies' `art/build.py:96`) call
     `write_sprite_toml` for a new file, so they followed step 1 unchanged.

## Code quality

- **Browser code paths: what the static guard leaves to run-time gates** (2026-12-08, the
  browser path sweep on feature/bitmappy-controller-layers). `tests/test_build_browser_bundle.py`
  `TestBrowserCodePaths` reads every module that loads with what a page imports and fails on a
  desktop-only import (httpx2, an engine subpackage the bundle leaves out) and on any thread or
  process start not listed with its gate (`BROWSER_UNREACHED_STARTS`). Open:
  - Imports inside functions are not followed, so lazily imported desktop paths rest on their
    gates alone. Each, with its gate (followed to a fixed point by the 2026-12-08 review):
    - The AI console (`ai_console.py`): its thread (1055), `glitchygames.ai.local_service`
      (1060, httpx2), `glitchygames.services` (1061-1062, left out of the bundle), and through
      `saved_sprites.save_sprite` `glitchygames.api.client` (left out). The console exists only
      with an AI link (`game_engine.py` `_host_sources`, `self.ai_link is None`), and Lucid
      Circuit is unavailable on emscripten.
    - The font download session (`fonts/session.py` 249, its `ThreadPoolExecutor`): font
      downloads are unavailable on emscripten (`loader._reason_there_is_no_session`).
    - `replay/tools/traces.py` 389 -> `replay/tools/golden_traces` -> `glitchygames.testing.keys`
      (left out): `--record-golden-trace` only, a tool option no page passes.
    - `replay/tools/font_cache_tools.py` 396 -> `glitchygames.fonts.fetch` (httpx2): the
      font-cache fill tools only.
    Done in part (2026-12-08): `test_every_browser_game_starts_no_thread_or_process_on_a_page`
    runs each browser game on the browser's platform, faked before the game's import, through
    `start_async` for 10 ticks, every start API the static guard lists made to fail
    (`BROWSER_STARTER_CALLS` proves each is refused; it found `print_system_info`'s `uname -p`,
    now skipped on a page). Open: it covers only a start with the page's default arguments and no
    input, so paths behind a player's action (the AI console, a font Download, Load and Save) rest
    on their gates; a scripted input per game would reach them. It also skips boot.py's install
    steps (clipboard, user files, disk-save observer, font client, Masterhub bridge, frame
    probe), which need Pyodide's js module; a stand-in `js` module would let it run them.
  - Done (2026-12-08): the six starts once kept off a page only by what Pyodide lacks
    (`build_info._git_output`, `machine_state._tool_output`, ControllerAudio's three players,
    `VoiceAssistant.start_listening`, which tells the player, with
    `stop_listening_and_respond` as a backstop) now check `browser_platform.in_browser()` first.
  - Done (2026-12-08): every standard-library read of the processor, which asks `uname -p` in a
    child process, is skipped on a page: `print_system_info`, `replay/processing.py`
    `machine_description` and `machine_state`'s other-systems branch. Not gated:
    `src/glitchygames/testing/text_metrics.py` (`platform.platform()`), as no bundle ships
    `glitchygames.testing`.
  - A `threading.Thread` subclass started by `.start()` is not seen by the scan.
  - Done (2026-12-08): the font loader invariant (`tests/fonts/test_font_loader.py`) uses
    `tests/ast_scanning.py`'s `import_closure`, so one walker remains.
- **Four scripts still start their children themselves** (2026-11-22, the launcher fix,
  bugs/2026-11-20-process-stop-tests-failed-under-load.md). `scripts/audio_glitch_probe.py`,
  `scripts/build_browser_bundle.py` (two) and `scripts/generate_sbom.py` call `subprocess.run`, so
  Ctrl-C leaves their child killed and unreaped. Move each to `process.run_command` and drop its
  allowance in `tests/test_child_launches_go_through_process.py`, which fails until the allowance
  goes.
- **The replay silencer stops every channel once, so a live voice's queued chunk can play under
  it** (found 2026-11-19 with the harness's mixer leak, tests/harness.py `silence_every_channel`).
  pygame starts a channel's queued sound the moment the channel is halted, so one stop leaves a
  streamed sound's next chunk playing; the engine stops a live voice twice for that reason
  (`audio/live.py` `stop_now`, `audio/voices.py`). `replay/silence.py` (rebuild and fast-forward)
  calls `pygame.mixer.stop()` once, which may let a live sound's chunk be heard during a silent
  rebuild. Not reproduced: reproduce it with a live voice playing at a rebuild, then stop twice
  there too, and sweep `audio/voices.py`'s single `channel.stop()` calls for channels a live voice
  can hold.
- **Bitmappy's AI sprites load from text, not a temp file** (shared sprite frames review,
  2026-11-19). `ai_manager._detect_and_load_ai_sprite` writes the model's TOML to a temp file and
  loads it with `SpriteFactory.load_sprite`; `load_sprite_from_text` gives the same sprite and
  check from the text itself. A content check without a load is `sprite_toml.analyze_sprite_content`
  with `is_one_sprite` (pygame-free); `SpriteFactory._analyze_file` only wraps it for a file.
- **The sprite memory bug record lacks the CI headroom after the fix** (the owner's call,
  2026-11-20). `bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md`'s "Measured" line has
  only the zombies pair (683 against 1353 MiB). After #220, CI peaked at 1248 MiB (machine 0) and
  1154 MiB (machine 1) against the 1750 MiB limit then, and the heaviest test
  (`test_every_recording_replays_inside_an_inner_game.py`) peaked at 238.5 MiB. Record them as
  measured before #230, which moved the limit to 1500 MiB and changed how each machine collects
  its tests.
- **A plan run's decisions go into its plan file when the run finishes** (the owner's call,
  2026-11-20). The superpowers skills keep a run's ledger (its rulings and deferred minors) in
  `.superpowers/sdd/<plan>/progress.md`, which is gitignored (#236) and deleted after the final
  review. Copy the rulings no committed file holds into a "Decisions made during the work"
  section of the plan, as the instrument batch cleanup did on 2026-11-14, so the plan keeps them.
- **A watched replay in the browser may judder at 120 Hz** (found with
  bugs/2026-11-20-browser-frames-juddered-at-120-hz.md; not measured). `run_watched_replay_async`
  ticks the viewer once per animation frame, but `ReplayViewer` snaps only ticks within
  `TICK_SNAP_WINDOW_SECONDS` of its 60 Hz `CONTROL_TICK_SECONDS`, so at 120 Hz (8.3 ms) no tick
  snaps and its accumulator meets the drift and jitter `TickPacer` met. The Arcade branch
  (`feature/arcade-5-playback-core`) moves that accumulator into `replay/pacer.py`'s
  `RecordedFramePacer`, leaving the snap in `viewer.py`: the Arcade's `DemoPlayer` tiles then pay
  raw elapsed time with no snap, the same class. Fix it there (the whole-tick cadence of
  `host.whole_ticks_per_frame`) once that lands. Measure first: the frame probe
  (`scripts/frame_phase_probe.py`) wraps `TickPacer`, not the replay pacer.
- **Test-suite memory on the Linux CI job: the structural options** (the owner's call;
  bugs/2026-11-17-linux-test-memory-guard-stops.md). #218 brought the peak to 1341-1350 MiB of
  1600; what is left grows from 503 to 859 MiB over 274 files, spread thin. In order of
  robustness: run the suite as two pytest processes with coverage combined; `malloc_trim(0)`
  after each test file on Linux (about 100 MiB); the parse-heavy scans in a child process; and
  the 3.15 session inheriting about 200 MiB of 3.14's slab in the same container.

- **Lint caps shape the replay classes.** `GameEngine.__init__` and `ReplaySources.__init__`
  sit at the statement limit, `ReplaySources` and `PlaybackSources` at the public-method limit
  (PLR0904), and `GameEngine.start` at the complexity limit. Several shapes come from that:
  `decoded_replay_sources` is a module function, bookmarks save through a collaborator
  (`sources.bookmarks.save()`), `is_fast_forwarding` is a plain attribute, `record_frame`'s
  optional fields are `TypedDict`/`Unpack` keywords, and the processing collector rides on
  `ReplayResult`. The next change to these classes hits the same walls; split them (with the
  SceneManager extraction below) rather than squeezing more in.

- **Extract the playback scope's bookkeeping out of `SceneManager`** (final review of
  `feature/gameplay-replay`, item C6; deferred). `src/glitchygames/scenes/scene.py`'s `SceneManager`
  carries the scope's entry and exit (`_enter_playback`, `_exit_playback`, the stashed live rumble,
  scope-owned supervisors and handlers, discarded scope posts) and the instant-replay journal's
  begin/resume/journal steps. Split them into collaborators the scene manager calls at fixed
  points: a `PlaybackScopeController` (enter, exit, ownership of what the scope's code adds) and a
  `JournalKeeper` (the journal's lifecycle). The two-sources-of-truth bug the review found is
  fixed (`SceneManager.in_playback_scope` is the one answer); this is the structural follow-up,
  with no behaviour change (the replay, playback and golden tests must pass unchanged).
- **A content hash of the played recording in the `playback` marker** (final review, item C12;
  optional, not done). Adding `recording_sha256` (of a demo file's bytes) to the marker's data would
  make a session replay whose demo was re-recorded since diverge at the scope's first frame, naming
  the cause, instead of at a later sprite. Needs the marker's shape changed in
  `src/glitchygames/recording.py`'s docs and the tests that assert it; instant replays (in memory, same
  run) gain nothing from it.
- **Audit dataclasses for conversion to pydantic** (user request, 2026-10-20; lean yes unless there's
  a good reason not to). `src/glitchygames/` has ~49 `@dataclasses.dataclass` structures across ~30 files
  (`git grep -n "@dataclasses.dataclass\|@dataclass" -- src`). New data classes already use
  pydantic `BaseModel` (frozen where immutable, `extra='forbid'`; house style in
  `src/glitchygames/api/models/sprite_models.py` and `src/apps/bitmappy/src/bitmappy/models.py`). For each existing
  one, decide convert or keep and record why:
  - Convert by default — validation at construction and JSON serialization for free; highest value
    first: replay and recording data (`src/glitchygames/replay/`, `recording.py`, `input/state.py`
    `InputSnapshot`, `input/devices.py` descriptors and enumeration answers, `supervision.py`
    `ControlEvent`), configuration (`src/glitchygames/services/config.py`), save data (`state/`).
  - Good reasons to keep a dataclass: a per-frame hot path where pydantic construction cost is
    measurable (benchmark first — `InputSnapshot` is built once per frame; `effects/shake.py` and
    `input/action_map.py` run per frame); identity/mutation semantics pydantic would change (custom
    `__eq__`/`__hash__`, `cached_property`, deliberately mutable state); trivial private helpers.
  - Keep behaviour identical: equality, hashing, ordering, defaults, immutability, and any JSON shapes
    already written to recordings or saves (golden traces and golden replay fixtures must stay
    unchanged).
  - Output: a short table (class, file, decision, reason, benchmark if any) in this file or the task
    report, then the conversions in reviewed commits.
- **Move the package to a `src/` layout** (user request, 2026-10-20) — DONE (#105, 2026-10-25):
  the engine package moved from the repository root into `src/glitchygames/`, and the games,
  demos and apps got `src/games/`, `src/demos/` and `src/apps/` beside it (design:
  `plans/2026-10-24-workspace-packages.md`). Why: tests and scripts then import the installed
  package (via `uv sync`), never a stray copy from the repository root, which catches packaging
  mistakes (missing package data, wrong includes) before release; it is the layout the Python
  Packaging Authority recommends. What moved or was updated together, in one reviewed change:
  - the build configuration in `pyproject.toml` (package discovery, package data such as fonts,
    sprites and TOML assets, console-script entry points) and the ruff/pyright/ty/vulture/bandit/
    coverage path settings, agreed with the user (the standing rule is not to change linter or
    type-checker config without asking);
  - `noxfile.py` session paths and every documented command (`ruff format src tests scripts
    noxfile.py`), CI configs (CircleCI, GitHub Actions);
  - path-based code and tests: the doors guard (`tests/test_engine_doors.py` scans the package
    directory), the randomness guard, the recording guard, `src/glitchygames/sprites` asset
    lookups, bundled demos, golden harness and fixture paths, `scripts/` that reference engine
    files;
  - the PyInstaller spec (`bitmappy.spec`, at the root), mkdocs/mkdocstrings source paths,
    CLAUDE.md, docs and plans that name `src/glitchygames/...` file paths (the docs scrub after
    #105 wrote them in full and added a guard, `tests/test_suite_collection.py`);
  - verified: `uv sync`, full suite, lint/type checks, mkdocs strict, `nox -s build`.
- **Lint ignores cleanup** (user request, 2026-10-20): planned in
  [`plans/2026-10-20-lint-ignores-cleanup.md`](2026-10-20-lint-ignores-cleanup.md). Phases 1-2
  done 2026-10-21 (the dead `EM101`/`EM102` ignores removed, the `COM812` comment corrected, the
  50 unused `ty: ignore` comments deleted so ty reports nothing, `S311` scoped to
  `src/glitchygames/randomness.py` and the tests). Phase 3 part 1 done 2026-10-21: the 36 broad try
  blocks outside Bitmappy narrowed. The rest (Bitmappy's 62 `PLW0717` sites,
  BUGS.md #19; `ANN401`; `G004`) was carried forward by the user's choice (2026-10-21) and is done:
  Phase 3 done 2026-10-22 (ignore removed); phase 4: 151 of 152 typed, the last (`events/base.py`'s
  `__getattr__`) waiting on the typed events plan (see the plan); phase 5 done (all logging lazy,
  ignore removed). Phase 4 done 2026-10-22 too (`a8cbd953`): the global `ANN401` ignore is gone,
  and `HashableEvent.__getattr__` keeps a per-file ignore with its reason.
- ~~**Unified input devices**~~ **Done 2026-10-22:**
  [`plans/2026-10-22-unified-input-devices.md`](2026-10-22-unified-input-devices.md): one
  `InputDevice` per physical device so joysticks and controllers run together (BUGS.md #181
  resolved). Follow-ups in BUGS.md #184 (rumble through `InputDevice`, a playback scope's device
  events, a hardware check).
- ~~**Typed events** (proposed 2026-10-22, for review)~~ **Done 2026-10-22** (`a8cbd953`):
  [`plans/2026-10-22-typed-events.md`](2026-10-22-typed-events.md): per-family `HashableEvent`
  subclasses so handlers get real field types (`src/glitchygames/events/base.py`; events immutable).
- ~~**Tests that never run in CI**~~ **Done** by 2026-10-22 (`d1afcb9b`, `6861d0c5`, `80b1900f`,
  `1411160d`; no `pytest.skip` is left in those files): the placeholders were rewritten or removed, the voice and mixed-content tests run,
  `test_transparency_fix.py` is deleted, and the indicator update test runs on one thread (the
  collision manager's callers never call it off the main thread, so no BUGS.md entry); only the
  OS-specific skips in the last item remain, as intended. The audit as written
  (audited 2026-10-21 with `CI=true uv run pytest -rs`; documented
  only, nothing changed). Every collected test runs in CI, but these skip on every CI OS or are
  never collected:
  - 18 Bitmappy placeholders that skip as not implemented: frame insertion and spacing
    (`tests/tools/test_film_tab_functionality.py`, 9), selection state
    (`tests/tools/test_film_strip_navigation.py`, 2), AI strip integration
    (`tests/tools/test_bitmappy_ai_strip_integration.py`, 2), PNG conversion
    (`tests/tools/test_bitmappy_png_loading.py`, 1), `tests/tools/test_bitmappy.py` (2). Implement
    the features or delete the placeholders.
  - A real bug behind a skip: `VisualCollisionManager` is not thread-safe (concurrent updates raise
    `RuntimeError`; `tests/tools/test_multi_controller_edge_cases.py:249`). Log it in BUGS.md.
  - `tests/events/test_voice.py:1038` and `:1074` test the path without `speech_recognition`, which
    the dev extras install, so they always skip. Mock the import away so they run.
  - `tests/sprites/test_animated_sprite.py:288` and `:324` cover mixed content, which no longer
    exists since TOML-only sprites. Delete them.
  - `test_transparency_fix.py` (tracked, repo root) is outside `testpaths`, so never collected, and
    errors in its mock setup when run by hand (`'str' object has no attribute 'start'`);
    `tests/tools/` already covers transparency. Delete it.
  - Run on some CI OSes only, as intended: the `SIGBREAK` tests and the 1 ms timer test
    (`tests/timing/test_fast_timer_os.py`) only on Windows; one timing test is skipped only on
    Windows.

## MIDI ports across live engine contexts (2026-11-24, plans/2026-11-24-midi-devices.md)

MIDI ports are opened once per registry (one engine context's live doors), not once per process,
and whichever live context tears down closes its ports and shuts PortMidi down. Today only the
outermost context runs live, because an inner game is always a replay (no live doors). Not
decided, for the day a live game runs inside another:

- [ ] **Two live contexts opening one port.** PortMidi refuses a second `Input` on an open port,
  and each context's registry opens its own: the second open fails (a logged, skipped port). The
  door may need a process-wide owner, or the Arcade must open ports once and share them.
- [ ] **Two processes, the mirror game's case.** The mirror (plans/lucid-circuit-4b-mirror.md) runs in
  its own process, so no rule inside one process keeps it off the live game's port; what a second
  process's open does differs by platform and is untested. The mirror must never open one: it is a
  reflection and gets no real stimulus (the owner, 2026-11-24). Its replay door already hands out
  stand-in ports; enforcing that belongs to the mirror's plan.
- [ ] **Who reads a shared input.** A message is read once; with two contexts holding one input,
  one context's frame takes what the other would have seen. Decide whether the foreground game
  reads, or the host fans messages out through recorded events.
- [ ] **Notes sounding as a playback scope starts.** A note a live output port is playing when a
  demo or an instant replay begins keeps sounding until the live game lets it go after the scope:
  the scope writes nothing to a live port, a note-off included.
- [ ] **A port can't be reopened in the process.** pygame-ce 2.5.8's own `close()` does not close a
  PortMidi port, so one closed there can't be opened again until PortMidi is shut down (which the
  engine's teardown does). Opening a port once per registry keeps games from meeting this.
- [ ] **`InnerGame.finish()` never closes ports.** It does not call the registry's
  `close_midi_ports()`, and a live inner context's PortMidi must not be shut down under the outer
  one (the engine's `_close_midi_ports` shuts it down unconditionally today).

## MIDI devices: what can wait (2026-11-24, the whole-branch review of plans/2026-11-24-midi-devices.md)

- [ ] **A failed import or start is tried again on every MIDI call.** Without PortMidi,
  `LiveDeviceRegistry._started_midi_module` imports `pygame.midi` again each time (only its log line
  is said once), and an `init()` that failed is called again by the next call. A game that asks every
  frame pays an import attempt every frame. Remember the failure per registry.
- [ ] **A game's default port cannot be un-named.** `--midi-input` and `--midi-output` append, so a
  game that gives its own default names can be given more ports on the command line, never fewer. Add
  a way to name none (an empty name, or `--no-midi-input`).
- [ ] **Two ports sharing a name.** A name opens the first port of that name that fits; the second
  of two identical keyboards cannot be named. A suffix or the port's interface could tell them apart.
- [ ] **An absurd recorded joystick count.** `ReplayDeviceRegistry.joystick_count` and
  `controller_count` answer any recorded integer, so a malformed recording (200,000) has the joystick
  manager ask about, and the registry warn of, each index. MIDI's count is bounded
  (`MAXIMUM_MIDI_PORT_COUNT`); do the same for these.
- [ ] **A stand-in joystick registry is kinder than SDL.** Opening a missing index only warns and
  records no failure, where a live open raises `pygame.error`; the stand-in MIDI ports fail as live
  ones do. It predates MIDI and affects tests only.
- [ ] **A game holds the live output port itself.** Inputs are handed out as a handle, outputs are
  not: a write after a game's own `close()` raises live and is dropped in a replay, and
  `ReplayMidiOutput` has no `abort()`, so a game calling it gets AttributeError in a replay or a
  playback scope. Hand out an output handle: `abort` accepted, `close` closing nothing.

## ~~The engine's own sounds cached once, for every game~~ (the owner, 2026-11-29)

**Done** 2026-12-04 (`feature/mascot-demo`): design plans/2026-12-03-engine-sound-cache.md, plan
plans/2026-12-03-engine-sound-cache-implementation.md. The engine's own sounds live once in
`<root>/engine/sounds/<render version>/` (8 MB limit; a launch keeps its own version and the
newest other), read and written through a second disk cache; `fill` and the tools know the
folder; tests/audio/test_engine_sound_renders.py fails a render change until
`AUDIO_RENDER_VERSION` is bumped. Its final review's minors, 2026-12-05: a name standing for two
different engine sounds is refused (`engine_sound_requests`), and a game named `engine` is refused
before it sweeps anything. **Left:** a launch walks the cache root twice (`clear_cache`'s and
`keep_newest_engine_versions`' inventories, stat-ing every file): measure it on a Pi's SD card
before narrowing the second to `<root>/engine/sounds`; and the engine folder's concurrent
first-launch read-back (a second writer waiting on the lock, then reading the first's file) is
tested only through the lock-timeout branch. The record below is the to-do as it stood.

The owner: what the engine owns is cached once and reused, so later runs and other games never
compile shared sounds again at boot; the CRT power-on's are the first, not the only ones (UI,
pause screen, transitions, the console as the engine gains sounds). Today the disk cache keeps
each in every game's folder; in memory they are already once per process
(`AudioEngine.engine_sound`, `ENGINE_SOUND_CACHE`).

- Measured 2026-11-29 (a `sound-cache-fill` of the 12 workspace games): 113 files, 47 distinct
  sounds. The 6 CRT sounds (403 KiB) are in all 12 folders (about 4.4 MB duplicated); the other 41
  are each one game's, and no sound is shared by some games only. A cold compile of the 6 takes
  26 ms in a fresh process on the owner's Mac (5 ms warm); a Pi is unmeasured. The gain grows with
  the sounds the engine owns.
- Why folders are per game: the owner's 2026-11-15 decision (`audio/disk_cache.py` docstring,
  rule 1): a game's limit and pruning touch only its own files. It holds for game sounds; only
  the engine's move.
- Decisions to keep:
  - Engine-owned is what engine code requests through `engine_sound`, never game sounds that
    happen to match: pooling those would undo the per-game limits, and none overlap today.
  - An engine folder beside the games' (`<root>/engine/sounds/<render version>/`), with its own
    small limit; no game's prune touches it; `sound-cache-clear --game X` leaves it, a full clear
    removes it; `cache_inventory` (`inventory`, `verify`, `fill`) lists and fills it, `fill` once
    per run; `tests/test_workspace_sound_peaks.py` reads it.
- Risks to cover:
  - Engine versions: separately installed games can carry different engine builds. A render
    change without an `AUDIO_RENDER_VERSION` bump would now reach every game, not one. Needs a
    guard: a test hashing the renders of fixed sounds that fails until the version is bumped
    (check whether one exists first).
  - Two games starting at once: same-key writes are already safe (temporary file, rename, write
    lock), but the refused write's warning ("not written to the disk cache: in use") becomes
    normal at boot; it should be quiet when another writer holds the same key.
  - Unchanged: the rate is part of each sound's key (`SoundSpec.sample_rate`), so games at
    different mixer rates never overwrite each other; the browser has no disk layer; the harness's
    empty cache root and the `disk_sound_cache` fixture cover the engine folder too.
- Tests: two games' fills write the engine's files once; a game's prune and a per-game clear leave
  them; a render version change ignores the old engine folder; a concurrent same-key write logs
  nothing; the render-hash guard fails on a planted render change.

## ~~Sprite.on_quit_event on a plain sprite~~ (found 2026-11-29)

**Done** 2026-12-05 (the owner's call: remove it). Reproduced: a plain `Sprite` given a QUIT
raised `AttributeError`. Nothing ever sent one (the engine routes QUIT to the game alone,
`events/game.py`), no interface requires the handler, and its only callers were the two tests with
`TerminatingSprite`. The handler, both tests and `TerminatingSprite` are gone;
`test_a_plain_sprite_has_no_quit_handler` pins that a sprite has none. A sweep found no other
`Any` cast of `self` reaching a method the class lacks. The record below is the to-do as it stood.

`Sprite.on_quit_event` calls `self.terminate()` through an `Any` cast, but `Sprite` has no
`terminate` (it is a scene's, `SceneInterface`): a quit event that reached a plain sprite would
raise `AttributeError`. Quit events go to scenes in practice (`events/game.py`), so it is latent.
The owner's call (2026-11-29): a to-do for now; the tests use a `Sprite` subclass declaring
`terminate` (`tests/sprites/test_sprite_core.py`, `TerminatingSprite`). One option: make it silent,
as `RootSprite`'s other handlers are, unless the sprite has `terminate`, with a test that a plain
sprite given a quit event does not raise. The file also has two identical quit-event tests
(`TestSpriteQuitEvent` and a later class): one could go.

## ~~A ball's and paddle's collision sound is undeclared~~ (found 2026-11-30)

**Done** 2026-12-05: `BallSprite.snd` and `BasePaddle.snd` are declared `Sound | None` and always
set (None for a silent one); the wall bounce and PaddleSlap's two ball-collision plays read
`snd is not None`, their `hasattr` checks and three type-checker suppressions gone. The paddle hit
keeps `getattr(paddle, 'snd', None)`: `handle_paddle_collision` takes any `Sprite`. Sweep of the
same class (a `hasattr` needing a suppression): 14 lines in 7 files remain, 2 in the engine
(`events/voice_backends/voice_portaudio.py`, `ui/text_widgets.py`) and 12 in Bitmappy (mostly an
animated sprite's private `_animations`, and AI responses). **`ui/text_widgets.py` done**
2026-12-05 (the owner's calls), and it hid bugs: `MultiLineTextBox` spaced lines at a freetype
font's point size (14 px), since freetype has no `get_linesize`; a font of neither kind got a
guessed 24 px; and each freetype line, cropped to its ink, sat at the line's top, so baselines
wandered ('ace' higher than 'Ace'). Fonts state accent heights unreliably (Vera 14 states 16 px,
its ink needs 17; pygame's default font states 11 at 10 points and needs 18), so the owner chose
no overlap by measurement: `fonts.font_manager.ink_extent` renders each Latin glyph a font has
(Basic Latin through Latin Extended Additional) once and keeps the highest rise and deepest drop;
pygame.font's rise is its ascent and its drop its deepest render. The text box keeps the extent
per font, spaces lines by its height and puts every baseline at its rise. `line_height` returns
the extent's height and refuses a font of neither kind, and the `GameFont` protocol no longer
claims `get_linesize` (no other caller relied on it; games' `TextFont`s have their own). Left as
pygame's own behavior: pygame.font clips ink above its ascent (Vera 14's 'A-grave' loses its top
pixel). `voice_portaudio.py` stays: its suppression is for redefining an uppercase attribute,
and its `hasattr` is a fair check on a third-party object. Bitmappy's 12 are done (2026-12-06): `AnimatedSprite` always sets its animations, so readers in
`ai_manager`, `animated_canvas`, `film_strip_coordinator` and `sprite_inspection` read the public
`animation_data` plainly (`sprite_inspection` checks `isinstance` instead; `SpriteFrame` always has
`image` and `duration`). The 3 in `ai_worker._extract_response_content` read the local service's own
`ChatResponse` (`src/glitchygames/ai/local_service.py`): choices are validated into `ChatChoice`, so a
missing message or content gives the same handled error with no probe; the retry decorator now keeps
its callee's return type. Tests build responses from that contract, not from fakes lacking attributes.
The sweep of Bitmappy's own `hasattr` calls (334 on 2026-12-06, none suppressed) runs in three
batches. **Batch 1, the film strip, done** (2026-12-06): its 162 calls are gone (`film_strip_coordinator`
96, `film_strip_events` 30, `film_strip_sprite` 11, `film_strip_rendering` 10, `film_strip_layout` 9,
`film_strip_animation` 3, `film_strip` 1, `controllers/film_strip_operations` 2), with the
`getattr` lookups of the same state beside them. The editor sets everything the coordinator reads
before its first call, so those read plainly; the strip's `parent_scene`, `parent_canvas` and
`film_strip_sprite` are declared None until the coordinator connects the strip (`parent_canvas` and
`film_strip_sprite` typed), and readers test `is not None`. The strip's `parent_scene` is typed
as the editor (option A, the owner's call, 2026-12-06): `EditorContext | None`, the protocol the
coordinator itself holds the editor as (it gained `on_animation_rename`), and the coordinator
methods the strip calls through it are public (`add_new_animation`, `delete_animation`,
`create_blank_frame`, `show_delete_frame_confirmation`), so a misspelled name there is a
type-checker error. Two probes guarded code that never
ran: the strip's layout resized and dirtied `parent_canvas.film_strip_sprite`, which the canvas never
has (the coordinator sizes the strip's sprite itself), so that code is gone. Tests that deleted
editor attributes to reach the probes now drive the real editor through the behavior around them;
`TestSweptModulesProbeNoAttributes` keeps swept modules free of `hasattr` (each batch adds its
modules). **Batch 2, the canvas and editor, done** (2026-12-06): its 122 calls are gone
(`animated_canvas` 55, `editor` 39, `canvas_interfaces` 20, `controllers/canvas_operations` 7,
`editor_setup` 1), and those modules are also free of `getattr` (a second scan in the same test
class). The canvas always has an `AnimatedSprite`, so every static-sprite else-branch in the canvas,
its interface and renderer is gone; its `parent_scene` is optional (readers test `is not None`;
typed `EditorContext | None` since the owner's calls below), `on_sprite_loaded` is declared, and its hover and drag state is declared in
`__init__` (hover before the first redraw, which draws hover effects). The editor declares
`voice_manager`, `confirmation_dialog` and the animation update's debug state; the editor's
`convert_png_to_bitmappy` (public, as the canvas calls it) delegates to the file I/O manager's,
renamed public too. One probe hid a bug: a drag over a frame with no pixel list (a `SpriteFrame`
built from a surface) erased the frame's art but for the stroke, because the probe for `pixels`, which
every frame has, kept the `set_pixel_data` path from running; latent, as no app path makes such a frame
today (fixed, with regression tests; bugs/2026-12-07-a-drag-over-a-frame-without-a-pixel-list-erased-it.md).
The canvas interface's `canvas_sprite` is typed `AnimatedCanvasSprite` (2026-12-07), so its plain reads
are type-checked. Dead code
found and removed: the static branches, `from_file`'s frame check, and the static save's frame name
probe (always `'frame'`). For the owner: `show_frame` updates the film strips twice. **One editor
type, done** (2026-12-07): the film strip sprite's `parent_scene` is `EditorContext | None`, as the
widget's is, so the coordinator's assignment needs no suppression. **The owner's calls after Batch 2,
done** (2026-12-07): the editor has a public read-only `slider_manager` property, which
`EditorContext` declares and the film strip sprite samples through (its suppression is gone); the
canvas renderer's `canvas_sprite` is typed `AnimatedCanvasSprite` (its pixel types now fit); the
canvas's `parent_scene` is `EditorContext | None`, so the editor link is typed one way everywhere and
the coordinator's suppression on that assignment is gone. What the canvas asks of its editor joins the
protocol as `CanvasEditorServices` (part of `EditorContext`), and the private methods it called
became public: `start_new_undo_history`, `convert_png_to_bitmappy` (the editor's is
`converted_picture` since 2026-12-17: bugs/2026-12-17-opening-a-picture-overwrites-the-sprite-beside-it.md),
`submit_pixel_changes_if_ready`,
`update_ai_sprite_position` and the coordinator's `update_film_strips_for_pixel_update`. A drag
past a smaller frame no longer erases it either (the same bug file). **Batch 3, mostly done**
(2026-12-07): `frame_operations`, `history/commands`, `controllers/strategies`, `slider_manager`,
`controllers/slider_operations`, `controllers/visual_indicators`, `ai_manager`, `file_io`,
`sprite_inspection` and part of `controllers/event_handler` are free of `hasattr` and `getattr`.
The sliders are read plainly (`SliderManager.slider_for_channel` replaces the lookups by name;
`SLIDER_MODE_CHANNELS` maps a mode to its `ColorChannel`); `AIEditorContext` and
`FileIOEditorContext` declare the canvas `| None` and are read plainly; the file I/O manager loads
into the editor's canvas (typed `FileIOCanvas`) instead of scanning the scene's sprites for one. One
probe hid a bug: a slider text box showed its hover border only the first time
(bugs/2026-12-07-a-slider-text-box-showed-its-hover-border-only-once.md). **The controller layers, done**
(2026-12-07, branch `feature/bitmappy-controller-layers`, the owner's root fix): Bitmappy reads only
mapped game controllers, from the engine's device list (`Scene.input_devices`), each on its own
controller layer (triggers from the event and the snapshot's `controller_axis`, buttons from
`controller_button`); an unmapped device or a fifth controller takes no slot (logged once); slots
are the lowest free 0..3. The joystick fallback is gone (`event.joy`, the joystick trigger reader,
the joystick A/B actions), and with it the last `hasattr` and the `getattr` in `controllers/`, so
the package-wide `hasattr` guard replaces the lookup-by-name guard, and every module but three
(`ai_worker`, `film_strip`, `film_strip_animation`: debug logs of engine sprites and a third-party
error's field, still to sweep) is held free of `getattr`. Tests drive both SDL layers through the
engine on stand-in devices (`running_editor_with_devices`; the golden harness's `golden_game` takes
`input_mode` and `stand_in_devices`, `PostedPolledInput` follows controller-layer events, a lone
stand-in pad is found). Bug files: the four `bugs/2026-12-07-*` on triggers and buttons, slots, the
scripted-session snapshots and the lone stand-in pad. After review: a freed slot starts fresh
for its next pad (`scan_for_controllers(on_slot_freed=...)` calls
`ControllerEventHandler.forget_slot`: mode, trigger history, selection, drag, indicators), a found
pad is set up before its first event (`on_slot_taken` calls `ControllerEventHandler.set_up_slot`,
the owner's choice, 2026-12-07: a press in its arrival frame used to leave it without a mode), and
the one-second scan throttle is gone (the owner, 2026-12-07: "we can remove it but we'll need to be
sure to test it"); the scan reads the device list once per drawn frame and once per controller
button press, so a pad plugged in or unplugged is followed from that frame or press, and the tests
that leaned on the throttle see real stand-in pads. Still open: one posted event moving both layers of a stand-in waits for the hardware check of real
rests (#184.5); `MultiControllerManager` is still a process-wide singleton. The 78 private `_animations` reads
in Bitmappy's source now read the engine's public `animation_data` (the same live dict, so writes
through it still land), and their 78 `reportPrivateUsage` suppressions are gone (the owner,
2026-12-07). None is a fast path: counted in the running editor, no read runs in an idle, hovering,
playing or drawing frame; the drag's frame cache reads once per stroke. The tests' stand-in sprites
set `animation_data` instead of `_animations`. The record below is the to-do as it stood.

Rebuilding Bitmappy's Mock-built tests on the real editor and real sprites (the owner said yes,
2026-12-07): about 65 tests that build Mock sprites, frames or editors around `animation_data`
(recounted from the `_animations` pass's changes). Batch 1 rebuilt test_bitmappy_editor_scene.py's 28
on `bitmap_editor`, with sprites opened through the engine. Batch 2 rebuilt 24 more:
test_bitmappy_event_handlers.py 9, test_bitmappy.py 9 (the film strip's color sampling),
test_bitmappy_frame_copy_paste.py 3, test_bitmappy_canvas_interfaces.py 2 and
test_bitmappy_ai_strip_integration.py 1. Two bugs were found and fixed: a renamed, inserted or
restored animation's film strip went to the end of the editor's strips, so controller navigation
skipped it (bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md);
and the redo of an inserted animation put it last in the sprite and the saved file
(bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md). The first bug's fix now has one
order source (the owner, 2026-12-08, review item I2): every reader takes the animations' order from
the sprite (`FilmStripCoordinator.animation_names_in_order`), and `order_strips_as_the_sprite`, which
kept the strip dicts in step, is gone. Found on the way and fixed (review fix round 1, 2026-12-08):
a hidden strip took a PNG dropped on the slot of the strip shown there, and counted as the strip
area for dragging (bugs/2026-12-08-a-png-dropped-on-a-film-strip-slot-went-to-the-hidden-strip.md);
the AI panel was not placed again after a load that kept the canvas size (it stayed at y 414, its
rule says 304): the coordinator now places it once the strips are built, and when a strip is added,
from the strip slots rather than the second animation's strip, which with the view scrolled put it
over the strips shown (fix round 2,
bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md; a load while scrolled now
clamps the offset, as the delete did). Listed there for the owner: new strips are first placed by
their animation's index at another pitch (161, the slots' is 126) until the visibility pass moves
the shown ones, and a 100-pixel drag scrolls one strip.
The film strip order tests read the screen: a sprite whose animations each have their own color,
and `real_editor_support.animations_shown_in_slots`, which reads each slot off the display.
An inserted animation was selected but scrolled out of view (`_activate_new_animation` scrolled to
the last strip); fixed with the owner's yes, 2026-12-08: it scrolls the new animation into view by
its index (bugs/2026-12-08-an-inserted-animation-was-selected-but-scrolled-out-of-view.md). The
owner's follow-ups, done the same day: opening a file always starts at the top, its first animation
shown and selected (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md), and undo and
redo scroll to the animation they select
(bugs/2026-12-08-undo-and-redo-left-the-selected-animation-scrolled-out-of-view.md); the invariant
`TestTheSelectedAnimationIsAlwaysShown` holds the selected animation in a shown slot after every
film strip step, and no slot empty while there are strips to fill it. A new canvas starts at the
top too (the Ledger's ruling, same day), and an undo or redo scrolls only when it changes the
canvas's animation (compared by its frames, so a rename's undo keeps the view too), and a paint's
undo keeps the view (the owner, same day). Batch 3 rebuilt the last 12 that
can run on real objects: test_bitmappy_pure_functions.py 8 (the ASCII renderers, with the real
`ASCIIRenderer`; a renderer failure is still injected) and test_bitmappy_film_strip_scrolling.py 4.
The one kept on a stand-in frame, test_bitmappy_film_strip.py's
`test_render_preview_with_no_frame_image`, covered only the gray placeholder branch in
`FilmStripRenderer.render_preview` (`if frame_img: ... else`), which no real frame reaches:
`get_frame_image` always returns the frame's Surface, and every pygame Surface is truthy, a 0x0 one
too. The branch and the test were removed (the owner, 2026-12-08). Outside this count: the
other Mock-built tests in these files, the `mock_editor` fixtures' other users, and
test_bitmappy_history_commands.py's coordinator stand-in.

**Done** 2026-12-07 (branch feature/bitmappy-esc-confirms-quit; the owner's design): Bitmappy asks
before quitting with unsaved changes. Every QUIT now asks the active scene first
(`Scene.agrees_to_quit`, yes by default, so every other game quits as before); the editor says yes
with nothing unsaved and otherwise shows the engine's new `ConfirmationDialogScene` (Save...,
focused, quits once the save worked; Quit without saving; Cancel: Esc or a controller's B; D-pad
and A, Left/Right/Tab and Enter/Space, or the mouse). Esc, Q, the window's close button, Cmd+Q
and a controller's Back all go through it. "Unsaved" compares the canvas's `content_fingerprint`
(what Save would write) with the one at the last save, load or new canvas, so undoing back to the
saved picture counts as saved. The editor's dead `handle_event`, `confirmation_dialog`,
`EditorContext.confirmation_dialog`, the canvas's empty `on_mouse_leave_window_event` and the
unused `ui.inputs.ConfirmDialog` sprite are gone; the dialog scenes in `ui/dialogs.py` pass a quit
request to the scene below. Bitmappy has no golden replay (the to-do's premise), and its bundled
demo ends by frame count with no QUIT, so no recording changed. Triage and design:
`.ledger/briefs/item-bitmappy-esc-confirms-quit-report.md` (local). The record below is the to-do
as it stood.

To investigate (the owner, 2026-12-07): the editor's `handle_event` and `confirmation_dialog` look
dead. Nothing sets the dialog (only None is assigned), and nothing in `src` calls
`scene.handle_event`, so its WINDOWLEAVE branch and the dialog routing never run (their tests drive
them directly on a stand-in editor). The owner's idea: use that dialog to confirm quitting Bitmappy
on Esc. Check first:
- how Esc and quit reach the editor today (the engine's quit, and Esc on the shared pause and
  game-over screens, which quit);
- what unsaved-changes state the editor keeps, so the dialog asks only when there is something to
  lose;
- Bitmappy's golden replay, which ends with the controls tail including Bitmappy's own quit. A
  gate on quitting changes that recording, so it needs a deliberate re-record.
Not implemented. `EditorContext.confirmation_dialog` goes or stays with the outcome.

The engine's `GameEngine.handle_event` and `SceneManager.handle_event` are dead too (found
2026-12-07 with the above; the owner: a to-do): nothing in `src` calls either (events reach scenes
through `process_events` and the `on_*_event` managers). `GameEngine.handle_event` also hard-codes
Q as a quit key and treats QUIT itself, past the scene's `agrees_to_quit`; the tests that drive
them (`tests/scenes/test_scene_manager.py::test_quit_is_handled_while_a_sprite_has_focus` and the
engine's) exercise only the dead path. To do: confirm no caller (src, scripts, members), remove
both with their tests, and check the docs that name them.

**Done** 2026-12-07 (same branch; the review's Critical 1): leaving Bitmappy's New, Load, Save or
Delete dialog no longer runs the editor's `setup()` again, which reopened `--file` over the
drawing. Every dialog scene in `ui/dialogs.py` now pauses the scene below; the record, test gap
and sweep are in `bugs/2026-12-07-dialogs-rerun-editor-setup.md`.

The shared pause screen keeps saying yes to a quit, rather than asking the scene it paused (the
review's Minor 3). A game with unsaved state that can be paused would lose its quit prompt while
paused; Bitmappy cannot be paused, so nothing is affected today. To do: make `PauseScene`
delegate `agrees_to_quit` to its paused scene. Then decide what Esc on the pause screen does
when that scene says no; the editor's prompt guard only opens a prompt from the active scene.

Two more to-dos from the review:
- **Minor 4.** `content_fingerprint` digests a hand-picked set (animation names; each frame's
  size, duration and pixels), not what Save writes. A metadata field that becomes editable later
  would escape the prompt. Weigh hashing the serializer's text, or a conservation test: sprites
  whose saved text differs have different fingerprints.
- **Minor 10.** Load, New, a canvas drop and an AI result replace an unsaved drawing without
  asking. `has_unsaved_changes` could guard them too.

`BallSprite` and the paddles set `self.snd` only when a `collision_sound` is passed, and nothing
declares it, so a sprite built without one has no `snd` at all. Its readers work around that:
`game_objects/ball.py` (the wall bounce) and PaddleSlap (`paddleslap/__init__.py`, twice) test
`hasattr(..., 'snd') and ... is not None` under a `type: ignore[reportUnnecessaryComparison]`, and
the paddle hit reads `getattr(paddle, 'snd', None)`. The fix: declare `snd: Sound | None`, always
set it (None without a sound), and read `if self.snd is not None:` with no suppression; check the
AI introspection list (`ai_introspection.py`, which names `snd`) still reads it. Found while
bringing `tests/game_objects` under ty (plans/2026-11-26-ty-checks-the-tests.md).

## ~~Shake and RumbleSettings are frozen dataclasses~~ (found 2026-12-01)

**Done** 2026-12-05: both are frozen pydantic models (`extra='forbid'`), their checks
after-validators with the same messages; the two tests that built variants with
`dataclasses.replace` use `model_validate`, and a test pins frozen and forbid on both. No caller
built either positionally. The record below is the to-do as it stood.

`Shake` and `RumbleSettings` (`effects/shake.py`) are frozen standard-library dataclasses checked
in `__post_init__`, against the rule that data classes are pydantic models (`SpeedUpSettings` and
`ServeSettings` were converted for the same reason, 2026-11-30). Converting them: frozen
`BaseModel`s with `ConfigDict(frozen=True, extra='forbid')`, the range checks as after-validators
keeping their messages (pydantic's `ValidationError` is a `ValueError`), tests that build variants
with `dataclasses.replace` moved to `model_validate` (which still validates; `model_copy` would
not). Found while bringing `tests/effects` under ty (plans/2026-11-26-ty-checks-the-tests.md).

## The font library (the owner, 2026-12-05)

Master plan: plans/2026-12-05-font-library.md (the engine's catalog, cache, fetcher, shaping,
script packs, builds and loading screen). Sub-plan 1 (catalog, cache and bundled core) was done
2026-12-05, so was sub-plan 2 (front-end capabilities and rendering by script), and sub-plan 3
(the fetcher, the loader and the cache tools; only Vera ships, the browser downloads too) on
2026-12-08. **To do:** sub-plans 4 to 8, in the master's order: builds, script packs (Japanese
first; the per-run script fallback, decision 2b, belongs to sub-plan 5), right-to-left, our
mirror (the entry below) and the loading screen's vignettes.

**Owner calls open after sub-plan 3** (details in docs/glitchygames/fonts/index.md, "Open
questions"): a second, browser-readable source for Monogram (none found byte for byte the pin;
Bungee was re-pinned to 2.000 from google/fonts by the owner, 2026-12-09, which gave it one); opening input
devices before the font step (below). Decided 2026-12-08 by the owner: the five faces' `url`
exception is accepted; the browser flush gets no time limit (below); WOFF2 is a follow-up after
sub-plan 3's branch is pushed (below).

**To do (found in sub-plan 3):** a way for a player to reset the remembered "don't
ask again" font consent (`fonts/font-consent.toml` under the font cache root, which
`font-cache-clear` deliberately keeps): today it is only undone by deleting that file by hand.

**To do (found in sub-plan 3):** a host lookup that hangs can delay the exit of
a CLI process that downloaded fonts (`font-cache-fill`): the download session lets its
host-lookup threads go without waiting (session rule 8), but a thread still blocked in the
system's resolver keeps the interpreter from exiting until it returns. The tool tests use host
doubles, so they never start such a thread and cannot show it.

**Done** 2026-12-08 (`feature/mascot-demo`, the owner: "do it now"): **a gamepad answers the
font screens.** A live run opens its joysticks and game controllers before the CRT power-on and
the font step (`GameEngine.open_input_devices_before_the_game`), through the devices door as
before, and the game is built with those same managers and devices; device events the screens
pump meanwhile go to the managers (`follow_device_events`). A or Start says yes, B or Back no
(the pause and game-over screens' `gamepad_choice` buttons), Y "don't ask again", the shoulders
and the d-pad's left and right turn the pages (fonts/loading_screen.py rule 7); the desktop's
report and the power-on take any button. A recording's device records are unchanged: they go
into its header as recording starts, after the game is built; a recorded run in which a device
came or went before the build opens its devices again at the build
(`_reopen_devices_for_a_recording`, review F2), so its replay opens the devices the recorded
game had.

**To do (found 2026-12-08; the owner's call): an unmapped joystick answers the font screens.**
A joystick SDL has no mapping for (its joystick layer only), or any pad under `--input-mode
joystick` (controller events are blocked at SDL), cannot answer the font screens: they read the
controller layer's button ids (fonts/loading_screen.py rule 7), and joystick button numbers
mean nothing in common. In `auto` mode a mapped pad sends both layers, so reading the joystick
layer too would count a press twice; the screens would need the engine's per-device layer choice
(`InputDevices.dispatches`) or the `ActionMap` the pause and game-over screens use
(`gamepad_choice`, which binds both layers and relies on the engine's dispatch). Any button
already dismisses the desktop's report and skips the power-on.

**Decided, no time limit (the owner, 2026-12-08): a browser flush that never ends.** Neither the
font cache's nor the sound cache's IndexedDB load or flush gets a timeout; what follows is the
reason the question came up, kept as the record. `browser/browser_storage.py` `_sync` waits for `FS.syncfs`'s callback, and
IDBFS can fail to call it: Pyodide 314.0.3's Emscripten (`src/lib/libidbfs.js`) calls
`db.transaction` in `reconcile` outside any try block, so after an asynchronous `getDB` a throw
there goes to the browser's event loop and the callback never runs. The boot's mounts (before
the game starts) or that flush would then wait forever. Pyodide gives nothing to catch; the guard
is a timeout, which needs decisions: how long, and what a timed-out load or flush means (the
game starting without stored saves and fonts, a later flush retrying). Read from the source, not
provoked in a page. The owner decided against a time limit for fonts and sounds.

**To do (found in sub-plan 3): prune the font cache of superseded pins.**
A re-pin leaves the old file in every cache: `.cache/font-cache` held each core face twice after
the core faces moved to downloads (the old bundled copy and the new pin), CI restores its font cache by key prefix and saves
what the folder holds, so every re-pin adds files nothing removes, and players' platform caches do
the same. Lookups go by hash and `font-cache-verify` lists them as "in no catalog", so nothing
breaks; it is only growth. Not built, because the safe rule needs decisions:

- A prune by "no catalog pins it" would delete files a recording pins (a golden recorded with an
  older pin of a game's face, which the fill makes ready on purpose: rule 3); the files to keep
  are what the whole-project fill was asked for (catalog pins plus recorded pins).
- The no-game fill runs each project game as its own process (`--font-cache-fill`), so the
  parent does not know the games' requests; it would need each game to report them (as
  `--declared-fonts` reports ids) before anything is removed.
- The platform cache is shared by every game on a machine, so a prune must be an explicit flag
  (`font-cache-fill --prune`, say), passed by `nox -s font-cache` and never the default.

**To do after sub-plan 3's branch is pushed (the owner, 2026-12-08): WOFF2 in the catalog.** The
owner said yes (2026-12-08) to cataloging WOFF2 with sub-plan 3's browser work. It was not done:
that task's brief planned TTF for the browser and was followed, so no WOFF2 file is cataloged
(master decision 6). The owner's yes stands, and it is a follow-up once this branch is pushed. It
needs the catalog tool to write two files per entry (today it writes one), it changes what the
desktop draws, and it needs a crash-safe WOFF2 probe first:

- Why there is none today: the in-process probe (`capabilities._loads_woff2`, opening the
  probe's bundled `probe.woff2` with `pygame.font.Font`, then `pygame.freetype.Font`) crashed the
  interpreter on CircleCI's Windows machines (Python 3.15.2): "Fatal Python error:
  pygame_parachute: Segmentation Fault" at the `pygame.freetype.Font(woff2_path, ...)` line, with
  `pygame.font.Font` on the line before having opened the file. It ran in `glitchygames
  font-cache-fill` (through `resolver.preferred_formats` to `front_end_capabilities`) and in every
  pytest worker (`tests/harness.py`'s autouse `front_end_probe_is_warm`). Why FreeType crashes
  there is unverified (pygame-ce's Windows wheel and its FreeType/brotli build are the first
  suspects). The owner had the probe removed (2026-12-09, #346, "Fonts: remove the WOFF2 probe
  that crashed Windows"): `FrontEndCapabilities` lost `loads_woff2`, `probe.woff2` and its
  `probe-woff2` entry went, and `preferred_formats()` is `ttf, otf, woff` everywhere, guarded by
  `test_the_probe_never_opens_a_woff2_file` and
  `test_preferred_formats_are_ttf_otf_woff_and_never_woff2`.
- What the follow-up brings back: on the desktop, the probe runs in a child process (its exit is
  the answer; a crash means "no WOFF2"), once per machine and pygame build (a cached answer is
  worth it: a child process per start is slow); in the browser, which has no processes, it runs
  in the page (that FreeType has no brotli, so it answers no). Then the resolver may prefer
  WOFF2 again where the probe says it loads. The probe file's cutting command is in
  `fonts/probe/OFL.txt`. Before turning it on, run the child probe on CircleCI Windows and the
  Pis.

**Done (the owner, 2026-12-08): `browser/` is under ruff and both type checkers.** The page's
modules are in ruff's include, basedpyright's include and ty's src (noxfile `_CODE_DIRS` formats
them); Pyodide's `js`, `pyodide_js`, `pyodide.ffi` and `micropip` are stubbed in `typings/`, and
JavaScript values are typed `pyodide.ffi.JsProxy`. `browser/boot.py` is now only PyScript's
top-level `await` of `browser_boot.main` (the bootstrap moved to `browser/browser_boot.py`), and
is excluded from both type checkers, which read a top-level `await` as invalid syntax. Still
open: basedpyright warns once per Pyodide import that the stub has no source
(`reportMissingModuleSource`, 18 warnings), the owner's call (a scoped setting for `browser/`,
or stand-in source modules).

**Minor items deferred in sub-plan 3's task reviews** (kept here when the worktree's review
ledger went; each was judged not to block a push), by area:

- Fetching (`fonts/fetch.py`): verified archives are held for the client's whole life; a zip is
  decompressed inside one loop slice (watch it with the large script-pack zips of sub-plan 5); an
  un-injected client under the environment's proxy variables is unverified; the `EOFError` case
  is tested by injection only (Python 3.15's zipfile stops such a file earlier).
- The session (`fonts/session.py`): `close()` has no try/finally if `run_until_complete` raises
  (the executor and loop are then not released; no path reaches it); a session never stepped
  leaves its executor object unreleased (no thread was started); the hung-lookup test fixture's
  join could hang if a test fails before `close`; whether a file is cached is decided when the
  session is made, so a clear during the run is not seen.
- License artifacts (`fonts/font_licenses.py`, the resolver): the mismatch message says SHA-256
  when only the size differs; the corrupt-bundled message no longer prints the actual hash; a
  dead `reason or ''` fallback in `_artifact_set_problems`; the exactly-one license-text test is
  stricter than the spec; no two-games test of the artifact refusal (master decision 5; covered
  per context by other two-game tests); the engine's refusal message is not tested for naming
  the id; the designer invariant covers bundled faces only; the catalog tool skips an empty pin
  without saying so.
- The loader (`fonts/loader.py`): a fetch-only face with downloads off is reported as "no window
  to answer in" (`CONSENT_NOT_ASKED_REASON`) rather than "downloads are off"; Esc does nothing at
  the consent prompt; under `python -m` the command the fixes name is read from `argv[0]`
  (`__main__.py`); each missing font can be logged twice under `--missing-fonts fallback`; the
  consent file's model refuses an unknown key, so a file with one counts as damaged; the async
  quit test was not proven by a planted defect.
- The fallback chain and resolver: Vera answers at the catalog-face step ignoring weight and the
  monospace role; `_on_disk` and `_is_available_for_planning` catch every `ValueError`; under
  `--missing-fonts error` a damaged file whose download fails is reported only by the download's
  reason (the damage is at INFO); a declared game-only id whose game catalog cannot be read
  raises `UnknownFontError` without naming that cause; `_request_for` says "unknown font id"
  after a game-catalog load failure; `UNREADABLE_GAME_CATALOGS_SLOT`'s isolation check was not
  proven by a planted leak.
- Recorded fonts (`resolver.pin_fonts`, the replay driver): a fallback pin names the face, not
  its file's hash; a pinned file ignores the front end's formats (WOFF2, above); a pin's
  `sha256` and `font_id` formats are not validated; `PYGAME_DEFAULT_FACE_ID` and
  `pygame_default_font_path` have two import paths; `pin_fonts`'s docstring overclaims clearing
  earlier answers; an undeclared pin that is listed but missing still refuses a rebaseline though
  NEW drops it; the drop warning compares font ids case-sensitively; `recorded_run_font_ids`
  runs on every plain replay; the engine-face warning can repeat under `--rebaseline`; a
  recording made before fonts were recorded (no `fonts` header) diverges at frame 0
  (`REPLAY_DIVERGED`) rather than refusing with a font reason.
- The cache API and tools (`fonts/font_cache.py`, `replay/tools/font_cache_tools.py`): an empty
  string root means the current folder (`Path('')`), where decision 7 says empty refuses (the
  sound cache's `audio/cache_inventory.py` has the same pattern); `accepted_terms` compares ids
  case-sensitively while `clear` does not; a crashed write's `.writing-` temporary is never
  removed (clear leaves it and its folders) and a symlinked face folder is followed; a face
  copied and then completed with an artifact is reported under "fetched" while rule 10 says
  nothing of it; `FILL_STEP_SECONDS`'s comment says "never a spin"; no test shows the fill
  enforcing the 60 s source deadline; `test_verify_finds_nothing_damaged_in_a_sound_cache`
  means "healthy"; a clear outside a project keeps only the core faces; a game's own clear finds
  itself by its console script only; the project's game timeout (an hour by default) can stall
  a clear; two failed files of one face are reported under the same face name.
- Tests: `tests/fonts` holds the `Scene` default-fonts test (it belongs in `tests/scenes`);
  `src/apps/bitmappy/tests/test_bitmappy_ai_manager.py` keeps local copies of the AI reason
  strings; the mock game classes added for the Tiny5 switch could be real `Scene` subclasses.
- Seen once, not reproduced: three signal and process-group test failures under an agent's
  backgrounded `nox` run (2026-12-08); the next full run passed them. Watch for a repeat.

**To do (found in sub-plan 2; all known gaps, none clips on a shipped face), most impactful
first:**

- **Done (2026-12-06, fix/font-vera-fallback-cache-key):** the Vera fallback (a system font
  SysFont cannot load) of `font`, `pygame_font` and `text_font` was cached under a settings-only
  key while its file depends on the game's resolution of "vera", so a game whose catalog
  overrides `vera` was served another game's Vera font (master decision 5's class; found in
  sub-plan 2's Task 6 review). Now `font` and `pygame_font` share one loader
  (`FontManager._cached_font`) that keys every font made from a file on that file
  (`font_source_file`, which remembers a failed system font per context in
  `SYSTEM_FONT_FALLBACKS_SLOT`), and `text_font` keys on its drawing font's file. Regression
  tests and the class invariant: `tests/fonts/test_font_manager.py` (two games, every entry
  point, both orders; every cache entry keyed on its font's file).
- `FontManager.RENDER_CACHE` (`fonts/font_manager.py`, a class-level dict named in the R9 audit
  row's guard docstring, `tests/test_shared_font_cache_guard.py`) is never read or written:
  find why it exists (`git log -S RENDER_CACHE`), then remove it or give it its use. Found in
  the Vera-fallback fix's sweep (2026-12-06); not removed there.
- **Done (2026-12-06):** the seven engine slots the test harness did not reset. Four now
  are (audio route, wave registry, game-frame clock, render target; each with a test that a
  value one test leaves is gone in the next, proven to fail without the reset). Three stay
  unreset, with their reasons in `HARNESS_RESET_EXEMPT_SLOTS`
  (`tests/test_engine_context_source_guards.py`): live streams (the evidence the
  end-of-test sound check reads and empties), inner channels and the private event queue
  (never written in the default context).
- Per-run font substitution (the owner, 2026-12-06): a line holding a script the chosen face lacks
  draws those characters with another face, chosen by script (sub-plan 5, where the first faces
  for non-core scripts arrive). Sub-plan 3's fallback chain only replaces an unavailable face.
- Live games inside the Arcade (the owner, 2026-12-06: "as long as the arcade calls setup on all of
  the games in its setup, that should be fine"): today only recordings run inner, and a tile's
  replay refuses a missing font (sub-plan 3). When live inner games arrive, the Arcade's
  own start gathers every tile game's declared fonts (each game's `FONTS` and catalog, read from
  the class without running it, as `font-cache-fill` does) into its one loading screen, so every
  tile's fonts are on disk before any tile starts; a test proves a tile never starts with a font
  its loader did not plan.
- A credits or about screen in the wrapper that shows players the font credits their license
  requires (`font_credits`, sub-plan 3): the artifacts with `shown_to_players` set are listed by
  the `font-credits` tool only until then.
- Direction runs (the owner, 2026-12-06) differ from full bidi where sub-plan 6 takes over: a
  number right after an Arabic word in a left-to-right line stays after it ("Hi سلام 12"; full
  bidi puts 12 to the word's left), neutrals at a right-to-left run's edge stay left to right,
  brackets are not mirrored, and a run holding two shaping scripts is shaped in the first
  (`fonts/shaping.py`'s docstring).
- Check the capability probe on the Raspberry Pis' pygame-ce wheels: run
  `tests/fonts/test_font_capabilities.py::test_this_desktop_build_shapes_text` on each Pi (it
  asserts text is shaped, which holds for a HarfBuzz build).
- Ink extents are measured at run time, once per engine context for each font file, size, style
  and font system (`INK_EXTENTS_SLOT`; the presentation forms are not measured: the owner,
  2026-12-06): about 34 ms for Noto Sans at 14 pt in `pygame.freetype`, 11 ms for the Arabic
  fixture, on a desktop, more on a Pi. Next: store the extents on disk (the catalog tool or the
  font cache), and measure what is missing at load in sub-plan 8's loading screen, never in a
  frame.
- Fixed (2026-12-06, `fix/bitmappy-bundle-listening-tunes`): `bitmappy.spec` now bundles
  `src/glitchygames/audio/listening/tunes/` (`--listening-pipes` is a flag on every game, Bitmappy
  included, so it is reachable frozen). The test gap was that the packaging guard covered only
  font files; `test_every_engine_data_file_is_bundled_or_named_as_unread` now sweeps every
  non-Python file in the engine package: bundled in the spec's datas or named, with a reason, in
  `UNBUNDLED_ENGINE_DATA`.
- The frozen Bitmappy has no revision source: `bitmappy.spec` bundles neither
  `_build_info.json` (the build stamp `nox -s build-binary` writes into `src/glitchygames/` around
  the build) nor a usable `_git_archival.txt`, and a frozen app is not a git checkout, so
  `build_info.source_revision` should answer `RevisionSource.UNKNOWN` there (from reading the spec
  and build_info.py; the binary was not built or run). Not a one-line fix: the stamp exists only
  during a build, and the packaging test requires every datas source to exist, so it needs a
  build-time datas entry. Decide with the owner.
- Measuring is unshaped: `size()`, wrapping, cursor positions and fitted layouts use unshaped
  widths (a shaped line is never wider on a shipped face, so there is slack, never clipping).
  Measure shaped, with the pixel-width tests that prove it.
- Shaped lines lose synthetic bold and italic, and use `FontManager.antialias()` rather than a
  freetype font's own flag.
- A system font found by name with no file shapes in pygame's default face.
- Weak references to `pygame.font.Font` (`FontManager.PYGAME_FONT_FILES`) are unverified in the
  browser build: check in sub-plan 4 (builds).
- Devanagari at 14 pt may lose one or two top rows in `pygame.font` (ascent clipping); line
  spacing cannot fix it.
- Combining-mark clusters a Latin face lacks can render up to 40 px tall at 14 pt and reach the
  next line.
- A styled (bold or oblique) face's shaped extent is not measured, and a system `pygame.font`
  text-box font gets no larger height.
- `TextFont`/`TextLine` and the single-line widgets space by `get_height`, not by ink extent.
- Pygame's default font (used only when Vera fails) grows 24/8 to 24/9 in a text box at 24 pt.
- The fixture-font hash test reads `entry.files[0]` only (one file per entry today).

**To do (found in sub-plan 1's final review):**

- `--font-bold` and `--font-italic` on a catalog id (`--font-name noto-sans-regular --font-bold`)
  draw the regular face emboldened or slanted by the renderer, though the catalog has the real
  bold (`noto-sans-bold`). Pick the family member from the catalog by family, weight and italic
  (as `BUNDLED_FACES` does for Vera by hand), falling back to the synthetic style only when the
  catalog has no such member.
- `replay.tools.identity.game_package` (two lines, no replay dependency) belongs in a neutral
  module (beside `engine_context` or in `src/glitchygames/game_identity.py`), so the fonts
  (`font_manager.current_game_package`) and audio (`SceneManager.audio_for`) import it at module
  level instead of inside a function to dodge the replay package's import cycle.
- The loading screen's prompts (sub-plan 3, `fonts/loading_screen.py`) show a face's family,
  description, scripts, designer and copyright line (one shared description), its site and its
  license; the catalog has no player-facing use-terms field (`license.review` is the owner's note
  and is not shown). Add one if a prompt should say what a license's terms allow.
- Catalog tool follow-ups (sub-plan 3):
  - A source guard limiting the real `httpx2.AsyncHTTPTransport()` in tests to the two
    hung-lookup tests in `tests/fonts/test_font_session.py` (the owner, 2026-12-07): every other
    test reaches a font host only through the `tests/fonts/font_hosts.py` doubles.
  - Every engine family must pin a `copyright` artifact (the owner, 2026-12-07; the prompt shows
    the holder from it), but `add --font-path` (a local file, no `--fetch`) cannot write one:
    only `--fetch` derives it from the name table. Monogram's (`licenses/monogram/COPYRIGHT.txt`)
    was added to the catalog by hand. Let a local add derive it the same way.
  - (Done: both prompts, the browser's and the desktop's fetch-only consent prompt, show the
    designer and the copyright holder read from the `copyright` artifact.)
  - Russo One's designer is stored as "Jovanny Lemonad" through `--designer` (the font's name
    record reads "Jovanny lemonad", a typo; Google Fonts lists "Lemonad").
  - The tool always commits a downloaded artifact under `licenses/<family>/`; it cannot write an
    artifact whose origin stays a URL (fetched by the player). `nox -s font-sources` checks such
    artifacts, but only a hand edit can make one.
  - `COPYRIGHT.txt` is one file per family: a second face of the family whose name-table line
    differs is refused, not given its own file.
  - (Done: the core faces' license texts now live under `fonts/licenses/<family>/`.)

## Self-host the font downloads (the owner, 2026-12-05)

The font library (brainstormed 2026-12-05; research in the git-ignored
`.superpowers/font-research/2026-12-05-font-candidates.md`) downloads each font a game declares
from the font's own repository at a commit, its GitHub release or Fontsource (its jsDelivr CDN),
pinned by SHA-256.
**To do:** replicate those files on a host we control and make it the first source, with
the upstream hosts (raw.githubusercontent.com, GitHub releases, GitLab, Fontsource) as fallbacks.
A mirror would also give Monogram a browser-readable source (gitlab.com refuses cross-site
reads; github.com's release downloads do too, which a face on a release would meet). Fontsource itself recommends self-hosting, and a mirror keeps
shipped games working if an upstream host moves or drops a file. Open: where it is hosted (the
docs site's host, a GitHub release of our own, or a bucket), how the manifest names it, and how a
mirror is refreshed and checked against the pinned hashes.

## A /font command in the console (the owner, 2026-12-05)

The in-game console (`ai_console.py`, backtick; today read-only but for `/sprite`) gains
`/font <face>`: switch the running game's font to a catalog face by id (`/font noto-sans-regular`,
`/font press-start-2p-regular`), with `/font` alone listing the faces available (cached, bundled
or the game's own) and the current one. Needs the font library's resolver
(plans/2026-12-05-font-library.md, sub-plan 1) and, for faces not yet on disk, its fetcher and
loading screen (sub-plans 3 and 8). Open: a font change alters every frame's pixels, so it must
reach replays the way `/sprite` does (a recorded event, `events/sprite_spawn.py`) or be marked
presentation and kept out of compared frames; whether it changes `--font-name` for the session
only or is saved; and how text widgets that measured their lines re-measure (the text box keeps
its ink extent per font, so it re-measures on a new font already).

## The engine holds the game behind the host's proxy (the owner, 2026-12-05)

Today `GameEngine.game` is a plain public attribute holding the game's own scene class
(`engine/game_engine.py`), read directly for the caption, icon, name, inner-game count and window
messages, by the sound cache (each game's folder, `scenes/scene.py`) and by the font lookup
(`fonts/font_manager.py` `current_game_package`, the one place fonts reach the game). The owner's
direction: the engine and everything outside the game reach it only through a wrapped proxy game
object owned by the game host (`host.py`), and the real game is stored in a name-mangled dunder
attribute so a direct reference is hard to get. This fits the host's purpose (an outer layer acting
on the game without the game knowing: plans/2026-10-23-game-host-and-browser-runner.md). Why (the
owner, 2026-12-05): the wrapper must be in every call, so every access goes through the wrapper,
which proxies to the game; the dunder makes bypassing it hard. Open, for its plan: how the proxy
forwards (explicit members or a general forwarder) and how a test proves no reader bypasses it (a
guard like tests/test_engine_doors.py); every reader moves to the proxy together (the engine's, the
sound cache's and fonts', which stay in agreement).

## The put-back of second copies: two latent limits (found 2026-12-12, review of fix/pytester-follow-ups)

`put_back_second_copies` (`tests/module_copies_guard.py`, run after every test by the harness;
bugs/2026-12-12-a-restore-of-sys-modules-dropped-a-module-its-package-kept.md) has two limits that
nothing in the suite triggers today:

- [ ] A fixture wider than one test that holds a `sys.modules` patch gets a false report. Trigger:
  a class-, module- or session-scoped fixture holding `patch.dict(sys.modules, {'glitchygames.x':
  stub})`; the check names its tests, and the put-back sets the package's attribute to the stub
  (or deletes the real one for a non-module stub), so the next innocent test is named when the
  scope ends. Fix (the review's): state the limit in the function's docstring and the bug record,
  as `tests/leaked_state_guard.py` does for its states; or skip names a live wider-scoped patch
  holds.
- [ ] Deleting an alias removes a name the next import does not bring back. Trigger: a package
  exposes a submodule under another name (`pkg.short = pkg.long_name`) and that copy leaves
  `sys.modules`; the put-back deletes `pkg.short` and later `from pkg import short` fails. Fix
  (the review's): delete only when `attribute == name.rpartition('.')[2]`; for an alias, rebind
  when `sys.modules` has the name, otherwise leave it and report.

## A playback scene whose setup fails keeps the input focus (found 2026-12-15)

- [ ] A scene whose `setup()` raises is never cleaned up. In a playback scope the live game goes on
  with the key repeat and text input that scene took
  (bugs/2026-12-15-a-playback-scene-whose-setup-fails-keeps-the-input-focus.md, with two fix
  options; `TestAPlayedSceneWhoseSetupFails` in `tests/replay/test_playback_scope.py` is the strict
  xfail to turn green).
