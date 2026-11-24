"""A Lawn Zombie in the yard: it shambles toward the nearest standing kid, and grabs.

Feature plan 5 (plans/2026-11-14-zombies-aint-my-neighbors-5-zombies.md), Task 4.
"""

from __future__ import annotations

import gc
import itertools
import math
import weakref

import pygame
import pytest

from glitchygames.lighting.lights import LightSet, PointLight
from glitchygames.scenes import Scene, SceneManager
from zombies_aint_my_neighbors.kid import Kid
from zombies_aint_my_neighbors.laser import LaserDot
from zombies_aint_my_neighbors.neighbor import Neighbor
from zombies_aint_my_neighbors.neighborhood import WALK_SPEED
from zombies_aint_my_neighbors.run_state import NeighborKind
from zombies_aint_my_neighbors.zombie import (
    CRUMBLE_SECONDS,
    FADE_SECONDS,
    FLASH_SECONDS,
    GRAB_SECONDS,
    LURE_DISTANCE,
    ZOMBIE_SPEED,
    Zombie,
    ZombieFacing,
    touches,
)

SIXTIETH = 1.0 / 60.0


def kid_at(x: float, y: float) -> Kid:
    """Return Dex standing at a place.

    Returns:
        The kid.

    """
    kid = Kid(look_name='dex', world_x=x, world_y=y, groups=None)
    kid.dt_tick(0.0)
    return kid


def zombie_at(x: float, y: float) -> Zombie:
    """Return a Lawn Zombie at a place.

    Returns:
        The zombie.

    """
    return Zombie(world_x=x, world_y=y, groups=None)


def shamble(zombie: Zombie, kids: list[Kid], *, seconds: float) -> None:
    """Let a zombie chase for some seconds at 60 frames a second."""
    for _ in range(round(seconds * 60)):
        zombie.chase(kids=kids, dt=SIXTIETH)
        zombie.dt_tick(SIXTIETH)


def test_a_zombie_shambles_toward_a_kid_at_zombie_speed():
    """A second of chasing a kid to its right covers the zombie's speed."""
    zombie = zombie_at(100.0, 100.0)
    kid = kid_at(500.0, 100.0)

    shamble(zombie, [kid], seconds=1.0)

    assert zombie.world_x == pytest.approx(100.0 + ZOMBIE_SPEED, abs=1.0)
    assert zombie.world_y == pytest.approx(100.0)


def test_a_zombie_is_slower_than_a_kid():
    """The BOM: slower than a kid (a third of the walk)."""
    assert ZOMBIE_SPEED < WALK_SPEED / 2


def test_a_zombie_chases_the_nearest_standing_kid():
    """Of two kids, the nearer; once that one is knocked out, the other."""
    zombie = zombie_at(100.0, 100.0)
    near = kid_at(160.0, 100.0)
    far = kid_at(100.0, 400.0)

    shamble(zombie, [near, far], seconds=0.25)
    assert zombie.facing is ZombieFacing.RIGHT

    near.knock_out()
    shamble(zombie, [near, far], seconds=0.25)
    assert zombie.facing is ZombieFacing.DOWN


def test_a_zombie_stands_when_no_kid_is_up():
    """With every kid knocked out, the zombie holds still on walk frame 0 (its idle, BOM 5.1)."""
    zombie = zombie_at(100.0, 100.0)
    kid = kid_at(300.0, 100.0)
    kid.knock_out()

    shamble(zombie, [kid], seconds=0.5)

    assert (zombie.world_x, zombie.world_y) == (100.0, 100.0)
    assert zombie.current_frame == 0
    assert not zombie.is_playing


@pytest.mark.parametrize(
    ('kid_place', 'facing', 'animation'),
    [
        ((100.0, 300.0), ZombieFacing.DOWN, 'walk_down'),
        ((100.0, -200.0), ZombieFacing.UP, 'walk_up'),
        ((-200.0, 100.0), ZombieFacing.LEFT, 'walk_left'),
        ((400.0, 100.0), ZombieFacing.RIGHT, 'walk_left'),
    ],
)
def test_a_zombie_faces_the_way_it_shambles(kid_place, facing, animation):
    """Four facings; right plays the left walk, mirrored."""
    zombie = zombie_at(100.0, 100.0)

    shamble(zombie, [kid_at(*kid_place)], seconds=0.1)

    assert zombie.facing is facing
    assert zombie.current_animation == animation


