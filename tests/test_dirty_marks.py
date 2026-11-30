"""The shared rule for marking a sprite dirty (glitchygames.dirty_marks).

The invariant: a mark raises dirty to at least 1 and never lowers it, so a sprite pinned at 2
stays pinned (bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md). Every engine
path marks through this rule (tests/test_dirty_mark_source_guard.py); each path's own tests check
a pinned sprite stays at 2 through it.
"""

from __future__ import annotations

import pygame
import pytest

from glitchygames.dirty_marks import (
    DIRTY_ALWAYS_REDRAW,
    DIRTY_CLEAN,
    DIRTY_REDRAW_ONCE,
    mark_dirty_for_redraw,
)

pytestmark = pytest.mark.usefixtures('declared_warnings_only')


@pytest.mark.parametrize('before', [DIRTY_CLEAN, DIRTY_REDRAW_ONCE, DIRTY_ALWAYS_REDRAW])
def test_a_mark_raises_to_one_and_never_lowers(before):
    """After a mark, dirty is the larger of what it was and 1: 0 becomes 1, 1 and 2 stay."""
    sprite = pygame.sprite.DirtySprite()
    sprite.dirty = before

    mark_dirty_for_redraw(sprite)

    assert sprite.dirty == max(before, DIRTY_REDRAW_ONCE)


@pytest.mark.parametrize('before', [DIRTY_CLEAN, DIRTY_REDRAW_ONCE, DIRTY_ALWAYS_REDRAW])
def test_marking_again_changes_nothing(before):
    """A mark is idempotent: a second mark leaves dirty as the first left it."""
    sprite = pygame.sprite.DirtySprite()
    sprite.dirty = before
    mark_dirty_for_redraw(sprite)
    after_one = sprite.dirty

    mark_dirty_for_redraw(sprite)

    assert sprite.dirty == after_one


def test_the_modes_are_pygames():
    """The names stand for pygame's own DirtySprite values: a new sprite starts redrawn once."""
    assert (DIRTY_CLEAN, DIRTY_REDRAW_ONCE, DIRTY_ALWAYS_REDRAW) == (0, 1, 2)
    assert pygame.sprite.DirtySprite().dirty == DIRTY_REDRAW_ONCE


@pytest.mark.draws_frames
def test_a_marked_pinned_sprite_is_drawn_every_frame():
    """Through a group's draws, a pinned sprite marked each frame is redrawn every frame.

    The group puts a sprite at 1 back to 0 after drawing it; at 2 it stays. So a pinned sprite
    moved by its rect after a mark shows where it is, never where it was.
    """
    screen = pygame.display.set_mode((32, 16))
    background = pygame.Surface(screen.get_size())
    background.fill((0, 0, 80))
    image = pygame.Surface((4, 4))
    image.fill((250, 200, 0))
    rect = image.get_rect()
    sprite = pygame.sprite.DirtySprite()
    sprite.image, sprite.rect = image, rect
    group = pygame.sprite.LayeredDirty(sprite)
    group.clear(screen, background)
    screen.blit(background, (0, 0))
    sprite.dirty = DIRTY_ALWAYS_REDRAW

    for step in range(6):
        mark_dirty_for_redraw(sprite)
        rect.x = step * 4
        group.draw(screen)

        repaint = background.copy()
        repaint.blit(image, rect)
        assert pygame.image.tobytes(screen, 'RGB') == pygame.image.tobytes(repaint, 'RGB')
