# Replaying an Animation Did Not Rewind It, and a Drawn Animation Froze

- **Description**: Two `AnimatedSprite` defects, found building the Mascot demo (`src/demos/mascot-demo/`), 2026-11-23:
  1. `AnimatedSprite.play(name)` on the animation already showing reset the frame timer but not the frame, though its docstring said "Start playing". A one-shot animation that had run to its end (an emote) could not be played again with `play(name)`; it stayed on its last frame.
  2. `Scene.update` advanced only sprites whose `dirty` flag was set. `LayeredDirty` resets `dirty` 1 to 0 when it draws a sprite, so a playing `AnimatedSprite` not pinned at `dirty = 2` advanced one frame and then froze. Nothing documented the need for `dirty = 2`; games and demos had each found it (Brave Adventurer's player, the Mascot demo).
- **Status**: Fixed on branch `feature/mascot-demo` (2026-11-23). The codebase audit below is still open.
- **Priority**: Medium (animations silently stop; every new game meets it)
- **Root Cause**:
  1. `play()` called `set_animation()`, and `FrameManager.current_animation`'s setter rewinds only when the name changes.
  2. The update loop's `if not sprite.dirty: continue` gated animation time on drawing state.
- **Fix**:
  1. `play(name)` always starts the named animation from its first frame; `play()` with no name still resumes on the frame it paused or stopped on. The docstrings in `animated.py` and `animated_interface.py` say so.
  2. `Scene.update` updates every `AnimatedSprite` that is playing, clean or not; other sprites still update only when dirty.
- **Test gap**: no test played the animation already showing, or replayed a finished one-shot; the scene's animation tests pinned their sprite at `dirty = 2`, the one case that worked.
- **Regression tests** (each failed before its fix):
  - `tests/sprites/test_animated_sprite.py`: `test_playing_the_current_animation_by_name_starts_it_from_its_first_frame`, `test_playing_a_finished_one_shot_by_name_plays_it_again`; `test_play_without_a_name_resumes_where_it_paused` guards the resume behavior (it passed before and after).
  - `tests/scenes/test_scene.py`: `test_a_playing_sprite_keeps_animating_once_drawn` (frames were `[0, 0, 0, 0]`, now `[1, 0, 1, 0]`); `test_a_paused_clean_sprite_is_left_alone` guards that clean, paused sprites are still skipped.
- **Sweep, done on the branch** (every `play(` call on a sprite in `src/`):
  - No caller runs `play(name)` every frame. Each runs once in a constructor (Brave Adventurer's player, scarab, scorpion and terrain; Zombies' laser dot and intro actors), on entering a state (Zombies' zap, the engine's `AnimationStateMachine`), or behind a check that the name changed (Zombies' zombie, kid, neighbor, TV and exit door).
  - Zombies' kid (`kid.py`) already asked `play(name)` to restart its shot pose "from the first frame"; that path now does what its comment says. Its shot interval (0.25 s) outlasts the pose (0.16 s), so the name always changes first and nothing it draws changes.
  - The zombie's `elif not self.is_playing: self.play(name)` follows `stop()`, which is already at frame 0.
- **To do: audit the codebase** (the owner, 2026-11-23):
  - Golden replays: confirm every committed recording still matches with both fixes (the bundled games, demos and Bitmappy). First pass, on the branch: every game's, demo's and app's tests and `tests/replay` passed with both fixes (13,853 passed, 1 skipped); confirm again on the pre-push gate's full run and on each platform's CI.
  - Any caller outside `src/` (scripts, tools, docs examples) that calls `play(name)` every frame, which would now hold it on frame 0.
  - Any game that relied on a clean `AnimatedSprite` staying frozen, which now animates.
  - Any `dirty = 2` set only to keep an animation running: now unneeded; decide whether to keep it.
  - Whether an opt-in rewind (a keyword on `play`) would be safer than changing the default; recommended against unless the audit finds a caller that needs the old behavior.
- **Reporter**: Claude (the Mascot demo's build)
- **Date Reported**: 2026-11-23
- **Files**: `src/glitchygames/sprites/animated.py`, `src/glitchygames/sprites/animated_interface.py`, `src/glitchygames/scenes/scene.py`, `tests/sprites/test_animated_sprite.py`, `tests/scenes/test_scene.py`
