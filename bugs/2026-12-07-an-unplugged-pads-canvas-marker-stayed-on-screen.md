# An Unplugged Pad's Canvas Marker Stayed on Screen

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`; the owner chose
  "the canvas redraws whenever its set of markers changes").
- **Found by**: the owner, with a real DualSense on macOS: "unplug didn't get detected", then "the
  gamepad icon stays on the screen is the thing". Triage:
  `.ledger/briefs/item-bitmappy-replug-triage.md` (Ledger, not in git).

## What happened

- The pad was painting in Canvas mode when it was unplugged. The engine and Bitmappy both
  dropped it in that frame (log: "Controller 0 is detached; forgetting it", "Controller slot 0
  freed"), but its canvas marker (the box in the pad's color) stayed on the screen, through the
  replug, until a press that redraws the canvas (the owner's log: Y, onion skin). Start alone did
  not clear it.

## Root cause

- The canvas draws controller markers from live state on each canvas redraw, and redrew for
  controllers only while some controller was in canvas mode, or on a mode change. Freeing a slot
  did neither (`VisualIndicators.forget_slot` removed the collision manager's indicator, which
  draws nothing), and once the slot was gone no controller was in canvas mode, so the old picture
  stayed.

## Test gap

- The freed-slot tests checked state containers (`visual_collision_manager.indicators`,
  selections, modes), never the screen.

## Fix and tests

- `VisualIndicators._update_canvas_indicators` compares the markers the canvas would draw
  (`CanvasRenderer.controller_indicator_colors_by_pixel`, made public: the one place that decides
  them) with the last frame's and redraws when they differ, as well as while a controller is in
  canvas mode. This covers an unplug and any future way a marker goes.
- Tests (`test_bitmappy_controller_event_handler.py::TestUnplugAndReplugOnTheScreen`, the real
  editor on stand-in pads, display pixels after idle frames; each first proves the marker is
  visible): `test_a_pad_unplugged_in_canvas_mode_leaves_no_marker_on_the_canvas` and
  `test_the_owners_unplug_replug_start_sequence_on_the_screen` (unplug, replug, Start: no marker,
  and the pad Red on the film strip), both failing before;
  `test_a_pad_unplugged_in_film_strip_mode_leaves_no_triangle_on_the_strip` (passed before:
  guards the covered sibling).

## Defect class and sweep

A state change that removes something drawn did not mark its surface dirty (property: after
idle frames the screen equals a fresh render of the current state). Sweep: film strip triangles
(covered by the selection diff, BUGS.md #154), slider indicators (covered: a probe found the
area restored after an unplug in a slider mode), re-color (covered, the collision indicator
follows the color), canvas marker on a mode change (covered), canvas marker on an unplug (this
bug). The conservation invariant is `test_bitmappy_controller_event_handler.py::TestUnplugReplugInvariants`: after every step of
unplug/replug sequences (one to three pads, several orders) the settled screen equals a freshly
started editor brought to the same pads; planting the old redraw rule fails it at each unplug
in Canvas.
