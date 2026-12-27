# Performance data in S3: design

Status: approved by the owner, 2026-12-12, then reworked the same day at the owner's proposal
(main is measured on the Raspberry Pi runners as part of publishing). The first version (the Mac
uploads, rows attributed to main by matching measured trees) was superseded the same day; its
approaches are summarized under "Approaches considered". The
implementation plan written from this design is `plans/2026-12-12-performance-data-in-s3.md`.

## Intent

Stop committing performance data. Every measured row is stored in a private S3 bucket in the
glitchygames AWS account. Main's commits are measured on the Raspberry Pi runners after each
merge, as part of publishing the docs, and the docs build generates the Performance pages from
the bucket. Why (the owner, 2026-11-22): "We're pushing too many large-ish files up, and I really
don't want to use lfs - we'll push them to s3 or something."

## Owner decisions (2026-12-12)

1. The performance data and the Raspberry Pi data go to S3. Nothing of the kind is committed any
   more.
2. The glitchygames AWS account and bucket, reached locally with the `glitchygames` profile
   (never the old `default` profile or the shell's stale exported keys). The account number and
   the bucket name never appear in the public repository (the rule `deploy_role_stack.py` keeps for
   the site's role ARN; the owner, 2026-12-12): both come from CircleCI variables and an untracked
   local setting. Every writer checks the account before writing (below). If the owner already has
   a glitchygames bucket meant for this, it is used; otherwise the stack creates one with a
   generated name.
3. Main is measured after each merge on the self-hosted CircleCI runners on the Raspberry Pis, as
   part of documentation publishing. Each measure job uploads its rows with short-lived OIDC
   credentials; no credentials are stored on the Pis.
4. Failed measurements never fail the docs publish: the site publishes with whatever data the
   bucket holds, and the page says which machine missed which commit.
5. The owner's Mac stays a hand-measured machine (it has no runner; a runner on the daily machine
   would measure whatever else runs). Its rows go to the same bucket through the same upload code.
6. CircleCI builds and publishes the pages (`deploy-docs`), reading the bucket; `docs-serve`
   reads it for local previews.
7. A deploy stops only if data has gone missing from the bucket (the synced copy is smaller than
   what the site already published): lost data, not a failed measurement.
8. Keep the existing history; new measurements come from main only (the owner, 2026-12-12).
   None of today's 8,527 rows was measured on a clean commit that is on main (1,991 on branch
   commits squash merges discarded, 5,458 and 1,078 with uncommitted changes), so the new rule
   alone would hide all of them. The historical rows keep today's placement, computed once by the
   migration (below).
9. `docs/data/requirements.json` stays committed: curated documentation (15 KB; hand-written
   specs, cooling notes, a chosen window; reviewed in pull requests; read by tests and
   pull-request builds). A small generator refreshes its measured values from the bucket for a
   chosen window, through a pull request.
10. Local `docs-deploy` no longer measures or publishes the Mac's rows (the owner, 2026-12-12):
    the Pis measure main, and a hand deploy adds no data. The published ledger stays only as the
    data-loss check's reference.

## Goals

- One home for every measured row: the bucket. The repository holds code and docs only.
- Every merge to main is measured on each Pi, automatically, and shows on the site.
- A measurement that fails, times out or never starts leaves a visible gap, never a failed
  publish; a hand-run backfill fills gaps later.
- A guard keeps row files out of the repository.

## Non-goals

- Purging the old row files from git history (deleted from the tip only; a rewrite is a
  separate, destructive decision).
- Public access to the bucket.
- Measuring on CircleCI's cloud machines (they vary).
- Measuring branches in CI. `measure-staged` and `measure-on-raspberry-pi` stay as optional local
  tools; their rows upload too, but are shown only when measured on a commit that is on main.
- A video driver in the key: no row records it yet (the engine's row models refuse unknown
  fields); a later `v2` layout adds it once the engine records it.

## Anti-goals

- A published page that silently lost data.
- Writing to any AWS account but the glitchygames one.
- The account number, a role ARN or the bucket name in any tracked file or on the public site.
- Any credential stored on a Pi, or a CI credential that can delete or overwrite rows.
- A docs build on a pull request that needs AWS.
- A measure job on a Pi that holds up the publish.
- Rows creeping back into git.

## What exists today (origin/main, 2026-12-12)

- `quality/replay-ledger/`: 8,527 committed row files, 19.4 MB (Apple M4 Max 6,998; Pi 5 rev 1.1
  713; Pi 4 rev 1.4 607; Pi 5 rev 1.0 190; 19 older `history-*`). A row records `code_tree` (a git
  tree of only the measured paths: `src/glitchygames/code_tree.py`),
  `run.game_source_revision.commit` and its `uncommitted_changes`, `run.machine`,
  `run.machine_state`, the per-frame profile and the summary.
