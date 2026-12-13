"""Who's connected, and stopping the models once nobody is, or nobody ever was."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from glitchygames_ai_service.schemas import ModelState
from glitchygames_ai_service.settings import LOADING_CAP_SECONDS, UNCLAIMED_MODELS_SECONDS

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
    - After the models settled with no claim at all: ``unclaimed_seconds``. A game that quit
      while its launch of the service was under way never connects, and without this the models
      would stay loaded. The window starts once the set has settled (some model answers, none is
      loading), so a slow first load doesn't count; a set that stays unsettled for
      ``LOADING_CAP_SECONDS`` is taken as settled, so a model that never finishes cannot keep the
      rest from being stopped. It starts again when the last request ends, so it means no session
      and no request for that long.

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
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        """Start with no claims.

        Args:
            grace_seconds: How long after the last claim ends, a session's last, to shut down.
            on_last_session_gone: What shutting down does.
            unclaimed_seconds: How long after the models are ready, or after the last request of a
                client with no session ends, to shut down.
            sleep: How the waits wait, for tests to drive time by hand; None is ``asyncio.sleep``.
            monotonic: The clock the loading cap is measured on; None is ``time.monotonic``.

        """
        self.grace_seconds = grace_seconds
        self.unclaimed_seconds = unclaimed_seconds
        self.on_last_session_gone = on_last_session_gone
        self.sleep = asyncio.sleep if sleep is None else sleep
        self.monotonic = time.monotonic if monotonic is None else monotonic
        self.count = 0
        self.requests = 0
        self.shutdown_task: asyncio.Task[None] | None = None
        # Set once the wait is over and the shutdown itself runs, which nothing may cancel
        self._shutting_down = False
        # A session closed since the last window started, so the next wait is the grace
        self._a_session_has_closed = False

    def opened(self) -> None:
        """Record a new session, cancelling any pending shutdown."""
        self._begin_claim()
        self.count += 1

    def closed(self) -> None:
        """Record a closed session, and schedule the shutdown if nothing else holds the models."""
        self.count -= 1
        self._a_session_has_closed = True
        self._schedule_if_unclaimed()

    def request_started(self) -> None:
        """Record a request in flight, cancelling any pending shutdown."""
        self._begin_claim()
        self.requests += 1

    def request_ended(self) -> None:
        """Record a finished request, and schedule the shutdown if it was the last claim."""
        self.requests -= 1
        self._schedule_if_unclaimed()

    def apply_models_state(self, *, state: ModelState) -> None:
        """Take what the readiness check found, as a whole.

        Readiness only ever arms a wait, and only "nothing left to stop" disarms one; a claim
        cancels one too, but that is not a reading of the models. Without this the wait would
        follow every blip of a health check: a model that answers late once turns a pending grace
        into the longer window, and a model that never loads keeps a wait from ever being set.

        Args:
            state: ``READY`` when the set has settled (some model answers and none is loading),
                ``STOPPED`` when every model is stopped, ``LOADING`` for anything between, which
                changes nothing.

        """
        if state is ModelState.READY:
            self.models_ready()
        elif state is ModelState.STOPPED:
            self.models_gone()

    def models_ready(self) -> None:
        """Note that models are up: with no claim and no wait pending, a new period's window starts.

        Models a failed stop left running are found here again, once their wait is over.
        """
        if self._is_unclaimed() and not self._is_pending():
            self._a_session_has_closed = False
            self._schedule_if_unclaimed()

    def models_gone(self) -> None:
        """Note that every model has stopped: a pending wait has nothing left to stop."""
        self._cancel_pending()

    def close(self) -> None:
        """Cancel any pending shutdown, as the service itself ends."""
        self._cancel_pending()

    async def watch_readiness(
        self,
        *,
        models_state: Callable[[], Awaitable[ModelState]],
        poll_seconds: float,
        settle_cap_seconds: float = LOADING_CAP_SECONDS,
    ) -> None:
        """Tell the tracker how the models are, for as long as it runs.

        Checked at every poll, not only on a change: models a failed stop left running start a new
        window once the wait is over, and a start after an unload starts one too.

        Args:
            models_state: Asks how the models are now (see ``apply_models_state``).
            poll_seconds: How long to wait between two asks.
            settle_cap_seconds: How long the models may stay unsettled (``LOADING`` at every ask,
                measured from the first, on the tracker's clock) before they are taken as settled.

        """
        unsettled_since: float | None = None
        capped = False
        while True:
            try:
                state = await models_state()
            except Exception:
                # One failed check must not end the watch: the window would never start again
                LOG.exception("The AI service's readiness check failed")
            else:
                if state is not ModelState.LOADING:
                    unsettled_since = None
                    capped = False
                else:
                    now = self.monotonic()
                    unsettled_since = now if unsettled_since is None else unsettled_since
                    if now - unsettled_since >= settle_cap_seconds:
                        if not capped:
                            # Once per stretch of loading, not at every poll that follows
                            LOG.warning(
                                'The AI models are still loading after %.0f s',
                                now - unsettled_since,
                            )
                            capped = True
                        state = ModelState.READY
                self.apply_models_state(state=state)
            await self.sleep(poll_seconds)

    def _begin_claim(self) -> None:
        """Cancel any pending wait, as a claim starts.

        A claim that starts when nothing was claimed begins a new period: a session that closed
        before it no longer decides the next wait.
        """
        if self._is_unclaimed():
            self._a_session_has_closed = False
        self._cancel_pending()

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
