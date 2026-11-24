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

A frame's `image` and `pixels` copy the shared surface and pixels on their first read
(copy-on-write), so whatever a game or the editor then does with them, drawing into the surface
included, changes only that sprite. Engine code reads frames through `read_only_image` and
`read_only_pixels`, which never copy: a sprite that is only played keeps sharing. Assigning a
frame's `image`, `rect`, `hitbox` or `pixels` changes that sprite's frame only.

!!! warning "Never change `drawn_frame_surface()` in place"

    At scale 1 the surface a sprite draws is the compile's, shared by every sprite of that file.
    A game that changes its image in place (`set_alpha`, `fill`) copies it first, as
    Brave Adventurer Papyrus's fade does.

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

!!! warning "Opaque magenta cannot be kept"

    A sprite file's transparency key is magenta (255, 0, 255). `sprite_text_from_frames` writes
    every fully transparent pixel (alpha 0), whatever its RGB, as the key. An image pixel that is
    opaque magenta is written as the key too, so it loads and draws as transparent: the format
    cannot tell the two apart. That color is lost, not changed to another. Partial alpha and every
    other color are kept exactly, up to the glyph limit (`SpriteColorLimitError`); the key takes
    no glyph of that limit.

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
        - split_sprite_text
        - frame_tables_in_load_order

::: glitchygames.sprites.sprite
    options:
      heading_level: 2
      inherited_members: false
      show_submodules: false

## The Mascot demo

`uv run mascot-demo` (`src/demos/mascot-demo/`) shows animated sprites in play: the 33 candidate
mascots of Lucid Circuit, owls from Nixie and Grimwire to Púca and Ogham, each a TOML sprite of 32 by 32 pixel frames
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
packages](../../architecture/game_packages.md).
