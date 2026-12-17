# A Widget Pressed and Let Go Elsewhere Stays Dragging or Pressed

- **Description**: A scene handed a mouse release only to the sprites under the pointer, so the widget
  that got the press never learned of a release anywhere else. A `SliderSprite` went on dragging (a
  later move over it changed its value from 13 to 199 in the reproduction), and so did a
  `MultiLineTextBox`'s scrollbar; a `ButtonSprite` and a `TextBoxSprite` stayed drawn pressed. The other
  way round, a sprite under a release whose press it never got took it as a click: a `CheckboxSprite`
  ticked. In Bitmappy the prompt box's scrollbar went on dragging and a menu item (New, Save, Load)
  kept the keyboard focus (`Scene.has_keyboard_focus`), so Esc and Q no longer quit.
- **Status**: Fixed 2026-12-16 on the coordinator's ruling: pointer capture, as desktop toolkits do it.
  Found in review on 2026-12-16; older than that day's release change.
- **Priority**: Medium. Every game with a slider, a text box with a scrollbar or a button shows it
  (Bitmappy's sliders did not: its editor already let go of every slider on any release).
- **Reproduction** (real frames, the engine's frame loop, buttons 1 to 3; each failed before the fix):
  - `TestASliderLetGoOfBesideItself` in `tests/ui/test_ui_sliders.py`: pressed at 13, let go of over an
    empty place, the button or the notes box, then a move over it: `(True, 199)`, expected
    `(False, 13)`.
  - `TestAScrollbarLetGoOfOutsideTheBox` in `tests/ui/test_multiline_textbox.py`.
  - `TestAWidgetPressedAndLetGoOfElsewhere` in `tests/ui/test_widgets.py`: the button and the text box
    drawn pressed (screen pixels), the checkbox ticking on another widget's press.
  - `TestPointerCapture` in `tests/scenes/test_scene_mouse_events.py`: buttons 1, 2 and 3 through the real
    mouse manager.
  - `TestAWidgetPressedInTheEditorAndLetGoOfElsewhere` in
    `src/apps/bitmappy/tests/test_bitmappy_editor_scene.py`: the prompt box's scrollbar, and the New
    menu item.
  - Not broken: `ColorWellSprite` and `TabControlSprite` keep no press state; Bitmappy's canvas
    (BUGS.md #120) and sliders were already let go of on any release; its film strip acts on the press.
- **Root Cause**: `Scene`'s release handlers hit-tested the release (`_sprites_under_release`), never
  asking where the press went. Nothing recorded which sprites got a press.
- **Solution**: `Scene.hand_press_to_sprites` notes the sprites under each press, by button and by the
  release handler paired with the press handler (the button's own, or `on_mouse_button_up_event`), and
  `Scene.hand_release_to_pressed_sprites` hands the release to them, wherever it is, once.
  - A sprite removed before the release gets none; a hidden one still does, to end what the press
    began. A release whose press went to no sprite goes to the stub, as a release over nothing did.
  - A click is a press and its release over the same sprite: `RootSprite.is_release_over_sprite`.
    `Sprite`'s click callbacks and `CheckboxSprite` ask it, so a press let go of elsewhere only ends the
    press. `InputDialog` does not (its test `test_click_outside_input_box_deactivates` hands it a
    release outside the dialog and expects the box to let go of the focus), so a press on the dialog let
    go of outside it now deactivates the box: an owner call.
  - Bitmappy's editor hands out its left presses and releases through the same two methods.
  - Kept as they were: a release kept while a takeover was up reaches no sprite (the owner, 2026-12-13),
    and its capture ends unused; transitions and `HeldPresses` decide, as before, whether the scene gets
    the release at all.
  - Two releases have no press noted and are still hit-tested, so no existing test changed: one whose
    press a scene's override handed out without `hand_press_to_sprites` (the pause screen tests' games),
    and one pressed before the scene began.
- **Where the record lives**: in the scene, not in `HeldPresses` or the mouse manager's state, which
  the brief preferred. `HeldPresses` is the scene manager's, says only which scene (or nobody) got a
  press, is swapped for a playback scope's, and pops a release before the scene sees it; a kept
  release arrives long after. The mouse manager outlives scenes ("A press in one scene let go in the
  next", plans/future-work.md). The sprites belong to one scene, so their record does too; a new press
  of the button replaces it, and its release removes it.
- **Tests**: the reproductions above; `TestEveryPressGetsItsReleaseOnce` in `tests/ui/test_widgets.py`,
  the invariant: over seeded random presses, moves and releases of buttons 1 to 3 over the widgets, each
  press's sprites get its release exactly once through each of its two handlers, no other sprite gets
  one, and once every button is up no widget is dragging or drawn pressed (a fresh seed each run, every
  seed saved after a failure in `tests/ui/fixtures/regressed_seeds/`, and ten fixed ones).
- **Existing tests touched, expectations unchanged**: two `Sprite` callback tests in
  `tests/sprites/test_sprite_core.py` handed a `Mock` event with no position; it now has one over the
  sprite. Bitmappy's hand-built editors (`mock_editor` in `test_bitmappy_editor_scene.py` and
  `test_bitmappy_event_handlers.py`) skip `Scene.__init__`: they now start the capture's two fields as it
  does, and six of their tests' events gained `button=1` (every mouse button event has one); the two
  `test_delegates_to_sprites` put their stand-in sprite in `all_sprites`, as the hit test would find it.
- **Test gap**: every release test handed a release to a widget, or posted it over the widget that got
  the press; none let go of a press anywhere else. The widget tests called the handlers directly.
- **Defect class**: state a press starts that only a release delivered by hit test ends, and a release
  acted on whatever got its press. Siblings:
  - Covered: `Scene`'s handlers for buttons 1 to 3 and the generic one, `Sprite`'s click callbacks (every
    dialog's buttons), `CheckboxSprite`, Bitmappy's left button.
  - Open, to-dos in plans/future-work.md: a release kept while a takeover was up leaves a captured
    widget pressed (the owner's ruling); a scene switched away from with a button held leaves its
    widget pressed; a lone release (pressed before the scene) is still hit-tested, so a checkbox ticks
    on it; `ConfirmationDialogScene` chooses the button under any left release; Bitmappy's right
    release samples or toggles onion skin on the film strip under it, whatever got the press.
  - Not captured, by the ruling's scope: motion and drags go to the sprites under the pointer, so a
    slider dragged off its track stops following until the pointer is back.
