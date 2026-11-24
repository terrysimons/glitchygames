# Mascot Demo Art

The code that draws the [Mascot Demo](../mascot-demo/README.md)'s 33 owls, and the tools for
drawing them: a member of the demos layer of its own (distribution `mascot-demo-art`, import
package `mascot_demo_art`, under `src/demos/mascot-demo-art/`), with its tests beside it. It is
how the art was made, not part of the demo: the demo's wheel ships the owls' sprite files and no
art code, and this member's wheel ships the art code. Being a member, it is installed like every
other (`uv sync`, and nox's wheels) and held to the repository's 100% coverage gate.

## Layout

```
src/mascot_demo_art/
  owls/<owl>/          one package per owl: its drawing modules (owl.py or parts.py, and idle,
                       locomotion, emotes_a, emotes_b) and character.py, which declares it
  drawing/             the drawing code the owls share: the canvas (each owl passes in its own
                       glyphs as a CanvasSettings), the camera and vector helpers, the wing geometry
  owl_sprite.py        the one build every owl shares: its animations into its sprite file
  build.py             the build's command line
  roster.py            the owls in the demo's Tab order, and the names it shows
  canvas_bounds.py     the bounds every owl's canvas keeps, and the recorder triage clip turns on
  demo_files.py        where the demo's sprite files and sheets are (below)
  sheet.py             character sheets
  triage.py            zoom, check, clip and pose (with clipping.py and sheet_drawing.py)
  add_owls_to_demo.py  the demo's four owl lists
tests/                 its tests
```

## Finding the demo's files

The tools read and write the demo's files in the repository checkout they run in: the sprite files
(`src/demos/mascot-demo/src/mascot_demo/sprites/<owl>.toml`), the character sheets
(`src/demos/mascot-demo/sheets/<owl>-sheet.png`) and, for `add_owls_to_demo`, the demo's code and
tests. The checkout is the directory holding `src/demos/mascot-demo`, found from the current
working directory upward (`demo_files.demo_directory()`), so they run from anywhere inside the
repository, and refuse (exit 66) outside it.

Not through `importlib.resources` of `mascot_demo`: the installed demo is the checkout only in an
editable install. In a wheel install (nox's) it is in site-packages, which holds no sheets or
tests and must never be written. Not relative to this package's own file either, for the same
reason. So the member does not depend on `mascot-demo`: it never imports the installed demo.

## Commands

The member has no console scripts: in this workspace a member's console script is a game, which
the engine's tools power on, verify and measure (`[tool.glitchygames] games`,
`EXPECTED_ALL_CONSOLE_SCRIPTS`), so each tool is a module run with `python -m`, from the
repository root (or anywhere inside it):

| Command | Does |
| --- | --- |
| `uv run python -m mascot_demo_art.build OWL [OWL ...] [--sheet]` | rebuilds each owl's sprite file from its drawing code; `--sheet` also renders its sheet. `--output FILE` (one owl) writes elsewhere; `--only MODULE --output FILE` builds idle plus one module, to try it out |
| `uv run python -m mascot_demo_art.sheet OWL [OWL ...] --output OUT.png` | one owl's character sheet, or several stacked in one PNG, from the shipped sprite files; `--sprite FILE` adds any sprite file (a fresh `--output` build, to see an edit before it lands), `--animation NAME` keeps one animation (or, for a prefix such as `emote_`, a family) |
| `uv run python -m mascot_demo_art.triage zoom OWL [NAME[:FRAMES] ...] --output OUT.png` | chosen frames drawn large over the demo's background (`--background light`, `gray` or `checker`, `--scale`, `--flat`), with each frame's color count |
| `uv run python -m mascot_demo_art.triage check OWL` | solid pixels on the canvas sides (`--sides`, `--soft GLYPHS`), repeated frames, missing animations, glyphs outside the brief's 64, colors close to the magenta key, and with `--frame-count NAME=LEAST[-MOST]` (repeatable: `idle=4-6`) animations whose frame count is outside the range; exits 65 on any |
| `uv run python -m mascot_demo_art.triage clip OWL [--margin N]` | the frames whose visible pixels touch each side, and every paint the drawing code drops off the canvas, by drawing function and how far past each side; `--margin N` grows the canvas while measuring and reports what the frames hold, the size the frame would need. Every owl keeps its frame in `canvas_bounds.GlyphGrid`, and its fills and scans loop over the grid's bounds rather than the frame's size, so with a margin a shape that overflows the frame is drawn and measured (a fill looping over the frame's size would hide it; the owls have none but two drawn to the frame by design, Kelvin's breath fog, which fades out at the frame's edge, and Tempest's clear outer ring, and a test keeps fills honest). A coordinate clamped to the grid's bounds is not measured: eight owls clamp some (Ohm, Qubit, Kelvin, Cinder, Puca, Strix, Farad and Wyrd), so with a margin those shapes move with the bounds instead of overflowing; an owl that bypassed the grid would be refused by name |
| `uv run python -m mascot_demo_art.triage pose OWL [DIRECTION ...] --output OUT.png` | one pose drawn by the owl's own code facing each direction named (all eight when none is), in one row, as `zoom` draws; `--set FIELD=VALUE` (repeatable, the value read as JSON when it parses) changes one of the pose model's fields. Needs a `pose_preview` in the owl's `CHARACTER` (Cantrip, Farad, Retort, Tempest) |
| `uv run python -m mascot_demo_art.add_owls_to_demo` | lists every owl the demo holds a sprite file for in the demo's four owl lists (`OWL_FILES` in `game.py` and the three tests that name them); run `ruff format` on the demo afterwards |

The triage subcommands read the shipped sprite file, or with `--sprite FILE` another one. The
per-owl helpers the owls were first drawn with (`zoom.py`, `preview.py`, `edgecheck.py`,
`checks.py` and others) are replaced by these, and Ogham's `check_strokes.py` by a test that its
chest and back spell its four letters in every frame; the originals are in commit 051a80f16.

## Tests

`uv run pytest --no-cov src/demos/mascot-demo-art/tests` runs them (`--no-cov`: only the whole
run meets the coverage gate; the engine's `uv run pytest` runs them too). They call the code in
the test's own process, so coverage sees it:

- `test_mascot_demo_art.py` rebuilds every owl (about 15 seconds for the 33) and requires its file
  to equal the shipped one byte for byte, so a change to the drawing code or the shared build that
  changes a single pixel fails; it also tests the build's rules and options, `demo_files` and
  `add_owls_to_demo` (against a temporary copy of the four files).
- `test_mascot_demo_art_sheet_and_triage.py` covers the sheet and triage tools and the clipping
  measurement, every owl measured and every pose preview drawn.
- `test_mascot_demo_art_entry_points.py` runs each tool once as `python -m`, in a child process,
  for its argument parsing and exit codes.
- `test_mascot_demo_art_<owl>.py` (one per owl) draws what the shipped frames never use: pose
  fields and styles a `triage pose --set` or a future emote can ask for (Cantrip's cross eyes,
  Retort's spiral, Joule's eye styles, and every shadow's off switch, among others), each checked to change the
  drawing. A pose's style fields are `Literal`s, so an unknown style is refused (`triage pose`
  exits 65) rather than drawn as something else.
