# A Bare Input Box Takes No Click and No Key Release

- **Description**: an `InputBox` placed straight on a plain `Scene` (no owner forwarding input to
  it) cannot be used as a player uses it:
  - a click on it does not give it the focus, so typing goes nowhere;
  - given the focus another way, Tab or Escape does not take the focus from it, so the player can
    only leave it by clicking elsewhere (and Escape, which the box holds, does not quit either).

  Every shipped use works, because each owner forwards the input itself: `InputDialog` and the
  text-input demo activate the box on a release, and the dialog scenes and the demo hand it key
  releases. A game that builds the box as it builds a button or a `MultiLineTextBox` gets neither.
- **Status**: Fixed (2026-12-18, `fix/undispatched-input-handlers`), to the owner's choice (A, B
  and D of the triage; the dead handlers stay, listed).
- **Priority**: Low. No shipped game, demo or app places a bare box; the widget is public API.
- **Reproduction** (2026-12-18, macOS, dummy driver, input posted with `recording.post_input_event`
  on the running widget stage, one frame per event): `tests/ui/test_ui_input.py`,
  `TestABareInputBoxOnAPlainScene`. A click on the box then typing "hi": `is_active` False, text
  empty. A box given the focus with `activate()`, a typed "a" arrives (the scene hands a focused
  sprite its key presses), then Tab or Escape pressed and let go: `is_active` still True. The three
  were strict xfails first; they pass now.
