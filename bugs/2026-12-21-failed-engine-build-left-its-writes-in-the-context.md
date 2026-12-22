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
  (`SceneManager.begin_run` returns it) where it did before, but closes them only after `__init__`
  returns (`close_the_earlier_runs_detached_resources`). A failed build puts them back still open.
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
- **Not covered** (outside the context, in plans/future-work.md, "Engine context"): what a failed
  build changes in the process. That is the SDL driver variables, `pygame.register_quit`,
  `GameEngine.USE_FASTEVENTS`, the environment hints, the GIL switch interval, `pygame.init()`, and
  the devices and AI link of a failed live build's doors.
