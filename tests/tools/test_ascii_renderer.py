"""Tests for ascii_renderer module - ASCII rendering of BitmappySprite data."""

import re

import pygame
import pytest

from glitchygames.sprites.sprite_toml import parse_sprite_toml
from glitchygames.tools.ascii_renderer import ASCIIRenderer
from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT, draw_color_over

# One colorized cell: a true color foreground code, its character, the reset
TRUE_COLOR_CELL = re.compile(r'\x1b\[38;2;(\d+);(\d+);(\d+)m(.)\x1b\[0m')
TRANSLUCENT_GREEN = (10, 200, 10)
PREVIEW_ALPHAS = (0, 1, 128, 254, 255)


def cell_colors(colorized_row: str) -> list[tuple[int, int, int]]:
    """Return each colorized cell's displayed color, in order.

    Returns:
        list[tuple[int, int, int]]: One (red, green, blue) per cell.

    """
    return [
        (int(red), int(green), int(blue))
        for red, green, blue, _ in TRUE_COLOR_CELL.findall(colorized_row)
    ]


def drawn_over(color: tuple[int, ...], check: tuple[int, int, int]) -> tuple[int, int, int]:
    """Return what Bitmappy's canvas draws for a color over one check (its drawing rule).

    Returns:
        tuple[int, int, int]: The drawn (red, green, blue).

    """
    cell = pygame.Surface((1, 1))
    cell.fill(check)
    draw_color_over(cell, color=color, rect=(0, 0, 1, 1))
    red, green, blue, _ = cell.get_at((0, 0))
    return (red, green, blue)


@pytest.fixture
def renderer_with_color(mocker):
    """Create an ASCIIRenderer with color support mocked as enabled.

    Returns:
        ASCIIRenderer: Renderer configured with true color support.

    """
    renderer = ASCIIRenderer()
    mocker.patch.object(renderer.detector, 'has_color_support', return_value=True)
    mocker.patch.object(renderer.color_mapper.detector, 'has_color_support', return_value=True)
    # Default to true color for predictable escape codes
    renderer.color_mapper._capability = 'true_color'
    return renderer


@pytest.fixture
def renderer_without_color(mocker):
    """Create an ASCIIRenderer with color support mocked as disabled.

    Returns:
        ASCIIRenderer: Renderer configured without color support.

    """
    renderer = ASCIIRenderer()
    mocker.patch.object(renderer.detector, 'has_color_support', return_value=False)
    mocker.patch.object(renderer.color_mapper.detector, 'has_color_support', return_value=False)
    return renderer


class TestExtractColorsFromTOML:
    """Test ASCIIRenderer.extract_colors_from_toml method."""

    def test_extract_basic_rgb_colors(self):
        """Test extraction of basic RGB color mappings."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0},
                '@': {'red': 0, 'green': 255, 'blue': 0},
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['#'] == (255, 0, 0, 255)
        assert colors['@'] == (0, 255, 0, 255)

    def test_opaque_magenta_is_a_color(self):
        """Opaque magenta is opaque (sprite format version 2): only alpha 0 is transparent."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                'm': {'red': 255, 'green': 0, 'blue': 255},
                '\u2588': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['m'] == (255, 0, 255, 255)
        assert colors['\u2588'] == (255, 0, 255, 0)

    def test_translucent_magenta_keeps_its_alpha(self):
        """Translucent magenta is a color, not the key: it keeps its alpha (the B1 class)."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                'p': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 128},
            }
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['p'] == (255, 0, 255, 128)

    def test_extract_explicit_alpha(self):
        """Test extraction of explicit alpha channel value."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                '#': {'red': 100, 'green': 100, 'blue': 100, 'alpha': 127},
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['#'] == (100, 100, 100, 127)

    def test_extract_alpha_via_a_key(self):
        """Test extraction of alpha via shorthand 'a' key."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                '#': {'red': 50, 'green': 50, 'blue': 50, 'a': 64},
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['#'] == (50, 50, 50, 64)

    def test_extract_no_colors_section(self):
        """Test extraction with no colors section returns empty dict."""
        renderer = ASCIIRenderer()
        toml_data = {'sprite': {'name': 'test'}}
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors == {}

    def test_extract_skips_invalid_color_entries(self):
        """Test that entries missing required RGB keys are skipped."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0},
                '@': {'red': 100},  # Missing green and blue
                '%': 'not_a_dict',  # Not a dict at all
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert '#' in colors
        assert '@' not in colors
        assert '%' not in colors

    def test_extract_default_alpha_is_opaque(self):
        """Test that default alpha is 255 (opaque) when not specified."""
        renderer = ASCIIRenderer()
        toml_data = {
            'colors': {
                '#': {'red': 0, 'green': 0, 'blue': 0},
            },
        }
        colors = renderer.extract_colors_from_toml(toml_data)
        assert colors['#'][3] == 255


