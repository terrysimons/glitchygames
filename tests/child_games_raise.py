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

Whose game it is:

- a game is the test's its process was started in (``PYTEST_CURRENT_TEST``). One built after that
  test ended (a detached child outlived it) fails the test running then, as pytest can't fail a
  finished test; the message names the test that started it, and that test's marker decides, never
  the marker of the test running now;
- a game a wider fixture's setup starts is the fixture's. It is excused by a marker on the fixture's
  module or class (``pytestmark``), never by the test that happens to ask for it first. A package or
  session fixture has neither, so it can't be excused;
- one misjudged: a child the test started earlier that builds its game while a wider fixture is set
  up is told as the fixture's. Both were started in the same test, so the line can't say which.

What it can't see: a child that doesn't load the watch (one started without this process's
``PYTHONPATH`` or ``GLITCHYGAMES_TESTS_CHILD_GAMES_LOG``, with ``-E``, ``-I`` or ``-S``, with
another ``sitecustomize`` earlier on its path, or a frozen app or a browser page); a game that ended
before its scene was built, or was built after the process's last test; a child that names a log of
its own in that variable; and the games of an inner pytest that loads the harness, which checks its
own.
"""

from __future__ import annotations

import atexit
import contextlib
import functools
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from tests.child_game_watch.sitecustomize import CHILD_GAMES_LOG_VARIABLE
from tests.unhandled_events_raise import UNHANDLED_EVENTS_ALLOWED_MARKER, UNHANDLED_EVENTS_FLAG

if TYPE_CHECKING:
    from collections.abc import Generator

    import pytest

CHILD_GAME_WATCH_FILE = Path(__file__).resolve().parent / 'child_game_watch' / 'sitecustomize.py'
PYTHON_PATH_VARIABLE = 'PYTHONPATH'
LOG_FILE_NAME = 'child-games.jsonl'
# What pytest adds to the test's id in PYTEST_CURRENT_TEST
TEST_PHASE = re.compile(r' \((?:setup|call|teardown)\)$')


class ChildGame(BaseModel):
    """A game a child process built, as the watch wrote it down."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Its scene's class, module:name
    game: str
    # Its engine's no_unhandled_events option
    raises: bool
    # PYTEST_CURRENT_TEST as its process started (None: the process was given none)
    started_in: str | None
    command: tuple[str, ...]

    @property
    def test(self) -> str | None:
        """The id of the test its process was started in, if it was told."""
        return None if self.started_in is None else TEST_PHASE.sub('', self.started_in)


class ChildGamesLog:
    """The file this process's children write their games to, read a stretch at a time."""

    def __init__(self, *, path: Path) -> None:
        """Start at the file's beginning (it need not exist yet)."""
        self.path = path
        self.read_up_to = 0
        # The wider fixtures being set up, outermost first, and what each is set up for
        self.fixtures: list[tuple[str, pytest.Item | pytest.Collector]] = []
        # Games read while wider fixtures were set up that are not the fixtures'
        self.unjudged: list[ChildGame] = []
        # What wider fixtures' games did wrong, for the item they were set up for to report
        self.fixture_problems: list[str] = []
        # Each item torn down so far, and whether it was marked unhandled_events_allowed
        self.finished_items: dict[str, bool] = {}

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


def allows_unhandled_events(*, node: pytest.Item | pytest.Collector) -> bool:
    """Tell whether a test, or a fixture's module or class, is marked ``unhandled_events_allowed``.

    Returns:
        True when it, or what holds it, has the marker.

    """
    return node.get_closest_marker(UNHANDLED_EVENTS_ALLOWED_MARKER) is not None


TEST_MARKER_ADVICE = (
    f'Only a test about a run without it is marked {UNHANDLED_EVENTS_ALLOWED_MARKER}.'
)
FIXTURE_MARKER_ADVICE = (
    f'A marker on the test that asks for the fixture does not excuse it: only '
    f'{UNHANDLED_EVENTS_ALLOWED_MARKER} in the pytestmark of the module or class it is set up for '
    'does, where every test is about a run without it. A package or session fixture cannot be '
    'excused.'
)


