# Clicking the Canvas Drops a Typed Slider Value but Keeps Showing It

- **Description**: in Bitmappy, type a value in a slider's text box and click the canvas: the box
  goes on showing the typed number, but the slider and the color keep the old value. Painting
  uses a color the slider's text does not show. The color well, the film strip, the hex and decimal
  tabs and an empty place lose the value too. Enter commits it as it should, and so does a click
  on a slider, another slider's text box, the menu bar or the AI text box.
- **Status**: Open
- **Priority**: Medium. Typing a color and clicking the canvas to paint with it is a natural step.
- **Reproduction** (2026-12-15, macOS, dummy drivers, real mouse events in the running editor):
  click the red slider's text box (255), type 200, then click one of these:

  | Click | Red's value | Red's text | Commits |
  | --- | --- | --- | --- |
  | the canvas | 255 | 200 | 0 |
  | the color well | 255 | 200 | 0 |
  | an empty place | 255 | 200 | 0 |
  | the film strip (a frame or its edge) | 255 | 200 | 0 |
  | the hex tab | 255 | FF (the typed 200 is lost) | 0 |
  | the green slider | 200 | 200 | 1 |
  | the green text box | 200 | 200 | 1 |
  | the menu bar | 200 | 200 | 1 |
  | the AI text box | 200 | 200 | 1 |

- **Root Cause**: the scene ends the editing before the editor asks who is editing. For one press,
  the mouse proxy (`events/mouse.py`, `on_mouse_button_down_event`) calls the game's
  `on_mouse_button_down_event` first and `on_left_mouse_button_down_event` second.
  1. The first is `Scene`'s. With no focusable sprite under the click, `_handle_focus_management`
     calls `_unfocus_sprites`, which sets the text box's `is_active` to False. The slider's text
     box has no `on_focus_lost`, so nothing commits or restores its text.
  2. The second is the editor's. `commit_slider_text_boxes` commits only the text boxes that are
     still active, and finds none.

  Sliders, their text boxes, the menu bar and the AI text box are focusable, so a click on one skips
  step 1, and the commit works. Nothing else in the table is.
- **Test gap**: `TestClickAwayCommitInTheRealEditor` (BUGS.md #148) clicks only other sliders'
  text boxes, and calls the editor's `on_left_mouse_button_down_event` directly, which skips
  step 1.
- **Defect class**: two handlers for one event, where the first clears state the second reads.
- **Reporter**: Found by the review of the widget callbacks work
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/scenes/scene.py` (`_handle_focus_management`, `_unfocus_sprites`),
  `src/glitchygames/ui/sliders.py`, `src/apps/bitmappy/src/bitmappy/editor.py`,
  `src/apps/bitmappy/src/bitmappy/slider_manager.py` (`commit_slider_text_boxes`)
