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
    """Counts what uses the models, and stops them when nothing does.

    Two kinds of claim: live game sessions (WebSocket) and requests in flight (REST: a client such
    as ``glitchygames-server`` never opens a session). While any claim is held, no shutdown is
    pending or fires. When the last claim ends, one wait starts, and when it ends the models stop:

    - After the last session closed: ``grace_seconds``, so a quick relaunch doesn't reload a model.
      A request still in flight when the last session closes holds the models, and the grace starts
      when that request ends: the game has gone, so the models are owed only the grace, not the
      longer window. A crashed game's socket closes like any other, so a crash can't leave the
      models holding memory.
    - After the models were ready with no claim at all: ``unclaimed_seconds``. A game that quit
      while its launch of the service was under way never connects, and without this the models
      would stay loaded. The window starts at readiness, so a slow first load doesn't count, and
      again when the last request ends, so it means no session and no request for that long.

    Invariant: at most one wait is pending, by construction (``_schedule`` cancels the one before).
    Once the wait is over and the stop script runs, nothing cancels or doubles it.
    """

    def __init__(
        self,
        *,
        grace_seconds: float,
        on_last_session_gone: Callable[[], Awaitable[None]],
        unclaimed_seconds: float = UNCLAIMED_MODELS_SECONDS,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        """Start with no claims.

        Args:
            grace_seconds: How long after the last claim ends, a session's last, to shut down.
            on_last_session_gone: What shutting down does.
            unclaimed_seconds: How long after the models are ready, or after the last request of a
                client with no session ends, to shut down.
            sleep: How the waits wait, for tests to drive time by hand; None is ``asyncio.sleep``.

        """
        self.grace_seconds = grace_seconds
        self.unclaimed_seconds = unclaimed_seconds
        self.on_last_session_gone = on_last_session_gone
        self.sleep = asyncio.sleep if sleep is None else sleep
        self.count = 0
        self.requests = 0
        self.shutdown_task: asyncio.Task[None] | None = None
        # Set once the wait is over and the shutdown itself runs, which nothing may cancel
        self._shutting_down = False
        # A session closed since the last window started, so the next wait is the grace
        self._a_session_has_closed = False

    def opened(self) -> None:
        """Record a new session, cancelling any pending shutdown."""
        self.count += 1
        self._cancel_pending()

    def closed(self) -> None:
        """Record a closed session, and schedule the shutdown if nothing else holds the models."""
        self.count -= 1
        self._a_session_has_closed = True
        self._schedule_if_unclaimed()

    def request_started(self) -> None:
        """Record a request in flight, cancelling any pending shutdown."""
        self.requests += 1
        self._cancel_pending()

    def request_ended(self) -> None:
        """Record a finished request, and schedule the shutdown if it was the last claim."""
        self.requests -= 1
        self._schedule_if_unclaimed()

    def models_ready(self) -> None:
        """Note that the models are ready: with no claim and no wait pending, the window starts."""
        if self._is_unclaimed() and not self._is_pending():
            self._a_session_has_closed = False
            self._schedule_if_unclaimed()

    def models_gone(self) -> None:
        """Note that the models stopped by themselves: a pending wait has nothing left to stop."""
        self._cancel_pending()

    def close(self) -> None:
        """Cancel any pending shutdown, as the service itself ends."""
        self._cancel_pending()

    async def watch_readiness(
        self, *, models_are_ready: Callable[[], Awaitable[bool]], poll_seconds: float
    ) -> None:
        """Tell the tracker whether the models are ready, for as long as it runs.

        Checked at every poll, not only on a change: models a failed stop left running start a new
        window once the wait is over, and a start after an unload starts one too.

        Args:
            models_are_ready: Asks whether the models answer now.
            poll_seconds: How long to wait between two asks.

        """
        while True:
            try:
                ready = await models_are_ready()
            except Exception:
                # One failed check must not end the watch: the window would never start again
                LOG.exception("The AI service's readiness check failed")
            else:
                if ready:
                    self.models_ready()
                else:
                    self.models_gone()
            await self.sleep(poll_seconds)

    def _is_unclaimed(self) -> bool:
        """Say whether nothing uses the models."""
        return self.count == 0 and self.requests == 0

    def _is_pending(self) -> bool:
        """Say whether a wait or a shutdown is under way."""
        return self.shutdown_task is not None and not self.shutdown_task.done()

    def _cancel_pending(self) -> None:
        """Cancel the wait before a shutdown. A shutdown already running is left to finish."""
        if self.shutdown_task is not None and not self._shutting_down:
            self.shutdown_task.cancel()
            self.shutdown_task = None

    def _schedule_if_unclaimed(self) -> None:
        """Start the wait that follows the last claim ending: the grace, or the window."""
        if not self._is_unclaimed():
            return
        if self._a_session_has_closed:
            self._schedule(seconds=self.grace_seconds, reason='The last session closed')
        else:
            self._schedule(
                seconds=self.unclaimed_seconds, reason='Nothing has used the models since ready'
            )

    def _schedule(self, *, seconds: float, reason: str) -> None:
        """Shut down after a wait, unless something cancels it first: the one pending wait."""
        if self._shutting_down and self._is_pending():
            # The stop script is running: a second wait would stop the models twice
            return
        self._cancel_pending()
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
