# Camera & World

`glitchygames.camera` (`Camera2D`, `ParallaxLayer`) and `glitchygames.world` (the world-space
sprite rules and the positioning step) together let a game scroll. A scene has one `Camera2D`; a
sprite that declares itself a *world sprite* keeps a position in the world, and the engine works
out where on the screen it is drawn. Where these steps sit in a frame:
[How a frame runs](../../architecture/playback/how-a-frame-runs.md).

## World sprites

A sprite lives in world space when its class declares `COORDINATE_SPACE = CoordinateSpace.WORLD`
(`glitchygames.world`). `is_world_positioned` looks only at that declaration: any other sprite,
one with no `COORDINATE_SPACE` included, is in screen space (a HUD or UI sprite) and the
positioning step skips it.

- **It keeps `world_x` and `world_y`**, the world position of its top-left corner. They may be
  floats and plain attributes or properties; `WorldPositioned` is the protocol the engine reads
  them through. A sprite that declares world space without them raises a `TypeError` naming its
  class when it is positioned.
- **The engine is the only writer of its `rect`.** Each frame it writes `rect.topleft`, `dirty`
  and `visible` (below), and nothing else.
- **Hide it with `hidden = True`**, never `visible = False`: the engine owns `visible`, and
  writes it from the screen test and `hidden` every frame. A world sprite need not declare
  `hidden`; a missing one counts as False.

!!! warning "Never read a world sprite's `rect` in game logic"

    In `dt_tick` or an event handler, `rect` is where the sprite was last drawn, not where it is.
    Read `world_x` and `world_y`, `snapped_world_position`
    ([Collision](../collision/index.md)) or the collision rect.

!!! tip "The pose rule"

    Draw a sprite's pose (its image, and so its hitbox) in `dt_tick`, before collision: `update()`
    runs after collision and does only visual work. Collision resolution also belongs in
    `dt_tick`.

## Positioning and culling

`position_world_sprites(sprites=..., camera=..., screen_size=...)` runs once per frame, after the
camera is aimed and before the render. For each world sprite it works out the screen top-left:

```text
snap(world) - snap(camera) - snap(WORLD shake offset) + draw_offset
```

(`screen_position_for` does it for one sprite). Sprite and camera are snapped separately, each
with the sprite's snap mode, so sprites that move with the camera keep a constant spacing instead
of shimmering by a pixel. `draw_offset` must be whole pixels (ints); a fractional one raises a
`TypeError`.

Then it writes, and only when a value changes:

- `rect.topleft`, marking the sprite for redraw through `mark_dirty_for_redraw` (a sprite pinned at
  `dirty = 2` keeps that mode);
- `visible`, which is true when the sprite's rect overlaps the screen grown by
  `CULL_MARGIN_PIXELS` (32) on every side, and `hidden` is not set. It is written only on a change
  because setting `visible` marks the sprite dirty.

A scene reaches this step through the engine; a game never calls it.

## Pixel snapping

A world position is converted to whole pixels with a `PixelSnapMode` (`glitchygames.pixel_snap`):

| Mode | Behavior |
|---|---|
| `NEAREST_HALF_UP` (the default) | Halves round toward +infinity: 2.5 → 3, -2.5 → -2. Suits smooth motion |
| `NEAREST_EVEN` | Python's `round()`: halves go to the even pixel |
| `FLOOR` | Toward -infinity: 2.9 → 2, -0.5 → -1. Suits retro, top-down and platformer games |
| `CEIL` | Toward +infinity |
| `TRUNCATE` | Toward zero: -0.5 and 0.5 both → 0 |

- **`Scene.PIXEL_SNAP_MODE`** is the scene's default (a class attribute). Switching to a scene
  makes its mode the engine context's active default (`set_active_default_snap_mode`).
- **A sprite's own `pixel_snap_mode`**, when it is a `PixelSnapMode`, wins over the default for
  that sprite (`BallSprite` takes it as an argument). Anything else counts as unset.
- **One read per frame.** `position_world_sprites` reads the active default once for the whole
  group, since it cannot change while the loop runs, and snaps the camera position and the shake
  offset once per mode in use, not once per sprite.
  Parallax layers snap the camera position with the same active default, so a background never
  shimmers against the sprites.

## Camera

`Camera2D(screen_width, screen_height, *, smooth_factor=0.1, lead_x=0.0, lead_y=0.0,
visibility_margin=64.0, shake_intensity=1.0)` is the scene's `self.camera`. `world_x` and
`world_y` are its top-left in world space.

### Following a target

`camera.follow(target=sprite, axes=FollowAxes.X)`, normally in `setup()`, declares the sprite the
engine aims the camera at each frame; the game never calls `update()` for it.

- **`FollowAxes`** is a flag: `X`, `Y` or `BOTH` (the default). An axis not followed keeps the
  camera where it is (only the bounds still clamp it): a side-scroller follows `X` and keeps its
  `y`.
