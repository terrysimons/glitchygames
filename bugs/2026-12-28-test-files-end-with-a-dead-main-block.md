# Test Files Ended With a Dead `__main__` Block

- **Description**: 31 test modules (22 in the engine's `tests/`, 9 in Bitmappy's `tests/`) ended
  in `if __name__ == '__main__':` calling `pytest.main([__file__])`, `unittest.main()`, or one of
  their own collected tests (found 2026-12-28 with the multi-ball scripts). pytest collects the
  modules, so nothing went unrun; the blocks were dead entry points that would run the tests a
  second time if someone ran the file, and a block that ran real code could hide a script no test
  runs.
- **Status**: Fixed (owner, 2026-12-28: queued with the multi-ball scripts decision).
- **Root Cause**: no rule or guard against an entry point in a test file; each was copied from a
  template. Confirmed on the base: an AST scan of every test file and conftest found 31 blocks
  (the first count, "about forty", also counted blocks inside strings and in helper commands,
  which are not test files).
- **Fix**: all 31 blocks deleted, with the `import pytest` / `import sys` lines that only they
  used. None ran real code (only `pytest.main`, `unittest.main`, or a call of a collected test), so
  no behavior was lost and nothing needed converting.
- **Test gap**: nothing scanned test files for an entry point.
  `tests/test_test_files_have_no_main_block_guard.py` scans every test file and conftest of the
  engine and the members (one test per file, 866 in all) and failed on a planted block in
  `tests/test_logging.py`; its scan test covers each spelling (quotes, reversed, mid-file, nested)
  and ignores a block inside a string.
- **Defect class**: a collected module carrying an entry point. Invariant: the guard above.
- **Sweep**: test files and conftests of the engine and every member: covered. Helper commands that
  are not test files (`tests/child_scans.py`, `tests/audio/*_probe.py`, `tests/circleci_split_records.py`,
  `tests/coverage_measured_files.py`, `tests/replay/removed_sprites_watch.py`) keep their blocks on
  purpose: they are commands, not collected (not guarded). `scripts/` is not tests: not scanned.
