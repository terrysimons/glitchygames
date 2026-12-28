# Windows Paths Broke `match=` Patterns, and Text-Mode Fixtures Broke Byte Comparisons

- **Description**: Two tests of the performance-row migration (tests/test_migrate_performance_rows.py,
  PR #435) passed on macOS and Linux and failed on Windows.
- **What was seen**: Windows CI job 9117 failed (a) `test_a_path_that_is_not_a_checkout_is_refused_by_name`
  with pytest's "Invalid regex pattern provided to 'match'" (incomplete escape `\U`), and (b)
  `test_benchmarks_are_archived_under_their_paths` with `b'{"b": 2}\r\n' != b'{"b": 2}\n'`. Not the
  flake, not product code; main's Windows run was green.
- **Status**: Fixed (the tests); guard added for class A. The product code is unchanged: the
  migration copies bytes faithfully, as intended.
- **Root Cause**:
  - (a) `pytest.raises(..., match=str(refused))`: `match` is a regular expression, and a Windows
    path's backslashes are regex escapes. macOS paths hold none.
  - (b) The fixtures were written with `Path.write_text` (text mode: a line feed becomes CR LF on
    Windows), then compared byte for byte with `b'...\n'`.
- **Fix**: (a) `match=re.escape(str(refused))`. (b) The file's helper is now `write_fixture`,
  which writes exact bytes with `write_bytes`; every row and benchmark fixture the file compares as
  bytes goes through it. Sibling `match=` patterns were escaped (below).
- **Test gap**: no test ran with a Windows path or with CR LF translation on macOS or Linux, and
  nothing checked what a `match=` argument holds. Reproduced locally: a scratch test with
  `PureWindowsPath('C:\\Users\\...')` as `match=` raises the same regex error; a scratch pytest
  plugin (not committed) that makes `Path.write_text` write CR LF fails (b) with the same
  assertion, and with the fix all 55 tests of the file pass under it. Real Windows was not run.
- **Class**:
  - A: a path (or `str()`/`repr()` of a value) in a `match=` pattern without `re.escape`.
  - B: a fixture written in text mode, then compared as bytes (or the reverse).
- **Sweep**:

  | Class | Scope | Found | Result |
  |---|---|---|---|
  | A | 157 non-literal `match=` arguments in tests/, member tests/ and infra/tests | the migration test; infra/tests/test_glitchy_site_publish.py:240 (`str(source)`); `str(level)` (mascot-demo firefly), `repr(value)` (test_font_downloads), `bad_file` (test_measure_on_raspberry_pi); a parameter named `path` that held a regex (test_sprite_toml, renamed) | fixed, covered by the guard |
  | A | a pattern held in another name, built from a path elsewhere | none seen | uncovered (the guard cannot see it) |
  | B | 11 test functions that write text and read bytes or compare to a bytes literal with a line feed | only the migration tests were wrong; the other 10 round-trip the same bytes, hash what they read back, or test CR LF on purpose | fixed, the rest benign |

- **Guard**: tests/test_match_patterns_escape_paths_guard.py scans every test file, conftest and
  infra/tests for a `match=` argument built from `str()`/`repr()`/`fspath()`/`as_posix()`, a `/`
  join, a `Path(...)` call, or a name with a path word, outside `re.escape`; its self-tests plant
  each shape (fail) and the escaped forms (pass). Run on the old migration file it flags line 419.
- **Class B is not guarded**: the write and the comparison sit in different statements, often in
  different helpers, so a syntax scan either misses them or flags the many tests that read back
  what they wrote. The sweep above is the only cover; the rule that text files use plain text mode
  stays with tests/test_text_mode_source_guard.py for product writes.
