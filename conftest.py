"""Root pytest configuration.

pytest only accepts ``pytest_plugins`` in the rootdir (top-level) conftest, so plugins the
suite needs are declared here; the shared test harness (tests/harness.py) is one of them.
"""

# tests.harness is the shared test harness (fixtures, SDL defaults, display canvas): first, so its
# SDL defaults are in place before any other plugin imports pygame, and loaded here so every
# package's tests (tests/, src/games/*/tests/) get it
# pytester runs a test sequence in a fresh interpreter (tests/world/test_mock_isolation.py);
# tests.driver_comparison runs a local run on the native SDL driver too and compares the
# frames glitchygames.testing.frame_fingerprints records (it must configure before that plugin
# reads its variables: its hook is tryfirst)
# tests.memory_guard stops a run past GLITCHYGAMES_TEST_RSS_LIMIT_MB (the Linux CI job's), naming
# the test, instead of the kernel's signal 9 (BUGS.md #235); unset, it does nothing
# tests.collection_logger_levels stops a run whose collected imports set a project logger's level
# or disabled logging (BUGS.md #235, #236)
# tests.disk_sound_cache gives a test the sound cache's disk layer (the harness turns it off) and
# fails one that never used it; tests.disk_sprite_cache does the same for the sprite cache
# tests.circleci_test_split collects only one CircleCI machine's share of the suite (its own test
# files, and its deal of the heavy files' tests) when GLITCHYGAMES_TEST_SPLIT is set (the split CI
# jobs); unset, it does nothing
# tests.per_test_limit stops a test's children before a per-test limit (the native run's
# pytest-timeout, thread method) ends its worker; without that limit it does nothing
# tests.import_failure_threads adds every live thread, the test that started it, and the recorded
# sys.modules removals (tests/module_removals.py) and points of the import
# (tests/import_load_probe.py) to a test that fails inside the import machinery
# (bugs/2026-11-20-httpcore2-import-keyerror-on-windows.md)
# glitchygames.testing.expected_logs registers the expected_log marker; a folder's conftest turns
# on its guard (every WARNING-or-above record a test logs is one it declares); a file at the top of
# tests/ turns it on for itself with tests.declared_warnings_only's fixture
# glitchygames.testing.regressed_seeds adds --fresh-seed-key and puts a failed seeded test's seed,
# and where to save it, on its report (every seeded test, the engine's and every member's)
# tests.host_sleep_guard notes on a failing test's report, and at the run's end, that the host
# slept during it (bugs/2026-12-11-a-host-sleep-failed-two-gate-tests.md); macOS and Linux only
pytest_plugins = [
    'tests.harness',
    'pytester',
    'tests.driver_comparison',
    'glitchygames.testing.frame_fingerprints',
    'tests.memory_guard',
    'tests.collection_logger_levels',
    'tests.disk_sound_cache',
    'tests.disk_sprite_cache',
    'tests.circleci_test_split',
    'tests.per_test_limit',
    'tests.import_failure_threads',
    'glitchygames.testing.expected_logs',
    'tests.declared_warnings_only',
    'tests.host_sleep_guard',
    'glitchygames.testing.regressed_seeds',
]
