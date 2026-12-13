"""One wait for work a real thread does: ordered by the work's result, a deadline only a backstop.

A test that waits for another thread's work waits for the work's own result (a state, a file, a
request seen). The deadline is only a hang backstop, so running out says "hung" and is never a
wrong result: it is long, as a loaded machine starts a real child or thread slowly
(bugs/2026-12-11-ai-link-stop-reported-stopped-with-its-thread-alive.md: 10 s ran out at load 140).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest

from glitchygames import clock

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable

WAIT_SECONDS = 60.0
POLL_SECONDS = 0.01


def wait_until(
    condition: Callable[[], object],
    *,
    what: str | Callable[[], str] = 'the condition',
    seconds: float = WAIT_SECONDS,
) -> None:
    """Wait for a condition another thread's work will make true; fail as hung after ``seconds``.

    Args:
        condition: Called until it returns something true.
        what: What the work was expected to do, for the failure message (or a function giving it,
            called only when the wait ran out).
        seconds: The hang backstop.

    """
    deadline = clock.raw_counter_seconds() + seconds
    while clock.raw_counter_seconds() < deadline:
        if condition():
            return
        clock.raw_sleep(POLL_SECONDS)
    described = what if isinstance(what, str) else what()
    pytest.fail(f'hung: {described} did not happen within {seconds} s')


def wait_for_exit(
    *,
    child: subprocess.Popen[str] | subprocess.Popen[bytes],
    what: str = 'the child ending',
    seconds: float = WAIT_SECONDS,
) -> int:
    """Wait for a child to end (and be reaped); fail as hung after ``seconds``.

    Args:
        child: The running child.
        what: What the child was expected to do, for the failure message.
        seconds: The hang backstop.

    Returns:
        The child's exit status.

    """
    wait_until(lambda: child.poll() is not None, what=what, seconds=seconds)
    return child.returncode


def wait_at_barrier(
    *,
    barrier: threading.Barrier,
    what: str,
    seconds: float = WAIT_SECONDS,
    failures: list[str] | None = None,
) -> None:
    """Wait at a barrier for the other parties; fail as hung, not as a broken barrier.

    Args:
        barrier: The barrier the parties meet at.
        what: What the other parties were expected to do, for the failure message.
        seconds: The hang backstop.
        failures: Where to record the failure message. Pass it from a worker thread: there
            ``pytest.fail`` ends only that thread, so the caller must carry the failure to the
            main thread (assert the list is empty before the result's own assertions).

    """
    try:
        barrier.wait(timeout=seconds)
    except threading.BrokenBarrierError:
        message = f'hung: {what} did not happen within {seconds} s'
        if failures is not None:
            failures.append(message)
        pytest.fail(message)
