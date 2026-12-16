"""A test that starts a child game without ``--no-unhandled-events`` fails, naming the game.

The harness gives the flag to every game in a test's own process (tests/unhandled_events_raise.py),
but a game a test starts in a process of its own gets only what its command, or the game itself,
says. Run without it, such a game drops an event nobody handles and the test passes. So:

- a stand-in game turns the option on itself (``UNHANDLED_EVENTS_RAISE_SOURCE``,
  tests/stand_in_games.py), whatever starts it: the test's command, or a replay tool's child;
- a real game's command names the flag;
- and this guard checks the games that ran. Every Python process a test starts loads
  ``tests/child_game_watch/sitecustomize.py``, which writes down each game it builds with the
  option its engine runs with. After each item's teardown the harness reads the lines written since
  its setup, and fails the item for every game that would have dropped an event silently, unless the
  item is marked ``unhandled_events_allowed``.

It reads the running game's option, never a command's text, so it sees a game started by a tool's
child as well, and one whose option came another way.

What it can't see: a child that doesn't load the watch (one started without this process's
``PYTHONPATH`` or ``GLITCHYGAMES_TESTS_CHILD_GAMES_LOG``, with ``-E``, ``-I`` or ``-S``, with
another ``sitecustomize`` earlier on its path, or a frozen app or a browser page); a game that ended
before its scene was built; and the games of an inner pytest that loads the harness, which checks
its own.

A child's line goes to the item running when the game is built, so a game that a wider fixture
starts is named with the first test that asks for the fixture.
"""

from __future__ import annotations

import atexit
import functools
import os
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from tests.child_game_watch.sitecustomize import CHILD_GAMES_LOG_VARIABLE
from tests.unhandled_events_raise import UNHANDLED_EVENTS_ALLOWED_MARKER, UNHANDLED_EVENTS_FLAG

if TYPE_CHECKING:
    import pytest

CHILD_GAME_WATCH_FILE = Path(__file__).resolve().parent / 'child_game_watch' / 'sitecustomize.py'
PYTHON_PATH_VARIABLE = 'PYTHONPATH'
LOG_FILE_NAME = 'child-games.jsonl'


class ChildGame(BaseModel):
    """A game a child process built, as the watch wrote it down."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Its scene's class, module:name
    game: str
    # Its engine's no_unhandled_events option
    raises: bool
    command: tuple[str, ...]


class ChildGamesLog:
    """The file this process's children write their games to, read a stretch at a time."""

    def __init__(self, *, path: Path) -> None:
        """Start at the file's beginning (it need not exist yet)."""
        self.path = path
        self.read_up_to = 0

    def new_games(self) -> list[ChildGame]:
        """Return the games written since the last call.

        Returns:
            The games, in the order they were built.

        """
        # Most tests start no game: one stat, no read
        if not self.path.exists() or self.path.stat().st_size == self.read_up_to:
            return []
        with self.path.open(encoding='utf-8') as log:
            log.seek(self.read_up_to)
            lines = log.readlines()
            self.read_up_to = log.tell()
        return [ChildGame.model_validate_json(line) for line in lines]


@functools.cache
def child_games_log() -> ChildGamesLog:
    """Have every child this process starts from now on write its games down.

    Once per process, before its first item's state is watched, and for the rest of the process:
    a process of its own (an xdist worker, an inner pytest run) has a file of its own.

    Returns:
        This process's file.

    """
    directory = Path(tempfile.mkdtemp(prefix='glitchygames-child-games-'))
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    log = ChildGamesLog(path=directory / LOG_FILE_NAME)
    os.environ[CHILD_GAMES_LOG_VARIABLE] = str(log.path)
    inherited = os.environ.get(PYTHON_PATH_VARIABLE)
    parts = [] if not inherited else inherited.split(os.pathsep)
    watch_directory = str(CHILD_GAME_WATCH_FILE.parent)
    if watch_directory not in parts:
        # First, so no other sitecustomize on the path is loaded in its place
        os.environ[PYTHON_PATH_VARIABLE] = os.pathsep.join((watch_directory, *parts))
    return log


def silent_child_games_problem(*, item: pytest.Item, games: list[ChildGame]) -> str | None:
    """Say which of a test's child games would have dropped an unhandled event silently.

    Args:
        item: The test.
        games: The games its child processes built.

    Returns:
        The problem, or None when every game raises or the test opted out.

    """
    silent = [game for game in games if not game.raises]
    if not silent or item.get_closest_marker(UNHANDLED_EVENTS_ALLOWED_MARKER) is not None:
        return None
    advice = (
        f'{item.nodeid} started a game in a child process without {UNHANDLED_EVENTS_FLAG}, so an '
        'event its scene does not handle is dropped and the test still passes. Give its command '
        'the flag, or a stand-in game UNHANDLED_EVENTS_RAISE_SOURCE (tests/stand_in_games.py). '
        f'Only a test about a run without it is marked {UNHANDLED_EVENTS_ALLOWED_MARKER}.'
    )
    return '\n'.join((
        advice,
        *(f'  {game.game}: {shlex.join(game.command)}' for game in silent),
    ))
