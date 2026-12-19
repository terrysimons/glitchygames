# A Widget Stops Hearing the Pointer Once It Leaves

- **Description**: On a plain `Scene`, a widget hears nothing of the pointer once the pointer is off
  it, even while it holds the press that began a drag.
  - A `SliderSprite` dragged past its end stops where the pointer left it: its value stops short of
    0 or 255. The clamp in `SliderSprite._set_value_from_mouse` (`src/glitchygames/ui/sliders.py:389`)
    is never reached through the engine.
  - A `MultiLineTextBox`'s scrollbar thumb dragged out of the box stops where the pointer left the
    box.
  - A `MultiLineTextBox` stays drawn hovered after the pointer leaves it.
- **Status**: Fixed 2026-12-18, the owner's option 1 plus one drag rule for every button (below,
  **Solution**). Triaged the same day.
- **Priority**: Medium. Every game outside Bitmappy that uses a slider or a scrolling text box shows
  it. Bitmappy does not: its editor scene hands every motion and drag to every visible sprite
  itself.
- **Reproduction**: real input through the engine's input path (`post_input_event`, then a running
  frame). Each test was a strict xfail on the bug (each failed before the fix with the assertion
  quoted), with a passing control beside it where one fits; all pass now:
  - Slider: `test_click_and_drag_set_the_value_and_call_on_change` in `tests/ui/test_widgets.py`
    (pressed at the right end and dragged to x=0: the value stays 255, expected 0). The control is
    `test_click_and_drag_to_the_left_end_set_the_value_and_call_on_change`, which drags to the
    slider's own left end and passes.
  - Hover: `test_the_pointer_leaving_the_box_clears_its_hover` in `tests/ui/test_widgets.py`.
  - Scrollbar: `TestAScrollbarDraggedOutOfTheBox` in `tests/ui/test_multiline_textbox.py`. Dragged
    20 pixels above the box, `scroll_offset` stays 38, expected 0. Dragged to the box's top row
    (the control), it reaches 0.
  - Engine level: `TestADragFollowsItsPress` in `tests/scenes/test_scene_mouse_events.py`. The
    sprite that took a left press got `[]` for both its left drags and its left drops when the
    drag and the release were beside it, expected `[(400, 300)]`. Over itself (the control), it got
    both. With the fix it covers buttons 1 to 3 and the generic handlers, and a sprite under the
    drag that did not get the press: run on the Scene from before the fix, the three "over another
    sprite" cases failed and the three "over the sprite" ones passed.
- **Evidence**: the triage traced every sprite handler the mouse manager called
  (`call_sprite_handler`), and every `Scene.on_left_mouse_drag_event` with the sprites under the
  pointer. The probe was temporary and was not kept.
  - Slider: press at (265, 24), then a motion to (0, 24) with the left button held. The calls were
    `SliderSprite.on_mouse_unfocus_event`, then the backdrop's `on_mouse_focus_event` and
    `on_mouse_motion_event`. The scene's left drag found only the backdrop under (0, 24). Afterward
    the slider had `dragging=True`, value 255, and changes `[('R', 255)]`: it never heard the
    motion.
  - Hover: a motion to (700, 400) called `MultiLineTextBox.on_mouse_unfocus_event`, then the
    backdrop's focus and motion handlers. Afterward `is_hovered` was still True. The engine did
    tell the box that the pointer left; the box does not listen for it.
