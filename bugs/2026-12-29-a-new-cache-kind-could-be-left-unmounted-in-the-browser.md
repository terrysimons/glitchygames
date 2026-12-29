# A persisted cache kind could be missed by the browser's mount and flush

Found 2026-12-29 (the sprite cache's browser step). No data was lost: a defect class closed
before a fourth kind arrived.

`browser/browser_storage.py` `mount_engine_caches` named each cache by hand: three imports, three
root lookups, three `if root is not None: observe_..._writes(...)`. A new cache kind needed all
three edited, and one edit missed meant the kind's files stayed in Pyodide's in-memory files and
vanished on reload. The sprite root was persisted only by accident, when a sound or font write
flushed after a sprite had been written.

- **Test gap:** each kind had its own mount and flush test (written with the kind); nothing
  compared the kinds the engine has with the kinds the page wires.
- **Defect class:** a persisted cache whose registration is hand-wired per kind. Sweep:
  the engine's `GLITCHYGAMES_*_CACHE_ROOT` variables are SOUND, FONT and SPRITE (an AST scan of
  every engine and member source file): all three covered. Other per-kind hand wiring was not
  found in the page (`clear_stored_files` empties the mounted folders, not named kinds).
- **Fix:** `src/glitchygames/engine_cache_kinds.py` declares `ENGINE_CACHE_KINDS` (name, root
  variable, root lookup, observe and stop-observing functions). `mount_engine_caches` iterates
  it: one path, nothing named per kind.
- **Invariant:** `tests/test_engine_cache_kinds.py` fails when a `GLITCHYGAMES_<KIND>_CACHE_ROOT`
  string constant in the source is not a listed kind's variable (and the reverse). With the sprite
  kind removed from the list, it and four browser tests failed (checked 2026-12-29).
  `test_every_listed_cache_kind_is_mounted_and_observed` adds a stand-in fourth kind and proves
  the page mounts and observes it with no wiring of its own.
