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
    called, between frames. The browser's `_copy_in` catches every `Exception` of the copy step
    (`JsException` from `arrayBuffer()`, `OSError` from the folder or the write, and, from review
    I-2, the unexpected ones: `ValueError` for a NUL in the name, `MemoryError` for a file too
    large for the page), logs one warning on `game.browser` naming the file and the error (with
    its traceback), and calls `on_failed` once. A `BaseException` is not caught: `CancelledError`
    (the page or the loop stopping: not the player's failure, and swallowing it would break
    asyncio's cancellation; the task ends cancelled and nothing is logged or handed on),
    `KeyboardInterrupt` and `SystemExit` propagate.
  - One reporter for a failed load on both platforms (review I-1): the canvas's
    `report_load_failure(file_name=..., error=...)` builds and shows the message in the editor's
    debug text ("Error loading sprite: why (NAME)"; a missing file keeps "Error: File not found -
    ..."). The desktop's `on_load_file_event` and Bitmappy's `show_open_failure` (the browser's
    `on_failed`) both call it. It only shows: whoever caught the failure logs it, once (the desktop
    on `game.tools.bitmappy`, the page on `game.browser`). The desktop still has no `UserFiles`
    (its Load dialog reads the file itself; making it one is the owner's call).
  - A failed hand-over of a save (review M-1): the browser's `save_file` raises only `OSError`
    (a `JsException` from the Blob/URL calls becomes its cause), logged on `game.browser`; the Save
    dialog calls it inside the save's try, so it is shown like a failed save ("Error saving NAME:
    why"), the dialog closes and it does not count as saved. It used to reach the engine's crash
    boundary.
  - `browser/browser_tasks.py` `start_in_background(work=..., description=..., keep_in=...)`: the
    one way browser/ starts a task nobody awaits. It holds the task until it ends and logs its
    exception, with the traceback, as an error on `game.browser` ("Opening NAME failed", "A
    background write-back to IndexedDB failed"), so an unexpected failure (a defect in the game's
    `on_opened`, a defect inside a flush) is never left for asyncio.
  - `browser_storage.flush()` logs a refused write-back as a warning on `game.browser` (and still
    returns its text), covering every caller: the background flushes and the final one.
- **Fixed in review round 2**:
  - N-1: a refused hand-over left the drawing counted as saved, so quitting asked nothing,
    though the player had no copy. The canvas noted it as saved when the file was written,
    before the hand-over. Now the Save dialog's `on_saved`, which runs only after the save and
    the hand-over both worked, is the one place a save marks the drawing saved (Bitmappy passes
    `remember_content_as_saved`, and the quit prompt's Save... remembers, then quits); the
    canvas's `on_save_file_event` only writes. Tested on the real editor
    (`TestASaveInTheBrowserCountsOnlyOnceThePlayerHasIt`).
  - A dropped file that could not be loaded was logged only (`file_io.py`): a file gone before it
    could be read, a PNG that could not be converted, and a failure after the canvas's own load.
    Each now goes through the canvas's `report_load_failure`, named by the file the player dropped.
    The AI's failed load is not in this class: its sprite comes from the model's answer, not a file
    the player chose, and it already shows its own message (the error, the prompt and the answer;
    tested in test_bitmappy_ai_manager.py), so it is unchanged.
  - N-2: the load's file name is read only inside the failure handling, so an event naming no
    file is shown as a load error instead of escaping.
  - N-4: a missing file is shown by the player's name for it ("Error: File not found - NAME"),
    never the path inside the page's file system.
  - N-3: the guard also flags `shield`, `as_completed`, `run_coroutine_threadsafe`,
    `run_in_executor` and a call of `Task` (as a type, `asyncio.Task[None]` is not flagged).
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
- **Invariant / guard**: tests/test_browser_tasks.py scans browser/*.py. It fails on any reference
  to `ensure_future`, `create_task` or `gather` outside browser_tasks.py, called or not: an
  attribute (`asyncio.ensure_future`, `loop.create_task`), a bare name, a
  `from asyncio import ensure_future as spawn` import and every use of the alias, and
  `getattr(asyncio, 'gather')`. And it fails on an async function of any browser/ module (the
  bundle imports them by name, so `browser_storage.flush` counts) referred to anywhere in the
  arguments of a callback taker (`create_proxy`, `create_once_callable`, `call_soon`, `call_later`,
  `call_at`, `add_done_callback`, `addEventListener`, `setTimeout`, `setInterval`,
  `requestAnimationFrame`, `then`, `catch`): directly, in a lambda or in a partial. Proved by
  planting the old `asyncio.ensure_future(flush())` in browser_storage.py (it named
  `browser_storage.py:141`) and, after review I-3 showed the first version passed them, each of
  five forms in browser_user_files.py: an import alias of `ensure_future`, a lambda wrapping
  `_copy_in` given to `create_proxy`, an unawaited `asyncio.gather`,
  `create_proxy(browser_storage.flush)`, and `call_soon` with a lambda calling the alias; each
  failed the guard.
  Round 2 added `shield`, `as_completed`, `run_coroutine_threadsafe`, `run_in_executor` and a call
  of `Task`, each proved by a plant in browser_user_files.py.
  What it does not catch: it is syntactic, so a starter reached through a variable it cannot name
  (`starter = getattr(asyncio, name)`, a module alias passed around, `from asyncio import Task as
  T`), an async function bound to
  another name first (`handler = copy_in; create_proxy(handler)`), or a coroutine function from a
  module outside browser/ passes; a sync function that shares a name with an async one in another
  browser/ module would be a false alarm (none today).
