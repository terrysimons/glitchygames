# Performance data in S3, sub-plan 6: measuring main on the Pis: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After every merge to main, each Raspberry Pi runner measures main's commit (skipping in
seconds when its code tree is already measured), uploads with short-lived OIDC credentials, and
triggers a docs rebuild; a failed or missing measurement fails only itself.

**Architecture:** One script, `scripts/measure_main.py`, does a job's work (sync the prefix,
`unmeasured`, `measure`, upload, trigger) so the CircleCI job is a thin wrapper and the logic is
tested in pytest. A `measure-<pi>` job per runner, on the existing resource classes, in the
main workflow with no job requiring it. A `publish-docs-only` pipeline parameter, declared in the
setup config and passed through to the continuation, runs only `deploy-docs`. The playbook pins
one job per runner and the shared measuring lock. `measure-backfill` reuses the Mac-driven path.

**Tech Stack:** CircleCI 2.1 (setup workflow, machine runner 3, OIDC), Python 3.15, Ansible,
the store (sub-plan 3), pytest.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` ("Measuring main on the Pis",
"Publishing never fails because a measurement did", decisions 3-4, "Tests": the measure job's
skip, publishing). Master plan: `plans/2026-12-12-performance-data-in-s3.md`. Needs sub-plans 1
and 3; lands after sub-plan 5's cutover.

## Global Constraints

- Resource classes: `terrysimons/raspberry-pi-4-4gb-ubuntu`, `-5-16gb-ubuntu`, `-5-8gb-ubuntu`,
  `-5-16gb-raspberry-pi-os`; `-5-8gb-raspberry-pi-os` added once it exists (design open
  question 3). The Pis' test jobs stay off.
- Measure jobs run on main only (`filters: branches: only: main`) and never in a
  `publish-docs-only` pipeline; `deploy-docs` never requires them.
- Upload with `PERFORMANCE_WRITE_ROLE_ARN` (OIDC; `CredentialSource.WEB_IDENTITY`); no credential
  file is written outside the job's temporary directory and none stays on the Pi.
- The rebuild: `POST https://circleci.com/api/v2/project/gh/terrysimons/glitchygames/pipeline`
  with `{"branch": "main", "parameters": {"publish-docs-only": true}}` (or the endpoint Task 1
  confirms), token from a restricted context (`glitchygames-performance-rebuild`, variable
  `CIRCLECI_REBUILD_TOKEN`), triggered when the job uploaded at least one row (master plan, decided 5).
- A rebuild publishes only when the bucket holds rows the published ledger lacks (master
  plan, decided 6); the deploy's "main already published" halt lets a `publish-docs-only` pipeline
  through.
- Time limits: `no_output_timeout: 30m` on the install step (cold uv cache, as the Pi test job);
  the measure step and the job limit are set from Task 1's measurements with a 2x margin, no
  lower than 30 minutes (rows show a 19-recording set at 5.8 min median, 12.0 max, on the Pi 4).
- The CI job stops the local AI models first when the Pi has them (as
  `measure_on_raspberry_pi.measure_script` does) and holds the shared measuring lock (master
  plan, decided 12).
- The measure jobs read the account and bucket through `performance_store.target()` from the
  `glitchygames-performance` context; no step echoes them or an ARN.
- Secrets: never echoed; briefs and logs filter `grep -vE '(TOKEN|KEY|SECRET|PASSWORD|PASS)='`.

## Review Focus

1. A Pi offline for a day: its queued measure jobs never block a publish; when it returns, the
   queued jobs for older commits measure those commits (or expire, Task 1's finding), and the page
   names what it missed (Task 3, Task 4).
2. Two merges a minute apart: two pipelines' measure jobs for one Pi run one after the other (one
   job per runner), each on its own commit; rebuilds collapse to the ones with new rows (Task 4).
3. A recording that always fails on one Pi: the job uploads the rest, triggers the rebuild, and
   fails naming the recording; the next merge retries only it (Task 3).
4. The owner running `measure-on-raspberry-pi` while a CI job measures on the same Pi: one waits
   for the other's lock (Task 5).
5. A `publish-docs-only` pipeline: no test, measure or site job runs; only `deploy-docs` (Task 2).

---

### Task 1: Spike: CircleCI and the Pis, as the design assumes

**Files:** findings into this plan's Global Constraints and the master's assumption table.

- [ ] **Step 1 (Claude, documentation):** with CircleCI's documentation, establish and cite:
  (a) triggering a pipeline with parameters through the API on a project using a setup workflow
  (dynamic config): where the parameter must be declared (`.circleci/config.yml` and
  `continue_config.yml`) and how `continuation/continue` passes it on; (b) whether an
  API-triggered pipeline's OIDC token carries `vcs-ref` `refs/heads/main` (the roles' trust needs
  it); (c) serial groups: are waiting jobs run in order, and can a job see a newer one queued;
  (d) machine runner 3: one job at a time per runner by default, and how long a job waits for an
  offline runner before it fails; (e) the job time limit on self-hosted runners.
