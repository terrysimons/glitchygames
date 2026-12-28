# A Copied Frame Kept the Name of the Animation It Came From, and It Went Stale

- **Description**: Ctrl+C stored `'animation'` and `'frame'` (the source's name and index at copy
  time) in `FrameOperationManager._frame_clipboard`. A rename of the source animation did not move
  the name, and a delete followed by an animation of the same name made it point at a different
  animation. Nothing read either key.
- **Status**: Fixed (2026-12-28, `fix/bitmappy-copied-frame-follows-renames`).
- **Priority**: Low. No behavior was wrong: a paste goes to the selected frame and uses only
  pixels, size and duration (checked in the real editor, which passed on the base).
- **Found by**: Bundle 8's rename review (the row in `plans/future-work.md`).
- **Root Cause**: Unread, name-keyed state left out of `FilmStripCoordinator._move_name_keyed_state`
  (the editor's context is at ruff's public-method limit). A copy is a snapshot: its origin is
  not part of what a paste needs.
- **Test gap**: The only test of the keys asserted the stored values, so it held the stale data
  in place; nothing asked the clipboard to survive a rename or a delete.
- **Fix**: The copy no longer stores the two keys (`frame_operations.py`), so there is no origin to
  follow: the defect class (name-keyed state that no rename moves) cannot arise here.
- **Tests**: `TestACopiedFrameIsASnapshotNotAReferenceToItsAnimation`
  (`test_bitmappy_film_strip_undo_redo.py`): the clipboard's keys after a rename (failed on the
  base), and a paste after a rename and after a delete plus a same-name animation (real editor,
  Ctrl+C / Ctrl+V; these held on the base too).
