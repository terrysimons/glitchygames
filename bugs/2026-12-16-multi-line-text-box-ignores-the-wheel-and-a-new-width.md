# The Multi-Line Text Box Ignores the Wheel, and Keeps Its Old Wrapping at a New Width

- **Description**: two faults of `MultiLineTextBox`, and one found beside them:
  - turning the mouse wheel over the box does nothing, in any scene;
  - given a new width, height or font, the box goes on drawing the text wrapped for the old one, on
    an image of the old size;
  - the scrollbar of a box being edited springs back to the cursor's line at the next frame.
- **Status**: Fixed (2026-12-16, branch `fix/text-box-wheel-scroll-and-rewrap`)
- **Priority**: Medium. Long text in a box being edited could be read only by moving the cursor
  through it.
- **Reproduction** (2026-12-16, macOS, dummy driver, the engine's frame loop): a scene with a box of
  30 lines. A `MOUSEWHEEL` with the pointer over the box raises `UnhandledEventError` under
  `--no-unhandled-events`, and does nothing without it. `box.width = 600` leaves `wrapped_text` and
  the image as they were.
- **Root Cause**:
  - The wheel: `MultiLineTextBox.on_mouse_wheel_event` was complete, but the mouse manager gave the
    event to the scene alone, and no scene passed it on. Nor would that have been enough for a box
    being edited: the view was moved back to the cursor at every frame. That is also the scrollbar's
    fault.
  - The wrapping: only assigning other text wrapped it. The number of lines shown, the image and the
    scrollbar's place were worked out once, as the box was built.
- **Test gap**: the wheel's tests called the box's handler themselves, on boxes that were not being
  edited, and drew no frame after it. No test changed a box's size or font after it was built.
- **Defect classes**: a handler that nothing calls; a layout kept after what it was made from changed.
- **Fix**:
  - A sprite that scrolls says so (`RootSprite.TAKES_MOUSE_WHEEL`, True for the box). The mouse
    manager gives the turn to the topmost shown one under the pointer, and to the scene only when
    there is none, so it works in every scene, one that overrides `on_mouse_wheel_event` too. Such a
    notch does not reach the scene's `on_mouse_scroll_up_event` or `on_mouse_scroll_down_event`
    either.
  - As text editors do: the box under the pointer scrolls, being edited or not, three lines a notch;
    it stops at the text's ends, and the turn is still the box's there. The cursor and the selection
    stay. A key that types or moves the cursor brings it back into view.
  - The view goes to the cursor when the cursor is placed or used, not at every frame.
  - The box compares its width, height and font with those it was laid out for, before each frame
    and each input, and lays the text out again if they differ. It does not wait to be told: Bitmappy
    moves its prompt box by changing `rect` in place. The cursor is in view afterwards if the box is
    being edited or it was in view before; else the top line keeps its place in the text.
- **Tests**: in `tests/ui/test_multiline_textbox.py`, `TestTheWheelScrollsTheBoxUnderThePointer`,
  `TestTheViewStaysWhereThePlayerScrolledIt`, `TestTheTextWrapsAgain`, and a third box in
  `TestTheBoxAgreesWithAPlainTextEditor`, which wraps and scrolls and has the wheel, widths, heights
  and fonts among its steps, with eight planted defects of its own. `TestTheWheelGoesToTheSpriteThatScrolls`
  in `tests/events/test_mouse_events.py`; `TestTheWheelOverThePromptBox` in the Bitmappy editor tests.
- **Review, round 1**: six planted defects survived the first tests (the wheel or the scrollbar
  leaving the cursor to be shown; no new layout before a wheel turn or a motion; a negative size not
  clamped; no new layout in the text setter). Each now has a test that catches it, but the last: the
  setter's call was removed, as nothing could tell it apart (the setter wraps to the new width, and
  the next frame lays out the rest with the cursor, at the text's end, in view), and a test of text
  set right after a new size shows it drawn as a box built that way. Also from the review: both
  halves of a notch go by the frame's pointer (a press's own `pos` could fall on the other side of a
  sprite's edge from the turn's); a panel stops the wheel by taking it and ignoring it
  (`docs/architecture/event_system.md`, with a test); a thumb let go of outside the box stops
  dragging at the next motion with the left button up (it dragged the view again as the pointer
  next passed over the box); a font changed in place is not seen, which the class docstring says.
- **After #407**: a notch's press and release over a sprite that takes the wheel reach no scene
  either (`_is_notch_the_scene_ignores` asks `sprite_taking_the_wheel`), whatever the scene's
  `WHEEL_NOTCHES_ARE_CLICKS`. Before, in a scene that takes notches as clicks (the default), the press
  reached `Scene.on_mouse_button_down_event`, so scrolling a chat log ended editing in the entry box
  below it and its selection. The scroll handlers' own checks went, as no such press reaches them.
- **Re-review**: judging the press and the release each on its own gave a scene half a click: a
  game's press of 4 that opened a dialog with a box under the pointer left the game holding 4, and
  halves in different frames gave a lone release or a held button. The owner is now decided once,
  at the press (`SceneManager._wheel_press_is_nobodys`), and `HeldPresses` (#406) carries it: a press
  no scene owns is noted as given to nobody, so its release is dropped wherever it lands. One
  record of who got a press, as for transitions and takeovers. Tests:
  `TestANotchIsWhollyTheBoxsOrWhollyTheScenes` in `tests/scenes/builtin_scenes/test_pause_screen.py`.
- **Left open** (plans/future-work.md): the scrollbar covers the ends of long lines, as the text wraps
  to the box's whole width.
- **Reporter**: The review of
  bugs/2026-12-16-multi-line-text-box-loses-a-newline-after-a-dropped-space.md (the wrapping) and the
  work on bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md (the wheel)
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/ui/text_widgets.py`, `src/glitchygames/events/mouse.py`,
  `src/glitchygames/sprites/root_sprite.py`
