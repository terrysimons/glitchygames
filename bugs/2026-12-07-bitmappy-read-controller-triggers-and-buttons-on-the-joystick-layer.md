# Bitmappy Read Controller Triggers and Buttons on the Joystick Layer

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`).
- **Found by**: the Bitmappy controller layering triage (2026-12-07), from the hasattr sweep.

## What happened

On a mapped pad in the default `--input-mode auto`, releasing L2 (a controller-layer trigger
event with value 0) stepped the controller's mode: from Canvas to the A slider, with nobody
pulling anything. Both triggers read half pulled (0.5, 0.5), so both registered presses. On a pad
whose SDL mapping puts the triggers elsewhere (`lefttrigger:a2`) or on buttons, a full pull read
whatever joystick axis 4 was, and tilting the right stick could switch modes. Shoulder + A
(paint 8 pixels) jumped instead of painting on pads whose raw button 0 is not A.

## Root cause

`ControllerEventHandler._read_controller_trigger_values` ignored the event's own value and read
`current_input().axis(device_id=instance_id, axis=CONTROLLER_AXIS_TRIGGERLEFT / RIGHT)`: the
snapshot's joystick layer (`device_axes`), indexed by controller-layer axis ids, stretched from
-1..1 with `(raw + 1) / 2`. An axis that rests at 0.0 (the stand-ins, and any pad whose axis 4 is
not a trigger) read 0.5, at or above `TriggerDetector.TRIGGER_THRESHOLD` (0.4).
`is_controller_button_held` (called by the canvas strategy with `CONTROLLER_BUTTON_A`) read the
joystick layer's `device_buttons` with a controller-layer button id. SDL promises neither: the
controller layer gives a trigger from 0 (released) to SDL_JOYSTICK_AXIS_MAX (SDL_gamecontroller.h,
"not the same range" as the joystick layer), and "SDL makes no promises about what part of the
joystick any given axis refers to" (SDL_joystick.h).

## Test gap

No Bitmappy test drove either SDL layer through the engine: the golden harness ran in
`--input-mode joystick` with no devices, so controller events were blocked at SDL, and the
handler tests built events by hand. The test that covered the trigger read
(`test_bitmappy_bitmap_editor_scene.py`, `TestTriggerValuesFromSnapshot`) fed a controller event
joystick-layer axes 4 and 5, and the canvas strategy's `_hold_a_button` set the joystick layer: both
pinned the wrong read. No test gave the two layers different values for one physical input.
BUGS.md #248's sweep marked this reader as covered; it was not.

## Fix and tests

- Triggers are read on the controller layer: the moved one from `event.value`, the other from the
  snapshot's `controller_axis`, each `value / 32767` held to 0..1 (`_trigger_fraction`,
  `CONTROLLER_TRIGGER_FULLY_PULLED`). Buttons held come from `controller_button`.
- `test_bitmappy_controller_event_handler.py`, through the engine on stand-in devices
  (`running_editor_with_devices`): `TestTriggersOnTheControllerLayer` (rest, quarter, half and full
  pulls on both triggers read 0.0, 0.25, 0.5, 1.0; a trigger at rest never reads pressed nor steps
  the mode; one full pull steps once and its release steps nothing; the other trigger is read from
  the controller layer while the joystick layer disagrees) and `TestButtonsHeldOnTheControllerLayer`
  (the editor's answer equals the controller layer's while the joystick layer disagrees). Before the
  fix they read (0.5, 0.0) for a full pull, 0.5 at rest, and True for a button the controller layer
  did not hold.
- The pinning tests were corrected to SDL's contract (the joystick layer now holds the opposite
  and is ignored), not deleted.

## Defect class and sweep

A value read on one SDL layer with another layer's index, rest or range assumption (#248's
class). Property: a handler reads each event's values on the event's own layer. Sweep: Bitmappy's
`controllers/` (covered: the only snapshot reads were these two, now controller-layer);
`events/controller.py`, `events/joystick.py`, `input/action_map.py` (#248, covered), Drawing Fire's
`players.py` (controller layer only, covered), Zombies' `controls.py` (sticks only, covered).
Invariant: the parametrized two-layer tests above, where the joystick layer is made to disagree.
