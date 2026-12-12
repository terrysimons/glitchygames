"""Whether the engine runs in a browser page (Pyodide), the one check every module uses.

A page runs Pyodide, whose ``sys.platform`` is ``emscripten``. The platform is read at each call,
never at import, so a test sets ``sys.platform`` and the code under it follows.
"""

from __future__ import annotations

import sys
from typing import Final

# sys.platform in a browser page (Pyodide)
BROWSER_PLATFORM: Final[str] = 'emscripten'


def in_browser() -> bool:
    """Say whether this process runs in a browser page.

    Returns:
        True under Pyodide (``sys.platform == 'emscripten'``).
    """
    return sys.platform == BROWSER_PLATFORM


__all__ = ['BROWSER_PLATFORM', 'in_browser']
