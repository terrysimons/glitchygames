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
- **Fix:** in `GameEngine.start_async`, where the power-on's sound plays, the declared sounds
  compile before the sequence begins, a slice and then a tick at a time
  (`StartupSounds.compile_between_ticks`); the power-on gets no idle work. Without the sound they
  still compile in the picture's idle time. A first visit's picture starts later by the compile
  time (Zombies: about 0.8 s), hidden before.
- **Tests:** `TestCrtPowerOnBeforeEveryGame` in `tests/engine/test_engine_lifecycle.py` (the
  sounds are compiled when the sequence begins, no idle work; the picture-only start keeps its
  idle work), `tests/audio/test_startup_sounds.py` (a tick between slices, none for nothing).