def test_a_zombie_facing_right_shows_its_left_frame_mirrored():
    """Right is left flipped, by the engine's mirrored, with the hitbox flipped."""
    zombie = zombie_at(100.0, 100.0)

    shamble(zombie, [kid_at(400.0, 100.0)], seconds=0.1)

    mirrored = pygame.transform.flip(zombie.unlit_frame_surface(), flip_x=True, flip_y=False)
    width, height = mirrored.get_size()
    assert all(
        zombie.image.get_at((x, y)) == mirrored.get_at((x, y))
        for y in range(height)
        for x in range(width)
    )
    assert zombie.mirrored


def test_a_grab_plays_then_the_zombie_walks_on():
    """The lunge and clamp (0.2 s), then the shamble again."""
    zombie = zombie_at(100.0, 100.0)
    kid = kid_at(100.0, 300.0)
    shamble(zombie, [kid], seconds=0.1)

    zombie.grab()
    zombie.dt_tick(0.0)
    assert zombie.current_animation == 'grab_down'

    shamble(zombie, [kid], seconds=GRAB_SECONDS + 0.05)
    assert zombie.current_animation == 'walk_down'


def test_a_grabbing_zombie_stands_still():
    """While it grabs, the zombie does not move."""
    zombie = zombie_at(100.0, 100.0)
    kid = kid_at(100.0, 300.0)
    zombie.grab()
    before = (zombie.world_x, zombie.world_y)

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert (zombie.world_x, zombie.world_y) == before


def test_touching_means_the_hitboxes_meet_with_the_forgiveness_margin():
    """Overlapping bodies touch; frames that only brush within the margin do not."""
    zombie = zombie_at(100.0, 100.0)
    overlapping = kid_at(110.0, 100.0)
    # Both bodies are 20 wide from x+6 (106-126 and 122-142): they overlap by 4 px, which the
    # 4 px margin on each side forgives
    brushing = kid_at(116.0, 100.0)
    apart = kid_at(300.0, 100.0)

    assert touches(zombie=zombie, kid=overlapping)
    assert not touches(zombie=zombie, kid=brushing)
    assert not touches(zombie=zombie, kid=apart)


def test_a_zombie_never_walks_faster_diagonally():
    """Chasing diagonally covers the same distance a second."""
    zombie = zombie_at(100.0, 100.0)

    shamble(zombie, [kid_at(500.0, 500.0)], seconds=1.0)

    travelled = math.hypot(zombie.world_x - 100.0, zombie.world_y - 100.0)
    assert travelled == pytest.approx(ZOMBIE_SPEED, abs=1.0)


# A zapped zombie (feature plan 6): one zap; a 0.05 s white flash; crumble (5 frames, 0.5 s),
# touching no one; the slippers (crumble's last frame) fade out over 0.5 s; then it is gone


def visible_and_clear_pixels(surface: pygame.Surface) -> tuple[tuple[int, int], tuple[int, int]]:
    """Return one drawn pixel and one transparent pixel of a frame.

    Returns:
        (a drawn pixel's position, a transparent pixel's position).

    """
    mask = pygame.mask.from_surface(surface)
    width, height = surface.get_size()
    cells = [(x, y) for y in range(height) for x in range(width)]
    drawn = next(cell for cell in cells if mask.get_at(cell))
    clear = next(cell for cell in cells if not mask.get_at(cell))
    return drawn, clear


def test_a_zapped_zombie_crumbles():
    """One zap: it plays crumble, facing down, never mirrored."""
    zombie = zombie_at(100.0, 100.0)
    zombie.facing = ZombieFacing.RIGHT
    zombie.dt_tick(SIXTIETH)

    assert zombie.zap()
    zombie.dt_tick(SIXTIETH)

    assert zombie.current_animation == 'crumble'
    assert zombie.is_dying
    assert zombie.mirrored is False


