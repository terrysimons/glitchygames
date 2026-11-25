# Mascot Demo

The Mascot Demo shows the 33 candidate mascots of Lucid Circuit (the engine's AI platform), owls
listed in Tab's order in `OWL_FILES` (`src/mascot_demo/game.py`), from Nixie and Grimwire to Púca
and Ogham, each a TOML animated sprite (`8-bit+` profile, the
NES's whole 64-color master palette, partial alpha allowed) with 34 animations: `idle_`, `walk_` and `fly_` in each of the
eight directions (`s`, `se`, `e`, `ne`, `n`, `nw`, `w`, `sw`) and ten emotes. One owl is on screen
at a time, drawn at a whole-number scale that follows the window (6x in the default 1920 by 1080
window, 3x with `--resolution 800x480`; one scale step per 160 pixels of window height), and only that owl is loaded: Tab drops it and loads the next (about a tenth of a second
each), so start-up time and memory stay the same however many owls the demo offers. It is a member of the demos layer (distribution `mascot-demo`, import package
`mascot_demo`, under `src/demos/mascot-demo/`), with its tests beside it. Demos get no browser
build.

The demo declares its own default window, 1920 by 1080 (`Game.DEFAULT_RESOLUTION`; the engine's
other games keep 800 by 480); `--resolution WIDTHxHEIGHT` overrides it.

| Key | Does |
| --- | --- |
| Arrow keys or WASD | move in eight directions (two keys at once make a diagonal); plays `walk_<direction>`, and `idle_<direction>` facing the last direction when you stop |
| Numeric keypad | the same eight directions, one key each, laid out as a compass: 7 `nw`, 8 `n`, 9 `ne`, 4 `w`, 6 `e`, 1 `sw`, 2 `s`, 3 `se` (scancodes, so Num Lock does not matter) |
| Space, while moving | plays `fly_<direction>` instead, and moves faster |
| Space, alone | hovers in place, playing `fly_<direction>` facing the last direction |
| `1`-`9`, `0` | play an emote: happy, laugh, love, surprised, confused, sad, angry, sleepy, thinking, idea |
| Tab | switch to the next owl (in `OWL_FILES` order; after the last, the first again), keeping position, facing and state |
| Shift+Tab | switch to the previous owl |
| Esc (or Q) | quit: the engine's own key, not this demo's |

An emote plays facing the viewer and **plays through once**, then the owl returns to
`idle_<direction>` facing where it was. Why once and not until the next key: an emote is a
reaction, so it ends by itself and leaves the owl in a pose that reads as "standing there" rather
than frozen on its last frame; with no key to remember, a short loop costs nothing. Moving
or Space cancels an emote (and an emote key pressed while a direction key or Space is held does
nothing, so a held key never flickers an emote for one frame). Tab during an emote plays that emote again, from its
start, on the next owl.

Each owl's frames are one size of its own, big enough for everything it draws in every frame
(from Byte's 32 by 32 to Wyrd's 50 by 48 pixels), with its figure, a 32-pixel square, at the
center; both sides are even. So the demo places an owl by its frame's center: every figure lands
in the same place, its feet on one ground line, and nothing jumps when Tab switches owls. The
scale and the name's place follow the figure, the same for every owl. The window's edges stop
the owl where the largest frame of all 33 (and the tallest name) would touch them, read from the
start of each sprite file, so the limits never change with the owl: whichever owl Tab brings is
whole on screen, and nothing moves on Tab. The art code's `OwlFrame` (`mascot-demo-art`) sets
each owl's size.

The sprite files, `src/mascot_demo/sprites/<owl>.toml` (one per owl), are package data
copied unchanged from the mascot art folder; they are read through the package's own path and
checked by the engine's sprite-file checks (`glitchygames.testing.sprite_files`).

`sheets/<owl>-sheet.png` (one per owl) are the owls' character sheets:
every frame of all 34 animations, one row per animation, rendered from the same sprite files.
They are reference art for reviewing the owls, not something the demo loads, and they sit outside
`src/mascot_demo` so the wheel does not ship them.

From the repository root, `uv sync --all-extras --all-groups --all-packages` installs it, `uv run
mascot-demo` (or `uv run python -m mascot_demo`) runs it, and `uv run pytest --no-cov
src/demos/mascot-demo/tests` (`--no-cov`: only the whole run meets the coverage gate) runs its
tests (the engine's `uv run pytest` runs them too).

## Art code

The code that draws the owls, and the tools for drawing them (the build, character sheets,
triage and the demo's owl lists), is a member of its own,
[`mascot-demo-art`](../mascot-demo-art/README.md) (`src/demos/mascot-demo-art/`), so this demo's
wheel ships the sprite files and no art code. `uv run python -m mascot_demo_art.build OWL`
rebuilds an owl's `src/mascot_demo/sprites/<owl>.toml` here, and `--sheet` its
`sheets/<owl>-sheet.png`; its README lists every command.
