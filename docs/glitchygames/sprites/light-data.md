# Light data in sprite files

!!! warning "Planned, not built yet"

    This page describes sprite format version 2 as planned (2026-11-24). Nothing on it is
    implemented: today's engine reads version 1 and refuses version 2 files. The plan, with every
    decision, change and test, is `plans/2026-11-24-sprite-light-data.md` in the repository.

A sprite file stores flat, unshaded art; a scene with lights shades it as it draws, with real
light (see [Lit and unlit](index.md#lit-and-unlit-which-surface-when)). To do that, the engine
needs to know the shape of each pixel's surface and what it is made of. Without help it guesses
the shape from the silhouette. Light data lets the art say it instead:

- **`heights`**, a grid under a frame's `pixels`: how high each pixel stands, so the engine knows
  which way it faces;
- **glow** per palette color: how much of the color is the pixel's own light;
- **shininess** per palette color: how strong and sharp a highlight it shows;
- **`mode = "unlit"`**: this sprite is never lit (a HUD icon, a painted backdrop);
- **heat** per palette color, in a `[physics]` section: how hot or cold a part is, for the game's
  physics (fog, melting ice, creatures drawn to warmth).

All of it is optional. A file without light data looks exactly as it does today, and older files
keep loading.

## The palette: one color, one entry

A sprite's `[colors]` table is its **palette**: a list of entries, each a glyph, exactly one color,
and optional properties (glow, shininess, heat). Two rules make it work:

- **Every color in a palette is unique.** So a glyph and its color name each other, and every
  pixel's properties follow from its color, even after you paint, fill or paste. For a gradient,
  use shades one step apart, such as (200, 40, 40) and (200, 40, 41): to the eye they are the same,
  to the palette they are two entries, each with its own properties.
- **Every color in the sprite is in its palette.** A pixel whose color is missing is an error that
  names the color and where it first appears. An entry whose color no frame uses is fine: it does
  nothing.

Properties belong to the palette entry, never to single pixels: everything drawn in that color has
them.

!!! note "Light data is for looks; heat is for play"

    Heights, glow and shininess change how a sprite is drawn, never anything a game reads or
    reacts to. Collision, hitboxes, recordings and replays are the same with the data present or
    removed, and the light a game's logic uses (the light level in a cell, later) comes from the
    light sources a game declares, never from these files.

    Heat is the opposite on purpose: it is gameplay. The game's physics reads where each hot or
    cold color is drawn in the frame showing, straight from the file, the same on every machine and
    at every frame rate. So redrawing a hot part changes how the game plays.

## The format

Version 2 adds two frame keys and one section. The examples are Byte, one of the Mascot demo's
owls.

### Heights: one character per pixel

`heights` sits under `pixels` in a frame, the same size, character for character: `0` to `9` and
`A` to `F` (levels 0 to 15) on every pixel you can see, and `█` on the transparent ones, so the
grid shows the sprite's outline. One level is one pixel of height.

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
heights = """
...
██████████0012332100████████████
██████████1344554431████████████
████████02455666655420██████████
████████24566777766542██████████
...
"""
```

A frame drawn like another can reuse its grid: `heights_from = "idle_s:0"` names an animation and
a frame in it, counted from 0. You never have to write it: saving a sprite writes each grid once
and points every identical grid at it.

```toml
[[animation.frame]]
namespace = "idle_s"
frame_index = 1
pixels = """
...
"""
heights_from = "idle_s:0"
```

A one-frame (static) sprite puts `heights` under its `pixels` in `[sprite]`.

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
eye color is gone, there is no heat that frame; when she turns her head, the warm spot moves. A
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

=== "Heights"

    | Character | Height |
    |---|---|
    | `█` | none: the pixel is transparent |
    | `0` | on the ground |
    | `1` to `9`, `A` to `F` | 1 to 15 pixels up |

Defaults are never written: leave a glyph out rather than writing `"none"`, `"matte"` or
`"ambient"`, and leave `mode` out for a lit sprite. A file that writes one still loads (the engine
notes it and drops it); the next save leaves it out.

## Three things a glowing part can do

A glowing, hot part can say three separate things, and each is declared on its own:

| | Where | What it does | A firefly | Nixie's eyes |
|---|---|---|---|---|
| **Self-glow** | `[lighting.glow]` in the file | the part shows its own color, even in the dark | `blazing` | `bright` |
| **Cast light** | a light the game attaches to the part, in code (planned) | lights the sprites around it; a graphics setting can switch it off | a warm-green glow around it | none |
| **Heat** | `[physics.heat]` in the file | warms or cools the world around it, for gameplay | `ambient`: cold light, almost no heat | `scorching` |

A firefly is cold light: bright, but it barely warms anything. A stove can be dark and hot.

## The physics, in plain words

- **Facing the light.** Each pixel is treated as a tiny tile. A tile facing a light square-on
  catches the most light; tilted away it catches less, and facing away none at all. The engine
  works out which way each tile faces from how the heights change between its neighbors: ground
  rising to the right faces left. A step of one level across two pixels tilts a tile about 27
  degrees; two levels, 45.
- **Distance.** A small light (a firefly, a torch) spreads its light over a growing sphere, so
  twice as far away gets a quarter of the light.
- **Highlights.** A shiny tile also reflects a bright spot toward you where it faces halfway
  between you and the light. Shininess sets how big and bright that spot is. Shininess is what the
  surface is; whether highlights are drawn is a graphics setting a player can switch off, which
  never changes play.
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
    Loading --> OwnGrid: the frame has heights
    Loading --> Reference: the frame has heights_from
    Loading --> NoGrid: neither
    Loading --> Refused: both, or a grid that does not fit the pixels
    state Reference <<choice>>
    Reference --> Resolved: names a frame with its own grid, the same size and outline
    Reference --> Refused: names nothing, itself, or another reference
    OwnGrid --> FromFile
    Resolved --> FromFile
    FromFile: shape from the file's heights
    NoGrid --> Guessed
    Guessed: shape guessed from the outline
    FromFile --> Lit
    Guessed --> Lit
    Lit: lit, mirrored with the sprite when it is drawn mirrored
    Refused: the sprite does not load, and the error names the file and the frame
```

## What is refused

A sprite with a bad palette or bad light data does not load, and the error names the file and the place, for
example `byte.toml: animation[0].frame[2].heights: row 5 has 31 cells; pixels row 5 has 32`. The
rules:

- every color in `[colors]` is unique, and every glyph a frame draws is in `[colors]`;
- a grid has the pixels' rows and columns exactly, levels in capitals (`A`, not `a`), `█` on every
  transparent pixel and only there (a half-transparent shadow takes a level);
- a frame has `heights` or `heights_from`, not both; a reference names an animation that exists
  once, a frame that exists, is not the frame itself, and has a grid of its own of the same size
  and outline; a one-frame sprite takes no reference;
- `[physics]` holds only `heat`, by the same rules as `[lighting]`'s tables, and is allowed beside
  `mode = "unlit"`;
- `[lighting]` holds only `mode`, `glow` and `shininess`; every glyph in it has a color in
  `[colors]` and is not the transparent one; every name is one of the levels above;
- an unlit sprite carries no heights, glow or shininess.

## Versions

Light and heat data are sprite format version 2 (the `[glitchygames]` header's `version = 2`).
Version 0 and 1 files still load: a `.` transparency key becomes `█`, and duplicate colors are
reported (a version 2 save refuses them, so nudge one a shade). An engine that reads version 1
refuses a version 2 file and asks you to update glitchygames. See [The format header and versions](index.md#the-format-header-and-versions).
