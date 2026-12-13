# The AI Service's Models Stay Loaded When No Session Ever Opens

- **Description**: A game that quits while its link's `ai-service.sh start` is under way (a fork
  slowed by load) still gets the service started, and no session ever opens. The service only
  stops its models after a session has opened and then closed, so the models stay loaded until
  someone stops them (the weights sleep after 30 minutes idle, `--sleep-idle-seconds`; the
  processes and the agents stay).
- **Status**: Fixed (2026-12-12, `fix/ai-link-launch-after-quit`).
- **Priority**: Medium: about 5.9 GB of resident memory (bonsai 2b and qwen 0.6b, the choice on a
  128 GB Mac) held until some later game connects and leaves, or someone runs `ai-service.sh stop`.
- **Root Cause**: `SessionTracker` (`services/ai-service/src/glitchygames_ai_service/sessions.py`)
  scheduled its shutdown only in `closed()`. Nothing else in the service unloads models (no idle
  timer). The link checks its stop once before the launch, and a launch already under way finishes
  (rule 7 of `ai_link.py`), so a start with no session was a state the service never left.
- **Evidence**: Measured on the real service 2026-12-12 (report:
  `.ledger/briefs/item-ai-link-launch-after-quit-report.md`): `ai-service.sh start` with no
  session, sampled every 25 s for 175 s (grace is 30 s): three launchd agents up, models' resident
  memory 5856-5967 MB at every sample, no unload; stopped by hand after.
- **Fix**: `SessionTracker` counts two kinds of claim, sessions and REST requests in flight
  (`RequestSlots.take`/`release` tell it), and while any is held no shutdown is pending or fires.
  The last claim ending starts the one wait: the 30 s grace if a session closed since the models
  were last idle, else `UNCLAIMED_MODELS_SECONDS = 120.0` (`settings.py`,
  `Settings.unclaimed_models_seconds`, `ai_service_unclaimed_models_seconds` in the Ansible role,
  `service.json`). A request in flight when the last session closes holds the models, and the
  grace starts when that request ends: the game has gone, so the models are owed the grace, not the
  longer window. The service polls its models (`readiness_poll_seconds`, 5 s, internal;
  `watch_readiness`) and reads them as a set (`models_overall_state`): settled when some model
  answers and none is loading, stopped when all are, loading otherwise. Only a settled set arms
  the window (a slow first load doesn't count), only all-stopped cancels a wait, and a set that
  stays unsettled for `LOADING_CAP_SECONDS` (600 s of elapsed time from the first loading reading,
  internal; an estimate with a wide margin, not a measured load) is taken as settled, so a model
  that never finishes can't keep the others from being stopped. A crash-looping model reads
  stopped between restarts on Linux (`RestartSec` 10 s), so the others settle at once; on macOS a
  model that crashed after more than 10 s of loading is respawned at once (`ThrottleInterval` only
  spaces spawns), reads loading throughout, and only the cap ends the others' wait. A start after an unload arms it again, and models a failed stop left running are stopped at the next window (the stop script's
  exit status is logged). One wait at most is pending, by construction (`_schedule` cancels the
  one before); a stop script already running is left to finish once. The watcher survives a failed
  check and is awaited at the end. Review round 1 (owner decisions) added the request claims after
  the first version counted sessions only, which would have stopped the models 120 s after
  readiness under a REST-only client's request.
  Rejected: the link stopping the service itself after a late launch (it cannot know whether
  another game has claimed the models since), and a lock across the launch (a stop would wait up
  to the script's 60 s). `ai_link.py` rules 6 and 7, `plans/lucid-circuit.md` and
  `plans/lucid-circuit-1-local-service.md` say so.
- **Test gap**: nothing tested the service's shutdown for a start no session followed; the tests
  covered open-then-close only, and the link's tests used a fake service that never counted
  sessions.
- **Invariant**: Every start of the models is followed by a claim (a session or a request) or by a
  stop, no claim is ever stopped under, and every claim taken is given back (`take` has a
  `release`, whatever becomes of the request or its response). Tests in
  `services/ai-service/tests/test_session.py` (time driven by a manual sleep):
  - A model-based test (`ModelOfTheRules`, every sequence of four events over opened, closed,
    request started, request ended, ready, stopped, loading and time, plus 300 fixed-seed sequences
    of nine) checks after every event which wait is pending (none, grace or window) and how many
    stops have fired. It replaced a first test that checked only "at most one wait", which caught
    none of ten planted defects.
  - Named cases: no claim in the window unloads; a session in time cancels it; a request in flight
    at the window's end blocks the stop and the window restarts when the last request ends; a
    request overlapping a game's exit holds the models and the grace runs after it; a REST client
    arriving after a game left gets the window, not the grace (review R1); a late health read keeps
    the pending grace, and models that never all load keep their wait (R2); all stopped disarms;
    ready while the grace is pending arms nothing; a stop running is left to finish once; a restart
    arms again and fires again; a failed check does not end the watch; the app leaves no wait and
    no watcher behind; a failed stop script is logged; a real chat request through the app holds
    the models (R6).
  - R3, reproduced against the real Starlette 1.10 (a client gone before the response's first
    byte, ASGI 2.3 and 2.4: `in_use` stayed 1): the claim is the response's
    (`ClaimedStreamingResponse` releases when its ASGI call ends), release is idempotent, and
    `test_claims_balance_on_every_way_a_request_can_end` checks `in_use` and `requests` end at 0.
  - Planting the review's ten defects and mine (a dropped reset, the flag kept, loading disarming,
    guards dropped, an opening that doesn't cancel, the request claim or the response's release
    dropped, grace and window swapped) each fail a test. The one that doesn't is `_schedule` not
    cancelling the wait before it, which no reachable order needs: it is called directly in
    `test_scheduling_a_wait_cancels_the_one_pending`.
  - `tests/test_ai_link.py` holds the link's side (it never stops the service after a late launch).
