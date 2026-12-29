::: glitchygames.sprites
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false
      members: false

::: glitchygames.sprites.animated
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.animated_interface
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.bitmappy_sprite
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.constants
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.factory
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.frame
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.pixel_utils
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

::: glitchygames.sprites.root_sprite
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

## A fixed image: `IMAGE_IS_FIXED`

A sprite whose image is drawn once and never changed afterwards says so on its class:
`IMAGE_IS_FIXED = True` (a `RootSprite` attribute, `False` by default). The engine then works out
what depends only on the image once: today the visible-pixel bounds a default hitbox uses, which
are otherwise measured on every collision rect (`collision.bounds.sprite_opaque_bounds`, about
1 us for 20x20 and 8 us for 64x64 each time). Brave Adventurer's collectibles are the pattern: the
picture is drawn when the sprite is made and only its position moves.

- **Replacing the image is always allowed.** Assigning a new surface to `image` (a frame change
  of an `AnimatedSprite` included, which does not go through `RootSprite`'s setter) is noticed: a
  kept answer is used only while `image` is the surface it was measured from, so the new surface
  is measured once.
- **Drawing into the surface is a breach**, and the declaration is checked, not trusted. With
  `GLITCHYGAMES_CHECK_FIXED_IMAGES=1` the first use hashes the pixels and each later use compares
  them: a draw raises `FixedImageChangedError` naming the sprite's class. The test harness
  (`tests/harness.py`) sets it, so a wrong declaration fails the suite. It is read at each use,
  never at import, and a player's run leaves it unset: nothing is hashed, and a breach is then
  simply not seen (the kept bounds are stale), which is why a declaration needs a test.
- **Declare it only for an image that really never changes.** A sprite that redraws its pose into
  one surface (Brave's player, Clockwork's Tinker) must not: its hitbox is measured on every call
  by design. Each declaring sprite has a test that draws frames and asserts the image's hash never
  changes.

## Shared frames

A sprite file's text compiles once per process and sprite class: every sprite of one class loaded
from the same text gets frames of its own that share the compile's surfaces and pixels, as
compiled sounds are shared (`compiled_sprites`, `ENGINE_SPRITE_CACHE`). The compile is the loader
run on the first such sprite, so a subclass that changes how a file loads loads as it always did.
Sixteen sprites of one file hold one copy of its frames, and the second load parses nothing, not
even for `SpriteFactory.load_sprite`'s content check, which the compile keeps. Each sprite keeps
its own playback and its own copies of everything else the load set, and an Arcade tile reuses
what another game compiled. The compile's load logs the file's warnings (a skipped transition,
say) once; the sprites loaded from it log none.

A game that must not stall a frame on a big file compiles it a few pieces at a time with
`AnimatedSprite.compile_file_in_slices(filename=...)`, a generator that yields each piece's cost
(`ONE_PIECE` for a frame built or drawn, `PIECES_IN_A_PARSE` for the text's parse, which cannot be
cut) and keeps the compile, under the key a load uses, when its last piece is done; the class's
own load then finds it. The loader is written once as slices and a plain load runs them all, so
the two compiles are the same (`tests/sprites/test_animated_sprite.py`, `TestCompileFileInSlices`,
for every shipped sprite). Costs are counts, never times, so a replay slices as the live game did.

A frame loads in two steps inside one piece: *text to plan* (`AnimatedSprite._frame_plan`: the
normalized rows, each pixel's color and the tuple shape the frame keeps, as a `FramePlan` in
`sprites/frame_plan.py`; `pixel_utils.frame_pixels_from_rows` reads the palette once per distinct
glyph and shares one tuple per color, whatever the pixel count) and *plan to frame* (`frame_from_plan`: the frame's image and its
`SpriteFrame`). The image is written in one array write (`pixel_utils.create_indexed_surface`,
`create_alpha_surface`): the palette is read once per distinct glyph, never once per pixel, and the
result is byte for byte what the per-pixel loops built; the plan's pixels are tuple for tuple what
`extract_pixel_colors` and `convert_pixels_to_*` gave (both checked on every repository sprite frame,
`tests/test_workspace_sprite_files.py`). `scripts/benchmark_sprite_cache.py` times a cold load
stage by stage. A static sprite's image (`BitmappySprite.inflate`) and Bitmappy's canvas surfaces
(`pixel_utils.create_surface_from_colors`, from a list of pixel colors: the editor's frame image
and film-strip surface) are written the same way, and so is the alpha slider's border. The editor's two glyph decoders
(`extract_pixel_colors`, the save's check that a frame still matches its loaded rows, and Bitmappy's
`_glyph_colors`) read the palette once per distinct glyph too (`pixel_utils.colors_of_codes`). So does
the by-color save writer (`AnimatedSprite._convert_pixels_to_toml_chars`: each distinct pixel's glyph
once), and a surface's pixels are read whole (`pixel_utils.surface_rgba_pixels`, behind
`SpriteFrame.get_pixel_data` and `sprite_text.surface_rgba_pixels`). Bitmappy's pan
(`panning.shift_pixels`, a slice per row), ASCII view and pixel-string writer (`pixel_ops`,
`toml_processing`) work each distinct pixel once.