def test_a_dying_zombies_animation_is_its_crumble():
    """Asked for its animation while it crumbles, a zombie names its crumble."""
    zombie = zombie_at(100.0, 100.0)

    zombie.zap()

    assert zombie.animation_name() == 'crumble'


def test_a_crumbling_zombie_takes_no_second_zap():
    """A zap passing a dying zombie is not spent on it."""
    zombie = zombie_at(100.0, 100.0)
    zombie.zap()

    assert not zombie.zap()


def test_a_crumbling_zombie_neither_chases_nor_touches():
    """It stays where it fell, and a kid standing in it is not knocked out."""
    kid = kid_at(100.0, 100.0)
    zombie = zombie_at(100.0, 100.0)
    zombie.zap()

    shamble(zombie, [kid], seconds=0.25)

    assert (zombie.world_x, zombie.world_y) == (100.0, 100.0)
    assert not touches(zombie=zombie, kid=kid)


def test_a_zapped_zombie_flashes_white_for_its_flash_time():
    """For 0.05 s its drawn pixels are white and its clear ones stay clear; then it crumbles."""
    assert FLASH_SECONDS == 0.05
    zombie = zombie_at(100.0, 100.0)
    zombie.zap()
    zombie.dt_tick(SIXTIETH)
    drawn, clear = visible_and_clear_pixels(zombie.unlit_frame_surface())

    assert tuple(zombie.image.get_at(drawn))[:3] == (255, 255, 255)
    assert pygame.mask.from_surface(zombie.image).get_at(clear) == 0
    for _ in range(2):
        zombie.dt_tick(SIXTIETH)
    assert zombie.image is zombie.unlit_frame_surface()


def test_the_crumble_lasts_its_five_frames_then_the_slippers_fade():
    """30 frames of crumble at full strength; then each frame fainter than the last."""
    zombie = zombie_at(100.0, 100.0)
    zombie.zap()
    for _ in range(round(CRUMBLE_SECONDS / SIXTIETH)):
        zombie.dt_tick(SIXTIETH)
    assert zombie.current_frame == 4
    alphas = []
    for _ in range(round(FADE_SECONDS / SIXTIETH) - 1):
        zombie.dt_tick(SIXTIETH)
        alphas.append(zombie.image.get_alpha())

    assert all(later < earlier for earlier, later in itertools.pairwise(alphas))


def test_a_faded_zombie_is_gone():
    """After its crumble and fade (1.0 s) it is gone: hidden, but still in its group.

    The scene's pool reuses it, and a sprite removed from every group must not be held
    (tests/replay/test_removed_sprites_are_freed.py), so it is hidden, never removed.
    """
    group = pygame.sprite.LayeredDirty()
    zombie = Zombie(world_x=0.0, world_y=0.0, groups=group)
    zombie.zap()
    total = round((CRUMBLE_SECONDS + FADE_SECONDS) / SIXTIETH)
    for _ in range(total - 1):
        zombie.dt_tick(SIXTIETH)
    assert not zombie.hidden

    zombie.dt_tick(SIXTIETH)

    assert zombie.is_gone
    assert zombie.hidden
    assert zombie.alive()


def test_a_faded_zombie_comes_back_fresh():
    """Reused from the pool: standing, walking, untouched by its last life."""
    group = pygame.sprite.LayeredDirty()
    zombie = Zombie(world_x=0.0, world_y=0.0, groups=group)
    zombie.zap()
    for _ in range(round((CRUMBLE_SECONDS + FADE_SECONDS) / SIXTIETH)):
        zombie.dt_tick(SIXTIETH)
    assert zombie.is_gone

    zombie.spawn_at(world_x=50.0, world_y=60.0)
    zombie.dt_tick(SIXTIETH)

    assert not zombie.hidden

    assert (zombie.world_x, zombie.world_y) == (50.0, 60.0)
    assert not zombie.is_dying
    assert not zombie.is_gone
    assert zombie.facing is ZombieFacing.DOWN
    assert zombie.current_animation == 'walk_down'
    assert zombie.image is zombie.unlit_frame_surface()