- Committing stopped 2026-11-22. `nox -s measure-staged` measures once per code tree per machine
  (`glitchygames unmeasured`, `glitchygames measure`) and stages rows; `nox -s
  measure-on-raspberry-pi` runs that on a Pi and brings the rows back.
- The docs build (`scripts/mkdocs_hooks.py` → `scripts/generate_performance_graphs.py` → the
  engine's `performance-pages`) merges the repository's row files (counted once the commit adding
  the file is on main: `code_tree.landed_row_files`, `recording_metrics.landed_rows`,
  `performance_pages.merged_ledger`; sub-plan 2b replaces the first two with `place_rows` and
  `landed_commits` at the cutover), the merged ledger published on gh-pages, and the local
  pending ledger, on every build, pull requests included.
- `.benchmarks/`: 24 old pytest-benchmark files; saving was removed 2026-11-24 (#291).
- CircleCI: OIDC to AWS through `glitchy-games-site-deploy` (main jobs only). Self-hosted Pi
  runners exist (`terrysimons/raspberry-pi-4-4gb-ubuntu`, `-5-16gb-ubuntu`, `-5-8gb-ubuntu`,
  `-5-16gb-raspberry-pi-os`; `-5-8gb-raspberry-pi-os` not created yet), set up by
  `ansible/raspberry_pi_runner.yml`; their test jobs are off in the workflow, so the Pis take no
  CI jobs today. `deploy-docs` runs on main only.
- Infrastructure is CDK in `infra/`, deployed to the CLI's account (`CDK_DEFAULT_ACCOUNT`) with
  `--profile glitchygames`; the owner runs `infra-deploy`.

## Approaches considered

1. **Measure main on the Pi runners as part of publishing (chosen, the owner's proposal).** Each
   row is measured on main's exact commit, so its recorded commit is its point on the graphs.
2. Measure branches by hand, upload from the Mac, and attribute rows to main by matching measured
   trees and times (the first version). It needs a subtle rule (BUGS.md #220.3) and depends on
   someone remembering to measure.
3. Keep rows in git (stopped by the owner, 2026-11-22).

## Design

### The account and the bucket

- The glitchygames account, us-east-1. The new CDK stack `GlitchyGamesPerformanceData` refuses to
  synthesize unless the CLI's account (`CDK_DEFAULT_ACCOUNT`) equals the expected account named by
  the untracked setting `GLITCHYGAMES_AWS_ACCOUNT_ID` (a check in `build_app`), so a deploy from
  the wrong profile fails before it creates anything. The bucket's name is generated by
  CloudFormation and given as a stack output, like the site's role ARN.
- The bucket: private (block public access, bucket-owner-enforced, SSE-S3, TLS-only policy),
  versioned (noncurrent versions expire after 90 days), `RemovalPolicy.RETAIN`.
- One place reads the account and bucket for every caller (`performance_store.target()`, from
  `GLITCHYGAMES_AWS_ACCOUNT_ID` and `GLITCHYGAMES_PERFORMANCE_BUCKET`: CircleCI context variables in
  CI, an untracked local file on the Mac); a missing setting is an error that names it.
- Every writer checks before writing: `performance_store.upload_rows` calls `sts
  get-caller-identity` and refuses unless the account equals the expected one, saying that the
  accounts differ (without printing either number in CI logs), and passes `ExpectedBucketOwner`
  on every request. Locally it names the `glitchygames` profile explicitly and ignores the environment's
  `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` (the stale keys in `~/.zshrc`).

### Key layout

```
replay-rows/v1/<platform>/<machine-slug>/<code_tree>/<recording-slug>/<timestamp>.json
archive/benchmarks-2026/<the old .benchmarks/ path>       (one-time archive)
```

- `<platform>`: `<os>-<arch>` from `run.machine` (`macos-arm64`, `linux-aarch64`).
- `<machine-slug>`: as in today's file names (`raspberry-pi-5-model-b-rev-1-1`, `apple-m4-max`).
- `<code_tree>`: the full 40-character measured tree. It groups every run of the same measured
  code, and lets a job ask "does this machine already have this code's rows?" by listing one
  prefix.
- `<recording-slug>`, `<timestamp>`: as today. `v1` lets the layout change without moving objects.
- One code path builds the key (`performance_store.row_key(row)`). Objects are immutable: written
  once with `If-None-Match: *`; the same row again is a no-op, a different row under the same key
  is an error.

### Measuring main on the Pis

- After a merge to main, one `measure-<pi>` job per Pi runner, on the existing resource classes.
  Each job:
  1. checks out main's commit and syncs (uv cache on the host, as the old Pi test jobs did);
  2. lists the bucket for this machine and the commit's `code_tree`; if every recording has a row,
     it ends at once (a docs-only merge costs seconds);
  3. otherwise runs `glitchygames measure` for the missing recordings into a local outbox;
  4. assumes the write role by OIDC and uploads (`performance_store.upload_rows`);
  5. on success, triggers a docs rebuild (next section).
- Each runner takes one job at a time (runner concurrency in `ansible/raspberry_pi_runner.yml`),
  and the Pis' test jobs stay off, so nothing else runs during a measurement. Each row already
  records the load and thermal state.
- A time limit on each measure job (`no_output_timeout` and a job limit), sized in the plan from
  today's Pi measuring times plus a margin.
- The Pi 4's SD card: measuring writes little (rows of 2.4 KB), unlike the suite's heavy logs.

### Publishing never fails because a measurement did

- `deploy-docs` runs at once after each merge, independent of the measure jobs, with the data
  already in the bucket, as it runs today. A runner that is offline therefore can't hold it up (a
  job that never starts never finishes, so a deploy waiting on one would hang).
- Each measure job that uploaded rows triggers a docs rebuild: a pipeline on main with a
  `publish-docs-only` parameter, through CircleCI's API, with a token in the measure jobs'
  context. Rebuilds are serialized and a rebuild skips itself when a newer one is queued. The site
  publishes on every merge, then refreshes as each Pi's rows arrive. (The plan first checks that
  CircleCI's pipeline-trigger API and serial groups behave as assumed.)
- A failed or timed-out measure job triggers nothing and fails only itself, never the publish.
- The page shows, per machine, the newest main commit it has rows for, and "no measurement for
  <commit> yet" where a machine is behind main's tip.
- `nox -s measure-backfill` (hand-run on a Pi): measures main commits with no rows for that
  machine, oldest first, within a bound the caller gives, and uploads.

### The Mac, by hand

- `nox -s measure-staged` measures as today; its rows go to the outbox and upload with the
  `glitchygames` profile instead of being staged. `nox -s performance-upload` uploads an outbox an
  offline run left. Docstrings that speak of "the hook" or staging are rewritten.

### Which rows are shown, and where

- A row is shown when its recorded commit (`run.game_source_revision.commit`) is on main and
  `uncommitted_changes` is false. The Pis' rows always are. A Mac row measured on a branch commit
  is not (squash merges discard branch commits); to put the Mac on the site, measure a clean
  checkout of main's tip by hand.
- Its point on the graphs is that commit.
- Historical rows (decision 8): each keeps the main commit today's rule gives it (the commit on
  main that added its row file: `code_tree.landed_row_files`), computed once by the migration
  while the files are still in git and stored in the bucket as `history/v1/placements.jsonl` (one
  line per row: its object key and its main commit). Rows the manifest names are placed by it;
  every other row by its recorded commit. The manifest is written once and never changed.
- The engine's `performance-pages` is given (row, main commit) pairs by this project's script,
  from either source; its git-history path (`landed_row_files`) is removed at the cutover, in
  sub-plan 2b,
  after the migration has run on main's copy. An engine change, but a small one.

### Reading: the docs build pulls

- `performance_store.sync_down(destination=.cache/performance-rows/)` mirrors `replay-rows/`
  (only changed objects; about 20 MB the first time; CircleCI caches it).
- The data-loss check (decision 7): the deploy already fetches gh-pages; the build stops if the
  synced rows are fewer than the last published ledger's, or a (machine, recording) it held is
  missing. A deliberate removal passes with `--allow-fewer-rows` on a hand-run deploy.
- Each built page states what it was built from: row count and newest row (never the bucket's
  name).
- Pull requests: no AWS. With no synced copy, the performance and requirements explorers build a
  placeholder, and `on_post_build`'s explorer check accepts it (new work: today pull-request
  builds draw these pages from the committed rows).
- Locally, `docs-serve` with no AWS login uses the last synced copy and says so; with none, the
  placeholder.

### AWS access (all in the glitchygames account)

- `glitchygames-performance-read`: CircleCI OIDC, main jobs only; `s3:ListBucket` on the bucket,
  `s3:GetObject` on `replay-rows/*`. Assumed by `deploy-docs` and the rebuild.
- `glitchygames-performance-write`: CircleCI OIDC, main jobs only; `s3:ListBucket`,
  `s3:PutObject` on `replay-rows/*` with a condition requiring `If-None-Match` (no overwrite), and
  `s3:GetObject` on `replay-rows/*` (not `history/*`). No `DeleteObject`. Assumed by the measure
  jobs. Decided 2026-12-13 (owner): the write role reads `replay-rows/*` so a retried upload can
  compare the stored row: after S3 refuses it with 412, `upload_rows` compares the stored row's
  SHA-256 (HeadObject, then GetObject; both need `s3:GetObject`) with the local body.
- Both separate from the site deploy role. ARNs set in CircleCI by the owner
  (`PERFORMANCE_READ_ROLE_ARN`, `PERFORMANCE_WRITE_ROLE_ARN`).
- The Mac writes with the `glitchygames` profile (root today, per CLAUDE.local.md; a non-root
  identity is an open item there, not here).

### Moving the data (one time)

1. The owner deploys the stack (`--profile glitchygames`) and sets the role ARNs.
2. `scripts/migrate_performance_rows.py` (kept as a record) checks the account, then uploads every
   row in `quality/replay-ledger/`, the uncommitted rows in this checkout and the worktrees the
   owner names, the rows of the gh-pages `replay-ledger.jsonl` not already among them (they may
   exist only there), and `.benchmarks/` once into `archive/`. It writes the placements manifest
   from today's engine logic (a row only on gh-pages takes the placement the published ledger
   shows; the plan checks that the published ledger records it, and says so if not). It verifies object counts per
   prefix and each object's SHA-256 (object metadata) against its source, and refuses to finish on
   a mismatch. Re-runnable.
