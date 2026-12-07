# A Lone Stand-in Pad Was Never Found

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`).
- **Found by**: the Bitmappy controller layering triage (2026-12-07).

## What happened

`STAND_IN_PAD` used alone (tests/input/stand_in_devices.py) was a device set SDL cannot produce:
it sits at device index 1 while counted as one device. The engine opens indexes 0..count-1, so it
opened index 0, found no stand-in there and used an "Unrecorded device 0" stand-in (instance id
-1): the pad was never seen. An engine test declared that warning as expected, and Bitmappy's
helper worked around it with `dataclasses.replace(..., device_index=0)`.

## Root cause

`stand_in_registry` kept each descriptor's device index as given, whatever the set.

## Fix and tests

- Devices plugged in at the start whose indexes are not already 0..count-1 (in any order) are
  numbered by their position, as SDL numbers the devices present; devices to be hot-plugged keep
  theirs (their device-added events name them).
- `tests/input/test_devices.py::TestStandInDeviceIndexesAreSdls` (the lone pad is found at index 0
  and is a controller there: failed before, `is_controller(0)` answered False); the engine test's
  stale warning declaration is gone and it checks the pad is the device seen;
  `test_bitmappy_controller_event_handler.py::TestMappedControllersOnly::test_a_lone_stand_in_pad_is_found`.

## Defect class and sweep

A test double that can describe a state the real system cannot produce. Sweep of stand-in set
users: every other set in the tests is [stick at 0, pad at 1] or hot-plugged (Zombies), covered.
