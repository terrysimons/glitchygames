# Browser tools read the load average Windows lacks

**Found:** 2026-12-29, Bundle 12's CI (#440), Windows job 9315: 4 tests failed, every other job
passed.

**What happened:** three browser measuring tools added in Bundle 12 record how loaded the machine
was by calling `os.getloadavg()` directly: `scripts/measure_browser_frames.py` (before and after
a run), `scripts/measure_browser_sprite_cache.py` (each visit) and `scripts/browser_probe.py`
(before and after a run). Windows has no `os.getloadavg`, so each tool crashed there with
`AttributeError`, and its tests failed: two of `TestMainRecordsTheMeasuredRun` (whose patch of
`os.getloadavg` could not find the attribute) and two sprite-cache visit tests.

**Test gap:** the tests ran the tools on macOS and Linux locally; only CI's Windows job runs them
where the attribute is missing, and the measured-run tests patched the very call that was missing,
so they never asked what the tool does without it.

**Defect class:** a POSIX-only call (`os.getloadavg`) made unguarded in code that runs on every
platform. The repository already guarded it three different ways (`hasattr` and NaN in
`scripts/benchmark_sprite_cache.py`, a `win32` check and None in `scripts/triage_ai_link_timing.py`,
and nothing in the three new tools).

**Fix (the owner, 2026-12-29: "One shared helper + guard"):** `scripts/machine_load.py` is the one
place that asks: `load_averages()` and `one_minute_load()` answer None on Windows, and
`format_load()` writes "n/a" for a report line. Every caller uses it, the reports record None
there, and the tests patch the helper. `tests/test_machine_load.py` fails any tracked Python file
other than the helper that reads `os.getloadavg` (with a planted-read check of the scan).

**Sweep:** `git grep getloadavg` over the repository: the five call sites above and the two older
scripts, all moved to the helper. Not swept: other POSIX-only calls (`os.killpg`, `signal.SIGHUP`,
`fcntl`); those have their own guards (`process.stop_command`, the signal tests).
