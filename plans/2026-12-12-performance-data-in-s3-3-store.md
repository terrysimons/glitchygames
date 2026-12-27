# Performance data in S3, sub-plan 3: the store and hand measuring: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One module, `scripts/performance_store.py`, reads the account and bucket from one
place (`target()`), builds every row's key, checks the account before any write, uploads rows write-once, lists and syncs; the
Mac's hand measuring writes to an outbox and uploads through it instead of staging row files.

**Architecture:** The store wraps a small client protocol (`RowBucket`: put-if-absent, get, list,
head) with two implementations: boto3 (real) and a hand-written in-memory fake for tests that
honors `If-None-Match` and listing. Credentials come from one explicit choice
(`CredentialSource.PROFILE`: the `glitchygames` profile, exported keys ignored;
`CredentialSource.WEB_IDENTITY`: CircleCI's OIDC variables). Rows live locally as today's row
files (`recording_metrics.write_row_files`) in `.cache/performance-outbox/`; the key is derived
from each row's content, never its file name.

**Tech Stack:** Python 3.15, boto3 (new in the main project), pydantic, pytest with `mocker`.

**Spec:** `plans/2026-12-12-performance-data-in-s3-design.md` ("The account and the bucket", "Key
layout", "The Mac, by hand", "Tests": row_key, account check, upload). Master plan:
`plans/2026-12-12-performance-data-in-s3.md`. Needs sub-plan 2 (`--known-rows-directory`).

## Global Constraints

- `REGION = 'us-east-1'`, `PROFILE_NAME = 'glitchygames'`,
  `ACCOUNT_VARIABLE = 'GLITCHYGAMES_AWS_ACCOUNT_ID'`,
  `BUCKET_VARIABLE = 'GLITCHYGAMES_PERFORMANCE_BUCKET'`. The account number and bucket name are
  read only by `target()`, from the environment (CircleCI's `glitchygames-performance` context; on
  the Mac `.envrc.local` through direnv: master plan, decision 11); never a default, never written
  in a tracked file, never printed (CircleCI masks the context's values, and no message of ours
  includes them).
- Key: `replay-rows/v1/<platform>/<machine-slug>/<code_tree>/<recording-slug>/<timestamp>.json`.
  `<platform>` is `<os>-<arch>` from `run.machine` (`macos-arm64`, `linux-aarch64`);
  `<machine-slug>` is `file_name_part(row.machine)` (`apple-m4-max`,
  `raspberry-pi-5-model-b-rev-1-1`); `<code_tree>` the full 40 characters (`history` for a row
  with none: master plan, decided 3); `<recording-slug>` is `file_name_part(recording without
  .jsonl.gz)`; `<timestamp>` the digits of `run.measured_at`; all as `row_file_name` makes them.
- An object's body is the row's ledger line (`ledger_text(rows=[row])`); it is written with
  `If-None-Match: *` and a SHA-256 checksum (`ChecksumAlgorithm='SHA256'`). The same body again is
  a no-op; a different body under the same key raises `ConflictingRowError`.
- Every write first checks `sts get-caller-identity`; an account other than `target()`'s refuses,
  saying the accounts differ and which credential source was used, without either number. Every
  S3 request passes `ExpectedBucketOwner=<target account>`. Locally the `glitchygames` profile is
  named explicitly and `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` in the environment are ignored.
- The outbox `.cache/performance-outbox/` and mirror `.cache/performance-rows/` are under the
  already-ignored `.cache` (`.gitignore` line 60): no `.gitignore` edit; a test holds them ignored.
- Tests never reach AWS: the fake client, or `mocker.patch` of `boto3.Session`. No new test
  dependency (no moto).
- No credential is ever stored on a Raspberry Pi: a Pi's clone measures and never uploads.
- boto3 joins the main project's `dev` dependency group (master plan, decided 9); regenerate and
  commit the SBOM (`nox -s security-scan`) with the `uv.lock` change.
- Command-line entry points exit non-zero on any failure; keyword arguments; frozen pydantic
  models with `extra='forbid'`; no `assert` outside tests.

## Review Focus

1. Offline or logged out at the end of a long Mac measurement: the rows stay in the outbox, the
   message names `nox -s performance-upload`, and the exit status is non-zero (Task 4).
2. The shell's stale exported keys (`~/.zshrc`): the profile wins, so the account check passes;
   if the profile itself is missing or expired, the refusal says `aws login --region us-east-1
   --profile glitchygames` (Task 2).
3. A machine string with no architecture part (`platform.platform()` on Windows names none):
   `row_key` raises `UnkeyableRowError` naming the string; that row stays in the outbox and the
   others upload (Task 1, Task 3).
4. An upload stopped half way (network drop after some PUTs): a rerun uploads the rest and treats
   the uploaded ones as no-ops; nothing is deleted from the outbox until its PUT or no-op is
   confirmed (Task 3).
5. A row brought back from a Pi by `measure-on-raspberry-pi` whose code tree is not the pushed
   commit's: refused as today, never uploaded (Task 5).

---

### Task 1: Keys

**Files:**
- Create: `scripts/performance_store.py`
- Modify: `src/glitchygames/recording_metrics.py` (`_file_name_part` becomes public
  `file_name_part`; its callers follow)
- Test: `tests/test_performance_store.py` (new subject: the store)

**Interfaces:**
- Produces: the Global Constraints' constants; `ROWS_PREFIX = 'replay-rows/v1/'`;
  `HISTORY_TREE = 'history'`; `class UnkeyableRowError(ValueError)`;
  `platform_slug(*, machine: str) -> str`;
  `machine_prefix(*, platform: str, machine_slug: str, code_tree: str) -> str` (ends in `/`);
  `row_key(*, row: LedgerRow) -> str`; `is_code_tree_part(code_tree: str) -> bool`, the one
  rule `machine_prefix` (so `row_key`) and `parse_row_key` share: 40 lower-case hex digits or
  `history`, so nothing is written to the write-once bucket under a key the readers refuse
  (decided 2026-12-13, final review);
  `this_machine_prefix(*, code_tree: str) -> str` (from `measure.this_machine()` and
  `processing.machine_description()`, so a job can list its prefix before it has rows);
  `class RowKeyParts(BaseModel)` and `parse_row_key(*, key: str) -> RowKeyParts` (platform,
  machine_slug, code_tree, recording_slug, timestamp).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_macs_row_key` and `test_a_raspberry_pis_row_key`: from real-shaped rows
    (`machine='macOS-27.2.1-arm64-arm-64bit-Mach-O'`, cpu `Apple M4 Max`;
    `machine='Linux-7.3.0-1004-raspi-aarch64-with-glibc2.42'`, cpu
    `Raspberry Pi 5 Model B Rev 1.1`) the exact keys
    `replay-rows/v1/macos-arm64/apple-m4-max/<tree>/<recording-slug>/<digits>.json` and
    `replay-rows/v1/linux-aarch64/raspberry-pi-5-model-b-rev-1-1/...`.
  - `test_a_row_key_round_trips_its_fields`: `parse_row_key(key=row_key(row=row))` gives back each
    part, for every row of a parametrized set (both machines, a history row).
  - `test_a_row_without_a_code_tree_is_keyed_under_history`.
  - `test_a_machine_without_an_architecture_is_refused_by_name`
    (`'Windows-11-10.0.26100-SP0'`, `match='Windows-11'`).
  - `test_this_machines_prefix_is_its_rows_prefix`: with `this_machine` and `machine_description`
    patched to the Mac row's values, `row_key(row).startswith(this_machine_prefix(code_tree=tree))`.
- [ ] **Step 2: Run** `uv run pytest tests/test_performance_store.py -q --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same and `uv run pytest tests/test_recording_metrics.py -q --no-cov`.
  Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 2: The target, the client, credentials and the account check

**Files:**
- Modify: `scripts/performance_store.py`, `pyproject.toml` (`boto3` in the `dev` group),
  `uv.lock`, `docs/sbom.cyclonedx.json`
- Create: `tests/s3_bucket_fake.py` (the fake, shared by sub-plans 3 to 7)
- Test: `tests/test_performance_store.py`

**Interfaces:**
- Produces:
  - `class StoreTarget(BaseModel)`: `account_id: str`, `bucket: str` (frozen, `extra='forbid'`,
    `repr` that hides both values, so a log of the object prints neither).
  - `target(*, environment: Mapping[str, str] | None = None) -> StoreTarget` (None:
    `os.environ`, read at call time); `class MissingTargetSettingError(RuntimeError)` naming each
    unset or empty variable and `.envrc.local` / the CircleCI context as where to set it; an
    account that is not 12 digits is refused naming the variable, not the value.
  - `class CredentialSource(StrEnum)`: `PROFILE = 'profile'`, `WEB_IDENTITY = 'web-identity'`.
  - `class RowBucket(Protocol)`: `put_if_absent(*, key: str, body: bytes) -> bool` (False when
    the key exists), `get(*, key: str) -> bytes`, `list_keys(*, prefix: str) -> list[str]`,
    `sha256_of(*, key: str) -> str | None` (hex).
  - `open_bucket(*, store_target: StoreTarget, credentials: CredentialSource) -> RowBucket` (the
    boto3 implementation, passing `Bucket=store_target.bucket` and
    `ExpectedBucketOwner=store_target.account_id` on every call; a
    `boto3.Session(profile_name=PROFILE_NAME, region_name=REGION)` for `PROFILE`; for
    `WEB_IDENTITY`, refuses unless `AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE` are set, then
    `boto3.Session(region_name=REGION)`).
  - `check_account(*, store_target: StoreTarget, credentials: CredentialSource) -> None`, raising
    `class WrongAccountError(RuntimeError)`.
  - `class RowBucketFake` in `tests/s3_bucket_fake.py`: a dict of key -> bytes; `put_if_absent`
    honors absence, `list_keys` sorts and pages internally like S3 (1,000 per page) so a caller's
    paging is exercised; records every call for assertions.
- Assumption to verify first (master table): botocore skips environment credentials when a
  profile is named explicitly. Read botocore's `create_credential_resolver`; record the finding
  in the module docstring with its source. If false, the PROFILE branch builds the session with
  the profile's credentials only (`botocore.session` with an explicit provider chain).

- [ ] **Step 1: Write the failing tests:**
  - `test_an_upload_under_another_account_is_refused_without_either_number` (target account
    `123456789012`; sts stubbed through `mocker.patch` on the session's client:
    `'Account': '111122223333'`; the message says the accounts differ and names the credential
    source, and holds neither number).
  - `test_a_missing_target_setting_is_named`: an environment without
    `GLITCHYGAMES_PERFORMANCE_BUCKET` raises naming it and `.envrc.local`; an empty account too.
  - `test_the_target_prints_neither_value` (`repr` and `str` of a `StoreTarget`).
  - `test_every_s3_request_names_the_expected_bucket_owner`: the boto3 client (a `mocker.Mock`
    returned by the patched session) receives `ExpectedBucketOwner='123456789012'` on put, get,
    head and list.
  - `test_the_profile_is_named_whatever_keys_the_shell_exports`: with `AWS_ACCESS_KEY_ID` set,
    `boto3.Session` is called with `profile_name='glitchygames'`.
  - `test_web_identity_needs_circlecis_variables`: missing `AWS_ROLE_ARN` refuses naming it.
  - `test_the_store_and_the_stack_read_the_same_variable`: `infra/src/glitchy_site/settings.py`
    read as text holds `'GLITCHYGAMES_AWS_ACCOUNT_ID'` equal to `ACCOUNT_VARIABLE` (infra is its own
    project and cannot be imported here).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement**; `uv lock`, `nox -s security-scan` (regenerates the SBOM; the license
  check must pass for boto3, botocore, s3transfer, jmespath).
- [ ] **Step 4: Run** the tests, `ruff check`, `nox -s static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit** with `uv.lock` and the SBOM.

### Task 3: Upload, list and sync

**Files:**
- Modify: `scripts/performance_store.py`
- Test: `tests/test_performance_store.py`

**Interfaces:**
- Produces:
  - `class ConflictingRowError(RuntimeError)` (names the key).
  - `class UploadResult(BaseModel)`: `uploaded: tuple[str, ...]`, `already_there: tuple[str,
    ...]`, `refused: tuple[str, ...]` (file names with their reason), keys.
  - `upload_rows(*, outbox: Path, bucket: RowBucket, store_target: StoreTarget, credentials:
    CredentialSource) -> UploadResult`: `check_account` first; each row file's rows keyed and put; a file is deleted
    only when all its rows were uploaded or already there with the same bytes.
  - `sync_down(*, bucket: RowBucket, destination: Path, prefix: str = 'replay-rows/',
    include_placements: bool = False) -> SyncResult` (`downloaded: int`, `kept: int`, `total:
    int`): mirrors keys under `prefix` to `destination/<key>`; an object whose local file exists
    with the same SHA-256 (`sha256_of`) is kept; `history/v1/placements.jsonl` is synced too when
    present only with `include_placements=True`, which only the docs build's sync passes (the read
    role, sub-plan 5; master plan, decided 2). Decided 2026-12-13 (final review): the write role
    cannot read `history/*`, so a measuring sync never asks for it.
  - `prefix_directory(*, mirror: Path, prefix: str) -> Path`: where `sync_down` puts a prefix's
    keys, the known directory a measuring run hands the engine.
  - `upload_and_report(*, store_target, outbox, label, credentials, bucket_opener=None) -> int`:
    the one upload-and-report path (`performance-upload`, `measure-staged`,
    `measure-on-raspberry-pi`): `SERVICE_UNAVAILABLE` when the store cannot be used (rows stay,
    `nox -s performance-upload` named), `UNUSABLE_INPUT` for a refused file or a conflict.
    Decided 2026-12-13 (final review): one shared function, no per-tool copies.
  - `main(arguments: list[str] | None = None) -> int` with subcommands `upload [--outbox PATH]
    [--credentials profile|web-identity]` and `sync [--destination PATH] [--prefix PREFIX]
    [--include-placements] [--credentials ...]`; run as `uv run python -m scripts.performance_store`. Every subcommand
    starts with `target()` and exits non-zero naming a missing setting.

- [ ] **Step 1: Write the failing tests** (all on `RowBucketFake`, account check patched to pass):
  - `test_the_outbox_is_emptied_only_after_a_successful_upload`: a fake whose third put raises:
    the first two files are gone, the rest remain, exit status non-zero.
  - `test_the_same_row_again_is_a_no_op`: uploading the same outbox twice: second result has every
    key in `already_there`, no put stored new bytes.
  - `test_a_different_row_under_an_existing_key_is_refused`: `ConflictingRowError` naming the key;
    the outbox file stays.
  - `test_an_unkeyable_row_stays_and_the_others_upload`.
  - `test_sync_downloads_only_changed_objects`: second sync `downloaded == 0`; after one object is
    added in the fake, `downloaded == 1`.
  - `test_the_command_exits_non_zero_on_any_refusal`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 4: The Mac's `measure-staged` and `performance-upload`

**Files:**
- Modify: `scripts/measure_staged_replays.py`, `noxfile.py` (`measure-staged`, new
  `performance-upload`), `CLAUDE.md` (nox list), `docs/quality/performance.md` (how a machine
  gets onto the page)
- Test: `tests/test_measure_staged_replays.py`, `tests/test_ci_config.py` (nox session tests live
  there)

**Interfaces:**
- Consumes: Task 3, sub-plan 2 Task 4.
- Produces: `measure_staged(*, repository: Path, outbox: Path, known_rows_directory: Path,
  upload: bool, bucket_opener: Callable[[], RowBucket] | None = None) -> int` (None: `open_bucket`
  with `target()` and PROFILE credentials; a missing target setting with `upload` true fails
  before measuring, naming it). Flow: compute the
  staged code tree; create the known directory (`mkdir -p`, so "nothing synced" is an empty one:
  the engine refuses a missing one, exit 65); sync this machine's prefix for that tree into it
  (skipped with a notice when not logged in: it then measures what the outbox lacks);
  `glitchygames measure
  --code-tree T --rows-directory <outbox> --known-rows-directory <known> --allow-dirty`; then,
  when `upload`, `upload_and_report`. Command line: `--no-upload` (the Pi clone's run; Task 5).
  The staging code, `_stage`, `_is_partial_commit` and the partial-commit refusal go (nothing is
  staged any more); the untracked-measured-files refusal stays. The docstring is rewritten: no
  "hook", no staging.
  Decided 2026-12-13: the engine keeps refusing a missing known directory; `measure_staged`
  creates it.
- `performance-upload` session: `uv run --locked python -m scripts.performance_store upload`.

- [ ] **Step 1: Write the failing tests:**
  - `test_measure_staged_uploads_its_rows_and_stages_nothing`: index unchanged after a run
    (`git diff --cached` empty); the fake holds the rows' keys.
  - `test_a_skipped_or_empty_sync_still_measures` (not logged in, or an empty prefix: the known
    directory exists and is empty, `measure` runs and measures what the outbox lacks).
  - `test_a_tree_already_in_the_bucket_is_not_measured_again`: fake holds a row for every
    recording of the tree on this machine: `measure` is not called.
  - `test_a_failed_upload_leaves_the_outbox_and_names_performance_upload` (exit non-zero, message
    holds `nox -s performance-upload`).
  - `test_no_upload_measures_into_the_outbox_only` (no bucket opened).
  - `test_performance_upload_runs_the_stores_upload` (nox session).
- [ ] **Step 2: Run** `uv run pytest tests/test_measure_staged_replays.py -q --no-cov`. Expected:
  FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same and `tests/test_ci_config.py -k "measure or upload"`. Expected: PASS.
- [ ] **Step 5: Commit.**

### Task 5: `measure-on-raspberry-pi` brings rows to the outbox

**Files:**
- Modify: `scripts/measure_on_raspberry_pi.py` (`MEASURE_COMMAND` gains `-- --no-upload`; the Pi
  side archives its outbox's files of the pushed tree instead of staged files; the Mac side writes
  them into its outbox, then uploads once for every Pi), `noxfile.py` docstring
- Test: `tests/test_measure_on_raspberry_pi.py`

**Interfaces:**
- Consumes: Task 4's `--no-upload`, Task 3's `upload_and_report`.
- The checks on fetched rows stay as they are (names and `code_tree` against the commit's tree);
  `_stage_rows` is replaced by writing into the outbox.

- [ ] **Step 1: Write the failing tests:** `test_the_pis_measure_never_uploads` (the script holds
  `--no-upload`); `test_fetched_rows_go_to_the_outbox_and_are_uploaded_once`;
  `test_a_pi_sending_another_trees_row_has_none_uploaded` (today's refusal, now asserting the fake
  holds nothing).
- [ ] **Step 2: Run** `uv run pytest tests/test_measure_on_raspberry_pi.py -q --no-cov`. Expected:
  FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same, `ruff check src tests scripts noxfile.py`, `nox -s
  static-analysis`. Expected: PASS.
- [ ] **Step 5: Commit.** Open the pull request.
