# Collision Pairs Used a Moved Sprite's Old Rect

- **Description**: `CollisionManager.check_overlap` computed each `sprite_a`'s collision rect once,
  before its inner loop, and `check_single` computed its sprite's rect once, so a callback that moved
  that sprite (a knock-back, a teleport, a bounce) left every later pair in the pass tested against
  where the sprite used to be.
- **Status**: Fixed. Reproduced on the base first: a player at (100, 100) overlapping a cog, whose
  callback moves it onto a second cog far away, never met the second cog in the same pass; a
  player moved away from the second cog still collided with it.
- **Root Cause**: the rect was hoisted out of the inner loop as an optimization, and the docstring
  documented the result as intended behavior ("does not change which later sprite_b it is tested
  against"). `sprite_b`'s rect was already read fresh for each pair, so the two sides disagreed.
- **Fix**: the contract is that every pair is tested against where both sprites are when it is
  tested. After each callback the moved sprite's rect is computed again (`check_overlap` for
  `sprite_a`, `check_single` for its sprite). A pair that did not call back costs nothing extra.
  Every game's golden replay and the golden traces still match unchanged
  (`tests/world/test_golden_traces.py`, `glitchygames verify`): no game's callback moves a
  sprite in a way a later pair of the same pass noticed.
- **Test gap**: the only tests of callbacks that change a layer (`TestCallbacksThatRemoveSprites`)
  covered removal; none moved a sprite. The old docstring described the behavior, so it read as
  a spec. Tests: `TestCallbacksThatMoveSprites` (4, each failed first).
- **Class**: a value read once before a loop whose body can change what it was read from
  (a stale hoisted read). Swept in `src/glitchygames/collision/`: `check_overlap` (fixed),
  `check_single` (fixed, same defect), `sprite_b` rects (read per pair already), push-out and
  detection helpers (pure functions of their arguments). Game-side callers of `check_overlap`
  (PaddleSlap balls/paddles and balls/balls, Brave Adventurer enemies and collectibles,
  Clockwork Keep cogs) are covered by their goldens, which are unchanged.

## Follow-up (owner, 2026-12-28): a removed sprite is skipped

- **Decision**: a sprite a callback removes from its layer, or kills (alive in a pygame group when
  the pass began, in none now), is skipped by every remaining pair of the pass, as `sprite_a` and as
  `sprite_b`. A bullet that destroys one enemy no longer hits a second one later in the pass. A
  sprite removed and added back is tested again; a sprite never in a group is not "killed".
  `check_single` skips removed layer sprites and ends when the checked sprite itself is killed
  (it need not be in the layer). The immediate contract (later pairs see the moved sprite, earlier
  pairs are not retested, so layer order matters) is the owner's choice over a collect-then-callback
  design.
- **Tests**: `TestRemovedSpritesAreSkippedForTheRestOfThePass` (9; 7 failed first, the other 2 guard
  the never-in-a-group and removed-then-re-added cases).
- **Sweep of sibling snapshot loops** (callbacks run over a list taken earlier): `CollisionManager`
  both methods (fixed); scene mouse/key dispatch (`scenes/scene.py` `sprites_holding_the_press` and
  `sprites_given_the_release` loops) and `_control_event_handlers` dispatch (`list(...)`) walk
  snapshots, so a sprite removed by an earlier handler in the same dispatch still receives the
  event: uncovered, not changed here (no test, no owner decision). No loop in `transitions/`
  was found.
