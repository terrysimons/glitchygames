"""A scene's sprites always draw in dirty-rect mode, whatever the machine's speed (BUGS.md #190).

pygame's ``LayeredDirty.draw`` times itself and switches the next frame to full-screen mode when
a draw was slower than its threshold, so a slow machine drew different frames: forcing
full-screen mode changed the frames 184 tests present. ``Scene.all_sprites`` pins every group
it is given to dirty-rect mode (``pin_dirty_rect_drawing``).
"""

from __future__ import annotations

import itertools
import math
import random
import sys
import typing

import pygame
import pytest

from glitchygames import dirty_area_group
from glitchygames.dirty_area_group import DIRTY_SPRITE_LIMIT, DirtyAreaGroup
from glitchygames.scenes import Scene
from glitchygames.scenes.scene import pin_dirty_rect_drawing
from glitchygames.sprite_calls import RemovalNotingGroup
from glitchygames.testing import regressed_seeds

if typing.TYPE_CHECKING:
    import types

# A clock where every draw seems to take 100 ms, far past pygame's 1000/80 ms threshold
SLOW_DRAW_MILLISECONDS = 100


@pytest.fixture
def slow_draws(monkeypatch):
    """Make every LayeredDirty draw look slow (each get_ticks call 100 ms after the last)."""
    ticks = itertools.count(step=SLOW_DRAW_MILLISECONDS)
    monkeypatch.setattr(pygame.sprite, 'get_ticks', lambda: next(ticks))


def _draw_twice(group: pygame.sprite.LayeredDirty) -> None:
    """Draw a group twice on a scratch surface (the first draw is always full-screen)."""
    surface = pygame.Surface((8, 8))
    group.draw(surface)
    group.draw(surface)


@pytest.mark.usefixtures('slow_draws')
def test_pygame_switches_a_slow_group_to_full_screen_drawing():
    """The mechanism: an unpinned group draws full-screen after a slow draw."""
    group = pygame.sprite.LayeredDirty()

    _draw_twice(group)

    # vars(): pygame's own state, which its stubs do not declare
    assert vars(group)['_use_update'] is False


@pytest.mark.usefixtures('slow_draws')
def test_a_pinned_group_keeps_dirty_rect_drawing_after_slow_draws():
    """However slow the draws, the next one is dirty-rect."""
    group = pygame.sprite.LayeredDirty()
    pin_dirty_rect_drawing(group)

    _draw_twice(group)

    assert vars(group)['_use_update'] is True


def test_a_scenes_groups_are_pinned_however_they_are_given():
    """The default group, a given one, and one assigned later (as PaddleSlap does)."""
    default_scene = Scene()
    given_group = pygame.sprite.LayeredDirty()
    given_scene = Scene(groups=given_group)
    later_group = pygame.sprite.LayeredDirty()
    given_scene.all_sprites = later_group

    for group in (default_scene.all_sprites, given_group, later_group):
        assert vars(group)['_time_threshold'] == math.inf
    assert given_scene.all_sprites is later_group


def test_a_group_that_is_not_layered_dirty_is_left_alone():
    """A plain group (a test's stand-in) has no drawing mode to pin."""
    group = pygame.sprite.Group()

    pin_dirty_rect_drawing(group)

    assert not hasattr(group, '_time_threshold')


# ---------------------------------------------------------------------------------------------
# A busy frame is covered by one rect, as the bug record of 2026-12-28 describes
# ---------------------------------------------------------------------------------------------

SCREEN_SIZE = (320, 240)
SPRITE_SIZE = (6, 6)
BACKGROUND_COLOR = (20, 30, 40)
# Seeds kept as regression vectors; the 'random' case draws a new seed on every run
SAVED_SEEDS = (0, 1, 2, 3)
# "Never": more dirty sprites than any test makes, so every frame takes pygame's merge
NEVER = 1_000_000
BUSY_FRAMES = 30