class TestExtractPixelsFromTOML:
    """Test ASCIIRenderer.extract_pixels_from_toml method."""

    def test_extract_static_sprite_pixels(self):
        """Test extraction of pixels from a static sprite."""
        renderer = ASCIIRenderer()
        toml_data = {
            'sprite': {'name': 'test', 'pixels': '##\n##'},
        }
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels == '##\n##'

    def test_extract_animated_sprite_first_frame(self):
        """Test extraction of pixels from the first frame of an animated sprite."""
        renderer = ASCIIRenderer()
        toml_data = {
            'animation': [
                {
                    'namespace': 'walk',
                    'frame': [
                        {'pixels': 'AB\nCD'},
                        {'pixels': 'EF\nGH'},
                    ],
                },
            ],
        }
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels == 'AB\nCD'

    def test_extract_returns_none_when_no_pixels(self):
        """Test that None is returned when no pixels data exists."""
        renderer = ASCIIRenderer()
        toml_data = {'sprite': {'name': 'test'}}
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels is None

    def test_extract_returns_none_for_empty_data(self):
        """Test that None is returned for completely empty data."""
        renderer = ASCIIRenderer()
        pixels = renderer.extract_pixels_from_toml({})
        assert pixels is None

    def test_extract_returns_none_for_empty_animation(self):
        """Test that None is returned when animation list is empty."""
        renderer = ASCIIRenderer()
        toml_data = {'animation': []}
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels is None

    def test_extract_returns_none_for_animation_no_frames(self):
        """Test that None is returned when animation has no frames."""
        renderer = ASCIIRenderer()
        toml_data = {'animation': [{'namespace': 'walk', 'frame': []}]}
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels is None

    def test_extract_returns_none_when_first_frame_has_no_pixels(self):
        """Only the first frame is read; without pixels there, later frames are not used."""
        renderer = ASCIIRenderer()
        toml_data = {
            'animation': [
                {'namespace': 'walk', 'frame': [{'frame_index': 0}, {'pixels': 'EF\nGH'}]},
            ],
        }
        pixels = renderer.extract_pixels_from_toml(toml_data)
        assert pixels is None


