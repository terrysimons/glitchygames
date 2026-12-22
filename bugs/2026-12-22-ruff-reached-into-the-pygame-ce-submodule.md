# ruff Reached Into the pygame-ce Submodule

- **Description**: ruff's settings (`[tool.ruff]` in pyproject.toml) did not exclude
  `third_party/`. Where the pygame-ce submodule is checked out, ruff reads its folder under the
  submodule's own `pyproject.toml`: its default include (stubs too) applies there, and the
  project's `**/pyproject.toml` include names that settings file as well. So `ruff check .` and
  `ruff format .` reached another project's files: its 192 stub files and its settings.
- **What was seen**: Bundle 5's full suite (2026-12-22) failed
  `tests/test_ruff_scope.py::test_the_nox_targets_cover_the_same_files_as_the_include_list`: 192
  `third_party/pygame-ce` files in ruff's include, none named by a nox target. The bundle's
  worktree had the submodule checked out, as the main checkout does; Bundle 3's worktree, where
  the test came in (#428), had an empty submodule folder, so its gate never saw it. A review of
  Bundle 4's fixes saw `ruff format --check` flag 3 of the stubs.
- **Status**: Fixed.
- **Fix**: `extend-exclude = ["third_party"]` in `[tool.ruff]`, as taplo (`.taplo.toml`) and
  deptry already exclude it (the owner's yes, 2026-12-22). The nox lint and format sessions name
  their targets (`noxfile._CODE_DIRS`), so they never reached it; a bare `ruff check .` or
  `ruff format .` did.
- **Root Cause**: the include list was widened to name every kind of file the project keeps
  (#428, `**/pyproject.toml` among them), and ruff reads configuration per folder; nothing kept
  the submodule out.
- **Test gap**: CI checks out no submodule, so only a checkout with it showed the difference.
  Regression test: `tests/test_ruff_scope.py::test_ruff_leaves_the_pygame_ce_submodule_alone`
  plants a submodule (its own settings and a stub) under the project's settings. It fails with
  the exclude removed and passes with it, with or without a real submodule.
- **Class**: a tool run over `.` reaching a nested project. Covered: taplo (`third_party/**`,
  `**/.venv/**`, `.claude/**`), deptry, and now ruff. Not checked here: basedpyright and ty
  (their include lists name the project's own folders).
