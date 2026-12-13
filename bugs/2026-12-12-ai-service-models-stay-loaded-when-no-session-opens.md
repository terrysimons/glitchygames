# The AI Service's Models Stay Loaded When No Session Ever Opens

- **Description**: A game that quits while its link's `ai-service.sh start` is under way (a fork
  slowed by load) still gets the service started, and no session ever opens. The service only
  stops its models after a session has opened and then closed, so the models stay loaded for good.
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
- **Fix**: `SessionTracker` also arms a window when the models become ready with no session:
  `UNCLAIMED_MODELS_SECONDS = 120.0` (`settings.py`, `Settings.unclaimed_models_seconds`). The
  service polls its models' readiness (`readiness_poll_seconds`, 5 s; `watch_readiness`, the same
  test as `/health/ready`, now `models_are_ready`), so the window starts at readiness and a slow
  first load doesn't count. A session opening cancels it; closing the last session takes the 30 s
  grace path as before; a start after an unload is a new not-ready to ready change and arms it
  again. Rejected: the link stopping the service itself after a late launch (it cannot know
  whether another game has claimed the models since), and a lock across the launch (a stop would
  wait up to the script's 60 s). `ai_link.py` rule 6 and 7 and
  `plans/lucid-circuit-1-local-service.md` say so.
- **Test gap**: nothing tested the service's shutdown for a start no session followed; the tests
  covered open-then-close only, and the link's tests used a fake service that never counted
  sessions.
- **Invariant**: Every start of the models is followed by a session opening or by a stop. Tests in
  `services/ai-service/tests/test_session.py` (time driven by a manual sleep, no real waiting for
  the window): no session in the window unloads; a session in time cancels it; open then close
  takes the 30 s path and not the window; models ready while a game is connected arm nothing;
  models that stopped by themselves disarm it; a restart arms it again; end to end through the
  app, unclaimed models are stopped and a game connecting in time keeps them. Planting a no-op
  `models_ready` fails three of them. `tests/test_ai_link.py` holds the link's side (it never
  stops the service after a late launch).
- **Defect class and sweep**: Property: a resource a start acquires is released on every path
  after it, including the path where the event that normally triggers its release never occurs.
  Siblings: `src/glitchygames/ai/local_service.py` (`_start`, Bitmappy's AI client) starts the
  service with the same script, and is covered by the same timer, as the timer is in the service;
  the engine's other child launches (git, tts, metrics, replay audits) are one-shot commands that
  exit by themselves. Not covered: a service started by hand with `ai-service.sh start` is now
  stopped after 120 s unclaimed too (intended: nothing starts at login).
- **Files**: `services/ai-service/src/glitchygames_ai_service/{sessions,settings,app}.py`,
  `services/ai-service/tests/test_session.py`, `src/glitchygames/ai_link.py`,
  `tests/test_ai_link.py`, `plans/lucid-circuit-1-local-service.md`, `plans/future-work.md`.
- **Reporter**: Claude
- **Date Reported**: 2026-12-12
