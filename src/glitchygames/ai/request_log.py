"""What every AI sprite request records: its seed, and what a failed attempt logs.

Both Bitmappy's AI manager (a worker process answers its requests) and the sprite generation
service ask the local AI service for a sprite, and both need the same two things, so they share
this module:

- **Seeds.** A request's seed is drawn from the named stream ``AI_SEED_STREAM_NAME``
  (``glitchygames.randomness``), so ``--random-seed`` repeats the seeds a run sends. A retry's
  seed is derived from the request's first seed and the attempt number (``retry_seed``), never
  drawn, so one first seed fixes the whole chain of attempts. Every attempt sends its seed to the
  AI service (``seed`` in its chat request), which forwards it to the model server.
- **Failure logging.** ``log_failed_attempt`` is the one place a failed attempt (a reply that
  fails validation, an error or apology reply, a reply whose rows need repair, retries running
  out) is logged, at warning level so a player sees it by default: the request that was sent
  (every message and the parameters), the whole reply and the attempt's seed.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from glitchygames.randomness import random_stream

if TYPE_CHECKING:
    import logging

# The named random stream a request's first seed is drawn from
AI_SEED_STREAM_NAME = 'ai.sprite_request'

# Seeds are positive 31-bit integers: they fit the signed 32-bit seed of a model server
AI_SEED_BITS = 31
AI_SEED_MASK = (1 << AI_SEED_BITS) - 1

# Digest size of the retry seed hash
RETRY_SEED_DIGEST_BYTES = 8


def draw_request_seed() -> int:
    """Draw a new request's first seed from its named stream.

    Returns:
        A seed in ``[0, 2**31)``; the same sequence for the same ``--random-seed``.

    """
    return random_stream(AI_SEED_STREAM_NAME).getrandbits(AI_SEED_BITS)


def retry_seed(*, first_seed: int, attempt: int) -> int:
    """Derive an attempt's seed from the request's first seed.

    A BLAKE2b hash, so it is the same in every process (Python's ``hash()`` is salted).

    Args:
        first_seed: The seed drawn for the request's first attempt.
        attempt: The attempt number, 0 for the first (which uses ``first_seed`` itself).

    Returns:
        ``first_seed`` for attempt 0, otherwise a seed in ``[0, 2**31)``.

    """
    if attempt == 0:
        return first_seed
    digest = hashlib.blake2b(
        f'ai-retry:{first_seed}:{attempt}'.encode(), digest_size=RETRY_SEED_DIGEST_BYTES
    ).digest()
    return int.from_bytes(digest, byteorder='big') & AI_SEED_MASK


def describe_messages(messages: list[dict[str, Any]]) -> str:
    """Write a request's messages as text, every message whole.

    Args:
        messages: The chat messages sent.

    Returns:
        One block per message, headed by its role.

    """
    return '\n'.join(
        f'--- {message.get("role", "?")} ---\n{message.get("content", "")}' for message in messages
    )


class FailedAttempt(BaseModel):
    """One failed attempt: what was asked, what came back and the seed it used.

    Attributes:
        headline: The first line of the log record: what failed and why (for example 'AI response
            validation failed: Missing [colors] section').
        attempt: The attempt number, starting at 1, or None when the logger cannot know it.
        attempts_allowed: How many attempts the request may make in all, or None when unknown.
        messages: The messages sent for this attempt, or None to leave them out.
        messages_note: What the record says in place of the messages when there are none.
        reply: The reply received, whole, or None when none came.
        seed: The seed this attempt sent, when it sent one.
        parameters: The other request parameters (the model, the output limit).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    headline: str
    attempt: int | None = None
    attempts_allowed: int | None = None
    messages: list[dict[str, Any]] | None = None
    messages_note: str = '(not recorded)'
    reply: str | None = None
    seed: int | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


def log_failed_attempt(*, log: logging.Logger, failure: FailedAttempt) -> None:
    """Log one failed attempt, with the request, the whole reply and the seed (a warning).

    Args:
        log: The logger of the code that saw the failure.
        failure: The attempt that failed.

    """
    attempt_text = (
        f'{failure.attempt} of {failure.attempts_allowed}'
        if failure.attempt is not None and failure.attempts_allowed is not None
        else 'unknown'
    )
    log.warning(
        '%s\nattempt: %s\nseed: %s\nparameters: %s\nrequest:\n%s\nreply:\n%s',
        failure.headline,
        attempt_text,
        failure.seed,
        failure.parameters,
        describe_messages(failure.messages)
        if failure.messages is not None
        else failure.messages_note,
        failure.reply if failure.reply is not None else '(none)',
    )
