"""A copy of the editor state an undo or redo step can change (the owner, 2026-12-27).

``UndoRedoManager.guard_steps_with`` holds one while a step runs and puts it back when the step
fails, so a step that fails halfway changes nothing
(bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md). It holds the animated
sprite's animation state (``AnimatedSprite.copy_animation_state``: every frame's pixels, duration
and hitbox, the frame lists, the animation names and order, flags, intervals and transitions),
the animation and frame shown on the canvas and the one the editor has selected. It does not hold
the film strip widgets (a strip's own layout is redrawn from the sprite afterwards), a
controller's selection, or the onion skin marks.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class EditorStateCopy(BaseModel):
    """The editor state a step can change, as it was before the step."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    # The sprite on the canvas then (a step never swaps it, but a load could)
    sprite: Any
    sprite_state: Any
    canvas_animation: str
    canvas_frame: int
    selected_animation: str
    selected_frame: int
