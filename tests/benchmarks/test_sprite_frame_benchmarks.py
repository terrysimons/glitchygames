"""What building a sprite frame's drawn surface costs: one array write against one set_at a pixel.

``AnimatedSprite._create_surface_from_toml_pixels`` writes a frame in one numpy write (sprite
clean-up Task 5b step 2, option A); ``frame_surface_pixel_by_pixel`` is the per-pixel builder it
replaced. The engine builds a frame's surface when the frame is loaded or edited, never per tick,
so these time sprite loading and Bitmappy's redraws, not gameplay.
tests/test_workspace_sprite_files.py proves the two build identical surfaces for every repository
sprite frame.

Run:
    pytest tests/benchmarks/test_sprite_frame_benchmarks.py --benchmark-only -n 0
"""

from __future__ import annotations

import pytest

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.animated import AnimatedSprite
from tests.sprites.frame_surface_reference import frame_surface_pixel_by_pixel


def _figure_frame(*, width: int, height: int, translucent: bool) -> list[tuple[int, ...]]:
    """Return a frame's pixels: a figure of eight colors on the key, one tuple per color.

    Returns:
        list[tuple[int, ...]]: The pixels, row by row.

    """
    alpha = 128 if translucent else 255
    colors = [(index * 30, 200 - index * 20, 40 + index * 25, alpha) for index in range(8)]
    pixels: list[tuple[int, ...]] = []
    for y in range(height):
        for x in range(width):
            inside = width // 4 <= x < width * 3 // 4 and height // 4 <= y < height * 3 // 4
            pixels.append(colors[(x + y) % len(colors)] if inside else TRANSPARENCY_KEY_COLOR)
    return pixels


FRAMES = {
    'owl-32x32-keyed': (32, 32, _figure_frame(width=32, height=32, translucent=False)),
    'owl-32x32-translucent': (32, 32, _figure_frame(width=32, height=32, translucent=True)),
    'backdrop-320x180-keyed': (320, 180, _figure_frame(width=320, height=180, translucent=False)),
}


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_building_a_frame_in_one_array_write(benchmark, frame_name):
    """The engine's builder: one numpy write per frame."""
    width, height, pixels = FRAMES[frame_name]

    benchmark(AnimatedSprite._create_surface_from_toml_pixels, width, height, pixels)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_building_a_frame_pixel_by_pixel(benchmark, frame_name):
    """The builder it replaced: one set_at per pixel."""
    width, height, pixels = FRAMES[frame_name]

    benchmark(frame_surface_pixel_by_pixel, width, height, pixels)
