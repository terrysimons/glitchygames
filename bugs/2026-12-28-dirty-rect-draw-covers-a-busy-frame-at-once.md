# A Busy Frame's Dirty Area Was Merged One Sprite at a Time

- **Description**: `Scene.render` draws the scene's group (`LayeredDirty.draw`), whose dirty-area
  step (`_find_dirty_area`, pygame-ce sprite.py) takes each dirty sprite and its previous rect in
  turn and merges it into the list of pending rects (`collidelist`, `union_ip`, `del`, an append).
  The step costs more than linearly in the dirty sprites (each merge scans the pending list), and
  every clean sprite is then checked against all of the pending rects (`collidelistall`).
- **What was seen**: the performance round's stress scene (30% of the sprites moving, the camera
  scrolling), 2026-12-28: render was 41% of a frame at 300 sprites, 57% at 1000 and 78% at 3000
  (13.2 of 17.0 ms). A prototype (one bounding box past K dirty sprites) took 1000 sprites
  scrolling from 2.97 to 1.38 ms and 3000 from 16.8 to 4.0 ms, with the last frame's display hash
  identical.
- **Status**: Fixed (a performance fix: the pixels are unchanged; the rects `Scene.render` returns
  are not, past the limit).
- **Root Cause**: no bound on the merge. Confirmed on the base by counting what the draw returns:
  60 separated dirty sprites on a scene's group, second draw: 60 rects
  (`test_a_scenes_group_covers_a_busy_frame_with_one_rect`: `60 == 1` failed first).
