# A Controller Drag Made Two Undo Steps

- **Status**: Resolved (2026-11-28, the owner's choice: option A, read the drags where they live,
  with a check for the whole class)
- **Found by**: plans/2026-11-26-ty-checks-the-tests.md step 2, typing
  `test_bitmappy_event_handlers.py`, whose fixture copied the controller handler's drag state onto
  its editor stand-in.

## What happened

A controller in canvas mode pressed A, moved twice and released, painting 3 pixels. The undo
history held two steps for it: the drag's own `BrushStrokeCommand`, and a duplicate the next
mouse stroke's submit made from 3 pixels the canvas interface had collected and left pending. The
first Ctrl+Z took the drag back; the second changed nothing. Had the frame changed in between, the
pending pixels would have been recorded on whatever frame was current then. Measured on the real
editor through the real controller handler (`.ledger/triage-tools/controller-drag-double-track/`).

## Root cause

`AnimatedCanvasInterface._is_controller_drag_active` (`canvas_interfaces.py`) read
`parent_scene.controller_drags` behind a `hasattr`. The drags live on the editor's controller
handler (`editor.controller_handler.controller_drags`); nothing ever put them on the editor, so the
check was always False and the canvas interface recorded every drag pixel as the mouse's. A
comment beside the interface's `Any`-typed canvas already named "the scene's missing
controller_drags".

The check also required a pixel already drawn, so a drag's first pixel (painted as A goes down)
was left to the canvas interface on purpose (#63, 2025: "allow the initial pixel to be painted and
tracked normally"). The drag records that pixel too and submits it at its end, even for a single
press, so the canvas's copy was always a duplicate; an active drag now counts from its start.

## Test gap

`test_bitmappy_event_handlers.py`'s fixture set `editor.controller_drags` (and the two continuous
dictionaries) from the handler, "because controller handler code references self.editor.*", and
the interface's own tests put `controller_drags` on a mock `parent_scene`: every test ran against
a state the real editor never has. No test drove a controller drag on the real editor and counted
its undo steps.

## Fix and tests

- The interface reads the drags from `editor.controller_handler`; any active drag counts.
- `test_bitmappy_controller_canvas_operations.py::TestAControllerDragIsOneUndoStep` (real editor,
  real handler): nothing is left pending after a drag; one undo takes it back and no duplicate step
  follows. Both failed before the fix (3 pixels pending, then 1; 2 steps where 1 belongs).
- The six tests of `_is_controller_drag_active` and its `set_pixel_at` path run on the real editor
  with the drags on its handler; "an active drag without pixels" is now active.
- The fixture's copies are gone.

## Defect class and sweep

**Class:** state looked up by name on the editor that lives elsewhere, so the lookup is always
false and its branch never runs (the same as BUGS.md #178 item 22, `applying_undo_redo` read on the
handler).

**Sweep:** every `hasattr`/`getattr` by name on the editor in Bitmappy's source, 30 names, checked
against a built editor: only `controller_drags` (fixed) and `_pixel_changes_list_dirty` were
missing. The latter was set when missing and never read; it is removed. The continuous-movement
and slider-adjustment dictionaries are read on the handler, where they live.

**Invariant:** `test_bitmappy_editor_scene.py::TestEveryEditorAttributeLookedUpByNameExists` scans
Bitmappy's source for those lookups and fails on any name a real, built editor lacks, naming its
file and line (the old `controller_drags` lookup, planted back, fails it).

**Widened (2026-11-29):** the scan covered lookups on the editor only. A sibling on the controller
handler was found by hand: `film_strip_operations.py` logged
`getattr(self.handler, 'selected_animation', 'None')` and `selected_frame` the same way, but the
selection lives on the editor, so the debug line always printed "None". The check now also scans
lookups on the handler (`self.handler`, and `self` in `controllers/event_handler.py`) against the
real editor's handler (`test_the_controller_handler_has_every_attribute_looked_up`); it failed on
exactly those two names before the log read the editor's values.
