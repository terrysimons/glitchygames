# Mascot Demo

The Mascot Demo shows the 33 candidate mascots of Lucid Circuit (the engine's AI platform), owls
listed in Tab's order in `OWL_FILES` (`src/mascot_demo/game.py`), from Nixie and Grimwire to Púca
and Ogham, each a TOML animated sprite of 32 by 32 pixel frames (`8-bit+` profile, the
NES's whole 64-color master palette, partial alpha allowed) with 34 animations: `idle_`, `walk_` and `fly_` in each of the
eight directions (`s`, `se`, `e`, `ne`, `n`, `nw`, `w`, `sw`) and ten emotes. One owl is on screen
at a time, drawn at a whole-number scale that follows the window (6x in the default 800 by 480
window), and only that owl is loaded: Tab drops it and loads the next (about a tenth of a second
each), so start-up time and memory stay the same however many owls the demo offers. It is a member of the demos layer (distribution `mascot-demo`, import package
`mascot_demo`, under `src/demos/mascot-demo/`), with its tests beside it. Demos get no browser
build.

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

`src/mascot_demo_art/` is the code that draws the owls: each owl's drawing modules in
`owls/<owl>/` (its `character.py` declares it), the drawing code they share (`drawing/`: the
canvas, the camera and vector helpers, the wing geometry; each owl passes in its own glyphs as a
`CanvasSettings`), the shared build (`build.py`, `owl_sprite.py`, `roster.py`,
`canvas_bounds.py`), and beside them the tools below (`sheet.py`, `triage.py` with
`clipping.py`, `sheet_drawing.py` and `add_owls_to_demo.py`). It sits beside `mascot_demo` in
the demo's `src/` so the editable install imports it and the type checkers resolve it, but the
wheel does not ship it (`[tool.hatch.build.targets.wheel] packages` names only `mascot_demo`):
it is how the art was made, not part of the demo. The engine's source guards scan it all the
same (`scripts/workspace_packages.py` lists a member's unshipped packages with its shipped ones),
and the demo declares what it imports (pydantic, numpy).

Commands (the editable install imports the package from anywhere in the repository):

| Command | Does |
| --- | --- |
| `uv run python -m mascot_demo_art.build OWL [OWL ...] [--sheet]` | rebuilds each owl's `src/mascot_demo/sprites/<owl>.toml` from its drawing code; `--sheet` also renders `sheets/<owl>-sheet.png`. `--output FILE` (one owl) writes elsewhere; `--only MODULE --output FILE` builds idle plus one module, to try it out |
| `uv run python -m mascot_demo_art.sheet OWL [OWL ...] --output OUT.png` | one owl's character sheet, or several stacked in one PNG, from the shipped sprite files; `--sprite FILE` adds any sprite file (a fresh `--output` build, to see an edit before it lands), `--animation NAME` keeps one animation (or, for a prefix such as `emote_`, a family) |
| `uv run python -m mascot_demo_art.triage zoom OWL [NAME[:FRAMES] ...] --output OUT.png` | chosen frames drawn large over the demo's background (`--background light`, `gray` or `checker`, `--scale`, `--flat`), with each frame's color count |
| `uv run python -m mascot_demo_art.triage check OWL` | solid pixels on the canvas sides (`--sides`, `--soft GLYPHS`), repeated frames, missing animations, glyphs outside the brief's 64, colors close to the magenta key, and with `--frame-count NAME=LEAST[-MOST]` (repeatable: `idle=4-6`) animations whose frame count is outside the range; exits 65 on any |
| `uv run python -m mascot_demo_art.triage clip OWL [--margin N]` | the frames whose visible pixels touch each side, and every paint the drawing code drops off the canvas, by drawing function and how far past each side; `--margin N` grows the canvas while measuring and reports what the frames hold, the size the frame would need. Every owl keeps its frame in `canvas_bounds.GlyphGrid`, and its fills and scans loop over the grid's bounds rather than the frame's size, so with a margin a shape that overflows the frame is drawn and measured (a fill looping over the frame's size, or a coordinate clamped to the frame, would hide it; the owls have none but two drawn to the frame by design, Kelvin's breath fog, which fades out at the frame's edge, and Tempest's clear outer ring, and a test keeps fills honest); an owl that bypassed the grid would be refused by name |
| `uv run python -m mascot_demo_art.triage pose OWL [DIRECTION ...] --output OUT.png` | one pose drawn by the owl's own code facing each direction named (all eight when none is), in one row, as `zoom` draws; `--set FIELD=VALUE` (repeatable, the value read as JSON when it parses) changes one of the pose model's fields. Needs a `pose_preview` in the owl's `CHARACTER` (Cantrip, Farad, Retort, Tempest) |
| `uv run python -m mascot_demo_art.add_owls_to_demo` | lists every owl the demo holds a sprite file for in the demo's four owl lists (`OWL_FILES` in `game.py` and the three tests that name them); run `ruff format` on the demo afterwards |

The triage subcommands read the shipped sprite file, or with `--sprite FILE` another one. The
per-owl helpers the owls were first drawn with (`zoom.py`, `preview.py`, `edgecheck.py`,
`checks.py` and others) are replaced by these, and Ogham's `check_strokes.py` by a test that its
chest and back spell its four letters in every frame; the originals are in commit 051a80f16.

`tests/test_mascot_demo_art.py` rebuilds every owl in a child process and requires its file
to equal the shipped one byte for byte, so a change to the drawing code or the shared build that
changes a single pixel fails, and tests the build's per-owl options and `add_owls_to_demo`
(against a temporary copy of the four files);
`tests/test_mascot_demo_art_sheet_and_triage.py` covers the sheet and triage tools.
