"""The one rule the engine marks a sprite dirty by: raise 0 to 1, never lower 2.

pygame's ``LayeredDirty`` reads a sprite's ``dirty``: 0 draws it only where something else is
redrawn, 1 redraws it once (the group puts it back to 0 after the draw), and 2 redraws it every
frame (a sprite pinned there by its game, for example one moved by setting its ``rect``, which
marks nothing). Writing ``dirty = 1`` to a pinned sprite unpins it: after one draw it is clean,
and its next move leaves its old pixels on screen
(bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md). So every engine path
that marks a sprite for a redraw (a frame or look change, a tween step, world positioning, a
forced redraw of a scene) calls ``mark_dirty_for_redraw``, the same rule pygame's own ``visible``
setter follows. Code choosing a sprite's mode on purpose (pinning, or a widget unpinning itself)
writes ``dirty`` directly.
"""

from __future__ import annotations

from typing import Protocol

# Drawn only where something else is redrawn
DIRTY_CLEAN = 0
# Redrawn on the next draw, then clean again
DIRTY_REDRAW_ONCE = 1
# Redrawn on every draw (pinned)
DIRTY_ALWAYS_REDRAW = 2


class HasDirtyMark(Protocol):
    """Anything ``LayeredDirty`` draws: it carries a ``dirty`` mark."""

    dirty: int


def mark_dirty_for_redraw(sprite: HasDirtyMark) -> None:
    """Mark a sprite to be redrawn on the next draw, keeping one pinned at dirty 2 pinned.

    Args:
        sprite: The sprite: a clean one is marked dirty 1; one already marked keeps its mark.

    """
    if sprite.dirty == DIRTY_CLEAN:
        sprite.dirty = DIRTY_REDRAW_ONCE
