# A Stroke Held Over a Tenth of a Second Is Two Undo Steps

- **Description**: in Bitmappy, a left-button stroke on the canvas that lasted more than 0.1 s from
  press to release became two undo steps. The press's pixel was one, and the rest of the stroke was
  another, so one Ctrl+Z left the first pixel painted. It was found as "a press held still before a
  drag", but holding still did not matter: a drag that never stopped was split too, once it ran
  past 0.1 s (about six frames at 60 Hz). So most real strokes were split.
- **Status**: Fixed 2026-12-17
- **Priority**: Medium. No work was lost, but undo took back only part of what the player did.
- **Reproduction** (2026-12-17, macOS, dummy driver, the running editor):
  - Input was posted with `recording.post_input_event`, and before every frame the clock was
    advanced with `sources.advance_frame_clock(seconds=1 / 60)`.
  - Steps: a left press on canvas pixel (2, 3), then N still frames, then moves to (3, 3) and
    (4, 3), then a left release.
  - Result: N = 0 or 3 gave 1 undo step; N = 6, 7 or 10 gave 2. A drag over 8 or 12 pixels with no
    still frames also gave 2.
  - An instrumented run (N = 7) showed where the first step came from: it was submitted from
    `FrameOperationManager.check_single_click_timer` at frame clock 0.1333, 0.1167 s after the
    press, with the button still down. The second step came at the release.
- **Root Cause**: the single click timer.
  - The editor's `update()` called `check_single_click_timer` every frame. Whenever exactly one
    pixel had been pending for more than `PIXEL_CHANGE_DEBOUNCE_SECONDS` (0.1), it submitted that
    pixel as an undo step.
  - During a drag, the drag's pixels are kept in the canvas's `_drag_pixels`. The editor's
    `current_pixel_changes_dict` holds only the press's pixel until the release, so its count stayed
    at one and the timer fired 0.1 s after every press.
  - The release then submitted the rest of the stroke as a second step.
