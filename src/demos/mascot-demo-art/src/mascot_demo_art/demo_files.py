"""Where the art code finds the Mascot Demo's files: in the repository checkout it runs in.

The art code edits the demo's source: it writes the sprite files
(``src/demos/mascot-demo/src/mascot_demo/sprites/<owl>.toml``, and the forest's in
``sprites/forest/``) and the character sheets
(``src/demos/mascot-demo/sheets/<owl>-sheet.png``), and ``add_owls_to_demo`` rewrites the demo's
code and tests. So it looks for them in the checkout, never in an installed copy: an installed
``mascot_demo`` (``importlib.resources``) is the checkout only in an editable install, and in a
wheel install (nox's) it is site-packages, which holds no sheets or tests and must never be
written. The checkout is the directory holding ``src/demos/mascot-demo``, found from the current
working directory upward, so the tools run from anywhere inside the repository.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

# The demo's directory, from the repository root
DEMO_RELATIVE_PATH: Final = Path('src', 'demos', 'mascot-demo')
# Where the demo keeps its sprite files and its sheets, from the demo's directory
SPRITES_RELATIVE_PATH: Final = Path('src', 'mascot_demo', 'sprites')
# Where the forest's sprite files are, inside the sprites directory
FOREST_DIRECTORY_NAME: Final = 'forest'
SHEETS_RELATIVE_PATH: Final = Path('sheets')
# The file that marks the demo's directory as the demo's
DEMO_MARKER: Final = 'pyproject.toml'


class DemoNotFoundError(FileNotFoundError):
    """No directory from the start upward holds the Mascot Demo: not inside the repository."""


def demo_directory(*, start: Path | None = None) -> Path:
    """Return the Mascot Demo's directory in the repository checkout holding ``start``.

    Args:
        start: Where to look from, upward (None: the current working directory).

    Returns:
        The demo's directory (``<repository>/src/demos/mascot-demo``).

    Raises:
        DemoNotFoundError: If neither ``start`` nor any directory above it holds the demo.

    """
    origin = (Path.cwd() if start is None else start).resolve()
    for candidate in (origin, *origin.parents):
        demo = candidate / DEMO_RELATIVE_PATH
        if (demo / DEMO_MARKER).is_file():
            return demo
    message = (
        f'no {DEMO_RELATIVE_PATH.as_posix()} in {origin} or above it: run the art tools from '
        'inside the glitchygames repository'
    )
    raise DemoNotFoundError(message)


def sprites_directory(*, demo: Path) -> Path:
    """Return where the demo keeps its sprite files.

    Args:
        demo: The demo's directory (``demo_directory()``, or a copy of it).

    Returns:
        ``<demo>/src/mascot_demo/sprites``.

    """
    return demo / SPRITES_RELATIVE_PATH


def forest_sprites_directory(*, demo: Path | None = None) -> Path:
    """Return where the demo keeps the forest's sprite files, beside the owls'.

    Args:
        demo: The demo's directory (None: ``demo_directory()``, the checkout's).

    Returns:
        ``<demo>/src/mascot_demo/sprites/forest``.

    """
    return sprites_directory(demo=demo_directory() if demo is None else demo) / (
        FOREST_DIRECTORY_NAME
    )


def sheets_directory(*, demo: Path) -> Path:
    """Return where the demo keeps its character sheets.

    Args:
        demo: The demo's directory (``demo_directory()``, or a copy of it).

    Returns:
        ``<demo>/sheets``.

    """
    return demo / SHEETS_RELATIVE_PATH
