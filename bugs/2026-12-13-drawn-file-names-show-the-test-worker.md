# Drawn File Names Show the Test Worker

- **Description**: The pre-push driver comparison (`nox -s compare-drivers`, dummy against cocoa)
  failed on three tests in `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py`
  (`test_save_writes_the_file_then_ends_the_run`, frame 22;
  `test_a_sprite_opened_with_the_load_dialog_quits_at_once`, frame 17;
  `test_a_saved_picture_quits_at_once_and_a_later_change_asks_again`, frame 17). Evidence (images):
  `.ledger/triage-tools/batch-378-377-drivers/differences/dummy-vs-cocoa/*/dummy-frame-22.png`
  against `cocoa-frame-22.png`.
  Three more tests had the same defect latent (their failed saves put `tmp_path` into the error
  text too): `test_a_save_that_failed_still_asks`, `test_a_save_that_failed_from_the_prompt_does_not_quit`,
  `test_a_failed_save_from_the_prompt_keeps_the_drawing`.
- **Status**: Fixed (2026-12-13, `fix/drawn-file-names-hold-no-worker-number`, tests only).
- **Priority**: Medium. A pre-push gate failure that depends on which xdist worker ran a test.
- **Root Cause**: The tests typed `str(tmp_path / 'face.toml')` into the Save or Load dialog's
  input box. `tmp_path` holds the xdist worker's id (`.../popen-gw13/test_.../face.toml`). Since
  #373 the box scrolls to show the end of a long name, so the drawn frame showed `n-gw13/...` on
  one run and `n-gw12/...` on the other: the frames depended on the worker.
- **Evidence**: The driver comparison's difference images (above): the box showed `n-gw13/...` on
  one run and `n-gw12/...` on the other. Reproduced in the committed tests: typing the absolute
  `folder / 'face.toml'` in two folders that differ only in the worker part draws different input
  boxes (`test_an_absolute_name_draws_differently_in_folders_of_different_workers`); a first draft
  of the regression test that typed the absolute path failed before the fix. Planted-defect checks
  on the committed tests: putting `str(tmp_path / 'face.toml')` back into
  `test_save_writes_the_file_then_ends_the_run` fails at once (the typing helper refuses an
  absolute name); typing it into the load test by bypassing the helper is caught only by the
  driver comparison (`present 17 differs (pixels)`), as before.
- **Solution**: The tests change into their temporary folder (`monkeypatch.chdir(tmp_path)`) and
  type a relative name (`face.toml`, `ball.toml`, `not-a-folder/face.toml`); Bitmappy's Load and
  Save take the name as typed. The assertions about where the file lands are unchanged. The tests
  type through `_type_the_name`, which raises on an absolute name.
- **Test gap**: Nothing stopped a drawing test from putting a run-specific value (a temporary
  path) on screen.
- **Defect class**: a drawing test puts a run-specific value (temporary path, pid, worker id,
  time) into drawn text. Conservation invariant: the same scenario draws the same pixels on every
  run (the driver comparison; the regression test pins it for the Save dialog's box).
- **Sweep**:

  | Place | Result |
  | --- | --- |
  | `test_bitmappy_quit_prompt.py`, six tests typing a path: `test_a_saved_picture_quits_at_once_and_a_later_change_asks_again`, `test_save_writes_the_file_then_ends_the_run` (save); `test_a_save_that_failed_still_asks`, `test_a_save_that_failed_from_the_prompt_does_not_quit`, `test_a_failed_save_from_the_prompt_keeps_the_drawing` (failed save); `test_a_sprite_opened_with_the_load_dialog_quits_at_once` (load) | Covered (fixed) |
  | `test_bitmappy_failed_save.py:19` | Not drawn: unmarked, calls `on_confirm_event` with no frame presented (the probe saw the path in an `InputBox` and a `MultiLineTextBox`, in this unmarked test only) |
  | `tests/ui/test_dialogs.py:991` | Not drawn: unmarked, a direct `on_confirm_event` call (probe: path in an `InputBox`, unmarked test) |
  | `test_bitmappy_editor_scene.py` `test_a_load_that_fails_keeps_the_history`, `test_bitmappy_on_load_file_event.py` `test_a_missing_file_is_reported_in_the_editor` and `test_load_file_not_found` | Path reaches the editor's text box through `_show_load_message` (`animated_canvas.py:1374`, `:1379`), but all three are unmarked: no frame is presented |
  | Marked Bitmappy tests taking `tmp_path` (editor_scene:4396, film_strip_operations:753, film_strip_drop_png:141, film_strip_sprite:741/805/856, onion_skinning, coordinator, undo_redo, visual_indicators) | No path text reaches a screen. Evidence: a temporary probe (not committed) wrapped the `text` setters of `InputBox`, `TextSprite` and `MultiLineTextBox` and logged any value containing `pytest-of`, `popen-gw` or `private/var/folders`, over all of `src/apps/bitmappy/tests` and `tests/ui` (5255 passed). Hits (run after the fix): none in the six fixed tests; only the two unmarked sibling tests, the three unmarked load-error tests, and the deliberate mechanism test. A successful load shows the sprite description (`animated_canvas.py:1634`), not the name. Limit: the probe sees those three widgets only, on dummy |
  | Rest of the repository's marked tests | Not audited line by line; the driver comparison covers them |

- **Defect class guard**: `_type_the_name` refuses an absolute name; the mechanism test
  (marked `frames_vary`, because it draws an absolute path on purpose) shows why.
- **Tests**:
  `src/apps/bitmappy/tests/test_bitmappy_quit_prompt.py::TestADrawnFrameHoldsNothingOfTheRun` (mechanism, same box for a relative name, the helper's refusal and acceptance).