- [ ] **Step 2 (owner):** a trial on a scratch branch the owner chooses (no merge): trigger one
  pipeline with a dummy declared parameter through the API with a personal token; report whether
  it ran and what `pipeline.parameters` held. Claude prepares the exact `curl` (token read from
  the environment, never printed).
- [ ] **Step 3 (owner):** time one whole measurement on each Pi from a clean runner workspace
  (checkout, `install-deps-posix`, `font-cache-fill`, `glitchygames measure` of every recording):
  `nox -s measure-on-raspberry-pi` with `time`, or a one-off job. Record each Pi's minutes.
- [ ] **Step 4:** Update Global Constraints (endpoint, limits, queued-job behavior). If (a) or (b)
  fails, stop and put the rebuild design back to the owner before Task 4.
- [ ] **Step 5: Commit** (plan files only).

### Task 2: The `publish-docs-only` parameter

**Files:**
- Modify: `.circleci/config.yml` (declare `publish-docs-only`, boolean, default false; pass it to
  the continuation), `scripts/ci_change_scope.py` (writes it into the parameters file unchanged),
  `.circleci/continue_config.yml` (declare it; every workflow job but `deploy-docs` gets
  `filters: pipeline.parameters.publish-docs-only == false`; `deploy-docs`'s halt step skips the
  "already published" stop when the parameter is true, and instead stops when
  `performance_store check-new` finds nothing new)
- Modify: `scripts/performance_store.py` (`check-new` subcommand: exit 0 when the mirror holds a
  row key the published ledger lacks, 1 otherwise)
- Test: `tests/test_ci_config.py`, `tests/test_ci_change_scope.py`,
  `tests/test_performance_store.py`