def _background() -> pygame.Surface:
    background = pygame.Surface(SCREEN_SIZE)
    background.fill(BACKGROUND_COLOR)
    for stripe in range(0, SCREEN_SIZE[0], 16):
        background.fill((60, 70, 80), (stripe, 0, 3, SCREEN_SIZE[1]))
    return background


class _Block(pygame.sprite.DirtySprite):
    """A solid square: ``placed_rect`` is its ``rect``, never unset (the base's can be None)."""

    def __init__(self, *, x: int, y: int, color: tuple[int, int, int], layer: int) -> None:
        super().__init__()
        self.block_image = pygame.Surface(SPRITE_SIZE)
        self.block_image.fill(color)
        self.placed_rect = pygame.Rect((x, y), SPRITE_SIZE)
        self.image = self.block_image
        self.rect = self.placed_rect
        self._layer = layer
        self.dirty = 1


def _sprite(*, x: int, y: int, color: tuple[int, int, int], layer: int) -> _Block:
    return _Block(x=x, y=y, color=color, layer=layer)


def _spread_sprites(*, count: int) -> list[_Block]:
    """Sprites far enough apart that pygame's merge keeps every one's rect separate."""
    return [
        _sprite(x=(index * 23) % 300, y=(index * 31) % 220, color=(200, index % 255, 50), layer=0)
        for index in range(count)
    ]


def _drawn(group: pygame.sprite.LayeredDirty, *, surface: pygame.Surface) -> list[pygame.Rect]:
    group.clear(surface, _background())
    return [pygame.Rect(rect) for rect in group.draw(surface)]


def _second_draw(
    group: pygame.sprite.LayeredDirty, *, surface: pygame.Surface
) -> list[pygame.Rect]:
    """Draw once (pygame's first draw is always the whole surface), mark all dirty, draw again.

    Returns:
        The second draw's rects, the first a dirty-rect draw can be.

    """
    _drawn(group, surface=surface)
    for sprite in group.sprites():
        sprite.dirty = 1
    return _drawn(group, surface=surface)


def test_a_scenes_group_covers_a_busy_frame_with_one_rect():
    """Past DIRTY_SPRITE_LIMIT dirty sprites the frame's rects are one: the box of them all."""
    scene = Scene()
    sprites = _spread_sprites(count=DIRTY_SPRITE_LIMIT + 10)
    scene.all_sprites.add(*sprites)
    surface = pygame.Surface(SCREEN_SIZE)
    scene.render(surface)
    for sprite in sprites:
        sprite.dirty = 1

    scene.render(surface)

    assert scene.rects is not None
    assert len(scene.rects) == 1
    for sprite in sprites:
        assert scene.rects[0].contains(sprite.placed_rect)


def test_a_scenes_group_keeps_pygames_rects_up_to_the_limit():
    """At the limit the frame is covered the way pygame covers it: a rect per separate sprite."""
    scene = Scene()
    scene.all_sprites.add(*_spread_sprites(count=DIRTY_SPRITE_LIMIT))
    surface = pygame.Surface(SCREEN_SIZE)
    scene.render(surface)
    for sprite in scene.all_sprites.sprites():
        sprite.dirty = 1

    scene.render(surface)

    assert scene.rects is not None
    assert len(scene.rects) == DIRTY_SPRITE_LIMIT