- **Fix**: `glitchygames.dirty_area_group.DirtyAreaGroup`, a `LayeredDirty` whose `_find_dirty_area`
  walks only the dirty sprites and, with more than `DIRTY_SPRITE_LIMIT` (75) of them, replaces the
  merge with one rect: the bounding box of every dirty sprite's rect and old rect and of any rect
  already pending (a removed sprite's), each clipped to the group's clip first and left out when
  empty (so a sprite far off screen, or outside a partial-screen group's clip, does not stretch the
  box). At or under the limit it is pygame's own loop, copied (with attribution) because the
  stubs do not declare the method to call through to; a test compares its rects with pygame's own
  group's. The area is a superset of pygame's, and all of it is cleared with the background and
  redrawn from the sprites, so the pixels are the same. The limit is a count, never a time
  (BUGS.md #190: pygame's own timing switch was nondeterministic); it is the instance attribute
  `dirty_sprite_limit`, so a test can lower it or raise it to "never". `RemovalNotingGroup` (the engine's one group, `sprite_calls.py`, which every scene and member
  scene constructor makes) now subclasses `DirtyAreaGroup`, so it both notes removals and covers
  busy frames (merged after the removal hook landed in Bundle 10). `Scene` makes its default
  group one, and `pin_dirty_rect_drawing` (the `all_sprites` setter, so a group given to the
  constructor or assigned later, PaddleSlap's included) turns a plain `LayeredDirty` into one by
  assigning its class: the scene must keep the very object a game gave it. It swaps to
  `DirtyAreaGroup`, not `RemovalNotingGroup`: the swap is safe only because `DirtyAreaGroup` has no
  per-instance state (the removal group's walk logs are set up in `__init__`), so such a group is
  drawn with the busy-frame cover and its walks fall back to asking membership per sprite
  (correct, slower). A subclass of `LayeredDirty` a game defines is left alone (pygame's step).
  Tests: `test_a_game_provided_plain_group_is_drawn_walked_and_has_a_known_speed_path`,
  `test_the_engines_group_notes_removals_and_covers_busy_frames`,
  `test_a_group_class_a_game_defines_keeps_its_own_class`.
- **Who reads the rects**: only `SceneManager._update_display` (`pygame.display.update(rects)`)
  and `glitchygames.testing.full_repaint` (None versus a list). Nothing records or compares them:
  grep of `\.rects\b` in src and tests. A busy frame now presents one larger rect instead of many
  small ones (every window is SCALED, which presents the whole surface on any update, and the
  browser's canvas shows all of it, so the present's cost does not change).
- **The brief's premise that goldens stay well under 50 dirty sprites per frame is not true**
  (most dirty sprites any frame's dirty-area step saw, golden replayed headless): PaddleSlap 6,
  Clockwork Keep 29, Zombies 5, Drawing Fire 0 (its own drawing), Brave Adventurer classic and
  Papyrus 109 (420 of 470 draws over the limit), Zombies' neighborhood 76 (1178 of 2307), Mr.
  Muncher 267 (3 of 2069). Those draws now return one rect; their pixels are the same (the
  full-repaint sweep and `verify` below).
- **Test gap**: tests checked the sprites' state and (golden sweep) that each frame equals a full
  repaint, but nothing checked how the dirty area was found, so an unbounded merge was invisible,
  and no test compared a frame covered one way with a frame covered the other.
  New (tests/scenes/test_dirty_rect_drawing.py): the one-rect cover past the limit; pygame's
  rects at the limit; every scene group however given; a far-off-screen sprite; a clipped group;
  a removed sprite's pending rect; the rects up to the limit equal pygame's own, including a
  sprite never drawn; and `test_every_frame_equals_a_full_repaint_whatever_the_limit`: per frame,
  120 sprites (3 layers) moved, hidden, shown and removed, for limits 1, 50 and never, whole
  and clipped, a fresh random seed plus four saved ones. Planted defects the last one catches
  (20 and 17 of its cases failed): skipping the old rects; not covering the pending rects.
- **Defect class**: a per-frame step whose cost grows faster than its input and has no bound.
  Sweep: every draw of a scene's sprites goes through `Scene.all_sprites` (`git grep` of
  `\.draw(` on groups: `Scene.render` and the Brave Adventurer, Clockwork Keep and Mr. Muncher
  `render` overrides, all on the scene's group): covered. Other LayeredDirty groups exist
  (sprites' default groups, dialogs) but none is drawn except through a scene. The other
  superlinear per-frame step the audit found, the collision pair walk, is a separate item.
  The invariant that catches the class: the per-frame equality with a full repaint above, for
  every limit.
- **Benchmark**: `test_benchmark_scene_render_with_three_hundred_of_one_thousand_sprites_moving`
  (tests/benchmarks/test_benchmarks.py).

## Pixels, per frame

120 frames of the stress scene through the real engine (fixed dt), the display's sha256 after
every frame, at 300, 1000 and 3000 sprites, scrolling and still, for limit 1, 50, 75 and never, each
against pygame's own step on the same group (24 comparisons of 120 frames):
every frame identical. (Scratch harness, not committed: `worker.py` and `identity.py` in the
builder's scratchpad `dirty-rect/`.)

## Timing: INDICATIVE ONLY (unqueued, on a heavily loaded machine)

Per the Ledger's change of brief (the shared queue was clogged; the performance round measures
every fix in its own holds), these were not run through the queue. Load averages while they ran
were 17 to 112 (one-minute, per the `load` column), so read the ratios, not the milliseconds. The
curve and the table are the scratch scripts `curve.py` and `timing.py` (builder's scratchpad
`dirty-rect/`).

**The curve that picks the limit** (`curve.py`: one `group.draw` with D dirty sprites of 1000 on an
800x480 surface, each moved a pixel per draw; pygame's own step against one box; alternating, order
rotated, 31 rounds, fastest and slowest 10% dropped, median per draw):

| dirty (of 1000) | scattered: pygame | scattered: one box | box / pygame | clustered: box / pygame |
|---:|---:|---:|---:|---:|
| 5 | 143 us | 168 us | 1.18 | 0.98 |
| 10 | 158 | 272 | 1.72 | 0.99 |
| 20 | 194 | 400 | 2.06 | 0.92 |
| 30 | 225 | 396 | 1.76 | 0.80 |
| 40 | 266 | 400 | 1.50 | 0.70 |
| 50 | 304 | 400 | 1.32 | 0.91 |
| 75 | 411 | 407 | 0.99 | 0.92 |
| 100 | 501 | 410 | 0.82 | 0.89 |
| 150 | 601 | 412 | 0.69 | 0.88 |
| 300 | 583 | 419 | 0.72 | 0.75 |
| 600 | 642 | 441 | 0.69 | 0.69 |

The box costs about the same whatever the count (it redraws the area), pygame's merge grows with
the count. Scattered sprites (the box's worst case: the box is nearly the whole screen) break even
at 75 dirty sprites; clustered ones already win at 5 to 10. So the limit is **75**: below it the
box loses up to 2x on scattered sprites, from it up it wins. (The brief's 50 loses 32% at 50
scattered.) Smaller scenes break even later (the 300-sprite still scene, about 90 dirty, was 4%
slower in the table below, inside its noise), which is the cost of a count-only rule; the redraw is
cheap there in absolute terms (about 0.15 ms of render).

**End to end** (`timing.py`: the stress scenes through the real engine, fixed dt, 10 alternating
runs of 100 frames per side, order rotated, fastest and slowest 10% of the runs dropped, median of
the runs' median frame time; pygame's own step against limit 50. The committed limit is 75, which
acts the same here: these scenes have about 90 or more dirty sprites a frame):

| scene | frame: pygame | frame: one box | frame ratio | render stage ratio |
|---|---:|---:|---:|---:|
| 300 sprites, scrolling | 0.576 ms | 0.402 ms | 0.70 | 0.47 |
| 300, still | 0.377 | 0.392 | 1.04 | 1.10 |
| 1000, scrolling | 2.938 | 1.267 | 0.43 | 0.20 |
| 1000, still | 1.361 | 1.138 | 0.84 | 0.64 |
| 3000, scrolling | 16.605 | 3.518 | 0.21 | 0.11 |
| 3000, still | 5.723 | 3.313 | 0.58 | 0.33 |

(Machine load while each ran: 17, 17, 29, 36, 80, 112.) Not measured: the owner's full 30-run
method through the queue, the brief's table's 300-sprite and 1000-sprite figures on a quiet machine.
