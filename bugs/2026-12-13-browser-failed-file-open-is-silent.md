# A Failed File Open in the Browser Was Silent, and So Were Failed Background Write-Backs

- **Description**: in a browser bundle, Bitmappy's Load shows the player's file picker
  (`browser/browser_user_files.py`). When the chosen file could not be copied into Pyodide's file
  system (`file.arrayBuffer()` rejects, for example a file that changed or vanished after it was
  chosen, or the folder or the copy could not be written), nothing happened: the game was never
  told, nothing was shown and nothing was logged on `game.browser`. The only trace was asyncio's
  "Task exception was never retrieved", printed when the task was garbage collected.
- **Status**: Fixed (2026-12-13, `fix/browser-failed-file-open-is-reported`).
- **Priority**: Low to medium. Nothing lost (the drawing stays), but the player is left guessing;
  the sibling (a background write-back to IndexedDB that fails) could leave a save unstored with no
  trace.
- **Found**: review of the browser coverage branch (finding M-7,
  `.ledger/briefs/review-browser-coverage-findings.md`), proposed as a bug in the phase 2 report.
- **Evidence**: the probe `.ledger/triage-tools/browser-coverage/m7_probe.py` (scratch, not
  committed; it loads the module on the stand-in page of tests/browser_page_stand_ins.py) made
  `arrayBuffer()` raise `OSError('read failed (file vanished)')`: `on_opened` was never called,
  nothing was logged on `game.browser`, and the only output was
  `ERROR:asyncio:Task exception was never retrieved ... BrowserUserFiles._copy_in()` at collection.
  The regression tests reproduce it before the fix, and the storage sibling the same way
  (`ERROR asyncio: Task exception was never retrieved ... coro=<flush() ...>
  exception=KeyError(...)`).
- **Root Cause**: `open_file` started `_copy_in` with `asyncio.ensure_future` and nobody awaited
  it: an exception inside it went nowhere, and the `UserFiles` interface had no way to hand a
  failure to the game (only `on_opened`). `browser_storage.flush_in_background` and
  `flush_soon`'s passes were started the same way; their `flush()` returned the error text of a
  refused write-back, which no caller read (nor did browser_boot's final flush).
- **Fix**:
  - `UserFiles.open_file` (src/glitchygames/user_files.py) takes a required
    `on_failed(file_name, error)`: for a chosen file exactly one of `on_opened` and `on_failed` is
    called, between frames. The browser's `_copy_in` catches the expected failures
    (`JsException` from `arrayBuffer()`, `OSError` from the folder or the write), logs a warning on
    `game.browser` naming the file and the error, and calls `on_failed`.
  - Bitmappy passes `show_open_failure`, which shows "Error loading sprite: could not open NAME
    (why)" in the editor's debug text, where a desktop Load reports a file it cannot read; the
    drawing is kept. The desktop has no `UserFiles` (its Load dialog reads the file through
    `on_load_file_event`, which already reported read failures there), so the player reads both in
    one place.
  - `browser/browser_tasks.py` `start_in_background(work=..., description=..., keep_in=...)`: the
    one way browser/ starts a task nobody awaits. It holds the task until it ends and logs its
    exception, with the traceback, as an error on `game.browser` ("Opening NAME failed", "A
    background write-back to IndexedDB failed"), so an unexpected failure (a defect in the game's
    `on_opened`, a defect inside a flush) is never left for asyncio.
  - `browser_storage.flush()` logs a refused write-back as a warning on `game.browser` (and still
    returns its text), covering every caller: the background flushes and the final one.
- **Test gap**: the copy-in and the background flushes were tested only on their happy paths; no
  stand-in file could fail to read, and no test looked at what a fire-and-forget task did with an
  exception. The interface's docstring said nothing about failures.
- **Defect class**: a failure inside work started without anyone awaiting it (a task, or a
  coroutine handed to the page or the loop as a callback) is never observed: not logged, not handed
  to anyone.
- **Sibling sweep** (browser/*.py: `ensure_future`, `create_task`, `create_proxy`,
  `create_once_callable`, `call_soon`, `call_later`, every `async def`): fixed:
  browser_user_files.py's copy-in, browser_storage.py's `flush_in_background` and
  `_start_sound_flush` (and the final flush's ignored result, through `flush()`). Not in the class:
  `save_file` is synchronous (a read failure raises to the Save dialog, which does not catch it
  around `save_file`: loud, not silent) and its URL-revoke timeout is a synchronous lambda;
  browser_boot.py's `AnimationFrameTicks` and `wait_for_click` callbacks are synchronous and resolve
  futures that are awaited; `run_game` and the font client's `install` are awaited;
  browser_storage's syncfs callback is synchronous and awaited through its future;
  browser_clipboard.py's refused write is a synchronous `.catch` listener that logs;
  masterhub_bridge.py starts no tasks. Uncovered: JavaScript in touch_controls.js and index.html;
  a Promise whose rejection nobody attaches a handler to (none in browser/ today).
- **Invariant / guard**: tests/test_browser_tasks.py fails on any `ensure_future` or
  `create_task` in browser/*.py outside browser_tasks.py, and on an async function of a module
  handed to `create_proxy`, `create_once_callable`, `call_soon` or `call_later` (proved by planting
  the old `asyncio.ensure_future(flush())` in browser_storage.py: it named
  `browser_storage.py:141`; and the planted old picker lines in the test's own scratch file).
