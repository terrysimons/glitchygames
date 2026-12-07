"""The font cache the tests read: filled before them by ``glitchygames font-cache-fill``, read-only.

Decision 14 of plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md (Task 18): games never
use the network in tests. The rules:

1. The fill is the only network use, and it runs before the tests: nox's test sessions (``test``,
   the pre-push gate's ``test-random`` and ``compare-drivers``, ``performance-test``) first run
   ``glitchygames font-cache-fill`` into ``FILLED_FONT_CACHE_FOLDER``, and ``nox -s
   font-cache`` runs it alone, before a plain ``pytest``. ``GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER``
   names the folder for the fill and the suite alike (``filled_font_cache_folder``, as
   ``noxfile.filled_font_cache_folder`` reads it): unset or empty, ``.cache/font-cache`` in the
   repository (ignored by git); a folder outside the checkout that survives runs where CircleCI
   keeps no cache (the Raspberry Pi jobs set it); ``~`` is the home folder, and a relative value
   is from the repository. With no game named, the fill takes every project game's declared
   fonts, the engine's core faces and every font the project's goldens and bundled demos record;
   it is idempotent (a kept file is not fetched again). CircleCI keeps the repository's folder
   between runs (``restore-font-cache-*``, by the newest key, and ``save-font-cache-*``, keyed
   on what the folder holds after a fill that succeeded: ``nox -s font-cache-manifest``), so it
   downloads only what changed.
2. The harness (tests/harness.py) applies ``font_cache_environment`` before the engine is
   imported. With the folder present, ``GLITCHYGAMES_FONT_CACHE_ROOT`` and
   ``GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT`` both name it: a cached face resolves from it, and
   every write or removal there is refused (``glitchygames.fonts.font_cache`` rule 11), so no test
   changes it. A test that stores a font sets the root to a folder of its own (``tmp_path``),
   which the read-only root does not cover. Set, not defaulted: a developer's exported values
   never reach the suite. Children (golden replays) inherit both.
3. With the folder absent (a first run offline, or ``pytest`` before any fill), the root is empty
   (no disk cache: a bundled face is read in place, as before) and nothing is read-only. A test
   that needs a downloaded face asks for the harness's ``filled_font_cache`` fixture
   (``require_filled_font_cache``), which fails naming
   ``font-cache-fill`` and ``nox -s font-cache``: never a silent skip.
4. Downloads stay off: the harness sets ``GLITCHYGAMES_FONT_DOWNLOADS=never`` whatever this
   module decides (tests/test_font_download_isolation_guard.py), so a test still fails loudly if
   it would download.

This module imports nothing of the engine (the harness applies it before pygame is imported), so
it spells the engine's variable names; tests/test_harness_reads_the_filled_font_cache.py holds
them equal to ``glitchygames.fonts.font_cache``'s.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT_ROOT: Final[Path] = Path(__file__).resolve().parent.parent
# Rule 1: the variable naming the folder the fill fills and the suite reads, and its default
# (noxfile's, from the repository)
FILLED_FONT_CACHE_FOLDER_VARIABLE: Final[str] = 'GLITCHYGAMES_FILLED_FONT_CACHE_FOLDER'
DEFAULT_FILLED_FONT_CACHE_FOLDER: Final[Path] = Path('.cache') / 'font-cache'
# The engine's names (glitchygames/fonts/font_cache.py: rules 2 and 11)
FONT_CACHE_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_CACHE_ROOT'
FONT_CACHE_READ_ONLY_ROOT_VARIABLE: Final[str] = 'GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT'
# The font cache's own folder under its root (font_cache.FONTS_FOLDER): a filled root has it
FONTS_FOLDER: Final[str] = 'fonts'


def filled_font_cache_folder(
    *, environment: Mapping[str, str], project_root: Path = PROJECT_ROOT
) -> Path:
    """Return the folder the fill fills and the suite reads (rule 1).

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


# The folder this run reads, from the run's environment (a nox session passes its own on)
FILLED_FONT_CACHE_FOLDER: Final[Path] = filled_font_cache_folder(environment=os.environ)


def font_cache_environment(*, folder: Path) -> dict[str, str]:
    """Choose the font cache's variables for a filled folder (rules 2 and 3).

    The harness removes ``FONT_CACHE_READ_ONLY_ROOT_VARIABLE`` and then sets these, so a variable
    left out here is unset in the suite.

    Args:
        folder: The folder the fill fills.

    Returns:
        Each variable to set: both name the folder when it exists; else only the root, empty.
    """
    if folder.is_dir():
        return {
            FONT_CACHE_ROOT_VARIABLE: str(folder),
            FONT_CACHE_READ_ONLY_ROOT_VARIABLE: str(folder),
        }
    return {FONT_CACHE_ROOT_VARIABLE: ''}


def require_filled_font_cache(*, folder: Path = FILLED_FONT_CACHE_FOLDER) -> Path:
    """Insist on the filled folder, failing the test that needs it naming the fill (rule 3).

    Args:
        folder: The folder the fill fills.

    Returns:
        The folder.
    """
    if not (folder / FONTS_FOLDER).is_dir():
        pytest.fail(
            f'the font cache the tests read, {folder}, has not been filled: run '
            f'`{FONT_CACHE_ROOT_VARIABLE}={folder} glitchygames font-cache-fill` (`nox -s '
            'font-cache` does; the nox test sessions run it before the tests). It is the only '
            'step that uses the network: the tests never download'
        )
    return folder