def test_a_zombie_chases_the_nearest_of_kids_and_standing_neighbors():
    """Feature plan 7: neighbors are prey too; a saved or lost one is not."""
    from zombies_aint_my_neighbors.neighbor import Neighbor
    from zombies_aint_my_neighbors.run_state import NeighborKind

    kid = kid_at(400.0, 100.0)
    neighbor = Neighbor(kind=NeighborKind.PIZZA_TEEN, world_x=100.0, world_y=160.0, groups=None)
    zombie = zombie_at(100.0, 100.0)

    zombie.chase(kids=[kid], neighbors=[neighbor], dt=0.5)
    assert zombie.facing is ZombieFacing.DOWN

    neighbor.rescue()
    zombie.chase(kids=[kid], neighbors=[neighbor], dt=0.5)
    assert zombie.facing is ZombieFacing.RIGHT


# The lure (feature plan 8): a zombie whose feet are within 240 px of a lit dot chases the nearest
# dot instead of any kid or neighbor, and stands on it once there


def dot_at(x: float, y: float) -> LaserDot:
    """Return a lit dot centred on a point.

    Returns:
        The dot.

    """
    dot = LaserDot(groups=None)
    dot.show_at(centre=(x, y))
    return dot


def zombie_feet(zombie: Zombie) -> tuple[float, float]:
    """Return the middle of a zombie's feet.

    Returns:
        The point.

    """
    return (zombie.world_x + 16, zombie.world_y + 48)


def test_a_zombie_near_a_dot_chases_it_over_a_nearer_kid():
    """The kid is right beside it; the dot 200 px off: it turns for the dot."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(440.0, 300.0)
    dot = dot_at(416.0, 348.0 + 200.0)

    zombie.chase(kids=[kid], dt=0.5, dots=[dot])

    assert zombie.facing is ZombieFacing.DOWN
    assert zombie.world_y > 300.0


def test_a_zombie_beyond_the_lures_reach_ignores_the_dot():
    """250 px away (feet to dot), it keeps after the kid."""
    assert LURE_DISTANCE == 240
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    dot = dot_at(416.0, 348.0 + 250.0)

    zombie.chase(kids=[kid], dt=0.5, dots=[dot])

    assert zombie.facing is ZombieFacing.RIGHT


def test_a_lured_zombie_stands_on_the_dot():
    """It walks until its feet are on the dot, then stands still there."""
    zombie = zombie_at(400.0, 300.0)
    dot = dot_at(500.0, 400.0)

    for _ in range(round(10.0 * 60)):
        zombie.chase(kids=[], dt=SIXTIETH, dots=[dot])
        zombie.dt_tick(SIXTIETH)

    assert zombie_feet(zombie) == pytest.approx((500.0, 400.0), abs=1.0)
    assert not zombie.moving


def test_a_zombie_goes_for_the_nearest_of_two_dots():
    """Two lit dots in reach: the nearer wins."""
    zombie = zombie_at(400.0, 300.0)
    near = dot_at(416.0 - 100.0, 348.0)
    far = dot_at(416.0 + 200.0, 348.0)

    zombie.chase(kids=[], dt=0.5, dots=[far, near])

    assert zombie.facing is ZombieFacing.LEFT


def test_a_dot_that_has_gone_out_lures_nobody():
    """Only a shining dot pulls."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    dot = dot_at(416.0, 348.0 + 100.0)
    dot.go_out()

    zombie.chase(kids=[kid], dt=0.5, dots=[dot])

    assert zombie.facing is ZombieFacing.RIGHT


# What a zombie chases (feature plan 10): a new target is a chance to groan


