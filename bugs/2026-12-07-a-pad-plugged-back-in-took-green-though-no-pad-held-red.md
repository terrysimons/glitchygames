# A Pad Plugged Back In Took Green Though No Pad Held Red

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`; the owner chose
  "the first color no present pad holds").
- **Found by**: the owner, with a real DualSense on macOS: "Unplug/replug turned me from red into
  green". Triage: `.ledger/briefs/item-bitmappy-replug-triage.md` (Ledger, not in git).

## What happened

- One pad, colored Red by its first Start, was unplugged and plugged back in (SDL gave it a new
  instance id, 2). It took slot 0 again, gray, as it should.
- Its first A gave it Green, though no pad held Red. With two pads Red and Green, Red unplugged,
  a new pad took Blue.

## Root cause

- `MultiControllerManager.assign_color_to_controller` started a gray pad's search at
  `CONTROLLER_COLORS[next_color_index % 4]`. `next_color_index` counted every first coloring in
  the process (on the singleton manager, so across editor scenes too) and nothing lowered it on
  a disconnect, so the color depended on how many pads had been colored before, not on which
  colors the pads present held.

## Test gap

- `test_a_forgotten_and_returned_slot_starts_fresh` asserted only that the returned pad got
  some color (`!= NO_COLOR_YET`), not which.
- Every color test started from a fresh singleton and colored each pad once; several pinned the
  mechanism (`next_color_index == 1`) instead of the color seen.

## Fix and tests

- A gray pad takes the first palette color no other pad holds (Red, Green, Blue, Yellow); the
  counter is gone. With every color held (a fifth controller a direct caller adds; the editor
  gives four slots) it shares Red. Later Starts are unchanged (the next free color after its
  own).
- Tests (`src/apps/bitmappy/tests/test_bitmappy_controller_event_handler.py`, real engine events
  through the stand-in devices), each failing before:
  `TestStartStepsAPadsColor::test_a_pad_plugged_back_in_alone_takes_red_again` (got Green) and
  `test_a_new_pad_takes_the_first_color_no_pad_holds[a_first|start_first]` (got Blue).
- The tests that pinned the counter now assert colors (the colored pads hold the first free
  colors): `test_bitmappy_multi_controller_color_assignment.py`,
  `test_bitmappy_multi_controller_troubleshooting.py` and the handler tests.
- CONTROLLER_CONTROLS_README.md, docs/multi_controller_system.md and docs/architecture/bitmappy.md
  say "the first free color" for "the next color in order".

## Defect class and sweep

Per-pad state derived from past pads instead of the pads present (property: everything Bitmappy
keeps for a slot is a function of the pads present now). Sweep of the per-slot and per-instance
state when a slot is freed: controllers, assigned_controllers and devices_without_a_slot (covered),
selections, modes and trigger history, drags, continuous movements, collision and slider
indicators, film strip selections (covered), `next_color_index` (this bug, removed), the undo and
redo history (uncovered: bugs/2026-12-07-a-new-pad-redid-the-steps-of-the-pad-that-left.md, fixed
with this). Not probed: `film_strip_coordinator._preserved_controller_selections` across a strip
rebuild that straddles an unplug; `slider_indicator_sprites` (declared, never written).
The conservation invariants are `test_bitmappy_controller_event_handler.py::TestUnplugReplugInvariants`: after every step every
per-slot container holds only held slots, and each newly colored pad holds the first free
color; planting the old counter fails the color invariant in every sequence.
