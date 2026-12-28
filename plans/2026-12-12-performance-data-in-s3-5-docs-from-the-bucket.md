# Performance data in S3, sub-plan 5: the docs build reads the bucket: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Performance pages are built from a synced copy of the bucket, placed by the manifest
or by each row's recorded commit; a deploy stops only on lost data; pull requests build a
placeholder with no AWS; then the cutover removes the row files from the tip for good.

**Architecture:** `scripts/generate_performance_graphs.py` gains an explicit row source
(`RowSource.GIT_HISTORY`, today's path; `RowSource.BUCKET`) chosen by one constant. The bucket
path reads `.cache/performance-rows/` (synced by the nox sessions, never by the mkdocs hook),
turns it into `PlacedRow`s (manifest first, then sub-plan 2's `place_rows`), and hands them to
`build_performance_pages(ledger=LedgerInputs(..., placed_rows=...), ...)` (sub-plan 2, Task 3).
`docs-deploy` syncs with the read role and runs the
data-loss check before `mkdocs gh-deploy`. Tasks 1 to 5 merge with `GIT_HISTORY` still chosen;
Task 6 flips it, deletes the rows and adds the guard, in its own pull request.

**Tech Stack:** Python 3.15, mkdocs hooks, nox, CircleCI, the store (sub-plan 3), pytest.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` ("Reading: the docs build pulls",
"Which rows are shown, and where", "Publishing never fails because a measurement did": the
"behind main" note, "Moving the data" steps 3-4, decision 7, "Tests": shown rows, placements kept,
data-loss check, placeholder, guard). Master plan: `plans/2026-12-12-performance-data-in-s3.md`.
Needs sub-plans 2 and 3; Task 6 needs sub-plan 4's verified run.

## Global Constraints

- The mirror: `.cache/performance-rows/` holding `replay-rows/v1/...` and
  `history/v1/placements.jsonl` as their keys name them.
- Only `nox -s docs-deploy` and `nox -s docs-serve` sync, and both pass `--include-placements`
  (`sync_down(..., include_placements=True)`): only the docs build's sync, under the read role,
  fetches `history/v1/placements.jsonl`; a measuring sync never does, because the write role
  cannot read `history/*` (decided 2026-12-13, sub-plan 3's final review). The mkdocs hook never
  calls AWS; a pull request's builds (`nox -s lint`'s strict build, `markdown-checks`) never
  sync.
- Data-loss check (decision 7), comparing by `LedgerRow.key`, never bytes: stop when the synced
  rows are fewer than the published ledger's rows, or when a (machine, recording) the published
  ledger holds has no synced row. `--allow-fewer-rows` (a hand-run deploy only) passes it.
- Each built page states: row count and newest row's `measured_at`; never the bucket's name or
  the account (master plan, decision 11; design anti-goals).
- The docs build and deploy read the bucket through `performance_store.target()` only:
  `GLITCHYGAMES_AWS_ACCOUNT_ID` and `GLITCHYGAMES_PERFORMANCE_BUCKET` from the
  `glitchygames-performance` context in `deploy-docs`, from `.envrc.local` locally.
- Before `mkdocs gh-deploy` pushes, the built site and every tracked file are searched for the
  account number (from the environment, never printed); a hit stops the deploy naming the file.
- "Behind main": per machine, the newest main commit it has rows for; "no measurement for
  `<short commit>` yet" when it has no rows for main's tip code tree (master plan, decided 4).
- `deploy-docs` signs in with `PERFORMANCE_READ_ROLE_ARN` by OIDC (as `deploy-site`:
  `AWS_ROLE_ARN`, `AWS_WEB_IDENTITY_TOKEN_FILE` from `$CIRCLE_OIDC_TOKEN_V2`), only when the source
  is `BUCKET`.
- The guard: `tests/test_no_performance_rows_in_repository.py` fails on any tracked file under
  `quality/replay-ledger/` or `.benchmarks/`, or any tracked `*.json` whose content parses as a
  `LedgerRow`.
- A failed measurement never fails a publish: missing machines are a note, never an error.

## Review Focus

1. A deploy whose sync half failed (network drop): the mirror is short, so the data-loss check
   stops it before anything is pushed, naming the missing (machine, recording) pairs (Task 2).
2. `docs-serve` offline or logged out: it says "using the copy synced at <time>" or "no synced
   copy: placeholder", and still serves (Task 4).
3. A deploy with the read role ARN unset after the cutover: it stops naming
   `PERFORMANCE_READ_ROLE_ARN` and where to set it, as `deploy-site` does for its variable
   (Task 5).
4. A manifest line naming a key the mirror lacks: counted and logged, never shown, never a crash
   (Task 2).
5. A Mac row measured on main's tip with no edits (by hand): shown at that commit beside the Pis'
   (Task 2).

---

### Task 1: Rows from the mirror, placed

**Files:**
- Modify: `scripts/generate_performance_graphs.py`
- Test: `tests/test_generate_performance_graphs.py`

**Interfaces:**
- Consumes: sub-plan 2 (`PlacedRow`, `place_rows`, `landed_commits`), sub-plan 3
  (`performance_store.parse_row_key`, `ROWS_PREFIX`).
- Produces:
  - `class RowSource(StrEnum)`: `GIT_HISTORY = 'git-history'`, `BUCKET = 'bucket'`;
    `ROW_SOURCE: Final = RowSource.GIT_HISTORY` (Task 6 flips it); `MIRROR_DIRECTORY =
    PROJECT_ROOT / '.cache' / 'performance-rows'`.
  - `read_manifest(*, mirror: Path) -> dict[str, str]` (key -> commit; empty when absent).
  - `bucket_placed_rows(*, mirror: Path, main_commits: Mapping[str, str]) -> BucketPlacement`
    (`rows: tuple[PlacedRow, ...]`, `manifest_placed: int`, `commit_placed: int`,
    `manifest_missing: int`, `counts: PlacementCounts`): every mirrored row file read with its key;
    a key the manifest names is placed at the manifest's commit (dated from `main_commits`); a line
    at `NO_COMMIT`, or at a commit not on main, shows the row as recorded (`PlacedRow` with
    `commit=None`: `relabelled_row` leaves it alone, `performance_series` draws it only if it
    recorded a commit), because the owner's rule is "match today's page" and today's page shows
    those rows (decided at Task 3, 2026-12-28: the first design dropped off-main manifest rows,
    and Task 3's test showed the pages then differed); every other row through `place_rows`.
    The manifest's one reader and format are `scripts/placement_manifest.py` (pydantic only, so
    the docs build, which loads this script by path, needs no boto3), shared with the migration.

- [ ] **Step 1: Write the failing tests** (mirrors built in `tmp_path` with
  `performance_store.row_key`):
  - `test_a_main_commits_row_is_shown_at_that_commit`.
  - `test_a_branch_commits_row_is_not_shown` and
    `test_a_row_with_uncommitted_changes_is_not_shown`.
  - `test_a_historical_row_is_shown_at_its_manifest_commit_whatever_it_recorded`.
  - `test_a_manifest_key_the_mirror_lacks_is_counted_not_shown`.
- [ ] **Step 2: Run** `uv run pytest tests/test_generate_performance_graphs.py -q --no-cov`.
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 2: The data-loss check

**Files:**
- Modify: `scripts/performance_store.py` (`check-published` subcommand)
- Test: `tests/test_performance_store.py`

**Interfaces:**
- Produces: `rows_lost(*, mirror: Path, published_text: str, recording_renames: Mapping[str,
  str]) -> list[str]` (one problem naming how many published rows the synced copy lacks and the
  first five: `published_keys - synced_keys` by `LedgerRow.held_key`, so a renamed recording is no
  loss; changed 2026-12-28 after review: the first design compared a count and (machine,
  recording) pairs, and a newer synced row hid a lost older one, such as a Pi uploading during a
  deploy); a published ledger that is missing or empty here (gh-pages not fetched) is a refusal,
  not an empty set that passes; subcommand `check-published [--mirror PATH]
  [--allow-fewer-rows]`, which reads `published-ledger` through
  `recording_metrics.published_ledger_text` and exits non-zero on any problem unless allowed (it
  then prints them as a warning).

- [ ] **Step 1: Write the failing tests:** `test_a_missing_machine_and_recording_stops_the_deploy`
  (planted: published ledger holds a Pi 4 row for a recording the mirror lacks);
  `test_a_lower_count_stops_the_deploy`; `test_allow_fewer_rows_passes_it_and_says_why`;
  `test_a_relabelled_published_row_counts_as_its_synced_row` (same key, different bytes: no
  problem).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: The migration keeps today's placements

**Files:**
- Test: `tests/test_generate_performance_graphs.py`

**Interfaces:**
- Consumes: sub-plan 4's `gather_rows`, `placements`, `manifest_text`, `parse_manifest`; Task 1.
- The manifest has one line format (`PlacementLine`): an object key and a 40-digit commit, or
  `NO_COMMIT` (`no-commit`) for a row that names no commit (6 on the real history; owner,
  2026-12-28). Today's page keeps such a row in the ledger file it writes and draws it on no graph
  (`recording_metrics.performance_series` leaves out a row with no commit). The page from the
  bucket must do the same, not drop the row and not invent a commit or a date for it.

- [ ] **Step 1: Write the test**
  `test_the_page_from_the_bucket_places_every_row_where_the_page_from_git_does`: a repository
  (`tests/ledger_repositories.py`) with landed, unlanded, history and gh-pages-only rows; run the
  migration's gathering into a mirror (keys plus manifest), then compare
  `build_performance_pages` published from `GIT_HISTORY` and from `BUCKET`: the same row count and,
  per `LedgerRow.key`, the same commit and `committed_at`. The set includes a commitless history
  row: its manifest line is `no-commit`, it is in the ledger file both pages write, and neither
  page draws it (compare the written ledger files byte for byte as well as the series).
- [ ] **Step 2: Run.** Expected: PASS once Tasks 1 and sub-plan 4 exist (a failure here is a real
  placement difference: stop and report it).
- [ ] **Step 3: Commit.**

### Task 4: The hook: placeholder, notes, and `docs-serve`

**Files:**
- Modify: `scripts/generate_performance_graphs.py` (source dispatch; placeholder; notes),
  `scripts/mkdocs_hooks.py` (docstring; the explorer check accepts the placeholder),
  `noxfile.py` (`docs-serve`: try `performance_store sync --include-placements`, never fail on
  it)
- Test: `tests/test_generate_performance_graphs.py`, `tests/test_mkdocs_hooks_browser_games.py`
  (the explorer check's tests, with `tests/explorer_site.py`), `tests/test_ci_config.py`

**Interfaces:**
- Produces:
  - `generate_performance_page(..., row_source: RowSource = ROW_SOURCE, mirror: Path =
    MIRROR_DIRECTORY)`: `BUCKET` with a mirror builds from `bucket_placed_rows`; `BUCKET` without
    one writes the placeholder (the explorer element and an explorer data file saying nothing was
    synced, like `generate_complexity_graphs.write_placeholder_unless_current`); `GIT_HISTORY` is
    today's path.
  - `class MachineCoverage(BaseModel)`: `machine: str`, `newest_commit: str | None`,
    `has_tip_code_tree: bool`; `machine_coverage(*, rows: Sequence[PlacedRow], tip_commit: str,
    tip_code_tree: str) -> list[MachineCoverage]`.
  - `performance_snippet` gains the "built from" line and one "behind main" line per machine
    that lacks the tip's tree.
  - The requirements explorer is unchanged (it reads committed `docs/data/requirements.json`;
    master plan, decided 8).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_no_commit_line_keeps_the_row_in_the_ledger_file_and_off_every_graph` (Task 3's
    commitless row built from the bucket: present in the ledger file, in no series).
  - `test_the_pull_request_placeholder_passes_the_explorer_check` (BUCKET, no mirror:
    `missing_explorer_files` is empty for the built page).
  - `test_the_page_says_what_it_was_built_from` (count and newest row; with the target's bucket
    and account set to stand-in values, neither appears anywhere in the built page or explorer
    data).
  - `test_a_machine_without_the_tips_rows_is_named_behind_main` and
    `test_a_machine_with_the_tips_code_tree_is_not_behind_after_a_docs_only_merge`.
  - `test_docs_serve_goes_on_when_the_sync_fails` (nox session; sync returns non-zero: the serve
    still runs and the log names the mirror's age or the placeholder).
  - `test_git_history_is_still_the_default_source` (until Task 6).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the three files. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 5: `docs-deploy` and `deploy-docs` sync and check

**Files:**
- Modify: `noxfile.py` (`docs-deploy`: when `ROW_SOURCE` is `BUCKET`, `performance_store sync
  --include-placements --credentials <web-identity on CI, profile locally>` then `check-published` before `mkdocs
  gh-deploy`; `--allow-fewer-rows` passed through; the local measurement and the publishing of
  pending rows removed: `--no-measure` and `clear-published` go, design decision 10; then
  `performance_store check-no-account --site site/` before the push),
  `scripts/performance_store.py` (`check-no-account [--site PATH]`: `git grep -l -F` of the
  account over tracked files and a search of the built site; prints only file names),
  `.circleci/continue_config.yml` (Tasks 1-5 change only a comment there; the
  `glitchygames-performance` context and the `.cache/performance-rows` `restore_cache` /
  `save_cache` move to Task 6, owner 2026-12-28: the context does not exist yet; the session
  signs in itself from `PERFORMANCE_READ_ROLE_ARN` and refuses when unset, only if the source is
  `BUCKET`; no step echoes the account, the bucket or the ARN), `docs/quality/performance.md` (a section
  marked "after the cutover (Task 6)"). `CLAUDE.md`'s docs-deploy line is left to Task 6: the file
  is at its 360-line limit (`tests/test_claude_md.py`), so the change must trade lines there
- Test: `tests/test_performance_store.py` (`check-no-account`)
- Test: `tests/test_ci_config.py`

- [ ] **Step 1: Write the failing tests:** `test_docs_deploy_syncs_and_checks_before_publishing`
  (call order: sync, check-published, gh-deploy); `test_docs_deploy_stops_when_rows_were_lost`
  (check exits non-zero: no gh-deploy); `test_docs_deploy_passes_allow_fewer_rows_through`;
  `test_the_docs_deploy_job_signs_in_with_the_read_role` (YAML: the variable, the token file, no
  ARN literal); `test_the_docs_deploy_job_caches_the_synced_rows`;
  `test_docs_deploy_measures_and_clears_nothing` (replacing the measuring tests of today's
  `docs-deploy`, which go only with the owner's yes); `test_check_no_account_finds_the_number_in_a_built_page`
  and `test_check_no_account_names_files_but_never_the_number` (a stand-in account planted in a
  `tmp_path` site and a temporary repository's tracked file);
  `test_the_docs_deploy_job_uses_the_performance_context`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ci_config.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the file, `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit.** Open the pull request (Tasks 1-5).

### Task 6: The cutover (its own pull request, after sub-plan 4's verified run)

**Files:**
- Modify: `scripts/generate_performance_graphs.py` (`ROW_SOURCE = RowSource.BUCKET`; the
  `GIT_HISTORY` branch removed: master plan, decided 13; any test deleted with it needs the
  owner's yes at this task, listed with the behavior that replaces it), `pyproject.toml`
  (`ledger-directory` stays for the engine tool's row files; `published-ledger` stays as the
  data-loss reference: master plan, decided 10-11), sub-plan 2 Task 5's engine change, `scripts/import_published_ledger.py`
  (retired: grep its users), `.pre-commit-config.yaml` comment
- Delete: `quality/replay-ledger/` (8,527 files), `.benchmarks/` (24 files)
- Create: `tests/test_no_performance_rows_in_repository.py`
- `.circleci/continue_config.yml` (owner 2026-12-28, moved here from Task 5): once the owner has
  created the CircleCI context `glitchygames-performance` (account and bucket variables), add
  `context: glitchygames-performance` to the `deploy-docs` workflow entry, and a `restore_cache`
  (key prefix `performance-rows-v1-`) before the deploy step and a `save_cache` (key
  `performance-rows-v1-{{ epoch }}`, path `.cache/performance-rows`) after it. The cache stays
  out until then: `save_cache` fails on a path nothing created. Replace
  `test_the_docs_deploy_job_has_no_performance_context_or_cache_yet` with tests that hold the
  context, the cache order (restore, deploy, save) and no echo of the target.
- Docs: `docs/quality/performance.md`, `docs/architecture/gameplay_replay.md`,
  `docs/architecture/playback/recording-file.md`, `docs/requirements.md`, `plans/future-work.md`
  (the S3 to-do done), `plans/2026-11-04-raspberry-pi-ci-runner.md`, every `.md` naming
  `quality/replay-ledger/` outside finished plans and bugs (grep), CLAUDE.md.

- [ ] **Step 1: Write the guard test** with its three checks; prove it fails on the current tree
  (8,527 tracked rows) and on a planted tracked `x.json` holding a row.
- [ ] **Step 2: Record** sub-plan 4's verified report (counts, commits) in the commit message.
- [ ] **Step 3: Delete** with `git rm -r --quiet quality/replay-ledger .benchmarks` (paths as an
  array in any script; `|| exit 1`); flip the source; apply the engine task.
- [ ] **Step 4: Run** the guard, `tests/test_generate_performance_graphs.py`,
  `tests/test_ci_config.py`, sub-plan 2 Task 5's tests, `nox -s lint`'s strict docs build (expect
  the placeholder), and with the owner logged in `nox -s docs-deploy -- --build-only` (expect the
  same row count as the last published ledger). Compare `git show --stat HEAD` with the intended
  paths. Expected: PASS.
- [ ] **Step 5: Commit** (`SKIP=replay-metrics`), open the pull request, and after merge watch the
  first `deploy-docs`: the check passes and the page's row count equals the published ledger's.
