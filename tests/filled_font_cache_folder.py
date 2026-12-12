"""The folder the tests' font cache fill fills and the suite reads: the one reader of its variable.

``GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER`` names it for the fill (noxfile.py, which imports this
before any package is installed) and the suite (tests/filled_font_cache.py, applied by the
harness) alike: unset or empty, the repository's ``.cache/font-cache`` (ignored by git); ``~`` is
the home folder, and a relative value is from the repository. A folder outside the checkout that
survives runs serves a machine that keeps no CircleCI cache (the Raspberry Pi jobs set it).

The standard library only: the noxfile runs outside the project's environment.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

# The repository: a relative folder is from here
REPOSITORY: Final[Path] = Path(__file__).resolve().parent.parent
FILLED_FONT_CACHE_FOLDER_VARIABLE: Final[str] = 'GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER'
# The folder with the variable unset or empty, from the repository
DEFAULT_FILLED_FONT_CACHE_FOLDER: Final[Path] = Path('.cache') / 'font-cache'


def filled_font_cache_folder(
    *, environment: Mapping[str, str], project_root: Path = REPOSITORY
) -> Path:
    """Return the folder the fill fills and the suite reads.

    Args:
        environment: The variables to read.
        project_root: The repository, which a relative folder is from.

    Returns:
        ``FILLED_FONT_CACHE_FOLDER_VARIABLE``'s folder, absolute (``~`` is the home folder);
        unset or empty, the repository's ``DEFAULT_FILLED_FONT_CACHE_FOLDER``.
    """
    value = environment.get(FILLED_FONT_CACHE_FOLDER_VARIABLE, '')
    folder = Path(value).expanduser() if value else DEFAULT_FILLED_FONT_CACHE_FOLDER
    return folder if folder.is_absolute() else project_root / folder
