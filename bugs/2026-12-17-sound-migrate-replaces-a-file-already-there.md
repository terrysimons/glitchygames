# sound-migrate Replaces a File Already There

- **Description**: `glitchygames sound-migrate FILE` wrote `<stem>.v1.toml` beside FILE (or the file
  named with `--migrated-output`) and silently replaced one that was already there, including a
  migrated file someone had edited by hand since the first run.
- **Status**: Fixed 2026-12-17
- **Priority**: Medium. Hand edits to a migrated sound file are lost with no warning.
- **Reproduction** (2026-12-17, macOS): migrate a recipe file, edit `recipes.v1.toml`, migrate the
  same file again: exit 0 and the edit is gone.
- **Root Cause**: `sound_migrate` refused only an output equal to its input and one that could not be
  opened (`output_refusal`, which opens for append and so accepts an existing file). The write itself
  was already atomic (`write_aside_then_replace`), which made the replacement clean, not asked for.
- **Fix**: an existing output (not a directory) is refused with one line naming it
  (`<path>: already exists; not replacing it`), exit `CANNOT_WRITE_OUTPUT` (73, `os.EX_CANTCREAT`:
  the output cannot be created; `OPTIONS_REFUSED` stays for the output being the input), and nothing
  is written. Help text, module docstring, docs/architecture/sound.md and gameplay_replay.md say so.
  No `--force` option was added (the owner decides).
- **Tests**: `test_migrate_refuses_to_replace_a_file_that_is_already_there` (default and named
  output) and `test_migrate_twice_writes_once_and_refuses_the_second_run` in
  `tests/replay/tools/test_sound_tools.py`; both failed before the fix.
- **Test gap**: the tests covered an output equal to the input and an unwritable one, never an
  existing, different file.
- **Defect class**: a tool writes a file the user named or implied without asking whether it exists.
  Sweep of every `TOOLS` entry that writes a file: sound-migrate (fixed); sound-render
  `--sound-output` (replaces; to-do row in plans/future-work.md); record-trace (to-do row in plans/future-work.md), record-golden-trace, record-session,
  rebaseline and replay-digest outputs (replace; re-recording over a file is the point, uncovered,
  owner's call); performance-pages, listening-*, sound-cache-*, font-cache-* and measure write
  generated or cache or ledger files they own (by design).
- **Reporter**: the Ledger
- **Date Reported**: 2026-12-17
