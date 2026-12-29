# The debug overlay was drawn under OLD in `--compare-trace`

Found 2026-12-28 (a to-do row in plans/future-work.md), fixed 2026-12-29.

`SceneManager._show_frame` drew the debug overlay and then the doors' `draw_overlay`. OLD's ghost
(the onion skin) was drawn in `draw_overlay`, by `HostSources` (live play) and `ReplaySources`
(a watched replay), so OLD was blended over the overlay's text and boxes wherever OLD had an item.

- **Test gap:** the compare tests sampled one pixel of the floor and marker with the overlay off;
  nothing ran `--compare-trace` with `--debug-overlay` and read the presented pixels.
- **Defect class:** a layer drawn by the doors' single `draw_overlay` slot sits above everything the
  scene manager drew before it, whatever its role. Anything that is a picture under the debug UI
  needs its own earlier slot.
- **Fix:** a new doors hook `EngineSources.draw_under_overlays(*, surface)`, called before the debug
  overlay whenever `draws_overlay` is True. `LiveSources` draws nothing; `HostSources` draws its
  overlay (OLD in live play) and forwards; `RecordingSources` and `PlaybackSources` forward;
  `ReplaySources` draws the onion skin. `draw_overlay` keeps what must stay on top (the viewer's
  status bar, start screen, banner and the headless frame sink; the AI console).
- **Sweep:** `git grep draw_overlay` covers five `EngineSources` and `AiHostSources`; nothing else
  drawn in `draw_overlay` belongs under the debug overlay. The status bar sits over the debug
  overlay by design (docs/architecture/gameplay_replay.md).
- **Tests:** `test_the_debug_overlay_is_drawn_over_old_in_a_watched_replay` and `..._in_live_play`
  in `tests/replay/tools/test_compare_trace.py` (the real overlay's pixels equal the presented
  ones), each failing before the fix; forwarding checks in `tests/test_host.py`,
  `tests/test_recording.py`, `tests/replay/test_playback_scope.py`.
