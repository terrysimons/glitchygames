# Drawn File Names Show the Test Worker

- **Description**: The pre-push driver comparison (`nox -s compare-drivers`, dummy against cocoa)
  failed on three tests in `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py`
  (`test_save_writes_the_file_then_ends_the_run`, frame 22;
  `test_a_sprite_opened_with_the_load_dialog_quits_at_once`, frame 17;
  `test_a_saved_picture_quits_at_once_and_a_later_change_asks_again`, frame 17). Evidence (images):
  `.ledger/triage-tools/batch-378-377-drivers/differences/dummy-vs-cocoa/*/dummy-frame-22.png`
  against `cocoa-frame-22.png`.
- **Status**: Fixed (2026-12-13, `fix/drawn-file-names-hold-no-worker-number`, tests only).
- **Priority**: Medium. A pre-push gate failure that depends on which xdist worker ran a test.
- **Root Cause**: The tests typed `str(tmp_path / 'face.toml')` into the Save or Load dialog's
  input box. `tmp_path` holds the xdist worker's id (`.../popen-gw13/test_.../face.toml`). Since
  #373 the box scrolls to show the end of a long name, so the drawn frame showed `n-gw13/...` on
  one run and `n-gw12/...` on the other: the frames depended on the worker.
- **Evidence**: The regression test below failed before the fix (two folders differing only in
  the worker part drew different input-box pixels) and passes after it.
- **Solution**: The tests change into their temporary folder (`monkeypatch.chdir(tmp_path)`) and
  type a relative name (`face.toml`, `ball.toml`, `not-a-folder/face.toml`); Bitmappy's Load and
  Save take the name as typed. The assertions about where the file lands are unchanged.
- **Test gap**: Nothing stopped a drawing test from putting a run-specific value (a temporary
  path) on screen.
- **Defect class**: a drawing test puts a run-specific value (temporary path, pid, worker id,
  time) into drawn text. Conservation invariant: the same scenario draws the same pixels on every
  run (the driver comparison; the regression test pins it for the Save dialog's box).
- **Sweep**:

  | Place | Result |
  | --- | --- |
  | `test_bitmappy_quit_prompt.py`: 6 tests typing a path into a dialog (save, failed save x3, load) | Covered (fixed) |
  | `test_bitmappy_failed_save.py:19` | Not drawn: not `draws_frames`, builds the dialog and calls `on_confirm_event`, no frame is drawn (the plugin fails a test that draws without the mark) |
  | `tests/ui/test_dialogs.py:991` | Not drawn: same, a direct `on_confirm_event` call; the marked tests in that file type no path |
  | Other Bitmappy `draws_frames` tests (`animated_canvas_sprite`, `editor_scene`) | Not drawn: the marked tests use no `tmp_path` text; the tests calling `on_load_file_event` / `on_save_file_event` with paths are unmarked |
  | `git grep` of drawn text built from a pid, worker id or time | None found in tests; the rest of the repository's marked tests are checked by the driver comparison itself (not audited line by line: out of reach of a grep) |

- **Tests**:
  `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py::TestADrawnFrameHoldsNothingOfTheRun`.
