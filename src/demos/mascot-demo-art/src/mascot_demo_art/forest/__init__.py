"""The Mascot Demo's forest: the code that draws its pieces into the demo's sprite files.

``pieces`` (what each piece is, ``FOREST_PIECES``, the canvas a piece is drawn on), ``backdrop``
(the night clearing seen from above at an angle, its shading painted in), ``flat`` (how a lit
piece is drawn flat: its glyphs, its rim outline, the shared ellipse and ragged oval),
``ground`` (the clearing floor's pieces seen from above, drawn flat for the light), ``trees``
(the trunks, stump, fern and leaf cluster in three-quarter view, drawn flat), ``firefly`` (its
glowing body, ``FIREFLY_GLOW_COLORS``, and its two-frame wing flicker), ``outline`` (a lit
piece's outline color, by rule from the NES palette), ``noise`` (deterministic noise for their
irregular shapes) and ``build`` (each piece's sprite file, and the command line: ``uv run python
-m mascot_demo_art.forest.build``). Design: plans/2026-11-24-engine-lighting-3-owl-forest.md.
"""
