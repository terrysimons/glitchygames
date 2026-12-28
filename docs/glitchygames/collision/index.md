# Collision

## What a pass does when a callback removes a sprite

`CollisionManager.check_overlap` (and `check_single`) call your callback for each overlapping
pair, and the callback may change the world: kill a bullet, remove a pickup, move a sprite. The
pass follows these rules, the same whatever the group a sprite is in:

- **A removed sprite is skipped.** A sprite a callback removes from its layer, or kills (it was
  alive in a pygame group when the first callback ran and is in none now), is skipped by every
  remaining pair of the pass, as the first sprite and as the second: a bullet that destroys one
  enemy does not hit a second. A sprite removed and added back is tested again; a sprite added
  during the pass waits for the next one (both layers are snapshots taken at the start).
- **Moved sprites are measured again.** Each sprite's collision rect is worked out once between
  callbacks and the memo is cleared after every callback, so a later pair sees a sprite where a
  callback left it.
- **Nothing is asked before the first callback.** The layers are scanned again only when a
  layer's `version` says a callback changed it, so a pass costs the walks its changes need, not
  one per callback.
- **The kill hook.** A sprite whose groups are all the engine's own `RemovalNotingGroup` (what a
  `Scene` makes when it is given no group; see [Scenes](../scenes/index.md)) says when it leaves
  a group, so the pass asks `alive()` only of a sprite that has been heard leaving one. A sprite
  in a plain pygame group says nothing, so the pass asks `alive()` of it for each pair after the
  first callback. Who is skipped is the same either way; only the cost differs.

## Hitbox bounds

A default hitbox is the visible pixels of the sprite's image. The bounds are measured once per
frame image (not for every sprite and call); a sprite whose image is drawn once declares
`IMAGE_IS_FIXED = True` (see [Sprites](../sprites/index.md#a-fixed-image-image_is_fixed)).

## Reference

::: glitchygames.collision
    options:
      heading_level: 2
      inherited_members: true
      show_submodules: true
