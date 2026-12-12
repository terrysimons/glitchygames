# The AI Link's Stop Reported STOPPED With Its Thread Still Running

- **Description**: `tests/engine/test_engine_ai_connection.py::test_a_service_that_never_answers_leaves_the_game_running`
  failed once in a pre-push gate's native (cocoa) run under heavy load (16 workers, load about
  140): `installed.exists()` was False, so the stand-in control script had not written its calls
  file by the time `engine.start()` returned. The same test's `engine.ai_link.state is
  LinkState.STOPPED` passed, because `AiLink.stop()` set `STOPPED` whether or not its thread had
  ended. A sibling, `tests/test_ai_link.py::test_a_round_trip_completes`, failed in another loaded
  gate (wrappers branch, `test-random` seed 245313135): its 10 s wait ran out.
- **Status**: Fixed (2026-12-11, `fix/ai-link-stop-waits-for-its-thread`).
- **Priority**: Medium: a flaky gate test, and a product defect behind it (the link said it had
  stopped while its thread could still start the AI service for a game that had gone).
- **Root Cause**: `GameEngine._build_game` starts the link's thread, whose first act is a blocking
  `process.run_command([ai-service.sh, 'start'])`. The test's scene quit after 30 frames (about
  0.25 s), and the teardown's `AiLink.stop()` set `_stopping`, joined for at most
  `STOP_JOIN_SECONDS` (1 s), then set `state = STOPPED` unconditionally. Nothing ordered "the
  control script has run" before the assertion except that 1 s join: the test asserted a side
  effect of work on another thread behind a frame count and a wall-clock bound. Under load a
  trivial `/bin/sh` took more than about 1.3 s from the link's start to its write; the join gave
  up silently, the state said `STOPPED`, and the thread went on to launch the script after the
  game had gone. The test's guards saw nothing: the late child was forked after the child-process
  watch window, and the thread ended inside the leaked-thread guard's 0.5 s grace.
- **Evidence**: `.ledger/briefs/evidence-2026-12-11-ai-connection-cocoa/` (gitignored, on the
  owner's Mac): the failing run's junit and log (`nox/cocoa/`), and the other gate's failures
  (`wrappers-push2-test-random-failures.txt`). The triage report,
  `.ledger/briefs/item-ai-connection-flake-triage-report.md`, has the instrumented timelines
  (`scripts/triage_ai_link_timing.py`): a child's launch-to-write cost 0.016-0.020 s at load 30
  and 0.115-0.200 s at load 90-105; with 1.5 s injected before the launch the test failed exactly
  as recorded (join timed out at 1.355 s with the thread alive in `Popen._execute_child`, no calls
  file at `engine.start()`'s return), and with 0.9 s it passed. Serial runs (20 cocoa, 20 dummy,
  load 90-105) never failed; the rate under the gate's parallel load is unmeasured.
- **Fix**:
  - `AiLink.state` is a property: `STOPPED` only once the thread has ended (or never started).
    `stop()` sets the new `LinkState.STOPPING` at once, under a lock, and waits
    `STOP_JOIN_SECONDS` as before; a thread still running then logs a warning and the link stays
    `STOPPING` until it ends, when the state reads `STOPPED` by itself. A state the thread reports
    after the stop (`UNAVAILABLE`, `RECONNECTING`, ...) is dropped. Only `stop()` reports
    `STOPPING` or `STOPPED` (the setter refuses both), and a stopped link never starts again.
    `ai_link.py`'s docstring rule 7.
  - Decision on a stop whose wait runs out: it is not waited for again and its control script is
    not killed. The engine's teardown has no later point to wait at (the thread is a daemon and
    dies with the process), and killing `ai-service.sh start` midway could leave the service half
    started. Once stopping, the thread reports no new state and starts nothing new, but a step
    already under way finishes.
  - The thread checks `_stopping` before it launches the control script: a stop that comes before
    the thread reaches its launch means the script never runs. A launch already under way at the
    stop (the recorded case: a fork slowed by load) still completes after the game has gone, so
    the triage's item 4.2 is narrowed, not removed: what the real service does when started with no
    session ever opening is a product to-do in `plans/future-work.md`. A lock held across the
    launch would close it, but would make `stop()` wait up to the script's 60 s timeout.
  - The test quits when `engine.ai_link.state` reaches `RECONNECTING`, reached only after the
    control script returned success and a connection was refused (`_hold_session`). Connects are
    refused at once (a real refused connect takes seconds on Windows, CI job 4022). Its frame limit
    is a hang backstop (`WAIT_SECONDS` of frames, about 60 s), failing as "hung". It then asserts
    the calls file holds `start`.
  - In the AI test files a link's stop waits for its thread up to `WAIT_SECONDS` (an autouse
    fixture): there the product's 1 s wait would be a wall-clock deadline failing as a wrong result
    (`STOPPING` where `STOPPED` is asserted).
- **Test gap**: nothing tested the link when `stop()` comes before its thread's work is done: a
  join that times out, a thread outliving `stop()`, a control script launched after the game has
  gone. The suite only exercised the case where the 1 s join was enough.
- **Invariant**:
  - `tests/test_ai_link.py::test_stop_never_reports_stopped_while_its_thread_runs`: the stand-in
    control script holds the thread (`waits_for`), `STOP_JOIN_SECONDS` is 0; after `stop()` the
    thread is alive and the state is `STOPPING` with a warning; released and joined, `STOPPED`.
    Failed before the fix: `assert <LinkState.STOPPED> is not <LinkState.STOPPED>`.
  - `test_a_stop_before_the_control_script_runs_means_it_never_runs`: `stop()`, then the thread's
    work run directly: no calls file. Failed before the fix: the calls file existed.
  - `test_nothing_replaces_stopping_once_a_stop_is_asked`.
  - `test_a_stopped_link_never_starts_again`, `test_only_stop_reports_stopping_or_stopped`.
  - The class guard, `tests/leaked_state_guard.py` (`WAITED_FOR_THREAD_NAMES`, holding
    `ai_link.THREAD_NAME`): an AI link thread still running when a test ends is waited for until it
    ends, so it never reaches the next test, and fails the test only if it is still running after
    `HANG_BACKSTOP_SECONDS` (90 s: longer than any one step of the thread, the control script's
    60 s timeout being the longest), told as hung with every thread's stack. It is ordered by the
    thread's end, not a deadline. A first version gave the thread no grace at all, which made the
    1 s stop wait a pass/fail deadline, the very class this record is about (the review of
    2026-12-11). That the link never says `STOPPED` with its thread alive is held by construction
    and by the tests above, not by the guard. Proven in `tests/test_leaked_state_guard.py`: a
    pytester run planting an `ai-link` thread that never ends is told as hung; stand-in threads
    show the AI link thread waited for up to the backstop while another thread gets the grace, and
    one that never ends told as hung with the stacks. All three fail with the name set emptied.
- **Files**: `src/glitchygames/ai_link.py`, `tests/test_ai_link.py`,
  `tests/engine/test_engine_ai_connection.py`, `tests/leaked_state_guard.py`,
  `tests/test_leaked_state_guard.py`, `scripts/triage_ai_link_timing.py`,
  `docs/architecture/playback/testing.md`, `plans/future-work.md`.
- **Defect class and sweep**: Property: an assertion about the result of asynchronous work is
  ordered after that work by an event the work signals (a state, a message, a reaped child), never
  by a frame count or a wall-clock deadline; a deadline is only a hang backstop, and reaching it
  says "hung". Siblings (from the triage's sweep):
  - Covered here: `test_a_service_that_never_answers_leaves_the_game_running` (quits on
    `RECONNECTING`); `test_typing_in_the_console_reaches_neither_the_game_nor_the_recording` (it
    quit after 12 frames with the script possibly still running: its link's thread is now not
    started, as the console's typing never reads it, which also keeps its frames fixed, so they are
    still compared between drivers); `tests/test_ai_link.py`'s `wait_until` (every use): each waits
    on the link's own state, with `WAIT_SECONDS` raised from 10 s to a 60 s hang backstop that
    fails as "hung"; the session-closed and thread-join waits in both files say "hung" too.
    `test_a_proposal_reaches_the_scene...` and `test_a_run_with_ai_replays_exactly...` already
    quit on the AI's key.
  - Partly: `test_a_round_trip_completes`: its bound is now the 60 s backstop that says "hung",
    but it still polls `round_trips`, for which the link signals no event (to-do).
  - Uncovered (to-dos in `plans/future-work.md`): `tests/test_ai_link.py::
    test_a_refusal_stops_the_link_for_good` asserts no second session after a 0.1 s sleep;
    `tests/test_ai_console.py`'s `wait_for`, `wait_until_the_request_reached`, `wait_for_input` and
    four inline 10 s deadlines (lines 847, 929, 1046, 1506 at this fix) fail as a wrong result;
    `tests/events/test_voice.py` (`loop_started.wait(timeout=2)`, `stop_listening_event.wait(
    timeout=2)`) and `src/apps/bitmappy/tests/test_bitmappy_voice.py` (`stop_listening_event.wait(
    timeout=2)`) assert on a real thread within 2 s. Not touched: the ansible
    `test_run_llama_server_reads_a_named_config_folder...` 60 s timeout, whose cause is open
    (triage report section 6).
  - Engine threads: only the AI link's stop waits for its thread, so only it is in
    `WAITED_FOR_THREAD_NAMES`. The AI console's `ai-console` threads are never waited on by design
    (`AiConsole.stop`), and the voice, voice-assistant and controller-audio threads are unnamed.
- **Reporter**: Claude
- **Date Reported**: 2026-12-11
