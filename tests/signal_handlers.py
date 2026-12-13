"""Keep signal handlers from leaking between tests (used by the autouse fixture in conftest.py).

``GameEngine.start`` installs ``exit_on_signal`` and ``_shutdown`` restores the defaults; a test
that mocks ``_shutdown`` (or Bitmappy's ``main``, which installs its own) would otherwise leave
a handler on the worker for every later test, so a stray SIGTERM would raise SystemExit
somewhere unrelated.

``sigint_as_launched`` (with ``LAUNCHER_SIGINT``) starts a child as a run launched with
``cmd &`` would: with SIGINT ignored, which the child inherits
(bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md). POSIX only: a Windows child
inherits no ignored signal (``IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY``).
"""

from __future__ import annotations

import contextlib
import signal
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from types import FrameType

# The signals the engine (or a game) may claim; SIGHUP is Unix only and SIGBREAK Windows only
ISOLATED_SIGNAL_NAMES = ('SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK')

type SignalHandler = Callable[[int, FrameType | None], object] | int | signal.Handlers | None

# A child started with a signal ignored here starts with it ignored on POSIX only: on Windows a
# signal disposition is the C runtime's, which starts every process at the defaults (Microsoft's
# CRT signal() reference: "Signal settings are not preserved in child processes"), so the child's
# Python installs its KeyboardInterrupt handler whatever this process ignores. CI #356's Windows
# job showed it: a run started inside sigint_as_launched(ignored=True) ran its test.
IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY = pytest.mark.skipif(
    sys.platform == 'win32',
    reason='a Windows child inherits no ignored signal (the C runtime starts it at the defaults)',
)

# Each test it marks runs twice: once with SIGINT at its default where the test starts its child,
# and once with SIGINT ignored there, as under a shell's ``cmd &`` without job control (POSIX
# ignores SIGINT and SIGQUIT for such a command, and every process it starts inherits that). The
# ignored case is POSIX only: on Windows its child would start at the default anyway, so the case
# would pass without testing anything.
LAUNCHER_SIGINT = pytest.mark.parametrize(
    'launcher_ignores_sigint',
    [
        pytest.param(False, id='sigint-default'),
        pytest.param(True, id='sigint-ignored', marks=IGNORED_SIGNALS_REACH_A_CHILD_ON_POSIX_ONLY),
    ],
)


@contextlib.contextmanager
def preserved_signal_handlers() -> Generator[dict[int, SignalHandler]]:
    """Put back each of ``ISOLATED_SIGNAL_NAMES``' handlers (where the platform has it) on exit.

    Yields:
        The saved handlers, by signal number.

    """
    saved_handlers: dict[int, SignalHandler] = {
        getattr(signal, name): signal.getsignal(getattr(signal, name))
        for name in ISOLATED_SIGNAL_NAMES
        if hasattr(signal, name)
    }
    try:
        yield saved_handlers
    finally:
        for signal_number, handler in saved_handlers.items():
            # None: a handler not set from Python; it cannot be put back, so leave it alone
            if handler is not None:
                signal.signal(signal_number, handler)


@contextlib.contextmanager
def sigint_as_launched(*, ignored: bool) -> Generator[None]:
    """Hold SIGINT ignored in this process for the block (when ``ignored``), then put it back.

    A child started in the block inherits SIGINT as a run launched with ``cmd &`` passes it on.
    Only around the start: this process (an xdist worker) keeps its own Ctrl-C otherwise.

    Args:
        ignored: True to ignore SIGINT in the block; False leaves it as it is.

    Yields:
        Nothing.

    """
    if not ignored:
        yield
        return
    handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        # None: a handler not set from Python cannot be put back (preserved_signal_handlers)
        if handler is not None:
            signal.signal(signal.SIGINT, handler)
