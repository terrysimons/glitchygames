# Runtime-Protocol `isinstance` Checks Ran for Every Sprite in Per-Frame Paths

- **Description**: `isinstance(x, SomeProtocol)` on a `@runtime_checkable` Protocol walks every
  member of the Protocol on each call (about 2.6 microseconds against 0.05 for an attribute
  read, measured on Python 3.15 on a loaded machine). Three engine paths asked it of each sprite
  each frame: the debug overlay's physics panel (`isinstance(sprite, HasPhysicsBody)`: 63% of
  the panel's time in the web-audio builder's profile), `Tween.update` (`HasDirtyFlag`, once per
  active tween per tick) and `hit_test_rects._read_group` (`ReportsRectReplacement`, once per
  sprite each time a group's rect list is rebuilt, which every replaced rect forces).
- **Status**: Fixed (a speed item: results identical).
- **Test gap**: the three paths were checked for what they returned, never for what they cost,
  and nothing counted the Protocol checks, so a Protocol question per sprite per frame looked like
  any other line.
- **Confirmed on the base**: `test_the_physics_panel_asks_no_protocol_question_per_sprite` failed
  first with `Counter({'HasPhysicsBody': 26})` (25 physics sprites + 1 plain object),
  `test_a_tween_update_asks_no_protocol_question` with `Counter({'HasDirtyFlag': 25})` and
  `test_a_rect_list_read_asks_no_protocol_question_per_sprite` with
  `Counter({'ReportsRectReplacement': 25})`. The count is taken by wrapping the Protocols'
  metaclass `__instancecheck__` around the real call.
- **Measured** (1,000 sprites, loaded machine, indicative): the physics panel's check alone
  1.80 ms a frame, now 0.04 ms (the whole panel is 6.7 ms, so the check was over a quarter of
  it); a rect-list read 0.29 ms, now 0.09 ms; a tween's check 2.6 microseconds each, now 0.05.
- **Fix**: the answer depends on the instance (a `physics` attribute, a `dirty` attribute), or on
  a class marker (`REPORTS_RECT_REPLACEMENT`, true for every sprite that says it), so each reads
  the attribute: `getattr(sprite, 'physics', None)`, `hasattr(target, 'dirty')`,
  `hasattr(sprite, 'REPORTS_RECT_REPLACEMENT')`. The Protocols nothing else used
  (`effects.tween.HasDirtyFlag`, `hit_test_rects.ReportsRectReplacement`) are removed;
  `debug.HasPhysicsBody` stays (public, and its own test). One difference from the Protocol
  check, which since Python 3.12 looks attributes up statically: an attribute supplied only by
  `__getattr__` now counts, as the physics panel already read it that way. No sprite in the
  workspace does that.
- **Left as is**: `live_sources.pump_events` asks `isinstance(devices, ReadsMidiInput)` once per
  frame, on one object (0.26 microseconds): not per sprite, listed in the guard.
- **Defect class**: a runtime-Protocol structural check inside a loop over sprites, widgets or
  events. Swept: every `isinstance`/`issubclass` against the 19 `@runtime_checkable` classes under
  `src/` (engine and members): the four sites above, nothing else. Covered by the invariant
  `test_no_unlisted_runtime_protocol_isinstance_under_src`
  (tests/test_runtime_protocol_checks_guard.py): every such `isinstance` in `src/` must be listed
  with its frequency, and a listed one that is gone fails. Not covered: an `isinstance` against a
  Protocol written through a variable or an alias, and a Protocol check inside a test double.