class TestColorizePixels:
    """Test ASCIIRenderer.colorize_pixels method."""

    def test_colorize_returns_raw_pixels_without_color_support(self, renderer_without_color):
        """Test that pixels are returned unmodified without color support."""
        pixels = '##\n##'
        colors = {'#': (255, 0, 0, 255)}
        result = renderer_without_color.colorize_pixels(pixels, colors)
        assert result == pixels

    def test_colorize_pixels_keeps_unshared_indentation(self, renderer_with_color):
        """Rows keep leading spaces that only some rows have, as the loader does."""
        colors = {'#': (255, 0, 0, 255)}
        plain = renderer_with_color.colorize_pixels(' #\n##', colors)
        first_row, second_row = plain.split('\n')
        assert first_row.count('\033[38;2;255;0;0m') == 1
        assert second_row.count('\033[38;2;255;0;0m') == 2
        assert not first_row.startswith('\033[38;2;255;0;0m')

    def test_colorize_opaque_pixels(self, renderer_with_color):
        """Test colorization of fully opaque pixels."""
        pixels = '#'
        colors = {'#': (255, 0, 0, 255)}
        result = renderer_with_color.colorize_pixels(pixels, colors)
        # Should contain color code, block char, and reset code
        assert '\033[38;2;255;0;0m' in result
        assert '\033[0m' in result

    def test_colorize_transparent_pixels(self, renderer_with_color):
        """Test colorization of fully transparent pixels (alpha=0)."""
        pixels = '.'
        colors = {'.': (255, 0, 255, 0)}
        result = renderer_with_color.colorize_pixels(pixels, colors)
        # A transparent pixel shows its check: the top-left one is light
        assert cell_colors(result) == [CHECKERBOARD_LIGHT]

    def test_colorize_semi_transparent_below_threshold(self, renderer_with_color):
        """Test colorization of semi-transparent pixels below alpha threshold."""
        pixels = '#'
        # Alpha = 50, which is below ALPHA_TRANSPARENCY_THRESHOLD (128)
        colors = {'#': (200, 100, 50, 50)}
        result = renderer_with_color.colorize_pixels(pixels, colors)
        # Should use transparency char with adjusted colors
        assert '\033[' in result
        assert '\033[0m' in result

    def test_colorize_semi_transparent_above_threshold(self, renderer_with_color):
        """Test colorization of semi-transparent pixels above alpha threshold."""
        pixels = '#'
        # Alpha = 200, above ALPHA_TRANSPARENCY_THRESHOLD but below 255
        colors = {'#': (200, 100, 50, 200)}
        result = renderer_with_color.colorize_pixels(pixels, colors)
        # The color blended over its (light) check, as the canvas draws it
        assert cell_colors(result) == [drawn_over((200, 100, 50, 200), CHECKERBOARD_LIGHT)]

    def test_colorize_multiline_pixels(self, renderer_with_color):
        """Test colorization of multiline pixel data."""
        pixels = '#@\n@#'
        colors = {
            '#': (255, 0, 0, 255),
            '@': (0, 255, 0, 255),
        }
        result = renderer_with_color.colorize_pixels(pixels, colors)
        lines = result.split('\n')
        assert len(lines) == 2

    def test_colorize_unmapped_character(self, renderer_with_color):
        """An unmapped character passes through, uncolored."""
        pixels = 'X'
        colors = {'#': (255, 0, 0, 255)}
        result = renderer_with_color.colorize_pixels(pixels, colors)
        # 'X' is not in colors, should pass through
        assert 'X' in result


class TestTransparencyShowsOverChecks:
    """A preview cell shows its color as Bitmappy's canvas draws it over a two-tone checkerboard.

    The checks alternate cell by cell, the top-left one light, in the canvas's two shades; a
    translucent color blends over its cell's check, alpha 0 shows the check, opaque draws as is.
    """

    @pytest.mark.parametrize('alpha', PREVIEW_ALPHAS)
    def test_each_cell_is_its_color_drawn_over_its_check(self, renderer_with_color, alpha):
        """Over a light then a dark check, and the next row starting dark."""
        color = (*TRANSLUCENT_GREEN, alpha)
        colorized = renderer_with_color.colorize_pixels('gg\ngg', {'g': color})

        first_row, second_row = colorized.split('\n')
        light, dark = drawn_over(color, CHECKERBOARD_LIGHT), drawn_over(color, CHECKERBOARD_DARK)
        assert cell_colors(first_row) == [light, dark]
        assert cell_colors(second_row) == [dark, light]

    def test_opaque_magenta_draws_magenta_and_the_key_shows_the_check(self, renderer_with_color):
        """In sprite format version 2 opaque magenta is a color; only alpha 0 is transparent."""
        document = parse_sprite_toml(
            text=(
                '[glitchygames]\nkind = "sprite"\nversion = 2\n\n[sprite]\nname = "x"\n'
                'pixels = "\u2588m"\n\n'
                '[colors."\u2588"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n\n'
                '[colors.m]\nred = 255\ngreen = 0\nblue = 255\n'
            ),
            source_name='test',
        )
        colors = renderer_with_color.extract_colors_from_toml(document)

        colorized = renderer_with_color.colorize_pixels(document['sprite']['pixels'], colors)

        assert colors['m'] == (255, 0, 255, 255)
        assert cell_colors(colorized) == [CHECKERBOARD_LIGHT, (255, 0, 255)]

    def test_a_padded_pixel_shows_its_check(self, renderer_with_color):
        """A row shorter than the others is padded with transparent pixels: they show the check."""
        colorized = renderer_with_color.colorize_pixels('gg\ng', {'g': (1, 2, 3, 255)})

        assert cell_colors(colorized.split('\n')[1]) == [(1, 2, 3), CHECKERBOARD_LIGHT]


