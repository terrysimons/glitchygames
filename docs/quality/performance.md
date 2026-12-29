# Replay Performance

How long the engine takes to process each frame of the recorded sessions (the golden replays in
each game's `tests/fixtures/replays/` and the demos bundled with the games), commit by commit. Every
measurement replays a recording headless and unpaced on one machine (`--rebaseline`, which times
each frame's work without the pacing sleep), so a line moves only when the code got faster or
slower, or the machine changed. Times compare only on one machine: each machine (its CPU model)
and kind of run is its own line. [Requirements](../requirements.md) turns these measurements into a
verdict per game for each measured machine.

These measurements replay one game alone in its process. When several games share a process
(the Arcade), each keeps its own FPS statistics and shutdown report, the outer game's covering
the whole tick; the [engine context page's "Performance" section](../architecture/engine_context.md#performance)
says what contexts cost and how each game's report stays its own.

Until a build generates them, this page has only this text.

--8<-- "docs/quality/metrics/performance_graphs.md"

!!! note "The latest measurements table's FPS column"
    Each line's newest run, as the explorer's **FPS** chart plots it: the average, then the 5% low
    and 5% high in parentheses; a live run's achieved FPS, a replay's headroom. A run from before
    the 5% figures shows its average alone, and a live run without frame times shows none.

## What the graphs show

The explorer above draws one chart at a time: pick the recording (grouped by game), the chart,
the statistics (p50, p99, max) and the machines to compare. Each recording's own page, linked
under it, shows every chart at once with the slowest-frame heatmaps.

Processing time per frame
:   The median (p50), the 99th percentile (p99) and the slowest
    frame (max) of one replay, in milliseconds, by commit (oldest on the left, labelled with the
    short hash). A frame's budget at 60 FPS is 16.7 ms.

Frames over budget
:   Frames whose processing alone took longer than the budget.

Live frame time
:   For the runs that recorded a session live (paced, in a window), how long
    each frame really took, start to start: how steady pacing was. Replays have none.

FPS by commit
:   The same runs as frames per second. A live run's line (solid) is the FPS
    it achieved (1 / its frame time); it is paced, so it never passes the target (the dotted
    line, 1 / the frame budget). A replay's line (dashed) is its headroom (1 / its processing
    time): how fast the work alone could run. Each point is the average, with a bar from the
    "5% low" to the "5% high": the mean of the slowest and of the fastest 5% of frames (at least
    one frame; pause frames count; a live run's first frame, timed from the clock's start, does
    not). The axis is logarithmic, as headroom runs to thousands. Paced and unpaced numbers do
    not compare: the processor slows down between paced frames.

Machines
:   Each machine's latest replay, as a bar of its average headroom FPS with the
    same 5% low and high, so platforms compare at a glance for the same recording. Replays only;
    machines marked **(CI)** measured on continuous integration's virtual runners, which are
    noisy.

The figures are stored in seconds and turned into FPS only for display. Measurements from
before them (2026-10-28) have no FPS point. `glitchygames measure` and `glitchygames report`
print the same FPS beside the milliseconds.

- **Slowest frame across the recording, by commit**: a heatmap per machine. Each column is a
  stretch of the recording (about 1% of it, start to end) and each row a commit; the color is
  the slowest frame of that stretch. Hover a cell for its frames, its scene and the time. It
  shows time only: whether the work itself changed (frames whose content hash differs) is what
  `glitchygames report` shows. Measurements from before per-frame profiles have no row.

Hover a point for the commit's date and when it was measured.

The game of the recording picked goes in the page's address (`?game=mr-muncher`), so a view can
be linked: the link opens on that game's first recording.

Measurements made on a checkout with uncommitted changes (a trial: `nox -s replay-metrics --
--allow-dirty`) are never published: the published site leaves them out, while a local build
(`mkdocs build`, `mkdocs serve`, `nox -s docs-serve`) shows them, labelled "uncommitted
changes". They stay in the pending file after a deploy, so they remain visible locally only.

## Where the numbers come from

1. **New rows are no longer committed** (the owner, 2026-11-22: about 19 more files per commit,
   7,368 of them by then, were too many for git). They go to the performance store in S3 instead
   (`plans/2026-12-12-performance-data-in-s3.md`). The rows already in `quality/replay-ledger/`
   stay, and the site still shows them. Before that change, a commit carried the measurements of
   its code: a pre-commit hook (`scripts/measure_staged_replays.py`) worked out the *code tree*
   of what was being committed (`src/glitchygames/code_tree.py`: only what can change how the
   replays run, the engine, games, demos, apps, recordings, `uv.lock` and `pyproject.toml`) and,
   when this machine had not measured that code yet, measured every golden replay and bundled
   demo on it, adding one small file per recording to the commit. A pre-push hook
   (`scripts/measure_on_raspberry_pi.py`) did the same on the Raspberry Pis (a Pi 4 and three
   Pi 5s, `ansible/inventory.yml`'s `raspberry_pis`), all at once, one push at a time per Pi, and
   copied their rows here, staged.
   `nox -s measure-staged` still runs by hand but stages nothing now: it uploads its rows to the
   performance store (below). `nox -s measure-on-raspberry-pi` runs by hand too: each Pi measures
   with `--no-upload` (a Pi never holds a credential), the rows come back into this machine's
   outbox, and one upload follows after every Pi.
2. **The site shows what landed on `main`.** Every docs build reads the repository's row files
   and keeps each row whose code tree is the code tree of the commit that added its file: on
   `main`, the squash merge, so each is shown under the commit its code landed in (code that
   returns to an earlier tree is shown under the commit that brought it back). Rows of a
   branch's intermediate commits name another tree and are left out. Each commit's tree is
   taken with the measured paths its own `pyproject.toml` names, so changing them later never
   drops earlier rows. A local build shows a branch's rows before
   it merges, each as its own point labelled `<commit> unlanded` (the commit it was measured on
   top of); only `main` is ever published (`nox -s docs-deploy` refuses anything else).
   This needs squash merges: a merge commit brings its branch's commits into `main`'s history,
   and each that added rows would land its own (intermediate) code tree, so pull requests are
   squash-merged only.
   After each merge to `main`, CircleCI deploys the site with them; CI never measures (its
   machines vary).
3. The history measured before this (rows naming their commit) was moved into the repository
   too (`scripts/import_published_ledger.py`). `nox -s replay-metrics` still measures by hand
   (`glitchygames measure`) into the local pending file
   (`test-results/replay-metrics/pending.jsonl`), which a local build shows.

The measuring and the pages are the engine's tools, so any game can keep its own ledger the same
way ([Tools for any game](../architecture/gameplay_replay.md#tools-for-any-game)), with the
paths in its `[tool.glitchygames]` (ours: `ledger-directory`, `pending-ledger`,
`published-ledger`, `measured-paths`):

```bash
uv run glitchygames unmeasured --game <game>   # what is not measured yet on this machine
uv run glitchygames measure --game <game>      # measure it into the pending ledger
uv run glitchygames performance-pages <directory>   # the ledger and one graph page per recording
```

(`<game> --measure`, `--unmeasured` and `--performance-pages <directory>` are the same tools as
the game's own flags.) Our docs build makes these pages through `scripts/mkdocs_hooks.py` and
`scripts/generate_performance_graphs.py`, which only add our docs paths and the snippet above.

A recording holds its own last ten runs too; `uv run glitchygames report PATH` (or
`<game> --report PATH`) prints them, which frames got slower or faster between runs (only frames that did the same
work, by their content hash), and where behavior changed (the frames whose content hash
differs, with both runs' commits). Design:
`plans/2026-10-23-recording-metrics.md` (Parts 1 and 2).

### Getting a machine onto the page

Measure the machine, then upload its rows to the performance store (S3, one object per row).

!!! note "Uploaded rows are not on the pages yet"
    An upload reaches the bucket now, but the pages show it only after the docs build starts
    reading the bucket (sub-plan 5 of `plans/2026-12-12-performance-data-in-s3.md`). Until that
    cutover the pages are built from git: they show the rows already in
    `quality/replay-ledger/`, and nothing measured since.


```bash
aws login --region us-east-1 --profile glitchygames   # when the session has expired
nox -s measure-staged                                  # sync, measure what is lacking, upload
nox -s measure-staged -- --no-upload                   # measure into the outbox only
nox -s performance-upload                              # upload what an earlier run left
```

- The account and the bucket come from `GLITCHYGAMES_AWS_ACCOUNT_ID` and
  `GLITCHYGAMES_PERFORMANCE_BUCKET` (set them in `.envrc.local`); a missing one fails before
  anything is measured and names the variable. Neither value is ever printed.
- `measure-staged` first mirrors this machine's rows for the code tree into
  `.cache/performance-rows` (skipped with a notice when you are logged out or offline), measures
  only the recordings that mirror and the outbox lack into `.cache/performance-outbox`, then
  uploads the outbox. Both folders sit under the already-ignored `.cache`.
- Offline or logged out at the end of a long measurement loses nothing: the rows stay in the
  outbox, the message names `nox -s performance-upload`, and the exit status is non-zero. Log in
  and run that session. A row file leaves the outbox only once every row in it is stored; a row
  already stored with the same bytes is a no-op, and a different row under the same key is
  refused (rows are never replaced).
- The outbox belongs to the checkout (each worktree has its own `.cache`). `git worktree
  remove` deletes ignored files without asking, so a worktree's outbox goes with it: run
  `nox -s performance-upload` in the worktree, and see it report nothing refused, before you
  remove it.

### Moving the old rows into the bucket (once, the owner)

`scripts/migrate_performance_rows.py` copies every row already measured into the bucket and
verifies it; it is kept as a record and can be run again (what is stored is skipped). It reads the
rows of `quality/replay-ledger/`, the row files of other checkouts you name, the rows only on
gh-pages, and the old `.benchmarks/` files (archived under `archive/benchmarks-2026/`), and writes
`history/v1/placements.jsonl` last: the commit each row is shown at, exactly where the page built
today shows it (the owner, 2026-12-28), including rows published from a commit that never landed
on main. A row that names no commit (6 of them) is in the ledger file and on no graph, and its
manifest line says `no-commit` where the commit goes. The stricter rule (a recorded commit on main, no uncommitted changes) is for
rows measured from now on. It never deletes anything.

The manifest is written once and never changed, so look first. `--dry-run` does the account
check, the fetch and the gathering, prints how many rows are placed at a commit, placed with no
commit, unplaced (today's page does not show them), skipped and in conflict, the worktrees used,
and the HEAD, `origin/main` and `origin/gh-pages` commits, and writes nothing to the bucket.
Compare its counts with today's page, then run it again without `--dry-run`. The placements come
from the build's own call (`performance_pages.merged_ledger`), which reads the checkout's ledger
directory and HEAD's history, so both modes refuse, after the fetch and before gathering, unless
HEAD is exactly `origin/main` and no tracked file of `quality/replay-ledger/` differs from HEAD
(the refusal names both commits). Untracked row files are the data and do not count; a checkout
ahead of or behind main does.

```bash
aws login --region us-east-1 --profile glitchygames
env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION direnv exec . \
  uv run python -m scripts.migrate_performance_rows --dry-run --worktree PATH [--worktree PATH ...]
env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION direnv exec . \
  uv run python -m scripts.migrate_performance_rows --worktree PATH [--worktree PATH ...]
```

- It checks the account first, then fetches `origin/main` and `origin/gh-pages` and prints their
  commits. A `--worktree` that is not a checkout of this repository with a ledger directory is
  refused by name before anything is uploaded.
- It ends with `verified` and exits 0, or with `not verified` and a non-zero exit: every object's
  SHA-256 must equal its source's and each prefix's object count its source count. **Run it
  before any Raspberry Pi uploads a row** (the `--help` says so too): a bucket that already holds
  other rows under a prefix is "not verified", and the message names the extra (and missing) keys
  so a stray upload is easy to see.
- A row file that cannot be read, or a row that cannot be keyed, is listed as skipped with its
  path, and **a skipped entry or a conflict stops the real run before anything is written** (the
  manifest is permanent, so a row left out now could never be placed): fix or remove the file and
  run again.
- Verification checks only the prefixes this run had sources for: a machine prefix the bucket
  holds but this run has no rows for is not looked at.

### Deploying and serving the docs from the bucket (after the cutover, Task 6)

Until the cutover the docs build reads rows from git history, as before, and none of this runs.
Once `ROW_SOURCE` in `scripts/generate_performance_graphs.py` is `RowSource.BUCKET`:

- `nox -s docs-deploy` measures nothing and clears nothing (the rows are already in the bucket).
  It fetches `gh-pages`, syncs the rows and the placements manifest into `.cache/performance-rows/`,
  runs `performance_store check-published`, builds, runs `performance_store check-no-account`
  over the built site, and only then pushes.
- `check-published` is the data-loss check: every row of the ledger published on `gh-pages` must
  be in the synced copy (compared by the row's identity, with moved recordings at their new
  path), or the deploy stops and names how many are missing and the first few. A published ledger
  that is missing or empty is refused too (`git fetch origin gh-pages`). Only a hand-run deploy
  that removed rows on purpose passes `nox -s docs-deploy -- --allow-fewer-rows`, which turns the
  problems into a warning (never the missing ledger).
- `check-no-account` searches tracked files and the built site for the AWS account number and
  prints file names only, never the number.
- On CircleCI the sync signs in as the read role by OIDC: the job needs `PERFORMANCE_READ_ROLE_ARN`
  (and CircleCI's own `CIRCLE_OIDC_TOKEN_V2`); a deploy with it unset stops and says so. Locally it
  uses the `glitchygames` AWS profile (`aws login --region us-east-1 --profile glitchygames`).
- A page built from the bucket refuses to go on when the synced copy holds rows but no
  placements manifest, or when the manifest has a line that is not a placement line or names a key
  twice (a missing manifest would silently drop every row that is off main or names no commit).
- `nox -s docs-serve` tries the sync, never fails on it, and logs the age of the synced copy, or
  "no synced copy" when it serves the placeholder (the explorer shows that nothing was synced).
- Each page says what it was built from (how many measurements, when the newest was measured)
  and names each machine that lacks measurements for main's tip.

## What logging costs

A benchmark rebaselines every golden replay and bundled demo headless three times, through the
same child command `glitchygames measure` runs: at `--log-level warning` (the replay tools' level
and a game's default: logging off), at `--log-level info` (what a bug report asks a player to run
with) and at `--log-level debug` (everything on). It is not part of the test run (`nox -s test`;
it takes under a minute), but CI runs it with the other benchmarks in the macOS job's
`nox -s performance-test`, where a failed rebaseline fails the job. Run it alone with

```bash
uv run pytest tests/benchmarks/test_logging_cost.py -o addopts= -p no:xdist --benchmark-only --dummy-only
```

or with every other benchmark in `nox -s performance-test`. It prints two tables and writes them
to `test-results/logging-cost.md`:

1. **Top loggers by volume at `debug`, per recording**: each recording's five chattiest
   loggers, with their records per frame, record count and share of all the records. A logger
   far ahead of the others (tens of records a frame) is where logging needs cleaning up: a
   `log.debug` inside a per-frame or per-sprite loop.
2. **Logging cost**: per recording, the mean processing time per frame at each level and the
   change of `info` and of `debug` against `warning`, the medians, each run's peak resident
   memory, the records per frame at each level and how much output `info` and `debug` wrote.
   The processing times are the engine's own per-frame measurements (what the performance
   graphs above plot), so the change is the time logging adds to each frame's work. Times
   compare only on one machine and between runs of the same table. The peak memory is the
   replaying child's (`n/a` on Windows), and its output goes to a file, so a large difference
   there means the game keeps records in memory.

On one Mac (2026-10-28) `info` cost every recording within 1% of `warning` (0.08 to 0.33 records
a frame), while `debug` doubled PaddleSlap's processing time per frame (about 10 records a
frame) and added 15% to Brave Adventurer's papyrus golden (about 33).

At `warning` no recording should emit an INFO or DEBUG record (the startup options block is one
CRITICAL record a run): a logger that does has a level set behind the command line's back
(BUGS.md #236), which `tests/replay/test_replays_log_quietly.py`
and `tests/test_logger_levels_at_import.py` fail on in the ordinary test run.

## What demo players cost

A benchmark measures what an Arcade's tiles cost, with the real bundled demos: ten
`DemoPlayer`s sharing one 11 ms budget per 60 Hz Arcade frame, a loop's build for each bundled
demo (cold and warm) and the ten posters' fast-forward. Like the logging benchmark it runs only
under `--benchmark-only` (it skips otherwise), so CI runs it in `nox -s performance-test`. Run it
alone with

```bash
uv run pytest tests/benchmarks/test_demo_player_benchmarks.py -o addopts= -p no:xdist --benchmark-only --dummy-only
```

It prints each demo's builds, each player's frames, loops and effective speed, and the Arcade
frames the posters took. The numbers of the first run (2026-11-20) are in the engine context
page's [Performance](../architecture/engine_context.md#performance) section; its table's
ten-player row is checked against the 11 ms budget in the normal test run.

## Browser audio and main-thread load

The browser's pygame feeds the audio device from the page's main thread, so a busy main thread
stalls the audio (a cut or crackling sound), and a game whose frames cost most of a 16.7 ms
slot leaves the sound nothing to work in. Two tools measure it, both in `scripts/`:

- `scripts/measure_browser_frames.py` times the game's own frames from inside the page (the
  frame-phase probe, `scripts/frame_phase_probe.py`; `--blit-timing` there, and the browser
  probe's `--frame-probe --blit-timing`, add each blit by size and per-pixel alpha).
- `scripts/browser_probe.py` drives a page in Chrome as a player does and records what the
  *browser* does around it: audio-callback gaps (and whether a sound was playing through each),
  start-up stalls after the click, long tasks, the main thread's busy share, every Chrome
  process's CPU, an optional Chrome trace.

```bash
uv run python -m scripts.browser_probe run zombies-aint-my-neighbors --label before --headed
uv run python -m scripts.browser_probe run mr-muncher --serve ../other-checkout/build/browser \
    --label after --headed
uv run python -m scripts.browser_probe run brave-adventurer --site https://play.glitchy.games/games \
    --press-download-key --headed          # the deployed site
uv run python -m scripts.browser_probe startup build/browser-probe/*.json   # stalls after the click
uv run python -m scripts.browser_probe compare before.json after.json
uv run python -m scripts.browser_probe summary build/browser-probe/mr-muncher-after.json
uv run python -m scripts.browser_probe trace build/browser-probe/trace.json  # with run --trace
```

`run --help` lists every option. A run loads the page (a bundle built here by default, a built
folder of `GAME/` bundles with `--serve`, or a deployed site with `--site`), clicks the start
overlay, waits `--settle` seconds (the game's start-up: fonts, sound compiles, the power-on),
presses Space and Enter, then plays `--seconds` of the `play` phase and `--debug-panels` more
phases with the debug overlay's panels. Reports are `build/browser-probe/GAME-LABEL.json`
(`contract_version` 1; `scripts/browser_probe_report.py` says what each number means). Notes:

- Use `--headed`. A headless Chrome schedules differently; audio stalls under main-thread load
  are what this measures. A loaded machine stalls its browser too: the report records the load
  average before and after, so compare runs made at similar load and repeat a surprising one.
- A first visit to a game whose fonts are not bundled shows the font loader's download prompt:
  `--press-download-key` answers it (with `--frame-probe` the prompt is answered by itself).
- A game that plays through an AudioWorklet instead of a script processor shows no audio data.
- The frame probe's own report (`--frame-probe`) comes with the run's scene and edition fields
  where `measure_browser_frames.py` records them (its report's `environment`).
- With `--frame-probe` the probe measures one scene's frames: a game that opens on a title or
  launcher screen needs its play scene named (`--scene CLASS_NAME`; Brave Adventurer's Classic
  game and Zombies already have a default), or the window closes on the title screen before the
  play phase and no blit is timed. `--screenshots` saves each phase's last screen beside the
  report, to check what was on screen while it was measured.
- Compare main-thread busy percentages only between runs that agree on the report's `Window:`
  line and its `Machine speed` line (the time of one fixed JavaScript loop, before the click and
  after the run). The same game on the same deployed site read 80% busy in one hour and 43% in
  another (2026-12-29); the window, the browser, the page and the load average (up to 252 on 16
  cores) did not explain it, so a run made in a slower machine state is only comparable with
  another made in it. Alternate the two builds being compared, back to back.
