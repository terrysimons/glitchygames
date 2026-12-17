# Another Mouse Button Ends a Stroke in Bitmappy

- **Description**: a press and release of the middle, right or a side button (6 to 8) inside a
  stroke or slider drag made with the left button:
  - during a stroke: the stroke became two undo steps, whatever the pointer was over (the canvas, a
    slider, nothing);
  - during a slider drag: the drag ended with the left button still held, so the slider no longer
    followed the pointer.
  The other way round, in the same handler (on main before this too): a slider dragged with the
  left button and let go over the AI box went on dragging, because the box's release returned
  before the left button's ending.
  And in the Delete Animation and Delete Frame dialogs, a click of any button (the left one too)
  beside the text box took the box's keys and no release gave them back: the next keys went nowhere,
  and Escape did not close either dialog. New, Save and Load gave the keys back at the release.
- **Status**: Fixed 2026-12-16
- **Priority**: Medium. Work is not lost, but undo and typing go wrong with no visible cause.
- **Reproduction** (2026-12-16, macOS, dummy driver, posted events in the running editor): press the
  left button on the canvas, drag one pixel, press and release button 2 (or 3, 6, 7, 8), and
  `undo_steps()` is already 1 before the left release; it is 2 after it. On the red slider, the same
  click leaves `red_slider.dragging` False. In Delete Frame, click beside the text box, type "abc":
  the box holds "" and Escape leaves the dialog open. Before the fix the new tests below failed
  43 of 75, and the random invariant failed 122 of 150 fixed seeds.
- **Root Cause**: the mouse manager hands every button's release to the scene's generic handler
  (`on_mouse_button_up_event`), after the button's own one. `BitmapEditorScene`'s submitted the
  pixel changes collected so far as an undo step, and let go of every slider being dragged, without
  looking at the button. The left release's own path (the canvas's drag end) submitted the rest as a
  second step. In the dialogs, a press of any button takes the keyboard focus
  (`Scene.on_mouse_button_down_event`); `InputConfirmationDialogScene` gave its box the focus back at
  any release, but Delete Animation and Delete Frame had their own handlers without that, and their
  release went to `InputDialog.on_mouse_button_up_event`, which deactivates the box off it.
- **Fix**: the editor's release handler ends the stroke and the slider drags at the left button's
  release only, and at every left release, wherever it lands: the ending runs before the AI box
  takes a release over it. Any other button's release still goes to the AI box and the sprites
  under it.
  The five dialogs with a text box share one path for the release, `_give_the_box_back_the_keys` in
  `src/glitchygames/ui/dialogs.py`. That a press of any button commits typed text is by design and
  kept. So is what the right button does of its own: its release samples the color under it (the
  canvas's pixel, or the screen), and on a film strip's name opens the rename box.
- **Tests**: in `src/apps/bitmappy/tests/test_bitmappy_editor_scene.py`:
  `TestOnlyTheLeftButtonEndsWhatItStarted` (each of buttons 2 to 8, over the canvas, a slider and
  nothing: a stroke is one undo step and one undo takes it back; a slider drags on after the click
  and lets go at the left release; a left release off the slider, or over the AI box, ends the
  slider drag and the stroke); `TestRandomButtonsDuringDrags` (the invariant: random strokes and
  slider drags with buttons 2 to 8 pressed and released at random, interleaved and held across the
  drag: no undo step inside a stroke, one at its left release when it changed the drawing, and a
  slider drags from the left press to the left release; 3 fresh seeds each run and the saved seeds
  in `fixtures/regressed_seeds/other_buttons_during_drags.json`: 0, 1, 2 and 5, each failing
  without the fix); and
  `TestAClickBesideADialogsTextBoxGivesItBack` (every button but the wheel's, in each of the five
  dialogs: typing goes in the box, and Escape closes it).
- **Test gap**: the editor's tests posted only the left button inside a drag, and its unit tests of
  the release handler built events with no button at all; the dialogs' tests clicked only on their
  boxes and buttons.
- **Defect class**: a release that ends what another button started, or fails to end what its own
  button started. Swept in Bitmappy and the engine's dialogs: the editor's release handler (fixed,
  both ways: it had one early return, for the AI box, which skipped the left button's ending; the
  ending now runs first, and the handler has no other early return); the editor's left-release
  handler (no early return: it ends the film strip drag and hands the release to the canvas
  wherever it lands); the dialogs' releases
  (any button gives the keys back: by design, now one path); a press of any button commits typed
  text (`Scene`, `FilmStripSprite.on_mouse_button_down_event`: by design); the prompt box takes the
  keys at any button's release over it (the dialogs' rule); generic drags and drops reach Bitmappy's
  sprites, whose handlers are silent. Left open: the mouse manager ends its one drag at any button's
  release, so a left drag with another button's click in it gets no left drop unless the mouse moves
  again (no Bitmappy code uses the drop; the mouse manager is another item's). The invariant is
  `TestRandomButtonsDuringDrags`.
- **Reporter**: Found while fixing the wheel's notches
  (bugs/2026-12-16-a-wheel-notch-counts-as-a-click-in-bitmappy.md)
- **Date Reported**: 2026-12-16
- **Files**: `src/apps/bitmappy/src/bitmappy/editor.py`, `src/glitchygames/ui/dialogs.py`
