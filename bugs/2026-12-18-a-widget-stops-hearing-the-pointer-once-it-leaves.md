# A Widget Stops Hearing the Pointer Once It Leaves

- **Description**: On a plain `Scene`, a widget hears nothing of the pointer once the pointer is off
  it, even while it holds the press that began a drag.
  - A `SliderSprite` dragged past its end stops where the pointer left it: its value stops short of
    0 or 255. The clamp in `SliderSprite._set_value_from_mouse` (`src/glitchygames/ui/sliders.py:389`)
    is never reached through the engine.
  - A `MultiLineTextBox`'s scrollbar thumb dragged out of the box stops where the pointer left the
    box.
  - A `MultiLineTextBox` stays drawn hovered after the pointer leaves it.
- **Status**: Open. Triaged 2026-12-18; no product fix until the owner chooses one.
- **Priority**: Medium. Every game outside Bitmappy that uses a slider or a scrolling text box shows
  it. Bitmappy does not: its editor scene hands every motion and drag to every visible sprite
  itself.
- **Reproduction**: real input through the engine's input path (`post_input_event`, then a running
  frame). Each test is a strict xfail on the bug, with a passing control beside it where one fits:
  - Slider: `test_click_and_drag_set_the_value_and_call_on_change` in `tests/ui/test_widgets.py`
    (pressed at the right end and dragged to x=0: the value stays 255, expected 0). The control is
    `test_click_and_drag_to_the_left_end_set_the_value_and_call_on_change`, which drags to the
    slider's own left end and passes.
  - Hover: `test_the_pointer_leaving_the_box_clears_its_hover` in `tests/ui/test_widgets.py`.
  - Scrollbar: `TestAScrollbarDraggedOutOfTheBox` in `tests/ui/test_multiline_textbox.py`. Dragged
    20 pixels above the box, `scroll_offset` stays 38, expected 0. Dragged to the box's top row
    (the control), it reaches 0.
  - Engine level: `TestADragFollowsItsPress` in `tests/scenes/test_scene_mouse_events.py`. The
    sprite that took a left press gets `[]` for both its left drags and its left drops when the
    drag and the release are beside it, expected `[(400, 300)]`. Over itself (the control), it gets
    both.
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
  - Uncovered, broken on a plain Scene:
    - `SliderSprite.dragging` (`sliders.py:455`, :467): xfail in `test_widgets.py`.
    - `Scrollbar.is_dragging` (`text_widgets.py:740`, through the box's motion at :2025): xfail in
      `test_multiline_textbox.py`.
    - `MultiLineTextBox.is_hovered` (`text_widgets.py:2042`): xfail in `test_widgets.py`.
    - `Scrollbar.is_hovering` (`text_widgets.py:792`) is the thumb's hover color, set by the same
      motion. It stays lit when the pointer leaves the box from over the thumb. Same cause as
      the box's hover; not separately tested.
    - `Scene`'s drops (`scene.py:5272-5390`) go to the sprites under the release. No shipped
      sprite acts on a drop (`BitmappySprite` and `MenuBar`/`MenuItem` only log), so nothing shows
      it today: property (a) at the engine level, xfail in `test_scene_mouse_events.py`.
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
- **Invariant to add with the fix**: extend `TestEveryPressGetsItsReleaseOnce` in
  `tests/ui/test_widgets.py`. Over seeded random presses, moves (on and off the widgets) and
  releases, each press's sprites get every drag motion of its button exactly once, wherever it
  is, and its drop. No widget's value differs from what the last drag position, clamped, gives.
  Once the pointer is over none of them, no widget is drawn hovered.
- **Options** (the owner's choice; nothing fixed):
  1. Recommended: capture drags and drops at the engine, and make the text box's hover follow
     unfocus.
     - Engine: while a button is held, its drag and drop go to the sprites its press was handed
       to (the record `Scene.hand_press_to_sprites` already keeps).
     - Widgets: the slider and the scrollbar follow `on_left_mouse_drag_event` rather than
       motion.
     - `MultiLineTextBox` (and the scrollbar's thumb hover) clears its hover in
       `on_mouse_unfocus_event`.
     - Bitmappy's broadcast stays, or is dropped later as a cleanup.
  2. Also hand the motion itself to the captured sprites. This is what desktop toolkits do: the
     window holding the capture gets all mouse motion. The widgets would need no change. But
     Bitmappy's broadcast would then give its sliders each motion twice (two `on_change` calls
     per motion) unless it skipped captured sprites.
  3. Do as Bitmappy does: the base Scene hands every motion to every sprite. Every widget must
     then test bounds itself, which is the very gap the text box's hover fell into. It also costs
     O(sprites) per motion. Not recommended.
