# A Press in a Pad's Arrival Frame Left It Without a Mode

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`; the owner chose
  the one-path fix).
- **Found by**: the hot-plug tests on `feature/bitmappy-controller-layers` (the review's M7 cases).

## What happened

- A pad's first button press arrived in the same frame the pad did: plugged in, or present when
  the editor starts and pressed in its first frame.
- The press assigned the pad a slot and a selection, but the slot never got a mode, and the
  selection was never activated.
- Every press after that was skipped ("no strategy found"), frame after frame, until a trigger
  moved. The trigger path registers Film Strip for a slot without a mode.
- Reproduced through real device-added events, with a pad absent at the start (stand-in
  registry, `plug_in_new_device`):
  - plug in, then press A in the same frame, then five frames;
  - the result: mode `None`, the selection inactive, no strategy, and a second A press does
    nothing.
- The same press in the next frame worked: the pad was in Film Strip and acted.

## Root cause

- Two paths set up a newly found pad, and they disagreed:
  - The render's `VisualIndicators._register_new_controllers` gives a slot without a selection
    an active selection and registers Film Strip.
  - `on_controller_button_down_event` gives an assigned pad a selection, but registers no mode.
- When the press came first, the selection existed by the time the render ran, so the render
  skipped the slot.

## Why it shows now

- Before this branch's scan throttle was removed, a hot-plugged pad's first press within a second
  was dropped entirely, so the render usually set the pad up first.
- The startup case (a press in the editor's first frame) was possible before as well.
- The test helper `_assign_pad` pressed in the editor's first frame, so it left slot 0 without a
  mode in many tests. They got a mode later from a trigger pull, or they didn't need one.

## Test gap

- The hot-plug tests checked the assignment, not that the press reached a strategy.
- `test_a_press_in_the_frame_a_pad_is_plugged_in_or_the_next_is_acted_on[0]` passed while the
  press did nothing.

## Fix and tests

- The owner's choice (2026-12-07): one path fully sets up a newly found pad before its first
  event is handled, for a pad present at the start and for one plugged in mid-session.
  `forget_slot` stays the one path for removal.
- How it works:
  - The manager's scan reports each slot it gives out through
    `scan_for_controllers(on_slot_taken=...)`, after the freed slots and before the scan returns,
    so before the event that triggered the scan is handled.
  - The handler passes `ControllerEventHandler.set_up_slot`, which gives the slot a fresh, active
    selection and Film Strip mode.
  - The render's `_register_new_controllers` now only calls `set_up_slot` for a known slot left
    without a selection (a scene recreated around the singleton manager's controllers).
  - The press path still makes a selection on assignment, as it did when the render had run
    first; the mode is already there.
- Tests in `test_bitmappy_controller_event_handler.py::TestHotPlugIsFollowedAtOnce`. Before the
  fix 5 failed (mode `None`, or no slider indicator); planting the old behavior (a no-op
  `on_slot_taken`) fails 6:
  - `test_a_press_in_the_frame_a_pad_is_plugged_in_or_the_next_takes_effect[0]`: the arrival-frame
    Start activates the pad in Film Strip. It was the weak `..._acted_on[0]`, which checked
    assignment only.
  - `test_a_press_in_the_editors_first_frame_takes_effect`.
  - The M7 cases, now pressing in the arrival frame: the replug under a new instance id, and the
    pad absent at the start.
  - `TestAFreedSlotStartsFresh::test_a_freed_slot_loses_its_slider_indicator`, which no longer
    runs a frame first.
- `TestMultiControllerManagerScanning` checks that only new controllers are reported taken.

## Defect class and sweep

- **Class**: two code paths that set up the same object, one of them incomplete.
- **Sweep, before the fix**:
  - Selections were created in `event_handler.py` (two places, no mode), `visual_indicators.py`
    (with a mode), and `film_strip_operations.py`'s reinit (no mode; it leaves the mode switcher
    as it is).
  - Modes were registered only by the render and the trigger path.
- **Sweep, after the fix** (corrected after the re-review's m1 and m3, 2026-12-07):
  - Selections are made only by `set_up_slot` (active, on the first animation, Film Strip mode).
    The press path's get-or-create, which only a slot with no selection reaches (a scene
    recreated around the manager, before a render), made an inactive one with no mode; after
    re-review 2 it calls `set_up_slot` too:
    `test_a_press_on_a_slot_left_without_a_selection_sets_it_up`.
  - The coordinator's ruling on "Both should work" (2026-12-07): whichever of A and Start comes
    first gives the pad its color, once, and its film strip indicator; neither recolors it
    (`NO_COLOR_YET`). Pressing Start again used to take the next color; that ruling was
    reversed by the owner the same day ("Yes"): the first A or Start colors the pad, each later
    Start moves it to the next free color, A never re-colors
    (`TestStartStepsAPadsColor`).
  - The press path's assignment used to replace `set_up_slot`'s active selection with an inactive
    one, so a first A did nothing until Start. It now keeps the selection, so both work (the
    owner, 2026-12-07: "Both should work."): `TestTheFirstPressActsWhetherAOrStart`.
  - The film-strip reinit used to give a known controller without a selection an inactive one
    with no mode, which the render's set-up then skipped. It now calls `set_up_slot`:
    `test_sets_up_a_known_controller_left_without_a_selection`. A pad swapped in during a reinit
    is set up by the reinit's scan, and the restore puts the same state on it (first animation,
    frame 0, active): `test_a_pad_swapped_in_during_the_reinit_starts_fresh`.
  - Modes are registered by `set_up_slot` and by the trigger path.
- **Invariant**: every slot that holds a selection has a mode (`_assert_every_selection_has_a_mode`,
  in the arrival-frame tests).