- The target must have `world_x` and `world_y`; `follow` checks at the call and raises a
  `TypeError` otherwise.
- The camera holds the target strongly. A target that is killed or removed keeps the camera aimed
  at its last position: call `follow` again with the new sprite on respawn.
  `follow(target=None)` stops following and resets the axes to `BOTH` unless `axes` is passed.
- **`Scene.camera_target()`** is the hook the engine reads: it returns `(world_x, world_y)` of the
  follow target, or `None` for a manual camera. Override it to aim anywhere (a point between two
  players, a cutscene focus); the engine applies the follow axes to whatever it returns.
- **Smoothing and lead.** Each frame the camera moves toward its goal (the target minus `lead_x`
  and `lead_y`) by `1 - (1 - smooth_factor) ** (dt * 60)` of the distance, which is independent
  of the frame rate; `smooth_factor` 1.0 snaps. `snap_to(target_x, target_y)` moves at once
  (setup, teleports). `set_bounds(min_x=..., ...)` clamps the camera; `None` leaves an edge
  open.

A game that moves the camera itself calls `camera.update(target_x, target_y, dt)`. If it does that
while the engine also aims the camera, the engine logs one warning for the scene and aims anyway.
`aim_at`, `advance_shake` and `begin_frame` are engine hooks, public only because the scene
manager calls them from another module; games never call them.

### Shake

`Scene.shake(Shake(...), targets=ShakeTarget.WORLD | ShakeTarget.SCREEN)`
([effects](../effects/index.md)):

- `ShakeTarget.WORLD` (the default) moves the camera-positioned sprites and the parallax layers;
  the HUD stays still. `camera.world_x` and `world_y` are never shaken, so game logic is
  unaffected. A scene that is not the active scene raises a `RuntimeError` for WORLD (use
  `SCREEN` from a transition cue). If nothing is drawn from the camera (no sprite positioned
  through `apply()`, no parallax layer, no world sprite) it logs one warning that the shake has no
  effect.
- `ShakeTarget.SCREEN` moves the whole presented frame, HUD and transitions included.
- The shake offset is snapped with the same mode as the sprites, so a +/-0.5 shake is not
  mirrored. A camera nothing moves (a scene that never scrolls, or a follow game after game over)
  still advances its shake, once per frame, at the end of the frame, and its layers follow it.
- Parallax layers scroll from the shaken camera position, so each shakes in proportion to its
  scroll factor: a static sky never shakes.

### Converting and culling by hand

`apply(world_x, world_y)` converts a world point to a screen point (rounded, shake included) and
marks the camera as applied; `world_to_screen` is the same without the mark (for tools such as
the debug overlay). `is_visible(world_x, width, world_y=0.0, height=0.0)` tests a rect against the
viewport grown by `visibility_margin`; with a `height` of 0 it checks x only. The engine's own
positioning does not use these: it uses the steps above.

## Parallax layers

`camera.add_background_layer(scroll_factor=..., draw_function=..., layer_depth=..., groups=...)`
adds a `ParallaxLayer`: a screen-sized transparent sprite that scrolls at `scroll_factor` times
the camera's speed (0.0 is static, 1.0 moves with the foreground). `layer_depth` is its z-layer;
lower is further back.

### The draw function contract

`draw_function(surface, offset_x, offset_y)` draws the layer onto a cleared, fully transparent
surface. The offsets are the snapped camera position times `scroll_factor`.

!!! warning "A draw function depends only on its arguments, unless the layer is `animated=True`"

    The layer calls the function again only when the offset changes (a static layer, scroll factor
    about 0, draws once, in its constructor) and otherwise keeps the last drawing, so a still
    camera costs no drawing. A drawing that also depends on anything else (time, randomness, game
    state) must pass `animated=True`: it is then redrawn every time the camera updates its layers,
    every frame.

A scrolling or animated layer stays `dirty = 2`, so LayeredDirty blits it every frame; a static,
non-animated one is `dirty = 1` (blitted once).

### Bands

