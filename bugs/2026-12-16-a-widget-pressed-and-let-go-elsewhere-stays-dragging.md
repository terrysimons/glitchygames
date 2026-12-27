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
    `src/apps/bitmappy/tests/test_bitmappy_editor_scene.py`: the prompt box's scrollbar, the New menu
    item, and press-on-one-item, let-go-over-another pairs (found in review: with capture alone, Load
    pressed and let go of over New opened the Load dialog and left New holding the keyboard; before
    capture, the same gesture opened New's and left Load holding it).
  - Not broken: `ColorWellSprite` and `TabControlSprite` keep no press state; Bitmappy's canvas
    (BUGS.md #120) and sliders were already let go of on any release; its film strip acts on the press.
- **Root Cause**: `Scene`'s release handlers hit-tested the release (`_sprites_under_release`), never
  asking where the press went. Nothing recorded which sprites got a press.
- **Solution**: `Scene.hand_press_to_sprites` notes the sprites under each press, by button and by the
  release handler paired with the press handler (the button's own, or `on_mouse_button_up_event`), and
  `Scene.hand_release_to_pressed_sprites` hands the release to them, wherever it is, once.
  - A sprite removed before the release gets none; a hidden one still does, to end what the press
    began. A release whose press reached the scene but went to no sprite goes to the stub, as a
    release over nothing did.
  - A click is a press and its release over the same sprite: `RootSprite.is_release_over_sprite`.
    `Sprite`'s click callbacks and `CheckboxSprite` ask it, so a press let go of elsewhere only ends the
    press. `InputDialog` does not (its test `test_click_outside_input_box_deactivates` hands it a
    release outside the dialog and expects the box to let go of the focus). No shipped scene reaches
    it: every dialog scene that holds one overrides `on_mouse_button_up_event` without calling
    `Scene`'s, so only a plain `Scene` holding an `InputDialog` sees the change (a press on the dialog
    let go of outside it deactivates the box).
  - Menus: a `MenuItem` is chosen by a press and its release over it (it asks whether it held the
    press, `is_active`, and `is_release_over_sprite`). Pressed on one item or on the bar and let go of
    over another, the `MenuBar`, which got the press too, hands that item the release, so it is
    chosen, as a desktop menu chooses the item under the release (the coordinator's ruling, for the
    owner to confirm; the alternative, choosing nothing, as buttons do, is dropping that hand-over).
    No item stays held either way. Whether an item already took the release is asked of the release
    (`MenuItem.ended_its_press_with`), not of `is_active`: the scene hands the release to the bar and
    its items in their group's order, and with an item ahead of the bar, a plain click on it chose it
    twice (found in the review's second round; `TestEveryMenuChoiceIsMadeOnce` in
    `tests/ui/test_menubar_events.py` runs the bar first, the items first and the bar between them).
  - Bitmappy's editor hands out its left presses and releases through the same two methods.
  - Kept as they were: a release kept while a takeover was up reaches no sprite (the owner, 2026-12-13),
    and its capture ends unused; transitions and `HeldPresses` decide, as before, whether the scene gets
    the release at all.
  - The scene manager notes each press the active scene gets (`Scene.record_mouse_press`, as
    `record_key_press` does for keys) and forgets it after the release (`forget_mouse_press`). A
    release with no sprites noted for its handler goes where the other half of the same release went
    (#407's protection: a widget the first half's callback opened under the pointer gets nothing); else,
    if its press reached the scene (an override handed it out without `hand_press_to_sprites`), to the
    sprites under it; else (a lone release: pressed before the scene began, on a scene left since, or
    on a takeover gone since: `Scene.release_is_lone`) nowhere, quietly: no sprite, and not the
    stub, so nothing raises under `--no-unhandled-events`, as a key release whose press never reached
    the scene does (the owner's strict form, 2026-12-17; the review's round 2 caught a first version
    that reported it).
  - A scene left for good forgets its presses and their sprites (`forget_mouse_presses`, at its
    cleanup), so a widget is not held by a scene shown again later; one waiting behind a takeover keeps
    them.
- **Where the record lives**: in the scene, not in `HeldPresses` or the mouse manager's state, which
  the brief preferred. `HeldPresses` is the scene manager's, says only which scene (or nobody) got a
  press, is swapped for a playback scope's, and pops a release before the scene sees it; a kept
  release arrives long after. The mouse manager outlives scenes ("A press in one scene let go in the
  next", plans/future-work.md). The sprites belong to one scene, so their record does too; a new press
  of the button replaces it, its release removes it, and the scene's cleanup drops it: an entry exists
  only while `HeldPresses` says the button is down and was given to this scene.
- **Tests**: the reproductions above; `TestEveryPressGetsItsReleaseOnce` in `tests/ui/test_widgets.py`,
  the invariant: over seeded random presses, moves and releases of buttons 1 to 3 over the widgets, each
  press's sprites get its release exactly once through each of its two handlers, no other sprite gets
  one, a click (the button's report, the checkbox's tick) happens exactly when a left press and its
  release are both over the widget, and once every button is up no widget is dragging or drawn pressed
  (a fresh seed each run, every seed saved after a failure in `tests/ui/fixtures/regressed_seeds/`, and
  ten fixed ones). `test_clicks_over_the_menus_choose_as_a_menu_does` in Bitmappy's editor tests, the
  same over its menus, color well and canvas: a choice exactly for a left press on the bar let go of
  over an item, that item, and no item held after. `TestAMousePressTheSceneWasGiven` in
  `tests/engine/test_engine_event_system.py` (one release per press, a scene left while a widget was
  held, #407's protection with a scene that hands out presses itself) and
  `test_a_kept_mouse_release_ends_the_capture_of_its_press` in
  `tests/scenes/builtin_scenes/test_pause_screen.py`.
- **Existing tests touched, expectations unchanged**: two `Sprite` callback tests in
  `tests/sprites/test_sprite_core.py` handed a `Mock` event with no position; it now has one over the
  sprite. Bitmappy's hand-built editors (`mock_editor` in `test_bitmappy_editor_scene.py` and
  `test_bitmappy_event_handlers.py`) skip `Scene.__init__`: they now start the capture as it does
  (`forget_mouse_presses`, and no kept release), and six of their tests' events gained `button=1` (every
  mouse button event has one); the two `test_delegates_to_sprites` put their stand-in sprite in
  `all_sprites`, as the hit test would find it.
- **Existing tests whose expectations changed, with the owner's yes (2026-12-17)**:
  - `tests/engine/test_engine_event_system.py`, `TestAPlainSceneHandsOverAMouseRelease`:
    `test_a_release_over_another_widget_goes_to_that_one_only`, renamed
    `test_a_release_over_another_widget_goes_to_the_pressed_one_only` (pressed on the first, let go on
    the second: the first gets it, not the second) and `test_a_release_over_nothing_still_raises` for both
    scenes (a release over nothing raises when its press, too, was over nothing; one pressed on a
    widget goes to it).
  - `tests/ui/test_menubar_events.py`: `test_button_up_with_menu_item_collision` (the bar's release
    over an item that did not hold the press chooses it, and the item is up again, not left open),
    `test_button_up_invokes_callback` and `test_button_up_posts_menu_event` (an item let go of over
    another chooses nothing; a choice needs the item's own press and release). BUGS.md #165 says its
    pinned check changed on purpose.
  - `tests/ui/test_widgets.py`: `test_menuitem_left_button_up_runs_the_menu_item_callback` (the item
    is pressed before its release).
  - The strict form for lone releases (none, instead of the sprites under them) changed seven more,
    which handed a scene a release with no press: each now notes the press first
    (`Scene.record_mouse_press`, as the scene manager does), every assertion kept.
    `test_delegates_to_collided_sprites` for buttons 1 to 3 in
    `tests/scenes/test_scene_mouse_events.py`, `test_a_release_kept_from_the_generic_handler_does_not_steer_the_next_one`
    and `test_a_release_over_a_sprite_with_no_handlers_skips_it` in
    `tests/engine/test_engine_event_system.py`, and the two Bitmappy `test_delegates_to_sprites`.
  - The strict form also settles plans/future-work.md's "a press only a takeover had, let go after the
    hand-back": the game never got the press, so no sprite of it gets the release
    (`test_a_release_whose_press_the_scene_never_saw_goes_nowhere_quietly` in
    `tests/scenes/builtin_scenes/test_pause_screen.py`, in real frames for a button held through a
    switch, a fade, and a pause and resume: nothing raises, no sprite gets it, the next click is the
    sprite's; the game's own handlers still hear of it).
- **Test gap**: every release test handed a release to a widget, or posted it over the widget that got
  the press; none let go of a press anywhere else. The widget tests called the handlers directly.
- **Defect class**: state a press starts that only a release delivered by hit test ends, and a release
  acted on whatever got its press. Siblings:
  - Covered: `Scene`'s handlers for buttons 1 to 3 and the generic one, `Sprite`'s click callbacks (every
    dialog's buttons), `CheckboxSprite`, Bitmappy's left button.
  - Covered in the review's round: `MenuItem` and `MenuBar` (the sweep had missed them).
  - Open, to-dos in plans/future-work.md: a release kept while a takeover was up leaves a captured
    widget pressed (the owner's ruling); a scene switched away from with a button held leaves its
    widget pressed (its presses are forgotten at its cleanup, but the widget is not told);
    `ConfirmationDialogScene` chooses the button under any left release; Bitmappy's right release
    samples or toggles onion skin on the film strip under it, whatever got the press; three hit tests
    that should agree (`is_release_over_sprite`, `sprites_at_position`, and the replay-ghost fix's
    `sprites_under_pointer`, which leaves out sprites with no mouse handlers): once that fix lands,
    phrase the click test through its rule.
  - Not captured, by the ruling's scope: motion and drags go to the sprites under the pointer, so a
    slider dragged off its track stops following until the pointer is back.
    Drags and drops are captured since 2026-12-18
    (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md); motion is not.
