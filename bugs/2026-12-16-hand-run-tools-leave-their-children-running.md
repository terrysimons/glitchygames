# Hand-Run Tools Leave Their Children Running

- **Description**: killing one of four hand-run tools, or closing its terminal, leaves the program it
  started running, with nothing to stop it but the user.
- **Status**: Fixed (2026-12-16). Run on macOS and, for the mechanism alone, in a Linux container. The
  Windows half has not run on Windows yet: its tests there are CI's.
- **Priority**: Low. It takes a kill, but what is left is heavy: a replay going for ever at full speed, a
  model held in memory, or Chrome.
- **Reproduction**: 2026-12-16, macOS, Python 3.15.1. Each tool's own code ran as the foreground job of
  a terminal, with a harmless program in place of its child:

  | Tool and its child | Ctrl-C | SIGTERM, SIGHUP, SIGKILL | Terminal closed |
  | --- | --- | --- | --- |
  | `scripts/mirror_measurements/live_stream_cost.py`: the clone | left, in its first second | left | left |
  | `scripts/ai_model_comparison.py`: llama-server | stopped | left | left |
  | `scripts/measure_browser_frames.py`: Chrome | see below | left | left |
  | `ansible/roles/ai_service/files/smoke_test.py`: llama-server | stopped | left | ended |

  The smoke test's server shared its terminal's foreground group, so closing the terminal ended it too.
- **Root Cause**: each tool stops its child in a `finally`. SIGKILL runs none, and nor do SIGTERM and
  SIGHUP, whose default action ends Python at once. The child is in a session of its own, so the
  terminal's own signal does not reach it.
  - The clone was also left by Ctrl-C in its first second: the wait for it to start was outside the `try`.
- **Solution**: `StartOptions(ends_with_this_process=True)` for `process.start_command`
  (`process.WatchedChild`, whose docstring says why it is safe). The child is still the tool's own, with
  its own pid, status and pipes.
  - **macOS and Linux**: a small watcher (`glitchygames/child_watcher.py`) starts first. It leads the
    process group the child is started in, and holds a pipe only the tool writes. The system closes the
    pipe when the tool ends, however it ends, and the watcher stops the group. It is in the group it
    signals, so the group's id can't be another's. A watcher that dies stops nothing.
  - `stop_command` returns only once the child has ended: one that left the group is signalled itself,
    and one that can't be killed is an error. The review found that it could wait for ever on the first,
    and return with the child running when the watcher had died and been reaped.
  - **Windows**: a job object that only the tool holds (`glitchygames/windows_job.py`). Windows ends the
    job's processes when the tool ends.
  - The smoke test runs where the engine is not installed, so it holds the smallest copy of the watcher.
- **Compared**:

  | Way | macOS | Linux | Windows | SIGKILL |
  | --- | --- | --- | --- | --- |
  | A watcher holding a pipe (chosen) | yes | yes | no process groups to stop | yes |
  | SIGTERM and SIGHUP turned into an orderly exit | yes | yes | no such signals | no |
  | Linux's parent-death signal | no | yes, the child alone; it follows the starting thread, and needs code run between fork and exec | no | yes |
  | A Windows job object (chosen there) | no | no | yes | yes |

- **Limits** of what a killed tool leaves:
  - A watcher killed, and then its tool, leave the child.
  - A program that leaves its process group runs on.
  - A tool that forks without exec shares the pipe, so the child runs until that fork has ended too. None of
    the four does.
  - On macOS a process forked during the last SIGKILL can be missed
    ([its record](2026-11-20-killpg-misses-a-process-forked-during-it-on-macos.md)).
  - On Windows the child joins its job just after it starts. A tool killed in that instant leaves the child,
    and what the child started by then is never in the job. Windows can start a process suspended, but
    `subprocess` gives no way to resume it.
- **Not fixed**: Ctrl-C while Chrome has not yet said where it listens is slow to end the browser
  measurement, and so is its time limit. Chrome is stopped when the tool does end. A to-do in
  `plans/future-work.md`.
- **Test gap**: no test killed a tool, only its child.
- **Tests**: a killed tool leaves nothing: `tests/test_mirror_measurements.py`,
  `tests/test_ai_model_comparison.py`, `tests/test_measure_browser_frames.py` and
  `tests/test_ansible_ai_service.py`, each failing before the fix. The mechanism:
  `TestAChildThatEndsWithThisProcess` in `tests/test_process.py`, `tests/test_child_watcher.py` (both
  copies of the watcher) and `tests/test_windows_job.py`.
- **Invariant**: every long-lived child ends when its parent has ended, however the parent ended. The
  guard: `tests/test_child_launches_go_through_process.py` refuses a `start_command` without the option,
  unless it is one of the five below, each listed with its reason.
- **Sweep**: the other `start_command` children end without it: the onion skin's replay
  (`replay/tools/compare.py`), the paired workers (`scripts/ai_behaviour/paired.py`) and the pytest runs
  and shell groups of three `scripts/reproduce_*.py`. Read, not run. Not settled: ssh in
  `scripts/measure_on_raspberry_pi.py`.
- **A test of the fix that depended on its launcher** (2026-12-17, PR #408's first macOS run, CircleCI
  job 8425): `test_it_ends_when_its_starter_is_stopped[SIGHUP]` timed out after 60 s, waiting for the
  child's end. Linux passed it.
  - Cause: `start_command` passes an ignored SIGHUP on to its child on purpose (`nohup`; a test locks that
    in), so a run that inherits SIGHUP ignored starts a starter that ignores the test's SIGHUP. The
    starter never ends, so neither does its watcher's pipe or its child. The product is right: a tool run
    under `nohup` is meant to survive a hangup, and its child with it.
  - Evidence: launched with SIGHUP ignored, the test failed in 60.35 s at the same line. Instrumented, the
    starter was still running 15 s after the signal, the watcher still waiting, and the child and
    grandchild in its group. With SIGHUP at its default it was clean 100 of 100 runs alone and 150 of 150
    beside a two-worker run. Not shown: that the CI machine's run started with SIGHUP ignored. Its next log
    says, through the note below.
  - Test gap: the test assumed its starter's SIGHUP was at its default, and never checked how the starter
    ended, so a starter that lived on showed as a child's 60 s timeout.
  - Fix: the starter puts SIGHUP at its default itself, and the test asserts the starter ended by the
    signal sent (its return code) before it waits for the child. Launched with SIGHUP ignored, the test
    failed in 20.8 s with "the starter did not end by SIGHUP" before, and passed after. The run notes at its
    start how it inherited SIGHUP, as information only (`tests/inherited_signals_guard.py`).
  - Sweep: no other test ends a child with a signal that `start_command` does not reset (SIGINT, SIGTERM) or
    that cannot be ignored (SIGKILL).
- **Related**: [a killed Bitmappy leaves its AI worker
  running](2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md), whose sweep found these.
- **Reporter**: that sweep
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/process.py`, `src/glitchygames/child_watcher.py`,
  `src/glitchygames/windows_job.py`, and the four tools; for the test that depended on its launcher,
  `tests/test_process.py`, `tests/inherited_signals_guard.py` and `tests/harness.py`
