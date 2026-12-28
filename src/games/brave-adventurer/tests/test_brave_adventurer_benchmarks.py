"""Brave Adventurer's benchmarks: the parallax layers are about a quarter of its frame.

Run benchmarks:
    pytest src/games/brave-adventurer/tests/test_brave_adventurer_benchmarks.py --benchmark-only

Each benchmark scrolls the camera one pixel and draws the four parallax layers, as a frame of
the game does, with the layers' bands declared (``banded``) or removed (``whole``), so the
bands' saving shows in one run.
"""

from __future__ import annotations

import pygame
import pytest

from brave_adventurer.game import BraveAdventurerScene
from glitchygames.display_mode import set_display_mode

SCREEN_SIZE = (800, 480)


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
