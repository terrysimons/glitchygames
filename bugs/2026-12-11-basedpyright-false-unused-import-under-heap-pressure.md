# basedpyright Reported a False Unused Import Under Heap Pressure

- **Description**: CI's `nox -s static-analysis` failed now and then with
  `tests/test_ansible_ai_service.py:11:8 - error: Import "importlib.util" is not accessed
  (reportUnusedImport)`, on an import the file does use. Seen three times (twice on #346, then
  #347 on `00147bb`, job 75512a1a, step 110); a plain rerun passed. Local gates never showed it.
- **Status**: Fixed (2026-12-11, branch `fix/basedpyright-enough-heap`).
- **Priority**: High. The type-check gate's verdict depended on the machine's memory: a green
  local gate said nothing about CI, CI failed at random, and a run that emptied its caches may
  also have missed real errors (unverified, below).
- **Root Cause**: basedpyright (1.40.2, pyright 1.1.414, on Node 24.19.0 from
  nodejs-wheel-binaries) empties its caches when the used Node heap passes 90% of
  `heap_size_limit` (`Program._handleMemoryHighUsage` calls `CacheManager.emptyCache()`, which
  drops every file's parse and bind information). It runs before each file is checked and also in
  the middle of a check, when `_lookUpImport` needs a file bound again; resolving a dotted
  submodule import (`import importlib.util`) takes that path. An emptying at the wrong moment
  loses the file's "symbol accessed" marks, and the import is reported unused. Node sizes its heap
  from the machine's memory: CI's checks-linux runs on `resource_class: large` (4 cores, 8 GiB),
  where Node 24 in a `--memory 8g` container reports `heap_size_limit` = 2240 MB; a local Mac gets
  4288 MB. The project needs about 3.4 GB (peak used heap 3373 MB at the 4288 MB default), so CI
  emptied the cache many times in every run and local runs never did.
- **Evidence** (macOS, main `9eaeab2d9`, the whole project as the session checks it,
  single-threaded as CI runs it):

  | Heap (`--max-old-space-size`) | Runs | Failed | Cache emptyings per run |
  | --- | --- | --- | --- |
  | default (limit 4288 MB) | 6 | 0 | 0 |
  | 3072 | 2 | 0 | 10, 13 |
  | 2048 (limit 2240 MB, as CI) | 6 | 2 | 9, 17, 11, 12, 5, 13 |
  | 1536 | 2 | 0, plus 1 crash | 15, 7 (`JavaScript heap out of memory`, exit 250) |

  Both 2048 MB failures: `tests/test_import_load_probe.py:11:8 "importlib.util" is not accessed`,
  the same rule on the same kind of import as CI's. Lines as basedpyright prints them with
  `--verbose`: `Emptying type cache to avoid heap overflow. Used 1951MB out of 2240MB.` At
  `--threads 4` and 2048 MB, 0 emptyings in 2 runs (the heap is shared out across workers).

  After the fix (branch `fix/basedpyright-enough-heap`): with `--max-old-space-size=6144`
  (`heap_size_limit` = 6336 MB) the run passed with 0 emptyings, peak used heap 3937 MB; the
  control run at 2048 MB emptied 10 times (so the check is not vacuous), and that run's output fed
  through the session's check fails it.
- **Fix**: `noxfile._static_analysis_basedpyright`, the one path the `static-analysis` sessions,
  the pre-push hook and CircleCI's checks-linux (`nox-static-analysis` step) share, runs
  basedpyright with `--verbose` and `NODE_OPTIONS=--max-old-space-size=6144`
  (`BASEDPYRIGHT_HEAP_MEGABYTES`), added after any NODE_OPTIONS already set so it wins. 6144
  covers the peak with room and fits CI's 8 GiB (the job's other steps have finished by then), so
  every machine checks with the same heap. The output is printed once basedpyright finishes.
- **Test gap**: Nothing checked that the type-check gate ran with enough heap, and no step reported
  or failed on "Emptying type cache"; the session was tested only through the hook's command line.
- **Defect class**: a static-analysis verdict must not depend on the machine's memory size or on
  garbage-collector timing.
- **Invariant**: the session fails whenever basedpyright's output contains "Emptying type cache"
  (`BASEDPYRIGHT_CACHE_EMPTIED_MARKER`), whatever basedpyright's own verdict, naming the heap as
  the cause and what to raise; otherwise it fails exactly when basedpyright does. Tests in
  `tests/test_ci_config.py`: `test_basedpyright_runs_verbose_with_a_fixed_heap`,
  `test_basedpyright_keeps_the_callers_node_options`,
  `test_a_clean_basedpyright_run_passes_and_shows_its_output`,
  `test_a_basedpyright_run_that_emptied_its_cache_fails`,
  `test_a_failing_basedpyright_run_that_emptied_its_cache_names_the_heap`,
  `test_a_failing_basedpyright_run_without_an_emptying_fails_as_before` (all six failed before
  the fix).
- **Files**: `noxfile.py`, `tests/test_ci_config.py`, `README.md`, `plans/future-work.md`.
- **Siblings (swept)**: every `reportUnused*` report in every checked file was exposed; dotted
  submodule imports most (84 files in src/, tests/, scripts/ and browser/ have `import a.b` with no
  alias: `importlib.util` 35, `importlib.metadata` 21, `pygame.freetype` 15, `importlib.resources`
  4, `importlib.machinery` 3). Covered by the invariant, as is the out-of-memory edge (CI was about
  700 MB above it). Not checked: other Node-based tools in the gates.
- **Unverified**: CI's real heap limit (2240 MB is Node 24 measured in Docker with an 8 GiB limit,
  not read from a CI log); whether an emptying also drops real errors (false passes); the exact
  place inside basedpyright where the mark is lost; whether 6144 MB fits CI's container alongside
  what else runs then (the first CI run on this branch will show it). Running `basedpyright`
  directly (not through nox) still uses Node's default heap.
- **Upstream**: not reported yet (plans/future-work.md, "Upstream issues to file").