- **Why the timer existed**: it came with the undo system (#63, 2025-10-25).
  - At that time the canvas recorded a controller's first pixel (painted as A goes down), and no
    mouse release ever submitted it. The timer was the only thing that did.
  - Since #346 (2026-12-11), the canvas records none of an active controller drag's pixels; the
    controller records them all and submits them at A's release. The editor submits at every left
    release. So for every stroke whose release arrives, the timer could do nothing but split it.
  - Not every release arrives, though (corrected after review; the first version of this record
    said the engine delivers every press's release, which is overstated). A transition drops the
    releases of presses made before it (`HeldPresses`, `src/glitchygames/scenes/scene.py`, its
    docstring's first item), and SDL sends no release for a button held as the window loses the
    focus. For a lone click held over 0.1 s the timer had covered both: without it, such a click
    stayed pending and the next click's release submitted both as one step. The fix ends the
    stroke at those moments too (below).
  - With the timer turned off, every Bitmappy test passed except the timer's own unit tests.
- **Fix**: the timer is removed, with the owner's approval of the removal and of deleting its tests.
  - Removed: `check_single_click_timer`, `pixel_change_timer` (on the editor, its protocol, its
    setup and `start_new_undo_history`) and `PIXEL_CHANGE_DEBOUNCE_SECONDS` (also dropped from
    `bitmappy.__all__`).
  - A click or stroke ends at the left release, where it is submitted as one step. A lone click
    is still its own step, submitted at its release.
  - Review round (2026-12-17), two paths the timer had covered and one it never did:
    - A stroke's step goes on the frame it painted. The canvas notes the stroke's frame at its
      press (`AnimatedCanvasSprite._stroke_frame`), and a drag's pixels are written there. A change of the frame shown while the button is held (an arrow key: `show_frame`,
      `set_frame`, `next_frame`, `previous_frame`) ends the stroke first, while its frame is still
      shown, so its step is recorded there; a drag going on then paints the new frame as a stroke
      of its own.
      Before, the pending pixels were submitted on the frame shown at the release, and a drag's
      pixels were written into it, so undo never took the paint back (for drags and quick clicks
      this predates the branch; removing the timer extended it to held clicks).
    - A stroke whose release never comes ends as the window loses the focus
      (`BitmapEditorScene.on_window_focus_lost_event`) and as the editor is left (`cleanup`), as
      its own step. One path does all of these: `AnimatedCanvasSprite.end_stroke`.
    - Undo and redo pressed while a stroke is held end it first, as its own step, as they finish
      a pan gesture (BUGS.md #152): `handle_undo` and `handle_redo` call
      `AnimatedCanvasSprite.end_stroke`. Before (second review round), an undone frame selection
      ended the stroke inside the undo, where nothing is recorded, so its paint was never
      undoable; an undone "frame added" took away the frame the stroke painted, its drag pixels
      went onto the frame left in that place, and its step at the release wiped the redo. Both
      predate the branch. The controller's undo and redo buttons call the same handlers.
    - The stroke holds its frame itself, not the frame's place (second review round): a frame
      inserted or removed before it no longer moves the stroke onto another frame. A change of
      the frame shown compares the frames themselves, so a frame inserted at the stroke's place
      and shown ends the stroke. A stroke whose frame is not the frame shown at its end is still
      recorded on its own frame, found by identity at its place now
      (`FrameOperationManager.submit_pixel_changes_for_frame`), with a warning logged; if its
      frame has left the sprite, it is dropped with a warning (its paint went to a frame that is
      gone). No input reaches that today: frames are inserted and removed by mouse clicks, drops
      and the undo history, and undo and redo end the stroke first. It covers a future frame
      writer that does not end the stroke first. (The third review round chose this over the
      second round's raise, which would have closed the editor with unsaved work.)
- **Second fix, on the same branch: a stroke that changes nothing is no undo step.** A drag over
  pixels already the brush's color recorded a step whose undo changed nothing, and that step
  cleared the redo stack. The submit (`FrameOperationManager.submit_pixel_changes_if_ready`) now
  drops every pixel whose first and last colors are the same, so a stroke with no net change is
  no step. It predates this branch (the drag records every pixel it crosses) and is outside the
  item's scope; it was found by the extended invariant and kept on the branch.
    - A new sprite under a stroke (a load, a new canvas) drops the stroke unrecorded before the
      new sprite's frames are shown (`forget_stroke`), as the old sprite's pending paint is
      dropped (`start_new_undo_history`); otherwise showing them would end the stroke and record
      its paint on the new sprite.
- **Behavior change**: a Ctrl-click flood fill and the drag after it, in one press, are now always
  one undo step: the press's. Before, they were one step if the fill changed more than one pixel and
  the press lasted under 0.1 s, and two otherwise.
- **Tests** (`src/apps/bitmappy/tests/`):
  - `test_bitmappy_editor_scene.py::TestAStrokeIsOneUndoStepHoweverLongItLasts`: the owner's
    reproduction for N = 0, 3, 6, 7 and 10; long drags with no pause (8 and 12 pixels); and a lone
    click held 0, 3 and 10 frames. Each case checks one step, and that one Ctrl+Z restores
    everything. Before the fix, 5 of its 10 cases failed.
  - `test_bitmappy_editor_scene.py::TestRandomStrokesAreOneUndoStepEach`: the invariant, described
    under "Defect class" below. It runs 3 fresh seeds each time, plus the seeds saved in
    `fixtures/regressed_seeds/strokes_of_any_length.json` (0, 1, 2, 7 and 9). Before the fix, all
    10 fixed seeds tried (0 to 9) and all 3 fresh ones failed it. Seeds 7 and 9 were saved in the
    second review round: each ends a stroke with a frame change before any move (a fill in 7, a
    click in 9), so the saved seeds alone fail when `end_stroke` skips the click and fill submit;
    0, 1 and 2 did not.
  - `test_bitmappy_editor_scene.py`, review round:
    `TestAStrokeIsOneUndoStepHoweverLongItLasts::test_a_fill_and_the_drag_after_it_in_one_press_are_one_undo_step`
    (Ctrl held at the press, hold 0 and 10 frames: one step) and
    `::test_a_drag_over_pixels_already_its_color_is_no_undo_step`;
    `TestAStrokeStaysOnTheFrameItPainted` (quick and held clicks and drags, with the Right arrow
    pressed before the release: undoing the steps restores both frames);
    `TestALostReleaseStillEndsTheStroke` (focus lost during a click and a drag, and the editor
    left mid-stroke: one step, and the next click is a step of its own). All drive the editor with
    `post_input_event`, the posted input followed in the snapshot (`PostedPolledInput`), so Ctrl
    reads as held. The invariant now also Ctrl-clicks and changes the frame mid-stroke.
  - Second and third review rounds: `TestUndoAndRedoDuringAStrokeEndItFirst` (Ctrl+Z with the
    button held, after a frame selection and after a frame added, for a click and a drag: the
    undo takes back the stroke and the redo repeats it on its frame; Ctrl+Y with the button
    held: one Ctrl+Z takes the stroke back). All 6 failed before the fix. And
    `TestAStrokeWhoseFrameMovedUnseenIsRecordedOnItsFrame` (a frame inserted before a held
    stroke's frame straight into the sprite, for a click and a drag: the stroke is one step on
    its own frame, and its undo restores that frame);
    `test_bitmappy_animated_canvas_sprite.py::TestAStrokeKeepsItsOwnFrame` (that stroke is
    submitted at its frame's place now and paints no other frame; one whose frame was removed is
    dropped; a frame inserted at the stroke's place and shown ends the stroke; a place with no
    frame ends it). Planted defects each fail them: submitting on the frame shown (4 tests),
    keeping a dropped stroke's pending pixels (2), and indexing the place unguarded (2).
  - `test_bitmappy_controller_event_handler.py::TestAControllerStrokeIsOneUndoStepHoweverLongItLasts`:
    A held for 0 or 10 frames, then moved with the D-pad. It gives one step on the frame and leaves
    nothing pending. It passed before the fix too, and fails when the canvas is made to record
    controller pixels.
- **Test gap**: the harness's frame clock stands still unless a test advances it, so no test ever
  held a stroke past 0.1 s of frame time. The timer's own unit tests checked it alone, with no press
  held.
- **Defect class**: something other than the release ending an undo step. The property is "one
  stroke = one undo step": everything one press changes, up to its release, is submitted at the
  release and never before. The invariant test checks it over strokes of random length: no step is
  added inside a stroke, and one is added at the release if the drawing changed (none if not). That
  step's undo restores the drawing from before the press, and its redo restores the stroke.
  - Swept and covered:
    - mouse strokes and lone clicks (the tests above);
    - controller strokes (their own record, submitted at A's release; test above);
    - canvas panning (its own session, ended at the key's release or before an undo; no timer);
    - undo and redo pressed mid-stroke (end the stroke first; tests above);
    - undo and redo applying (record nothing).
  - Swept, not covered by a test:
    - Ctrl-click fills (the same pending dict, submitted at the release, so fixed by the same
      removal);
    - the film strip (no pixel strokes);
    - sliders (not pixel strokes).
  - Found and not fixed (plans/future-work.md): a mouse click while a controller holds A records
    its pixel in no undo step; Shoulder+A with no controller drag active paints pixels nothing
    submits; and whether the engine should send releases for presses held through a focus loss or
    a transition, for every game.
  - Found in the bundle merge with the input-through-the-engine tests (2026-12-17), and fixed:
    every left release submitted twice, once through the canvas
    (`canvas.on_left_mouse_button_up_event` → `end_stroke`, which submitted even with no stroke
    in progress, against its docstring) and once from the editor's own handler. `end_stroke` now
    returns at once with no stroke in progress (test:
    `TestOnMouseButtonUpEvent.test_a_release_with_no_stroke_is_submitted_by_the_editor_alone`).
- **Reporter**: found 2026-12-16 (plans/future-work.md)
- **Date Reported**: 2026-12-16
- **Files**: `src/apps/bitmappy/src/bitmappy/frame_operations.py`, `editor.py`, `editor_setup.py`,
  `canvas_interfaces.py`, `protocols.py`, `constants.py`, `__init__.py`, `animated_canvas.py`
