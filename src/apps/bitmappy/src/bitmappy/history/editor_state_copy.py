"""A copy of the editor state an undo or redo step can change (the owner, 2026-12-27).

``UndoRedoManager.guard_steps_with`` holds one while a step runs and puts it back when the step
fails, so a step that fails halfway changes nothing
(bugs/2026-12-27-a-failed-undo-step-blocked-the-history-behind-it.md). It holds:

- the animated sprite's animation state (``AnimatedSprite.copy_animation_state``: every frame's
  pixels, duration and hitbox, the frame lists, the animation names and order, flags, intervals
  and transitions),
- the animation and frame shown on the canvas and the one the editor has selected,
- every controller's mode state (mode, a position for each mode, the history; the controller
  position and mode commands change them) and every controller's selection,
- the onion skin marks (``OnionSkinningManager.capture_state``).

The film strips are not copied: after the sprite is put back they are rebuilt from it, as a load
or a frame add builds them (``FilmStripCoordinator.on_sprite_loaded``).
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, SkipValidation

from bitmappy.controllers.modes import ControllerModeState
from bitmappy.controllers.selection import ControllerSelection, ControllerSelectionState
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.state_copy import AnimatedSpriteStateCopy


class EditorStateCopy(BaseModel):
    """The editor state a step can change, as it was before the step."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    # The sprite on the canvas then (a step never swaps it, but a load could)
    sprite: AnimatedSprite
    sprite_state: AnimatedSpriteStateCopy
    canvas_animation: str
    canvas_frame: int
    selected_animation: str
    selected_frame: int
    controller_modes: SkipValidation[dict[int, ControllerModeState]]
    # Each controller's selection and what ``ControllerSelection.copy_state`` copied
    controller_selections: SkipValidation[
        dict[int, tuple[ControllerSelection, tuple[ControllerSelectionState, object | None]]]
    ]
    # Puts the onion skin marks back
    put_onion_marks_back: Callable[[], None]