def silent_games_message(*, starter: str, games: list[ChildGame], marker_advice: str) -> str:
    """Say what started games that drop an unhandled event silently, and what to do.

    Args:
        starter: What started them (``<test> started``).
        games: The games.
        marker_advice: Who may be marked as allowed to.

    Returns:
        The message, each game and its command on a line of its own.

    """
    advice = (
        f'{starter} a game in a child process without {UNHANDLED_EVENTS_FLAG}, so an event its '
        'scene does not handle is dropped and the test still passes. Give its command the flag, '
        'or a stand-in game UNHANDLED_EVENTS_RAISE_SOURCE (tests/stand_in_games.py). '
        f'{marker_advice}'
    )
    return '\n'.join((
        advice,
        *(f'  {game.game}: {shlex.join(game.command)}' for game in games),
    ))


def judge_games_of_the_fixture_being_set_up(*, log: ChildGamesLog) -> None:
    """Judge the games built since the last look: the innermost wider fixture's, if one is set up.

    Args:
        log: This process's file. The games that are no fixture's wait in it for the item's end.

    """
    games = log.new_games()
    if not log.fixtures:
        log.unjudged.extend(games)
        return
    fixture_name, node = log.fixtures[-1]
    silent: list[ChildGame] = []
    for game in games:
        if game.test in log.finished_items:
            log.unjudged.append(game)
        elif not game.raises:
            silent.append(game)
    if silent and not allows_unhandled_events(node=node):
        log.fixture_problems.append(
            silent_games_message(
                starter=f'the fixture {fixture_name} of {node.nodeid or "the session"} started',
                games=silent,
                marker_advice=FIXTURE_MARKER_ADVICE,
            )
        )


@contextlib.contextmanager
def wider_fixture_games_judged(
    *, fixture_name: str, node: pytest.Item | pytest.Collector
) -> Generator[None]:
    """Judge the games a wider fixture's setup starts by its own node, not the asking test's.

    Args:
        fixture_name: The fixture.
        node: What it is set up for: its module, class, package or session.

    Yields:
        None: While it is set up.

    """
    log = child_games_log()
    # A wider fixture may ask for another as it is set up: its games so far are its own
    judge_games_of_the_fixture_being_set_up(log=log)
    log.fixtures.append((fixture_name, node))
    try:
        yield
    finally:
        judge_games_of_the_fixture_being_set_up(log=log)
        log.fixtures.pop()


def silent_child_games_problems(*, item: pytest.Item) -> list[str]:
    """Say which games built since the last item would have dropped an unhandled event silently.

    Args:
        item: The test that has been torn down.

    Returns:
        One problem per test, or wider fixture, that started such a game and is not allowed to.

    """
    log = child_games_log()
    problems, log.fixture_problems = log.fixture_problems, []
    games, log.unjudged = [*log.unjudged, *log.new_games()], []
    allowed = allows_unhandled_events(node=item)
    by_finished_test: dict[str, list[ChildGame]] = {}
    own: list[ChildGame] = []
    for game in games:
        if game.raises:
            continue
        if game.test is not None and game.test != item.nodeid and game.test in log.finished_items:
            by_finished_test.setdefault(game.test, []).append(game)
        else:
            own.append(game)
    if own and not allowed:
        problems.append(
            silent_games_message(
                starter=f'{item.nodeid} started', games=own, marker_advice=TEST_MARKER_ADVICE
            )
        )
    for test, late_games in by_finished_test.items():
        if not log.finished_items[test]:
            starter = (
                f'{test}, which had already finished (reported by {item.nodeid}, which did not '
                'start it), started'
            )
            problems.append(
                silent_games_message(
                    starter=starter, games=late_games, marker_advice=TEST_MARKER_ADVICE
                )
            )
    log.finished_items[item.nodeid] = allowed
    return problems
