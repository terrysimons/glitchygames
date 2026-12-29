# Sprites Could Not Declare That Their Image Never Changes

- **Description**: The engine measures a sprite's visible-pixel bounds (the hitbox default) on
  every call, because it cannot know whether the sprite redraws into its image. A sprite drawn
  once and never changed paid the same price as one that redraws its pose every frame.
- **What was seen**: Follow-up to bugs/2026-12-28-hitbox-bounds-were-measured-again-for-every-sprite-and-call.md
  (Bundle 10): Brave's `GoldScarab` was fixed with its own `get_hitbox_world_rect`, a special case
  no other sprite could reuse; Clockwork Keep's `MovingGear` (drawn once, measured by the floor's
  rider test on every tick) measured every call.
- **Status**: Fixed (the owner, 2026-12-28: "Yes, add the opt-in").
- **Root Cause**: `opaque_bounds` is deliberately uncached per surface (several games redraw a
  pose into one surface), and nothing let a sprite say its surface is never drawn into, so the
  only safe answer was to measure every time.
- **Fix**: `RootSprite.IMAGE_IS_FIXED` (class attribute, `False` by default). For a sprite that
  says `True`, `RootSprite.fixed_image_opaque_bounds()` measures the image on first use and keeps
  `(surface, bounds, fingerprint)`; `collision.bounds.sprite_opaque_bounds(sprite, image=...)` is
  now the one place `get_collision_rect` and `get_sprite_collision_rect` measure through.
  `GoldScarab` lost its special case and `MovingGear` opted in.
- **Checked, not trusted**: with `GLITCHYGAMES_CHECK_FIXED_IMAGES=1` the first use also hashes the
  pixels and each later use compares: a draw into the image raises `FixedImageChangedError` naming
  the sprite class. The variable is read at each use (never at import); the test harness
  (`tests/harness.py`) sets it, a player's run leaves it unset (no hash is taken, and a breach is
  then simply not seen, the kept bounds being stale). Documented in
  docs/glitchygames/sprites/index.md ("A fixed image") and CLAUDE.md.
- **Replacing the image**: allowed always. The kept answer is used only while `sprite.image` is
  the surface it was measured from (compared by identity at each use) and `RootSprite`'s image
  setter also drops it. So a replacement through something other than that setter cannot serve
  stale bounds: `AnimatedSprite` overrides the `image` property and writes `_gg_image` itself
  (frame changes, `set_frame`), and the identity compare covers it
  (`TestFixedImageDeclarationOnAnimatedSprite`; with the compare removed it fails:
  `Rect(2, 10, 6, 5) == Rect(0, 0, 9, 9)`). `AnimatedSprite` does not declare it, and its own
  hitbox path (`SpriteFrame.opaque_bounds`) never reaches this cache.
- **Limitation**: only a replaced surface or a draw through pygame into the same Surface object
  is covered. Replacing the surface with one of another object but the same size and pixels
  merely re-measures once. A draw that happens before the first use is the fixed picture.
- **Test gap**: nothing counted measures for a sprite known to be unchanging, and nothing could
  fail when a sprite that claimed it was drawn into.
- **Tests** (all failed first on the base with only the attribute stubbed: `10 == 1`, `2 == 1`,
  `DID NOT RAISE FixedImageChangedError`): `tests/collision/test_collision.py`
  `TestSpritesCanDeclareAFixedImage` (measured once, undeclared measured every time, screen
  sprite path, same rect as measuring, image replacement, the trap on, the trap off with no hash
  taken, only `1` turns it on, check turned on later), `tests/sprites/test_animated_sprite.py`
  `TestFixedImageDeclarationOnAnimatedSprite`, and per opted-in sprite a test that draws 600
  frames and asserts the pixels never change: `test_gold_scarab_image_never_changes_while_it_bobs`,
  `test_gear_declares_its_image_fixed_and_never_draws_into_it`.
- **Class**: a value derived from data that cannot change is recomputed because the engine cannot
  tell. The invariant: a sprite may declare its image fixed, and the engine holds the declaration
  to account at every use under the harness, so the suite fails on a wrong one.
- **Sweep** (every sprite class in the games and demos; "measured" = reaches the generic
  `opaque_bounds` path):
  - Opted in: Brave `GoldScarab`, Clockwork `MovingGear`.
  - Rejected, redraws into its image: Brave `Player`, `Cobra`, `Scarab` (rolling), `Scorpion`
    (redrawn every tick, changes when it turns), Clockwork `Tinker` and `CogCollectible` (spinning
    teeth), `BasePaddle` (a sprite-file paddle redraws as its animation advances; a rectangle
    paddle is drawn once but a class cannot say which: per-instance declaration is open).
  - Rejected, drawn once but never measured (the declaration would save nothing): Brave
    `GroundSegment`, `StoneWall`, Clockwork `Platform`, `Elevator`.
  - Not on the generic path: every `AnimatedSprite` (Papyrus's sprites, Zombies, mascot demo; frame
    path, already cached per frame); Mr. Muncher and Drawing Fire (no collision rect calls found);
    UI sprites (Brave `TitleBackdrop`, `GameChoiceCard`, Mr. Muncher scenery, Zombies' pictures).
  - Debug overlay (`debug/panels.py`) measures every sprite's rect while open; a declared sprite is
    served from the kept bounds there too.
- **Timing** (unqueued, indicative, `uptime` load averages 15.6 / 15.1 / 18.6, shared machine; one
  `get_sprite_collision_rect` call, median of 9 runs of 50,000): 20x20 image 1.76 us -> 1.19 us;
  64x64 image 9.64 us -> 1.09 us. The performance round measures properly.
