"""Who's connected, and stopping the models once nobody is, or nobody ever was."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from glitchygames_ai_service.settings import UNCLAIMED_MODELS_SECONDS

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

LOG = logging.getLogger(__name__)


class SessionTracker:
    """Counts live game sessions, and stops the models when no session holds them.

    Two things start the one pending shutdown. The last session closing, after a grace period that
    keeps a quick relaunch from reloading a model; a crashed game's socket closes like any other, so
    a crash can't leave the models holding memory. And the models becoming ready with no session
    opening within ``unclaimed_seconds``: a game that quit while its launch of the service was under
    way never connects, and without this the models would stay loaded for good. The window starts
    at readiness, so a slow first load doesn't count. A session opening cancels either.
    """

    def __init__(
        self,
        *,
        grace_seconds: float,
        on_last_session_gone: Callable[[], Awaitable[None]],
        unclaimed_seconds: float = UNCLAIMED_MODELS_SECONDS,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        """Start with no sessions.

        Args:
            grace_seconds: How long after the last session closes to shut down.
            on_last_session_gone: What shutting down does.
            unclaimed_seconds: How long after the models are ready, with no session opened, to
                shut down.
            sleep: How the waits wait, for tests to drive time by hand; None is ``asyncio.sleep``.

        """
        self.grace_seconds = grace_seconds
        self.unclaimed_seconds = unclaimed_seconds
        self.on_last_session_gone = on_last_session_gone
        self.sleep = asyncio.sleep if sleep is None else sleep
        self.count = 0
        self.shutdown_task: asyncio.Task[None] | None = None
        # Set once the wait is over and the shutdown itself runs, which nothing may cancel
        self._shutting_down = False

    def opened(self) -> None:
        """Record a new session, cancelling any pending shutdown."""
        self.count += 1
        self._cancel_pending()

    def closed(self) -> None:
        """Record a closed session, and schedule the shutdown if it was the last."""
        self.count -= 1
        if self.count == 0:
            self._schedule(seconds=self.grace_seconds, reason='The last session closed')

    def models_ready(self) -> None:
        """Note that the models have become ready: no session within the window stops them."""
        if self.count == 0 and not self._is_pending():
            self._schedule(
                seconds=self.unclaimed_seconds,
                reason='No session opened since the models were ready',
            )

    def models_gone(self) -> None:
        """Note that the models stopped by themselves: a pending wait has nothing left to stop."""
        self._cancel_pending()

    def close(self) -> None:
        """Cancel any pending shutdown, as the service itself ends."""
        self._cancel_pending()

    async def watch_readiness(
        self, *, models_are_ready: Callable[[], Awaitable[bool]], poll_seconds: float
    ) -> None:
        """Tell the tracker when the models become ready or stop, for as long as it runs.

        A start after an unload is a new not-ready to ready change, so it arms the window again.

        Args:
            models_are_ready: Asks whether the models answer now.
            poll_seconds: How long to wait between two asks.

        """
        was_ready = False
        while True:
            ready = await models_are_ready()
            if ready and not was_ready:
                self.models_ready()
            elif was_ready and not ready:
                self.models_gone()
            was_ready = ready
            await self.sleep(poll_seconds)

    def _is_pending(self) -> bool:
        """Say whether a wait or a shutdown is under way."""
        return self.shutdown_task is not None and not self.shutdown_task.done()

    def _cancel_pending(self) -> None:
        """Cancel the wait before a shutdown. A shutdown already running is left to finish."""
        if self.shutdown_task is not None and not self._shutting_down:
            self.shutdown_task.cancel()
            self.shutdown_task = None

    def _schedule(self, *, seconds: float, reason: str) -> None:
        """Shut down after a wait, unless something cancels it first."""
        self._shutting_down = False
        self.shutdown_task = asyncio.create_task(
            self._shut_down_after(seconds=seconds, reason=reason)
        )

    async def _shut_down_after(self, *, seconds: float, reason: str) -> None:
        """Wait, then shut down."""
        await self.sleep(seconds)
        self._shutting_down = True
        LOG.info('%s, %s s: stopping the models', reason, seconds)
        await self.on_last_session_gone()
