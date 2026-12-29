"""What building a sprite frame's drawn surface costs: one array write against one set_at a pixel.

``frame_surface.build_frame_surface`` writes a frame in one numpy write (sprite
clean-up Task 5b step 2, option A); ``frame_surface_pixel_by_pixel`` is the per-pixel builder it
replaced. The engine builds a frame's surface when the frame is loaded or edited, never per tick,
so these time sprite loading and Bitmappy's redraws, not gameplay.
tests/test_workspace_sprite_files.py proves the two build identical surfaces for every repository
sprite frame.

The loaded frame's own image (``pixel_utils.create_indexed_surface`` and
``create_alpha_surface``, the cold load's biggest step: 36-41% of it,
plans/2026-12-28-persistent-sprite-compile-cache.md) is built the same way, from glyph rows;
``indexed_surface_pixel_by_pixel`` and ``alpha_surface_pixel_by_pixel`` are the loops it replaced.

Run:
    pytest tests/benchmarks/test_sprite_frame_benchmarks.py --benchmark-only -n 0
"""

from __future__ import annotations

import pytest

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites import AnimatedSprite, BitmappySprite
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.frame_surface import build_frame_surface
from glitchygames.sprites.pixel_utils import (
    create_alpha_surface,
    create_indexed_surface,
    create_surface_from_colors,
)
from tests.sprites.frame_surface_reference import (
    alpha_surface_pixel_by_pixel,
    canvas_surface_pixel_by_pixel,
    frame_surface_pixel_by_pixel,
    indexed_surface_pixel_by_pixel,
    inflate_pixel_by_pixel,
    surface_pixels_per_pixel,
    toml_chars_per_pixel,
)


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

    benchmark(build_frame_surface, width=width, height=height, pixels=pixels)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_building_a_frame_pixel_by_pixel(benchmark, frame_name):
    """The builder it replaced: one set_at per pixel."""
    width, height, pixels = FRAMES[frame_name]

    benchmark(frame_surface_pixel_by_pixel, width, height, pixels)


def _glyph_frame(*, width: int, height: int) -> tuple[list[str], dict[str, tuple[int, ...]]]:
    """Return a frame's rows and palette: eight glyphs, one color each.

    Returns:
        The rows and the glyph-to-color map.

    """
    glyphs = 'abcdefgh'
    colors: dict[str, tuple[int, ...]] = {
        glyph: (index * 30, 200 - index * 20, 40 + index * 25) for index, glyph in enumerate(glyphs)
    }
    rows: list[str] = [
        ''.join(glyphs[(x + y) % len(glyphs)] for x in range(width)) for y in range(height)
    ]
    return rows, colors


LOADED_IMAGES = {
    'owl-32x32': (32, 32),
    'backdrop-320x180': (320, 180),
}


@pytest.mark.parametrize('frame_name', list(LOADED_IMAGES))
def test_building_a_loaded_image_in_one_array_write(benchmark, frame_name):
    """The loader's frame image: one array write from the glyph rows (opaque, then alpha)."""
    width, height = LOADED_IMAGES[frame_name]
    rows, colors = _glyph_frame(width=width, height=height)
    translucent: dict[str, tuple[int, ...]] = {
        glyph: (*color, 128) for glyph, color in colors.items()
    }

    def build() -> None:
        create_indexed_surface(width, height, rows, colors)
        create_alpha_surface(width, height, rows, translucent)

    benchmark(build)


@pytest.mark.parametrize('frame_name', list(LOADED_IMAGES))
def test_building_a_loaded_image_pixel_by_pixel(benchmark, frame_name):
    """The loops it replaced: one set_at per pixel (opaque, then alpha)."""
    width, height = LOADED_IMAGES[frame_name]
    rows, colors = _glyph_frame(width=width, height=height)
    translucent: dict[str, tuple[int, ...]] = {
        glyph: (*color, 128) for glyph, color in colors.items()
    }

    def build() -> None:
        indexed_surface_pixel_by_pixel(width, height, rows, colors)
        alpha_surface_pixel_by_pixel(width, height, rows, translucent)

    benchmark(build)


@pytest.mark.parametrize('frame_name', list(LOADED_IMAGES))
def test_inflating_a_static_sprite_in_one_array_write(benchmark, frame_name):
    """``BitmappySprite.inflate``: one array write from the glyph rows."""
    width, height = LOADED_IMAGES[frame_name]
    rows, colors = _glyph_frame(width=width, height=height)

    benchmark(BitmappySprite.inflate, width=width, height=height, pixels=rows, color_map=colors)


@pytest.mark.parametrize('frame_name', list(LOADED_IMAGES))
def test_inflating_a_static_sprite_pixel_by_pixel(benchmark, frame_name):
    """The loop it replaced: one set_at per pixel."""
    width, height = LOADED_IMAGES[frame_name]
    rows, colors = _glyph_frame(width=width, height=height)

    benchmark(inflate_pixel_by_pixel, width, height, rows, colors)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_building_a_canvas_surface_in_one_array_write(benchmark, frame_name):
    """Bitmappy's canvas surface (frame image, film strip): one array write from the pixels."""
    width, height, pixels = FRAMES[frame_name]

    benchmark(create_surface_from_colors, width=width, height=height, colors=pixels)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_building_a_canvas_surface_pixel_by_pixel(benchmark, frame_name):
    """The two loops it replaced: one set_at per pixel."""
    width, height, pixels = FRAMES[frame_name]

    benchmark(canvas_surface_pixel_by_pixel, width, height, pixels)


def _glyph_of_color(*, pixels: list[tuple[int, ...]]) -> dict[tuple[int, ...], str]:
    """Return the color-to-glyph map a by-color save writes with: a glyph per distinct color.

    Returns:
        dict[tuple[int, ...], str]: Each color with its glyph.

    """
    return {color: chr(0x100 + index) for index, color in enumerate(dict.fromkeys(pixels))}


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_writing_a_frame_by_color_once_per_distinct_pixel(benchmark, frame_name):
    """``AnimatedSprite._convert_pixels_to_toml_chars``: each distinct pixel's glyph found once."""
    width, height, pixels = FRAMES[frame_name]
    color_map = _glyph_of_color(pixels=pixels)

    benchmark(AnimatedSprite._convert_pixels_to_toml_chars, pixels, width, height, color_map)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_writing_a_frame_by_color_pixel_by_pixel(benchmark, frame_name):
    """The loop it replaced: one glyph lookup per pixel."""
    width, height, pixels = FRAMES[frame_name]
    color_map = _glyph_of_color(pixels=pixels)

    benchmark(toml_chars_per_pixel, pixels, width, height, color_map)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_reading_a_surface_in_array_reads(benchmark, frame_name):
    """``SpriteFrame.get_pixel_data`` of a frame with no pixel list: the planes read whole."""
    width, height, pixels = FRAMES[frame_name]
    frame = SpriteFrame(build_frame_surface(width=width, height=height, pixels=pixels))

    benchmark(frame.get_pixel_data)


@pytest.mark.parametrize('frame_name', list(FRAMES))
def test_reading_a_surface_pixel_by_pixel(benchmark, frame_name):
    """The loop it replaced: one get_at per pixel."""
    width, height, pixels = FRAMES[frame_name]
    surface = build_frame_surface(width=width, height=height, pixels=pixels)

    benchmark(surface_pixels_per_pixel, surface)
