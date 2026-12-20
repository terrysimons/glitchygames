"""The browser games' site: whether a build is this commit's, and the website composed with it.

``python -m scripts.build_browser_bundle all`` builds every browser game into one site
(``build/browser/site``: a folder per game, an ``index.html`` linking them) and stamps it with
``SITE_STAMP_NAME``: the commit it was built from and the games it holds. Two publishers take
that site, and both refuse one that is not the publishing commit's (``games_site_problem``, the
one check both run):

- the docs deploy (``scripts/mkdocs_hooks.py``), which copies it into the docs as ``play/``
  (bugs/2026-11-19-docs-deploy-published-a-stale-play-site.md: a deploy published a games site
  built six days earlier);
- the website's publisher (``glitchy_site.publish --games``), which serves it at
  ``play.glitchy.games/games/`` beside the website itself (``compose_site``).

Standard library only, and nothing else of ``glitchy_site``: mkdocs runs in the engine's
environment, without this project installed, so the docs hook loads this file by its path,
under this module's own name (``glitchy_site.games_site``) and only when no module of that name
is loaded yet: one module, so one ``GamesSiteRefusedError`` class, whichever loaded it. The
commit being published is each caller's to give (the docs hook asks git; ``nox -s site-publish``
passes ``git rev-parse HEAD`` as the publisher's ``--commit``).
"""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# The stamp the builder writes into the games site (scripts/build_browser_bundle.py's
# SITE_STAMP_NAME, which a test holds equal)
SITE_STAMP_NAME = 'site_build.json'
# Where the website serves the games site: play.glitchy.games/games/ (its index) and
# play.glitchy.games/games/<game>/
GAMES_DIRECTORY_NAME = 'games'
# How to build a games site, for the refusals' messages (run from the repository root)
GAMES_BUILD_COMMAND = 'uv run python -m scripts.build_browser_bundle all'


class GamesSiteRefusedError(ValueError):
    """The games site, or the website composed with it, must not be published.

    Attributes:
        problem: What is wrong, without the advice the message adds.

    """

    def __init__(self, message: str, *, problem: str | None = None) -> None:
        """Keep the message, and what is wrong (the message itself unless given).

        Args:
            message: The refusal, as shown.
            problem: What is wrong (default: the message).

        """
        super().__init__(message)
        self.problem = message if problem is None else problem


def _read_stamp(*, games_directory: Path) -> dict[str, object] | str:
    """Return a games site's stamp, or why it has none that can be read.

    Args:
        games_directory: The games site.

    Returns:
        The stamp, or the reason (no stamp, not JSON, not a JSON object).

    """
    stamp_path = games_directory / SITE_STAMP_NAME
    if not stamp_path.is_file():
        return (
            f'{games_directory} has no {SITE_STAMP_NAME}: it was built before games sites '
            'were stamped'
        )
    try:
        stamp = json.loads(stamp_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        return f'{stamp_path} is not JSON ({error})'
    if not isinstance(stamp, dict):
        return f'{stamp_path} is not a JSON object'
    return stamp


def games_site_problem(*, games_directory: Path, head_commit: str) -> str | None:
    """Return why a games site is not this commit's games, or None when it is.

    Args:
        games_directory: The games site (``build/browser/site``).
        head_commit: The commit being published (its full hash).

    Returns:
        The reason (no site, no stamp or an unreadable one, another commit's, a game it lists
        missing), or None.

    """
    if not (games_directory / 'index.html').is_file():
        return f'No browser games in {games_directory}'
    stamp = _read_stamp(games_directory=games_directory)
    if isinstance(stamp, str):
        return stamp
    commit = stamp.get('commit')
    if commit != head_commit:
        return f'{games_directory} was built from {commit}, not {head_commit}'
    games = stamp.get('games', [])
    if not isinstance(games, list):
        return f'{games_directory}/{SITE_STAMP_NAME} lists its games as {games!r}, not a list'
    missing = [
        str(game) for game in games if not (games_directory / str(game) / 'index.html').is_file()
    ]
    if missing:
        return f'{games_directory} lacks games its stamp lists: {", ".join(missing)}'
    return None


def refuse_unless_this_commits_games(
    *, games_directory: Path, head_commit: str, destination: str
) -> None:
    """Raise unless a games site is this commit's games (``games_site_problem``).

    The one refusal both publishers raise: the docs hook (``destination`` ``play/``) and
    ``compose_site`` (``the games``).

    Args:
        games_directory: The games site.
        head_commit: The commit being published.
        destination: What would be published, for the message.

    Raises:
        GamesSiteRefusedError: The games site is not this commit's; ``problem`` says why.

    """
    problem = games_site_problem(games_directory=games_directory, head_commit=head_commit)
    if problem is not None:
        message = (
            f'Not publishing {destination}: {problem}. Build the games with {GAMES_BUILD_COMMAND}'
        )
        raise GamesSiteRefusedError(message, problem=problem)


def compose_site(
    *, website_directory: Path, games_directory: Path, head_commit: str, output_directory: Path
) -> None:
    """Write the folder the website's publisher uploads: the website, with the games at games/.

    Nothing is written when the games site is refused, so a refusal comes before any upload.

    Args:
        website_directory: The website (``src/website``): the site's root.
        games_directory: The games site (``build/browser/site``), copied to ``games/``.
        head_commit: The commit being published; the games must have been built from it.
        output_directory: Where to write the folder; it must not exist yet, or be empty.

    Raises:
        GamesSiteRefusedError: The games site is not this commit's (``games_site_problem``),
            the website already holds a ``games`` entry, or the output folder is not empty.

    """
    refuse_unless_this_commits_games(
        games_directory=games_directory, head_commit=head_commit, destination='the games'
    )
    if (website_directory / GAMES_DIRECTORY_NAME).exists():
        message = (
            f'{website_directory / GAMES_DIRECTORY_NAME} exists: the games site is served '
            f'there, so the website must leave {GAMES_DIRECTORY_NAME}/ to it'
        )
        raise GamesSiteRefusedError(message)
    if output_directory.exists() and any(output_directory.iterdir()):
        message = f'{output_directory} is not empty: the composed site would mix with it'
        raise GamesSiteRefusedError(message)
    shutil.copytree(website_directory, output_directory, dirs_exist_ok=True)
    shutil.copytree(games_directory, output_directory / GAMES_DIRECTORY_NAME)
