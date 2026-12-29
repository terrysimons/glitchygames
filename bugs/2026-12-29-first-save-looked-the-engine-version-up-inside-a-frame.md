# A game's first save stalled the browser for 53-70 ms (and 120 ms profiled)

Found 2026-12-29 by the web audio triage: Mr. Muncher had a repeatable 53-70 ms stall about 55 s
into a scripted run, the same time on every run. A per-frame profile of `update_scene` (a
`cProfile` around each call, printing any over 40 ms) showed it: `_lose_life` ->
`_save_high_score` -> `SaveManager.save` -> `_get_engine_version` ->
`importlib.metadata.version`, whose first call compiles the metadata modules (`email.message`,
`_adapters`: 34 `compile` calls, 92 ms of 124 ms profiled).

- **Test gap:** no test said when the engine's version is read; the save tests only round-tripped.
- **Defect class:** a first-use cost (import, lookup, compile) that lands in a game's frame rather
  than at its build. Sweep: with the fix, the frame probe over 60 s of scripted play of all six
  games finds no frame above 24 ms from such a cost (the five frames above it are scene changes
  and presents, listed in the web-audio bug record). Covered by that measurement only: no test
  can see a browser's first import. `replay/driver.py:3255` (the same lookup) runs at a run's
  start, not in a frame.
- **Fix:** `SaveManager.__init__` reads the version once (an attribute, no module state); a save
  uses it. A game opens its saves in its build.
- **Tests:** `TestEngineVersionLookup` in `tests/state/test_manager.py`: saving never looks it up;
  an uninstalled engine reads `unknown`.
