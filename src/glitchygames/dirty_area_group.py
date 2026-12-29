"""The sprite group a scene draws: pygame's dirty-rect drawing, with a cap on a busy frame.

pygame's ``LayeredDirty.draw`` finds the screen area to redraw by merging, one dirty sprite at a
time, each sprite's rect and its previous rect into a list of pending rects (``collidelist``,
``union_ip``, ``del`` and an append per rect), so the step costs more than linearly in the dirty
sprites: with 30% of a scene's sprites moving it was 41% of a frame at 300 sprites, 57% at 1000
and 78% at 3000 (bugs/2026-12-28-dirty-rect-draw-covers-a-busy-frame-at-once.md). Past
``DIRTY_SPRITE_LIMIT`` dirty sprites a frame is covered by one rect instead: the bounding box of
every dirty sprite's rect and previous rect (and of any rect already pending, a removed sprite's),
clipped to the group's clip. The area is a superset of what pygame's merge covers, and everything
in it is cleared with the background and redrawn from the sprites, so the pixels are the same;
only more of them are redrawn, which on a busy frame is cheaper than the merge and is what the
present then flips (``Scene.rects``).

The limit is a count of dirty sprites, never a time: pygame's own switch between dirty-rect and
full-screen drawing is timed and was nondeterministic (BUGS.md #190,
``glitchygames.scenes.scene.pin_dirty_rect_drawing``). Nothing about the frame depends on how fast
the machine is. At or under the limit the area is exactly pygame's, so a quiet frame (every golden
replay's frames are far under it) returns the same rects as before.

Every scene's group is one of these (``Scene.all_sprites``).
"""

from __future__ import annotations

import math
from typing import Any, Final, Protocol

import pygame

# The most dirty sprites a frame covers with pygame's merge; one more and the frame is covered by
# one rect. Measured: bugs/2026-12-28-dirty-rect-draw-covers-a-busy-frame-at-once.md
DIRTY_SPRITE_LIMIT: Final = 75


class _DrawnSprite(Protocol):
    """What the dirty-area step reads of a sprite drawn by a ``LayeredDirty`` (never unplaced)."""

    dirty: int
    rect: pygame.Rect
    source_rect: pygame.Rect | None


class DirtyAreaGroup(pygame.sprite.LayeredDirty[Any]):
    """A ``LayeredDirty`` that covers a busy frame with one rect (see the module docstring).

    ``dirty_sprite_limit`` is an instance attribute so a test can lower it, or raise it to
    "never" (more sprites than a test makes), to compare the two ways of covering a frame.
    """

    dirty_sprite_limit: int = DIRTY_SPRITE_LIMIT

    def __init__(self, *sprites: Any, **kwargs: Any) -> None:
        """Make the group, drawing in dirty-rect mode however long a draw takes (BUGS.md #190).

        Args:
            *sprites: The sprites to start with.
            **kwargs: pygame's ``LayeredDirty`` options.

        """
        super().__init__(*sprites, **kwargs)
        self.set_timing_threshold(math.inf)

    def _find_dirty_area(self, *pygame_arguments: Any) -> None:
        """Put the rects to clear and redraw into the pending list (pygame's step, from draw).

        pygame's ``draw`` calls this with seven positional arguments, in this order: the clip (the
        group's, else the surface's), where each sprite was last drawn (``spritedict``), the Rect
        type, every sprite back to front, the pending rects (a removed sprite's; this step adds to
        them), their ``append`` and the marker for a sprite never drawn. They are taken as ``Any``
        and unpacked, not typed one by one with ``cast``, which is a call each frame.

        A quiet frame (at most ``dirty_sprite_limit`` dirty sprites, which every golden replay's
        frames are) is pygame's own loop, written out the way pygame writes it, with no call per
        sprite: a group of at most the limit's sprites cannot have more dirty ones, so it does not
        even count them. This step is the fixed cost a small scene pays for the busy frame's fix,
        so it makes no Python call of its own
        (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md).

        Args:
            *pygame_arguments: The seven arguments above.

        """
        clip, old_rects, rect_type, sprites, pending, pending_append, init_rect = pygame_arguments
        to_draw = sprites
        if len(sprites) > self.dirty_sprite_limit:
            to_draw = [sprite for sprite in sprites if sprite.dirty > 0]
            if len(to_draw) > self.dirty_sprite_limit:
                self._cover_with_one_rect(
                    clip=clip,
                    old_rects=old_rects,
                    dirty_sprites=to_draw,
                    pending=pending,
                    init_rect=init_rect,
                )
                return
        # pygame-ce's LayeredDirty._find_dirty_area (sprite.py), unchanged:
        # tests/scenes/test_dirty_rect_drawing.py compares its rects with pygame's own
        for sprite in to_draw:
            if sprite.dirty > 0:
                if sprite.source_rect:
                    union_rect = rect_type(sprite.rect.topleft, sprite.source_rect.size)
                else:
                    union_rect = rect_type(sprite.rect)
                collide_index = union_rect.collidelist(pending)
                while collide_index > -1:
                    union_rect.union_ip(pending[collide_index])
                    del pending[collide_index]
                    collide_index = union_rect.collidelist(pending)
                pending_append(union_rect.clip(clip))
                if old_rects[sprite] is not init_rect:
                    union_rect = rect_type(old_rects[sprite])
                    collide_index = union_rect.collidelist(pending)
                    while collide_index > -1:
                        union_rect.union_ip(pending[collide_index])
                        del pending[collide_index]
                        collide_index = union_rect.collidelist(pending)
                    pending_append(union_rect.clip(clip))

    @staticmethod
    def _cover_with_one_rect(
        *,
        clip: pygame.Rect,
        old_rects: dict[_DrawnSprite, pygame.Rect],
        dirty_sprites: list[_DrawnSprite],
        pending: list[pygame.Rect],
        init_rect: pygame.Rect,
    ) -> None:
        """Replace ``pending`` with the one rect covering every dirty sprite, now and before.

        Each rect (a pending one too) is clipped before it joins, and an empty one (a sprite
        wholly outside the clip) is left out, so a sprite far off screen does not stretch the
        box across the screen.
        """
        covered: list[pygame.Rect] = []
        for sprite in dirty_sprites:
            current = (
                pygame.Rect(sprite.rect.topleft, sprite.source_rect.size)
                if sprite.source_rect
                else sprite.rect
            )
            covered.append(current.clip(clip))
            previous = old_rects[sprite]
            if previous is not init_rect:
                covered.append(previous.clip(clip))
        covered.extend(rect.clip(clip) for rect in pending)
        pending.clear()
        drawn = [rect for rect in covered if rect.width > 0 and rect.height > 0]
        if drawn:
            pending.append(drawn[0].unionall(drawn[1:]))
