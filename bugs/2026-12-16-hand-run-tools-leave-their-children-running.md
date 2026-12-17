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

- **Limits**: a watcher and then its tool both killed leave the child. So does a tool killed on Windows in
  the instant between the child's start and its joining the job. A program that leaves its process group
  is not stopped. On macOS a process forked during the last SIGKILL can be missed
  ([its record](2026-11-20-killpg-misses-a-process-forked-during-it-on-macos.md)).
- **Not fixed**: Ctrl-C while Chrome has not yet said where it listens is slow to end the browser
  measurement, and so is its time limit. Chrome is stopped when the tool does end. A to-do in
  `plans/future-work.md`.
- **Test gap**: no test killed a tool, only its child.
- **Tests**: a killed tool leaves nothing: `tests/test_mirror_measurements.py`,
  `tests/test_ai_model_comparison.py`, `tests/test_measure_browser_frames.py` and
  `tests/test_ansible_ai_service.py`, each failing before the fix. The mechanism:
  `TestAChildThatEndsWithThisProcess` in `tests/test_process.py`, `tests/test_child_watcher.py` and
  `tests/test_windows_job.py`.
- **Invariant**: every long-lived child ends when its parent has ended, however the parent ended.
- **Sweep**: the other `start_command` children end without it: the onion skin's replay
  (`replay/tools/compare.py`), the paired workers (`scripts/ai_behaviour/paired.py`) and the pytest runs
  and shell groups of three `scripts/reproduce_*.py`. Read, not run. Not settled: ssh in
  `scripts/measure_on_raspberry_pi.py`.
- **Related**: [a killed Bitmappy leaves its AI worker
  running](2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md), whose sweep found these.
- **Reporter**: that sweep
- **Date Reported**: 2026-12-16
- **Files**: `src/glitchygames/process.py`, `src/glitchygames/child_watcher.py`,
  `src/glitchygames/windows_job.py`, and the four tools