def _python_calls_made_by_the_dirty_area_step(
    group: pygame.sprite.LayeredDirty, *, surface: pygame.Surface
) -> int:
    """Count the Python functions of the engine's own ``_find_dirty_area`` calls in one frame.

    Only calls made from inside the step itself count (a profile hook sees each Python function
    called with the step's frame as its caller), and only those defined in the step's own module
    or in ``typing`` (a helper per sprite, a ``cast`` per argument). A sprite's own ``rect``
    property is the sprite's, and pygame's calls into C are not Python calls.

    Returns:
        The number of such functions the step called.

    """
    calls = 0

    def count_calls(frame: types.FrameType, event: str, argument: object) -> None:
        nonlocal calls
        del argument
        caller = frame.f_back
        if event != 'call' or caller is None or caller.f_code.co_name != '_find_dirty_area':
            return
        if frame.f_code.co_filename in {dirty_area_group.__file__, typing.__file__}:
            calls += 1

    _drawn(group, surface=surface)
    for sprite in group.sprites():
        sprite.dirty = 1
    group.clear(surface, _background())
    sys.setprofile(count_calls)
    try:
        group.draw(surface)
    finally:
        sys.setprofile(None)
    return calls


@pytest.mark.parametrize('sprite_count', [1, 4, DIRTY_SPRITE_LIMIT])
def test_a_quiet_frames_dirty_area_step_calls_no_python_function(sprite_count):
    """At or under the limit the step is pygame's own loop: no helper is called per sprite.

    Every golden replay's frames are quiet, so a call per dirty sprite (a helper to merge each
    rect, a cast per argument) is a fixed cost the small scenes pay for the busy frame's fix
    (bugs/2026-12-29-small-scenes-paid-for-the-speed-round.md). The rects themselves are held to
    pygame's by the comparison tests below.
    """
    group = DirtyAreaGroup()
    group.add(*_spread_sprites(count=sprite_count))

    calls = _python_calls_made_by_the_dirty_area_step(group, surface=pygame.Surface(SCREEN_SIZE))

    assert calls == 0


def test_a_sprite_with_a_source_rect_dirties_the_size_of_that_source_rect():
    """The rects of a sprite drawn from part of its image are pygame's, as for any other."""
    surface = pygame.Surface(SCREEN_SIZE)
    rects = []
    for group in (pygame.sprite.LayeredDirty(), DirtyAreaGroup()):
        sprite = _sprite(x=10, y=10, color=(9, 9, 9), layer=0)
        sprite.source_rect = pygame.Rect(0, 0, 3, 3)
        group.add(sprite)
        rects.append(_second_draw(group, surface=surface))

    assert rects[0] == rects[1]
    assert pygame.Rect(10, 10, 3, 3) in rects[1]


def test_every_scene_group_is_a_dirty_area_group_however_it_is_given():
    """The default group, a given plain one, and one assigned later: all cover a busy frame."""
    plain_group = pygame.sprite.LayeredDirty()
    later_group = pygame.sprite.LayeredDirty()
    scene = Scene(groups=plain_group)
    scene.all_sprites = later_group

    assert isinstance(Scene().all_sprites, DirtyAreaGroup)
    assert isinstance(plain_group, DirtyAreaGroup)
    assert isinstance(later_group, DirtyAreaGroup)
    assert scene.all_sprites is later_group


def test_the_engines_group_notes_removals_and_covers_busy_frames():
    """One engine group does both: the removal-noting group is a dirty-area group."""
    assert isinstance(Scene().all_sprites, RemovalNotingGroup)
    assert issubclass(RemovalNotingGroup, DirtyAreaGroup)


class _SpriteThatKillsAnother(_Block):
    """A block whose ``dt_tick`` kills another sprite of the group, mid-walk."""

    victim: pygame.sprite.DirtySprite | None = None

    def dt_tick(self, dt: float) -> None:
        del dt
        if self.victim is not None:
            self.victim.kill()


class _CountingBlock(_Block):
    """A block counting its ticks."""

    ticks = 0

    def dt_tick(self, dt: float) -> None:
        del dt
        self.ticks += 1


