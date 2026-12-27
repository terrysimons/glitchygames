# The Write Watch Counted Python's Bytecode Cache as the Editor's Writes

- **Description**: `files_opened_for_writing` (src/apps/bitmappy/tests/test_bitmappy_file_io.py)
  notes every Python-level open-for-write and folder made while a test watches. When a module was
  first imported inside the `with`, the import system's bytecode cache (`__pycache__`, a temporary
  `.pyc.<id>`, and the file descriptor it writes through) was noted as though the editor wrote it.
- **What was seen**: Bundle 4's shuffled gate (seed 2879813093, macOS, 2026-12-21) failed
  `TestAPictureOpensWithNoFileNameAndWritesNothingBesideIt::test_opening_a_picture_writes_no_file_anywhere[the --file option]`
  with seven noted writes, all `numpy/ma/__pycache__` in the gate's fresh environment
  (`~/.cache/uv/builds-v0/.tmp…`). In that order `numpy.ma` was first imported during the test,
  and the fresh environment had no bytecode cached yet. The normal order and a warm cache hid it.
- **Status**: Fixed (the test helper).
- **Fix**: the audit hook skips a write whose call stack holds `_cache_bytecode` in
  `importlib._bootstrap_external`: the import system's own caching, judged by the code making the
  call, never by the path's shape, so a `.pyc` written by the code under test is still noted. The
  stack is read only after the event is known to be a write, because reading it raises an audit
  event of its own (`sys._getframe`). The import system's bytecode writes go through
  `_cache_bytecode` (`SourceLoader.get_code`); `py_compile` and `compileall` write through
  `_write_atomic` directly, are not imports, and stay noted, correctly. Pytest's assertion
  rewriter caches the modules it rewrites its own way (`_write_pyc`: `open` plus `os.replace`;
  `try_makedirs`: `os.makedirs`), never through `_cache_bytecode`; it is skipped the same way, by
  those two functions on the stack (`BYTECODE_CACHE_WRITERS`). A renamed pytest function stops
  being skipped, so its writes are noted again: a loud failure, not a silent one.
- **Follow-up (2026-12-22, review of the fix)**: the import test's control looked for the `.pyc`
  in `tmp_path/__pycache__`, a false failure when `PYTHONPYCACHEPREFIX` or `sys.pycache_prefix` is
  set; it now finds the file as Python names it (`importlib.util.cache_from_source`). It passes
  with the prefix set (an empty folder) and without.
- **Root Cause**: the watch assumed every write during the `with` came from the code under test;
  importing is a writer too, whenever a module's bytecode is not cached yet.
- **Test gap**: nothing imported a module for the first time inside the watch, so the import
  system's writes were never seen in the normal order. Regression tests (`TestTheWriteWatch`): a
  first import inside the watch writes its cache unnoted (failed before the fix, with the `.pyc`
  and its descriptor noted); a file written by the code is noted; a `__pycache__` folder and `.pyc`
  written by the code are noted. The failing test also passes with an empty bytecode cache
  (`PYTHONPYCACHEPREFIX` at an empty folder: 1135 `.pyc` written during the run).
- **Class**: a watch over a process-wide effect (writes, imports) that counts the interpreter's
  own activity as the code's. Swept: the repository's other audit hooks
  (`tests/platform_patched_imports_guard.py`, `tests/replay/tools/test_an_unseen_game.py`) watch
  imports, not writes, so they do not share it.