- [ ] **Step 1: Write the failing tests:** `test_a_publish_docs_only_pipeline_runs_only_the_docs_deploy`
  (every job's filter evaluated with the parameter true leaves only `deploy-docs`);
  `test_the_setup_config_passes_publish_docs_only_on`; `test_a_rebuild_of_published_main_is_not_halted`;
  `test_a_rebuild_with_nothing_new_stops_itself` (`check-new` exit 1 halts);
  `test_check_new_finds_a_row_the_published_ledger_lacks`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 3: `scripts/measure_main.py`

**Files:**
- Create: `scripts/measure_main.py`
- Test: `tests/test_measure_main.py`

**Interfaces:**
- Consumes: `performance_store` (`this_machine_prefix`, `prefix_directory`, `sync_down`,
  `upload_rows`, `upload_and_report`, `open_bucket`), sub-plan 2's `--known-rows-directory`,
  `code_tree.commit_code_tree`.
  - The known directory is `prefix_directory(mirror=..., prefix=this_machine_prefix(...))`, the
    same helper `measure_staged` uses (no second copy of the layout).
  - `measure_main` calls `sync_down(..., include_placements=False)` explicitly: the write role
    reads only `replay-rows/*`, so asking for `history/v1/placements.jsonl` would be a 403.
  - It uploads and reports through `upload_and_report` (the one path every uploader shares:
    messages, exit codes, the rows kept on failure), not a copy of its own. `uploaded` in
    `MeasureMainResult` is taken from that path's result; if it needs the counts back, the
    shared function grows a return of them rather than `measure_main` reporting by itself.
  - `measure_main` creates the known directory (`mkdir -p`) before `sync_down`, so "nothing
    synced" is an empty one: the engine refuses a missing known directory (exit 65).
  - Decided 2026-12-13: the engine keeps refusing it; `measure_main` creates it. Decided
    2026-12-13 (sub-plan 3's final review): measuring never syncs the placements manifest, and
    every uploader shares `upload_and_report`.
- Produces: `class MeasureMainResult(BaseModel)`: `code_tree: str`, `missing_before: tuple[str,
  ...]`, `uploaded: int`, `failures: tuple[str, ...]`, `rebuild_triggered: bool`;
  `measure_main(*, repository: Path, bucket: RowBucket, measure: Callable[[list[str]], int],
  trigger_rebuild: Callable[[], None]) -> MeasureMainResult`; `main(arguments: list[str] | None =
  None) -> int` (exit 0 only when nothing failed). The rebuild trigger reads
  `CIRCLECI_REBUILD_TOKEN`; missing, it says so and the job fails after uploading.

- [ ] **Step 1: Write the failing tests** (fake bucket, `measure` and `trigger_rebuild` as
  `mocker.Mock`):
  - `test_every_row_present_ends_at_once`: no measure call, no upload, no rebuild, exit 0.
  - `test_a_partial_set_measures_only_what_is_missing`: measure's arguments name only the missing
    recordings' run (through `unmeasured`'s list).
  - `test_the_sync_asks_for_nothing_outside_replay_rows` (the fake's `denied_prefixes` holds
    `history/`, as the write role; the sync succeeds and `RowBucketFake.calls` names only keys and
    prefixes under `replay-rows/`).
  - `test_an_empty_or_skipped_sync_still_measures` (the known directory exists and is empty:
    measure runs and measures every recording).
  - `test_uploaded_rows_trigger_one_rebuild`.
  - `test_a_failed_recording_still_uploads_the_rest_and_triggers_the_rebuild` (exit non-zero,
    naming it).
  - `test_nothing_uploaded_triggers_nothing`.
  - `test_a_missing_rebuild_token_fails_after_uploading`.
- [ ] **Step 2: Run** `uv run pytest tests/test_measure_main.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 4: The measure jobs

**Files:**
- Modify: `.circleci/continue_config.yml` (a `measure-raspberry-pi-4-4gb-ubuntu: &measure-job`
  job and one per Pi 5 by anchor, as the test jobs are; steps: checkout, `install-deps-posix`
  (30m), the AI models stopped, the lock taken, OIDC environment from
  `PERFORMANCE_WRITE_ROLE_ARN`, `uv run --locked python -m scripts.measure_main`, `vcgencmd`
  state, `uv cache prune`; the contexts `glitchygames-performance` and `glitchygames-performance-rebuild`; the workflow entries
  on main only)
- Test: `tests/test_ci_config.py`

- [ ] **Step 1: Write the failing tests:**
  `test_each_pi_has_a_measure_job_on_its_resource_class` (the four classes; the 8 GB Raspberry Pi
  OS one absent until created); `test_the_docs_deploy_does_not_require_the_measure_jobs`;
  `test_measure_jobs_run_on_main_only_and_never_in_a_rebuild`;
  `test_measure_jobs_sign_in_with_the_write_role_and_hold_no_arn_literal`;
  `test_measure_jobs_have_time_limits` (Task 1's values); `test_the_pi_test_jobs_stay_off`.
- [ ] **Step 2: Run** `uv run pytest tests/test_ci_config.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 5: The runners: one job at a time, one shared lock

**Files:**
- Modify: `ansible/raspberry_pi_runner.yml` (the lock file both the runner's user and the owner's
  account open, e.g. `/var/lib/glitchygames/measure.lock`, group-writable by a group both are in;
  any setting Task 1 found for one job per runner), `scripts/measure_on_raspberry_pi.py`
  (`RASPBERRY_PI_LOCK` moves to that path)
- Test: `tests/test_ansible_raspberry_pis.py`, `tests/test_measure_on_raspberry_pi.py`

- [ ] **Step 1: Write the failing tests:** `test_the_runner_play_makes_the_shared_measuring_lock`;
  `test_the_runner_takes_one_job_at_a_time` (the setting Task 1 named, or the documented default
  asserted with its source in the test's docstring); `test_hand_measuring_takes_the_shared_lock`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** both files. Expected: PASS. The owner re-runs the playbook on every Pi.
- [ ] **Step 5: Commit.**

### Task 6: `measure-backfill` (master plan, decided 7)

**Files:**
- Modify: `scripts/measure_on_raspberry_pi.py` (a backfill mode: for each main commit with no rows
  for a Pi's machine prefix and that commit's tree, oldest first, at most `--limit N`), `noxfile.py`
  (`measure-backfill` session), `CLAUDE.md` (nox list), `docs/quality/performance.md`
- Test: `tests/test_measure_on_raspberry_pi.py`, `tests/test_ci_config.py`

**Interfaces:**
- Produces: `backfill_commits(*, repository: Path, bucket: RowBucket, machine_prefix_of:
  Callable[[str], str], limit: int) -> list[str]`; refuses any commit older than the first main
  commit holding `scripts/measure_main.py` (`git cat-file -e <commit>:scripts/measure_main.py`):
  older commits' own measuring code stages into git.

- [ ] **Step 1: Write the failing tests:** `test_backfill_measures_main_commits_without_rows_oldest_first`;
  `test_backfill_stops_at_the_limit`; `test_backfill_refuses_commits_before_the_measuring_code`;
  `test_measure_backfill_session_runs_the_backfill`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run**, `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit.** Open the pull request. After merge the owner creates the rebuild context and
  token; done when the first merge's measure jobs upload and the rebuilt page shows each Pi at
  main's tip.
