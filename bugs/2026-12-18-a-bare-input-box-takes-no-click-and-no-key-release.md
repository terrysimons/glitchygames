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
- **Tests**: `TestABareInputBoxOnAPlainScene` (`tests/ui/test_ui_input.py`: the click, a press let
  go of elsewhere, Tab and Escape); `TestKeyCapture` (`tests/scenes/test_scene_focus.py`: the
  release once to the taker, after a press that ended its focus, not to the sprite focused now, none
  to a removed sprite, none when no sprite took the press);
  `test_a_kept_key_release_goes_to_the_sprite_that_took_its_press`
  (`tests/scenes/builtin_scenes/test_pause_screen.py`). Six failed before the fix; the removed-sprite
  and kept-release tests each failed with their own check planted away.
- **Reporter**: Found 2026-12-18 by the round-1 move of the UI tests onto the running stage
- **Date Reported**: 2026-12-18
- **Files**: `src/glitchygames/ui/inputs.py`, `src/glitchygames/scenes/scene.py`
