# Scripted-Session Snapshots Ignored Controller-Layer Events

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`).
- **Found by**: the Bitmappy controller layering triage (2026-12-07).

## What happened

A scripted session (or a test) that posted a mapped pad's controller-layer events saw none of
them in the frame's input snapshot: after a posted full L2 pull and an A press, the snapshot's
`controller_axes` and `controller_buttons` were empty. So the session's snapshots disagreed with
its own events, and a game reading the controller layer from the snapshot saw nothing.

## Root cause

`PostedPolledInput` (`src/glitchygames/replay/tools/scripted_sessions.py`) followed only key,
mouse and joystick-layer events, and `overlay` never set the controller layer. It was written
when every scripted session ran in `--input-mode joystick`.

## Test gap

Nothing posted controller-layer events through it: the golden harness ran in joystick mode.

## Fix and tests

- A mapped pad (a `CONTROLLER_KIND` descriptor) is on the controller layer from the start, at
  rest, and follows its controller-layer axis and button events there; each layer follows only
  its own events. A recorded golden is unchanged: the goldens run in joystick mode and their
  replays serve their recorded snapshots.
- `tests/replay/tools/test_scripted_sessions.py::test_posted_polled_input_follows_the_pads_controller_layer`
  (failed before with `KeyError: 9`, no controller layer at all).

## Defect class and sweep

Layer-inconsistent state (the class of BUGS.md #248). Sweep of the snapshot's producers: the live
capture and recording (`live_sources.py`, both layers, covered), replay (recorded snapshots,
covered), `PostedPolledInput` (fixed). Not done: one posted event moving both layers, as SDL
does for a real pad (needs each stand-in's controller-to-joystick map and rests; waits for the
hardware check of real rests, #184.5).
