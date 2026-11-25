# Light and heat data in sprite files: heights, glow, shininess and heat (sprite format version 2)

- **Date:** 2026-11-24
- **Status:** Draft for the owner's review, top to bottom. Nothing built.
- **Branch:** `feature/mascot-demo` (the owner: everything in this round stays on this branch).
- **Master plan:** [Engine lighting](2026-11-23-engine-lighting.md) (5.2 shape from the art, 5.3
  the light model, 5.4 glow, 5.6 caching, 5.8b presentation and gameplay). This plan reverses the
  master plan's "no format change" for light data, by the owner's decision of 2026-11-24 below.
- **Builds on:** [lighting sub-plan 1, the core](2026-11-23-engine-lighting-1-core.md) (built
  through Task 8) and [sub-plan 3, the owls' forest](2026-11-24-engine-lighting-3-owl-forest.md).
- **Evidence:** the surface map, `.ledger/triage-tools/sprite-light-data/surface-map.md` (every
  reader, writer, cache, check and consumer the change touches, with file and line); the owl
  measurement, `.ledger/triage-tools/owl-shading/report.md` (the `dome` decision).
- **The site page:** [Light data in sprite files](../docs/glitchygames/sprites/light-data.md),
  `docs/glitchygames/sprites/light-data.md` (for players and game makers: the format, the named
  levels, heat and the three declarations, the physics in plain words, diagrams (a) and (b) of
  section 5).

Marking: **(owner)** the owner decided it, in their words where given; **(controller)** the
controller's recommendation, for the owner to confirm; **(proposal)** this plan's, open to change;
unmarked text explains or connects.

---

## 1. Intent and the owner's decisions

**(owner)** "We're going to need a whole ass documented plan for this. Write it up. I want to
review it top to bottom. Get it wired up in the docs and put state machines together and explain
the physics and all of that."

Why the format changes now. The lighting core guesses every sprite's surface from its silhouette
and color regions (master plan 5.2), and glow and shine are declared in code (5.4). The forest
showed the limits: the owls needed a different guess (`dome`, the owl measurement), a firefly's
glowing colors are a list of RGB values copied between two packages
(`FIREFLY_GLOW_COLORS`), two glyphs of one color can never glow differently (glow matches colors,
not glyphs), and a shadow drawn under a sprite is shaped as if it were part of the body (section
4.6). The art knows its own shape and materials; this change lets the file say so, and keeps the
guess for every file that does not.

The owner's decisions (2026-11-24):

1. **(owner) Option 3:** an optional per-frame `heights` grid, plus glow and shininess per glyph.
   Not option 1 (a grid per property: heights, glow and shininess each a grid in every frame), and
   not option 2 (a material grid, each cell naming a material defined once); option 2 stays the
   later upgrade path, should per-pixel materials be needed beyond what a glyph can say.
2. **(owner) Named StrEnums that convert to a string or a value:**
   - `Glow` (`none`, `faint`, `dim`, `soft`, `bright`, `blazing`) and `Shininess` (`matte`,
     `satin`, `glossy`, `polished`, `mirror`), each with `.level` (the number the light model
     uses) and `from_level(*, level)` (the nearest named step);
   - `HeightLevel`, whose values are the grid characters `0`-`F`, with members `LEVEL_0`-`LEVEL_15`
     and `NONE = '█'`, the transparency key;
   - `LightingMode` (`lit`, the default, never written; `unlit`).
3. **(owner) A `[lighting]` section keyed by glyph,** defaults never written:
   - `mode = "unlit"` (refused together with any other lighting data);
   - `[lighting.glow]` and `[lighting.shininess]`.
   - **(controller)** One glyph per line (`c = "bright"`), not an inline table: recommended; the
     owner moved on without objecting. **The controller's recommendation, owner to confirm.**
4. **(owner) Placement:** `heights` sits under `pixels` in each frame, the same size, character for
   character. `heights_from = "idle_s:0"` reuses another frame's grid, written by the writer
   automatically whenever grids match. A frame without heights falls back to today's guessed shape.
5. **(owner) The version** goes from 1 to 2. Old files stay readable through the migration chain.
6. **(owner) Presentation only** (lighting master plan 5.8b): this data never feeds gameplay light.
   (Heights, glow and shininess. Heat, decision 8 below, is gameplay data by design.)
7. **(owner) The owls use the `dome` shape** for guessed heights; their re-export writes real
   heights from the generators' geometry.

Decisions made while this plan was written (the owner, 2026-11-24, through the coordinator):

8. **(owner) A `[physics]` section beside `[lighting]`, with `[physics.heat]` keyed by glyph, the
   same shape.** "Yes, I love this." The example is Nixie's eyes glowing and producing a lot of
   heat:

    ```toml
    [lighting.glow]
    E = "bright"

    [physics.heat]
    E = "scorching"
    ```

   - **Heat comes from exactly where that glyph's pixels are in each frame.** A blink, with the eye
     glyph gone, means no heat that frame; a head turn moves the warm spot.
   - **It is gameplay data, not presentation.** It feeds the physics plan's heat sources
     (`plans/2026-11-24-physics-particles-and-fields.md`, materials and the cell grid). The
     presentation rule (lighting master plan 5.8b) forbids gameplay reading *rendered* pixels;
     glyph positions in the sprite file are exact file data, the same on every machine and
     unaffected by any graphics knob, so gameplay may read them.
   - **The trade-off:** the art drives the physics, so redrawing a heat glyph changes the physics
     and shows in golden replays.
9. **(owner) A `Heat` StrEnum** like `Glow`, with `.level` (an integer on the physics grid's
   temperature scale) and `from_level`: `ABSOLUTE_ZERO = 'absolute-zero'` (the owner: Kelvin's body
   is "beyond cold ... I'd call it absolute-zero"), `FRIGID = 'frigid'`, `COLD = 'cold'`,
   `COOL = 'cool'`, `AMBIENT = 'ambient'` (the default, never written), `WARM = 'warm'`,
   `HOT = 'hot'`, `SCORCHING = 'scorching'`. Multi-word steps are hyphenated. Nothing physical
   reaches absolute zero: in the game it is the bottom of the scale, the strongest cold source.
   - **(owner)** `ambient`, not `neutral`: "Instead of 'Neutral' what about 'Ambient'?" It means
     **the air's temperature**: a glyph at `ambient` is as warm as the air around it, so it exchanges
     no heat, and it follows the scene's air as that changes.
   - "Ambient" is also a lighting word (`AmbientLight`, a sprite's own ambient light). The two are
     separate: physics heat in `[physics.heat]` against background light in the lighting code, in
     separate sections, and this plan always says which.
10. **(owner) Three independent declarations for one part,** never inferred from each other:

    | Declaration | Where | Kind (master plan 5.8b) | What it does | A firefly | Nixie's eyes |
    |---|---|---|---|---|---|
    | **Self-glow** | `[lighting.glow]` in the file | art | the pixel shows its own color whatever the light | `blazing` | `bright` |
    | **Cast light** | a light attached at the part, in code (the later lights-follow-sprites feature, master plan 5.4) | presentation, switchable | lights the sprite's neighbors | a warm-green point light | none, or a dim one |
    | **Heat** | `[physics.heat]` in the file | gameplay | the part is a heat source (or sink) on the physics grid | `ambient` (cold light: light, almost no heat) | `scorching` |

    The naming, **(controller)** recommended, pending the owner's final word: "self-glow" (art),
    "cast light" (presentation, switchable), "gameplay light" (physics: the light level per cell),
    and "cold" and "warm" as heat words. A firefly is cold light: light, almost no heat (the
    physics plan's 3.5, Ando et al. 2008).
11. **(owner) The same version bump.** `[physics]` takes every rule `[lighting]` has: keyed by
    glyph, defaults never written, unknown names refused; `mode = "unlit"` does not affect physics
    (an unlit HUD sprite may still be hot). The surface map's writers, checks and round-trip
    conservation cover `[physics]` too.

What this plan decides beyond those, each marked **(proposal)** where it appears and gathered in
section 10 as questions: the height scale (one level is one pixel), the glow formula (a blend that
keeps today's `set_emissive` as `blazing`), the shininess table, refusing written defaults, the
file's `unlit` as a layer under the game's code, `heights_from` existing only in the file (in
memory every frame holds its own grid), and the heat scale's temperatures.

---

## 2. The format

Every example is Byte (`src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml`), frame 0 of
`idle_s`: a 32x32 frame of 2x2 art pixels, the figure in rows 10-27 and columns 6-23, its shadow
(`z`, black at alpha 80) in rows 28-29. Glyph `3` is the top of the head (sRGB 196, 156, 112), `b`
the beak (246, 152, 52), `c` the chest light (79, 227, 255).

### 2.1 A frame with pixels and heights

`heights` follows `pixels` in the frame, a block of the same rows and columns: one character per
pixel, `0`-`9` and `A`-`F` (levels 0 to 15) on every pixel that is not transparent, and `█`
exactly on the transparent ones, so the grid reads as the sprite's silhouette. The levels below are
the `dome` guess rounded to whole levels (computed, section 4.6), except the shadow, written `0`:
a shadow lies on the ground. Every row has exactly the pixel row's visible cells.

```toml title="byte.toml, animation idle_s, frame 0 (version 2)"
[[animation.frame]]
namespace = "idle_s"
frame_index = 0
pixels = """
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
██████████oooooooooo████████████
██████████oooooooooo████████████
████████oo3333333333oo██████████
████████oo3333333333oo██████████
██████ooEEEE555555EEEEoo████████
██████ooEEEE555555EEEEoo████████
██████ooEEPP55bb55PPEEoo████████
██████ooEEPP55bb55PPEEoo████████
██████oo22444444444411oo████████
██████oo22444444444411oo████████
██████oo224444cc444411oo████████
██████oo224444cc444411oo████████
████████oo2244334411oo██████████
████████oo2244334411oo██████████
██████████ooffooffoo████████████
██████████ooffooffoo████████████
████████████oo██oo██████████████
████████████oo██oo██████████████
██████████zzzzzzzzzz████████████
██████████zzzzzzzzzz████████████
████████████████████████████████
████████████████████████████████
"""
heights = """
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
████████████████████████████████
██████████0012332100████████████
██████████1344554431████████████
████████02455666655420██████████
████████24566777766542██████████
██████004567777777765400████████
██████035677888888776530████████
██████045678888888876540████████
██████246778899998877642████████
██████356788999999887653████████
██████356788999999887653████████
██████356788999999887653████████
██████356788999999887653████████
████████67788999988776██████████
████████56788888888765██████████
██████████7788888877████████████
██████████6777777776████████████
████████████67██76██████████████
████████████56██65██████████████
██████████0000000000████████████
██████████0000000000████████████
████████████████████████████████
████████████████████████████████
"""
```

!!! note "This grid is the dome, rounded, with the shadow written 0"

    Computed from the engine's `dome` on this frame, each height rounded to a whole level, the
    shadow's cells written `0` (rows 10-13 are the ones the worked example, section 4.6, prints).
    It shows the guess's limit too: the dome counts the shadow as body (4.6's finding), so its
    peak sits at row 19.5 and the feet (rows 26-27) stand at 5-7, mid-body height. A grid from
    the owl's generator geometry (Task 6) puts the feet low; that is what writing heights buys.

### 2.2 Glow and shininess: the `[lighting]` section

After `[colors]`, keyed by glyph, one glyph per line **(controller)**. A glyph not listed takes
the default (`none` glow, `matte` shininess); a default is never written.

```toml title="byte.toml, after [colors]"
[lighting.glow]
c = "bright"

[lighting.shininess]
b = "glossy"
c = "polished"
P = "glossy"
```

Byte's chest light glows; the beak, the chest light's glass and the eyes' pupils (`P`) shine.

### 2.2b Heat: the `[physics]` section

After `[lighting]`, the same shape: keyed by glyph, one glyph per line, the default (`ambient`, the
air's temperature) never written. Byte's chest light is a lamp that runs warm; Kelvin's body is the
strongest cold source the scale has; Nixie's eyes glow and burn (the owner's example; Nixie's
eye glyph is written `E` here, and her file names its real glyph when Task 6 writes it).

```toml title="byte.toml, after [lighting]"
[physics.heat]
c = "warm"
```

```toml title="nixie.toml (the owner's example)"
[lighting.glow]
E = "bright"

[physics.heat]
E = "scorching"
```

```toml title="kelvin.toml (his body glyph, written K here)"
[physics.heat]
K = "absolute-zero"
```

Heat is **gameplay data**: each frame, the pixels of a heat glyph are a heat source (or, below the
air's temperature, a sink) on the physics grid, exactly where they are drawn in that frame (section
4.7). `mode = "unlit"` does not touch it: a HUD sprite that is never lit may still be hot.
`mode` is not written: `lit` is the default.

### 2.3 `heights_from`: one grid for many frames

Five of Byte's six `idle_s` frames (0, 1, 3, 4 and 5) share frame 0's silhouette, so their dome
grids match; frame 2's silhouette differs. The writer writes each grid once, on the first frame
(in file order) that has it, and every later frame with an identical grid says where to find it: `"<animation>:<frame>"`, the animation's `namespace` and the frame's position in
it, counted from 0 in file order (what `frame_index` is written as).

```toml title="byte.toml, animation idle_s, frame 1"
[[animation.frame]]
namespace = "idle_s"
frame_index = 1
pixels = """
...
"""
heights_from = "idle_s:0"
```

`heights_from` is written by the writer, never kept as a link in memory **(proposal)**: loading
resolves it to the named frame's grid (one shared, read-only grid object), and every save works the
references out again by comparing grids. So renaming, reordering or deleting frames or animations
can never leave a reference pointing at the wrong frame (the surface map's risk 1, the renumbering
of `frame_index` by position, is closed by construction), and a person may write `heights_from` by
hand: it loads, and the next save writes whatever reference the grids imply.

### 2.4 An unlit sprite

A sprite whose art must never be lit (a HUD icon, a painted backdrop) says so once:

```toml title="a HUD heart"
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Heart"
pixels = """
█HH█HH█
HHHHHHH
█HHHHH█
██HHH██
███H███
"""

[colors]
[colors."H"]
red = 232
green = 48
blue = 40

[colors."█"]
red = 255
green = 0
blue = 255

[lighting]
mode = "unlit"
```

`mode = "unlit"` is refused beside any other light data (`[lighting.glow]`, `[lighting.shininess]`,
any `heights` or `heights_from`): an unlit sprite takes no light, so the data would be dead. The
game's code may still light it (section 5a: the code's `include` is a later layer than the file).

### 2.5 A static (one-frame) sprite

A static sprite's `heights` sits under its `pixels` in `[sprite]`, by the same rules.
`heights_from` is refused there: a one-frame file has nothing to refer to.

```toml title="a stone"
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Stone"
pixels = """
██gggg██
█gGGGGg█
gGGGGGGg
█gggggg█
"""
heights = """
██0110██
█124421█
01344310
█011110█
"""

[colors]
[colors."g"]
red = 96
green = 100
blue = 108

[colors."G"]
red = 132
green = 136
blue = 146

[colors."█"]
red = 255
green = 0
blue = 255

[lighting.shininess]
G = "satin"
```

### 2.6 A file with no light or heat data

A version 2 file with no light data is a version 1 file with `version = 2`: nothing else changes,
and it loads, lights and draws byte-identical to the same file at version 1 (section 9, invariant
2). Every committed version 1 file keeps loading through the migration chain; none is rewritten by
this change except the generated art whose regeneration tests write the current version (Task 6).

```toml
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "Byte"
profile = "8-bit+"
```

### 2.7 The rules, and what is refused

Every refusal names the file and the path, in the format the loaders use today
(`<source>: <path>: <problem>`), and fails the load: a sprite with bad light data never loads half
lit. Types are checked by the schema (`sprite_file_schema.py`, rule 1-3: strict, unknown keys
refused); the grid and reference rules by the pygame-free checks (section 3), as the pixel rows'
own rules live outside the schema (its rule 4).

**Heights (`[sprite] heights` or a frame's `heights`):**

| Rule | Refused with |
|---|---|
| A string, tidied as `pixels` is (trailing whitespace, outer blank lines and shared indentation removed: `normalize_pixel_rows`' tidying), never repaired | `animation[0].frame[2].heights must be a string, not int` |
| Only beside `pixels` | `animation[0].frame[2]: heights without pixels` |
| As many rows as `pixels` | `animation[0].frame[2].heights: 31 rows; pixels has 32` |
| Each row as many cells as the pixel row | `animation[0].frame[2].heights: row 5 has 31 cells; pixels row 5 has 32` |
| Each cell `0`-`9`, `A`-`F` or `█` | `animation[0].frame[2].heights: row 5, column 7 is 'g'; a height is 0-9 or A-F, or █ on a transparent pixel` |
| Capitals only | `animation[0].frame[2].heights: row 5, column 7 is 'a'; heights are written in capitals: 'A'` |
| `█` exactly on transparent pixels (alpha 0: the magenta key, a space, padding) | `animation[0].frame[2].heights: row 5, column 7 is █ but the pixel is not transparent; give it a height 0-F` |
| A level only on pixels that are not transparent (partial alpha counts: a shadow at alpha 80 takes a level) | `animation[0].frame[2].heights: row 5, column 7 is '3' but the pixel is transparent; write █ there` |
| Not with `heights_from` | `animation[0].frame[2]: heights and heights_from together; keep one` |
| A frame whose `pixels` needed a repair (ragged rows) may not carry heights: the repair would move cells under the grid | `animation[0].frame[2].heights: the pixels needed a repair (row 4 is short); repair the pixels first` |

**`heights_from` (frames only):**

| Rule | Refused with |
|---|---|
| A string `"<animation>:<frame>"`, the frame a whole number from 0 | `animation[0].frame[2].heights_from must be "<animation>:<frame>" (idle_s:0), not 'idle_s'` |
| The animation exists | `animation[0].frame[2].heights_from: 'idle_x:0' names no animation 'idle_x'` |
| Its name is unique in the file | `animation[0].frame[2].heights_from: 'idle_s' is the name of 2 animations; heights_from needs a unique name` |
| The frame exists | `animation[0].frame[2].heights_from: 'idle_s:9': animation 'idle_s' has 6 frames (0-5)` |
| Not this frame | `animation[0].frame[2].heights_from: 'idle_s:2' names this frame` |
| The named frame has its own `heights` (no chains: the writer always names the grid's first frame) | `animation[0].frame[2].heights_from: 'idle_s:1' uses heights_from itself; name the frame with the grid, 'idle_s:0'` |
| The same size | `animation[0].frame[2].heights_from: 'idle_s:0' is 32x32; this frame is 30x32` |
| The same transparent pixels (the grid's `█` must fall on this frame's transparent pixels) | `animation[0].frame[2].heights_from: 'idle_s:0' has █ at row 3, column 9, where this frame's pixel is not transparent` |
| Never in `[sprite]` | `sprite.heights_from: a static sprite has one frame; write heights` |

**`[lighting]`:**

| Rule | Refused with |
|---|---|
| A table with only `mode`, `glow`, `shininess` | `unknown key lighting.colour` |
| `mode`, when written, is `"unlit"` | `lighting.mode must be "unlit", not 'dark'` |
| `mode = "lit"` is the default, never written | `lighting.mode: "lit" is the default; leave mode out` |
| `unlit` alone | `lighting.mode: "unlit" with lighting.glow; an unlit sprite takes no light data` (likewise with `lighting.shininess`, and with `animation[0].frame[2].heights` or `heights_from`) |
| `glow` and `shininess` are tables of glyph = name | `lighting.glow must be a table of glyph = "level", not str` |
| Each name is a member's value | `lighting.glow.c: 'shiny' is not a glow; one of none, faint, dim, soft, bright, blazing` (shininess: `one of matte, satin, glossy, polished, mirror`) |
| Defaults never written | `lighting.glow.c: "none" is the default; leave c out` (shininess: `"matte"`) |
| Each glyph is in `[colors]` | `lighting.glow.q: no color 'q' in [colors]` |
| Never the transparency key's glyph (any glyph whose color is the magenta key) | `lighting.glow.█: the transparency key takes no light data` |
| Not empty | `lighting.glow is empty; leave it out` (and `lighting is empty; leave it out`) |

**`[physics]`** takes every rule `[lighting]` has (owner, decision 11):

| Rule | Refused with |
|---|---|
| A table with only `heat` (more keys arrive with the physics plan's materials) | `unknown key physics.wetness` |
| `heat` is a table of glyph = name | `physics.heat must be a table of glyph = "level", not str` |
| Each name is a member's value | `physics.heat.E: 'boiling' is not a heat; one of absolute-zero, frigid, cold, cool, ambient, warm, hot, scorching` |
| The default never written | `physics.heat.E: "ambient" is the default; leave E out` |
| Each glyph is in `[colors]` | `physics.heat.q: no color 'q' in [colors]` |
| Never the transparency key's glyph | `physics.heat.█: the transparency key takes no physics data` |
| Not empty | `physics.heat is empty; leave it out` (and `physics is empty; leave it out`) |
| Allowed beside `mode = "unlit"` | (never refused: lighting and physics are independent) |

Why defaults and empty tables are refused rather than read **(proposal)**: a written default would
be dropped by the next save, and `check_save_keeps_the_parsed_document`
(`src/glitchygames/testing/sprite_files.py:469`) rightly calls a dropped value a lost value. One
spelling per meaning keeps every file a fixed point of load-and-save. The alternative, reading them
and normalizing in the check, is question 3 in section 10.

---

## 3. The types

A new module, `src/glitchygames/sprites/material_data.py`, importing only the standard library, as
`sprite_toml.py` does (its docstring: "imports only the standard library ... so it can be lifted
into a pygame-free package unchanged"). `sprite_toml` and `sprite_file_schema` import it; the
lighting package and the loaders import it.

```python title="src/glitchygames/sprites/material_data.py (interfaces)"
class Glow(enum.StrEnum):
    NONE = 'none'          # .level 0.0
    FAINT = 'faint'        # .level 0.2
    DIM = 'dim'            # .level 0.4
    SOFT = 'soft'          # .level 0.6
    BRIGHT = 'bright'      # .level 0.8
    BLAZING = 'blazing'    # .level 1.0: today's set_emissive (the stored color, whatever the light)

    @property
    def level(self) -> float: ...                       # the glow fraction g, 0-1
    @classmethod
    def from_level(cls, *, level: float) -> Glow: ...   # the nearest step; ties to the dimmer


class Shininess(enum.StrEnum):
    MATTE = 'matte'        # .level 0.0:  strength 0     (no highlight; today's default)
    SATIN = 'satin'        # .level 0.25: strength 0.125, exponent 8
    GLOSSY = 'glossy'      # .level 0.5:  strength 0.25,  exponent 24 (today's default exponent)
    POLISHED = 'polished'  # .level 0.75: strength 0.5,   exponent 64
    MIRROR = 'mirror'      # .level 1.0:  strength 1.0,   exponent 256

    @property
    def level(self) -> float: ...                       # 0-1, the step's place on the scale
    @property
    def specular_strength(self) -> float: ...           # Blinn-Phong ks
    @property
    def exponent(self) -> float: ...                    # Blinn-Phong shininess exponent
    @classmethod
    def from_level(cls, *, level: float) -> Shininess: ...


class HeightLevel(enum.StrEnum):
    LEVEL_0 = '0'
    ...                    # LEVEL_1 '1' ... LEVEL_9 '9', LEVEL_10 'A' ... LEVEL_15 'F'
    LEVEL_15 = 'F'
    NONE = TRANSPARENCY_KEY_GLYPH   # '█', the cell of a transparent pixel

    @property
    def level(self) -> int | None: ...                  # 0-15; None for NONE
    @classmethod
    def from_level(cls, *, level: float) -> HeightLevel: ...  # rounded half to even, clipped 0-15


class LightingMode(enum.StrEnum):
    LIT = 'lit'            # the default, never written
    UNLIT = 'unlit'


class Heat(enum.StrEnum):
    ABSOLUTE_ZERO = 'absolute-zero'  # .level 0         (0 K)
    FRIGID = 'frigid'                # .level 20_000    (about 200 K)
    COLD = 'cold'                    # .level 26_300    (about 263 K)
    COOL = 'cool'                    # .level 28_300    (about 283 K)
    AMBIENT = 'ambient'              # .level None: the air's temperature (the default, never written)
    WARM = 'warm'                    # .level 31_000    (about 310 K)
    HOT = 'hot'                      # .level 37_300    (about 373 K)
    SCORCHING = 'scorching'          # .level 60_000    (about 600 K)

    @property
    def level(self) -> int | None: ...                  # hundredths of a kelvin; None for AMBIENT
    @property
    def kelvin(self) -> float | None: ...               # level / 100, for reading
    @classmethod
    def from_level(cls, *, level: int) -> Heat: ...     # the nearest fixed step (never AMBIENT)


HEIGHT_PIXELS_PER_LEVEL: Final = 1.0   # section 4.1
```

**The heat scale (owner, decision 9 and the owner's follow-up of 2026-11-24).** `Heat.level` is a
temperature in **hundredths of a kelvin**, the physics grid's own unit (the physics plan stores
every cell's temperature as an integer in hundredths of a kelvin: absolute zero is 0 and nothing is
negative). The owner: "Having a scale to absolute zero, however, allows us to update our physics
models to be more accurate if we ever crack it." The named steps map to physical values in this
one table, the only place they are defined:

| Name | Temperature | `.level` | Reads as |
|---|---|---|---|
| `absolute-zero` | 0 K | 0 | the bottom of the scale, the strongest cold source (nothing physical reaches it; Kelvin's body) |
| `frigid` | about 200 K (-73 °C) | 20000 | dry ice, a deep-space hull |
| `cold` | about 263 K (-10 °C) | 26300 | ice, a winter night |
| `cool` | about 283 K (10 °C) | 28300 | a cellar, cool stone |
| `ambient` (the default) | the scene's air temperature, not a fixed number | None | as warm as the air around it: exchanges no heat, follows the air |
| `warm` | about 310 K (37 °C) | 31000 | a warm-blooded body, a lamp that runs warm |
| `hot` | about 373 K (100 °C) | 37300 | boiling water, a stove top |
| `scorching` | about 600 K (327 °C) | 60000 | embers, an element glowing dull red, Nixie's eyes |

Files hold only the names, never the numbers, so the physics can grow more accurate later by
changing this table, with no file change and no version bump. `from_level` returns the nearest
fixed step (by temperature; ties to the colder) and never `ambient`, which is not a temperature but
"whatever the air is". The numbers are **(proposal)** first values for the physics plan's sub-plans
to tune.

Conversions, both ways, for each enum: `Glow('bright')` and `str(Glow.BRIGHT) == 'bright'` (a
StrEnum is its value); `Glow.BRIGHT.level == 0.8`; `Glow.from_level(level=0.75) is Glow.BRIGHT`.
`from_level` refuses a level outside the scale (`ValueError: a glow level is 0-1, not 1.5`) rather
than clipping, except `HeightLevel.from_level`, whose job is turning a computed height into a
cell (it clips: a generator's geometry may rise past 15).

Beside the enums, the same module holds the pygame-free rules (each a pure function, used by the
schema, the writer's check, the loader and Bitmappy, so there is one code path):

- `height_grid_problems(*, heights: str, pixel_rows: Sequence[str], transparent_glyphs: frozenset[str], path: str) -> list[str]`: section 2.7's heights rules.
- `parse_heights_reference(*, text: str, path: str) -> HeightsReference` and
  `resolve_heights_references(*, frames: Sequence[FrameHeights], path_of: ...) -> list[...]`: the
  reference rules, and each frame's resolved grid.
- `lighting_table_problems(*, lighting: Mapping[str, object], color_glyphs: frozenset[str], transparent_glyphs: frozenset[str], frames_have_heights: bool) -> list[str]`.
- `physics_table_problems(*, physics: Mapping[str, object], color_glyphs: frozenset[str], transparent_glyphs: frozenset[str]) -> list[str]`:
  the same rules, sharing the per-glyph table check with `lighting_table_problems` (one function
  checks "a table of glyph = named level" for any of the enums).
- `heat_pixels(*, glyph_rows: Sequence[str], heat: Mapping[str, Heat]) -> tuple[HeatPixel, ...]`:
  each pixel of a frame whose glyph has a heat other than `ambient`, as (column, row, `Heat`), in
  row order: the frame's heat sources (section 4.7).
- `adjusted_heights(*, rows: Sequence[str], was_transparent: ..., is_transparent: ...) -> tuple[str, ...]`:
  the one rule for a grid whose pixels changed (section 5d): a pixel that became transparent gets
  `█`; one that became visible gets the rounded mean of its visible 4-neighbors' levels, `0` when
  it has none.
- `heights_references(*, grids: Sequence[tuple[str, int, tuple[str, ...] | None]]) -> list[str | None]`:
  for the writer, each frame's `heights_from` (the first frame in file order with an identical
  grid) or None.

**`TRANSPARENCY_KEY_GLYPH` moves** from `animated.py:216` (a pygame module) to
`src/glitchygames/sprites/constants.py`, which imports only `typing`, beside `CORE_SPRITE_GLYPHS`;
`animated.py` imports it from there, so every existing `from glitchygames.sprites.animated import
TRANSPARENCY_KEY_GLYPH` (`owl_sprite.py`, `floor_light.py:92`, the mascot tests,
`tests/sprites/test_sprite_glyphs.py`) keeps working, and `material_data.py` and `sprite_toml.py`
take it without pygame. (Importing any `glitchygames.sprites` module runs the package's
`__init__`, which imports pygame; "pygame-free" means the module itself imports none, so it lifts
unchanged into the planned `glitchygames-sprite-format` package, as `sprite_file_schema`'s
docstring says.)

**The schema's strict mode and enums.** `sprite_file_schema`'s models are `strict=True`, and pydantic's
strict mode refuses a `str` for an enum field when validating Python data (only an enum instance
passes). The `Lighting` model therefore types its values as the enums with `Field(strict=False)`,
or as `Literal` of the members' values; a test feeds it a parsed document (plain strings) and
proves both a good value and a bad one. The `Physics` model the same.

```python title="src/glitchygames/sprites/sprite_file_schema.py (additions)"
class Lighting(_Section):
    mode: Annotated[LightingMode, Field(strict=False)] | None = None
    glow: dict[str, Annotated[Glow, Field(strict=False)]] | None = None
    shininess: dict[str, Annotated[Shininess, Field(strict=False)]] | None = None

class Physics(_Section):
    heat: dict[str, Annotated[Heat, Field(strict=False)]] | None = None

class Frame(_Section):          # existing, plus
    heights: str | None = None
    heights_from: str | None = None

class Sprite(_Section):         # existing, plus
    heights: str | None = None

class SpriteFile(BaseModel):    # existing, plus
    lighting: Lighting | None = None
    physics: Physics | None = None
```

At run time the loaded sprite keeps:

- per sprite, a frozen `SpriteLightData` (pydantic, `extra='forbid'`): `mode: LightingMode`,
  `glow: Mapping[str, Glow]`, `shininess: Mapping[str, Shininess]` (read-only mappings), a
  `fingerprint`; carried by the compile (`SHARED_SPRITE_FIELDS`);
- per sprite, a frozen `SpritePhysicsData`: `heat: Mapping[str, Heat]` (read-only), carried by the
  compile the same way, kept apart from `SpriteLightData` so presentation and gameplay never share
  a model (5.8b);
- per frame, a frozen `FrameLightData`: `heights: tuple[str, ...] | None` (the resolved grid, one
  object shared by every frame that had `heights_from` to it), `glyph_rows: tuple[str, ...] | None`
  (the frame's pixel rows as loaded, after the row tidying, so lighting can find each pixel's
  glyph), and a `fingerprint` (a SHA-256 of both), read by lighting and the cache keys. The
  physics reads the same `glyph_rows` (the file's data, never a rendered pixel) for heat.

---

## 4. The physics

For a reader who knows sprites but not lighting. Sections 4.1-4.6 are light (presentation and
art); 4.7 is heat (gameplay). Every lighting formula here is the code's, cited by file and line; the worked numbers in 4.6 come from running the script printed there against the real
engine, and the engine's own `light_contributions` gives the same pixel.

### 4.1 From a height grid to surface normals

A sprite is flat, but the light model pretends each pixel is a tiny tilted mirror-less tile. Which
way a tile faces is its **normal**: a unit-length arrow sticking out of the surface. A pixel facing
the light is bright, one facing away is dark. The height grid is how the file says which way each
pixel faces, without storing arrows: it stores how high each pixel stands, and the engine works
out the tilt from how heights change between neighbors.

1. **Levels to heights.** Each cell `0`-`F` is a height in pixels: level n stands n pixels above
   the sprite's plane (`HEIGHT_PIXELS_PER_LEVEL = 1.0`, **proposal**); `█` is 0, outside the
   sprite. The heights become the same `HeightField` the guessed shapes produce: "heights are in
   pixel units (a height of 3 is three pixels above the sprite's plane) and zero outside the
   sprite" (`src/glitchygames/lighting/shape.py:3-5`, the class at `shape.py:50`).
2. **The slope (the derivative across neighbors).** For each pixel, the slope left to right is half
   the difference between its right and left neighbors, and the same top to bottom:
   `dh/dx = (h[x+1] - h[x-1]) / 2`, `dh/dy = (h[y+1] - h[y-1]) / 2`
   (`central-differences`, `src/glitchygames/lighting/normals.py:150-152`; neighbors past the
   frame's border are copies of the border pixel, `normals.py:13`). It is the "central difference",
   the slope of the line through the two neighbors. (`sobel`, `normals.py:158-178`, averages three
   rows of it for smoother normals.)
3. **The normal.** `n = normalize(-strength * dh/dx, -strength * dh/dy, 1)`
   (`normals.py:127-139`), with x to the right, y down the image and z toward the viewer: ground
   rising to the right leans the normal left, toward the low side; flat ground faces the viewer,
   (0, 0, 1). `strength` (`NormalParameters`, default 1.0, `normals.py:103-108`) is the one knob for
   how steep the slopes read.
4. **The rim.** Heights outside the sprite are zero, so a pixel at the silhouette's edge leans
   outward: "that is what makes the rim catch light" (`normals.py:201-203`). Pixels outside the
   sprite face the viewer whatever their neighbors (`normals.py:226`).

**Why one level is one pixel (proposal).** It is the unit the guessed shapes already use, so a
grid written from a guessed shape (Bitmappy's "freeze", section 5d; the owls' fallback) lights the
same as the guess, only rounded, and `strength` stays the single steepness knob for both. Only
slopes matter: a pixel's height never moves it toward or away from a light (pixel centers sit in
the play plane, z = 0, `src/glitchygames/lighting/model.py:28-29`), so the scale is a statement
about tilt, not position. What it allows:

| Neighbors' difference (h[x+1] - h[x-1]) | Slope | Tilt from facing the viewer |
|---|---|---|
| 0 | 0 | 0° |
| 1 (one level over two pixels) | 0.5 | 26.6° |
| 2 | 1.0 | 45° |
| 4 | 2.0 | 63.4° |
| 15 (`F` beside `0`) | 7.5 | 82.4° |

A surface rising one level every two pixels has a smooth slope of 0.5; anything gentler comes out
in bands (a rise of one level every four pixels alternates 0.5 and 0, a staircase). That is the
price of 16 levels, and the pixel-art look accepts it; `strength` 0.5 halves every tilt for flatter
objects. Sixteen levels hold a dome over a sprite up to about 31 pixels across exactly (the dome's
peak is its smaller half-extent, `shape.py:342`); larger figures (the owls reach 50x48) are written
scaled to fit by their generators. Question 1 in section 10.

### 4.2 Lights

Lights are frozen models in world coordinates (`src/glitchygames/lighting/lights.py:82-160`),
expressed relative to each sprite in its native pixels by `lights_for_sprite` (`lights.py:458`:
every length divided by the sprite's scale, so a sprite drawn at 6x is lit as its native frame).

- **Point light** (`PointLight`, `lights.py:82-92`): a position, a `height` above the play plane
  (default 48), an sRGB `color`, an `intensity` and a `minimum_distance` (default 4). A firefly, a
  torch.
- **Directional light** (`DirectionalLight`, `lights.py:95-132`): a sun, the same direction at
  every pixel; the default `(1, 1, -1)` comes from the upper left. The vector toward it is the
  direction negated (`model.py:381`).
- **Ambient light** (`AmbientLight`, `lights.py:135`): light from everywhere, "a floor so nothing is
  pure black" (`lights.py:13`). A sprite may declare its own ambient in place of the scene's
  (`src/glitchygames/lighting/ambient.py`; presentation only).

### 4.3 The light model, term by term

Everything is computed in **linear light** and summed in a fixed order: ambient, the directionals,
then the points, each as declared, float64 throughout (`model.py:17-21`):

```text
total = albedo * (ambient + sum over lights of color * intensity * diffuse(n . l) * falloff)
      + highlights
```

1. **sRGB to linear.** Colors in files are sRGB, a curve made for screens: 128 is not half as
   bright as 255 (it is about 22%). Adding light only makes physical sense on linear values, so
   every albedo and light color is decoded first with the standard sRGB curve
   (`src/glitchygames/lighting/color.py:15-30`: `c / 12.92` up to 0.04045, else
   `((c + 0.055) / 1.055) ** 2.4`), and the light's color is multiplied by its intensity
   (`model.py:293-300`).
2. **Ambient.** `albedo * ambient_color * ambient_intensity` (`model.py:487`): the same everywhere,
   no direction. White at 1.0 gives the albedo back exactly (`ambient.py:13-14`).
3. **Direction to a point light.** From each pixel's center `(column + 0.5, row + 0.5, 0)` to the
   light at `(x, y, height)`: the offset, its length (the distance) and the unit vector l toward the
   light (`model.py:401-418`).
4. **Falloff (inverse square, with `minimum_distance`).** A point light spreads its light over a
   sphere, whose area grows with the square of the distance, so the light arriving falls with
   `1 / distance²`. The code normalizes it so a light at its own height straight above a flat
   pixel delivers exactly its `intensity`:
   `falloff = max(height, minimum_distance)² / max(distance, minimum_distance)²`
   (`model.py:411-416`). The `max` with `minimum_distance` keeps a light sitting on a pixel from
   dividing by zero (`model.py:24-28`). A directional light's falloff is 1 (`model.py:386`).
5. **Lambert diffuse, n · l.** A surface facing the light square-on catches the most light; tilted
   by an angle θ, the same beam spreads over a larger area, by cos θ, which is the dot product of
   the unit normal and the unit vector to the light. Facing away (negative) catches none:
   `max(0, n · l)` (`lambert`, `model.py:238-246`). The alternatives are `half-lambert`, softer
   into shadow (`model.py:249-257`), and `toon`, banded (`model.py:260-279`).
6. **Blinn-Phong specular, and `Shininess`.** A shiny surface also reflects a highlight toward the
   viewer. The half vector h lies halfway between "toward the light" and "toward the viewer"
   (0, 0, 1) (`model.py:361`); the closer the normal points along h, the brighter the highlight:
   `color * intensity * falloff * specular_strength * max(0, n · h) ** exponent`, only where
   n · l > 0 (`model.py:358-367`). The exponent sets the highlight's size (large: small and sharp)
   and `specular_strength` its brightness. Today one strength (default 0.0: no highlight) and one
   exponent (default 24) apply to a whole sprite (`src/glitchygames/lighting/materials.py:81-82`,
   filled per pixel with `np.full` at `materials.py:193`). With this change each pixel takes its
   glyph's `Shininess` **(proposal)**:

   | Shininess | `.level` | `specular_strength` | `exponent` | Looks like |
   |---|---|---|---|---|
   | `matte` | 0.0 | 0.0 | (unused) | cloth, feathers, stone: today's default |
   | `satin` | 0.25 | 0.125 | 8 | a soft broad sheen: waxed wood, skin |
   | `glossy` | 0.5 | 0.25 | 24 | paint, plastic, a beak (today's default exponent) |
   | `polished` | 0.75 | 0.5 | 64 | lacquer, glass, a lens |
   | `mirror` | 1.0 | 1.0 | 256 | chrome (a highlight a pixel or two wide) |

7. **Emissive `Glow`.** A glowing pixel gives off light of its own, whatever lights the scene has.
   Today glow is all or nothing: a color declared emissive takes "its albedo unchanged: every
   light's contribution there is zero" (`model.py:38-39`, `model.py:358-370` and `:505`). The named
   levels make it a fraction g of the pixel's own color **(proposal)**:
   `total = g * albedo + (1 - g) * reflected`, where `reflected` is everything above. At `none`
   (g = 0) the pixel is lit as any other; at `blazing` (g = 1) it is exactly today's emissive pixel,
   its stored color under any light; between, it never falls below `g * albedo` in the dark, and a
   bright light still brightens it. This is a blend, not a physical sum (a real glowing surface also
   reflects, `emission + reflected`); it is chosen so `blazing` reproduces today's `set_emissive`
   byte for byte and no glowing pixel is ever lit past its own color by its own light (the
   firefly sits on its own light). Question 2 in section 10. Glow does not light neighbors: a sprite
   that casts light carries a `PointLight` in code (master plan 5.4); a file's glow is how the pixel
   looks, not a light source.
8. **Back to sRGB, and clipping.** The total is clipped to 0-1 (a pixel cannot be brighter than
   white; a channel past 1 is cut, which can shift a hue toward yellow or white under a strong
   colored light), encoded with the inverse curve (`color.py:33-49`), scaled to 0-255 and rounded
   once, half to even (`src/glitchygames/lighting/pipeline.py:444-445`). Alpha is never touched
   (`pipeline.py:30-36`).

### 4.4 Quantization, and why it keeps the cache exact

Three things are rounded on purpose, each so the cache can never return a frame that differs from
a fresh computation:

- **Lights** (`lights.py:22-58`). Before lighting, each light is snapped to its band's
  representative: direction from the sprite's center in 64 angle steps, distance and height in 4
  bands per doubling (`2 ** (n / 4)`), color channels in steps of 8, intensity in steps of 1/32.
  The cache key is the band numbers (`SpriteSpaceLights.key()`, `lights.py:438`), and the model
  always lights from the representatives (`quantized()`, `lights.py:447`; `model.py:31-33`), so
  every light set with one key lights byte for byte alike. A cache hit is then exactly what a
  fresh computation would return, whatever happened before: determinism for replays. A light moving
  within its bands changes nothing; crossing a band edge steps the lighting.
- **Heights.** A grid holds integers, so the height field built from it is exact (no float noise
  between machines or loads), its fingerprint is a hash of the grid's text, and two frames with
  identical grids share one shape-cache entry. The guessed shapes are float computations from the
  pixels; a written grid is data.
- **Glow and shininess.** Five or six named steps, each a fixed table value, so a frame's material
  maps take a handful of exact floats; the per-frame digest of which glyph has which step is the
  material part of the lit-frame key (section 5c).

### 4.5 What lighting never does

It never writes `rect` or `visible`, never changes alpha, and never feeds a value the game reads
(the lighting scene's docstring, `src/glitchygames/lighting/scene.py:52-58`; the master plan's 5.8b).
Heights, glow and shininess are **presentation**: they change pixels only. The gameplay light level
(the physics plan's step 7) is computed from light sources declared in code and never reads them
**(owner, decision 6)**.

Heat (`[physics.heat]`, 4.7) is the one exception, by design: it is gameplay data, read from the
file's glyphs, never from rendered pixels.

Of the master plan's kinds (5.8b), light data is **art**: "a feature painted into a sprite file
that costs no lighting work ... is part of the sprite's art. It needs no option, since switching it
off would save nothing" (the owner, 2026-11-24, "Let's make it art"). Glow skips the light math and
a grid replaces the guess rather than adding work, so no graphics option switches light data off;
the presentation knobs stay the code's (a sprite's ambient, the floor light). Section 9's invariant
4 still proves it never reaches state.

### 4.6 Worked numbers: one Byte pixel on the dome, under the firefly at its brightest

The scene as the demo sets it up at the start: Byte's 32x32 frame centered on its starting place
(160, 86) in the 320x180 forest, so its top-left is (144, 70); the firefly at its home (136, 78)
(`src/demos/mascot-demo/src/mascot_demo/firefly.py:65`); the light at its brightest, the forest
design's section 6a values: height 48, intensity 1.6875 (band 54 of 32), sRGB (200, 255, 120),
ambient white at 0.0625, minimum distance 4 (`firefly.py:81-95`). Everything is in native pixels
(the 6x scale divides out, 4.2). The pixel: row 12, column 11, glyph `3`, the top of Byte's head,
sRGB (196, 156, 112). The guessed shape is the `dome` (the owner's decision 7).

**Step 1: the dome.** The dome is a hemisphere over the bounding ellipse of the sprite's visible
pixels, peak equal to the smaller half-extent (`shape.py:317-343`). Byte's visible rows are 10-29
(center 19.5, half-extent 10.0) and columns 6-23 (center 14.5, half-extent 9.0), so the peak is
9.0. At (12, 11): `9 * sqrt(1 - ((12 - 19.5) / 10)² - ((11 - 14.5) / 9)²) = 4.8153`. Its neighbors:
left (12, 10) 3.8971, right (12, 12) 5.4025, above (11, 11) 3.1980, below (13, 11) 5.8760.

!!! warning "A finding: the dome counts Byte's shadow as body"

    The shadow (`z`, black at alpha 80, rows 28-29) is visible, so it is inside the bounding
    ellipse: the dome's center is row 19.5, not the figure's 18.5, and the shadow is shaped as a
    rounded rim. Every guessed shape counts partial alpha as sprite (`AlbedoMap.opaque` is
    alpha above 0, `src/glitchygames/lighting/maps.py:196`). A height grid fixes it per file (the
    shadow written `0`); the guess is unchanged by this plan.

**Step 2: the normal.** `dh/dx = (5.4025 - 3.8971) / 2 = 0.7527`, `dh/dy = (5.8760 - 3.1980) / 2 =
1.3390`; `n = normalize(-0.7527, -1.3390, 1) = (-0.4107, -0.7305, 0.5456)`: the top of the head
faces up and to the left, as it should.

**Step 3: the light, relative to the frame, quantized.** As given, the firefly is at (-8, 8) from
the frame's top-left, 25.30 pixels from the frame's center (16, 16) at -161.57°. Its representative
(64 angle steps, 4 distance bands per doubling) is at (-9.7500, 8.1888); its height 48 falls in
band 22, representative `2 ** (22 / 4) = 45.2548`; the color and intensity are already on their
bands. The light is drawn 1.75 pixels left of where it is: the price of the cache's exactness.

**Step 4: toward the light.** From the pixel's center (11.5, 12.5): offset (-21.2500, -4.3112,
45.2548), distance 50.1812, `l = (-0.4235, -0.0859, 0.9018)`. Falloff
`45.2548² / 50.1812² = 0.8133`.

**Step 5: Lambert.** `n · l = 0.7287`.

**Step 6: linear light.** Albedo (196, 156, 112) decodes to (0.5520, 0.3325, 0.1620). The light
(200, 255, 120) at 1.6875 is (0.9747, 1.6875, 0.3169); the ambient (0.0625, 0.0625, 0.0625).
Ambient share `albedo * ambient = (0.0345, 0.0208, 0.0101)`. Diffuse share
`albedo * light * 0.7287 * 0.8133 = (0.3189, 0.3325, 0.0304)`. Total (0.3534, 0.3533, 0.0406).

**Step 7: back to sRGB.** Nothing is past 1, so nothing clips; encoded and rounded:
**(160, 160, 57)**, from the stored (196, 156, 112): the firefly's yellow-green, dimmed by distance
and tilt. The engine's `light_contributions` with default materials gives (160, 160, 57).

**Step 8: shininess (proposed).** `h = normalize(l + (0, 0, 1)) = (-0.2171, -0.0441, 0.9751)`,
`n · h = 0.6534`. `satin`: `0.6534 ** 8 = 0.0332`, highlight (0.0033, 0.0057, 0.0011), pixel
(161, 162, 58). `glossy` (`** 24`) and sharper: 0.0000, no change. A highlight shows only where the
normal nearly points along h: on this frame that is row 18, column 12 (glyph `4`, the chest), where
`n · h = 0.9976` and `0.9976 ** 24 = 0.9449`.

**Step 9: glow (proposed),** `g * albedo + (1 - g) * reflected` on this pixel: `none` (160, 160,
57); `faint` (168, 159, 72); `dim` (176, 159, 84); `soft` (183, 158, 95); `bright` (190, 157, 104);
`blazing` (196, 156, 112), the stored color.

**Step 10: from a written grid.** The dome rounded to whole levels gives the neighbors left `4`,
right `5`, above `3`, below `6`: `dh/dx = 0.5`, `dh/dy = 1.5`, `n = (-0.2673, -0.8018, 0.5345)`,
`n · l = 0.6641`, pixel **(154, 154, 55)** instead of (160, 160, 57). Rounding to 16 levels moves
this pixel by 6 steps of 255: the banding section 4.1 describes. The rounded grid's first rows, as
written in section 2.1:

```text
████0012332100████     row 10, columns 6-23
████1344554431████     row 11
██02455666655420██     row 12
██24566777766542██     row 13
```

??? example "The script that prints these numbers (run 2026-11-24 against this branch)"

    Run from the repository root:
    `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy uv run python byte_pixel_worked_example.py`.
    Worth staging as `.ledger/triage-tools/sprite-light-data/byte_pixel_worked_example.py` when
    the plan is approved (this plan's author was limited to the plan and docs files).

    ```python title="byte_pixel_worked_example.py"
    """Byte's forehead pixel on the dome, lit by the firefly at its brightest, step by step.

    Prints each step by hand and checks the result against the engine's own light model.
    """

    import math
    import tomllib
    from pathlib import Path

    import numpy as np
    import pygame

    from glitchygames.lighting.color import linear_to_srgb, srgb_to_linear
    from glitchygames.lighting.lights import AmbientLight, LightSet, PointLight, lights_for_sprite
    from glitchygames.lighting.maps import albedo_from_surface
    from glitchygames.lighting.materials import MaterialParameters, material_maps
    from glitchygames.lighting.model import LightingInputs, LightingParameters, light_contributions
    from glitchygames.lighting.normals import NormalParameters, compute_normals
    from glitchygames.lighting.regions import label_regions
    from glitchygames.lighting.shape import DomeParameters, compute_shape

    SPRITE = Path('src/demos/mascot-demo/src/mascot_demo/sprites/byte.toml')
    ROW, COLUMN = 12, 11  # a '3' pixel: the top of Byte's head
    # The demo's geometry: Byte's 32x32 frame centered on its starting place (160, 86) in the
    # 320x180 forest, the firefly at its home (136, 78); native pixels, scale 1
    SPRITE_TOP_LEFT = (160 - 16, 86 - 16)
    FIREFLY = (136.0, 78.0)

    document = tomllib.loads(SPRITE.read_text(encoding='utf-8'))
    rows = document['animation'][0]['frame'][0]['pixels'].strip('\n').split('\n')
    colors = document['colors']
    pygame.init()
    surface = pygame.Surface((len(rows[0]), len(rows)), pygame.SRCALPHA, 32)
    for y, row in enumerate(rows):
        for x, glyph in enumerate(row):
            c = colors[glyph]
            rgb = (c['red'], c['green'], c['blue'])
            alpha = 0 if rgb == (255, 0, 255) else c.get('alpha', 255)
            surface.set_at((x, y), (*rgb, alpha))

    albedo = albedo_from_surface(surface=surface)
    regions = label_regions(albedo=albedo)
    height = compute_shape(name='dome', albedo=albedo, regions=regions, parameters=DomeParameters())
    normals = compute_normals(
        name='central-differences', height=height, parameters=NormalParameters(),
        opaque=albedo.opaque,
    )

    # 1. The dome, by hand
    opaque_rows = np.nonzero(albedo.opaque.any(axis=1))[0]
    opaque_columns = np.nonzero(albedo.opaque.any(axis=0))[0]
    row_center = (opaque_rows[0] + opaque_rows[-1]) / 2
    row_half = (opaque_rows[-1] - opaque_rows[0] + 1) / 2
    column_center = (opaque_columns[0] + opaque_columns[-1]) / 2
    column_half = (opaque_columns[-1] - opaque_columns[0] + 1) / 2
    peak = min(row_half, column_half)

    def dome_height(r, c):
        s = ((r - row_center) / row_half) ** 2 + ((c - column_center) / column_half) ** 2
        return peak * math.sqrt(max(0.0, 1 - s)) if albedo.opaque[r, c] else 0.0

    for r, c in ((ROW, COLUMN - 1), (ROW, COLUMN), (ROW, COLUMN + 1), (ROW - 1, COLUMN),
                 (ROW + 1, COLUMN)):
        print(f'h({r}, {c}) = {dome_height(r, c):.4f}   engine {height.height[r, c]:.4f}')

    # 2. The normal
    gx = (dome_height(ROW, COLUMN + 1) - dome_height(ROW, COLUMN - 1)) / 2
    gy = (dome_height(ROW + 1, COLUMN) - dome_height(ROW - 1, COLUMN)) / 2
    n = np.array([-gx, -gy, 1.0])
    n = n / np.linalg.norm(n)
    print(f'n = {np.round(n, 4)}   engine {np.round(normals.normals[ROW, COLUMN], 4)}')

    # 3. The light relative to the frame, then its representative
    light_set = LightSet(
        points=(PointLight(world_x=FIREFLY[0], world_y=FIREFLY[1], height=48,
                           color=(200, 255, 120), intensity=1.6875, minimum_distance=4),),
        ambient=AmbientLight(intensity=2 / 32),
    )
    lights = lights_for_sprite(light_set=light_set, sprite_world_x=SPRITE_TOP_LEFT[0],
                               sprite_world_y=SPRITE_TOP_LEFT[1], scale=1, sprite_size=(32, 32))
    quantized = lights.quantized()
    q = quantized.points[0]
    print(f'representative light: x {q.x:.4f}, y {q.y:.4f}, height {q.height:.4f}')

    # 4-5. Toward the light, falloff, Lambert
    offset = np.array([q.x - (COLUMN + 0.5), q.y - (ROW + 0.5), q.height])
    distance = float(np.linalg.norm(offset))
    toward = offset / distance
    falloff = max(q.height, q.minimum_distance) ** 2 / max(distance, q.minimum_distance) ** 2
    cosine = max(0.0, float(n @ toward))
    print(f'l = {np.round(toward, 4)}, falloff {falloff:.4f}, n . l {cosine:.4f}')

    # 6-7. Linear light, the total, back to sRGB
    albedo_linear = albedo.color[ROW, COLUMN]
    light_linear = srgb_to_linear(values=np.array(q.color) / 255) * q.intensity
    ambient_linear = (srgb_to_linear(values=np.array(quantized.ambient.color) / 255)
                      * quantized.ambient.intensity)
    total = albedo_linear * ambient_linear + albedo_linear * light_linear * cosine * falloff
    srgb = np.rint(linear_to_srgb(values=np.clip(total, 0, 1)) * 255).astype(int)
    engine = light_contributions(
        inputs=LightingInputs(
            albedo=albedo, normals=normals,
            materials=material_maps(regions=regions, parameters=MaterialParameters()),
            lights=lights),
        model='lambert', parameters=LightingParameters(),
    )
    engine_srgb = np.rint(
        linear_to_srgb(values=np.clip(engine.total[ROW, COLUMN], 0, 1)) * 255).astype(int)
    print(f'lit {tuple(srgb)}   engine {tuple(engine_srgb)}')

    # 8. Proposed shininess
    half = toward + np.array([0.0, 0.0, 1.0])
    half = half / np.linalg.norm(half)
    facing = max(0.0, float(n @ half))
    for name, strength, exponent in (('satin', 0.125, 8), ('glossy', 0.25, 24)):
        highlight = light_linear * strength * facing ** exponent * falloff
        shiny = np.rint(linear_to_srgb(values=np.clip(total + highlight, 0, 1)) * 255)
        print(f'{name}: n . h {facing:.4f}, pixel {tuple(shiny.astype(int))}')

    # 9. Proposed glow: g * albedo + (1 - g) * reflected
    for name, level in (('none', 0.0), ('faint', 0.2), ('dim', 0.4), ('soft', 0.6),
                        ('bright', 0.8), ('blazing', 1.0)):
        glowing = level * albedo_linear + (1 - level) * total
        print(name, tuple(np.rint(linear_to_srgb(values=np.clip(glowing, 0, 1)) * 255)
                          .astype(int)))

    # 10. From a written grid: the dome rounded to whole levels
    grid = np.where(albedo.opaque, np.clip(np.rint(height.height), 0, 15), 0)
    gx = (grid[ROW, COLUMN + 1] - grid[ROW, COLUMN - 1]) / 2
    gy = (grid[ROW + 1, COLUMN] - grid[ROW - 1, COLUMN]) / 2
    n_grid = np.array([-gx, -gy, 1.0])
    n_grid = n_grid / np.linalg.norm(n_grid)
    total_grid = (albedo_linear * ambient_linear
                  + albedo_linear * light_linear * max(0.0, float(n_grid @ toward)) * falloff)
    print('from the grid',
          tuple(np.rint(linear_to_srgb(values=np.clip(total_grid, 0, 1)) * 255).astype(int)))
    ```

### 4.7 Heat on the physics grid (gameplay)

Heat is not built by this plan's lighting tasks: the physics grid it feeds is the physics plan's
(`plans/2026-11-24-physics-particles-and-fields.md`: one integer cell grid, 4 world pixels per cell
at 1x, temperature an integer per cell in hundredths of a kelvin, operators in flux form,
"sources and sinks (Kelvin draws heat; a fire gives heat and smoke)"). This plan puts the data in
the file, keeps it through every load and save, and defines how it becomes sources:

1. **Which pixels.** Each step, for each sprite in the scene's physics world, the pixels of its
   **current frame** whose glyph has a heat other than `ambient` (`heat_pixels`, section 3), read
   from the frame's `glyph_rows`: the file's data, identical on every machine. A blink that removes
   the eye glyph removes its heat that frame; a head turn moves it (owner, decision 8). A mirrored
   sprite's pixels are mirrored with it, as its hitbox is.
2. **Where.** Each pixel's world rectangle (the sprite's world position plus its column and row
   times its scale) falls in one or more cells; each cell gets the pixel's share by area, an
   integer count of the pixel's sub-cells, so a 6x sprite's pixel covers whole cells and a 1x
   sprite's pixel is a quarter-cell's share (4 world pixels a cell, 16 sub-areas).
3. **What.** A source pulls its cells toward `Heat.level` (hundredths of a kelvin): the physics
   plan's source operator moves each covered cell's temperature toward the source's by an integer
   flux proportional to the difference and the covered share, so a `scorching` eye heats its cells
   strongly and a `cool` stone barely, and a `frigid` or `absolute-zero` part draws heat out (a
   sink). The exchange rate per material (the physics plan's heat capacity and conductivity) is the
   physics plan's; the file gives only the temperature.
4. **Determinism.** Everything is integer, from integer data (the glyph rows, the frame index, the
   sprite's snapped world position, the scale), so the heat is identical on every platform and in
   every replay, and no graphics option changes it. The frame index comes from the animation's
   clock (`clock.frame_clock_seconds()`), which replays serve, so a replay blinks on the same steps.
5. **The trade-off (owner, decision 8).** The art drives the physics: redrawing a heat glyph, or
   retiming an animation that holds one, changes the heat and so the game, and golden replays that
   reach that sprite diverge. Such an art change is a gameplay change: it is reviewed as one, and
   its golden difference explained (section 7, risk 11).

---

## 5. State machines

### 5a. A sprite's lighting state

Whether a sprite is lit is decided at each frame's lighting step (`SceneLighting.light_sprites`,
`scene.py:428`) from, in order: whether it is an `AnimatedSprite`; whether the scene has lights at
all (`lights` is None until a game sets a light set, `scene.py:3-8`); the game's explicit `include`
or `exclude`; the file's `mode` (new); and the scene's policy (`LitPolicy`, `scene.py:123`).

**(proposal)** The file's `mode = "unlit"` is a layer between the engine's policy and the game's
code, as the lighting core resolves every parameter (engine defaults, then the game's code, then
later the AI, each recording its source: master plan 5.9 item 2): the art says what it wants, and a
game that explicitly asks otherwise wins. So `exclude` always unlights; `include` always lights (a
change: today `include` matters only under `opt-in`); with neither, `all-animated` lights the
sprite unless its file says `unlit`, and `opt-in` never lights it. Question 4 in section 10.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> IsAnimated
    state IsAnimated <<choice>>
    IsAnimated --> NeverLit: not an AnimatedSprite
    IsAnimated --> SceneLights: AnimatedSprite
    state SceneLights <<choice>>
    SceneLights --> Unlit: scene.lighting.lights is None
    SceneLights --> GameSaid: the scene has a light set
    state GameSaid <<choice>>
    GameSaid --> Unlit: exclude(sprite)
    GameSaid --> Lit: include(sprite)
    GameSaid --> FileMode: neither
    state FileMode <<choice>>
    FileMode --> Unlit: file says mode = unlit
    FileMode --> Policy: file lit (the default)
    state Policy <<choice>>
    Policy --> Lit: policy all-animated
    Policy --> Unlit: policy opt-in
    state Lit {
        direction LR
        [*] --> Ambient
        state Ambient <<choice>>
        Ambient --> OwnAmbient: the sprite declared set_ambient
        Ambient --> SceneAmbient: none declared
        OwnAmbient --> Shown
        SceneAmbient --> Shown
        Shown: image = lit_frame_with_look()
    }
    Unlit: image = unlit_frame_with_look()
    NeverLit: drawn exactly as before lighting existed
    Lit --> Unlit: excluded, lights removed, or left the scene
    Unlit --> Lit: included, lights added, or policy changed
```

- **Lit**: the step hands the sprite a binding (`SpriteLighting`: the scene's lights, its world
  place and scale, its ambient, its settings with its glow) and shows `lit_frame_with_look()`,
  computed once per change of frame, look or quantized light key.
- **The ambient**: a sprite that declared its own (`set_ambient`) is lit over it in place of the
  scene's (presentation only, `ambient.py:1-6`); it changes how a lit sprite looks, never whether
  it is lit.
- **Unlit and NeverLit** draw byte-identical to a scene without lighting. A sprite leaving the lit
  state gets its unlit image back at the next step (`scene.py:463-467`).
- **The file's light data** (heights, glow, shininess) matters only in **Lit**: an unlit sprite's
  data is loaded and kept (so it saves back) but never read.

### 5b. A frame's heights

Where a frame's height field comes from when it is lit. Loading decides the first three states
once; lighting reads the result.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> Loading
    state Loading <<choice>>
    Loading --> OwnGrid: frame has heights
    Loading --> Reference: frame has heights_from
    Loading --> NoGrid: neither
    Loading --> Refused: heights and heights_from, or a bad grid
    state Reference <<choice>>
    Reference --> Resolved: names a frame with its own grid, same size and silhouette
    Reference --> Refused: unknown animation or frame, itself, a chain, other size or silhouette
    Resolved: shares that frame's grid object (read-only)
    OwnGrid --> FromFile
    Resolved --> FromFile
    FromFile: HeightField = levels x HEIGHT_PIXELS_PER_LEVEL
    NoGrid --> Guessed
    Guessed: HeightField = compute_shape(strategy)<br/>the scene's strategy, dome for the owls
    FromFile --> Normals
    Guessed --> Normals
    Normals: compute_normals (central differences)
    state Mirrored <<choice>>
    Normals --> Mirrored: drawn
    Mirrored --> LitAsStored: mirrored is False
    Mirrored --> LitMirrored: mirrored is True
    LitMirrored: lights mirrored about the frame's center line<br/>same shape-cache entry
    Refused: the load fails, naming file and path
```

- **OwnGrid** and **Resolved** give the same `HeightField` from the grid: integers times
  `HEIGHT_PIXELS_PER_LEVEL`, zero under `█` (section 4.1).
- **Guessed** is today's path, unchanged: `compute_shape` with the scene's shape strategy and
  parameters (`pipeline.py:411-430`, default `distance-bevel`; the forest's owls `dome`).
- **Refused** fails the whole load (section 2.7): a sprite never loads with some frames silently
  guessed because their reference was wrong.
- **Mirrored** (`AnimatedSprite.mirrored`): the frame is lit with its lights mirrored, which equals
  lighting the mirrored frame with `normals.flipped` (`scene.py:68-74`, `normals.py:230-239`). File
  heights change nothing here: the mirror is applied to lights, not to the grid, so a mirrored
  sprite shares the unmirrored frame's shape-cache entry.
- A sprite whose file says `unlit` never reaches this machine: its frames have no grids (refused,
  2.7), and it is not lit unless the game includes it, in which case its frames are **Guessed**.

### 5c. The lit-frame and shape caches

Two process caches (`pipeline.py:7-19`), shaped like the sprite compile cache: read-only values,
keyed by everything that changes them, least recently used dropped past a byte limit
(`SHAPE_CACHE` 64 MiB, `LIT_FRAME_CACHE` 128 MiB), and in front of them each sprite's own scaled
copy for its current light key (`AnimatedSprite._lit_surface_cache`). An entry is never changed or
"invalidated" in place: when what it was computed from changes, the key changes, the old entry is
simply never asked for again and ages out. That is why the key must hold everything.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Cold
    Cold: no entry for this key
    Cold --> Bound: the lighting step binds the sprite<br/>keys worked out (frame, settings, lights)
    Bound --> Hit: LIT_FRAME_CACHE has the lit key
    Bound --> ShapeHit: lit key missing, SHAPE_CACHE has the shape key
    Bound --> ShapeMiss: both missing
    ShapeMiss --> ShapeHit: shape stages computed and kept
    ShapeHit --> Kept: materials, contributions and output computed, lit frame kept
    Kept --> Hit
    Hit --> Shown: scaled once into the sprite's own store, image set
    Shown --> Shown: same frame, look and light key (no work)
    Shown --> Relit: new light key (a light crossed a band)
    Relit --> Bound
    Shown --> Rekeyed: heights, pixels, glyph rows or glyph lighting edited
    Rekeyed --> Bound: new fingerprints, new keys
    Kept --> Evicted: least recently used past the byte limit
    Evicted --> Cold
```

What each key holds after this change (new parts in **bold**):

| Key | Parts |
|---|---|
| Shape key (`SHAPE_CACHE`) | the frame's pixel fingerprint; the surface format; **the shape source: `('file-heights', grid digest)` or `('guessed', strategy name, parameters fingerprint)`**; the normal strategy and its parameters' fingerprint |
| Lit key (`LIT_FRAME_CACHE`) | `lights.key()` (the quantized lights); the light model and its parameters' fingerprint; the sprite's material parameters' fingerprint (code glow, `materials.py:352`); **the frame's material digest (each pixel's glow and shininess step, from its glyph and the file's `[lighting]`)**; the output mode; the shape key |
| The sprite's own store (`_lit_surface_cache`) | the draw key (`scene.py:258-275`: flip, light key, settings parts) **plus the frame's light-data fingerprint**; holds the scaled lit frames for one light key |

- **Cold to Bound**: `_lighting_keys` (`pipeline.py:484-520`) works the keys out once per call.
- **Hit**: about 40 microseconds for a 32x32 frame; **ShapeHit to Kept** (a moved light) about
  0.37 ms; **ShapeMiss** (cold) about 3.5 ms (`pipeline.py:46-59`, measured on an M4 Max).
- **Rekeyed** is the state the surface map's risk 3 is about. Today a compile-shared frame's
  fingerprint comes from the file's text, which will cover heights; a frame of a sprite's own
  (Bitmappy's, edited) is fingerprinted from its RGBA alone (`src/glitchygames/sprites/animated.py:951-953`),
  so an edited grid would light from the old shape. The fix is the shape key's shape source: the
  grid's digest is in the key whatever the frame fingerprint covers, and the material digest in the
  lit key; a test edits only a frame's heights and sees the lit pixels change.
- **Evicted**: a sprite's next draw recomputes from **Cold**; nothing else notices.

### 5d. Editing a frame's heights in Bitmappy

Bitmappy keeps every frame's grid in memory as the frame's own (copy on write: frames that loaded
one grid share it until one is edited), and writes `heights_from` only at save, from grid equality
(section 2.3). So no edit can break a reference: references do not exist between saves.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> NoGrid: a new or loaded frame without heights
    [*] --> OwnGrid: loaded with heights or heights_from
    NoGrid: lit from the guessed shape (preview)
    OwnGrid: the frame's own grid (shared until edited)
    NoGrid --> OwnGrid: freeze the guessed shape (rounded to 0-F)
    OwnGrid --> NoGrid: clear heights
    OwnGrid --> OwnGrid: paint a height (heights view)
    OwnGrid --> OwnGrid: paint a color, pixel stays visible (level kept)
    OwnGrid --> OwnGrid: paint a color on a transparent pixel (rounded mean of visible neighbors, else 0)
    OwnGrid --> OwnGrid: erase a pixel (cell becomes █)
    OwnGrid --> OwnGrid: resize canvas (grid resized with the pixels, new cells █)
    OwnGrid --> OwnGrid: paste with heights (pasted cells' levels)
    OwnGrid --> OwnGrid: paste without heights (the paint rule per pasted pixel)
    NoGrid --> NoGrid: any pixel edit (the guess follows the pixels)
    OwnGrid --> Deleted: delete frame
    NoGrid --> Deleted: delete frame
    Deleted --> OwnGrid: undo (grid restored)
    Deleted --> NoGrid: undo
    Deleted: frame and grid gone, other frames untouched
    OwnGrid --> Saved: save
    NoGrid --> Saved: save
    Saved: the writer compares grids in file order<br/>first of each grid writes heights<br/>every match writes heights_from
    Saved --> OwnGrid
    Saved --> NoGrid
```

- **Undo and redo** restore pixels and heights together: every history entry that records pixel
  changes records the grid's change in the same entry (`history/operations.py:40 PixelChange`
  gains the cell's level before and after), so an undo never leaves a grid out of step with its
  pixels.
- **Add frame**: a blank frame starts in **NoGrid**; "duplicate frame" copies the grid (shared
  until edited).
- **Rename animation** (`animated.py:1490`) changes nothing in memory; the next save writes the new
  name in every `heights_from` that names it. **Reordering frames** likewise.
- **When `heights_from` is rewritten**: at every save, for every frame. **When it is broken**:
  never by Bitmappy; only a hand-edited file can name a missing frame, and that file is refused at
  load (5b), naming the frame.
- The paint rule for a newly visible pixel (`adjusted_heights`, section 3) is the one the engine's
  `SpriteFrame.set_pixel_data` uses too, so a game that edits pixels in code keeps a valid grid by
  the same rule.
- **(proposal)** Editing one frame's heights does not change frames that shared its grid (each
  frame is what it shows). A command "apply these heights to every frame with the same silhouette"
  covers the common wish to edit an animation's shape once. Question 6 in section 10.

### 5e. A frame's heat sources

What one sprite gives the physics grid on one step. Nothing here reads lighting state.

```mermaid
stateDiagram-v2
    direction TB
    [*] --> InWorld
    state InWorld <<choice>>
    InWorld --> NoHeat: not in the scene's physics world
    InWorld --> FileHeat: in the physics world
    state FileHeat <<choice>>
    FileHeat --> NoHeat: the file has no physics heat
    FileHeat --> CurrentFrame: the file names heat glyphs
    CurrentFrame: the current frame's glyph rows
    state GlyphsPresent <<choice>>
    CurrentFrame --> GlyphsPresent
    GlyphsPresent --> NoHeat: no heat glyph in this frame (a blink)
    GlyphsPresent --> Sources: heat glyph pixels found
    Sources: one source per pixel, at its world place<br/>mirrored with the sprite
    Sources --> Cells: share by area into the grid's cells
    Cells: each covered cell pulled toward the glyph's temperature<br/>warm and hotter heat it, cool and colder draw heat out
    NoHeat: the sprite exchanges no heat this step
    Cells --> [*]
    NoHeat --> [*]
```

- **Lighting's mode and policy play no part:** an unlit or excluded sprite is as hot as its file
  says.
- **A frame change, a move or a mirror** changes the sources on the next step; nothing is cached
  across steps beyond each frame's `heat_pixels` (computed once per frame at load, read-only).
- **Hidden sprites** (`hidden = True`): **(proposal)** they keep their heat while in the physics
  world (a hidden stove is still hot); question 11 in section 10.

---

## 6. Every change, grouped as the surface map groups them

Each entry of `.ledger/triage-tools/sprite-light-data/surface-map.md`, by name: **change**, **check
only** (read and confirm, with a test where one is named), or **out of scope** with the reason.
Line numbers are the map's (2026-11-24).

### 6.1 Parsing and validation

| Map entry | Verdict | What |
|---|---|---|
| `sprite_toml.py:28 CURRENT_SPRITE_FORMAT_VERSION = 1` | change | `2`; the comment at :23-27 gains "version 2: light data (`heights`, `heights_from`, `[lighting]`); the planned `enhance` key and `[ramps]` table become version 3, or join 2 if they land first" |
| `sprite_toml.py:297-313 _version_zero_to_one`, `SPRITE_FORMAT_MIGRATIONS` | change | register `_version_one_to_two`, a pure copy (every new key is optional, so a version 1 document is a valid version 2 one) |
| `sprite_toml.py:316-357 upgrade_sprite_document`, `:274 parse_sprite_toml`, `:360 sprite_header_text`; `src/glitchygames/file_header.py` | check only | they follow the constant; a version 3 header is refused with "update glitchygames" (test) |
| `sprite_toml.py:45-60 SPRITE_KEYS`, `FRAME_KEYS`, `COLOR_KEYS` | change | `SPRITE_KEYS` + `heights`; `FRAME_KEYS` + `heights`, `heights_from`; `COLOR_KEYS` unchanged (the owner chose `[lighting]`, not color fields); `DOCUMENT_KEYS` + `lighting`; new `LIGHTING_KEYS = {mode, glow, shininess}` |
| `sprite_toml.py:64-86` value-kind tables | change | `heights` a `'string'` in the sprite and frame tables, `heights_from` in the frame table; `[lighting]` checked by its own `_check_lighting`, as `_check_hitbox` (:780) checks hitboxes |
| `sprite_toml.py:630-731 _document_problems`, `_check_animations` | change | call the shared rules (`material_data.height_grid_problems`, the reference rules, `lighting_table_problems`), so the writer refuses what the loader refuses |
| `sprite_file_schema.py:60 Header.version` | check only | follows the constant (`le=CURRENT_SPRITE_FORMAT_VERSION`) |
| `sprite_file_schema.py:72 Color` | check only | unchanged |
| `sprite_file_schema.py:81 Frame`, `:108 Sprite`, `SpriteFile` | change | `heights`, `heights_from`, `lighting` (section 3); every model stays `extra='forbid'`; the enum fields `strict=False` |
| `animated.py:2196`, `:2210 _convert_static_sprite` | change | a static `[sprite] heights` lands on its one frame |
| `pixel_utils.py` (`normalize_pixel_rows`, `palette_key_problems`) | change | heights reuse the tidying only; no repair: a bad grid is refused (`height_grid_problems`); `palette_key_problems` unchanged |

### 6.2 Writing

| Map entry | Verdict | What |
|---|---|---|
| `sprite_toml.py:602 _sprite_section` | change | writes `heights` after `pixels` as a block |
| `sprite_toml.py:816` frame writer tuple, `:827 _frame_value` | change | tuple `('namespace', 'frame_index', 'frame_interval', 'pixels', 'heights', 'heights_from')`; `_frame_value` writes `heights` as a block too |
| `sprite_toml.py:863` color writer tuple | check only | unchanged; a new `_lighting_section` writes `[lighting]` after `[colors]`, `mode` first, then `[lighting.glow]`, `[lighting.shininess]`, glyphs in `[colors]` order |
| `sprite_toml.py:504/571 split_sprite_text` / `_frame_text` | change | each split frame carries its own grid (a `heights_from` resolved inline: a one-frame file has no reference), `[lighting]` entries for the glyphs it keeps, and `mode` |
| `animated.py:2646 to_text`, `:2672 _static_document`, `:2995 _build_toml_data_structure`, `:3119 _create_toml_frame_data` | change | write each frame's grid, or `heights_from` from `material_data.heights_references` (worked out at write, so the renumbering of `frame_index` by position cannot retarget it) |
| `animated.py:3254 _color_definition`, `:2969 _saved_color_definitions` | change | a palette entry is a glyph's color **and its lighting**; a save assigns glyphs per (RGBA, glow, shininess), so two glyphs of one color with different lighting both survive; `[lighting]` written from the entries |
| `bitmappy_sprite.py:450 _write_static_toml` (`tomli_w`), `:664 _create_toml_config` | change | route through `write_sprite_toml`, so they cannot drop keys; `_create_toml_config` drops alpha today (the map's note): a bug this fixes, reported, with its regression test |
| `sprite_text.py:148 sprite_text_from_frames` | change | takes each frame's grid and the glyph lighting, writes them |
| Bitmappy `animated_canvas.py:1277 _save_to_file`, `:1732 _save_as_static_sprite` (via `copy_sprite_metadata_from`, `animated.py:1662`) | change | carry the light data; `copy_sprite_metadata_from` copies `SpriteLightData` |
| Bitmappy `toml_processing.py:946 generate_toml_content`; `ai_manager.py:713 _construct_toml_with_preserved_formatting` (colors :755-767), `:1124`; `alpha.py:106 _convert_colors_to_rgba` | change | each either routes through the shared writer or carries `heights`, `heights_from` and `[lighting]`; each gets a round-trip conservation test |
| Art: `owl_sprite.py:397`, `forest/build.py:132` (`'version': 1`) | change | write `CURRENT_SPRITE_FORMAT_VERSION`; `owl_sprite.py:434 color_table`, `:467 checked_sprite_text` carry heights and lighting (Task 6) |
| Zombies `art/build.py:78 canonical_text` | change | the version only (its regeneration tests write the current version); Zombies' heights wait for its unshaded move (master plan sub-plan 5) |
| `forest.py:66-68,313,335` (the mirrored backdrop) | change | mirroring a frame's text mirrors its grid too (each row reversed); normals follow from the mirrored heights |
| `floor_light.py:63 floor_light_text` | change | the cut takes the grid's cells with the pixels |
| `game.py:283-292 owl_summary` | check only | reads up to the first frame's closing `"""`; `heights` follows `pixels` and `[lighting]` follows `[colors]`, so the name it reads is unaffected (test with a version 2 owl) |
| The converter, `plans/2026-11-20-sprite-color-profiles-2-converter.md` decisions 9, 12, 15 | out of scope | not built; constraint for it: merging two glyphs merges their lighting only when equal; glyphs differing in glow or shininess are never merged (a glyph is a color plus its lighting) |

### 6.3 Loading into sprites

| Map entry | Verdict | What |
|---|---|---|
| `animated.py:2063 _load_text_uncached`, `:2288 build_color_map`, `:2384 _create_toml_frame` | change | read and resolve heights (5b), build `SpriteLightData` and each frame's `FrameLightData` |
| `frame.py:157-192 SpriteFrame.__init__` | change | a `light_data: FrameLightData` slot (read-only; None for a frame built in code) |
| `frame.py:196 sharing` | change | shares the light data object, never copies it |
| `frame.py:416 set_pixel_data` | change | keeps a grid valid by `adjusted_heights` (5d) |
| `compiled_sprites.py:52 SHARED_SPRITE_FIELDS`, `:97 CompiledSprite` | change | + the sprite's `SpriteLightData`; `CompiledSprite` (`extra='forbid'`) gains the field |
| `animated.py:1962 _compile_of_this_load`, `:2006 _apply_compiled_sprite` | change | capture and apply it |
| `tests/sprites/test_animated_sprite.py` (TestSharedFrames) | change | the conservation test covers the new fields, as it covers every shared field |
| `factory.py:30,72` | check only | the content check: a version 2 file with light data is still one sprite |
| `catalog.py:98` | check only | the version bump is enough (tags and names only) |
| `bitmappy_sprite.py:285 _parse_static_toml_data` | change | reads a static `heights` (or refuses it with the shared rule) |

### 6.4 Lighting

| Map entry | Verdict | What |
|---|---|---|
| `pipeline.py:411 _shape_stages`; `shape.py:426 compute_shape`, `SHAPE_STRATEGIES:411` | change | a frame with a grid builds its `HeightField` from it (5b); without one, the strategy as today |
| `shape.py:50 HeightField` | check only | already pixel units; the grid maps by `HEIGHT_PIXELS_PER_LEVEL` |
| `pipeline.py:484-520 _lighting_keys`; `animated.py:951-953` | change | the shape source and the material digest in the keys (5c) |
| `materials.py:73 MaterialParameters`, `:171 material_maps` | change | per-pixel `specular_strength`, `shininess` exponent and glow fraction from the frame's glyphs and `[lighting]`; `MaterialMaps.emissive` (bool) becomes a glow fraction (float, 0-1); code-declared colors (`set_emissive`) are `blazing` and win over the file for their pixels (the game layer above the file) |
| `pipeline.py:144 lit_key_part` | change | joined by the frame's material digest (5c) |
| `materials.py:300 set_emissive` (the map's "pipeline.py:300") | change | unchanged API; merged with the file's glow as above |
| `materials.py:7` docstring ("no sprite format change"), `ambient.py:19` | change | say the file may carry glow (version 2) and the code's declaration is the layer above it; ambient stays code-only |
| `model.py` (`_light_share`, `light_contributions`) | change | the glow blend (4.3 item 7) in place of the boolean clear; `blazing` gives today's bytes |
| `scene.py:123 LitPolicy`, `:391 exclude`, `:426 is_lit` | change | the file's `mode` and the explicit `include` (5a) |
| `normals.py:230 flipped` | check only | correct for file heights as for guessed (5b) |
| `FIREFLY_GLOW_COLORS` (`test_mascot_demo_art_forest.py:945`, `firefly.py:76-80`) | change | the firefly's file says `blazing` for its three glyphs; the demo's copy, its `set_emissive` and the copy check go (Task 6) |

### 6.5 Checks and tests

| Map entry | Verdict | What |
|---|---|---|
| `testing/sprite_files.py:469 check_save_keeps_the_parsed_document` | check only | already fails on any dropped value; fed new fixtures carrying every field |
| `testing/sprite_files.py:185 check_values_match_the_schema` | check only | runs the extended schema over every shipped file |
| `testing/sprite_files.py:207 check_rows_have_equal_lengths` | change | a twin, `check_heights_match_their_pixels`, over every shipped file |
| round trips `:310`, `:342`, `:425` | change | each gains a light-data fixture |
| `tests/test_workspace_sprite_files.py`, `tests/workspace_sprite_files.py`, `tests/test_repository_sprite_files.py`, `tests/sprites/test_engine_sprite_files.py`, `tests/sprites/test_sprite_file_schema.py` | change | the new check joins their lists; the schema tests gain the new models' cases |
| Version-1 assertions: `tests/sprites/test_sprite_toml.py:683,689`; `test_sprite_text.py:1023`; `test_sprite_bitmappy.py:520`; `test_sprite_catalog.py:80`; `tests/ai/test_sprite_generator.py:1197,1207`; `tests/services/test_sprite_generation_service.py:120`; `src/apps/bitmappy/tests/test_bitmappy.py:405`, `test_bitmappy_toml_processing.py:547`; `src/games/clockwork-keep/tests/test_clockwork_keep_package_data.py:31`; `src/games/zombies-aint-my-neighbors/tests/test_zombies_aint_my_neighbors_package_data.py:20` | change | each asserts "the current version": compare with `CURRENT_SPRITE_FORMAT_VERSION`, never the literal `2`, so the next bump touches none of them; a test that is about version 1 itself keeps its version 1 input and asserts the upgrade |
| Byte-for-byte regenerations: `src/demos/mascot-demo-art/tests/test_mascot_demo_art.py:102`; `test_mascot_demo_art_forest.py:143,908`; Zombies `test_..._art.py:226,487,505`, `test_..._monster_art.py:381` | change | the committed files are regenerated, as a reviewed step, in the task that changes their generator (version line; heights and lighting for the owls and forest) |
| The 157 shipped files at `version = 1`, 12 without a header | check only | not rewritten: they load through the chain (a test loads one of each kind and compares with its version 2 rewrite) |

### 6.6 Other consumers

| Map entry | Verdict | What |
|---|---|---|
| AI: `src/glitchygames/ai/sprite_generator.py:40,64,124` (the prompt says `version = 1`) | change | the prompt names `CURRENT_SPRITE_FORMAT_VERSION`; it does not ask the model for light data (a later AI feature) |
| `sprite_generator.py:248/:281` (examples RGB(A) only), `:483` | check only | the examples stay without light data; the generated text is validated as any file |
| `ai_console.py:362`, `events/sprite_spawn.py:78`, `sprites/spawned.py:62` | check only | pass the text through |
| `ai_introspection.py:339` | out of scope, reported | it reads `value.image`, which copies a shared frame; should read `read_only_image` (a separate bug, the map's aside; recorded in `bugs/` by whoever fixes it) |
| `services/sprite_generation_service.py:351`, `api/client.py:265` | check only | version assertions (6.5) |
| QuickLook: `src/quicklook/Sources/SpriteCore/SpriteDocument.swift:4-7` | check only now; Task 9 | it ignores unknown keys, so `heights` and `[lighting]` are skipped and version 2 files preview as today; it never checks the header, so it never refuses a newer version (commit 90909e410). Task 9 makes it read the header and the grid for its lit view (`plans/future-work.md:145`) |
| Browser: `scripts/build_browser_bundle.py:84` (Pyodide 3.14, numpy only) | check only | the new module is standard library; no dependency added |
| Docs: `docs/glitchygames/sprites/index.md:144-180`; `ANIMATION_README.md:32-180` (:128 "stay version 0" stale; :129 contradicts the strict schema); `docs/architecture/bitmappy.md:465-510`; `LOADER_README.md`; `src/glitchygames/ai/README.md`; `docs/specs/2026-10-29-sprite-quicklook-design.md` | change | Task 8; the new site page exists already (this change) |
| Spritesheets (`plans/2026-11-06-spritesheet-formats-design.md`) | out of scope | none built; the design gains a line: a sheet keeps a grid per frame |
| Bitmappy frame holders: `history/commands.py:622,1000`; `frame_operations.py:113/174`; `film_strip_events.py:600,761`; `film_strip_coordinator.py:83,332,692,901`; `pixel_ops.py:133`; `film_strip_sprite.py:693`; `editor.py:371`; `history/operations.py:40 PixelChange` | change | each carries the grid with the pixels (5d) |
| `onion_skinning.py` | check only | state only; draws pixels, not heights |
| `animated.py:1490 rename_animation` | check only | no references in memory (2.3); a test renames and saves |
| `glyphs.py`, `glyph_ranges.py`, `scripts/build_sprite_glyphs.py` | check only | `█` is outside `SPRITE_GLYPHS`; the height characters are core glyphs but live in their own grid |
| `TRANSPARENCY_KEY_GLYPH` (`animated.py:216`) | change | moves to `constants.py` (section 3) |

### 6.7 Held items

| Map entry | Verdict | What |
|---|---|---|
| `plans/future-work.md:1967-1974`, the per-sprite lighting opt-in in the file | change | taken up: `mode = "unlit"` (the owner's reminder is this plan); the item is marked |
| Color profiles: the converter's lighting, its future `enhance`/`[ramps]` key | out of scope | constraint recorded (6.2); `[ramps]` sequences after version 2 |
| The lighting plans' "no format change" lines (`plans/2026-11-23-engine-lighting.md:27,122,161`; `plans/2026-11-24-engine-lighting-3-owl-forest.md:83`) | change | annotated with the owner's reversal of 2026-11-24, history kept (this change) |

### 6.8b `[physics]` across the map (owner, decision 11)

`[physics]` follows `[lighting]` through every entry above that touches `[lighting]`:

| Map group | What `[physics]` adds |
|---|---|
| 6.1 Parsing | `DOCUMENT_KEYS` + `physics`; `PHYSICS_KEYS = {heat}`; `_check_physics` beside `_check_lighting`; the schema's `Physics` model |
| 6.2 Writing | `_physics_section` after `_lighting_section`; `split_sprite_text` keeps the kept glyphs' heat; the palette entry's identity becomes (RGBA, glow, shininess, heat), so two glyphs of one color with different heat both survive; every hand-written writer carries it or routes through the shared writer |
| 6.3 Loading | `SpritePhysicsData` in `SHARED_SPRITE_FIELDS` and `CompiledSprite`; each frame's `heat_pixels` from its glyph rows |
| 6.4 Lighting | none: lighting never reads `[physics]` |
| 6.5 Checks | the conservation test and `check_save_keeps_the_parsed_document` fixtures carry `[physics.heat]` |
| 6.6 Consumers | Bitmappy's palette shows and edits a glyph's heat beside its glow and shininess (Task 5); the AI prompt does not ask for it yet; QuickLook ignores it |
| The physics plan | its materials are "declared in code per sprite class or file, like glow (no sprite format change)" (its 3.5): this reverses that for heat, by the owner's decision 8; code-declared materials stay, as the layer above the file, as `set_emissive` is above the file's glow |

### 6.8 Version history

| Map entry | Verdict | What |
|---|---|---|
| 90909e410 (format version and migration registry) | check only | this change follows its pattern: a converter per step, every writer writes the current version, no committed file rewritten by hand |

---

## 7. Risks, mitigations, and the test that proves each

| # | Risk (the map's) | Mitigation | Proving test |
|---|---|---|---|
| 1 | Round-trip loss: `_color_definition`, `build_color_map` and the tuple-only `_color_map` drop lighting; `SpriteFrame` has no heights; `_create_toml_frame_data`'s renumbering retargets `heights_from` | light data rides the palette entry and the frame (6.2, 6.3); `heights_from` is derived at write, never stored (2.3) | `test_every_light_data_field_survives_every_writer` (parametrized over every writer, section 9 invariant 1); `test_reordering_frames_rewrites_heights_from_to_the_moved_grid` |
| 2 | Fixed-key writers refuse new keys; hand-written writers drop them (`bitmappy_sprite.py:450,664`, `ai_manager.py:713`, `alpha.py:106`, `toml_processing.py:946`, `sprite_generator.py:248,281`, `split_sprite_text`) | every writer routes through `write_sprite_toml` or is listed in the conservation test's writer list; a test fails when a module writes `[colors]` without being listed | the same parametrized test; `test_every_module_that_writes_sprite_text_is_in_the_conservation_list` (a source scan for `[colors` writers) |
| 3 | Caches: own-frame keys hash RGBA only (stale heights); strategy names don't say "file heights"; the lit key needs per-sprite materials; `CompiledSprite`/`SHARED_SPRITE_FIELDS` must carry the fields | the shape source and the material digest in the keys (5c); the compile carries `SpriteLightData` | `test_editing_only_heights_changes_the_lit_frame`; `test_two_frames_differing_only_in_glyph_lighting_never_share_a_lit_frame`; TestSharedFrames' conservation over the new field |
| 4 | Glow matched by color, not glyph | the `[lighting]` section is by glyph, and lighting reads each pixel's glyph from the frame's `glyph_rows` | `test_two_glyphs_of_one_color_glow_differently` |
| 5 | Bitmappy edits pixels without heights (resize, paste, undo-delete, add frame, rename) | every frame holder carries the grid (6.6); one rule for newly visible pixels (`adjusted_heights`); history entries hold both | Bitmappy tests per operation in 5d, each ending in `check_heights_match_their_pixels` and a save-and-load round trip |
| 6 | Version-bump fallout: about 13 tests, hardcoded builds, the regenerations, the AI prompt, QuickLook never refusing | assertions compare with the constant; builds use it; regenerations reviewed; QuickLook's header check in Task 9 | the existing tests, changed once; `test_no_test_asserts_a_literal_sprite_format_version` (a scan); Task 9's Swift test |
| 7 | Pygame-free modules must validate `█` without importing `animated.py` | `TRANSPARENCY_KEY_GLYPH` in `constants.py`; the rules in `material_data.py` (standard library only) | `test_material_data_and_sprite_toml_import_no_pygame` (a child interpreter imports the modules' files with pygame blocked, as the lift requires) |
| 8 | Static layout: where `heights` goes, and a reference meaningless in one frame | `[sprite] heights` under `[sprite] pixels`; `heights_from` refused in `[sprite]` (2.5, 2.7) | `test_a_static_sprite_keeps_its_heights_through_a_save`; `test_a_static_heights_from_is_refused` |

Risks the map does not list, found writing this plan (11 and 12 with the owner's heat decisions):

| # | Risk | Mitigation | Proving test |
|---|---|---|---|
| 9 | Byte-identical lighting of version 1 files, and of code glow, after the model's glow and shininess change | `matte` is today's default material (strength 0) and `blazing` is today's emissive; no data means today's path | `test_a_file_without_light_data_lights_byte_identical_at_versions_1_and_2`; the forest's existing lit-pixel tests unchanged after the firefly's file takes `blazing` |
| 10 | The schema's strict mode refuses a string for an enum field | `Field(strict=False)` on the enum fields (section 3) | `test_the_schema_reads_glow_names_from_a_parsed_document` |
| 11 | The art drives the physics: redrawing a heat glyph or retiming its animation changes the game, and golden replays reaching that sprite diverge (owner, decision 8) | heat changes are reviewed as gameplay changes; the regeneration tests show the file change and the golden replays show the play change, each explained, never re-recorded to make a change pass | `test_a_heat_glyph_moved_one_pixel_moves_its_source_one_pixel`; the goldens themselves |
| 12 | Heat leaking into presentation, or lighting into gameplay (the two kinds sharing one model) | `SpritePhysicsData` apart from `SpriteLightData`; lighting never imports the physics data and the physics never reads lit surfaces | `test_heat_sources_are_identical_with_lighting_on_off_and_unlit`; a source scan that `src/glitchygames/lighting/` never names `Heat` or `SpritePhysicsData` |

---

## 8. Tasks, in order

Each task is one or more commits on `feature/mascot-demo`, ruff then basedpyright and ty then the
targeted tests, 100% coverage of what it touches; tests are written first and seen to fail.

### Task 1: the types, parsing, the version bump and the migration

- **Files:** `src/glitchygames/sprites/material_data.py` (new), `constants.py` (the moved glyph),
  `animated.py` (import), `sprite_toml.py` (version 2, the migration, the keys, the checks),
  `sprite_file_schema.py`, `pixel_utils.py` (no change unless a shared helper is factored out); the
  version assertions of 6.5; `sprite_generator.py`'s prompt; tests
  `tests/sprites/test_sprite_material_data.py` (new: a distinct subject), `test_sprite_toml.py`,
  `test_sprite_file_schema.py`.
- **Tests (behaviors):** each enum converts to its string and back and to its level and back
  (`from_level` picks the nearest, refuses out of range; `Heat.from_level` never returns `ambient`,
  and `Heat.ABSOLUTE_ZERO.level == 0`); every `[physics]` refusal of 2.7 fires, and `[physics]`
  beside `mode = "unlit"` is accepted; a version 1 document upgrades to 2
  unchanged but its header; a version 3 header is refused with "update glitchygames"; every
  refusal of section 2.7 fires with its text and nothing else does (one parametrized test per
  table, plus the good files of section 2 accepted); `heights_from` resolves to the named frame's
  grid object; the light-data modules import no pygame; no test asserts a literal version.
- **Acceptance:** every example file in section 2 parses, and every row of 2.7 is refused with its
  text.

### Task 2: writing, with round-trip conservation

- **Files:** `sprite_toml.py` (sections, `split_sprite_text`), `animated.py` (`to_text`, the
  palette with lighting), `sprite_text.py`, `bitmappy_sprite.py` (through the shared writer),
  `testing/sprite_files.py` (the heights twin, new fixtures); tests in their existing files.
- **Tests:** every light-data field and `[physics.heat]` survive every writer (the conservation
  test, section 9); two glyphs of one color differing only in heat both survive a save;
  grids that match are written once with `heights_from` on the rest, in file order; a split frame
  carries its resolved grid and its glyphs' lighting; two glyphs of one color with different
  lighting both survive a save; written defaults never appear; `_create_toml_config` keeps alpha
  (the bug's regression test, seen failing first).
- **Acceptance:** load-save-load is a fixed point for every section 2 example through every writer.

### Task 3: loading and sharing

- **Files:** `frame.py`, `compiled_sprites.py`, `animated.py` (load, compile, static conversion,
  `set_pixel_data`); `tests/sprites/test_animated_sprite.py`, `test_sprite_frame.py` (or the frame's
  existing test file).
- **Tests:** a loaded frame holds its grid and glyph rows; frames with `heights_from` share one grid
  object; sixteen sprites of one file share one `SpriteLightData` (TestSharedFrames' conservation);
  `set_pixel_data` keeps a grid valid (newly visible pixels by the neighbor rule, newly transparent
  `█`); a static sprite's heights land on its frame.
- **Acceptance:** the shared-frames conservation test passes with the new fields listed.

### Task 4: lighting consumes file heights and glyph lighting, with cache keys

- **Files:** `src/glitchygames/lighting/pipeline.py` (shape source, keys), `materials.py`
  (per-pixel maps from glyphs; glow as a fraction; merge with `set_emissive`), `model.py` (the glow
  blend), `scene.py` (the file's `mode`, `include` as an explicit yes), `animated.py` (the fingerprint
  and the sprite's store key), the docstrings of `materials.py` and `ambient.py`;
  `tests/lighting/` in the existing files; `docs/glitchygames/lighting/` if it exists by then.
- **Tests:** a frame with a grid lights from it (a grid tilted left lights brighter from the left
  than its guessed shape would); editing only a frame's heights changes its lit frame; two frames
  differing only in glyph lighting never share a lit frame; `blazing` gives today's emissive bytes
  and `none`/`matte` today's plain bytes; a `glossy` glyph shows a highlight where n · h is near 1
  and a `matte` neighbor does not; each glow step lies between `none` and `blazing` and never below
  `g * albedo` in the dark; an `unlit` file is not lit under `all-animated` and is lit when
  included; **presentation only**: a stand-in game's recording is identical with the light data
  present and removed (section 9 invariant 4).
- **Acceptance:** the worked example (section 4.6) run on a file carrying the rounded grid gives
  (154, 154, 55) through `light_frame`, and the version 1 file gives (160, 160, 57).

### Task 5: Bitmappy

- **Files:** the frame holders of 6.6, `history/operations.py`, the save paths of 6.2, a heights
  view (a toggle showing and painting levels 0-F) and two commands, "freeze the guessed shape" and
  "clear heights"; `docs/architecture/bitmappy.md`; tests in `src/apps/bitmappy/tests/`.
- **Tests:** each transition of 5d: paint keeps or derives a level, erase writes `█`, resize, paste
  with and without heights, add, duplicate, delete and its undo, undo and redo of each, rename then
  save, reorder then save; after each, the grid matches its pixels and a save-and-load round trip
  keeps it.
- **Acceptance:** a Bitmappy session that edits Byte's frames and saves writes a file that loads
  with the same grids and lighting.

### Task 6: the art generators write heights (the owls, then the forest)

- **Files:** `src/demos/mascot-demo-art/src/mascot_demo_art/owl_sprite.py` and each owl's
  generator (the geometry its shading already uses: each owl picks a shade from a Lambert term of
  its own surface, `.ledger/triage-tools/owl-shading/report.md` section 2, so the surface is there
  to write as heights, scaled to fit 0-F); the `dome` as the guessed shape for any owl without
  geometry (the owner's decision 7); `forest/build.py` and its pieces (trunks as cylinders, stones
  as domes, the firefly's glyphs `blazing`); the demo (`firefly.py`, `game.py`: the glow copy and
  `set_emissive` go); the regeneration and forest tests.
- **Order:** with the owls' unshaded re-export (sub-plan 3's next part, staged as the owl report's
  section 4): the pilots Kelvin, Byte and Ogham first, then the rest in that order; then the forest.
- **Tests:** every generator regenerates its committed file exactly (now with grids and lighting);
  every grid matches its pixels; the firefly's lit pixels are unchanged by moving its glow from
  code to its file; the demo's recording is identical with the light data present and removed.
- **Acceptance:** the demo runs with every owl lit from its own grid, and the forest's tests pass
  unchanged except where the art itself changed, each such change reviewed.

### Task 6b: heat sources on the physics grid (after the physics plan's cell grid)

- **When:** with the physics plan's sub-plan 2 (the cell grid) and its sources operator; Tasks 1-3
  have already parsed, kept and round-tripped `[physics.heat]`, so the data waits in the files.
- **Files:** `material_data.py` (`heat_pixels`, built in Task 1); the physics package's source
  operator (the physics plan's files); the art (Kelvin `absolute-zero`, Nixie's eyes `scorching`,
  Cinder's embers, the Zombies TVs later); the physics plan's tests.
- **Tests:** a heat glyph's pixels become sources exactly where they are drawn, frame by frame (a
  blink frame has none; a mirrored sprite's are mirrored); a `scorching` source heats its cells and
  a `frigid` one cools them, by integer fluxes that conserve; heat sources are identical with
  lighting on, off and with the sprite unlit; a replay of a scene with a blinking hot sprite
  matches its recording.
- **Acceptance:** Kelvin's fog, the physics plan's first example, forms from his file's
  `absolute-zero` with no heat declared in code.

### Task 7: the remaining consumers

- **Files:** the Bitmappy AI paths (`ai_manager.py`, `alpha.py`, `toml_processing.py`) if not done
  in Task 5; the services' version checks; the Zombies build's version; the spritesheet design's
  line.
- **Tests:** each writer's conservation case; the services' version tests against the constant.
- **Acceptance:** `test_every_module_that_writes_sprite_text_is_in_the_conservation_list` passes
  with no exception list.

### Task 8: docs

- **Files:** `docs/glitchygames/sprites/light-data.md` (drop "planned, not built yet"; check every
  example against the built code), `docs/glitchygames/sprites/index.md` (the versions section: 2),
  `ANIMATION_README.md` (the format reference, fixing :128-129), `docs/architecture/bitmappy.md`,
  `LOADER_README.md`, `src/glitchygames/ai/README.md`, `docs/specs/2026-10-29-sprite-quicklook-design.md`
  (a note), `CLAUDE.md`'s sprite-file line (version 2, light data), `plans/future-work.md`.
- **Tests:** `nox -s lint-docs` (the strict build), `nox -s test-markdown`,
  `uv run python -m scripts.docs_claims` clean for the changed pages.
- **Acceptance:** the site page describes the built format with no "planned" marker, and every
  claim checker passes.

### Task 9: QuickLook (last)

- **Files:** `src/quicklook/Sources/SpriteCore/SpriteDocument.swift` and its tests.
- **Tests:** a version 2 file previews as before; a newer version is refused with a message; the
  grid is parsed (for the lit view on the backlog, `plans/future-work.md:145`, which it then
  unblocks).
- **Acceptance:** the Swift tests pass on the Mac; the preview of Byte is unchanged.

---

## 9. Tests and invariants

1. **Round-trip conservation of every new field through every writer.** For each writer (the list
   of 6.2, held complete by a source scan) and each section 2 example: load, write, load again;
   the parsed document is equal (`check_save_keeps_the_parsed_document`), every frame's resolved
   grid is equal, and `[lighting]` is equal. The property: **no writer loses light data**. The
   conservation invariant over the whole class: the scan that fails when a module writes sprite text
   without being in the list.
2. **Old files byte-identical in behavior.** Every shipped version 1 file, loaded at version 1 and
   rewritten at version 2: the same frames, the same unlit images, and, lit under the forest's
   light at every throb level, byte-identical lit frames. The property: **no data means today's
   lighting**.
3. **The cache key covers heights and glyph lighting.** For a frame: changing only its grid, only
   one glyph's glow or only one glyph's shininess changes its lit frame and its key; restoring it
   restores both. The property: **equal keys, equal pixels; different light data, different keys**.
   The invariant over the class: a test that builds each lighting input field by field and checks
   the key changes with each (a new input that is not in the key fails it).
4. **Presentation only.** A scripted session of the Mascot demo (and a stand-in game) recorded
   twice, with the light data present and with it stripped from every file: the recordings compare
   equal (ids, rects, visibility, events), only the drawn pixels differ. The property: **light data
   never reaches state**. Both branches of the presentation are tested: the scene with lights and
   without.
5. **A grid always matches its pixels**, after every load, Bitmappy operation and `set_pixel_data`
   (`check_heights_match_their_pixels`, run over every shipped file and at the end of every Bitmappy
   test of 5d).
6. **Heat is gameplay, and only file data.** The heat sources of every step are identical with
   lighting on, off, excluded or unlit, and with every presentation option at each value; they
   change when, and only when, the file's heat glyphs, the frame, the sprite's world position,
   scale or mirror change. Invariant 4's "presentation only" therefore covers `[lighting]` and
   heights, and explicitly not `[physics]`: removing `[physics.heat]` is a gameplay change and a
   recording made with it is expected to differ.
7. **`[physics]` survives every writer,** as invariant 1 for `[lighting]` (the same parametrized
   test, the same writer list).

---

## 10. Open questions for the owner

Each with a recommendation; the first two change pixels, so they come first.

1. **The height scale.** One level is one pixel, so slopes run from 26.6° (one level over two
   pixels) to 82.4°, and a dome fits up to a sprite about 31 pixels across; the owls (to 50x48) are
   written scaled to fit. Alternatives: two pixels per level (fits 62-pixel figures, coarser tilts),
   or an optional per-file `height_scale` key. **Recommendation:** one level per pixel now, with
   `NormalParameters.strength` as the steepness knob; revisit if the owls look flattened.
2. **The glow formula.** A blend, `g * albedo + (1 - g) * reflected`, so `blazing` is today's
   `set_emissive` exactly and a glow never exceeds its own color; the physical alternative adds,
   `g * albedo + reflected`, brighter under light and clipping toward white. **Recommendation:** the
   blend, for the byte-identical firefly and no clipping; the additive form can be a later light
   model option.
3. **Written defaults and empty tables refused,** or read and normalized. **Recommendation:**
   refused, so every file is a fixed point of load-and-save and the conservation check stays exact.
4. **The file's `unlit` against the game's code.** **Recommendation:** the file is a layer below the
   code: `exclude` and `include` win over it, and `include` becomes an explicit yes under both
   policies (today it matters only under `opt-in`).
5. **One glyph per line in `[lighting.glow]` and `[lighting.shininess]`** (the controller's
   recommendation, section 1, decision 3). **Recommendation:** confirm it.
6. **Editing a shared grid in Bitmappy.** Editing one frame's heights leaves frames that shared the
   grid as they were, with a command to apply a grid to every frame of the same silhouette.
   **Recommendation:** that; a live link between frames would make one paint stroke change frames
   not on screen.
7. **The shininess and glow tables** (4.3): their numbers are first guesses, tuned in the forest.
   **Recommendation:** keep them in `material_data.py` as the one table, judged in the demo with the
   pilot owls before the rest are written.
8. **Rewriting the shipped version 1 files.** **Recommendation:** no; they load through the chain,
   and only regenerated art changes, each reviewed.
9. **The heat table's temperatures** (section 3: 0, 200, 263, 283, the air, 310, 373, 600 K).
   **Recommendation:** start with these, tuned in the physics plan's Kelvin fog; files hold only
   names, so tuning never touches a file.
10. **The naming of the three declarations** (decision 10: "self-glow", "cast light", "gameplay
    light"; "cold" and "warm" as heat words): the controller's recommendation, pending the owner's
    final word. **Recommendation:** adopt them in code and docs as written.
11. **Do hidden sprites keep their heat?** **Recommendation:** yes, while in the physics world: being
    hidden is how a sprite is drawn, not whether it is hot (5e).
12. **Should heat later move to option 2, a material grid,** when a part needs heat varying within one
    glyph? **Recommendation:** not now; a second glyph of the same color with another heat already
    gives that (the palette identity includes heat), at no format cost.
