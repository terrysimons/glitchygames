# Games Did Not Declare Their Fixed Images

- **Description**: `RootSprite.IMAGE_IS_FIXED` (bugs/2026-12-28-sprites-could-not-declare-a-fixed-image.md)
  lets a sprite skip re-measuring its hitbox. The owner's call, 2026-12-28 ("Yes, games opt in"):
  every game sprite whose image never changes after setup declares it.
- **Status**: Fixed. **Result: no measurable speed gain**, and the audit says why.
- **Stale premise**: the brief said no game declares it; Brave's `GoldScarab` and Clockwork's
  `MovingGear` already did (bugs/2026-12-28-sprites-could-not-declare-a-fixed-image.md), and that
  record already listed the four terrain classes as never measured.
- **Confirmed on the base**: `GroundSegment`, `StoneWall` (Brave), `Platform`, `Elevator`
  (Clockwork) are drawn once and did not declare it (`IMAGE_IS_FIXED is False`); the new tests
  failed first (`assert False is True`, 4 cases). `GoldScarab` and `MovingGear` already declared it.
- **Evidence, per class** (a counting wrapper on `sprite_opaque_bounds`, run over every golden
  replay, 8 recordings, GLITCHYGAMES_CHECK_FIXED_IMAGES unset; script kept out of the tree):
  - Brave classic: `GoldScarab` 18,663 (declared), `Scarab` 6,726, `Player` 3,541, `Cobra` 2,100,
    `Scorpion` 1,260 (all redraw their pose every tick: rejected).
  - Clockwork: `Tinker` 3,488, `CogCollectible` 1,856 (both redraw every tick: rejected).
  - PaddleSlap: `BallSprite` 8,560, `VerticalPaddle` 1,127 (engine `game_objects`, not game code:
    the ball recolors and a sprite-file paddle animates; a rectangle paddle is drawn once but a
    class cannot say which instance it is: per-instance declaration is an open owner question).
  - Brave Papyrus, Drawing Fire, Mr. Muncher, both Zombies goldens: 0 (animated sprites use the
    frame path; the others never ask the engine for a collision rect).
  - Declared now (image drawn once in `__init__`, no later `image` write, no animation; grep of
    every `.image` use in both games; per class a test draws 600 frames and asserts the pixels never
    change, and that many collision rects measure once): Brave `GroundSegment`, `StoneWall`;
    Clockwork `Platform`, `Elevator`.
  - Considered, not declared, never measured so nothing to save: Mr. Muncher `Sprocket`, `Picture`,
    `SidePanel`; Brave `TitleBackdrop`, `GameChoiceCard` (redrawn on select); Zombies pictures;
    mascot demo pieces (animated).
- **Why no gain**: the games collide terrain with raw rects in their own code
  (`brave_adventurer_core/scene.py`, wall and ground tests), not through
  `get_sprite_collision_rect`, so those four classes are never measured (0 calls in every golden).
  The only declarable class the engine does measure, `GoldScarab`, was declared already.
- **Timing** (Brave classic golden, 472 frames, 6 alternating runs, unqueued on a shared machine,
  before = the four declarations cleared at import): `Collision.check_overlap` 71.4 us/frame
  (69.7-83.7) -> 74.9 (73.3-76.1); whole frame 1022.0 us (1001-1140) -> 1022.3 (1004-1059).
  Identical within noise, as the counts predict.
- **Test gap**: nothing recorded which sprite classes the engine measures, so the opt-in's reach was
  unknown. **Class**: derived-from-unchanging-data recomputation (as the parent record). **Sweep**:
  above, every sprite class in games and demos. **Invariant**: the harness trap
  (`GLITCHYGAMES_CHECK_FIXED_IMAGES=1`) fails the suite on any declaration that is wrong.
- **Tests**: `TestTerrainDeclaresItsImageFixed` (Brave, `test_brave_adventurer_hitboxes.py`),
  `TestStaticTerrainDeclaresItsImageFixed` (Clockwork, `test_clockwork_keep.py`).
- **Owner's decisions, 2026-12-28**: keep the four declarations; no per-instance flag for the
  rectangle paddle for now (the ball recolors, so it cannot be declared). Kept as an idea in
  plans/future-work.md ("Performance and pacing").
