# World Positioning Read the Snap Settings Once per Sprite

- **Description**: `position_world_sprites` (src/glitchygames/world.py) is the per-frame step that
  places every world sprite on screen. For each sprite it called `resolve_snap_mode`, which reads
  the engine context's default snap mode (a context-variable read, about 155 ns) even though the
  default cannot change while the loop runs, and it called `snap_to_pixel` (a `match` and a
  function call) twice. About 0.68 us per sprite, 682 us at 1000 sprites (inter-frame tick audit
  item 4, 2026-12-28).
- **Status**: Fixed (owner, 2026-12-28: do every speedup from the audit; the savings compound).
- **Root Cause**: loop-invariant work inside the loop. Confirmed on the base: with 50 default-mode
  sprites, `pixel_snap.current_context` was called 50 times in one `position_world_sprites` call.
- **Fix**: the loop reads `active_default_snap_mode()` once and passes it to
  `_screen_position_with_terms`, which applies the same rule as `resolve_snap_mode` (own
  `pixel_snap_mode` if it is a `PixelSnapMode`, else the default). The default mode,
  NEAREST_HALF_UP, has its `snap_to_pixel` arithmetic inlined; other modes still call
  `snap_to_pixel`. `screen_position_for` reads the default once per call and shares the same code.
  The two error messages moved into helpers only to keep the function under ruff's locals limit.
  No skip-if-unchanged memoization (small extra gain, more risk): not added.
- **Test gap**: tests asserted the positions (every snap mode, term by term) but nothing counted
  the work per sprite, so a per-sprite settings read was invisible.
  `test_frame_reads_the_default_snap_mode_once_for_the_whole_group` counts context reads and
  failed on the base (50 > 1). The existing per-mode equivalence tests
  (`test_frame_positions_equal_the_per_sprite_snap_of_every_term`, 5 modes x 6 cameras x 4 shakes)
  prove the inlined arithmetic equals `snap_to_pixel`.
- **Defect class**: a value fixed for the frame re-read per sprite. Invariant: the count test above.
- **Sweep**: collision's `snapped_world_position` / `get_collision_rect` /
  `collision_rect_offset` (`resolve_snap_mode` per call) are called one sprite at a time from game
  code, debug panels and ball physics, never in a loop over a group in the engine, so there is no
  loop to hoist from without changing their public signatures (not changed; uncovered by this fix).
  Other `resolve_snap_mode` users: none in `src/` outside `collision/detection.py` and `world.py`.
- **Timing** (owner's method: 36 alternating before/after runs, 200 calls each, 3 dropped at each
  end of each side, median and range of the rest; 1000 world sprites; run through the shared
  queue; before = base `world.py`, after = this branch, same process; results compared rect by
  rect, dirty and visible first):

| Side | Median (us per call) | Range (us) | Runs kept |
| --- | --- | --- | --- |
| before (base `world.py`) | 697.0 | 687.9-708.1 | 30 |
| after (this branch) | 539.6 | 530.3-554.4 | 30 |

  Ratio after/before 0.774; the rect, visible and dirty of all 1000 sprites were equal after the
  first call on both sides. **Indicative only**: the shared gate queue was held by other
  projects' runs for over an hour, so this table was measured WITHOUT the queue, on a loaded
  machine (the alternation cancels most of the load, as the narrow ranges show). Re-run through
  the queue before citing it:
  `~/.claude/tools/gate_queue.py run --label "glitchygames world-positioning timing" -- uv run python <timing.py> <base world.py>`
  (script: scratchpad `world-positioning-reads-settings-once/timing.py`; base `world.py` from
  `git show HEAD~1:src/glitchygames/world.py`, the commit before this fix).
