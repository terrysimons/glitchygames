# Bitmappy Gave Joystick-Layer Devices Slots and Acted on the Wrong One

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`).
- **Found by**: the Bitmappy controller layering triage (2026-12-07).

## What happened

- Joystick-layer A (`--input-mode joystick`, or an unmapped pad) handed the device's instance id
  to the film strip as if it were Bitmappy's slot: a pad with instance id 9 called
  `select_current_frame(9)`, and a pad with instance id 0 (SDL numbers them from 0) acted on slot
  0, another device's.
- No joystick-layer handler ever assigned a device, so a joystick-layer device could never join
  the multi-controller system: its triggers never switched modes, its cursor never appeared.
- `MultiControllerManager` enumerated devices itself through the devices door, ignoring the input
  mode: an unmapped stick took slot 0 (and its color), so the first real pad was slot 1. Slots
  were handed out round robin, so a fifth device shared slot 0 with the first, and a device found
  after one left took the next slot, not the freed one.
- CONTROLLER_CONTROLS_README.md said L2 + R2 together means L2 wins (in Film Strip Mode both do
  nothing) and left the A slider out of the mode cycle.

## Root cause

`event_handler.py`'s `on_joy_button_down_event` used `getattr(event, 'instance_id', 0)` as the
slot, and `_get_controller_id_from_event` fell back to `event.joy` (a device index) as the slot;
`scan_for_controllers` counted and opened every joystick by device index, rather than reading the
engine's device list (`Scene.input_devices`), which knows which devices are mapped.

## Test gap

The joystick handlers were tested only with hand-built events and a pre-seeded manager, never
through the engine with a device the game sees; the manager's scan was tested with a mocked
devices door.

## Fix and tests

- The owner's decision (2026-12-07): Bitmappy uses mapped game controllers only, from the
  engine's device list. `scan_for_controllers(input_devices=...)` gives each device with a
  controller layer the lowest free slot (0..3); an unmapped device, and a fifth controller, take
  none, logged once as a warning. The joystick fallback is gone (`event.joy`, the joystick trigger
  reader, the joystick A/B actions); `_handle_trigger_axis_motion` takes a `ControllerAxisEvent`.
  The README matches the code and says unmapped devices are not used.
- `test_bitmappy_controller_event_handler.py::TestMappedControllersOnly` (through the engine): the
  stick takes no slot and the pad takes slot 0; in joystick mode no device takes a slot and every
  raw button does nothing; four pads, including instance ids 0 and 4000, each press into its own
  slot; a fifth takes none; hot-plug remove frees a slot and plugging back in takes it. Before
  the fix: `{5: 0, 9: 1}` for the stick and pad, slots in joystick mode, the fifth pad in slot 0.
  `test_bitmappy_multi_controller.py::TestMultiControllerManagerScanning` covers the scan itself.

## Defect class and sweep

An id from one namespace used as another (a device instance id or device index used as Bitmappy's
slot). Property: every handler maps instance id to slot through `MultiControllerManager`. Sweep of
Bitmappy's `controllers/` and editor: `multi_controller_select_current_frame` and every
`controller_id` argument now come from `get_controller_id` (covered); no other game keeps slots
(Zombies' roster keys on `InputDevice`, covered). Invariant: the four-pad test, whose instance ids
differ from their slots and device indexes.
