"""Work the page starts without waiting for it: kept until it ends, and its failure logged.

A task nobody awaits drops its exception: asyncio reports it only when the task is collected
("Task exception was never retrieved"), and the page's log never shows it. A failed file open was
silent that way (bugs/2026-12-13-browser-failed-file-open-is-silent.md). Every task browser/ starts
goes through ``start_in_background`` (guarded by tests/test_browser_tasks.py), which holds it until
it ends (the event loop holds tasks only weakly, so one nobody holds can be collected mid-run) and
logs its exception, with the traceback, on ``game.browser``. A failure the work expects (a file
that cannot be read, a write-back IndexedDB refuses) is the work's own to report; this catches the
rest.

It runs only in the browser; every bundle ships it (scripts/build_browser_bundle.py's
``BROWSER_MODULES``).
"""

import asyncio
import functools
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Coroutine

LOG = logging.getLogger('game.browser')


def start_in_background[Result](
    *,
    work: Coroutine[object, object, Result],
    description: str,
    keep_in: set[asyncio.Task[Result]],
) -> asyncio.Task[Result]:
    """Run ``work`` as a task nobody awaits: held in ``keep_in`` until it ends, its failure logged.

    Args:
        work: The coroutine to run.
        description: What it does, for the log (``'Opening sprite.toml'``: "... failed").
        keep_in: The caller's set of its tasks in flight; the task leaves it when it ends.

    Returns:
        The task.
    """
    task = asyncio.ensure_future(work)
    keep_in.add(task)
    task.add_done_callback(keep_in.discard)
    task.add_done_callback(functools.partial(_log_failure, description=description))
    return task


def _log_failure(task: asyncio.Task[object], *, description: str) -> None:
    """Log the ended task's exception, if it raised (reading it tells asyncio it was seen).

    A cancelled task is not a failure. Nor is KeyboardInterrupt or SystemExit: the event loop
    raises those out of itself as the program stops, so they are already seen.
    """
    if task.cancelled():
        return
    error = task.exception()
    if isinstance(error, Exception):
        LOG.error('%s failed', description, exc_info=error)
