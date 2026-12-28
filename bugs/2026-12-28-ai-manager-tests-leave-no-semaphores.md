# Three AI Manager Tests Left Six Semaphores Each to the Resource Tracker

- **Description**: `pytest` on Bitmappy's AI manager tests (`TestRealWorker`) printed
  `resource_tracker: There appear to be 6 leaked semaphore objects to clean up at shutdown`
  three times (visible with `-s`, otherwise captured). Found by
  `bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md`, which counted them as "6
  without the relay".
- **Status**: Fixed in the tests; the product does not leak.
- **Root Cause**: not the product. The three tests (`test_an_idle_worker_…`,
  `test_a_busy_worker_…`, `test_a_worker_with_an_unread_answer_…ends_with_an_editor_that_cleans_nothing_up`)
  end their editor with `os._exit` on purpose (a killed editor,
  `bugs/2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md`). A
  `multiprocessing.Queue` holds three semaphores; the request and response queues make six, and an
  `os._exit` runs no finalizer, so the resource tracker unlinks them and says so. The system is
  clean afterwards. Every orderly end (`ask_and_quit`, `quits=True`, `manager.cleanup()`) left none:
  measured by checking every real run's log.
- **Reproduced on the base**: `uv run pytest --dummy-only --no-cov -n 0 -s
  src/apps/bitmappy/tests/test_bitmappy_ai_manager.py -k TestRealWorker` (with
  `env -u PYTEST_ADDOPTS`): three warnings of 6, one per test above. With the new check and no
  filter, those three tests failed in 3 runs of 3.
- **Test gap**: a child's log was shown only when a test failed, and nothing looked in it for the
  tracker's warning, so a leaking run passed.
- **Defect class**: a child process that ends with a multiprocessing primitive (a Queue, Lock,
  Semaphore, Event) not released. Sweep of `src` (non-test): the only users are the two queues in
  `AIManager._create_worker_channels` (covered by the real-run tests) and
  `worker_log_relay.DEFAULT_PIPE` (a Pipe holds no semaphore); no other primitive, pool or manager.
- **Fix**: `run_in_a_child` and `editor_with_a_watched_worker` (when `quits`) fail the test if
  the child's log holds "leaked semaphore" (`assert_no_semaphores_were_leaked`); the three hard-exit
  runs filter that one tracker warning in the child (`PYTHONWARNINGS`), because the kill is what
  they test. Proven by `test_a_child_that_ends_with_queues_open_is_reported_as_leaking_semaphores`
  (a child that `os._exit`s with a Queue open fails) and its orderly twin.
