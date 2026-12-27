"""A mixer channel caught with pygame's end callback pending, on the real mixer.

pygame's callback waits for the GIL (bugs/2026-11-25-live-sounds-restart-mid-chunk.md), so holding
the GIL until the channel reads idle keeps the callback from running, however fast or slow the
mixer or the machine is. Nothing here asks for a chunk to end at a time: the wait is on the channel,
bounded by ``WAIT_SECONDS`` (the shared hang backstop) only so that a broken mixer fails, saying
it hung, instead of hanging. It spins, not ``wait_until``: that one's sleeps
give up the GIL.
"""

from __future__ import annotations

import contextlib
import sys
from typing import TYPE_CHECKING

from glitchygames import clock
from tests.wait_for_work import WAIT_SECONDS

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    import pygame

# How many times a test stages a chunk behind pygame's end callback before it fails. pygame-ce
# 2.5.8's callback reads the queue slot after the channel reads idle, so a mixer thread preempted
# in between promotes the chunk the test queued (bugs/2026-12-27-stranded-chunk-staging-race.md).
# A real machine hits that window rarely and independently each time: five attempts fail only
# where the window is hit every time, which is a broken staging, not a slow machine.
MAXIMUM_STAGING_ATTEMPTS = 5

# Never asked for the GIL within a test
HELD_SWITCH_INTERVAL_SECONDS = 100.0
# Longer than a thread already waiting for the GIL at the old interval (5 ms) waits to ask for it
OLD_REQUEST_SECONDS = 0.02


@contextlib.contextmanager
def gil_held() -> Generator[None]:
    """Give the GIL up only where a call does (``Channel.unpause``, ``stop``, ``play``)."""
    previous_interval = sys.getswitchinterval()
    sys.setswitchinterval(HELD_SWITCH_INTERVAL_SECONDS)
    try:
        started = clock.raw_counter_seconds()
        while clock.raw_counter_seconds() - started < OLD_REQUEST_SECONDS:
            pass
        yield
    finally:
        sys.setswitchinterval(previous_interval)


class StagingError(RuntimeError):
    """A chunk could not be staged behind pygame's end callback within the attempts allowed."""


def landed_on_the_nothing_queued_side(
    *, named: Sequence[object], playing: object, chunk: object
) -> bool:
    """Whether the end callback decided "nothing queued" before the test queued its chunk.

    The table then names the chunk in the queue slot and nothing in the playing slot. The other
    side, the playing slot naming the chunk, is the callback having promoted it: its read of the
    queue slot came after the test's ``queue`` call.

    Returns:
        True when the table names only ``chunk``, in the queue slot.
    """
    return len(named) == 1 and named[0] is chunk and playing is None


def stage_until_observed(*, stage_once: Callable[[], bool], undo: Callable[[], None]) -> int:
    """Stage until ``stage_once`` reports it observed the staged state, bounded by attempts.

    Success is only ever what ``stage_once`` observed: it returns whether the table showed the
    staged state (``landed_on_the_nothing_queued_side``). Each miss is undone before the next try.

    Returns:
        The number of the attempt that landed, from 1.

    Raises:
        StagingError: When no attempt landed within ``MAXIMUM_STAGING_ATTEMPTS``.
    """
    for attempt in range(1, MAXIMUM_STAGING_ATTEMPTS + 1):
        if stage_once():
            return attempt
        undo()
    message = (
        f"the staged state was never observed in {MAXIMUM_STAGING_ATTEMPTS} attempts: pygame's "
        'end callback promoted the queued chunk every time'
    )
    raise StagingError(message)


def undo_a_promoted_stage[ChunkT](
    *, channel: pygame.mixer.Channel, held_chunks: list[ChunkT], chunk: ChunkT
) -> None:
    """Undo a staging the callback promoted: stop the channel and release the chunk.

    The stop runs the callback, which clears the playing slot; the chunk leaves the stream's held
    list so the next attempt starts from a channel naming nothing.
    """
    channel.stop()
    held_chunks[:] = [held for held in held_chunks if held is not chunk]


def spin_until(condition: Callable[[], bool]) -> None:
    """Wait for a condition without giving up the GIL.

    Raises:
        TimeoutError: After ``WAIT_SECONDS``, saying the mixer hung.
    """
    started = clock.raw_counter_seconds()
    while not condition():
        if clock.raw_counter_seconds() - started > WAIT_SECONDS:
            message = f'hung: the mixer never got there within {WAIT_SECONDS} s'
            raise TimeoutError(message)


def until_idle_with_a_chunk_queued(
    channel: pygame.mixer.Channel, *, keep_queued: Callable[[], object]
) -> None:
    """Under ``gil_held``: wait until the channel reads idle with a queued chunk about to start.

    A machine that stalled before the GIL was held may have played the queue out: ``keep_queued``
    (the stream's ``update``) is then called until the channel is playing with a chunk queued.
    """

    def _is_pending() -> bool:
        if channel.get_queue() is None or channel.get_sound() is None:
            keep_queued()
        return not channel.get_busy() and None not in {channel.get_sound(), channel.get_queue()}

    spin_until(_is_pending)
