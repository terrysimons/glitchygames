# Performance data in S3, sub-plan 4: the migration: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

Status: built 2026-12-27 on `feature/performance-data-in-s3-4-migration` (Tasks 1 to 4, tested
against the fake bucket and rehearsed read-only on this repository's real history); Task 5, the
owner's run, is waiting. Not pushed.

**Goal:** A re-runnable script, kept as a record, that copies every existing row (committed,
uncommitted in named checkouts, only on gh-pages) and `.benchmarks/` into the bucket, writes the
placements manifest from today's placement logic, and refuses to finish until every object is
verified.

**Architecture:** `scripts/migrate_performance_rows.py` gathers rows from four sources into one
de-duplicated set (by `LedgerRow.key`), takes each row's place from the page build's own call
(`performance_pages.merged_ledger`, which applies `code_tree.landed_row_files` and
`recording_metrics.landed_rows` to row files and the published ledger's own commit to rows only on
gh-pages), uploads through `performance_store`, writes
`history/v1/placements.jsonl` once, then verifies counts per prefix and each object's SHA-256.
The owner runs it; Claude runs it only against the fake.

**Tech Stack:** Python 3.15, the store (sub-plan 3), git, pytest.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` ("Moving the data (one time)",
"Which rows are shown, and where": historical rows; "Tests": the migration's verification).
Master plan: `plans/2026-12-12-performance-data-in-s3.md`. Needs sub-plan 1 deployed and
sub-plan 3 merged.

## Global Constraints

- `performance_store.target()` and the account check first (`check_account`, PROFILE
  credentials; the two settings from `.envrc.local`); nothing written before it passes, and no
  report line names the account or the bucket.
- Checkout: after its fetch and before gathering, the run (and `--dry-run`) refuses unless HEAD
  equals `origin/main` exactly and no tracked file of the ledger directory differs from HEAD,
  naming both commits: the placements follow HEAD's history and the manifest is permanent.
  (`noxfile.py`'s `docs-deploy` check, "HEAD is an ancestor of origin/main", is a nox session
  helper a script cannot import, and is weaker, so this is its own check.)
- Sources: every file in `quality/replay-ledger/` (8,527 at 2026-12-12); untracked row files in
  that directory of this checkout and of each `--worktree PATH` the owner names; the rows of
  `origin/gh-pages:quality/metrics/replay-ledger.jsonl` (1,160 at 2026-12-12) whose `key` none of
  those has; `.benchmarks/` (24 files) under `archive/benchmarks-2026/<path below .benchmarks/>`.
- Manifest: `history/v1/placements.jsonl`, one JSON object per line, keys sorted:
  `{"commit": "<40 hex>", "key": "<object key>"}`; one line per placed row, sorted by key; written
  once with `If-None-Match: *` (a rerun finds it and requires it byte-equal to what it would
  write, else refuses naming the first differing line). Rows the page built today does not show
  at a commit are not in it.
- A row's placement is where the page built today shows it, taken from that page's own call
  (`performance_pages.merged_ledger`, `include_uncommitted_changes=False`: one code path, not a
  copy of its rules; reviewer's root fix, 2026-12-28). `--dry-run` first: account check, fetch and
  gather, counts and commits printed, nothing written. A skipped row file, an unkeyable row or a
  conflict stops the real run before anything is written (the manifest is permanent). In
  detail, it is where the page built today shows it (the owner, 2026-12-28; see "Decided
  2026-12-28"): a row file's rows by `landed_row_files` and `landed_rows` (the landing commit when
  its tree matches); a row of a file that did not land but is published, and a row only on
  gh-pages, by its published `commit` (on main or not: the published ledger already holds landed
  commits, Task 1 proves it); a row with no code tree (history) by its recorded commit, on main or
  not. A row with uncommitted changes is not shown today, so it is not placed; a row with no
  commit is placed as `no-commit` (6 on the real history; drawn on no graph, as today). The
  stricter rule (a recorded commit on main,
  clean) applies only to rows measured from now on.
- Verification: for each prefix (`replay-rows/v1/<platform>/<machine-slug>/`, `archive/`,
  `history/`) the object count equals the source count (so the migration runs before any Pi
  uploads a row; the message names the extra and missing keys); each object's SHA-256 equals its
  source bytes'; any mismatch exits non-zero naming it, and the script prints "not verified".
- The script never deletes anything, local or remote. Deleting the row files is sub-plan 5's
  cutover commit, after the owner reports a verified run.

## Decided 2026-12-28 (the owner, question prompt)

1. **Placement matches today's page.** Every row is placed where the published page shows it now,
   at the commit it shows: the 34 rows of a file that did not land but are published, the 23 only
   on gh-pages (7 off main) and the clean history rows (6 off main). The dirty history row is
   hidden today and stays unplaced. The "on main and clean" rule is for new rows only. The 6 rows
   with no commit (decided later the same day: keep them visible) get a manifest line saying
   `no-commit` where the commit goes: today's page keeps them in its ledger file and draws them
   on no graph (`performance_series` leaves a row with no commit out of every series), and that is
   exactly what the line records. One validated line format (`PlacementLine`: a key and a
   40-digit commit or `no-commit`; `parse_manifest` reads it); the manifest equals today's page
   for 1,160 of 1,160 rows.
2. **Verification keeps equal counts per prefix**; run the migration before any Pi uploads, and an
   unequal count names the extra or missing keys. Said in the script's help and in
   `docs/quality/performance.md`.
3. **`tests/test_migrate_performance_rows.py` is registered** in `SCRIPT_TEST_FILES`.

## Review Focus

1. The same row in two places with different bytes (a row file and its relabelled gh-pages copy):
   they share a `key`, so the row file wins and the gh-pages copy is skipped, never uploaded as a
   conflict (Task 2).
2. A rerun after a stop part way: everything uploaded is a no-op, the rest uploads, the manifest
   is written only after every row is up (Task 3).
3. A worktree path that is not a checkout of this repository, or has no ledger directory: refused
   by name before anything is uploaded (Task 2).
4. A row file that is not readable JSON (a truncated write,
   bugs/2026-11-20-ledger-row-writes-are-not-atomic.md): listed as skipped with its path; the
   verification counts it as not expected; the run still finishes (Task 2).
5. Run from a shallow or stale clone: `landed_row_files` refuses a shallow one; a stale
   `origin/main` or `origin/gh-pages` would miss placements, so the script fetches both first and
   names their commits in its report (Task 3).

---

### Task 1: Spike: the published ledger records placement

**Files:**
- Create: `tests/test_migrate_performance_rows.py` (this task's check is its first test)

- [x] **Step 1: Write the test** `test_every_published_row_with_a_row_file_names_its_landing_commit`:
  in a repository built with `tests/ledger_repositories.py` (a row file landed by a squash commit,
  published by today's build), the published row's `commit` equals `landed_row_files`' commit for
  its file. Then run the same comparison once over the real repository by hand (`uv run python -c`
  or a scratch script outside the tree) and record the counts (rows compared, equal, different) in
  the master plan's assumption table.
- [x] **Step 2: Run** `uv run pytest tests/test_migrate_performance_rows.py -q --no-cov`.
  Expected: PASS (it pins today's behavior).
- [x] **Step 3:** If any real row differs, stop and report to the owner: the gh-pages-only rows'
  placement then needs a decision (the design says "says so if not").
- [x] **Step 4: Commit.**

### Task 2: Gathering and placing the rows

**Files:**
- Create: `scripts/migrate_performance_rows.py`
- Test: `tests/test_migrate_performance_rows.py`

**Interfaces:**
- Produces:
  - `class MigrationRow(BaseModel)`: `row: LedgerRow`, `body: bytes`, `source: str` (a path or
    `gh-pages`), `main_commit: str | None`.
  - `gather_rows(*, repository: Path, worktrees: Sequence[Path], settings: ProjectSettings) ->
    GatheredRows` (`rows: tuple[MigrationRow, ...]`, `skipped: tuple[str, ...]`), one per
    `LedgerRow.key`, sources in the Global Constraints' order (first wins).
  - `placements(*, rows: Sequence[MigrationRow]) -> list[tuple[str, str]]` (object key, commit),
    sorted by key, for rows with a `main_commit`.
  - `manifest_text(*, placements: Sequence[tuple[str, str]]) -> str`.

- [x] **Step 1: Write the failing tests:**
  - `test_a_row_in_a_row_file_and_on_gh_pages_is_gathered_once_from_the_file`.
  - `test_a_row_only_on_gh_pages_is_gathered_with_its_published_commit`.
  - `test_uncommitted_row_files_of_named_worktrees_are_gathered`.
  - `test_a_path_that_is_not_a_checkout_is_refused_by_name`.
  - `test_an_unreadable_row_file_is_skipped_and_named`.
  - `test_the_manifest_places_each_row_where_todays_build_does`: for a repository with a landed
    row, an unlanded branch row and a history row, the manifest's commits equal the commits
    `merged_ledger(ledger=LedgerInputs(...), include_uncommitted_changes=False)` shows, and the
    unlanded row is absent.
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run.** Expected: PASS.
- [x] **Step 5: Commit.**

### Task 3: Upload, manifest and archive

**Files:**
- Modify: `scripts/migrate_performance_rows.py`
- Test: `tests/test_migrate_performance_rows.py`

**Interfaces:**
- Consumes: Task 2; `performance_store.row_key`, `RowBucket`, `check_account`.
- Produces: `migrate(*, repository: Path, worktrees: Sequence[Path], bucket: RowBucket,
  benchmarks_directory: Path) -> MigrationReport` (counts per prefix, skipped, conflicts,
  `origin_main` and `origin_gh_pages` commits); `main(arguments: list[str] | None = None) -> int`
  with `--worktree PATH` (repeatable). Order: account check, `git fetch origin main gh-pages`,
  rows, archive, manifest last.

- [x] **Step 1: Write the failing tests** (fake bucket):
  `test_a_rerun_uploads_only_what_is_missing`; `test_the_manifest_is_written_after_every_row`
  (a fake failing on the 3rd row put: no manifest key); `test_a_different_existing_manifest_is_refused`;
  `test_benchmarks_are_archived_under_their_paths`; `test_the_account_is_checked_before_anything`.
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run.** Expected: PASS.
- [x] **Step 5: Commit.**

### Task 4: Verification

**Files:**
- Modify: `scripts/migrate_performance_rows.py`
- Test: `tests/test_migrate_performance_rows.py`

**Interfaces:**
- Produces: `verify(*, sources: Mapping[str, bytes], bucket: RowBucket) -> list[str]` (problems,
  empty when verified); `main` runs it last and exits non-zero with "not verified" on any problem.

- [x] **Step 1: Write the failing tests:** `test_a_missing_object_fails_verification` (planted:
  delete one key from the fake); `test_a_checksum_mismatch_fails_verification` (planted: change
  one stored body); `test_a_complete_migration_verifies` (exit 0, report counts equal sources).
- [x] **Step 2: Run.** Expected: FAIL.
- [x] **Step 3: Implement.**
- [x] **Step 4: Run** the file, `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [x] **Step 5: Commit.** Open the pull request.

### Task 5: The owner's run

- [ ] **Step 1 (owner):** in the primary checkout, logged in
  (`aws login --region us-east-1 --profile glitchygames`):
  `env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION direnv exec . uv run
  python -m scripts.migrate_performance_rows --worktree <each worktree the owner names>`
  (`direnv exec .` loads `.envrc.local`).
  Expected: exit 0, "verified", counts per prefix, the two fetched commits.
- [ ] **Step 2:** Record the report (counts, commits, date) in sub-plan 5's Task 6 and in
  `.ledger/ledger.md`. Sub-plan 5's cutover may start.
