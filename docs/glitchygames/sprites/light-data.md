# Light data in sprite files

!!! warning "Planned, not built yet"

    This page describes sprite format version 2 as planned (2026-11-24). Nothing on it is
    implemented: today's engine reads version 1 and refuses version 2 files. The plan, with every
    decision, change and test, is `plans/2026-11-24-sprite-light-data.md` in the repository.

A sprite file stores flat, unshaded art; a scene with lights shades it as it draws, with real
light (see [Lit and unlit](index.md#lit-and-unlit-which-surface-when)). To do that, the engine
needs to know the shape of each pixel's surface and what it is made of. Without help it guesses
the shape from the silhouette. Light data lets the art say it instead:

- **`depth`**, a depth map under a frame's `pixels`: how far each pixel stands out toward you, so
  the engine knows which way it faces;
- **glow** per palette color: how much of the color is the pixel's own light;
- **shininess** per palette color: how strong and sharp a highlight it shows;
- **`mode = "unlit"`**: this sprite is never lit (a HUD icon, a painted backdrop);
- **heat** per palette color, in a `[physics]` section: how hot or cold a part is, for the game's
  physics (fog, melting ice, creatures drawn to warmth).

All of it is optional. A file without light data looks exactly as it does today, and older files
keep loading.

## The palette: one color, one entry

A sprite's `[colors]` table is its **palette**: a list of entries, each a glyph, exactly one color,
and optional properties (glow, shininess, heat). Three rules make it work:

- **Every color in a palette is unique.** So a glyph and its color name each other, and every
  pixel's properties follow from its color, even after you paint, fill or paste. For a gradient,
  use shades one step apart, such as (200, 40, 40) and (200, 40, 41): to the eye they are the same,
  to the palette they are two entries, each with its own properties.
- **Every color in the sprite is in its palette.** A pixel whose color is missing is an error that
  names the color and where it first appears. An entry whose color no frame uses is fine: it does
  nothing.
- **The transparency key is always declared.** Every palette has `[colors."█"]`, exactly
  (255, 0, 255) at alpha 0, even if no pixel is transparent; saving always writes it. It can carry
  no glow, shine or heat, and no other glyph may be magenta at any alpha (see below for why). A
  see-through color of your own is a different thing, described next.

### The key versus per-pixel alpha

Colors of any alpha, from 0 (fully see-through) to 255 (solid), are a normal part of the format for
sprites that need per-pixel alpha. A sprite may have, say, `.` = (0, 0, 0) at alpha 0 beside
half-transparent glass, and keeps both exactly. Such a color is not the key:

- **The key `█`** is reserved: it is always exactly (255, 0, 255) at alpha 0, it means "nothing
  here", and inside the engine it keeps its old form, so collisions treat a sprite exactly as they
  always have.
- **A see-through color** is ordinary per-pixel alpha: saved with its own glyph and exact color,
  drawn invisible at alpha 0 (or half-visible in between), and left out of the sprite's visible
  outline as today.

Saving matches every pixel by its exact color, so only the key is ever written `█`, and your own
see-through colors come back exactly as you drew them.

Properties belong to the palette entry, never to single pixels: everything drawn in that color has
them.

### Two glyphs with the same color

| Where | What happens |
|---|---|
| A version 2 file | it does not load; the message names both glyphs, the color, and a free shade to use instead |
| An older file | it loads, with a warning naming the pair |
| Saving an older file | the second glyph of each pair gets the nearest unused shade, one step on one channel, and the save tells you; nothing is merged |
| Painting in Bitmappy | cannot happen: painting a color already in the palette paints that entry, and a new color adds a new entry |
| A sprite the AI made | the same nudge as saving an older file, reported |
| An older file's opaque magenta under another glyph (`.`, `@`) | it is the transparency key, and becomes `█` when loaded |
| An older file's half-transparent magenta | it shows half pink when loaded, and is nudged one shade off magenta when saved, so it is kept |

A shade one step apart, (67, 178, 104) and (67, 178, 105), looks the same to the eye, so the nudge
changes nothing you can see.

### The transparency key: why (255, 0, 255, 0), and why magenta is reserved

The key is exactly red 255, green 0, blue 255 and **alpha 0**; all four numbers are its identity:

```toml
[colors."█"]
red = 255
green = 0
blue = 255
alpha = 0
```

And the color (255, 0, 255) belongs to the key alone, at any alpha: no other glyph may be magenta,
opaque or half-transparent. A version 2 file with one does not load; an older file's is nudged one
shade, for example to (255, 0, 254, 128), when you save it, and the save tells you.

Why:

- **The file says what it means.** Alpha 0 means transparent. Older files wrote the key as opaque
  magenta, and a hidden rule made it invisible: confusing for anyone reading the file.
- **Saving used to lose a color.** Any magenta pixel was saved as the key, so a half-transparent
  magenta pixel that showed pink when loaded disappeared after a save. Matching the key on all four
  numbers ends that.
- **Why magenta is still reserved at every alpha.** In every frame the engine treats opaque
  magenta as see-through, so another opaque magenta color would vanish on screen (half-transparent
  magenta does show, as half pink); saving used to turn any magenta into the key, so a
  half-transparent magenta vanished at the next save; and one plain rule, "magenta means the key",
  is easier to read and check than "magenta is the key when opaque and a color otherwise". Making
  every sprite use alpha alone for transparency is a bigger engine change, possible later.
- **The file states transparency; the engine keeps its own form, so hitboxes don't move.** Inside
  the engine the key is still kept as opaque magenta, exactly as today, so drawing, collisions and
  every recorded game stay the same.

!!! note "Light data is for looks; heat is for play"

    Depth, glow and shininess change how a sprite is drawn, never anything a game reads or
    reacts to. Collision, hitboxes, recordings and replays are the same with the data present or
    removed, and the light a game's logic uses (the light level in a cell, later) comes from the
    light sources a game declares, never from these files.

    Heat is the opposite on purpose: it is gameplay. The game's physics reads where each hot or
    cold color is drawn in the frame shown at each game tick (the engine notes the frame for every
    tick, 60 a second, and moves a sprite with hot or cold colors on the game's own clock rather than
    the drawing's), straight from the file, the same at every frame rate,
    and the same on every machine when replaying (live, a game may let each machine pick its own
    physics detail). So redrawing a hot part changes how the game plays.

## The format

Version 2 adds two frame keys (`depth`, `depth_from`), two sections (`[lighting]`, `[physics]`)
and the declared transparency key. The examples are Byte, one of the Mascot demo's
owls.

### Depth: one character per pixel

`depth` sits under `pixels` in a frame, the same size, character for character: `0` to `9` and
`A` to `F` (levels 0 to 15) on every pixel you can see, and `█` on the transparent ones, so the
grid shows the sprite's outline. The engine reads each level as a fraction of full depth: `0` is
0.0 and `F` is 1.0, and that normalized value is what its lighting stage (its depth map,
`DepthMap`) works with.

`0` is the back of the sprite, its flat plane, and `F` is the part closest to you: Byte's belly
stands out the most. That is the opposite of a 3D z-buffer, where a bigger number is farther away;
here a bigger number means "this sticks out more", which is how you think while painting it.
Depth is a sprite's surface relief, used only for lighting; it has nothing to do with the height of
the ground in a scene, which the physics keeps separately.

```toml title="Byte, the first frame of idle_s (rows 10-13 of 32)"
[[animation.frame]]
namespace = "idle_s"
frame_index = 0
pixels = """
...
██████████oooooooooo████████████
██████████oooooooooo████████████
████████oo3333333333oo██████████
████████oo3333333333oo██████████
...
"""
depth = """
...
██████████0012332100████████████
██████████1344554431████████████
████████02455666655420██████████
████████24566777766542██████████
...
"""
```

A frame drawn like another can reuse its grid: `depth_from = "idle_s:0"` names an animation and
a frame in it, counted from 0. You never have to write it: saving a sprite writes each grid once
and points every identical grid at it.

```toml
[[animation.frame]]
namespace = "idle_s"
frame_index = 1
pixels = """
...
"""
depth_from = "idle_s:0"
```

A one-frame (static) sprite puts `depth` under its `pixels` in `[sprite]`.

### How pronounced the depth looks: `depth_scale`

`depth_scale` multiplies how pronounced the relief looks: 1.0 is the normal look (the `0`-`F`
range spans 15 pixels of relief), 0.5 half as pronounced, 2.0 twice:

```toml
[lighting]
depth_scale = 0.5
```

`depth_scale` (default 1.0, never written) makes the relief stronger or flatter. Byte's belly, five
pixels across, reads `2 4 6 8 A`. At the default its middle pixel tilts about 63 degrees; at
`depth_scale = 0.5`, 45 degrees; at 0.25, about 27. A shield or a sign wants a small scale, a round
belly the default.

The grid has 16 levels (`depth_levels = 16`, the default and, for now, the only value allowed).
More levels would only add precision, never cost: the engine turns depth into surface directions
once per frame of art and keeps the result, so the speed of lighting depends on the lights and the
number of pixels, not on how finely depth is written.

### Glow and shininess: the `[lighting]` section

Keyed by glyph, one glyph per line, after `[colors]`. A glyph not listed is not glowing, and has
the sprite's ordinary shine (none, unless the game sets one). A glyph TOML cannot write bare
(`.`, `#`, `"`) is quoted, as in `[colors]`: `"#" = "soft"`.

```toml
[lighting.glow]
c = "bright"

[lighting.shininess]
b = "glossy"
c = "polished"
```

### Heat: the `[physics]` section

After `[lighting]`, the same shape: keyed by glyph, one glyph per line. Nixie's eyes glow and burn:

```toml
[lighting.glow]
E = "bright"

[physics.heat]
E = "scorching"
```

The heat comes from exactly where that color's pixels are in each frame: when Nixie blinks and the
eye color is gone, there is no heat for the ticks that frame shows; when she turns her head, the
warm spot moves. A sprite that is paused, or that the game stops updating, keeps its heat where it
was. A
glyph not listed is `ambient`: the air's temperature, so it neither warms nor cools anything. The
other steps are fixed temperatures, so a `warm` part warms cool air but cools air hotter than a body.

### An unlit sprite

```toml
[lighting]
mode = "unlit"
```

An unlit sprite takes no other light data. A game can still choose to light it in code. Its
heat is unaffected: a sprite that is never lit can still be hot.

## The named levels

=== "Glow"

    | Name | How much of the color is its own light |
    |---|---|
    | `none` (the default) | none: lit like any other pixel |
    | `faint` | a fifth |
    | `dim` | two fifths |
    | `soft` | three fifths |
    | `bright` | four fifths |
    | `blazing` | all of it: the stored color under any light, even in the dark |

=== "Shininess"

    | Name | The highlight | Looks like |
    |---|---|---|
    | `matte` (the default) | none | cloth, feathers, stone |
    | `satin` | soft and broad | waxed wood, skin |
    | `glossy` | clear | paint, plastic, a beak |
    | `polished` | small and bright | lacquer, glass, a lens |
    | `mirror` | a pixel or two, very bright | chrome |

=== "Heat"

    | Name | Temperature | Like |
    |---|---|---|
    | `absolute-zero` | 0 K, the bottom of the scale | the strongest cold there is (Kelvin's body) |
    | `frigid` | about 200 K (-73 °C) | dry ice |
    | `cold` | about 263 K (-10 °C) | ice, a winter night |
    | `cool` | about 283 K (10 °C) | a cellar, cool stone |
    | `ambient` (the default) | the air's temperature, whatever it is | gives and takes no heat |
    | `warm` | about 310 K (37 °C) | a warm-blooded body |
    | `hot` | about 373 K (100 °C) | boiling water, a stove top |
    | `scorching` | about 600 K (327 °C) | embers, Nixie's eyes |

    Nothing real reaches absolute zero; in the game it is simply the coldest step. The scale runs
    in kelvin from absolute zero so the physics can grow more accurate later. Files hold only the
    names, never the numbers, so a better model changes this table, never your files.

    "Ambient" here means the air's temperature. It is not the lighting word "ambient light" (the
    soft light from everywhere): the two live in different sections and never affect each other.

=== "Depth"

    | Character | Depth |
    |---|---|
    | `█` | none: the pixel is transparent |
    | `0` | the back of the sprite, its flat plane |
    | `1` to `9`, `A` to `F` | 1 to 15 pixels out toward you, at the default `depth_scale` |

Defaults are never written: leave a glyph out rather than writing `"none"`, `"matte"` or
`"ambient"`, and leave `mode` out for a lit sprite. A file that writes one still loads (the engine
notes it and drops it); the next save leaves it out.

## Three things a glowing part can do

A glowing, hot part can say three separate things, and each is declared on its own:

| | Where | What it does | A firefly | Nixie's eyes |
|---|---|---|---|---|
| **Self-glow** | `[lighting.glow]` in the file | the part shows its own color, even in the dark | `blazing` | `bright` |
| **Cast light** | the frame's `light` grid (planned, below) | lights the sprites around it; a graphics setting can switch it off | its lantern's lit pixels | none, or dim |
| **Heat** | `[physics.heat]` in the file | warms or cools the world around it, for gameplay | `ambient`: cold light, almost no heat | `scorching` |

A firefly is cold light: bright, but it barely warms anything. A stove can be dark and hot.

## The physics, in plain words

- **Facing the light.** Each pixel is treated as a tiny tile. A tile facing a light square-on
  catches the most light; tilted away it catches less, and facing away none at all. The engine
  works out which way each tile faces from how the depth changes between its neighbors: a
  surface rising toward you on the right faces left. At the default `depth_scale`, a step of one level across two
  pixels tilts a tile about 27 degrees; two levels, 45.
- **Distance.** A small light (a firefly, a torch) spreads its light over a growing sphere, so
  today twice as far away gets a quarter of the light. A softer bell-shaped fall-off with a set
  reach is planned as the default, with today's kept as an option.
- **Highlights.** A shiny tile also reflects a bright spot toward you where it faces halfway
  between you and the light. Shininess sets how big and bright that spot is. Shininess is what the
  surface is; whether highlights are drawn is a graphics setting a player can switch off, which
  never changes play, and which a viewer can choose when watching a replay.
- **Seeing quantities.** Depth and heat are shown as color maps with a legend, at the
  resolution the engine actually uses: depth in its 16 levels, heat gathered into the physics
  grid's cells (4 pixels across unless the game sets another size).
- **Glow.** A glowing tile shows its own color whatever the lights do: dark rooms don't darken it.
  The levels between `none` and `blazing` mix its own color with the light it receives.
- **Ambient light.** A little light from everywhere, so nothing is pure black.
- **Real color math.** Colors are converted to linear light before light is added and back after,
  so two lights look twice as bright, and a color too bright for the screen is capped at white.
- **The same everywhere.** Lights are rounded to small steps before lighting, so every machine
  draws the same pixels and a lit frame, once made, is reused while the light stays in its step.

## Diagrams

### Is a sprite lit?

```mermaid
stateDiagram-v2
    direction TB
    [*] --> IsAnimated
    state IsAnimated <<choice>>
    IsAnimated --> NeverLit: not an animated sprite
    IsAnimated --> HasFrame: animated sprite
    state HasFrame <<choice>>
    HasFrame --> Skipped: no current frame
    HasFrame --> SceneLights: has a current frame
    Skipped: left as it is
    state SceneLights <<choice>>
    SceneLights --> Unlit: the scene has no lights
    SceneLights --> GameSaid: the scene has lights
    state GameSaid <<choice>>
    GameSaid --> Unlit: the game excluded it
    GameSaid --> Lit: the game included it
    GameSaid --> FileMode: neither
    state FileMode <<choice>>
    FileMode --> Unlit: the file says unlit
    FileMode --> Policy: the file says nothing
    state Policy <<choice>>
    Policy --> Lit: the scene lights every animated sprite
    Policy --> Unlit: the scene lights only the sprites it includes
    Lit: drawn lit, over the scene's ambient or the sprite's own
    Unlit: drawn as stored
    NeverLit: drawn as stored
```

The game's code has the last word: a sprite it includes is lit even if its file says unlit, one it
excludes is never lit, and the game can hand a sprite back to its file's say.

### Where a frame's shape comes from

```mermaid
stateDiagram-v2
    direction TB
    [*] --> Loading
    state Loading <<choice>>
    Loading --> OwnGrid: the frame has depth
    Loading --> Reference: the frame has depth_from
    Loading --> NoGrid: neither
    Loading --> Refused: both, or a grid that does not fit the pixels
    state Reference <<choice>>
    Reference --> Resolved: names a frame with its own grid, the same size and outline
    Reference --> Refused: names nothing, itself, or another reference
    OwnGrid --> FromFile
    Resolved --> FromFile
    FromFile: shape from the file's depth
    NoGrid --> Guessed
    Guessed: shape guessed from the outline
    FromFile --> Lit
    Guessed --> Lit
    Lit: lit, mirrored with the sprite when it is drawn mirrored
    Refused: the sprite does not load, and the error names the file and the frame
```

## What is refused

A sprite with a bad palette or bad light data does not load, and the error names the file and the place, for
example `byte.toml: animation[0].frame[2].depth: row 5 has 31 cells; pixels row 5 has 32`. The
rules:

- `[colors."█"]` is declared as exactly (255, 0, 255, 0) and no other glyph is magenta at any
  alpha; every color in `[colors]` is
  unique; every glyph a frame draws is in `[colors]`;
- a grid has the pixels' rows and columns exactly, levels in capitals (`A`, not `a`), `█` on every
  transparent pixel and only there (a half-transparent shadow takes a level);
- a frame has `depth` or `depth_from`, not both; a reference names an animation that exists
  once, a frame that exists, is not the frame itself, and has a grid of its own of the same size
  and outline; a one-frame sprite takes no reference;
- `[physics]` holds only `heat`, by the same rules as `[lighting]`'s tables, and is allowed beside
  `mode = "unlit"`;
- `[lighting]` holds only `mode`, `glow`, `shininess`, `depth_levels` (16 only) and `depth_scale`
  (a number above 0); every glyph in it has a color in
  `[colors]` and is not transparent (not `█`, nor a color with alpha 0); every name is one of the
  levels above;
- an unlit sprite carries no depth, glow or shininess.

## Cast light: a grid per frame (decided in part)

The light a sprite throws on its neighbors will be a grid in each frame, the same size as the frame,
beside `pixels` and `depth`: a brightness `0`-`F` per pixel, or `█` for a pixel that casts nothing.

```toml
light = """
█████
██4██
█4D4█
██4██
█████
"""
```

A frame can reuse another frame's grid with `light_from`, and the grids may instead live in a
companion file beside the sprite (below). The engine works out the lights from the lit pixels, so a light
moves and animates with its sprite; nothing places a light by coordinates. Each patch of touching
lit pixels becomes one light, as bright as its brightest pixel, at its bright center (decided: it
looked best in the forest; one light per pixel, or a patch at its average brightness, stay as
options). Glow and cast light stay separate (decided): glow is how bright a pixel looks itself, the
grid is what it casts, so a firefly's body can glow without lighting anything and a lamp's bulb can
light a room without glowing. A light's type and reach are set per palette color, as glow is
(decided):

```toml
[lighting.light_type]
y = "incandescent"

[lighting.light_radius]
y = 48
```

A type (incandescent, fluorescent, candle, firefly, LED, screen glow) sets the light's color, shape
and flicker only; it never makes anything hot. A light can throb two ways (decided): by painting a
different grid in each frame (or, later, key frames that the engine fills in between), or by a pulse
effect the game asks the engine for. The file holds a sprite's starting light; a game can change one
sprite's light while playing (breaking one lamp never darkens the others from the same file), and
can add effects such as the pulse. The game's own light (later) follows the file and the game's
changes, never the effects, which are graphics only. Previews show the file as written. The scene's ambient light and overall brightness are set in the game's code for now, and
will move into level files when the engine has them. The rest is still being decided with the owner,
one question at a time: the companion file's form, gameplay light from the grid, caching, authoring, the version, lights attached in code, and whether `0`
and `█` differ in a grid.

## Sprite file names and companion files (planned, the layout still being shaped)

Sprite files will be named `<name>.gg.toml`, for example `ember.gg.toml`; files named plain
`ember.toml` keep loading. Parts of a sprite can live in companion files beside it, found by name, so
nothing has to list them:

| File | Holds |
|---|---|
| `ember.gg.toml` | the sprite: its colors, frames and timing |
| `ember.gg.lighting.toml` | light grids, light type and reach, glow, shine, depth |
| `ember.gg.physics.toml` | heat (later other physics) |
| `ember.gg.hitbox.toml` | hitboxes |
| `ember.gg.states.toml` | animation transitions |
| `ember.gg.swatches.toml` | swatch sets |

Each file starts with its own `[glitchygames]` header saying what it is and which sprite it belongs
to. Colors and frames are defined only in the main file; a companion refers to them (frames by their
animation name and frame number). Each section lives in one file only. The details are still being
decided with the owner.

## Other tables in a sprite file

Hitboxes (`[sprite.hitbox]`, `[animation.frame.hitbox]`), animation transitions (`[[transition]]`)
and a game's own tables (Drawing Fire's `[swatches]`, for example) are kept exactly as written. The
old `[alpha]` table, which nothing reads, is dropped when an older file is saved, and the save says
so. Version 2 reserves a few top-level names for the engine (`lighting`, `physics`, `palettes`,
`swatches`, `ramps`), so a game should not name its own tables with them.

## Versions

Light and heat data are sprite format version 2 (the `[glitchygames]` header's `version = 2`).
Version 0 and 1 files still load: a magenta glyph such as `.` becomes `█`, a missing
`[colors."█"]` is added, and duplicate colors are handled as the table above says. An engine that
reads version 1 refuses a version 2 file and asks you to update glitchygames; the macOS QuickLook
preview shows a newer file as best it can, with a "made by a newer GlitchyGames" notice. See [The format header and versions](index.md#the-format-header-and-versions).
