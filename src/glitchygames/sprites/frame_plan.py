"""A frame's load plan: what the text says about it, before any surface is built.

A sprite load has two halves (plans/2026-12-28-persistent-sprite-compile-cache.md, build step 1):

1. *Text to plan*: parse and check the TOML, normalize each block's pixel rows, look up each
   pixel's color and decide its tuple shape. Everything that needs the TOML, and nothing that
   needs pygame's surfaces. ``AnimatedSprite._plan_toml_frame`` and
   ``AnimatedSprite._plan_static_sprite`` make a ``FramePlan`` per frame.
2. *Plan to frames*: build each frame's image (one array write, ``pixel_utils.create_alpha_surface``
   or ``create_indexed_surface``) and its ``SpriteFrame``. ``frame_from_plan`` is the one place a
   loaded frame is made, so whatever a later layer hands it (a plan read back from disk, for one)
   builds the frame exactly as a fresh load does.

A plan holds no surface. Its pixels are the tuples the frame will keep (one per color, shared by
every pixel of it), so they are not validated or copied here (``SkipValidation``).
"""

from __future__ import annotations

import pygame
from pydantic import BaseModel, ConfigDict, SkipValidation

from .frame import SpriteFrame
from .pixel_utils import create_alpha_surface, create_indexed_surface


class FramePlan(BaseModel):
    """What the text says about one frame: its rows, size, pixels, duration and hitbox.

    Attributes:
        rows: The frame's normalized rows, one glyph per pixel, every row ``width`` long.
        kept_rows: The rows a save may write back (``SpriteFrame.loaded_pixel_rows``), or None
            when the load repaired them.
        width: The frame's width in pixels.
        height: The frame's height in pixels.
        needs_alpha: Whether a pixel has an alpha below 255, so the frame's image is per-pixel
            alpha rather than opaque.
        pixels: The frame's pixels, RGBA when ``needs_alpha`` and RGB otherwise.
        duration: How long the frame shows, in seconds, exactly the number the file wrote (an int
            stays an int: a plain ``float`` field would turn ``frame_interval = 1`` into ``1.0``,
            and a save would write that back). ``int | float`` is exact-type in pydantic's smart
            mode, so it stays validated.
        hitbox: The frame's own hitbox, or None.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    rows: tuple[str, ...]
    kept_rows: tuple[str, ...] | None
    width: int
    height: int
    needs_alpha: bool
    pixels: SkipValidation[list[tuple[int, ...]]]
    duration: int | float
    hitbox: pygame.Rect | None


def frame_from_plan(*, plan: FramePlan, color_map: dict[str, tuple[int, ...]]) -> SpriteFrame:
    """Build a loaded frame from its plan: its image, then the frame that holds it.

    Args:
        plan: What the text said about the frame.
        color_map: Glyph to color, as the plan's pixels were looked up in it.

    Returns:
        The frame, with its pixels and the rows a save may write back.

    """
    rows = list(plan.rows)
    if plan.needs_alpha:
        surface = create_alpha_surface(plan.width, plan.height, rows, color_map)
    else:
        surface = create_indexed_surface(plan.width, plan.height, rows, color_map)
    frame = SpriteFrame(surface, duration=plan.duration, hitbox=plan.hitbox)
    frame.loaded_pixel_rows = plan.kept_rows
    frame.pixels = plan.pixels
    return frame
