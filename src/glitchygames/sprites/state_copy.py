"""A copy of an animated sprite's animation state, to put back when a step fails halfway.

``AnimatedSprite.copy_animation_state`` takes it and ``AnimatedSprite.put_animation_state_back``
restores it (Bitmappy's undo and redo hold one while a step runs, the owner, 2026-12-27:
bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md). It holds every
frame's pixels, duration and explicit hitbox, the frame lists themselves (a film strip shares the
sprite's list objects, so a restore refills each list in place), the animation names and order,
each animation's loop flag and frame interval, the transitions and the current animation and frame.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class FrameStateCopy(BaseModel):
    """One frame's state: the frame object, and what a step can change in it."""

    # Fields hold live objects and big pixel lists: nothing is validated or copied again
    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    frame: Any
    pixels: Any
    duration: float
    hitbox: Any


class AnimationStateCopy(BaseModel):
    """One animation's state: its name, its frame list object and its frames' state."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    frame_list: Any
    frames: tuple[FrameStateCopy, ...]


class AnimatedSpriteStateCopy(BaseModel):
    """The animation state of an animated sprite, as it was when copied."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    animations: tuple[AnimationStateCopy, ...]
    animation_order: Any
    loop_flags: Any
    frame_intervals: Any
    animations_without_frame_index: Any
    transition_data: Any
    unchosen_animation_name: str | None
    current_animation: str
    current_frame: int