A frame's `image` and `pixels` copy the shared surface and pixels on their first read
(copy-on-write), so whatever a game or the editor then does with them, drawing into the surface
included, changes only that sprite. Engine code reads frames through `read_only_image` and
`read_only_pixels`, which never copy: a sprite that is only played keeps sharing. Assigning a
frame's `image`, `rect`, `hitbox` or `pixels` changes that sprite's frame only.

!!! warning "Never change `unlit_frame_surface()` in place"

    At scale 1 the surface a sprite draws is the compile's, shared by every sprite of that file.
    A game that composes its own image from it changes a copy (`fill`), never the surface; to
    mirror, tint or fade a sprite, set its look instead (below).

## The look: `mirrored`, `tint` and `alpha`

An `AnimatedSprite`'s look is applied by the engine every time it builds `image`: after the frame
is drawn, and after lighting when its scene has lights, so a frame change or a moving light keeps
it.

- `mirrored` (a bool, default False) draws the sprite mirrored left to right, facing left, say.
  The hitbox, `draw_offset` and the lighting follow it: a mirrored sprite is lit with its normals
  mirrored, so light falls on the side of the drawn image it comes from. It replaces
  `hitbox_flip_x`, from when games flipped `image` themselves; that name now raises an
  `AttributeError` naming `mirrored`.
- `tint` (None, the default, or a `glitchygames.sprites.tint.Tint`) moves every visible pixel
  toward one color: `Tint(color=(255, 255, 255))` is a hit flash (the sprite's shape in solid
  white), `Tint(color=(255, 0, 0), strength=0.3)` a damage blush. It changes colors only, never
  alpha, so the hitbox stays the frame's. Applied after the mirror, before the fade.