class TestUnmappedCharacters:
    """A character with no color passes through as it is, whatever the colors hold."""

    def test_a_dot_passes_through_even_with_magenta_in_the_colors(self, renderer_with_color):
        """The version 0 rule ('.' is transparent when magenta is a color) is gone."""
        colors = {'#': (255, 0, 255, 0)}
        result = renderer_with_color.colorize_pixels('#.', colors)
        assert result.endswith('.')
        assert cell_colors(result) == [CHECKERBOARD_LIGHT]

    def test_other_characters_pass_through(self, renderer_with_color):
        """An unknown character is kept, uncolored, between colored cells."""
        colors = {'#': (255, 0, 0, 255)}
        result = renderer_with_color.colorize_pixels('#X#', colors)
        assert 'X' in result
        assert cell_colors(result) == [(255, 0, 0), (255, 0, 0)]


class TestColorizeColorsSection:
    """Test ASCIIRenderer._colorize_colors_section method."""

    def test_plain_format_without_color_support(self, renderer_without_color):
        """Test plain TOML format when colors are not supported."""
        colors = {'#': (255, 0, 0)}
        result = renderer_without_color._colorize_colors_section(colors)
        assert '[colors]' in result
        assert '[colors."#"]' in result
        assert 'red = 255' in result
        assert 'green = 0' in result
        assert 'blue = 0' in result

    def test_colorized_format_with_color_support(self, renderer_with_color):
        """Test colorized output when colors are supported."""
        colors = {'#': (255, 0, 0)}
        result = renderer_with_color._colorize_colors_section(colors)
        assert '[colors]' in result
        assert '\033[38;2;255;0;0m' in result
        assert '\033[0m' in result
        assert 'red = 255' in result

    def test_multiple_colors_section(self, renderer_without_color):
        """Test colors section with multiple color entries."""
        colors = {
            '#': (255, 0, 0),
            '@': (0, 255, 0),
        }
        result = renderer_without_color._colorize_colors_section(colors)
        assert '[colors."#"]' in result
        assert '[colors."@"]' in result

    def test_empty_colors_section(self, renderer_without_color):
        """Test colors section with no color entries."""
        result = renderer_without_color._colorize_colors_section({})
        assert result == '[colors]'


class TestTransparentPixelCharacter:
    """A transparent pixel is a block in color and its own glyph without color."""

    def test_with_color_support(self, renderer_with_color):
        """In color, a transparent pixel is a block showing its check."""
        result = renderer_with_color.colorize_pixels('.', {'.': (255, 0, 255, 0)})
        assert TRUE_COLOR_CELL.findall(result) == [(*map(str, CHECKERBOARD_LIGHT), '\u2588')]

    def test_without_color_support(self, renderer_without_color):
        """Without color, the pixels are returned as their glyphs."""
        result = renderer_without_color.colorize_pixels('.#', {'.': (255, 0, 255, 0)})
        assert result == '.#'


