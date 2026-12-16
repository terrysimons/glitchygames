# Coverage Counted Branches That Never Ran

- **Description**: The 100% branch-coverage rule could pass on a branch no test takes, depending on
  test order. The local gate said 100% while macOS CI's shuffled run of the same tree failed at
  99.99% (#346): `UndoRedoManager._label_of`'s fallback, which no test reached, was counted as
  covered.
- **Status**: Fixed here (2026-12-16, `fix/coverage-counts-code-that-never-ran`) by holding coverage
  at 7.17.0. The defect is coverage.py's and is still in 7.18.0, the newest release.
- **Priority**: High. A gate that passes falsely hides real test gaps.
- **Root Cause**: coverage 7.17.1 and later, with the `sys.monitoring` core (the default on Python
  3.14+). For each line event the core also records an arc from the last line it saw in that
  function, and only a return event clears that line (`last_line` in coverage/sysmon.py, added for
  coverage issue 2167). Every event is switched off once it has fired, so a later call that returns
  from a place already seen sends no return event: its last line stays, and the next new line, in a
  different call, is joined to it. When the two lines are the ends of a real branch, the report
  counts that branch as taken. Python's own events are correct. #213 (2026-11-15) brought it in,
  moving coverage from 7.17.0 to 7.17.3.
- **Evidence**: A six-line function and three calls: 100% on 7.17.1, 7.17.3 and 7.18.0 with the
  default core, 92% with the missing branch named on 7.17.0 or with `COVERAGE_CORE=ctrace`; with
  another order of the calls, 92% everywhere. The raw `sys.monitoring` events, logged with no
  coverage running, never hold the branch. A second form needs no loop: a call that raises leaves
  its last line behind in the same way.
- **What it hid**: Nothing found on main at #402. The whole suite under `ctrace`, which does not have
  the defect, also covered every line and all 24,742 branches. It can hide a branch, not a line:
  both ends of a false arc did run.
- **Fix**: `constraint-dependencies` in pyproject.toml's `[tool.uv]` caps coverage at 7.17.0 (the
  owner, 2026-12-16), so `uv sync --upgrade` cannot bring it back. Considered instead: the `ctrace`
  core everywhere (1.6 to 1.9 times the test time, against CI's one-hour job limit).
- **Cost of the cap**: coverage's later fixes are given up, and 7.17.0 reports a one-line class body
  (`class Name: ...`) followed by another statement as a missed branch (coverage issue 2167).
- **Test gap**: Nothing checked the tool that measures the tests.
- **Tests**: `test_coverage_never_counts_a_branch_no_call_took` (`tests/test_workspace_config.py`)
  measures both forms as the project's runs are measured, and fails on 7.17.3 and 7.18.0. The cap
  may be lifted once it passes on a newer release with the default core (no `COVERAGE_CORE` set).
- **Not affected**: `services/ai-service` locks coverage 7.17.2 but measures lines only, not
  branches.
- **Files**: `pyproject.toml`, `uv.lock`, `docs/sbom.cyclonedx.json`, `tests/test_workspace_config.py`.
