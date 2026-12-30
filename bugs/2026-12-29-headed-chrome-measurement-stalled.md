# The headed Chrome measurement stalled: the page was hidden and ran no animation frames

Found 2026-12-29 (the browser sprite cache's step 6 measurement and the Brave sky work), fixed
2026-12-29.

`scripts/measure_browser_frames.py --headed` and `scripts/measure_browser_sprite_cache.py --headed`
stopped after the engine's options block (or after "Loaded micropip") with Chrome idle, until
their bound. `scripts/browser_probe.py` and a driver that pressed D by hand did not.

- **Cause (measured, `requestAnimationFrame` counted for two seconds on `about:blank` in a headed
  Chrome started as `chrome_command` did):** without the flags and without `Page.bringToFront`,
  `document.visibilityState` was `"hidden"` and the page ran 0 animation frames (the game's tick
  is one, so it never ran and the run waited at the first await). With
  `--disable-backgrounding-occluded-windows --disable-renderer-backgrounding
  --disable-background-timer-throttling` it ran 241 frames (120 Hz) whatever the window's state;
  `Page.bringToFront` + focus emulation alone gave about 90, a window still treated as occluded.
  `browser_probe.py` had both; the shared tool had neither.
- **Test gap:** `chrome_command`'s tests covered the headless/headed switch, the container flags
  and the host rules, never what keeps a window's page running; no test reached the DevTools
  session's first commands.
- **Defect class:** a driver that loads a game in Chrome without making sure the page is shown and
  unthrottled; two code paths that start Chrome differently (`browser_probe` had its own flags).
- **Fix:** one path. `UNTHROTTLED_FLAGS` is in `chrome_command` (both modes);
  `keep_page_running(session=...)` (bring to front, focus emulation) is called by
  `measure_page`, `measure_browser_sprite_cache.measure_visits` and `browser_probe`'s probe before
  they navigate. `browser_probe`'s own flag list is now only its window size
  (`PROBE_WINDOW_FLAGS`).
- **Tests (failed first):** `test_chrome_is_started_with_the_flags_that_keep_its_page_running`,
  `test_keeping_a_page_running_brings_it_to_the_front_and_emulates_focus`, and two tests over a real
  WebSocket page target that the frame measurement and the sprite-cache measurement send
  `Page.bringToFront` and focus emulation before `Page.navigate`
  (tests/test_measure_browser_frames.py).
- **Verified:** the headed sprite-cache measurement ran to the end three times in a row after the
  fix (it stalled every time before: 1 of 1 reproduced here, three of three in the step 6 session).
- **Siblings:** `scripts/check_browser_games_load.py` runs headless through the same
  `run_chrome`, so it now carries the flags too (headless does not stall; the flags cost it
  nothing).
