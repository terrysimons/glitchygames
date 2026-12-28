# Bitmappy Replaced an Unsaved Drawing Without Asking

- **Description**: Load (the dialog and the browser's picker), New, a file dropped on the canvas
  and an AI sprite each replaced the canvas's content at once, whether or not the drawing had
  unsaved changes. Hours of pixel work went with one stray drop or one mistaken Load. Only a quit
  asked.
- **Status**: Fixed (2026-12-28, `fix/bitmappy-asks-before-replacing-unsaved-work`).
- **Priority**: Medium (silent data loss, easy to trigger).
- **Found by**: The review of the quit prompt (plans/future-work.md, Minor 10).
- **Root Cause**: `has_unsaved_changes` was read only by `agrees_to_quit`. Each replacing path
  (`load_named_file`, `load_opened_file`, `on_new_file_event`, the drop's `_load_dropped_file`
  and the AI's `_load_ai_sprite`) called the canvas's load or the new-canvas code directly, with
  no shared place to ask.
- **Test gap**: Tests of those paths started from a clean or freshly painted editor and asserted
  the replacement happened; some (`test_a_dropped_picture_is_a_fresh_start`,
  `test_a_new_canvas_after_changes_is_a_fresh_start`) asserted that a painted drawing was replaced
  with no prompt, as the wanted behavior. Nothing counted the callers of the content-replacing
  calls.
- **Fix**: One guard, `BitmapEditorScene.replace_content_after_asking`. With unsaved changes it
  shows the replace prompt (Save... / Discard changes / Cancel, the quit prompt's kind);
  Cancel leaves everything as it was, Save replaces only after a successful save. An AI answer
  that arrives while the prompt is up waits in the queue and is offered after. The owner's
  follow-ups: a file is read and checked before the prompt (a refused file gets only its error,
  a good one is parsed once), and an AI answer over the untouched previous AI result asks nothing. See
  docs/architecture/bitmappy.md, "Replacing the sprite asks first with unsaved changes".
  Review follow-ups: a cancelled or failed Save dialog declines the request (it had been
  dropped silently, leaking the AI request); the canvas's load and the new-canvas step refuse
  with a `RuntimeError` outside the guard's `proceed`; a request replaced while waiting says so.
- **Defect class**: a content-replacing path that does not go through the one guard.
- **Sweep**: every caller of `on_load_file_event` and of the new-canvas code, listed in
  `TestNoPathReplacesWithoutAsking` (covered: Load dialog, browser picker, drop, New, AI;
  `--file` at start-up has nothing to lose). Not covered: a film strip drop (replaces a frame,
  undoable, not the canvas's sprite).
- **Tests**: `src/apps/bitmappy/tests/test_bitmappy_replace_prompt.py` (every path, each choice,
  nothing-unsaved, failed save, queued AI answers, the invariant). They failed on the base:
  40 failed and 5 errored of 51.
