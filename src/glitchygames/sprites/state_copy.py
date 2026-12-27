"""A copy of an animated sprite's animation state, to put back when a step fails halfway.

``AnimatedSprite.copy_animation_state`` takes it and ``AnimatedSprite.put_animation_state_back``
restores it (Bitmappy's undo and redo hold one while a step runs, the owner, 2026-12-27:
bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md). It holds every
frame's pixels, duration and explicit hitbox, the frame lists themselves (a film strip shares the
sprite's list objects, so a restore refills each list in place), the animation names and order,
each animation's loop flag and frame interval, the transitions and the current animation and frame.

A frame is put back only when its pixels differ from the copy, so a frame the step left alone
keeps sharing a compiled sprite's pixels and surface (``SpriteFrame.is_sharing``). A frame with no
pixel list (its surface is all it has) is copied as a surface instead, and never has pixels read
off it.
"""

from __future__ import annotations

from typing import Any

import pygame
from pydantic import BaseModel, ConfigDict, SkipValidation

from .frame import SpriteFrame


class FrameStateCopy(BaseModel):
    """One frame's state: the frame object, and what a step can change in it."""

    # The fields hold live objects and big lists: they are not validated or copied again
    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    frame: SpriteFrame
    # The frame's pixel list, empty when the frame has none (then ``surface`` is its picture)
    pixels: SkipValidation[list[tuple[int, ...]]]
    surface: pygame.Surface | None
    duration: float
    hitbox: pygame.Rect | None


class AnimationStateCopy(BaseModel):
    """One animation's state: its name, its frame list object and its frames' state."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    name: str
    frame_list: SkipValidation[list[SpriteFrame]]
    frames: tuple[FrameStateCopy, ...]


class AnimatedSpriteStateCopy(BaseModel):
    """The animation state of an animated sprite, as it was when copied."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    animations: tuple[AnimationStateCopy, ...]
    animation_order: SkipValidation[list[str] | None]
    loop_flags: SkipValidation[dict[str, bool]]
    frame_intervals: SkipValidation[dict[str, float]]
    animations_without_frame_index: SkipValidation[set[str]]
    transition_data: SkipValidation[list[dict[str, Any]]]
    unchosen_animation_name: str | None
    current_animation: str
    current_frame: int
