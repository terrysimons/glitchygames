"""The mouse hit test's rect lists: one per sprite group, kept until something changes.

``pygame.sprite.spritecollide`` runs a Python loop over a group, reading each sprite's
``rect`` property and calling ``colliderect``, once per mouse event. A frame can bring dozens
of motion events, and at 1,000 sprites that loop was 57% of a frame
(bugs/2026-12-28-the-mouse-hit-test-looped-over-every-sprite-per-event.md). Here a group's
rects are read once into a list, and each event asks pygame's C-level ``Rect.collidelistall``
which of them the pointer touches. The hits come back in the group's drawing order, exactly as
``spritecollide`` returned them.

**When the list is rebuilt** (the one rule; ``hits`` checks both on every call, so no handler
can leave it stale mid-batch):

1. The group's sprite list differs from the one the rects were read for: a sprite was added,
   removed, or moved to another layer (``group.sprites()`` is a C-level copy, and comparing two
   lists of sprites checks identity first).
2. A sprite replaced its rect object (``sprite.rect = new_rect``). ``RootSprite`` and
   ``AnimatedSprite`` call ``note_rect_replaced`` from their rect setters, which bumps one
   count per engine context; every list is then stale. A rect moved *in place* (``rect.x += 1``,
   ``rect.topleft = ...``: how the engine repositions a world sprite, glitchygames/world.py)
   needs nothing, because the list holds the very rect objects and ``collidelistall`` reads
   their current values.

A group holding a sprite that does not report rect replacement (a plain pygame sprite, a
replay's ghost) has no list: its hit test is ``spritecollide``, as before, because nothing would
tell the list that sprite's rect was replaced.

The list is per engine context (``HIT_TEST_RECTS_SLOT``), so games sharing a process do not
share it.
"""

from __future__ import annotations

import weakref
from typing import TYPE_CHECKING, Any

from glitchygames.engine_context import ContextSlot, SlotRestore, current_context

if TYPE_CHECKING:
    from collections.abc import Callable

    import pygame


class _GroupRects:
    """The rects of one group, read for one sprite list at one replacement count."""

    __slots__ = ('ordered_sprites', 'rects', 'replacement_count')

    def __init__(
        self,
        *,
        ordered_sprites: list[Any],
        rects: list[pygame.Rect | pygame.FRect] | None,
        replacement_count: int,
    ) -> None:
        """Keep what was read.

        Args:
            ordered_sprites: The group's sprites, lowest first, as read.
            rects: Their rect objects in that order, or None when a sprite cannot report a
                replaced rect (the hit test then is ``spritecollide``).
            replacement_count: The context's count of rect replacements when read.

        """
        self.ordered_sprites = ordered_sprites
        self.rects = rects
        self.replacement_count = replacement_count


class HitTestRects:
    """One engine context's rect lists and its count of rect replacements."""

    def __init__(self) -> None:
        """Start with no lists and a count of zero."""
        self.replacement_count = 0
        self.by_group: weakref.WeakKeyDictionary[Any, _GroupRects] = weakref.WeakKeyDictionary()


def _capture_hit_test_rects(hit_test_rects: HitTestRects) -> SlotRestore:
    """Capture the context's replacement count (rule 7 of glitchygames/engine_context.py).

    Args:
        hit_test_rects: The context's value.

    Returns:
        Puts the exact count back. The lists come back as they were when no rect was replaced
        since the capture; otherwise every list is dropped (each is re-read on demand), so no
        list read before a replaced rect can look fresh.

    """
    replacement_count = hit_test_rects.replacement_count
    lists_at_capture = dict(hit_test_rects.by_group.items())

    def restore() -> None:
        replaced_during_build = hit_test_rects.replacement_count != replacement_count
        hit_test_rects.replacement_count = replacement_count
        hit_test_rects.by_group.clear()
        if not replaced_during_build:
            hit_test_rects.by_group.update(lists_at_capture)

    return restore


# Each engine context's rect lists (glitchygames.engine_context)
HIT_TEST_RECTS_SLOT: ContextSlot[HitTestRects] = ContextSlot(
    name='glitchygames.hit_test_rects.lists',
    factory=HitTestRects,
    capture=_capture_hit_test_rects,
)


def note_rect_replaced() -> None:
    """Say that some sprite now has a different rect object: every list is stale."""
    current_context().value(slot=HIT_TEST_RECTS_SLOT).replacement_count += 1


def _read_group(*, group: pygame.sprite.AbstractGroup[Any], replacement_count: int) -> _GroupRects:
    """Read a group's sprites and, when every sprite reports replacement, their rects.

    Args:
        group: The group.
        replacement_count: The context's count now.

    Returns:
        The group's rects as read.

    """
    ordered_sprites: list[Any] = group.sprites()
    rects: list[pygame.Rect | pygame.FRect] | None = None
    # A sprite reports it by carrying the class marker REPORTS_RECT_REPLACEMENT (RootSprite and
    # its kin). An attribute test, not a runtime Protocol isinstance, which walks the Protocol's
    # members for every sprite each time a list is read
    if all(hasattr(sprite, 'REPORTS_RECT_REPLACEMENT') for sprite in ordered_sprites):
        rects = [sprite.rect for sprite in ordered_sprites]
    return _GroupRects(
        ordered_sprites=ordered_sprites, rects=rects, replacement_count=replacement_count
    )


def hits(*, group: pygame.sprite.AbstractGroup[Any], pointer_rect: pygame.Rect) -> list[Any]:
    """Return the sprites whose rect touches ``pointer_rect``, in the group's drawing order.

    Exactly what ``pygame.sprite.spritecollide`` returns for a sprite with that rect.

    Args:
        group: The sprites to look in.
        pointer_rect: The rect to test, in the group's coordinates.

    Returns:
        list: The sprites touched, lowest first.

    """
    hit_test_rects = current_context().value(slot=HIT_TEST_RECTS_SLOT)
    current = hit_test_rects.by_group.get(group)
    ordered_sprites: list[Any] = group.sprites()
    if (
        current is None
        or current.replacement_count != hit_test_rects.replacement_count
        or current.ordered_sprites != ordered_sprites
    ):
        current = _read_group(group=group, replacement_count=hit_test_rects.replacement_count)
        hit_test_rects.by_group[group] = current
    if current.rects is None:
        collide: Callable[[Any], bool] = pointer_rect.colliderect
        return [sprite for sprite in ordered_sprites if collide(sprite.rect)]
    return [current.ordered_sprites[index] for index in pointer_rect.collidelistall(current.rects)]