- **Defect class and sweep**: Property: a resource a start acquires is released on every path
  after it, including the path where the event that normally triggers its release never occurs,
  and never while something still uses it. Siblings: REST-only clients, such as
  `glitchygames-server` (`services/sprite_generation_service.py`, through
  `src/glitchygames/ai/local_service.py`'s `LocalAIClient._ensure_ready` and `_start`), start the
  service with the same script and never open a session. The first version of this fix would have
  stopped their models 120 s after readiness, mid-request; request claims fix that, and a client
  whose requests are idle for 120 s now has the models stopped (and `_ensure_ready` starts them
  again at its next request), which is the intended cost of nothing being claimed. The grace path
  had the same hole before this branch (a request overlapping a game's exit) and is closed too. The
  engine's other child launches (git, tts, metrics, replay audits) are one-shot commands that exit
  by themselves. A streamed request whose client was gone before the stream started, or left
  mid-stream, left its upstream connection open until collected, so the model kept generating the
  abandoned answer (R9, predating this branch, fixed 2026-12-12 on
  `fix/ai-service-close-upstream-stream`): `ClaimedStreamingResponse` now closes the upstream with
  the claim, the claim is released even when that close raises, and the invariant is that every
  upstream stream opened is closed (`test_every_upstream_stream_opened_is_closed`, both ASGI
  versions). Not covered, to-dos in `plans/future-work.md`: sessions refused while a stop script
  runs (a game connecting during the stop ends with no AI and no restart, before and after this
  fix), and whether polling `/health` every 5 s affects `--sleep-idle-seconds`.
- **Files**: `services/ai-service/src/glitchygames_ai_service/{sessions,settings,app}.py`,
  `services/ai-service/tests/test_session.py`, `ansible/roles/ai_service/{defaults/main.yml,
  templates/service.json.j2}`, `tests/test_ansible_ai_service.py`, `src/glitchygames/ai_link.py`,
  `tests/test_ai_link.py`, `plans/lucid-circuit.md`, `plans/lucid-circuit-1-local-service.md`, `plans/future-work.md`.
- **Reporter**: Claude
- **Date Reported**: 2026-12-12