def test_a_game_provided_plain_group_is_drawn_walked_and_has_a_known_speed_path():
    """A plain ``LayeredDirty`` a game hands in: dirty-area cover, no removal log, same walks.

    It becomes a ``DirtyAreaGroup`` (a swap is safe: no per-instance state), not a
    ``RemovalNotingGroup`` (its walk logs would be missing), so its busy frames are covered by one
    rect and its tick walk asks membership per sprite (correct, only slower) and skips a sprite
    killed mid-walk, as the engine's own group does.
    """
    plain_group = pygame.sprite.LayeredDirty()
    scene = Scene(groups=plain_group)
    killer = _SpriteThatKillsAnother(x=0, y=0, color=(1, 1, 1), layer=0)
    victim = _CountingBlock(x=10, y=10, color=(2, 2, 2), layer=0)
    survivor = _CountingBlock(x=20, y=20, color=(3, 3, 3), layer=0)
    killer.victim = victim
    plain_group.add(killer, victim, survivor)
    plain_group.add(*_spread_sprites(count=DIRTY_SPRITE_LIMIT + 10))

    scene.tick_sprites(dt=0.1)

    assert type(plain_group) is DirtyAreaGroup
    assert not isinstance(plain_group, RemovalNotingGroup)
    assert victim.ticks == 0
    assert survivor.ticks == 1
    surface = pygame.Surface(SCREEN_SIZE)
    assert len(_second_draw(plain_group, surface=surface)) == 1


def test_a_group_class_a_game_defines_keeps_its_own_class():
    """A ``LayeredDirty`` subclass of a game's is pinned but not turned into another class."""

    class GamesOwnGroup(pygame.sprite.LayeredDirty):
        pass

    group = GamesOwnGroup()
    Scene(groups=group)

    assert type(group) is GamesOwnGroup
    assert vars(group)['_time_threshold'] == math.inf


def test_a_dirty_sprite_far_off_screen_does_not_stretch_the_covering_rect():
    """A sprite wholly outside the clip adds nothing: the box stays around the visible ones."""
    group = DirtyAreaGroup()
    group.add(*_spread_sprites(count=DIRTY_SPRITE_LIMIT + 5))
    group.add(_sprite(x=5000, y=5000, color=(1, 2, 3), layer=0))
    surface = pygame.Surface(SCREEN_SIZE)

    rects = _second_draw(group, surface=surface)

    assert len(rects) == 1
    assert surface.get_rect().contains(rects[0])


def test_a_busy_frame_inside_a_clipped_group_stays_inside_the_clip():
    """A group drawing a partial screen (set_clip) covers its busy frame within that clip."""
    group = DirtyAreaGroup()
    group.set_clip(pygame.Rect(50, 40, 120, 100))
    group.add(*_spread_sprites(count=DIRTY_SPRITE_LIMIT + 20))
    surface = pygame.Surface(SCREEN_SIZE)

    rects = _second_draw(group, surface=surface)

    assert len(rects) == 1
    assert pygame.Rect(50, 40, 120, 100).contains(rects[0])


def test_a_removed_sprites_pending_rect_is_covered_by_a_busy_frame():
    """A sprite killed since the last draw leaves its rect pending; the one rect holds it."""
    group = DirtyAreaGroup()
    group.add(*_spread_sprites(count=DIRTY_SPRITE_LIMIT + 5))
    surface = pygame.Surface(SCREEN_SIZE)
    _drawn(group, surface=surface)
    doomed = _sprite(x=300, y=10, color=(250, 250, 250), layer=0)
    group.add(doomed)
    _drawn(group, surface=surface)
    group.remove(doomed)
    for sprite in group.sprites():
        sprite.dirty = 1

    rects = _drawn(group, surface=surface)

    assert len(rects) == 1
    assert rects[0].contains(doomed.placed_rect)
    assert surface.get_at((302, 12))[:3] != (250, 250, 250)


