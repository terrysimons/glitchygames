# A Sprite Save's Look at the File It Replaces Raised on Windows for a Folder

- **Description**: `sprite_toml.text_to_save_over` returns the text of the file a sprite save is
  about to replace, or None when there is nothing to keep, a folder included. It caught
  `IsADirectoryError`, which is what opening a folder raises on POSIX. Windows raises
  `PermissionError` (Errno 13) instead, so there it raised where its docstring promised None
  (#346's Windows run: `test_text_to_save_over_reads_a_sprite_file_and_nothing_else`).
- **Status**: Fixed (2026-12-10, branch `feature/mascot-demo`, #346).
- **Priority**: Low. The save's only caller (`AnimatedSprite`'s save) passes the destination
  file, which is a folder only by mistake.
- **Root Cause**: The folder case was told by the exception type, which differs by platform.
- **Fix**: A folder is asked for first (`path.is_dir()`), and None returned. `PermissionError` is
  not caught: a sprite file that exists but cannot be read still raises, so a save never drops
  its comments silently.
- **Test gap**: The folder case ran only on the host's own behavior; nothing simulated Windows'.
- **Invariant**: `tests/sprites/test_sprite_toml.py`:
  `test_text_to_save_over_a_folder_is_none_where_opening_one_is_refused` (read_text raising
  Windows' PermissionError) and `test_text_to_save_over_a_file_it_may_not_read_says_so`.
- **Siblings (swept)**: this was the only `except IsADirectoryError` in `src/` and `scripts/`.
  The tests that open a folder on purpose (`tests/templates/test_template_errors.py`,
  `tests/test_output_files.py`) already accept either error. Two `tests/api/test_api_client.py`
  log declarations spelled POSIX's text (`[Errno 21] Is a directory`, `/nonexistent/...`) and now
  build it for the platform.