def test_a_zombies_first_target_is_new():
    """Spawned, the first thing it sees to chase is new to it."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert zombie.target is kid
    assert zombie.new_target


def test_chasing_the_same_target_again_is_not_new():
    """Still after the same kid next frame: nothing new."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    zombie.chase(kids=[kid], dt=SIXTIETH)

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert zombie.target is kid
    assert not zombie.new_target


def test_turning_to_a_nearer_kid_is_a_new_target():
    """Another kid comes closer than the one it chased: that one is new."""
    zombie = zombie_at(400.0, 300.0)
    far = kid_at(600.0, 300.0)
    near = kid_at(700.0, 300.0)
    zombie.chase(kids=[far, near], dt=SIXTIETH)
    assert zombie.target is far

    near.world_x = 440.0
    zombie.chase(kids=[far, near], dt=SIXTIETH)

    assert zombie.target is near
    assert zombie.new_target


def test_a_laser_dot_is_a_new_target_and_so_is_the_kid_after_it():
    """Lured off a kid by a dot, then back to the kid when the dot goes out: both are new."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    dot = dot_at(416.0, 348.0 + 100.0)
    zombie.chase(kids=[kid], dt=SIXTIETH)

    zombie.chase(kids=[kid], dt=SIXTIETH, dots=[dot])
    assert zombie.target is dot
    assert zombie.new_target
    dot.go_out()
    zombie.chase(kids=[kid], dt=SIXTIETH, dots=[dot])

    assert zombie.target is kid
    assert zombie.new_target


def test_nobody_to_chase_is_no_target():
    """With every kid down, it chases nothing, and nothing is new."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    zombie.chase(kids=[kid], dt=SIXTIETH)
    kid.knock_out(last_life=False)

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert zombie.target is None
    assert not zombie.new_target


def test_a_grabbing_zombie_finds_nothing_new():
    """Busy grabbing, it does not look for anything, so nothing is new that frame."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    zombie.chase(kids=[kid], dt=SIXTIETH)
    zombie.grab()

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert not zombie.new_target


def test_a_zombie_back_from_its_pool_starts_fresh():
    """Put away and spawned again, the kid it chased before is new to its new life."""
    zombie = zombie_at(400.0, 300.0)
    kid = kid_at(480.0, 300.0)
    zombie.chase(kids=[kid], dt=SIXTIETH)
    zombie.put_away()
    zombie.spawn_at(world_x=400.0, world_y=300.0)

    zombie.chase(kids=[kid], dt=SIXTIETH)

    assert zombie.target is kid
    assert zombie.new_target


@pytest.mark.parametrize('state', ['crumbling', 'grabbing', 'put away'])
def test_a_zombie_keeps_no_target_alive_after_it_leaves_the_yard(state):
    """A neighbor it chased, rescued and gone, is freed whatever the zombie is doing.

    A crumbling or grabbing zombie stops looking, and a pooled one waits: none may keep its old
    target in memory (the engine's removed-sprites guard,
    tests/replay/test_removed_sprites_are_freed.py).
    """
    group = pygame.sprite.LayeredDirty()
    neighbor = Neighbor(kind=NeighborKind.PIZZA_TEEN, world_x=500.0, world_y=300.0, groups=group)
    zombie = zombie_at(400.0, 300.0)
    zombie.chase(kids=[], neighbors=[neighbor], dt=SIXTIETH)
    assert zombie.target is neighbor
    if state == 'crumbling':
        zombie.zap()
    elif state == 'grabbing':
        zombie.grab()
    else:
        zombie.put_away()
    watcher = weakref.ref(neighbor)

    neighbor.rescue()
    neighbor.kill()
    del neighbor
    gc.collect()

    assert watcher() is None
    assert zombie.target is None


# In a lit scene (the engine's lighting step, owner 2026-11-24): the flash and the fade are the
# engine's look, applied after lighting, so they compose on the lit frame every frame, a moving
# light included. Frames run through SceneManager._render_scene, as every frame's render does


@pytest.fixture
def lit_yard():
    """Return a scene manager rendering a lit scene that holds a zombie, the scene, the zombie.

    Yields:
        The scene manager, the scene and the zombie.

    """
    SceneManager._reset()
    manager = SceneManager()
    manager.screen = pygame.display.get_surface()
    scene = Scene()
    scene.lighting.lights = point_light_at(world_x=0.0)
    zombie = Zombie(world_x=100.0, world_y=100.0, groups=scene.all_sprites)
    zombie.dt_tick(0.0)
    manager.active_scene = scene
    manager._render_scene()
    yield manager, scene, zombie
    SceneManager._reset()


def point_light_at(*, world_x: float) -> LightSet:
    """Return one point light at a place left or right of the zombie.

    Returns:
        The light set.

    """
    return LightSet(points=(PointLight(world_x=world_x, world_y=120.0),))


def assert_shows_its_lit_frame_with_its_look(zombie: Zombie) -> None:
    """The lighting step's invariant: image is the lit frame with the look (flash, fade)."""
    assert zombie.image.get_alpha() == zombie.lit_frame_with_look().get_alpha()
    assert pygame.image.tobytes(zombie.image, 'RGBA') == pygame.image.tobytes(
        zombie.lit_frame_with_look(), 'RGBA'
    )


