"""The one answer every Bitmappy drop target gives to a dropped file.

A drop carries no position, so the editor asks its targets one after another (each film strip,
then the canvas), and each answers one of three things:

- ``TAKEN``: the file is this target's and it was used. The drop is over.
- ``REFUSED``: the file is this target's (the drop landed on it) but it will not take it: a file
  of a kind it does not take, a picture it cannot read, a frame that is gone. The drop is over
  too, and the player is told why through the editor's notice box. No other target is asked: a
  refused drop handled by a second target was handled twice, or by one that is not under the
  pointer.
- ``NOT_MINE``: the drop did not land on this target. The next one is asked.

Only ``NOT_MINE`` passes the drop on. Before this rule a target answered a bool, and a refusal
and "not mine" were both False: a file of a kind the target did not take was ignored without a
word, and a picture a film strip could not read went on to the canvas
(bugs/2026-12-27-bitmappy-drops-that-are-not-taken-say-why.md).
"""

from __future__ import annotations

from enum import Enum, auto
from pathlib import Path

from pydantic import BaseModel, ConfigDict

# What each target takes, in the words of its refusal. The one list of picture formats of the
# whole editor: the film strips, the canvas (a drop, Load, --file) and the refusals read it, and
# every picture is read by pygame's image loader.
PICTURE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.bmp', '.gif')
CANVAS_EXTENSIONS = ('.toml', *PICTURE_EXTENSIONS)


class DropOutcome(Enum):
    """What a drop target did with a dropped file."""

    TAKEN = auto()
    REFUSED = auto()
    NOT_MINE = auto()


class DropAnswer(BaseModel):
    """A drop target's answer: its outcome, and for a refusal why.

    A refusal carries either a ``reason`` (shown as "Drop not taken: reason (file)") or the
    ``error`` that stopped a load (shown by the canvas's one reporter of a failed load).
    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    outcome: DropOutcome
    reason: str = ''
    error: Exception | None = None

    @property
    def ends_the_drop(self) -> bool:
        """Whether no other target is asked: the file was taken or refused.

        Returns:
            bool: False only for ``NOT_MINE``.

        """
        return self.outcome is not DropOutcome.NOT_MINE


def taken() -> DropAnswer:
    """Answer that the file was used.

    Returns:
        DropAnswer: ``TAKEN``.

    """
    return DropAnswer(outcome=DropOutcome.TAKEN)


def not_mine() -> DropAnswer:
    """Answer that the drop did not land on this target.

    Returns:
        DropAnswer: ``NOT_MINE``.

    """
    return DropAnswer(outcome=DropOutcome.NOT_MINE)


def refused(*, reason: str = '', error: Exception | None = None) -> DropAnswer:
    """Answer that the drop landed here and the file will not be taken.

    Args:
        reason: Why, in words for the player (when no ``error`` says it).
        error: The failure that stopped a load, when there is one.

    Returns:
        DropAnswer: ``REFUSED``.

    """
    return DropAnswer(outcome=DropOutcome.REFUSED, reason=reason, error=error)


def refusal_of_a_kind(
    *, target: str, takes: str, extensions: tuple[str, ...], file: str
) -> DropAnswer:
    """Refuse a file of a kind the target does not take, saying what it does take.

    Args:
        target: The target in the player's words ("a film strip").
        takes: What it takes in the player's words ("pictures").
        extensions: The file endings it takes.
        file: The dropped file.

    Returns:
        DropAnswer: ``REFUSED``, with the reason.

    """
    return refused(
        reason=f'{target} takes {takes} ({", ".join(extensions)}), not {Path(file).name}'
    )
