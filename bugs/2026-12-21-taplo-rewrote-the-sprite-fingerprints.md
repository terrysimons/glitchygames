# taplo Rewrote the Sprite Fingerprints in the Gate

- **Description**: `tests/fixtures/sprite_pixel_fingerprints.toml` is written by its own recorder
  (`scripts/record_sprite_fingerprints.py`, through tomlkit), and
  `tests/test_repository_sprite_pixel_fingerprints.py::test_the_recording_is_the_writers_text`
  requires its exact text. It was not among taplo's excludes, so the gate's format hook rewrote it
  and that test failed.
- **What was seen**: Bundle 4's gate (2026-12-21): "format (code, toml) ... Failed: files were
  modified by this hook", then `test_the_recording_is_the_writers_text` failed in the shuffled run;
  the worktree held the rewritten fixture afterwards (put back by re-running its recorder, which
  reported 0 differences).
- **Status**: Fixed.
- **Fix**: the file is in `.taplo.toml`'s excludes. A new guard,
  `tests/test_ci_config.py::test_taplo_would_rewrite_no_tracked_toml_file_it_formats`, runs
  `taplo format --check` over every tracked TOML file outside the excludes (exit status only, each
  file with its own line ending) and names any taplo would rewrite. It failed before the exclude,
  naming exactly this file of the 77 it checks, and passes after.
- **Root Cause**: a second instance of bugs/2026-12-08-taplo-format-rewrites-engine-written-files.md.
  That fix's guard (`test_taplo_leaves_the_files_the_engine_writes_alone`) checks a hand-kept list
  (sprite files and the sound render fixture), so a new writer's file was not on it.
- **Test gap**: the guard listed the writers' files instead of checking what taplo does; the
  targeted runs and the full suite passed, and only the gate's format hook showed it.
- **Class**: a committed file whose exact text a test requires, rewritten by a formatter. The new
  guard covers every tracked TOML file taplo formats. Not covered: other formatters (ruff formats
  Python only, whose files no test requires byte for byte).
