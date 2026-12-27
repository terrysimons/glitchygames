# The Failed-Build Invariant Could Not Read Key States

- **Description**: `tests/engine/test_failed_engine_build.py`'s fingerprint walks every slot's
  value and iterates every tuple. `InputSnapshot.pressed_keys` is a `cached_property` holding a
  pygame-ce `ScancodeWrapper`, a tuple subclass that refuses iteration ("Iterating over key states
  is not supported"). Once any test on a worker asked the process's shared `IDLE_INPUT` for a key,
  the wrapper sat in its `__dict__`, and every later invariant case on that worker raised
  `TypeError` while taking its "before" fingerprint.
- **What was seen**: Bundle 4's second shuffled gate (seed 387137117, macOS, 2026-12-21): 15 tests
  of `test_failed_engine_build.py` failed, every one with that `TypeError`; the normal order and the
  item's own runs passed.
- **Measurement**: reproduced deterministically: a one-test file calling
  `IDLE_INPUT.key_pressed(pygame.K_a)`, run before the invariant's file with `-n 0 -p no:randomly`,
  failed 18 of its tests with the same error; after the fix, 36 of 36 pass.
- **Status**: Fixed (the test, and 2026-12-22 the AI's reader and `recording.json_safe_value`).
- **Fix**: the fingerprint reads a `ScancodeWrapper` by identity. It is immutable and derived from
  its snapshot's own fields, so identity is all a build can change.
- **Root Cause**: the fingerprint assumed every tuple can be iterated; the state it reads depends on
  what earlier tests on the worker did to process-wide objects.
- **Test gap**: the invariant ran only in orders where nothing had read `IDLE_INPUT`'s keys first.
  Regression test: `test_a_snapshot_whose_key_states_were_read_is_fingerprinted` (failed before
  the fix with the gate's error, and made the tests after it fail as in the gate).
- **Class**: a generic walker over arbitrary objects that iterates every tuple. Swept:
  `src/glitchygames/ai_introspection.py` (`plain_value`, `with_paths_for_the_ai`) had it too: an
  object holding key states, or a snapshot whose key states were read, raised the same
  `TypeError` (probe). Fixed 2026-12-22 (branch fix/ai-introspection-reads-key-states): the AI
  reads key states as the sorted held scancodes (empty when none) through the engine's own reader,
  now public as `input.state.held_scancodes` (one path with the live capture); regression and
  invariant test `tests/test_ai_introspection.py::test_key_states_are_read_as_the_held_scancodes`
  (a scene-like object holding a snapshot and its keys, held and idle; failed before with this
  error). `recording.json_safe_value` raised on the wrapper too (probe): now an
  `__unrepresentable__` tag (`tests/test_recording.py`). Covered, not reached by key states:
  `testing/ai_reads.py` (walks the AI's JSON), `audio/spec.py`, `lighting/pipeline.py` (convert
  values they are handed, never objects' attributes).