`band=pygame.Rect(...)` is the rect, in layer pixels, the draw function ever draws into. Only the
band is cleared and blitted (the layer's `rect` and `source_rect` become the band), so a layer
that draws a strip (a ground line, a skyline) costs the strip, not the screen. Rules:

- Everything outside the band must stay transparent. `verify_band=True` checks that after every
  draw and raises `ValueError` naming the layer and the rect it drew outside the band. Without it
  a draw outside the band is silently never shown. The games turn it on in strict mode, which
  the tests run in.
- A band not inside the layer's surface raises `ValueError`.
- A banded layer's recorded `rect` is its band, not the screen.
- Nothing may rely on a larger layer being dirty to repaint what is under a band: a static layer
  or background that survives only because something larger is redrawn over it shows stale pixels
  once that layer is banded
  (`bugs/2026-12-28-parallax-layers-draw-less.md` has the sky-gradient case).

### Opaque layers

`opaque=True` is for a layer whose draw function paints every pixel of its band (a sky): its
surface then has no per-pixel alpha, in the display's pixel format. The browser's pygame blits a
per-pixel-alpha surface about 21 times slower than the desktop's, while an opaque same-format
blit costs the same on both (Brave Adventurer's sky layer alone was 4.3 ms of a 16.7 ms frame:
`bugs/2026-12-29-brave-sky-layer-per-pixel-alpha.md`). The default is `False`, a transparent
layer, as before. Rules:

- The draw function must cover every pixel of the band (the whole layer without one) at full
  alpha. An opaque surface is not cleared before a redraw, so a pixel the function leaves alone
  keeps what the last drawing put there. Nothing checks this: there is no alpha to find.
- `reuse_tiles` with `opaque=True` raises `ValueError` (tiles are composed by adding alpha pixels
  onto transparency).
- `verify_band` does not check an opaque layer (outside its band it has no transparent pixels).
- Where the opaque pixels are the transparent layer's, the layer shows the same pixels
  (`tests/test_camera.py`, `TestParallaxLayerOpaque`).

### Hard-edged layers

`hard_edged=True` is for a transparent layer whose art has only fully transparent (alpha 0) and
fully opaque (alpha 255) pixels: pixel art drawn with plain fills. The layer is then blitted with
`pygame.BLEND_ALPHA_SDL2` (LayeredDirty blits each sprite with its `blendmode`). pygame's default
blit of a per-pixel-alpha surface takes a slow path in the browser's build; the SDL2 blend on the
same surface is about 8 times faster there (Brave Adventurer's bands: a 300-row blit 1.52 to
0.195 ms: `bugs/2026-12-29-brave-bands-sdl2-blend.md`). The default is `False`: the default blend,
as before. Rules:

- On alpha 0/255 art both blends give the same pixels (a pixel is skipped or copied). For partly
  transparent art the SDL2 blend rounds by up to 1 per channel, so the setting is an opt-in per
  layer, never a default.
- `verify_band=True` checks, after every draw, that a hard-edged layer drew no pixel with an
  alpha from 1 to 254, with or without a band, and raises `ValueError` when it did (the games
  turn it on in strict mode, which the tests run in). Without it nothing checks.
- It composes with `band` (the band is what is blitted) and with `reuse_tiles` (tiles are composed
  onto the layer's surface; the blend is only the layer's own blit).
- `opaque=True` with `hard_edged=True` raises `ValueError`: an opaque layer has no alpha to blend.
- The layer shows the default blend's pixels at every camera position
  (`tests/test_camera.py`, `TestParallaxLayerHardEdged`).

### Reusing tiles

`reuse_tiles=TileAxes.X` (or `TileAxes.BOTH`) is for a layer whose drawing is a pure translation
of itself. The layer then draws screen-sized tiles once and composes each frame from them instead
of calling the draw function whenever the offset changes.

- **`TileAxes.X`**: the draw function's `offset_x` moves the drawing sideways and `offset_y` does
  not move it up or down (a horizontal scroller's layer). **`TileAxes.BOTH`**: both offsets move
  it (a layer scrolling both ways, such as a lawn). `TileAxes.BOTH` cannot have a band.
- **The contract**: drawing at `offset + d`, for a whole number `d` along the tiled axes, shows
  the drawing at `offset` shifted by `d`. A layer that is `animated` cannot reuse tiles
  (`ValueError`).
- **The result equals a direct redraw, pixel for pixel**, and the tests of each opted-in layer
  prove it. A tile is the draw function called once at the tile's origin plus the offset's
  fractional part, so it sees the same numbers a direct redraw does, and a frame adds the one to
  four tiles it is cut from onto the cleared band (adding onto zero copies exactly, alpha
  included).
- **Where it draws directly instead** (never changing a pixel): a negative offset; a fractional
  part within 1e-6 of 0, 0.5 or 1 without being on it (`THRESHOLD_GUARD`, where the rounding of
  `world - offset` depends on the last bit of the sum); and a tile origin whose sum with the
  fraction is not exact. A fractional part of exactly 0.5 is tiled, but keyed by the parity of
  the offset's whole part, because `round()` breaks ties to even.
- **The cache** is per layer, least recently used first out, within `tile_cache_bytes` (default
  `DEFAULT_TILE_CACHE_BYTES`, 32 MiB; the newest tile always stays). `tile_hits` and
  `tile_misses` count how often a frame found its tiles.
- **Whether to opt in is a measurement**: a layer whose band is wide may cost more composed than
  drawn. Brave Adventurer opts its dunes in and not its pyramids or near ground
  ([its page](../../games/brave_adventurer.md#parallax-layers)).

## Reference

::: glitchygames.camera
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.world
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false
