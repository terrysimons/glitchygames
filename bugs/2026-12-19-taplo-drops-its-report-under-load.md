# taplo Drops Its Report Under Load, Keeping Its Exit Status

- **Description**: `taplo format --check` sometimes prints only its two INFO lines and none of its
  `ERROR ... not properly formatted path="..."` lines, though it still exits 1.
- **What was seen**: `tests/test_ci_config.py::test_taplo_leaves_a_nested_projects_environment_alone`,
  which read taplo's report for the path of a badly formatted control file, failed in Bundle 3's
  shuffled gate run (macOS): the report held no ERROR lines.
- **Measurement** (the Ledger's triage, 2026-12-19): the same order replayed on one worker passed
  (1422 tests), so not test order. taplo alone reported 300 of 300 runs. Under 16-way parallel load 121 of
  640 runs dropped the ERROR lines, while the exit status was 1 in 640 of 640. A formatted control
  exited 0 in 100 of 100.
- **Status**: Fixed (the test).
- **Fix**: the tests read taplo's exit status, never its report, in two runs: a tree holding only a
  badly formatted file must exit non-zero (the control), a tree holding only badly formatted files
  under a nested `.venv` and `.nox` must exit 0. taplo is given the platform's line ending
  (`--option crlf=true` when `os.linesep` is CRLF), so a line ending is never what it objects to
  (checked: a CRLF file passes `crlf=true` and fails `crlf=false`, an LF file the reverse). The
  copy of `.taplo.toml` is written in text mode, so it takes the platform's ending too.
- **Root Cause**: not found in taplo; its report is lossy under load. Its exit status is reliable.
- **Test gap**: the first version parsed the report text, so a lossy report made a correct run fail
  (and could as well have made a broken exclude pass if the control had not been required).
- **Class**: a test reading a tool's report text where its exit status says what is meant. Swept in
  tests/, scripts/ and noxfile.py: see the report of the ruff-gap item.
