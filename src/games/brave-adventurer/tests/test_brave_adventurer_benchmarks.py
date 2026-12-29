"""Brave Adventurer's benchmarks: its biggest per-frame costs.

Run benchmarks:
    pytest src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py --benchmark-only

- The parallax layers are about a quarter of its frame. Each layer benchmark scrolls the camera one
  pixel and draws the four parallax layers, as a frame of the game does, with the layers' bands
  declared (``banded``) or removed (``whole``), so the bands' saving shows in one run.
- The scarabs' terrain pass is a tenth of the game's frame.
"""

from __future__ import annotations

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


def whole_layer(layer) -> None:
    """Undo a layer's band: it clears and blits its whole surface again."""
    layer.band = None
    layer.rect = layer.image.get_rect()
    layer.source_rect = None


@pytest.fixture(params=['banded', 'whole'])
def layer_frame(request: pytest.FixtureRequest):
    """Return a callable that runs one frame of the layers: scroll a pixel, draw them."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=SCREEN_SIZE)
    scene = BraveAdventurerScene(options={'input_mode': 'joystick'})
    layers = list(scene.camera._parallax_layers)
    if request.param == 'whole':
        for layer in layers:
            whole_layer(layer)
    group = pygame.sprite.LayeredDirty(layers)
    target = pygame.Surface(SCREEN_SIZE)
    position = [1000.0]

    def frame() -> None:
        position[0] += 1.0
        scene.camera.snap_to(target_x=position[0], target_y=0.0)
        group.draw(target)

    return frame


def test_benchmark_parallax_layers_one_frame(benchmark, layer_frame):
    """Benchmark one frame of Brave's four parallax layers while the camera scrolls."""
    benchmark(layer_frame)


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