3. After verification, one commit deletes `quality/replay-ledger/` and `.benchmarks/` from the
   tip, with the code changes.
4. `tests/test_no_performance_rows_in_repository.py` fails on any tracked row or benchmark file.

### Tests

- `row_key` per platform; round-trips its fields.
- The account check: an upload under another account is refused, naming both accounts; the CDK
  app refuses another account.
- Upload: outbox emptied only on success; the same row again a no-op; a conflicting row refused.
  A hand-written S3 fake honoring `If-None-Match` and listing (no new dependency), never real AWS.
- The measure job's skip: every row present ends at once; a partial set measures only what is
  missing.
- Shown rows: a main commit's row is shown at that commit; a new branch commit's and a new
  uncommitted-changes row are not; a historical row is shown at its manifest commit, whatever its
  recorded commit.
- The migration keeps today's placements: the page built from the bucket after the migration
  places every row where the page built from git does (row count and each row's commit compared).
- Publishing: `deploy-docs` does not require the measure jobs (CI config test); the "behind main"
  note appears for a machine without the tip's rows; duplicate rebuilds collapse.
- The data-loss check: a planted missing (machine, recording) and a lower count stop the deploy;
  `--allow-fewer-rows` passes it.
- The pull-request placeholder passes the explorer check with no synced copy.
- The migration's verification fails on a planted missing object and a planted checksum mismatch;
  the guard test fails on a planted row file.
- CDK (`infra-test`): bucket private and versioned; the read role reads only `replay-rows/`; the
  write role reads only `replay-rows/` and cannot delete or overwrite; both trust main-branch
  tokens only.

## Open questions (defaults the plan uses unless the owner says otherwise)

1. Rows measured on uncommitted changes (the local pending ledger): kept local only, as today.
2. The rebuild after each Pi's upload: assumed wanted, so new measurements show within minutes.
3. The Pi 5 8 GB Raspberry Pi OS runner: added once its resource class exists.

## Files

- `infra/src/glitchy_site/performance_data_stack.py` (new), `app.py` (account check),
  `settings.py`, infra tests.
- `scripts/performance_store.py` (new), `scripts/migrate_performance_rows.py` (new),
  `scripts/refresh_requirements.py` (new).
- `scripts/measure_staged_replays.py`, `scripts/measure_on_raspberry_pi.py`,
  `scripts/generate_performance_graphs.py`, `scripts/mkdocs_hooks.py`, `noxfile.py`
  (`measure-staged`, `measure-on-raspberry-pi`, `docs-serve`, `docs-deploy`, new
  `performance-upload`, `measure-backfill`).
- Engine: `src/glitchygames/replay/tools/performance_pages.py` (rows with their commits from the
  caller), `src/glitchygames/code_tree.py` and `recording_metrics.py` (git-history path
  retired), with tests.
- `.circleci/continue_config.yml` (measure jobs, the rebuild pipeline parameter, OIDC steps),
  `tests/test_ci_config.py`.
- `ansible/raspberry_pi_runner.yml` (one job at a time), its tests.
- `.gitignore` (`.cache/performance-outbox/`, `.cache/performance-rows/`).
- Docs: `docs/quality/performance.md`, `infra/README.md`, `docs/architecture/gameplay_replay.md`
  and the pages naming `quality/replay-ledger/`, CLAUDE.md's nox list, `plans/future-work.md` (the
  to-do marked done), `plans/2026-11-04-raspberry-pi-ci-runner.md`.
- Deleted at the end: `quality/replay-ledger/`, `.benchmarks/`.

## Left to the builder

- boto3 details and retries; the sync's change detection.
- Where the "built from" and "behind main" notes sit on the page.
- How jobs assume roles (`assume-role-with-web-identity`, as `deploy-site` does).
- The measure job's time limit, from measured Pi times.
