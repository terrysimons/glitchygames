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
                       locomotion, emotes_a, emotes_b) and character.py, which declares it;
                       its FRAME (an OwlFrame) is its frame's size, read by its canvases and its
                       character alike
  drawing/             the drawing code the owls share: the canvas (each owl passes in its own
                       glyphs as a CanvasSettings), the camera and vector helpers, the wing geometry
  forest/              the forest the owls walk in (plans/2026-11-24-engine-lighting-3-owl-forest.md):
                       pieces.py (each piece, FOREST_PIECES, the canvas a piece is drawn on),
                       backdrop.py (the night clearing in three-quarter view, shading painted
                       in), flat.py (the one way a lit piece is drawn flat: its two glyphs,
                       its rim outline, the shared ellipse and ragged oval), ground.py (moss,
                       roots and stones seen from above, drawn flat for the light), trees.py (the far and near trunks, the stump, the fern and
                       the leaf cluster in three-quarter view, drawn flat), firefly.py (its
                       glowing body, FIREFLY_GLOW_COLORS, and its two-frame wing flicker),
                       outline.py (a lit piece's outline: the darker NES color nearest its
                       base by CIELAB distance, at least 5 and at most 26 away), noise.py (deterministic hash and value noise)
                       and build.py (their files)
  owl_sprite.py        the one build every owl shares: its animations into its sprite file, and
                       OwlFrame, each owl's frame; its writer (checked_sprite_text) writes the
                       forest's files too
  build.py             the build's command line
  roster.py            the owls in the demo's Tab order, and the names it shows
  canvas_bounds.py     the bounds every owl's canvas keeps, and the recorder triage clip turns on
  demo_files.py        where the demo's sprite files and sheets are (below)
  sheet.py             character sheets
  triage.py            zoom, check, clip and pose (with clipping.py and sheet_drawing.py)
  add_owls_to_demo.py  the demo's four owl lists
