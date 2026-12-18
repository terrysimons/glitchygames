# A Bare Input Box Takes No Click and No Key Release

- **Description**: an `InputBox` placed straight on a plain `Scene` (no owner forwarding input to
  it) cannot be used as a player uses it:
  - a click on it does not give it the focus, so typing goes nowhere;
  - given the focus another way, Tab or Escape does not take the focus from it, so the player can
    only leave it by clicking elsewhere (and Escape, which the box holds, does not quit either).

  Every shipped use works, because each owner forwards the input itself: `InputDialog` and the
  text-input demo activate the box on a release, and the dialog scenes and the demo hand it key
  releases. A game that builds the box as it builds a button or a `MultiLineTextBox` gets neither.
- **Status**: Open. Shown by strict xfails; the fix waits for the owner's choice.
- **Priority**: Low. No shipped game, demo or app places a bare box; the widget is public API.
- **Reproduction** (2026-12-18, macOS, dummy driver, input posted with `recording.post_input_event`
  on the running widget stage, one frame per event): `tests/ui/test_ui_input.py`,
  `TestABareInputBoxOnAPlainScene`. A click on the box then typing "hi": `is_active` False, text
  empty. A box given the focus with `activate()`, a typed "a" arrives (the scene hands a focused
  sprite its key presses), then Tab or Escape pressed and let go: `is_active` still True. All three
  fail with `--runxfail`; all three pass with both root causes planted fixed (the plants were
  reverted).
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
- **Fix options** (owner's choice): see the triage report. In short: the box takes the focus on its
  own left-button release over itself (`on_left_mouse_button_up_event` with
  `is_release_over_sprite`), and the scene hands a key release to the sprite that took its press
  (key capture, as the mouse's pointer capture does).
- **Reporter**: Found 2026-12-18 by the round-1 move of the UI tests onto the running stage
- **Date Reported**: 2026-12-18
- **Files**: `src/glitchygames/ui/inputs.py`, `src/glitchygames/scenes/scene.py`
