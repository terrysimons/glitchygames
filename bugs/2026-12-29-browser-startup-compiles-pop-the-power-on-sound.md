# A first visit's sound compiles popped the CRT power-on sound in the browser

Found 2026-12-29 by the web audio triage (the owner's report: pops on the live site, worse with
the debug overlay), measured in headed Chrome with hooks on every audio callback, long task and
frame (`.ledger/triage/web-audio/`).

A browser mixes on the page's one thread (SDL's `ScriptProcessor`, 512 frames, 10.7 ms), so a
task longer than about 24 ms while a sound plays starves it and the sound pops. The engine
compiled a game's declared sounds (`Scene.SOUNDS`) in slices of the CRT power-on's spare time
(`audio/startup.py`, rule 2: "a sound that takes longer than a frame delays that one frame"). A
sound is one task: Zombies' mixes take about 350 ms each in Chrome. On a first visit (nothing in
the IndexedDB disk cache) Zombies stalled 750-850 ms at 0.7 s and 190 ms at 1.6 s after the
click, with the power-on sound at 0.24 of full scale. Later visits read the files and had no
stall.

- **Test gap:** `test_startup_sounds.py` timed the slices on a fake counter, and the engine tests
  patched `play_power_on_async` away; nothing said that a compile must not overlap a sound on a
  mixer that shares the thread.
- **Defect class:** work on the browser's main thread longer than the mixer's buffer while a sound
  is audible. Sweep (a headed Chrome run of each of the six games for 60 s of scripted play, the
  frame probe on every frame; before and after): the compile was the only start-up work during
  the sound. What stays above 24 ms is silent (the game's build, 150-1200 ms; the power-on's first
  frame) or a scene change (brave-adventurer 26-27 ms twice, the game-over scenes 28-29 ms, 21 ms
  of it the present): covered by no test, left as they are (see the item's report).
- **Fix:** the declared sounds are no longer compiled under the power-on's sound, on any
  platform (`GameEngine._power_on_idle_work`: no idle work while the sound plays). They are a
  load step (`SoundLoadStep`, `glitchygames/audio/startup.py`, run by `glitchygames/loading/loader.py` rule 3) the loading screen runs
  after the power-on has fully ended, after the fonts, a sound at a time as `Loading sounds: 3 of
  12`, by the one frame loop (`StepLoader`) the font downloads use, on the desktop and in the
  browser alike. The loading screen and the loader moved out of `fonts/` into `loading/`, as the
  owner decided on 2026-12-29: it is generic pre-game work, and the sprite cache will join it. Esc
  skips the step (the engine finishes the rest before the first scene), closing the window quits,
  and the step shows its line only after a grace time (0.25 s), so a warm cache, which reads every
  sound back in a few frames, shows no screen and no delay (without the grace a desktop warm
  launch flashed the screen for 3 frames). A first
  visit's picture starts as fast as before; the compile shows as the loading screen after it. A
  first design compiled before the power-on instead and delayed its picture by the compile time
  (Zombies: 0.8 s); the owner rejected it.
- **Tests:** `TestCrtPowerOnBeforeEveryGame` in `tests/engine/test_engine_lifecycle.py` (no idle
  work under the sound and the sounds still pending when it begins; the sounds handed to the
  loading screen as a step after the power-on, blocking and awaited; a silent power-on keeps its
  idle work; a run with no power-on has no step) and `tests/loading/test_load_steps.py` (the
  step's line and order, no screen with no work, fonts before steps, Esc and close, the same on
  both frame drivers). Each failed before the change.
