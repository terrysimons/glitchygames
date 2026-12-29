# The debug overlay cost a runtime Protocol check per sprite per frame, and re-rendered its text

Found 2026-12-29 by the web audio triage: with the overlay open the browser's main thread was up
to 26 points busier (the All panel; Mr. Muncher 18% -> 70%), and the audio callback has only that
thread. The triage suspected the text; a `cProfile` around `SceneManager._show_frame` for 300
All-panel frames (Mr. Muncher, Chrome) showed otherwise:

| Where the 5.57 s (profiled) went | Before | After both fixes (2.28 s) |
| --- | --- | --- |
| `isinstance(sprite, HasPhysicsBody)` (`typing.__instancecheck__` -> `inspect.getattr_static`) | 3.51 s (63%) | gone |
| `pygame.font.Font.render` (3459 calls) | 0.11 s (2%) | gone |
| blits, graph, hooks | the rest | the rest |

- **Defect 1, the Protocol check.** `draw_physics_panel` asked `isinstance(sprite, HasPhysicsBody)`
  of every sprite in the scene every frame: 267 checks a frame for Mr. Muncher's maze (64,881 in
  243 frames, about 55 microseconds each profiled). A `runtime_checkable` Protocol check walks
  its members through `inspect.getattr_static`. Fix: `getattr(sprite, 'physics', None)` (the
  engine's own way of asking a sprite for a method: `sprite_calls.sprite_method`).
- **Defect 2, the text.** Every text line of every open panel was rendered again each frame,
  though nearly every line is the text of the frame before. Fix: `_rendered_text` keeps each
  rendered line per engine context (`RENDERED_TEXT_SLOT`), keyed on the font's identity, the
  text, the color and the antialias setting, emptied at 256 lines (a counter that changes every
  frame cannot grow it). Presentation only: pixels are the same and the overlay is never in a
  screenshot or trace.
- **Test gap:** the panel tests asserted pixels and rendered text, never what a frame costs; no
  test counted either the Protocol checks or the renders of an unchanged second frame.
- **Defect class:** per-frame work that is the same as last frame (text) or that has a hidden
  per-item cost (a runtime Protocol `isinstance` in a loop over sprites). Sweep of
  `runtime_checkable` Protocols used with `isinstance` in `src/`: `DebugDrawable` is never
  checked (the overlay asks `sprite_method`); `HasDirtyFlag` (`effects/tween.py:137`, once per
  tween step: one check a frame per running tween, **uncovered**), `ReportsRectReplacement`
  (`hit_test_rects.py:138`, once per sprite when a group's rect list is rebuilt after a
  replacement, **uncovered**: measure it in a browser before changing), `ReadsMidiInput`
  (`live_sources.py:113`, at start). Per-frame text elsewhere: the replay controls
  (`replay/controls.py:649`), the compare tool (`replay/tools/compare.py:930`) and the AI console
  (`ai_console.py:1374`) render a line or two while they are open, **uncovered**, small.
- **Tests:** `TestPhysicsPanel.test_a_frame_checks_no_sprite_against_a_protocol` in
  `tests/debug/test_panels_world.py`; `TestRenderedTextCache` in `tests/debug/test_panels_hud.py`
  (an unchanged frame renders nothing; a changed line renders alone; color and font are part of
  the key; bounded); `check_rendered_overlay_text` in `tests/test_engine_context.py` (contexts do
  not share lines). Each failed before its fix.
