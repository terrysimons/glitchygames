# A New Pad Redid the Steps of the Pad That Left

- **Status**: Resolved (2026-12-07, branch `feature/bitmappy-controller-layers`; the owner chose
  "a freed slot's undo and redo steps are dropped").
- **Found by**: the replug triage's sweep of per-slot state (2026-12-07), by a probe.

## What happened

- Pad A entered Canvas (a mode change step on the editor's undo stack), Ctrl+Z put it back in
  Film Strip, and A was unplugged. Pad B took slot 0. Ctrl+Y redid A's step and switched B to
  Canvas. A step of the departed pad was applied to the new one; with the slot empty, the same
  step failed (`controller_modes[0]`, KeyError, logged) and stayed in the history.

## Root cause

- Controller mode and position steps (`ControllerModeCommand`, `ControllerPositionCommand`) name
  a slot, not a pad, and `ControllerEventHandler.forget_slot` left them in the history.

## Test gap

- The freed-slot tests checked the slot's live state, not the history that names it.

## Fix and tests

- `UndoRedoManager.forget_editor_steps(matching=...)` drops chosen steps from the editor's undo
  and redo stacks with their timeline entries, so the one history keeps its order (each
  timeline names one editor entry per editor step). `forget_slot` drops the freed slot's
  controller steps; frame steps (paint) stay, including a drag ended by the unplug.
- Tests, each failing before: `test_bitmappy_controller_event_handler.py::TestAFreedSlotStartsFresh::`
  `test_a_new_pad_never_redoes_the_steps_of_the_pad_that_left` (B was switched to Canvas) and
  `test_a_freed_slots_steps_leave_the_history_and_its_order` (slot 0's steps stayed).
  `test_bitmappy_undo_redo_manager.py::TestForgettingEditorSteps` holds the order and the
  invariant (editor entries equal editor steps) over every undo depth.
- `test_a_different_pad_in_a_freed_slot_starts_in_the_fresh_state` now counts the dropped mode
  step: the drag's paint is still one undo step.

## Defect class and sweep

Per-pad state kept beyond the pad (as bugs/2026-12-07-a-pad-plugged-back-in-took-green-though-no-pad-held-red.md).
History sweep: the editor's stacks hold the only slot-naming steps (mode, position); frame steps
name frames. Sibling, real in code but unreachable (the replug review's probe: nothing fills
`current_pixel_changes`): the controller drag's end (`controllers/canvas_operations.py`,
absorbing a pending pixel) pops the editor's undo stack directly without its timeline entry,
which would break the same one-entry-per-step invariant. Deleted at the owner's yes
(2026-12-07); its tests now pin that a drag end leaves the earlier history unchanged,
even with the mouse's paint pending. `current_pixel_changes` itself is removed too (the
owner's yes, same defect): its fallback reads in `frame_operations.py`
(`submit_pixel_changes_if_ready`, `check_single_click_timer`), its declarations (the editor,
`EditorContext`) and its initializations; `current_pixel_changes_dict` is the one collection of
unsubmitted paint, and the tests that pinned the list now drive the dict. The per-slot
invariant in `test_bitmappy_controller_event_handler.py::TestUnplugReplugInvariants` includes the history's slot-naming steps;
planting the old `forget_slot` (history kept) fails it in every sequence.