- **Root Cause**: two causes, not the one shared cause first suspected.
  1. Drag and motion are not captured (the slider and the scrollbar). The release is captured: it
     goes to the sprites the press was handed to, wherever the pointer is then
     (`Scene.hand_release_to_pressed_sprites`, 2026-12-16). Motion, drags and drops are still hit
     tests:
     - Motion: `MouseEventManager.MouseEventProxy.on_mouse_motion_event` hands it only to the
       topmost sprite under the pointer (`src/glitchygames/events/mouse.py:103`, `:117`).
     - Drags: `Scene.on_left_mouse_drag_event` uses the topmost sprite under the pointer
       (`src/glitchygames/scenes/scene.py:5303`). The generic, middle and right drags use every
       sprite under it (`:5269`, `:5341`, `:5379`).
     - Drops: `:5285`, `:5321`, the middle drop and the right drop (`:5382`) use the sprites under
       the release.

     The scope of that pointer-capture fix left this out on purpose
     (bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md: "Not captured, by
     the ruling's scope"; plans/future-work.md). That reason was the fix's scope, not a design
     constraint, so it no longer holds.
  2. The hover is cleared only by a motion outside the box (the text box's hover). The engine
     already tells a sprite the pointer left it: `on_mouse_unfocus_event`, from the mouse
     manager's focus tracking (`mouse.py:109-113`; BUGS.md #199). `MultiLineTextBox` keeps its
     hover only in `on_mouse_motion_event` (`src/glitchygames/ui/text_widgets.py:2040-2047`), and
     the motion outside the box that would clear it never comes. It does not override
     `on_mouse_unfocus_event`, so it inherits `RootSprite`'s silent one.
- **Test gap**: the widget tests called the handlers directly, with any position (the clamp, and
  "motion outside clears the hover", were reached only that way). The engine-level drag tests
  (`tests/scenes/test_scene_mouse_events.py`) handed the scene a drag already positioned over the
  sprite. No test started a drag on a sprite and moved off it through the real frame loop. The
  pointer-capture invariant (`TestEveryPressGetsItsReleaseOnce`) checks releases only.
- **Defect class**:
  - Property (a), capture: every sprite a press was handed to gets every drag of that press, and
    its drop, until the release, wherever the pointer is. Today this holds for the release only.
  - Property (b), hover: a sprite drawn hovered stops being drawn hovered when the pointer is no
    longer over it. A widget's hover state follows the focus and unfocus the engine sends, not
    motions it will never get.
- **Sweep**: every `on_mouse_motion_event`, `on_*_drag_event`, `on_*_drop_event` and
  `on_mouse_exit_event` in `src/`, and every drag or hover flag set to True.
  - Broken on a plain Scene, all fixed now:
    (The line numbers are as triaged, before the fix.)
    - `SliderSprite.dragging` (`sliders.py:455`, :467): `test_widgets.py`, and the invariant.
    - `Scrollbar.is_dragging` (`text_widgets.py:740`, through the box's motion at :2025):
      `test_multiline_textbox.py`.
    - `MultiLineTextBox.is_hovered` (`text_widgets.py:2042`): `test_widgets.py`, and the
      invariant.
    - `Scrollbar.is_hovering` (`text_widgets.py:792`) is the thumb's hover color, set by the same
      motion. It stayed lit when the pointer left the box from over the thumb. It has the same
      cause as the box's hover, and the invariant now checks it.
    - `Scene`'s drops (`scene.py:5272-5390`) went to the sprites under the release. No shipped
      sprite acts on a drop (`BitmappySprite` and `MenuBar`/`MenuItem` only log), so nothing
      showed it: property (a) at the engine level, in `test_scene_mouse_events.py` and the
      invariant.
  - Covered by the owner scene:
    - Bitmappy's editor hands every motion and every generic drag to every visible sprite
      (`src/apps/bitmappy/src/bitmappy/editor.py:854`, `:867`). It lets go of its sliders on any
      left release (`:821`). Its film-strip drag keeps its own flag (`:703`, `:779`).
    - New passing test: `test_a_slider_dragged_past_its_left_end_reaches_zero` in
      `src/apps/bitmappy/tests/test_bitmappy_slider_manager.py`, 4 sliders. With the editor's
      motion planted as a hit test, it failed (`assert 130 == 0`); the plant was reverted.
  - Not affected:
    - Bitmappy's canvas drag (`animated_canvas.py:1074`) paints only inside itself by design; its
      stroke ends at any release (BUGS.md #120). Its hover (`:1338`) is also cleared by
      `end_hover` and by the editor's broadcast.
    - The film strip's hover (`film_strip_sprite.py:514`) gets the editor's broadcast.
    - `MenuBar`/`MenuItem` motion and exit (`menus.py:230`, `:270`, `:707`, `:768`): their
      enter/exit chains are never dispatched at all, a separate dead path (round-1 report, owner
      item 2).
    - Zombies and Drawing Fire ignore the mouse at scene level; `InputBox` motion is a no-op
      (`text_widgets.py:422`).
- **Invariant**: added with the fix (below, **Tests**).
- **Options** (as triaged): 1, capture drags and drops at the engine and end the text box's
  hover at its unfocus; 2, also hand the motion itself to the captured sprites (Bitmappy's motion
  broadcast would then give a dragged slider each motion twice); 3, hand every motion to every
  sprite, as Bitmappy does (every widget testing its own bounds, at a cost per sprite). The owner
  chose 1 (2026-12-18), adding that every button's drags follow the same rule.
- **Why the left drag went to the topmost sprite only**: `git log -S` traces it to
  "Event/UI/Engine refactor" (2021-12-21, before the package was renamed). It replaced a loop over
  every sprite under the pointer with `collided_sprites[-1]` for the left drag only, and left the
  old loop as a comment. The middle, right and generic drags kept the loop. No commit message,
  comment or test gave a reason. "GG-33: Make event handlers abstract interfaces" (#47,
  2024-03-16) deleted the commented-out loop. The one test of the rule,
  `test_delegates_to_top_sprite_only`, pinned the behavior without a reason.
- **Solution**:
  - `Scene` (mouse paths only):
    - `sprites_holding_the_press` hands every drag (the generic one and each button's) to the
      sprites the press of the drag's button was given (`_sprites_given_press`, the record the
      release uses), wherever the pointer is. A sprite removed since gets none; a hidden one
      still does.
    - The mouse manager drops after the release, and after the press is forgotten. So
      `hand_release_to_pressed_sprites` now also notes where each release went, with the release
      itself (`_sprites_given_release`). `sprites_given_the_release` hands that same release's
      drop there, once.
    - A drop goes where its release went, so after a lone release, or one kept while a takeover
      was up, it goes nowhere. A drop whose release this scene never handed out (an override
      that hands out releases without `hand_release_to_pressed_sprites`, or a hand call) goes to
      the sprites under the pointer. So does a drag with no press noted: a scene override that
      hands out presses itself, a hand call, or a drag of a press that never reached the scene.
      Whether that last drag should go nowhere, as its release does, is the owner's call
      (review Minor 2; the reviewer recommends strict).
    - The drag and drop handlers now take a `MouseButtonEvent` trigger, as the interface
      declares (they took `object`).
  - `SliderSprite` follows `on_mouse_drag_event` of its left press, not motion.
    `MultiLineTextBox` moves its scrollbar's thumb in `on_mouse_drag_event` (left press only).
    While the thumb is dragged, its motion handler does nothing more.
    - Why the generic drag and not `on_left_mouse_drag_event`, as the owner's brief said:
      Bitmappy's editor overrides `on_left_mouse_drag_event` and hands it only to the sprites
      under the pointer (`editor.py:768`). It hands every generic drag to every visible sprite
      (`:854`).
    - Tried first with the left drag: Bitmappy's sliders dragged past their end stopped short
      (`test_a_slider_dragged_past_its_left_end_reaches_zero`: `assert 130 == 0`).
    - With the generic drag, Bitmappy stays unchanged, and each motion reaches a dragged slider
      once in either kind of scene.
  - `MultiLineTextBox.on_mouse_unfocus_event` ends the box's hover and the thumb's hover. It
    redraws through `mark_dirty_for_redraw`, so a box pinned at dirty 2 by a thumb drag stays
    pinned.
  - Docs: docs/architecture/event_system.md, the pointer-capture list. plans/future-work.md: the
    item is struck, and a cleanup candidate is added (Bitmappy's broadcasts could go now).
- **Tests**:
  - The four reproductions above now pass.
  - The invariant, `TestEveryPressGetsItsReleaseOnce` in `tests/ui/test_widgets.py`, now also
    counts drags and drops, over seeded random presses, moves and releases of buttons 1 to 3:
    - Each move hands each held button's press sprites one generic drag and one of the button's
      own, and no other sprite any.
    - A release after a drag hands its press's sprites one generic drop and one of its own.
    - After every step, the slider's value is what its left press and the latest left drag
      give, held to its ends.
    - Once the pointer is over no widget, neither the box nor its thumb is drawn hovered.
  - Three planted defects each failed the invariant's ten fixed seeds:
    - The Scene from before the fix: 10 of 10, on handler counts and slider values.
    - The slider from before the fix: 2 of 10, `assert 130 == 255` and `assert 0 == 101`.
    - No hover end at unfocus: 10 of 10, `assert True is False`.
  - Bitmappy's `test_a_slider_dragged_past_its_left_end_reaches_zero` covers its sliders (above).
- **Existing tests whose expectations changed** (the owner's rule for every button):
  - `test_delegates_to_top_sprite_only` in `tests/scenes/test_scene_mouse_events.py` is renamed
    `test_delegates_to_every_sprite_under_the_pointer`. The sprite below now gets the left drag
    too.
  - `test_a_ghost_over_a_sprite_takes_nothing_from_it`: only its docstring changed.
- **After the review** (approved 2026-12-18):
  - `test_each_drag_step_calls_on_change_once_with_another_button_held` in
    `tests/ui/test_widgets.py`, for buttons 2 and 3. The left button and the other one are both
    pressed on the slider, then dragged in three steps: on_change is called once a step. With the
    slider's left-button check planted out, both cases failed (`assert 7 == (1 + 3)`). The plant
    was reverted, and the file matched its copy byte for byte.
  - The release's note (`_sprites_given_release`) outlived a click that brought no drop, until
    that button's next release or the scene's cleanup. It was bounded (one entry per button and
    handler) and never misdelivered (a drop must be that very release), so it was first parked.
    - The re-review showed it can be cleared without a dragging flag per button. The mouse
      manager hands out a drop within the release's own call (`events/mouse.py`), so by the
      button's next press none is coming.
    - Fixed: `Scene.record_mouse_press` forgets the button's notes.
    - Test: `TestAClickWithNoDragLeavesNoNote` in `tests/scenes/test_scene_mouse_events.py`, for
      buttons 1 to 3. A sprite is clicked with no drag, removed, and the button pressed again
      elsewhere; then nothing keeps the sprite alive (a weak reference, with logging off, as a
      captured log record holds it too). Before the fix, all three cases failed:
      `assert True is False`, the sprite still alive.
- **Existing tests moved from motion to drag** (same expectations, same number of hand calls):
  - `test_slider_mouse_drag_handling` in `tests/ui/test_ui_sliders.py`.
  - `test_the_scrollbar_leaves_the_view_where_it_was_put[a drag of the thumb]` in
    `tests/ui/test_multiline_textbox.py`.
