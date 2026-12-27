# The Rename Box Keeps the Keys After a Click Elsewhere

- **Description**: in Bitmappy, click an animation's name on its film strip, type a new one and click
  the canvas: the click paints, but the name is not changed and the box stays open. Every letter typed
  after it, a shortcut included, goes on into the name until Enter or Escape. Clicking the name again
  clears what was typed, and clicking another strip's name opens a second box.
- **Status**: Fixed 2026-12-16
- **Priority**: Medium. The typed name looks done, and the next keys change it.
- **Reproduction** (2026-12-16, macOS, dummy drivers, posted input in the running editor): click the
  name strip_1, type run, click one of the 17 places in `CLICKS_ELSEWHERE` (the canvas, a frame, another
  strip, the menu, a slider or its box, the AI box, the color well, an empty place), then press J. After
  each click the animation is still strip_1 and the rename box is open with run in it. J makes it runj,
  except after a click on the slider's box or the AI box, which get the key. After a click on the name
  strip_2 both boxes are open, and J goes to the first.
- **Root Cause**: a press takes the keyboard focus from every sprite with `is_active` that is not under
  it (`Scene._handle_focus_management`). The rename box is not a sprite but part of the film strip's
  picture, and its strip never said it had the focus, so no press ended the typing. The editor counted
  it only for the quit keys.
- **Fix** (the owner: leaving commits the name, as Enter does; Escape cancels):
  - The film strip's sprite has the focus (`is_active`) while its rename box is open, so the scene's
    rule covers it. `FilmStripSprite.on_focus_lost` commits the name by the code Enter runs
    (`FilmStripEventHandler.commit_rename`). An empty, unchanged or used name closes the box and
    renames nothing, as Enter does.
  - The scene leaves the focus with a sprite under the press, but only the name on the strip is the
    text box. `FilmStripSprite.on_mouse_button_down_event` takes a press on the strip off the name, or
    over a strip scrolled out of sight, as a press elsewhere. It runs before the button's own handler,
    so the click works on the renamed animation.
  - A click on the name being typed keeps it.
  - The editor's own `has_keyboard_focus` is gone: the scene's is enough. F3 and F4 no longer open the
    debug overlay while a name is typed, as in every text box.
- **Tests**: `TestAClickElsewhereEndsARename` in
  `src/apps/bitmappy/tests/test_bitmappy_film_strip_event_handling.py` (the running editor, posted
  input, the name read off the screen).
- **Test gap**: the rename tests called the strip's handlers directly, with Enter or Escape. None clicked
  anything else with the box open.
- **Defect class**: something that takes typed keys without holding the keyboard focus, so the rules for
  text boxes pass it by. Every other text entry in the engine and Bitmappy is a sprite with `is_active`,
  but the AI console, which takes every key while it is open and closes by its own key.
- **Reporter**: Found while triaging the typed slider value
- **Date Reported**: 2026-12-16
- **Files**: `src/apps/bitmappy/src/bitmappy/film_strip_events.py`,
  `src/apps/bitmappy/src/bitmappy/film_strip_sprite.py`, `src/apps/bitmappy/src/bitmappy/editor.py`
