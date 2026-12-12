"""What the cache tools share: the ``sound-cache-*`` and ``font-cache-*`` commands' common shape.

Both families are thin commands over their cache's one API (``audio.cache_inventory``,
``fonts.font_cache``) and are used the same ways (glitchygames/replay/tools/sound_cache_tools.py
and font_cache_tools.py say what each action does):

- ``<game> --<cache>-<action>`` works on that game's own part of the cache, in its own process.
- ``glitchygames <cache>-<action> --game GAME`` runs each named game that way, as a child
  (``run_each_game``), and passes on the worst of their exit codes
  (``measure.combined_exit_code``).
- ``glitchygames <cache>-<action>`` with no game works on the whole cache root, except ``fill``,
  which needs each game's declarations and so runs the project's ``[tool.glitchygames] games``,
  each as a child, then whatever the family adds (``cache_command``'s ``after_the_games``: the
  font cache's recorded fonts).

With no cache root (its variable set empty) a command says so and exits
``ExitCode.OPTIONS_REFUSED`` before it looks up or starts any game, and a game flag logs the
refusal (``game_root_or_refusal``); each family names its root and why it may be missing in a
``CacheRoot``. Results go to standard output, one line each (``say_line``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.replay.tools.children import UnknownGameError
from glitchygames.replay.tools.measure import combined_exit_code, games_to_run
from glitchygames.replay.tools.traces import FORM_DESCRIPTIONS, refused, resolve_named_game, say
from glitchygames.replay.tools.verify import verify_project_root

if TYPE_CHECKING:
    import argparse
    from collections.abc import Callable

    from glitchygames.replay.tools.registry import Tool
    from glitchygames.replay.tools.settings import ProjectSettings

KILOBYTE = 1024


class CacheRoot(BaseModel):
    """A cache's root as its variable names it now, and what to say when there is none.

    Attributes:
        root: The root, or None when the variable is set empty (no disk cache).
        missing_message: Why there is no cache, naming the variable.
    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    root: Path | None
    missing_message: str


def say_line(line: str) -> None:
    """Write one line of a tool's result to standard output."""
    sys.stdout.write(f'{line}\n')


def kilobytes(size: int) -> str:
    """A byte count as kilobytes, for people.

    Returns:
        The text.
    """
    return f'{size / KILOBYTE:.1f} KB'


def game_root_or_refusal(*, cache: CacheRoot, flag: str) -> Path | ExitCode:
    """The cache root, or a game flag's refusal when there is no disk cache.

    Args:
        cache: The cache's root now.
        flag: The game flag, for the message.

    Returns:
        The root, or ``ExitCode.OPTIONS_REFUSED`` (logged once).
    """
    if cache.root is None:
        return refused(
            message=f'{flag}: {cache.missing_message}', exit_code=ExitCode.OPTIONS_REFUSED
        )
    return cache.root


def run_each_game(*, tool: Tool, arguments: argparse.Namespace, games: list[str]) -> int:
    """Run each game as a child with the tool's flag (it works on its own part of the cache).

    Returns:
        The games' combined exit code (``ExitCode.OPTIONS_REFUSED`` for one not found).
    """
    statuses: list[int] = []
    for game in games:
        try:
            launch = resolve_named_game(tool=tool, game=game, arguments=arguments)
        except UnknownGameError:
            statuses.append(ExitCode.OPTIONS_REFUSED)
            continue
        say(tool=tool, message=f'running {game} ({FORM_DESCRIPTIONS[launch.form]})')
        finished = run_command(
            command=[*launch.command, *tool.child_arguments(arguments=arguments)],
            environment=dict(os.environ),
            timeout_seconds=None,
            capture_output=OutputCapture.NONE,
            working_directory=arguments.project_root,
        )
        statuses.append(finished.returncode)
    return combined_exit_code(statuses=statuses)


def cache_command(
    *,
    tool: Tool,
    arguments: argparse.Namespace,
    cache: CacheRoot,
    whole_root: Callable[[Path], int] | None,
    after_the_games: Callable[[Path, ProjectSettings, list[str]], int] | None = None,
) -> int:
    """Run a command: each ``--game`` as a child, else the whole root (or the project's games).

    Args:
        tool: The tool.
        arguments: The subcommand's parsed arguments.
        cache: The cache's root now (refused when there is none).
        whole_root: What the command does with no game named, given the root; None to run the
            project's ``[tool.glitchygames] games`` instead (``fill``).
        after_the_games: With ``whole_root`` None, what runs once the project's games have,
            given the root, the project's settings and its games; its exit code joins theirs.

    Returns:
        The exit code.
    """
    # Refused before any game is looked up or started: each would only refuse in turn
    root = cache.root
    if root is None:
        say(tool=tool, message=cache.missing_message)
        return ExitCode.OPTIONS_REFUSED
    named: list[str] | None = arguments.game
    if named is not None:
        # --project-root is only where each game runs (None: the current directory)
        return run_each_game(tool=tool, arguments=arguments, games=named)
    if whole_root is not None:
        return whole_root(root)
    # fill alone reads the project's settings, for its games
    arguments.project_root = verify_project_root(given=arguments.project_root)
    found = games_to_run(tool=tool, arguments=arguments)
    if isinstance(found, ExitCode):
        return found
    games, settings, _from_settings = found
    statuses: list[int] = []
    if games:
        statuses.append(run_each_game(tool=tool, arguments=arguments, games=games))
    else:
        say(
            tool=tool,
            message=(
                'no games to fill: the project names none in [tool.glitchygames] games (or '
                '[project.scripts]), and no --game was given'
            ),
        )
    if after_the_games is not None:
        statuses.append(after_the_games(root, settings, games))
    return combined_exit_code(statuses=statuses)