def test_up_to_the_limit_the_rects_are_exactly_pygames():
    """A quiet frame returns the rects pygame's own LayeredDirty returns, in order.

    This is also the guard against pygame changing its merge: the copy here would drift.
    """
    ours = DirtyAreaGroup()
    theirs = pygame.sprite.LayeredDirty()
    ours_sprites = _spread_sprites(count=DIRTY_SPRITE_LIMIT)
    theirs_sprites = _spread_sprites(count=DIRTY_SPRITE_LIMIT)
    ours.add(*ours_sprites)
    theirs.add(*theirs_sprites)
    # Overlapping neighbours exercise the merge
    for sprites in (ours_sprites, theirs_sprites):
        sprites[1].placed_rect.topleft = sprites[0].placed_rect.move(3, 3).topleft
    ours_surface = pygame.Surface(SCREEN_SIZE)
    theirs_surface = pygame.Surface(SCREEN_SIZE)

    for _ in range(3):
        assert _drawn(ours, surface=ours_surface) == _drawn(theirs, surface=theirs_surface)
        for sprites in (ours_sprites, theirs_sprites):
            for sprite in sprites[::3]:
                sprite.placed_rect.move_ip(4, 2)
                sprite.dirty = 1
    # A sprite added since the last draw has no old rect yet
    ours.add(_sprite(x=200, y=100, color=(9, 9, 9), layer=0))
    theirs.add(_sprite(x=200, y=100, color=(9, 9, 9), layer=0))
    assert _drawn(ours, surface=ours_surface) == _drawn(theirs, surface=theirs_surface)


def _full_repaint(sprites: list[_Block]) -> bytes:
    surface = _background()
    for sprite in sorted(sprites, key=lambda each: each.layer):
        if sprite.visible:
            surface.blit(sprite.block_image, sprite.placed_rect)
    return pygame.image.tobytes(surface, 'RGB')


@pytest.mark.parametrize('limit', [1, DIRTY_SPRITE_LIMIT, NEVER])
@pytest.mark.parametrize('clipped', [False, True])
@pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=SAVED_SEEDS))
def test_every_frame_equals_a_full_repaint_whatever_the_limit(limit, clipped, seed_case, request):
    """Per frame: moving, hiding, layering and removing sprites draw the same pixels at any limit.

    The invariant the limit must keep: how a frame is covered never changes what it shows. The
    reference is the frame repainted from scratch (background, then every visible sprite by
    layer), compared on every frame; a clipped group is compared inside its clip.
    """
    seed = regressed_seeds.resolve_seed(
        seed_case, node=request.node, saved_in='SAVED_SEEDS in this file'
    )
    draws = random.Random(seed)
    group = DirtyAreaGroup()
    group.dirty_sprite_limit = limit
    clip = pygame.Rect(40, 30, 200, 160)
    if clipped:
        group.set_clip(clip)
    sprites = [
        _sprite(
            x=draws.randrange(0, 310),
            y=draws.randrange(0, 230),
            color=(draws.randrange(256), draws.randrange(256), draws.randrange(256)),
            layer=draws.randrange(3),
        )
        for _ in range(120)
    ]
    group.add(*sprites)
    present = list(sprites)
    surface = pygame.Surface(SCREEN_SIZE)

    for frame in range(BUSY_FRAMES):
        _drawn(group, surface=surface)
        expected = pygame.image.frombytes(_full_repaint(present), SCREEN_SIZE, 'RGB')
        shown_area = clip if clipped else surface.get_rect()
        shown = pygame.image.tobytes(surface.subsurface(shown_area), 'RGB')
        repainted = pygame.image.tobytes(expected.subsurface(shown_area), 'RGB')
        assert shown == repainted, f'frame {frame} differs from a full repaint'
        changed = draws.sample(present, k=min(len(present), draws.choice([2, 20, 60, 120])))
        for sprite in changed:
            action = draws.choice(['move', 'move', 'move', 'hide', 'show', 'remove'])
            if action == 'remove' and len(present) > 30:
                group.remove(sprite)
                present.remove(sprite)
                continue
            sprite.placed_rect.move_ip(draws.randrange(-12, 13), draws.randrange(-12, 13))
            sprite.visible = action != 'hide'
            sprite.dirty = 1
