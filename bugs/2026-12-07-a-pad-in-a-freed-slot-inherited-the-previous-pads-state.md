# A Pad in a Freed Slot Inherited the Previous Pad's State

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`).
- **Found by**: the review of that branch (finding I1, 2026-12-07), with a scratch probe.

## What happened

- Two pads were plugged in. Pad A pressed A and pulled L2 fully, so slot 0 was in CANVAS with L2
  recorded at 1.0. Both pads were unplugged, and pad B was plugged back in.
- Pad B took slot 0 still in CANVAS with L2 at 1.0. Its first A press started a controller drag
  and painted canvas pixel (0, 0).
- Its first L2 pull was swallowed: with L2 recorded at 1.0, the pull never crossed the threshold.

## Root cause

- `MultiControllerManager._handle_controller_disconnect` freed the slot by clearing only the
  manager's own dicts.
- Everything else Bitmappy keeps per slot stayed behind for the next occupant: the mode
  (`ModeSwitcher.controller_modes`), the trigger history (`TriggerDetector.last_trigger_states`
  and `last_trigger_times`), the selection, a drag in progress, continuous movements and the
  collision indicator.
- The render registers a mode only for a slot without a selection, so the stale mode was kept.
- `ModeSwitcher.unregister_controller` existed but nothing called it.
- Slots became the lowest free one on this branch, which made slot reuse by another pad routine.
  Under round robin, a replugged pad took a fresh slot until the fifth connection.

## Test gap

- The hot-plug test checked slot numbers only, and it re-plugged the same pad into its own slot.
- No test looked at a slot's state after a different pad took it.

## Fix and tests

- The one path that frees a slot now reports it before any new pad can take it.
  - The scan's disconnect calls `scan_for_controllers(on_slot_freed=...)` with the freed slot.
  - The handler's `scan_for_controllers()`, the only call site, passes
    `ControllerEventHandler.forget_slot`.
- `forget_slot`:
  - ends a drag in progress as a release would (one undo step);
  - stops canvas and slider movements;
  - drops the drag record, the mode and the trigger history (`unregister_controller` now also
    calls `TriggerDetector.forget_controller`), the selection, and the collision indicator.
- Slider indicators and film strip markers need nothing: each render rebuilds them from the
  active selections.
- Tests in `test_bitmappy_controller_event_handler.py`:
  - `TestAFreedSlotStartsFresh`, driven by real device removed and added events:
    - while the slot is empty, nothing is kept for it;
    - the drag became one undo step;
    - the next pad starts in Film Strip with both triggers at 0.0 and nothing held;
    - its first A paints nothing, and its first L2 pull steps the mode;
    - a pad that leaves in a slider mode takes its slider indicator with it.
  - `TestHotPlugIsFollowedAtOnce::test_a_pad_plugged_back_in_under_a_new_instance_id_takes_the_slot_fresh`.
- Before the fix the first test failed with `L2 state 1.0 == 0.0`. Each piece of the cleanup,
  planted back out, fails it.

## Defect class and sweep

- **Class**: per-slot state that outlives the slot's device.
- **Property**: everything keyed by a slot is dropped when the slot is freed, or is rebuilt
  every frame from state that is.
- **Sweep**, every dict keyed by `controller_id` in `controllers/` and on the editor:
  - Dropped by `forget_slot`: `controller_modes`, `last_trigger_states`, `last_trigger_times`,
    `controller_selections`, `controller_drags`, `canvas_continuous_movements`,
    `slider_continuous_adjustments`, and the collision manager's indicators.
  - Rebuilt every render: `slider_indicators` and `film_strip_controller_selections`.
  - Never written: `slider_indicator_sprites`.
- **Invariant**: `TestAFreedSlotStartsFresh` checks the empty slot holds nothing, and that a
  different pad starts fresh.
