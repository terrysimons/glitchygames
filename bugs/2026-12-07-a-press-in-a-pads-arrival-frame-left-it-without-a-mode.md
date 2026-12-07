# A Press in a Pad's Arrival Frame Left It Without a Mode

- **Status**: Open: found 2026-12-07; the fix waits for the owner's choice.
- **Found by**: the hot-plug tests on `feature/bitmappy-controller-layers` (the review's M7 cases).

## What happens

- A pad's first button press arrives in the same frame the pad does: plugged in, or present when
  the editor starts and pressed in its first frame.
- The press assigns the pad a slot and a selection, but the slot never gets a mode, and the
  selection is never activated.
- Every press after that is skipped ("no strategy found"), frame after frame, until a trigger
  moves. The trigger path registers Film Strip for a slot without a mode.
- Reproduced through real device-added events, with a pad absent at the start (stand-in
  registry, `plug_in_new_device`):
  - plug in, then press A in the same frame, then five frames;
  - the result: mode `None`, the selection inactive, no strategy, and a second A press does
    nothing.
- The same press in the next frame works: the pad is in Film Strip and acts.

## Root cause

- Two paths set up a newly found pad, and they disagree:
  - The render's `VisualIndicators._register_new_controllers` gives a slot without a selection
    an active selection and registers Film Strip.
  - `on_controller_button_down_event` gives an assigned pad a selection, but registers no mode.
- When the press comes first, the selection exists by the time the render runs, so the render
  skips the slot.

## Why it shows now

- Before this branch's scan throttle was removed, a hot-plugged pad's first press within a second
  was dropped entirely, so the render usually set the pad up first.
- The startup case (a press in the editor's first frame) was possible before as well.
- The existing helper `_assign_pad` presses in the editor's first frame, so it leaves slot 0
  without a mode in many tests. They get a mode later from a trigger pull, or they don't need one.

## Test gap

- The hot-plug tests checked the assignment, not that the press reached a strategy.
- `test_a_press_in_the_frame_a_pad_is_plugged_in_or_the_next_is_acted_on[0]` passes while
  the press does nothing.

## Options, for the owner

1. **Recommended: one path sets up a found pad.**
   - The handler's `scan_for_controllers()` also registers new controllers (the render's
     `_register_new_controllers`, made public and called from there; the render's own call goes).
   - The press then finds the pad already in Film Strip, as it does when the render ran first.
   - Tests:
     - the same-frame press reaches the strategy (mode Film Strip, the press acts);
     - `_assign_pad`'s callers keep passing.
2. **Alternative:** `on_controller_button_down_event` also registers Film Strip when it creates a
   selection. This mirrors the render's setup in a second place, so the two can drift again.

## Defect class and sweep

- **Class**: two code paths that set up the same object, one of them incomplete.
- **Sweep**:
  - Selections are created in `event_handler.py` (two places, no mode),
    `visual_indicators.py` (with mode), and `film_strip_operations.py`'s reinit (no mode; it
    leaves the mode switcher as it is).
  - Modes are registered only by the render and the trigger path.
- **Invariant** for the fix: every slot that holds a selection has a mode, checked after any frame
  of the hot-plug tests.
