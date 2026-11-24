"""The Mascot demo's owl art code: the code that draws every owl's sprite file, and its tools.

Each owl is a package under ``owls/`` holding its own drawing code (``owl.py``, or ``parts.py``,
and one module per group of animations: ``idle``, ``locomotion``, ``emotes_a``, ``emotes_b``) and
an ``OwlCharacter`` in its ``character.py`` that names those modules. The drawing code two or more
owls had copied is in ``drawing`` (the canvas, the camera and vector helpers, the wing geometry),
each owl passing in its own glyphs; each owl's art stays its own. One build, ``owl_sprite``,
assembles any owl's animations into its sprite file, written by the engine's own writer in the
canonical form the demo ships, so a rebuild of an unchanged owl gives its committed file byte for
byte (``tests/test_mascot_demo_art.py`` checks that for every owl). Beside the build are the
tools: ``sheet`` (character sheets), ``triage`` (zoom, check, clip and pose) and
``add_owls_to_demo`` (the demo's owl lists).

From the repository root (the editable install puts this package on the path)::

    uv run python -m mascot_demo_art.build hertz            # rewrite the demo's hertz.toml
    uv run python -m mascot_demo_art.build hertz --sheet    # ... and sheets/hertz-sheet.png
    uv run python -m mascot_demo_art.build hertz --only emotes_a --output /tmp/try.toml

The package sits beside ``mascot_demo`` in the demo's ``src/`` so the type checkers resolve its
imports (their search roots hold the members' ``src/`` folders, not the members themselves), and
outside ``mascot_demo``, so the wheel does not ship it (``packages`` in the demo's pyproject).
Every one of the 33 owls in ``owls/`` is cleaned; the drawing code as its authors first wrote it
is in git history (``src/demos/mascot-demo/art_tools/characters/``, before this package).
"""