- `alpha` (None, the default, or an int from 0 to 255) fades the whole sprite: image is a copy of
  the frame with that surface alpha, the shared frame never changed. It is an int, checked when
  set: a subclass that kept its own float `self.alpha` (a tweened fade, say) now raises a
  `ValueError` and must rename it (Brave Adventurer's became `fade_alpha`, handed to `alpha`).
- A mirrored frame is made once: unlit at scale 1, every sprite drawing the frame shares the
  compile's mirror (four kids facing right flip each frame once between them); a lit or scaled
  frame's mirror is the sprite's own. A tinted frame is made once per frame and mirror and
  kept for the last tint drawn (a flash switched off and on reuses it); a faded frame is a new
  copy each time it is built.

Setting any of them to a new value rebuilds `image` once and marks the sprite dirty (a sprite
pinned at `dirty = 2` stays pinned, as it does through a frame change);
`set_look(mirrored=..., tint=..., alpha=...)` sets all three with one rebuild. None changes
`rect` or `visible`, so recordings (sprite ids, rects and visibility) are unchanged. With no look,
`image` is `unlit_frame_surface()` itself. A game sets these instead of flipping, tinting or
fading `image` (Zombies Ain't My Neighbors' white hit flash is a `tint`, its fades `alpha`).

## Lit and unlit: which surface, when

A scene with lights lights its sprites in one step of each frame, after all logic and movement
and just before the repaint (`Scene.light_sprites()`, run by the engine;
`glitchygames.lighting.scene`). So:

| Method | Lit? | What it is |
|---|---|---|
| `unlit_frame_surface()` | never | the current frame as drawn (at scale), before its look |
| `unlit_frame_with_look()` | never | that frame with the look: `image` during frame logic (a lit sprite's leaves out the tint, alpha the same) |
| `lit_frame_surface()` | when lit | the lit frame before its look (unlit when not lit) |
| `lit_frame_with_look()` | when lit | the lit frame with the look: `image` after the lighting step |

During frame logic (`dt_tick`, event handlers, `update()`) a sprite's `image` is unlit; after the
step a lit sprite's `image` is lit. Lighting changes colors, never alpha, so hitboxes, collision
and the pose rule never need the lit image. Colors a game reads during frame logic are unlit: an
effect built from a sprite's colors belongs in its look (a `tint`), which the step applies to the
lit colors. A lit sprite's `image` is the engine's: one a game composes itself is replaced at the
next step, so such a sprite is excluded from lighting (`scene.lighting.exclude(sprite=...)`). A
sprite in a scene without lights draws exactly as before lighting existed. Never change any of
these surfaces in place.

::: glitchygames.sprites.tint
    options:
      heading_level: 2
      show_submodules: false

::: glitchygames.sprites.compiled_sprites
    options:
      heading_level: 2
      show_submodules: false

## Sprites as text

A sprite file is TOML text, and these modules read and write that text in memory, with no
temporary file. `SpriteFactory.load_sprite_from_text` (in `factory`) loads text as
`SpriteFactory.load_sprite` loads a file, refusing text that is neither a static nor an animated
sprite; `AnimatedSprite.to_text` (in `animated`) is the method form of `sprite_to_text`, and the
text `AnimatedSprite.save` writes to its file.

!!! note "`sprite_toml` is pygame-free on purpose"

    `sprite_toml` imports only the standard library, so a tool that cannot import pygame (a
    server, a command-line converter) can parse and write sprite files. It deals in data;
    `sprite_text` turns that data into the `AnimatedSprite` the engine draws.

### The format header and versions

A sprite file may start with a `[glitchygames]` header, as a sound file does:

```toml
[glitchygames]
kind = "sprite"
version = 2
```

A file with no header is **version 0**, every sprite file that existed before versioning; it
loads exactly as it always did, and no reader requires a header. **Version 1** is version 0 plus
the header. **Version 2**, the current one, changes transparency: only alpha 0 hides, the key is
declared as `[colors."█"]` at exactly red 255, green 0, blue 255, alpha 0, and opaque magenta under
any other glyph is an ordinary visible color; `[sprite]` carries `color_budget` and
`color_palette` (version 1's `profile` and `color_space`, renamed). Every writer (`AnimatedSprite.save` and `to_text`, `sprite_text_from_frames`,
Bitmappy's save and PNG import, the AI tools' text) writes the current version, header first, and
`split_sprite_text` carries it into each frame. The version rises only when a file uses something
an older reader cannot read.

Loading converts an older document up through a chain of small pure converters, each from version
N to N+1 (`sprite_toml.SPRITE_FORMAT_MIGRATIONS`, applied by `upgrade_sprite_document`), so the
loaded document is always at `CURRENT_SPRITE_FORMAT_VERSION`. A header the engine cannot read is
refused, naming the file: a version newer than the engine reads ("update glitchygames"), a `kind`
that is not `"sprite"`, a `version` that is not an integer, or a `version` below 1.
`glitchygames.file_header` reads the header for every format that has one.

A version 1 file's opaque magenta, on any glyph, was its transparency key, so the version 1 to 2
converter (`version_one_to_two`) moves every such glyph onto `█` at alpha 0.

A version 2 file whose key is missing or wrong is repaired on load and the repair reported, as
ragged pixel rows are (`sprite_toml.transparency_key_repairs`): a missing `[colors."█"]` is
declared; `█` written as magenta at any alpha (the version 1 habit) or as any color at alpha 0
becomes the key; `█` written as another visible color moves to an unused glyph, every pixel
following it. Games and the AI tools accept the repair and log it; the repository's checks refuse
a shipped file that needs it; every write declares the key, so a saved file needs none.

Two more repairs, the ones an AI reply needs most, are made the same way by the one reader
(`sprite_toml.parse_sprite_toml_with_repairs`), reported and logged:

- **A key given twice in one table** (`name = "a"` then `name = "b"` under `[sprite]`): the last
  is kept (`duplicate_key_repairs`). Each `[[animation.frame]]` is its own table, so the same key
  in two frames is no duplicate.
- **A color written in one field** (`red = "255, 0, 255"` or `red = [255, 0, 255]`): split into
  `red`, `green` and `blue` (and `alpha`, for four numbers), before the file is upgraded, so a
  version 1 magenta written that way is still the key (`color_form_repairs`). A channel holding
  one number as a string or a one-item list is read as that number. Anything else, two numbers in
  `red` for instance, is left for the schema to refuse by name.

Text that is not TOML for any other reason is refused, quoting the parser's error; the AI tools
send that error back to the model in their retry.

Light data joins version 2 before anything is released: an optional `depth` grid under a frame's
pixels, glow and shininess per glyph, and an unlit mode, so a sprite can say its own shape and
materials instead of having them guessed, plus heat per glyph for the game's physics. See
[Light data in sprite files](light-data.md).

### Glyphs: one character per color

A sprite file writes each pixel as one character, a glyph, and its `[colors]` table says what each
glyph means. `SPRITE_GLYPHS` (`glitchygames.sprites`) is the ordered list writers take glyphs from,
39,655 of them, so a sprite can hold up to that many colors (a full High Color sprite fits):

| Tier | Glyphs | What |
| --- | --- | --- |
| Core | 64 | `CORE_SPRITE_GLYPHS`, `.aAbB...9@`: every file written before the list grew uses only these |
| 1 | 27 | the rest of safe ASCII punctuation (91 ASCII glyphs in all) |
| 2 | 340 | accented Latin, grouped by base letter (`à á â ä`) |
| 3 | 265 | Greek and Cyrillic, less lookalikes of anything earlier |
| 4 | 303 | other single-cell letters and symbols that read apart |
| 5 | 38,656 | double-width CJK ideographs and Hangul syllables: one character is still one pixel |

- **Never `"`, `\` or `'`**, whitespace, control characters or combining marks, and nothing that
  Unicode normalization (NFKC) would change; each tier leaves out lookalikes of earlier glyphs.
- **Frozen and append-only:** the core is a literal; each later tier is generated from frozen
  code-point ranges (`glyph_ranges.py`, written by `scripts/build_sprite_glyphs.py`) with no
  Unicode database at run time, so the list is the same on every Python, the browser's included.
  It is built on first use and cached, never at import. Glyphs are only ever added at the end, so
  no saved file changes meaning.
- **How a writer assigns glyphs:** a color the sprite was loaded with keeps its glyph through a
  re-save; a new color takes the first unused glyph, the most-used colors first.
- `glyphs_for_color_count` returns the glyphs for a number of colors and raises
  `SpriteGlyphLimitError` past the list or a given profile's budget.

!!! note "Only alpha 0 is transparent"

    A sprite file's transparency key is `█`, magenta at alpha 0 (255, 0, 255, 0), declared in
    every file (format version 2). `sprite_text_from_frames` writes every fully transparent pixel
    (alpha 0), whatever its RGB, as the key. An opaque magenta pixel is an ordinary color and is
    kept, written with `alpha = 255` so nobody takes it for the key. Partial alpha and every other
    color are kept exactly, up to the glyph limit (`SpriteColorLimitError`); the key takes no
    glyph of that limit.

::: glitchygames.sprites.sprite_text
    options:
      heading_level: 3
      inherited_members: false
      show_submodules: false
      members:
        - sprite_from_text
        - sprite_to_text
        - sprite_text_from_frames
        - surface_rgba_pixels
        - SpriteColorLimitError

::: glitchygames.sprites.sprite_toml
    options:
      heading_level: 3
      inherited_members: false
      show_submodules: false
      members:
        - parse_sprite_toml
        - write_sprite_toml
        - text_to_save_over
        - split_sprite_text
        - frame_tables_in_load_order

::: glitchygames.sprites.sprite
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

## The Mascot demo

`uv run mascot-demo` (`src/demos/mascot-demo/`) shows animated sprites in play: the 33 candidate
mascots of Lucid Circuit, owls from Nixie and Grimwire to Púca and Ogham, each a TOML sprite whose
frames hold its whole drawing (one size per owl, the figure centered, from 32x32 to 50x48 pixels)
with 34 animations (`idle_`, `walk_` and `fly_` in each of the eight directions `s`, `se`, `e`,
`ne`, `n`, `nw`, `w`, `sw`, and ten emotes). The sprite files are package data, loaded with
`SpriteFactory.load_sprite` and drawn at a whole `scale`; the scene picks the animation by name
with `AnimatedSprite.play`.

| Key | Does |
| --- | --- |
| Arrow keys, WASD or the numeric keypad | move in eight directions (two keys make a diagonal; keypad 7, 9, 1 and 3 are the diagonals on one key); walks, and stops facing its last direction |
| Space | fly instead of walk (faster); held alone, hover in place |
| `1`-`9`, `0` | play an emote once, facing the viewer: happy, laugh, love, surprised, confused, sad, angry, sleepy, thinking, idea |
| Tab, Shift+Tab | switch to the next or previous owl, keeping position, facing and state |
| Esc | quit (the engine's own key) |

An emote plays through once and then the owl returns to `idle_<direction>`: an emote is a
reaction, so it should end by itself rather than hold the owl on its last frame, and any
movement key or Space cancels it. Movement runs in `dt_tick` by the frame's `dt`, and the held keys come
from `current_input()`, so a replay of a run moves the owl the same way. Its package
(`mascot_demo`) is a member of the demos layer: see [Games as their own
packages](../../architecture/game_packages.md). The code that draws the owls, and the tools for
drawing them, is a member of its own, `mascot-demo-art` (`src/demos/mascot-demo-art/`, its README
lists the commands).
