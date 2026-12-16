# The File Dialogs Raise over a Scene Without Bitmappy's Handlers

- **Description**: `NewCanvasDialogScene`, `LoadDialogScene` and `SaveDialogScene` take any `Scene`
  as `previous_scene`, but confirming one calls names that only Bitmappy's editor has. Over any
  other scene, the confirm button raises AttributeError and the error leaves the frame loop.
- **Status**: Open
- **Priority**: Low. Only Bitmappy shows these dialogs, and its editor has every name; a game that
  uses them from the engine finds out when the player confirms.
- **Reproduction** (2026-12-15, macOS, dummy drivers, the frame harness): over a `Scene` subclass
  that adds nothing, set `next_scene` to the dialog, type `8x8` and click the confirm button.

  | Dialog | Raises AttributeError for | `dialogs.py` line |
  | --- | --- | --- |
  | New Canvas | `on_new_file_event` | 408 |
  | Load | `canvas` | 461 |
  | Save | `canvas` | 533 |

- **Root Cause**: the parameter is typed `Scene`, but it is stored as `self.previous_scene: Any`
  (line 221), so no type checker sees that a `Scene` has neither name. Save catches `OSError`,
  `ValueError` and `KeyError` only.
- **Test gap**: the dialogs' confirm tests run over Bitmappy's editor or a stand-in that has the
  names.
- **Defect class**: a handler looked up by name on an untyped owner (plans/future-work.md, "Bugs
  found and not fixed yet", has the typed callbacks that would replace these).
- **Reporter**: Found by the review of the widget callbacks work
- **Date Reported**: 2026-12-15
- **Files**: `src/glitchygames/ui/dialogs.py`
