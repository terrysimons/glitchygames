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
    release, and the engine delivers every press's release to its scene (`HeldPresses`,
    BUGS.md #55). So the timer could do nothing but split strokes.
  - With the timer turned off, every Bitmappy test passed except the timer's own unit tests.
- **Fix**: the timer is removed, with the owner's approval of the removal and of deleting its tests.
  - Removed: `check_single_click_timer`, `pixel_change_timer` (on the editor, its protocol, its
    setup and `start_new_undo_history`) and `PIXEL_CHANGE_DEBOUNCE_SECONDS` (also dropped from
    `bitmappy.__all__`).
  - A click or stroke now ends only at the left release, where it is submitted as one step. A lone
    click is still its own step, submitted at its release.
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
    `fixtures/regressed_seeds/strokes_of_any_length.json` (0, 1 and 2). Before the fix, all 10 fixed
    seeds tried (0 to 9) and all 3 fresh ones failed it.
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
    - undo and redo applying (record nothing).
  - Swept, not covered by a test:
    - Ctrl-click fills (the same pending dict, submitted at the release, so fixed by the same
      removal);
    - the film strip (no pixel strokes);
    - sliders (not pixel strokes).
  - Found and not fixed: a mouse click while a controller holds A records its pixel in no undo step
    (plans/future-work.md).
- **Reporter**: found 2026-12-16 (plans/future-work.md)
- **Date Reported**: 2026-12-16
- **Files**: `src/apps/bitmappy/src/bitmappy/frame_operations.py`, `editor.py`, `editor_setup.py`,
  `canvas_interfaces.py`, `protocols.py`, `constants.py`, `__init__.py`
