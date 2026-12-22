# A Failed Engine Build Left Its Writes in the Context

- **Description**: a `GameEngine` whose `__init__` raised (a refused replay, a game-flag tool's
  `SystemExit`, any error) put back only two pieces of its context: its feature-flag answers and,
  partly, the current engine. Everything else the build had written stayed, so the context
  afterwards held a mix of the earlier run and the failed one. One of them was a leak:
  `start_tracking_internal_posts`' owner count went up by one on each failed replay build and was
  never given back, so the context's internal posts were tracked for good.
- **What was seen** (triage probe, 2026-12-19: every slot the context holds fingerprinted before
  and after engines made to fail at `_register_quit_with_pygame`, `initialize_display` and
  `_partition_a_host_now`, live and replaying, with and without an earlier engine). Left changed:

  | Slot | What the failed build left |
  |---|---|
  | `fonts.resolver.pinned_fonts` | the replay's `vera` pin |
  | `randomness.streams` | the failed build's seed; the earlier run's streams dropped |
  | `engine.game_engine.current_engine` | no engine: the earlier engine was cleared, not put back |
  | `recording.internal_posts` | `owner_count` one higher per failed replay build (the leak) |
  | `sources.registry` | the failed build's doors installed |
  | `scenes.scene.scene_managers` | a manager made, or the earlier run's reset to frame 0 |
  | `game_frames.clock` | a fresh clock |
  | `performance.adaptive_clamping.managers` | a performance manager made |
  | `audio.engine.audio_engine` | the earlier run's audio engine closed (reasoned from the code; no probe case had one) |

  `fonts.font_manager.options` was named in the 2026-12-19 sweep but no build writes it: the
  `FontManager` is made in `start()`.
- **Status**: Fixed.
- **Fix** (owner's decision, 2026-12-21): every `ContextSlot` declares a `capture`: it reads the
  value's state, naming its fields, and returns the function that puts that state back in place
  (rule 7 of `src/glitchygames/engine_context.py`). `_clear_a_half_made_engine` captures every
  slot the context holds before the build writes anything (`EngineContext.capture_slots`) and puts
  them all back if `__init__` raises (`restore_slots`). This replaces the two separate restores (the
  flag answers and `_stop_being_the_current_engine`, which now runs only at shutdown). The earlier
  engine is current again. The two writes that cannot be undone are now deferred. The build detaches
  the earlier run's audio engine (`detach_audio_engine`) and instant-replay journal
  (`SceneManager.begin_run` returns it) where it did before, but closes them only after the
  outermost build returns (`_close_the_earlier_runs_resources`). A failed build puts them back
  still open.
  `Scene.forget_changes_asked_for` no longer writes a change never asked for, so a failed build
  leaves a scene's class defaults as they were.
- **Root Cause**: the failed-build cleanup restored the slots someone had named, one at a time (the
  flags after #428), and nothing made a new slot say how it is put back.
- **Test gap**: no test built an engine that failed after writing to its context and compared the
  context before and after; the only tests checked the current engine and the flag answers.
- **Class**: per-context state a failed build writes and does not put back. Invariant:
  `tests/engine/test_failed_engine_build.py` fingerprints every slot the context holds, enumerated
  from the context, before and after builds failing at four points (live and replaying, with and
  without an earlier engine that has an audio engine and a journal), and requires them unchanged.
  A planted capture that puts nothing back fails it. A slot cannot be declared without a capture
  (a required keyword, type-checked).
- **Review fixes** (2026-12-21, the review's I1, I2, M1 to M5):
  - I1: a game-flag tool's own engine, built inside the outer `__init__`, succeeded and closed
    the earlier run's audio engine and journal; the tool's `SystemExit` then made the outer
    restore hand them back closed. Test gap: no test nested a build. Now the current-engine slot
    counts the builds under way and keeps the pending closes; only the outermost closes them.
    Regression tests: a failed build around an inner build that succeeded (both back open), and
    one that succeeds (closed once, after the inner build). Both failed before the fix.
  - I2: the invariant's earlier engine never ran, so its state was what the build resets it to,
    and restores could be removed unseen. Now the earlier run sets every field the build resets
    (a transition, a playback request, supervisors, a shake, scoped doors, pending internal
    posts, a shown game frame, ...) and asserts each differs from its reset value. Removing the
    restore of `_active_transition`, `_requested_playback`, the registry's scoped doors or the
    internal posts' pending list now fails 7 cases each. `shown_game_frame`'s field restore is
    not needed by a build: `begin_run` replaces the game-frame clock with a new object, and the
    slot's object restore puts the earlier one back untouched.
  - M1: each close runs whatever the other raised (`run_each_in_turn`); an `Exception` is logged,
    an interruption propagates after the rest closed and the new engine stops being current.
  - M2: `restore_slots` runs every restore even when one raises; the last error propagates with
    the earlier ones chained.
  - M3: the test fingerprint reads random streams by `getstate()` and numpy generators by their
    bit generator's state; a draw during a build is found.
  - M5: with the earlier engine detached, its voices played on through the build, and a host's
    partition (which must grow the mixer) failed with `MixerBusyError` after a window that took
    150 ms to open (measured; before this change the close's 50 ms fade let it partition). The
    earlier voices now fade out of the mixer as the engine is detached. Regression test:
    `tests/audio/test_audio_engine_integration.py`, a host built after a sounding engine.
- **Re-review fixes** (2026-12-21):
  - N1: the real `--record-golden-trace` tool, nested in an outer build that fails, installs and
    uninstalls its own scene manager (`GoldenTraceSceneManager`), whose `SceneManager._reset()`
    marks the earlier manager uninitialized; `capture_run_state` did not capture
    `_initialized`, so the next `SceneManager()` re-initialized the earlier manager, wiping its
    run state and dropping its journal unclosed. Test gap: the nested tests patched
    `_run_game_flag_tool`, so no real tool ran. Now captured and restored. `_reset()` writes
    nothing else (the scene managers slot is captured by its own items).
  - The real `--record-session` tool nested the same way showed another gap: its engine's frames
    joined the earlier run's FPS statistics (`AdaptiveClamping`, whose slot captured only which
    managers exist). Each manager's statistics and settings are now captured
    (`AdaptiveClamping.capture_state`).
  - Regression test: `test_a_real_game_flag_tool_inside_a_failed_build_leaves_every_slot_as_it_found_it`
    (both real tools, the whole invariant); both cases failed on the earlier code, and each fix
    alone leaves the cases that need the other failing.
- **Second re-review (T1, test only):** the invariant's fingerprint compared a deque by
  identity (it has no attributes to read), so removing the restore of a scene's `fps_history` or
  `frame_times` passed unseen. Deques are now read like lists, with their bound; so are pygame
  `Event`s (type and attributes), `Rect`s and `itertools.count`s, the other stateful types a
  survey of the slots found read by identity. Each of the two removed restores now fails the
  record-session case, and a planted deque write is found.
- **Not covered** (outside the context, in plans/future-work.md, "Engine context"): what a failed
  build changes in the process. That is the SDL driver variables, `pygame.register_quit`,
  `GameEngine.USE_FASTEVENTS`, the environment hints, the GIL switch interval, `pygame.init()`, and
  the devices and AI link of a failed live build's doors. Also the earlier run's doors'
  `on_uninstalled`, which a failed build does not undo (M4), and a host built within the 50 ms
  fade of an earlier engine's sound (M5), and the display's size a nested tool's engine changes.