tests/                 its tests
```

## Frames

The drawing code draws each owl's figure in its own coordinates, in the square from 0 to 31 on
both axes (`owl_sprite.FIGURE_SIZE`), as every owl was first drawn. Each owl's frame (its `FRAME`,
an `owl_sprite.OwlFrame`) holds that square at its center and is big enough for everything the
owl draws in every frame of every animation, with a clear pixel all round (the owner,
2026-11-23): from Byte's 32x32 to Wyrd's 50x48. Both sides are even, so the figure's center is a
whole pixel at any scale and the demo can place every owl by its frame's center. One source per
owl: its canvases (`CanvasSettings.frame`, or `GlyphGrid(frame=FRAME)` for an owl with a canvas
of its own) and its `OwlCharacter` read the same `FRAME`, and the build refuses a frame of another
size. A test pins every owl's size (`test_mascot_demo_art.py`), and another checks the invariant
over all 33: nothing dropped, no frame touching a side, and a canvas grown past the frame drawing
the same pixels inside it (`test_mascot_demo_art_sheet_and_triage.py`).

To resize an owl after changing its art: `triage clip OWL --margin 16` reports the extent its
frames hold; set its `FRAME` to that extent padded evenly around the figure (one clear pixel past
the farther side, on each axis), rebuild it and its sheet, and update the size in the test.

Eight owls (Ohm, Qubit, Kelvin, Cinder, Puca, Strix, Farad and Wyrd) used to clamp parts of their
art (wing tips, stamps, crests, tufts, threads) to the canvas's bounds, so a bigger canvas changed
their art. The owner chose the grown look (2026-11-24): each clamp now reads the fixed bounds
`canvas_bounds.GROWN_LOOK_LOW` and `GROWN_LOOK_HIGH` (-16 and 48: a canvas grown 16 pixels past
the figure), so their art no longer depends on the canvas's size.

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
| `uv run python -m mascot_demo_art.forest.build` | rebuilds every forest piece's sprite file (the demo's `src/mascot_demo/sprites/forest/<piece>.toml`) from its drawing code; `--output-directory DIR` writes them elsewhere |
| `uv run python -m mascot_demo_art.sheet OWL [OWL ...] --output OUT.png` | one owl's character sheet, or several stacked in one PNG, from the shipped sprite files; `--sprite FILE` adds any sprite file (a fresh `--output` build, to see an edit before it lands), `--animation NAME` keeps one animation (or, for a prefix such as `emote_`, a family) |
| `uv run python -m mascot_demo_art.triage zoom OWL [NAME[:FRAMES] ...] --output OUT.png` | chosen frames drawn large over the demo's background (`--background light`, `gray` or `checker`, `--scale`, `--flat`), with each frame's color count |
| `uv run python -m mascot_demo_art.triage check OWL` | solid pixels on the canvas sides (`--sides`, `--soft GLYPHS`), repeated frames, missing animations, glyphs outside the brief's 64, colors close to the magenta key, and with `--frame-count NAME=LEAST[-MOST]` (repeatable: `idle=4-6`) animations whose frame count is outside the range; exits 65 on any |
| `uv run python -m mascot_demo_art.triage clip OWL [--margin N]` | the frames whose visible pixels touch each side, and every paint the drawing code drops off the canvas, by drawing function and how far past each side; `--margin N` grows the canvas while measuring and reports what the frames hold, the size the frame would need. Every owl keeps its frame in `canvas_bounds.GlyphGrid`, and its fills and scans loop over the grid's bounds rather than the frame's size, so with a margin a shape that overflows the frame is drawn and measured (a fill looping over the frame's size would hide it; the owls have none but two drawn to the frame by design, Kelvin's breath fog, which fades out at the figure square's edge, and Tempest's clear outer ring around the figure square, and a test keeps fills honest). Coordinates are the drawing code's (the figure 0..31), and the report names the owl's frame beside the extent. A coordinate clamped to the grid's bounds would not be measured: no owl clamps to them (the eight that did clamp to the fixed grown-look bounds since 2026-11-24, see Frames); an owl that bypassed the grid would be refused by name |
| `uv run python -m mascot_demo_art.triage pose OWL [DIRECTION ...] --output OUT.png` | one pose drawn by the owl's own code facing each direction named (all eight when none is), in one row, as `zoom` draws; `--set FIELD=VALUE` (repeatable, the value read as JSON when it parses) changes one of the pose model's fields. Needs a `pose_preview` in the owl's `CHARACTER` (Cantrip, Farad, Retort, Tempest) |
| `uv run python -m mascot_demo_art.add_owls_to_demo` | lists every owl the demo holds a sprite file for in the demo's four owl lists (`OWL_FILES` in `game.py` and the three tests that name them); run `ruff format` on the demo afterwards |

The triage subcommands read the shipped sprite file, or with `--sprite FILE` another one. The
per-owl helpers the owls were first drawn with (`zoom.py`, `preview.py`, `edgecheck.py`,
`checks.py` and others) are replaced by these, and Ogham's `check_strokes.py` by a test that its
chest and back spell its four letters in every frame. The originals are in the pull request that
brought this member in (the commit "Mascot demo: the owl generator scripts, exactly as written";
squash merges keep a pull request's own commits under its `refs/pull/<number>/head`).

## Tests

`uv run pytest --no-cov src/demos/mascot-demo-art/tests` runs them (`--no-cov`: only the whole
run meets the coverage gate; the engine's `uv run pytest` runs them too). They call the code in
the test's own process, so coverage sees it:

- `test_mascot_demo_art.py` rebuilds every owl (about 15 seconds for the 33) and requires its file
  to equal the shipped one byte for byte, so a change to the drawing code or the shared build that
  changes a single pixel fails; it also tests the build's rules and options, `demo_files` and
  `add_owls_to_demo` (against a temporary copy of the four files).
- `test_mascot_demo_art_forest.py` rebuilds every forest piece and requires its file to equal the
  shipped one, and keeps the pieces' rules: the backdrop fills the 320x180 forest, opaque, a
  clearing seen from above at an angle (a high tree line, the floor at least 70% of it); each
  piece a mode lights (all but the backdrop and the glowing firefly) holds at most four colors
  with the key, its edges the same on opposite sides (no baked light direction), its outline the
  darker NES color nearest its base, visibly apart (5 to 26 away); a trunk is full height on a
  foot wider than its bark, the far one no lighter than the near; the fern's fronds are pinnate
  (leaflets on both sides) and arched, the fern centered; the stump has a ringed top and a wider
  foot; the leaf cluster is an oval crown; the firefly's `flicker` has two 5x5 frames, each with every glow
  color, its wings moving; the floor's front has no black holes; every color is the NES
  palette's.
- `test_mascot_demo_art_sheet_and_triage.py` covers the sheet and triage tools and the clipping
  measurement, every owl measured and every pose preview drawn.
- `test_mascot_demo_art_entry_points.py` runs each tool once as `python -m`, in a child process,
  for its argument parsing and exit codes.
- `test_mascot_demo_art_<owl>.py` (one per owl) draws what the shipped frames never use: pose
  fields and styles a `triage pose --set` or a future emote can ask for (Cantrip's cross eyes,
  Retort's spiral, Joule's eye styles, and every shadow's off switch, among others), each checked to change the
  drawing. A pose's style fields are `Literal`s, so an unknown style is refused (`triage pose`
  exits 65) rather than drawn as something else.
