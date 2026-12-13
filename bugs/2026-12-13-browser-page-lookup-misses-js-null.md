# A Browser Page Lookup Missed JavaScript's null, and the MasterHUB Heartbeat Ran With No Hub

- **Description**: Bitmappy in the browser, opened directly (no MasterHUB page around it), raised an
  uncaught Python error about 15 s after the editor opened, whether or not Bitmappy was quit
  (the owner saw it right after "Bitmappy ended. Reload the page to play again."):
  `File "/home/pyodide/masterhub_bridge.py", line 130, in show_disconnected` /
  `banner.style.display = ...` / `AttributeError: 'JsNull' object has no attribute 'style'`.
- **Status**: Fixed (2026-12-13, `fix/browser-page-lookups-handle-jsnull`).
- **Priority**: Medium. A console error and a banner that could never show; nothing lost.
- **Reproduction and timing**: headed Chrome, the Bitmappy bundle from main (65ccd8e9f),
  `.ledger/triage-tools/browser-jsnull/reproduce_bitmappy_exit.py`; evidence in `before-idle`
  (never quit: error at 23.6 s, 16.5 s after the click) and `before-quit` (Escape 4 s after the
  click: error at 23.0 s). The timing is the heartbeat's: pings every 5 s
  (`HEARTBEAT_INTERVAL_MS`), a disconnect after 12 s of silence (`DISCONNECT_AFTER_MS`), then the
  disconnect path runs `show_disconnected`.
- **Root Cause**: three, each needed for the symptom.
  1. The lookup: `show_disconnected` did `banner = js.document.getElementById(...)` then
     `if banner is None`. A missing element is JavaScript's null, which Pyodide 314 hands to Python as
     `pyodide.ffi.jsnull`, not None, so the banner was never created and the next attribute read
     raised. browser/browser_storage.py already knew (it checks `jsnull`); the other modules did not.
  2. The heartbeat was never stopped: `window.setInterval` for the heartbeat
     was never cleared, so it kept ticking after the game ended.
  3. The heartbeat and the banner ran with no hub: the connection started as "connected" and the
     interval ran on any page, so a page opened directly (or a portal embedding the editor with no
     hub) reached the disconnect path 12 s in.
- **Fix**: `browser/browser_page.py` `element_by_id(element_id=...)` answers None for jsnull and
  None, and every lookup goes through it (masterhub_bridge, browser_boot's `set_status` and
  `wait_for_click`). `MasterHubBridge.stop` clears the interval and the message listener and
  destroys the proxies; browser_boot runs it as an end step when the game ends. Owner's decisions
  (2026-12-13): the heartbeat starts only when framed (`is_framed`: `window.parent != window`, a
  JsProxy's `==` is JavaScript's `===`); `HubConnection` starts "no hub seen yet", the first hub
  message connects it, and only a connected hub that goes quiet runs `mark_hub_disconnected` and the
  banner (`MasterHubPush` does not depend on the connection state: it pushes on every change and on
  'ready', unchanged).
- **Test gap**: `browser/` is outside the 100% coverage gate (`pyproject.toml` addopts' `--cov`
  list has no entry for it; to-do in plans/future-work.md, Developer environment), and no stand-in
  modeled `jsnull`, so no test ever looked up a missing element or ran the heartbeat.
- **Defect class**: a page lookup result is compared to None (`is None` / `is not None`, or an
  attribute read with no check) where the page answers `jsnull`.
- **Sibling sweep** (`git grep` over browser/*.py): covered: masterhub_bridge.py:131 (banner),
  browser_boot.py:117 (`set_status`) and :133 (`required_element`, used by `wait_for_click` for the
  start overlay and by `main` for the canvas): all through `element_by_id`. Not lookups, so not
  affected: browser_clipboard.py:55 (`getattr(js.navigator, 'clipboard', None)`: Pyodide raises
  AttributeError for an undefined JsProxy attribute and `getattr` with a default catches it);
  browser_storage.py:91 already checks `jsnull`; `createElement` results are never null.
  Uncovered: other DOM APIs that answer null (`closest`, `getAttribute`, `localStorage.getItem`,
  `parentElement`, `document.activeElement`) are unused in browser/ today, so nothing guards them;
  JavaScript results other than lookups (event fields, `FileSystemHandle` values) are not swept for
  null beyond browser_storage.py's; touch_controls.js and index.html are JavaScript.
- **Found and fixed on review (same defect family)**: `HubConnection.on_message` read
  `data.source` on whatever a page posted: a string or an object with no `source` raised
  AttributeError inside the listener. An absent `source` now reads as not-the-hub. Also from
  review: `is_framed` compares with `!=` (a JsProxy's `==`/`!=` are JavaScript's `===`/`!==`;
  every read of `js.window` is a new proxy, so `is` would always be False) and treats a failed
  read of a cross-origin parent as framed; the end steps of a game each run on their own, so one
  failing step cannot skip `MasterHubBridge.stop` or replace the game's error.
- **Invariant / guard**: tests/test_browser_page_lookup_guard.py fails on any
  any `getElementById` / `querySelector` in browser/*.py outside browser_page.py, called or not (an
  alias such as `lookup = document.getElementById`) and through `getattr(x, 'getElementById')`
  (proved by planting the old line in masterhub_bridge.py: it named `masterhub_bridge.py:131`; and
  an alias in browser_boot.py). Stand-in page:
  tests/browser_page_stand_ins.py (`jsnull`, intervals, `window.parent`, `Date.now`).
