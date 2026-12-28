"""Brave Adventurer's benchmarks (the scarabs' terrain pass is a tenth of the game's frame).

Run benchmarks:
    pytest src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py --benchmark-only
"""

import pygame
import pytest

from brave_adventurer.game import BraveAdventurerScene
from brave_adventurer.terrain import GoldScarab
from brave_adventurer_core.constants import GROUND_Y
from brave_adventurer_core.terrain import GroundSegment, StoneWall
from brave_adventurer_papyrus.game import PapyrusBraveAdventurerScene
from glitchygames.collision.layers import get_sprite_collision_rect
from glitchygames.display_mode import set_display_mode

SCREEN_SIZE = (800, 480)
SEGMENT_COUNT = 128
WALL_COUNT = 112
SCARAB_COUNT = 8


@pytest.mark.parametrize('scene_class', [BraveAdventurerScene, PapyrusBraveAdventurerScene])
def test_benchmark_every_scarabs_terrain_pass_in_a_frame(benchmark, scene_class):
    """Benchmark one frame's scarab-terrain pass over a long level (128 segments, 112 walls)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=SCREEN_SIZE)
    scene = scene_class(options={'input_mode': 'joystick'})
    group = pygame.sprite.LayeredDirty()
    scene.ground_sprites[:] = [
        GroundSegment(world_x=float(index * 100), segment_width=90, groups=group)
        for index in range(SEGMENT_COUNT)
    ]
    scene.wall_sprites[:] = [
        StoneWall(world_x=float(index * 110 + 50), wall_height=60, groups=group)
        for index in range(WALL_COUNT)
    ]
    scarabs = [enemy for enemy in scene.enemy_sprites if isinstance(enemy, scene._scarab_class())]
    for index, scarab in enumerate(scarabs[:SCARAB_COUNT]):
        scarab.world_x = float(index * 1500 + 40)
        scarab.world_y = float(GROUND_Y - 30)
    benchmark(scene._resolve_enemy_terrain_collisions)


def test_benchmark_a_gold_scarabs_collision_rect(benchmark):
    """Benchmark the collision rect of a gold scarab, asked for every frame it is near."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=SCREEN_SIZE)
    scarab = GoldScarab(500.0, 200.0, pygame.sprite.LayeredDirty())

    rect = benchmark(get_sprite_collision_rect, scarab)

    assert rect.size == scarab.image.get_bounding_rect().size
