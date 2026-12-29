"""Test pixel saving functionality in bitmap editor."""

from collections import UserDict

import pygame
import pytest
from src.apps.bitmappy.tests.editor_pixel_loop_reference import (
    ascii_grid_per_pixel,
    color_to_glyph_map_per_pixel,
    pixel_string_per_pixel,
    shift_pixels_per_pixel,
    unique_colors_per_pixel,
)

from bitmappy.panning import shift_pixels
from bitmappy.pixel_ops import _build_ascii_grid, _build_color_to_glyph_map
from bitmappy.toml_processing import (
    build_pixel_string_from_pixels,
    collect_unique_colors_from_pixels,
    sprite_color,
)
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.animated import AnimatedSprite
from tests.repository_sprite_files import (
    REPOSITORY_ACTUAL_SPRITE_FILES as ACTUAL_SPRITE_FILES,
)
from tests.repository_sprite_files import repository_sprite_file_id


class TestPixelSaving:
    """Test pixel saving functionality."""

    def test_collect_unique_colors_from_pixels(self):
        """Test that unique colors are correctly extracted from pixel data."""
        test_pixels = [
            (255, 0, 0, 255),  # Red
            (0, 255, 0, 255),  # Green
            (0, 0, 255, 255),  # Blue
            (255, 255, 0, 255),  # Yellow
            (255, 0, 255, 255),  # Magenta
        ]

        unique_colors = collect_unique_colors_from_pixels(test_pixels)

        # Each color keeps its alpha; opaque magenta is a color like the others (format version 2)
        assert unique_colors == set(test_pixels)
        assert len(unique_colors) == 5, f'Expected 5 unique colors, got {len(unique_colors)}'


KEY = TRANSPARENCY_KEY_COLOR
RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
TRANSLUCENT = (10, 20, 30, 128)
GLYPHS = {KEY: '█', RED: 'R', GREEN: 'G', TRANSLUCENT: 'T'}
PIXEL_STRING_CASES = {
    'rgba pixels': ([RED, GREEN, KEY, TRANSLUCENT] * 4, 4, 4),
    'rgb pixels read as opaque': ([(255, 0, 0), (0, 255, 0)] * 6, 4, 3),
    'any alpha 0 is the key': ([(1, 2, 3, 0), (9, 9, 9, 0), RED] * 2, 3, 2),
    'a quantized-away color takes the closest glyph': ([(250, 5, 5, 255), (5, 250, 5, 255)], 2, 1),
    'fewer pixels than the frame': ([RED] * 5, 4, 3),
    'more pixels than the frame': ([RED] * 20, 3, 2),
    'no pixels': ([], 3, 2),
    'no frame': ([], 0, 0),
}


@pytest.fixture
def display():
    """Give AnimatedSprite a real display for loading."""
    pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(96, 64))


class CountingGlyphs(UserDict):
    """A color-to-glyph map that counts how often it is asked for a color."""

    lookups = 0

    def __getitem__(self, key):
        """Count the lookup, then answer it.

        Returns:
            The glyph.

        """
        self.lookups += 1
        return super().__getitem__(key)


class TestPixelStringWorksADistinctPixelOnce:
    """The editor's pixel-string writer finds each distinct pixel's glyph once.

    It converted and looked up every pixel (and, for a color quantized away, searched the whole
    palette for its nearest): the PNG import and the AI frame writer both take this path.
    """

    @pytest.mark.parametrize('case_name', list(PIXEL_STRING_CASES))
    def test_the_string_is_the_per_pixel_string(self, case_name):
        """The same glyphs in the same places, row by row."""
        pixels, width, height = PIXEL_STRING_CASES[case_name]

        assert build_pixel_string_from_pixels(pixels, width, height, GLYPHS) == (
            pixel_string_per_pixel(pixels, width, height, GLYPHS)
        )

    @pytest.mark.parametrize('case_name', list(PIXEL_STRING_CASES))
    def test_the_unique_colors_are_the_per_pixel_colors(self, case_name):
        """The same set of colors."""
        pixels, _width, _height = PIXEL_STRING_CASES[case_name]

        assert collect_unique_colors_from_pixels(pixels) == unique_colors_per_pixel(pixels)

    def test_pixels_with_fewer_than_three_components_are_skipped_when_collecting(self):
        """A pixel too short to be a color is not one."""
        assert collect_unique_colors_from_pixels([(1, 2), RED]) == {RED}

    def test_a_pixel_too_short_to_be_a_color_is_refused_when_writing(self):
        """Writing such a pixel raised ValueError and still does."""
        with pytest.raises(ValueError, match='not enough values'):
            build_pixel_string_from_pixels([(1, 2)], 1, 1, GLYPHS)

    def test_three_colors_in_2304_pixels_are_three_lookups(self):
        """A 48 x 48 frame of three colors asks for three glyphs (it asked 2,304 times)."""
        pixels = [RED, GREEN, TRANSLUCENT] * 768
        glyphs = CountingGlyphs(GLYPHS)

        build_pixel_string_from_pixels(pixels, 48, 48, glyphs)

        assert glyphs.lookups == 3

    def test_every_color_is_converted_once_per_distinct_pixel(self, mocker):
        """``sprite_color`` runs for each distinct pixel, not each pixel."""
        converted = mocker.patch('bitmappy.toml_processing.sprite_color', side_effect=sprite_color)

        build_pixel_string_from_pixels([RED, GREEN] * 1152, 48, 48, GLYPHS)

        assert converted.call_count == 2


@pytest.mark.parametrize('sprite_file', ACTUAL_SPRITE_FILES, ids=repository_sprite_file_id)
def test_every_frame_goes_through_the_editors_pixel_loops_as_the_per_pixel_loops_did(
    sprite_file, display
):
    """Bitmappy's pan, ASCII view and pixel-string writer match their per-pixel loops.

    Each repository frame is panned (right and down, left and up, past the edge), laid out as
    the ASCII view's grid and written as a pixel string and a color set, both ways.
    """
    sprite = AnimatedSprite(str(sprite_file))
    for animation_name, frames in sprite.animations.items():
        for frame_index, frame in enumerate(frames):
            width, height = frame.get_size()
            pixels = frame.read_only_pixels
            where = f'{repository_sprite_file_id(sprite_file)} {animation_name}[{frame_index}]'
            for offset_x, offset_y in [(1, 0), (-3, 2), (0, -1), (width + 2, 0), (0, -height)]:
                assert shift_pixels(
                    pixels=pixels, width=width, height=height, offset_x=offset_x, offset_y=offset_y
                ) == shift_pixels_per_pixel(
                    pixels=pixels, width=width, height=height, offset_x=offset_x, offset_y=offset_y
                ), f'{where} by ({offset_x}, {offset_y})'
            glyph_map = _build_color_to_glyph_map(pixels)
            assert list(glyph_map.items()) == list(color_to_glyph_map_per_pixel(pixels).items()), (
                where
            )
            assert _build_ascii_grid(pixels, width, height, glyph_map) == ascii_grid_per_pixel(
                pixels, width, height, glyph_map
            ), where
            assert collect_unique_colors_from_pixels(pixels) == unique_colors_per_pixel(pixels), (
                where
            )
            # Every second color has a glyph, so the others take their nearest color's
            kept_colors = sorted(collect_unique_colors_from_pixels(pixels))[::2]
            color_to_glyph = {color: chr(0x100 + index) for index, color in enumerate(kept_colors)}
            assert build_pixel_string_from_pixels(pixels, width, height, color_to_glyph) == (
                pixel_string_per_pixel(pixels, width, height, color_to_glyph)
            ), where
