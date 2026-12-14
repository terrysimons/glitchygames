# Performance data in S3, sub-plan 2: engine: placed rows and known rows: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The engine's `performance-pages` builds from (row, main commit) pairs a caller gives,
with one placement rule shared by the engine tool and our docs build, and `measure`/`unmeasured`
can count rows held elsewhere (a synced bucket copy) without writing there.

**Architecture:** A frozen `PlacedRow` model and two pure functions in
`glitchygames/recording_metrics.py`: relabel a placed row as committed code (the existing
`_landed_run`, generalized), and place rows by their recorded commit. `code_tree.py` gains the
landed ref's commit list. `build_performance_pages` takes a `LedgerInputs` that may hold placed
rows; without them nothing changes (the git path stays the default until sub-plan 5's cutover).
A new tool option, `--known-rows-directory`, feeds `known_rows`.

**Tech Stack:** Python 3.15, pydantic, git (subprocess through `glitchygames.process`), pytest.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` ("Which rows are shown, and where",
"Measuring main on the Pis" step 2, "The Mac, by hand"). Master plan:
`plans/2026-12-12-performance-data-in-s3.md`.

## Global Constraints

- A row is shown when its recorded commit (`run.game_source_revision.commit`, i.e.
  `LedgerRow.commit`) is on main and `uncommitted_changes` is false; its point is that commit.
- A row the placements manifest names is placed at the manifest's commit, whatever it recorded.
- The engine never reads a bucket or a manifest: the project's script maps those to `PlacedRow`s.
- No behavior change for a caller that passes no placed rows (the engine tool for any project,
  our docs build until the cutover).
- Every new option is documented in the same branch (the tool's help, docs/architecture/
  gameplay_replay.md's tool list).
- Frozen pydantic models with `extra='forbid'`; keyword arguments; no `assert` outside tests; no
  new module-level mutable state (`tests/test_process_state_guard.py`).

## Review Focus

1. A placed row whose commit the landed history lacks (a manifest line for a commit that a later
   force-push removed): it must not be shown, and the build says how many it dropped (Task 2).
2. A row with `uncommitted_changes` true whose commit is on main (a Mac measured main's tip with
   edits): not shown (Task 2).
3. A shallow clone (CircleCI checkouts are blobless, not shallow, but a local `--depth` clone is):
   the commit list refuses with `LandedHistoryError`, naming `git fetch --unshallow`, as
   `landed_row_files` does (Task 1).
4. A known-rows directory that holds the bucket's nested layout (`replay-rows/v1/.../*.json`):
   read recursively, never written to (Task 4).
5. The same row placed twice (manifest and recorded commit both name it): placed once, the
   manifest winning (Task 2 consumes; sub-plan 5 Task 2 tests the project side).

---

### Task 1: The landed ref's commits

**Files:**
- Modify: `src/glitchygames/code_tree.py`
- Test: `tests/test_code_tree.py`

**Interfaces:**
- Produces: `landed_commits(*, repository: Path, landed_ref: str) -> dict[str, str]`: full commit
  hash -> committer date (ISO 8601 with offset, `%cI`), every commit reachable from `landed_ref`;
  raises `LandedHistoryError` (a `RuntimeError`) naming `git fetch` when the ref is missing
  (`landed_ref_exists` false) and `git fetch --unshallow` on a shallow clone.
  Decided 2026-12-13: missing ref refused (LandedHistoryError); the docs hook catches it.

- [ ] **Step 1: Write the failing tests** (the existing helpers in `tests/ledger_repositories.py`
  build repositories): `test_landed_commits_lists_every_commit_on_the_landed_ref_with_its_date`
  (three commits on main, one on a branch: the three, each date equal to `git show -s --format=%cI`);
  `test_landed_commits_refuses_a_missing_landed_ref_naming_it`;
  `test_landed_commits_refuses_a_shallow_clone`
  (`pytest.raises(LandedHistoryError, match='--unshallow')`).
- [ ] **Step 2: Run** `uv run pytest tests/test_code_tree.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement** with one `git log --format=%H %cI <ref>` through `run_git`.
- [ ] **Step 4: Run** the same. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 2: Placed rows and the shared placement rule

**Files:**
- Modify: `src/glitchygames/recording_metrics.py`
- Test: `tests/test_recording_metrics.py`

**Interfaces:**
- Produces:
  - `class PlacedRow(BaseModel)`: `row: LedgerRow`, `commit: str`, `committed_at: str` (frozen,
    `extra='forbid'`).
  - `relabelled_row(*, placed: PlacedRow) -> LedgerRow`: the row with its run relabelled as
    committed at the placed commit (today's `_landed_run` rule, which now takes `commit` and
    `committed_at` instead of a `LandedRowFile`; `landed_rows` calls it the same way).
  - `class PlacementCounts(BaseModel)`: `placed: int`, `dropped_off_main: int`,
    `dropped_uncommitted: int` (frozen, `extra='forbid'`).
  - `place_rows(*, rows: Iterable[LedgerRow], main_commits: Mapping[str, str]) ->
    tuple[list[PlacedRow], PlacementCounts]`: each row whose `commit` is a key of `main_commits`
    and whose `measured_uncommitted_changes` is false, placed at that commit with its date; every
    other row dropped and counted (a row with no commit counts as off main).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_row_measured_on_a_main_commit_is_placed_at_that_commit`: placed commit equals
    `row.commit`, `committed_at` equals `main_commits[row.commit]`.
  - `test_a_row_of_a_branch_commit_is_not_placed` and
    `test_a_row_with_uncommitted_changes_is_not_placed_even_on_main`: dropped, counted.
  - `test_a_relabelled_row_names_the_placed_commit_as_committed_code`: game revision commit and
    date replaced, `uncommitted_changes` false; an engine revision of the same commit relabelled
    too, another engine commit kept (today's `_landed_run` cases, now through `relabelled_row`).
  - `test_landed_rows_still_place_as_before` (the existing `landed_rows` tests pass unchanged).
- [ ] **Step 2: Run** `uv run pytest tests/test_recording_metrics.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: `performance-pages` builds from placed rows

**Files:**
- Modify: `src/glitchygames/replay/tools/performance_pages.py`
- Test: `tests/replay/tools/test_performance_pages.py`

**Interfaces:**
- Consumes: Task 2.
- Produces: `LedgerInputs` (frozen pydantic, `extra='forbid'`: `project_root`, `settings`,
  `pending_path`, `placed_rows: tuple[PlacedRow, ...] | None = None`),
  `merged_ledger(*, ledger: LedgerInputs, include_uncommitted_changes: bool)` and
  `build_performance_pages(*, ledger: LedgerInputs, directory: Path, published: bool)`. Decided
  2026-12-13 (the Ledger, while building): the ledger's inputs are one model rather than a sixth
  keyword, which ruff's too-many-arguments rule refused; no suppression. With placed rows,
  the merged ledger is `merge_ledgers([relabelled placed rows, pending rows])` (pending only when
  `include_uncommitted_changes`, i.e. a local build), and neither the row files nor the published
  ledger is read. `LedgerSources` gains `placed_rows: int` (0 on the git path); the module
  docstring describes both paths.

- [ ] **Step 1: Write the failing tests:**
  - `test_placed_rows_are_the_published_builds_only_rows`: a project with a row file and a
    published ledger, given one placed row: `sources.rows` is that row, relabelled;
    `repository_rows == 0`, `published_rows == 0`, `placed_rows == 1`.
  - `test_a_local_build_from_placed_rows_adds_the_pending_rows`: pending rows appear, labelled as
    today.
  - `test_without_placed_rows_the_build_is_unchanged`: the existing published and local tests pass
    with the default.
- [ ] **Step 2: Run** `uv run pytest tests/replay/tools/test_performance_pages.py -q --no-cov`.
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same and `uv run pytest tests/test_generate_performance_graphs.py -q
  --no-cov`. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 4: `--known-rows-directory` on `measure` and `unmeasured`

**Files:**
- Modify: `src/glitchygames/replay/tools/registry.py` (new `KNOWN_ROWS_DIRECTORY_OPTION`, on both
  tools), `src/glitchygames/replay/tools/measure.py` (`MeasureSettings.known_rows_directory:
  Path | None = None`; `known_rows(..., known_rows_directory: Path | None)`), and
  `src/glitchygames/recording_metrics.py` (`read_row_files_recursively(*, directory: Path) ->
  list[LedgerRow]`, `**/*.json`, unreadable files skipped as `parse_ledger` skips lines).
- Docs: `docs/architecture/gameplay_replay.md` (the option).
- Test: `tests/replay/tools/test_measure.py`, `tests/replay/tools/test_registry.py`.

**Interfaces:**
- Produces: `--known-rows-directory DIRECTORY` (kind `path`, metavar `DIRECTORY`; help: "with
  --measure or --unmeasured: rows there (read recursively, never written) count as measured").
  Sub-plans 3 and 6 pass the synced prefix of this machine's code tree.

- [ ] **Step 1: Write the failing tests:**
  - `test_a_recording_measured_in_the_known_rows_is_not_unmeasured`: a known directory holding,
    two folders deep, a row for (tree, recording, this machine): `unmeasured --code-tree T
    --known-rows-directory D` lists the other recordings only.
  - `test_measure_writes_nothing_into_the_known_rows_directory`: its file listing is unchanged
    after a measure (stand-in game).
  - `test_the_known_rows_option_is_on_both_tools` (registry).
- [ ] **Step 2: Run** `uv run pytest tests/replay/tools/test_measure.py
  tests/replay/tools/test_registry.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same, `ruff check`, `nox -s static-analysis`. Expected: PASS, clean.
- [ ] **Step 5: Commit.**

### Task 5: The engine tool for other projects (master plan, decided 11)

Sub-plan 5's cutover needs it; it merges with that cutover.

**Files:**
- Modify: `src/glitchygames/replay/tools/performance_pages.py`, `src/glitchygames/code_tree.py`,
  `src/glitchygames/recording_metrics.py`
- Test: `tests/replay/tools/test_performance_pages.py`, `tests/test_code_tree.py`,
  `tests/test_recording_metrics.py`

**Interfaces:**
- `merged_ledger` without placed rows reads the `ledger-directory` row files and places them with
  `place_rows(main_commits=landed_commits(...))` instead of `landed_row_files`/`landed_rows`;
  `landed_row_files`, `LandedRowFile`, `landed_rows` and `_LANDED_COMMIT_CODE_TREES` are removed
  (grep every user first, `tests/test_suite_collection.py` included).
- With row files, a missing `landed-ref` or a shallow clone is refused: `landed_commits` raises
  `LandedHistoryError`, which `performance_pages_in` reports as UNUSABLE_INPUT and
  `scripts/mkdocs_hooks.py` catches as a `PluginError` (not `RuntimeError`: a `run_git` failure
  still shows a traceback). Decided 2026-12-13: missing ref refused (LandedHistoryError); the
  docs hook catches it.

- [ ] **Step 1: Write the failing test** `test_the_tool_places_row_files_by_their_recorded_commit`
  (a row file of a main commit shown at it; a branch commit's row file left out of a published
  build). The tests of the removed functions go only with the owner's yes (list them, and which
  new test covers each behavior that remains, before deleting any).
- [ ] **Step 2: Run** the three test files. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the three test files, `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit.** This task merges with sub-plan 5's cutover (Task 6), not before: until
  then the historical rows depend on the git path.