def visible_rgba(surface: pygame.Surface) -> list[tuple[int, int, int, int]]:
    """Return every pixel's color in reading order, each clear pixel as (0, 0, 0, 0).

    Returns:
        The colors of the visible pixels, and (0, 0, 0, 0) for each clear one.

    """
    mask = pygame.mask.from_surface(surface, threshold=0)
    return [
        tuple(surface.get_at((x, y))) if mask.get_at((x, y)) else (0, 0, 0, 0)
        for y in range(surface.get_height())
        for x in range(surface.get_width())
    ]


@pytest.mark.draws_frames
def test_a_lit_zombies_flash_is_white_over_its_lit_shape_while_the_light_moves(lit_yard):
    """Zapped in a lit yard, with the light moving that frame: its lit shape, all white."""
    manager, scene, zombie = lit_yard
    zombie.zap()
    zombie.dt_tick(SIXTIETH)
    scene.lighting.lights = point_light_at(world_x=300.0)

    manager._render_scene()

    assert zombie.lighting is not None
    assert_shows_its_lit_frame_with_its_look(zombie)
    lit = zombie.lit_frame_surface()
    lit_mask = pygame.mask.from_surface(lit, threshold=0)
    flashed_mask = pygame.mask.from_surface(zombie.image, threshold=0)
    assert flashed_mask.count() == lit_mask.count() > 0
    assert flashed_mask.overlap_area(lit_mask, (0, 0)) == lit_mask.count()
    assert {pixel[:3] for pixel in visible_rgba(zombie.image) if pixel[3]} == {(255, 255, 255)}


@pytest.mark.draws_frames
def test_a_lit_zombies_fade_is_its_lit_frame_fading_while_the_light_moves(lit_yard):
    """Each fading frame is the lit frame, relit as the light moves, at a falling alpha."""
    manager, scene, zombie = lit_yard
    zombie.zap()
    for _ in range(round(CRUMBLE_SECONDS / SIXTIETH) + 1):
        zombie.dt_tick(SIXTIETH)
        manager._render_scene()
    alphas = []
    lit_frames = set()
    for step in range(round(FADE_SECONDS / SIXTIETH) - 2):
        zombie.dt_tick(SIXTIETH)
        scene.lighting.lights = point_light_at(world_x=-200.0 + 40.0 * step)
        manager._render_scene()
        assert_shows_its_lit_frame_with_its_look(zombie)

        assert zombie.image.get_alpha() is not None
        assert visible_rgba(zombie.image) == visible_rgba(zombie.lit_frame_surface())
        alphas.append(zombie.image.get_alpha())
        lit_frames.add(pygame.image.tobytes(zombie.lit_frame_surface(), 'RGBA'))

    assert all(later < earlier for earlier, later in itertools.pairwise(alphas))
    # The light really relit the fading frame
    assert len(lit_frames) > 1