- **Root Cause**: two handlers the engine never calls.
  - `InputBox.on_mouse_up_event` (`src/glitchygames/ui/inputs.py`) is the box's only way to take
    the focus from the mouse. `on_mouse_up_event` is no mouse event the engine has: the mouse
    interface (`MouseEvents`) and the scene's pointer capture send `on_mouse_button_up_event` and
    `on_left_mouse_button_up_event`. Nothing in the source calls the box's handler; its owners call
    `activate()` themselves (`InputDialog` scenes through `_give_the_box_back_the_keys`, the
    text-input demo in its own `on_mouse_button_up_event`).
  - `InputBox.on_key_up_event` lets go of the focus on a Tab or Escape release. `Scene` hands a
    focused sprite (`is_active`) its key presses (`_handle_focused_sprite_events`) but never its
    releases: `Scene.on_key_up_event` only decides whether Q or Escape quits. The asymmetry has
    been there since the focus handling came in (#50, #71); no plan, doc or bug record gives a
    reason for it.
- **Test gap**: the box's tests called `on_mouse_up_event` and `on_key_up_event` by hand, so they
  proved the handlers' bodies and never that anything delivers the input. The round-1 move of the
  UI tests onto the running stage (`tests/ui/running_widgets_support.py`) found it: those calls
  stayed as `MOUSE_UP_FROM_THE_OWNER` and `KEY_RELEASE_FROM_THE_OWNER` contract keeps in
  `tests/test_tests_post_input_through_the_engine.py`.
- **Defect class**: a public input handler on an engine sprite that no dispatch path can reach,
  so the behavior it holds exists only for an owner that knows to call it. The sweep of every
  `on_*_event` on the engine's sprites and widgets (the triage report for this item) found these
  two as the only ones whose missing call changes what a player can do; the rest of the unreached
  handlers are log-only stubs, interface stubs, or forwarded by their only owner. A related class,
  on handlers that are reached but not for every case (the mouse manager hands a motion only to the
  topmost sprite under the pointer), is the round-1 MultiLineTextBox hover and slider-drag xfails.
- **Fix** (the owner's choice, 2026-12-18):
  - Key capture: `Scene._handle_focused_sprite_events` notes the sprite each key's press went to,
    and `Scene.on_key_up_event` hands the release to it (`hand_key_release_to_pressed_sprite`),
    even when the press ended its focus (Escape in a `MultiLineTextBox`) or another sprite has the
    focus now. A sprite removed before the release gets none; a release whose press no sprite took
    goes to none. The captures go when the scene is left for good (`forget_key_captures`, beside
    `forget_mouse_presses`), and survive a takeover, so a release kept while a pause screen was up
    reaches the sprite. A scene that hands keys out itself (the dialog scenes, the text-input demo)
    notes none, so nothing gets a release twice.
  - `InputBox.on_left_mouse_button_up_event` activates the box when the release is over it, as a
    button's click does (`is_release_over_sprite`). `on_mouse_up_event` stays for an owner that
    forwards a release itself.
  - The class guard: `tests/test_sprite_input_handlers_are_reachable.py` drives a probe sprite on
    the running stage and fails on any engine sprite handler that is neither reached nor listed in
    `UNREACHED_HANDLERS` with its reason, and on a listed one that is reached now or gone. The 25
    dead handlers are listed as "dead: to decide".
- **Review fix round** (2026-12-18, review of the fix):
  - Holding Escape after a text box took its press still quit, with the game's key repeat on: the
    box gives the repeat back as Escape ends its typing, SDL repeats the held key to a scene with
    nothing focused, `record_key_press` noted the repeat as the scene's own press, and the release
    (handed to the box by the capture) then quit. Root cause: a repeat was treated as a new press.
    Fix: `HeldPresses` tells a repeat (the control already down) and `SceneManager.is_key_repeat`
    reports it; `SceneManager.on_key_down_event` records no repeat, and
    `Scene._handle_focused_sprite_events` hands a captured key's repeats to its sprite, focused or
    not, so they never reach the scene's own key actions. Test gap: the capture tests pressed each
    key once, with key repeat off.
  - A capture whose release a scene's own `on_key_up_event` took without the base's went stale and
    was handed out at a later release: a new (non-repeat) press of the key now ends it.
  - The capture holds its sprite weakly, so a killed sprite is not kept alive by a held key.
  - Sweep of the other scene-level key actions for a captured or focused key's repeat or release
    reaching them: the scene's own key hook (`_handle_scene_key_events`) was reached by the
    repeat, fixed with the above. Not reached or latent: F3 and F4 (the debug overlay) are gated by
    a focused sprite, not a capture, so a repeat of F3 or F4 after a sprite ended its focus on it
    would toggle the overlay (no engine sprite ends its focus on them); Bitmappy hands its debug
    box keys itself (no capture), and sets no key repeat, so a held Escape gives no repeat after
    the box lets go; its quit is covered by the repeat not being recorded. The text-input demo's
    `InputBox` lets go of the focus on the release, not the press. The pause and game-over
    screens, the AI console (which filters raw events) and the games have no focused sprites.
- **Re-review fix round** (2026-12-18):
  - A key's release lost at a window focus loss made the key's next press count as a repeat: it
    went to the sprite that took the old press, and after a scene change an Escape did not quit.
    `HeldPresses` now forgets the keys held at `WINDOWFOCUSLOST`. The scene's captures are not
    cleared there: the next (new) press already ends a stale capture, and a release that does come
    late still reaches its sprite.
  - Holding F3 or F4 with key repeat on toggled the debug overlay at the repeat rate. A repeat of
    an overlay key now goes where its press went (`SceneManager.on_key_down_event`): the overlay's
    does nothing, a sprite's goes to the sprite, which also closes the latent case of a sprite that
    ends its focus on F3 or F4.
  - Behavior change: Q held from the game into a pause, and let go of on the pause screen, no
    longer quits from it. Its repeats on the pause screen are no new press, so the pause screen
    never records it (`HeldPresses`, bugs/2026-12-16-key-repeat-on-a-pause-screen-leaves-the-games-key-held.md);
    the pause screen's own Escape, which acts on its press, is unchanged.
- **Tests**: `TestABareInputBoxOnAPlainScene` (`tests/ui/test_ui_input.py`: the click, a press let
  go of elsewhere, Tab and Escape); `TestKeyCapture` (`tests/scenes/test_scene_focus.py`: the
  release once to the taker, after a press that ended its focus, not to the sprite focused now, none
  to a removed sprite, none when no sprite took the press);
  `test_a_kept_key_release_goes_to_the_sprite_that_took_its_press`
  (`tests/scenes/builtin_scenes/test_pause_screen.py`). Six failed before the fix; the removed-sprite
  and kept-release tests each failed with their own check planted away. The review round adds, in
  `TestKeyCapture`: Escape held in a `MultiLineTextBox` with key repeat on never quits; a captured
  key's repeats go to its sprite, not the scene's key hook; a new press ends a capture whose
  release the scene took itself; a scene left for good forgets its captures; a held key keeps no
  killed sprite alive. Each failed with its part of the fix planted away (the repeat recorded, the
  repeat not handed to the sprite, the stale capture kept, `forget_key_captures` not called, a
  plain dict). The re-review round adds `test_a_press_after_the_window_lost_the_focus_is_a_new_press`
  and `test_escape_after_the_window_lost_the_focus_and_the_scene_changed_quits` (both fail without
  the forgetting), and `TestOverlayKeysHeldWithKeyRepeat` (`tests/debug/test_manager_overlay.py`:
  F3 and F4 held act once; a repeat of an F3 a sprite took stays with it), all three failing
  first.
- **Reporter**: Found 2026-12-18 by the round-1 move of the UI tests onto the running stage
- **Date Reported**: 2026-12-18
- **Files**: `src/glitchygames/ui/inputs.py`, `src/glitchygames/scenes/scene.py`
