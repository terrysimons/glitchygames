"""The test harness runs every game a test starts with ``--no-unhandled-events`` (tests/harness.py).

Off by default for players, the flag makes an event no handler took raise ``UnhandledEventError``
(glitchygames/events/base.py). A test that ran the real engine without it passed while its scene
dropped events: plain scenes raised on every key chord and nothing showed it
(bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md). So, for every item (the
golden replays' ``ReplayItem`` too) from the start of its setup to the end of its teardown:

- a command line parsed in this process (``GameEngine.initialize_arguments``: every
  ``GameEngine``, the recorder's and an inner game's included) gets the option;
- so does the command line that replays a recording headless
  (``children.HEADLESS_REPLAY_OPTIONS``: the golden replays', the bundled demos' and the other
  whole-recording tests' children). A replay follows its own flag, never the recording's
  (``REPLAY_LOCAL_OPTIONS``, glitchygames/replay/driver.py).

Options a test hands to a scene itself are the test's own and are left alone. The flag has no "off"
spelling, so a test about a run without it says so with
``@pytest.mark.unhandled_events_allowed(reason=...)``: its command lines are parsed as a player's
are. Never mark a test to get past an ``UnhandledEventError``: the scene either handles the event,
declares that it ignores it, or has a bug.

A game a test starts in a child process with a command of its own gets the flag from that command,
or turns it on itself if it is a stand-in; tests/child_games_raise.py fails a test whose child game
runs without it, and says what it can't see.

Not covered: a scene a test builds by hand, whose options are the test's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from glitchygames.engine import GameEngine
from glitchygames.replay.tools import children

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.scenes import Scene

UNHANDLED_EVENTS_FLAG = '--no-unhandled-events'
UNHANDLED_EVENTS_OPTION = 'no_unhandled_events'
UNHANDLED_EVENTS_ALLOWED_MARKER = 'unhandled_events_allowed'
UNHANDLED_EVENTS_ALLOWED_MARKER_HELP = (
    f'{UNHANDLED_EVENTS_ALLOWED_MARKER}(reason=...): the test is about a run without '
    f'{UNHANDLED_EVENTS_FLAG}, so its games parse their command line as a player does, instead of '
    'getting the flag the harness gives every other test (tests/unhandled_events_raise.py)'
)
# Where an item keeps the patcher that gives its games the flag, from setup to teardown
UNHANDLED_EVENTS_PATCH_KEY = pytest.StashKey[pytest.MonkeyPatch]()


def arguments_with_the_flag(
    *, parse: Callable[..., dict[str, Any]]
) -> Callable[..., dict[str, Any]]:
    """Make an ``initialize_arguments`` whose answer has the option on, whatever was typed.

    Args:
        parse: ``GameEngine.initialize_arguments``' function (it takes the engine's class).

    Returns:
        The function to install, as a class method, in its place.

    """

    def initialize_arguments(cls: type[GameEngine], game: type[Scene] | Scene) -> dict[str, Any]:
        """Parse the game's command line, then turn the option on.

        Returns:
            The game's options.

        """
        return {**parse(cls, game), UNHANDLED_EVENTS_OPTION: True}

    return initialize_arguments


def allowed_unhandled_events_problem(*, item: pytest.Item) -> str | None:
    """Say why a test's opt-out is wrong, if it is.

    Args:
        item: The test.

    Returns:
        The problem, for a test marked ``unhandled_events_allowed`` whose ``reason=`` is missing,
        blank or no string; else None.

    """
    marker = item.get_closest_marker(UNHANDLED_EVENTS_ALLOWED_MARKER)
    if marker is None:
        return None
    reason = marker.kwargs.get('reason')
    if isinstance(reason, str) and reason.strip():
        return None
    return (
        f'{item.nodeid} is marked {UNHANDLED_EVENTS_ALLOWED_MARKER} without a reason: say why its '
        f'games run without {UNHANDLED_EVENTS_FLAG}, as reason=...'
    )


def raise_on_unhandled_events(*, item: pytest.Item) -> None:
    """Give a test's games the flag, unless the test opted out.

    Args:
        item: The test about to be set up.

    """
    if item.get_closest_marker(UNHANDLED_EVENTS_ALLOWED_MARKER) is not None:
        return
    patcher = pytest.MonkeyPatch()
    parse = GameEngine.__dict__['initialize_arguments'].__func__
    patcher.setattr(
        GameEngine, 'initialize_arguments', classmethod(arguments_with_the_flag(parse=parse))
    )
    patcher.setattr(
        children,
        'HEADLESS_REPLAY_OPTIONS',
        (*children.HEADLESS_REPLAY_OPTIONS, UNHANDLED_EVENTS_FLAG),
    )
    item.stash[UNHANDLED_EVENTS_PATCH_KEY] = patcher


def stop_raising_on_unhandled_events(*, item: pytest.Item) -> None:
    """Put back what ``raise_on_unhandled_events`` changed (nothing if the test opted out).

    Args:
        item: The test that has been torn down.

    """
    patcher = item.stash.get(UNHANDLED_EVENTS_PATCH_KEY, None)
    if patcher is None:
        return
    del item.stash[UNHANDLED_EVENTS_PATCH_KEY]
    patcher.undo()