class TestGetPixelChar:
    """Test ASCIIRenderer._get_pixel_char method."""

    def test_always_returns_block_char(self):
        """Test that _get_pixel_char always returns the full block character."""
        renderer = ASCIIRenderer()
        assert renderer._get_pixel_char('#') == '\u2588'
        assert renderer._get_pixel_char('@') == '\u2588'
        assert renderer._get_pixel_char('.') == '\u2588'


class TestRenderSprite:
    """Test ASCIIRenderer.render_sprite method."""

    def test_render_complete_sprite(self, renderer_without_color):
        """Test rendering a complete sprite without color support."""
        sprite_data = {
            'sprite': {'name': 'test_sprite', 'pixels': '##\n##'},
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0},
            },
        }
        result = renderer_without_color.render_sprite(sprite_data)
        assert '[sprite]' in result
        assert 'name = "test_sprite"' in result
        assert 'pixels = """' in result
        assert '##' in result
        assert '"""' in result

    def test_render_sprite_no_pixels(self, renderer_without_color):
        """Test rendering a sprite with no pixel data returns fallback message."""
        sprite_data = {
            'sprite': {'name': 'empty'},
            'colors': {},
        }
        result = renderer_without_color.render_sprite(sprite_data)
        assert result == 'No pixels data found'

    def test_render_sprite_caching(self, renderer_without_color):
        """Test that render_sprite caches results."""
        sprite_data = {
            'sprite': {'name': 'cached', 'pixels': '#'},
            'colors': {'#': {'red': 0, 'green': 0, 'blue': 0}},
        }
        first_result = renderer_without_color.render_sprite(sprite_data)
        second_result = renderer_without_color.render_sprite(sprite_data)
        assert first_result == second_result
        # Verify cache was populated
        assert len(renderer_without_color._render_cache) == 1

    def test_render_sprite_with_color_support(self, renderer_with_color):
        """Test rendering a sprite with color support produces escape codes."""
        sprite_data = {
            'sprite': {'name': 'colorful', 'pixels': '#'},
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0},
            },
        }
        result = renderer_with_color.render_sprite(sprite_data)
        assert '[sprite]' in result
        assert '\033[' in result  # Contains escape codes

    def test_render_sprite_without_sprite_section(self, renderer_without_color):
        """Test rendering when sprite_data has animation but no sprite section."""
        sprite_data = {
            'animation': [
                {
                    'namespace': 'walk',
                    'frame': [{'pixels': 'AB\nCD'}],
                },
            ],
            'colors': {
                'A': {'red': 255, 'green': 0, 'blue': 0},
                'B': {'red': 0, 'green': 255, 'blue': 0},
                'C': {'red': 0, 'green': 0, 'blue': 255},
                'D': {'red': 255, 'green': 255, 'blue': 0},
            },
        }
        result = renderer_without_color.render_sprite(sprite_data)
        # No [sprite] section, so output_lines is empty but pixels were found
        # The method only adds output when 'sprite' key is in sprite_data
        assert '[sprite]' not in result

    def test_render_sprite_with_name_only(self, renderer_without_color):
        """Test rendering a sprite with name and pixels but minimal colors."""
        sprite_data = {
            'sprite': {'pixels': '#'},
            'colors': {},
        }
        result = renderer_without_color.render_sprite(sprite_data)
        assert '[sprite]' in result
        assert 'name =' not in result  # No name key
        assert 'pixels = """' in result


class TestClearCache:
    """Test ASCIIRenderer.clear_cache method."""

    def test_clear_cache_empties_render_cache(self):
        """Test that clear_cache empties the render cache."""
        renderer = ASCIIRenderer()
        renderer._render_cache['test_key'] = 'test_value'
        renderer.color_mapper._color_cache[255, 0, 0] = '\033[31m'

        renderer.clear_cache()

        assert renderer._render_cache == {}
        assert renderer.color_mapper._color_cache == {}

    def test_clear_cache_also_clears_color_mapper(self):
        """Test that clear_cache also clears the color mapper's cache."""
        renderer = ASCIIRenderer()
        renderer.color_mapper._capability = 'true_color'

        renderer.clear_cache()

        assert renderer.color_mapper._capability is None
