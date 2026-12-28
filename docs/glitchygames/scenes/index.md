# Scenes

## The scene's sprite group

A `Scene` given no group makes the engine's own: `RemovalNotingGroup` (in `sprite_calls.py`), a
`DirtyAreaGroup` (in `dirty_area_group.py`) that is a pygame `LayeredDirty`. Games and demos use
it as it comes.

- **Removals are noted.** Every `kill()`, `remove()` and `empty()` goes through one door, so a
  walk over the group (the tick, the input dispatch, a collision pass) learns who left or joined
  without asking each sprite whether it is still a member. A sprite removed during a walk gets
  no more of it; one removed and added back is called; one added waits for the next walk.
- **A busy frame is covered at once.** With more than `DIRTY_SPRITE_LIMIT` dirty sprites the
  group redraws the one clipped box around all of them, which costs less than merging each
  sprite's rects. The limit is a count, never a time, and the pixels are the same either way.
- **A group of your own still works.** A plain pygame group handed to a scene is used as it is:
  the walks ask each sprite about membership (slower, same result), and a plain `LayeredDirty`
  is turned into a `DirtyAreaGroup`.
- **The class is asked once, not each frame.** `Scene.tick_sprites(dt=...)` and `Scene.update`
  decide per sprite class what to call (`SpriteHandlerPlans`), so a sprite class with no
  `dt_tick` or only the engine's empty `update_nested_sprites` costs nothing per frame.
- **The mouse hit test** keeps one list of the group's rects (`hit_test_rects.py`) and rebuilds it
  only when the group's sprites change or a sprite assigns a new `rect` object.

The details and the measurements are in
[the event system](../../architecture/event_system.md) and
[how a frame runs](../../architecture/playback/how-a-frame-runs.md).

## Reference

::: glitchygames.scenes
    options:
      heading_level: 2
      inherited_members: true
      show_submodules: false
      members: false

::: glitchygames.scenes.scene
    options:
      heading_level: 2
      inherited_members: true
      show_submodules: false

::: glitchygames.scenes.builtin_scenes.pause_scene
    options:
      heading_level: 2
      inherited_members: true
      show_submodules: false

::: glitchygames.scenes.builtin_scenes.game_over_scene
    options:
      heading_level: 2
      inherited_members: true
      show_submodules: false

::: glitchygames.scenes.builtin_scene
    options:
      heading_level: 2
      show_submodules: false
