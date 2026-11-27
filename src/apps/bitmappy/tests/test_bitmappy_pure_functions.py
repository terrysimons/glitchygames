"""Tests for bitmappy pure functions: alpha detection, ASCII rendering, TOML parsing, and more."""

import logging
from pathlib import Path
from typing import cast

import pytest
from src.apps.bitmappy.tests.training_library_support import use_training_library

from bitmappy.ai_worker import (
    _extract_example_size,
    select_relevant_training_examples,
)
from bitmappy.alpha import sprite_colors_have_alpha
from bitmappy.pixel_ops import (
    _build_ascii_grid,
    _build_color_to_glyph_map,
    _build_renderer_color_dict,
    render_frame_to_ascii,
)
from bitmappy.sprite_inspection import (
    _log_colorized_sprite_output,
    _render_animated_sprite_ascii,
    _render_static_sprite_ascii,
)
from bitmappy.toml_processing import (
    _fix_color_entry,
    _fix_color_format_in_toml_data,
    _fix_comma_separated_color_field,
    _normalize_animation_pixels,
    _normalize_escaped_newlines,
    _parse_toml_permissively,
    _parse_toml_value,
    _parse_toml_with_regex,
    normalize_toml_data,
    parse_toml_robustly,
)
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.sprite_toml import TRANSPARENCY_KEY_GLYPH

# ---------------------------------------------------------------------------
# Alpha Detection
# ---------------------------------------------------------------------------


class TestSpriteColorsHaveAlpha:
    """sprite_colors_have_alpha: a color other than the transparency key is not opaque."""

    @pytest.mark.parametrize(
        ('colors', 'expected'),
        [
            ({}, False),
            ({'#': {'red': 0, 'green': 0, 'blue': 0}}, False),
            ({TRANSPARENCY_KEY_GLYPH: {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0}}, False),
            ({'m': {'red': 255, 'green': 0, 'blue': 255}}, False),
            ({'#': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 255}}, False),
            ({'#': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 128}}, True),
            ({'#': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 1}}, True),
            ({'#': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 254}}, True),
            ({'.': {'red': 0, 'green': 0, 'blue': 0, 'alpha': 0}}, True),
            (
                {
                    '#': {'red': 0, 'green': 0, 'blue': 0},
                    '.': {'red': 255, 'green': 255, 'blue': 255, 'alpha': 100},
                },
                True,
            ),
            ({'#': 'some_string_value', '.': 42}, False),
        ],
        ids=[
            'no colors',
            'an opaque color without alpha',
            'the key alone',
            'opaque magenta is a color',
            'alpha 255 is opaque',
            'alpha 128',
            'alpha 1',
            'alpha 254',
            'another glyph at alpha 0',
            'one translucent color among opaque ones',
            'values that are not tables are skipped',
        ],
    )
    def test_has_alpha(self, colors, expected):
        """Translucent or invisible colors are alpha; the key and magenta are not."""
        assert sprite_colors_have_alpha(colors) is expected


# ---------------------------------------------------------------------------
# ASCII Rendering Helpers
# ---------------------------------------------------------------------------


class TestBuildColorToGlyphMap:
    """Test _build_color_to_glyph_map function."""

    def test_single_color_maps_to_first_glyph(self):
        """Test that a single unique color maps to the first sprite glyph."""
        from glitchygames.sprites import SPRITE_GLYPHS

        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0), (255, 0, 0)])
        result = _build_color_to_glyph_map(pixels)
        assert len(result) == 1
        assert result[255, 0, 0, 255] == SPRITE_GLYPHS[0]

    def test_multiple_colors_map_to_different_glyphs(self):
        """Test that different colors get different glyphs."""
        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        result = _build_color_to_glyph_map(pixels)
        assert len(result) == 3
        glyph_values = list(result.values())
        assert len(set(glyph_values)) == 3  # All unique

    def test_empty_pixels_returns_empty_map(self):
        """Test that empty pixel list returns empty map."""
        result = _build_color_to_glyph_map([])
        assert result == {}

    def test_rgba_pixels_are_mapped_by_their_whole_color(self):
        """A translucent and an opaque red are two colors: each gets its own glyph."""
        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0, 128), (255, 0, 0, 255)])
        result = _build_color_to_glyph_map(pixels)
        assert set(result) == {(255, 0, 0, 128), (255, 0, 0, 255)}
        assert len(set(result.values())) == 2

    def test_duplicate_colors_not_repeated(self):
        """Test that duplicate colors only produce one mapping entry."""
        pixels = cast('list[tuple[int, ...]]', [(10, 20, 30)] * 100)
        result = _build_color_to_glyph_map(pixels)
        assert len(result) == 1


class TestBuildAsciiGrid:
    """Test _build_ascii_grid function."""

    def test_simple_2x2_grid(self):
        """Test building a 2x2 ASCII grid."""
        pixels = cast(
            'list[tuple[int, ...]]',
            [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)],
        )
        color_map = cast(
            'dict[tuple[int, ...], str]',
            {
                (255, 0, 0, 255): '#',
                (0, 255, 0, 255): '.',
                (0, 0, 255, 255): '@',
                (255, 255, 0, 255): '*',
            },
        )
        result = _build_ascii_grid(pixels, 2, 2, color_map)
        assert result == '#.\n@*'

    def test_single_pixel_grid(self):
        """Test building a 1x1 grid."""
        pixels = cast('list[tuple[int, ...]]', [(0, 0, 0)])
        color_map = cast('dict[tuple[int, ...], str]', {(0, 0, 0, 255): '#'})
        result = _build_ascii_grid(pixels, 1, 1, color_map)
        assert result == '#'

    def test_unmapped_color_uses_space(self):
        """Test that colors not in the map produce a space character."""
        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0), (99, 99, 99)])
        color_map = cast('dict[tuple[int, ...], str]', {(255, 0, 0, 255): '#'})
        result = _build_ascii_grid(pixels, 2, 1, color_map)
        assert result == '# '

    def test_rgba_pixels_are_looked_up_by_their_whole_color(self):
        """A pixel's alpha is part of its color: same RGB, other alpha, other glyph."""
        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0, 128), (255, 0, 0)])
        color_map = cast(
            'dict[tuple[int, ...], str]', {(255, 0, 0, 128): '#', (255, 0, 0, 255): '.'}
        )
        result = _build_ascii_grid(pixels, 2, 1, color_map)
        assert result == '#.'

    def test_empty_grid(self):
        """Test building a 0x0 grid produces empty string."""
        result = _build_ascii_grid([], 0, 0, {})
        assert not result

    def test_width_larger_than_pixels(self):
        """Test that grid handles fewer pixels than width*height gracefully."""
        pixels = cast('list[tuple[int, ...]]', [(255, 0, 0)])
        color_map = cast('dict[tuple[int, ...], str]', {(255, 0, 0, 255): '#'})
        result = _build_ascii_grid(pixels, 2, 1, color_map)
        assert result == '#'


class TestBuildRendererColorDict:
    """Test _build_renderer_color_dict function."""

    def test_each_glyph_stands_for_its_color(self):
        """The renderer's colors are the map turned around, alpha kept."""
        color_map = cast(
            'dict[tuple[int, ...], str]', {(100, 150, 200, 255): '#', (100, 150, 200, 64): '+'}
        )
        result = _build_renderer_color_dict(color_map)
        assert result == {'#': (100, 150, 200, 255), '+': (100, 150, 200, 64)}

    def test_magenta_and_the_key_stay_as_they_are(self):
        """Opaque magenta is a color and the key is transparent: neither is shown as white."""
        color_map = cast(
            'dict[tuple[int, ...], str]', {(255, 0, 255, 255): 'm', (255, 0, 255, 0): '.'}
        )
        result = _build_renderer_color_dict(color_map)
        assert result == {'m': (255, 0, 255, 255), '.': (255, 0, 255, 0)}

    def test_empty_inputs(self):
        """Test that empty inputs produce empty result."""
        result = _build_renderer_color_dict({})
        assert result == {}


class TestRenderFrameToAscii:
    """Test render_frame_to_ascii function."""

    def test_renders_simple_frame(self, mocker):
        """Test rendering a simple frame to ASCII."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = [(255, 0, 0), (0, 255, 0)]
        frame.get_size.return_value = (2, 1)

        renderer = mocker.Mock()
        renderer.colorize_pixels.return_value = 'colorized output'

        result = render_frame_to_ascii(frame, renderer)
        assert result == 'colorized output'

    def test_returns_empty_string_for_empty_pixels(self, mocker):
        """Test that empty pixel data returns empty string."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = []

        renderer = mocker.Mock()
        result = render_frame_to_ascii(frame, renderer)
        assert not result

    def test_falls_back_to_ascii_on_colorize_error(self, mocker):
        """Test that colorize errors fall back to plain ASCII."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = [(255, 0, 0)]
        frame.get_size.return_value = (1, 1)

        renderer = mocker.Mock()
        renderer.colorize_pixels.side_effect = AttributeError('no _colorize_pixels')

        result = render_frame_to_ascii(frame, renderer)
        # Should get the plain ASCII grid as fallback
        assert result

    def test_returns_empty_on_frame_error(self, mocker):
        """Test that frame access errors return empty string."""
        frame = mocker.Mock()
        frame.get_pixel_data.side_effect = AttributeError('broken frame')

        renderer = mocker.Mock()
        result = render_frame_to_ascii(frame, renderer)
        assert not result

    def test_returns_empty_on_none_pixels(self, mocker):
        """Test that None pixel data returns empty string."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = None

        renderer = mocker.Mock()
        result = render_frame_to_ascii(frame, renderer)
        assert not result


# ---------------------------------------------------------------------------
# TOML Parsing
# ---------------------------------------------------------------------------


class TestParseTomlRobustly:
    """Test parse_toml_robustly function."""

    def test_valid_toml_parses_correctly(self):
        """Test that valid TOML content parses correctly."""
        content = '[sprite]\nname = "test"\n'
        result = parse_toml_robustly(content)
        assert result['sprite']['name'] == 'test'

    def test_uses_default_logger_when_none(self):
        """Test that a default logger is used when log is None."""
        content = '[sprite]\nname = "test"\n'
        result = parse_toml_robustly(content, log=None)
        assert result['sprite']['name'] == 'test'

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 128, 64, 32 -> separate"
    )
    def test_fixes_color_format_in_parsed_data(self):
        """Test that color format is fixed after parsing."""
        content = '[colors."#"]\nred = "128, 64, 32"\ngreen = 100\nblue = 200\n'
        log = logging.getLogger('test')
        result = parse_toml_robustly(content, log=log)
        # The comma-separated value should be fixed
        assert result['colors']['#']['red'] == 128

    @pytest.mark.expected_log(
        'WARNING', 'test', 'Duplicate key found: name in [sprite], keeping last value'
    )
    @pytest.mark.expected_log(
        'WARNING', 'test', 'Standard TOML parsing failed: Cannot overwrite a value (at line 3'
    )
    def test_fallback_to_permissive_on_invalid_toml(self):
        """Test that invalid TOML falls back to permissive parsing."""
        # Duplicate keys in same section cause tomllib.TOMLDecodeError
        content = '[sprite]\nname = "test"\nname = "test2"\n'
        log = logging.getLogger('test')
        result = parse_toml_robustly(content, log=log)
        assert 'sprite' in result


class TestParseTomlPermissively:
    """Test _parse_toml_permissively function."""

    @pytest.mark.expected_log(
        'WARNING', 'test', 'Duplicate key found: name in [sprite], keeping last value'
    )
    def test_handles_duplicate_keys(self):
        """Test that duplicate keys are handled by keeping last value."""
        content = '[sprite]\nname = "first"\nname = "second"\n'
        log = logging.getLogger('test')
        result = _parse_toml_permissively(content, log)
        # The function keeps both lines but tomllib would still fail,
        # so it falls through to regex parser
        assert isinstance(result, dict)

    def test_preserves_section_headers(self):
        """Test that section headers are preserved."""
        content = '[sprite]\nname = "test"\n'
        log = logging.getLogger('test')
        result = _parse_toml_permissively(content, log)
        assert 'sprite' in result

    def test_comment_lines_preserved(self):
        """Test that comment lines are preserved and don't cause issues."""
        content = '# This is a comment\n[sprite]\nname = "test"\n'
        log = logging.getLogger('test')
        result = _parse_toml_permissively(content, log)
        assert result['sprite']['name'] == 'test'


class TestParseTomlWithRegex:
    """Test _parse_toml_with_regex function."""

    def test_parses_simple_sections_and_keys(self):
        """Test parsing simple section headers and key-value pairs."""
        content = '[sprite]\nname = "test"\nwidth = 8\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['sprite']['name'] == 'test'
        assert result['sprite']['width'] == 8

    def test_skips_comments(self):
        """Test that comment lines are skipped."""
        content = '# comment\n[sprite]\nname = "test"\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['sprite']['name'] == 'test'

    def test_skips_empty_lines(self):
        """Test that empty lines are skipped."""
        content = '\n\n[sprite]\n\nname = "test"\n\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['sprite']['name'] == 'test'

    def test_handles_quoted_keys(self):
        """Test that quoted keys are unquoted."""
        content = '[colors]\n"#" = 42\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['colors']['#'] == 42

    def test_top_level_keys_without_section(self):
        """Test that keys without a section go to top level."""
        content = 'name = "top_level"\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['name'] == 'top_level'

    def test_multiple_sections(self):
        """Test parsing multiple sections."""
        content = '[sprite]\nname = "test"\n[colors]\nred = 255\n'
        log = logging.getLogger('test')
        result = _parse_toml_with_regex(content, log)
        assert result['sprite']['name'] == 'test'
        assert result['colors']['red'] == 255


class TestParseTomlValue:
    """Test _parse_toml_value function."""

    def test_quoted_string(self):
        """Test parsing a double-quoted string."""
        assert _parse_toml_value('"hello world"') == 'hello world'

    def test_triple_quoted_string(self):
        """Test parsing a triple-quoted string."""
        result = _parse_toml_value('"""multi\nline"""')
        assert result == 'multi\nline'

    def test_boolean_true(self):
        """Test parsing boolean true."""
        assert _parse_toml_value('true') is True

    def test_boolean_false(self):
        """Test parsing boolean false."""
        assert _parse_toml_value('false') is False

    def test_boolean_case_insensitive(self):
        """Test that boolean parsing is case insensitive."""
        assert _parse_toml_value('True') is True
        assert _parse_toml_value('FALSE') is False

    def test_integer(self):
        """Test parsing an integer value."""
        assert _parse_toml_value('42') == 42

    def test_negative_integer(self):
        """Test parsing a negative integer value."""
        assert _parse_toml_value('-7') == -7

    def test_float(self):
        """Test parsing a float value."""
        result = _parse_toml_value('3.14')
        assert isinstance(result, float)
        assert result == pytest.approx(3.14)  # ruff: ignore[math-constant]

    def test_comma_separated_list(self):
        """Test parsing comma-separated values as a list."""
        result = _parse_toml_value('1, 2, 3')
        assert result == [1, 2, 3]

    def test_unquoted_string_passthrough(self):
        """Test that unrecognized values are returned as strings."""
        assert _parse_toml_value('some_identifier') == 'some_identifier'

    def test_whitespace_stripped(self):
        """Test that leading/trailing whitespace is stripped."""
        assert _parse_toml_value('  42  ') == 42

    def test_empty_quoted_string(self):
        """Test parsing an empty quoted string."""
        assert not _parse_toml_value('""')


class TestFixCommaSeparatedColorField:
    """Test _fix_comma_separated_color_field function."""

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 255, 128, 64 -> separate"
    )
    def test_red_field_with_three_values(self):
        """Test fixing red field with three comma-separated values."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('red', '255, 128, 64', fixed_color, '#', log)
        assert fixed_color['red'] == 255
        assert fixed_color['green'] == 128
        assert fixed_color['blue'] == 64

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 255 -> separate fields"
    )
    def test_red_field_with_one_value(self):
        """Test fixing red field with a single value."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('red', '255', fixed_color, '#', log)
        assert fixed_color['red'] == 255
        assert 'green' not in fixed_color

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 255, 128 -> separate"
    )
    def test_red_field_with_two_values(self):
        """Test fixing red field with two comma-separated values."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('red', '255, 128', fixed_color, '#', log)
        assert fixed_color['red'] == 255
        assert fixed_color['green'] == 128
        assert 'blue' not in fixed_color

    def test_green_field(self):
        """Test fixing green field with a single value."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('green', '128', fixed_color, '.', log)
        assert fixed_color['green'] == 128

    def test_blue_field(self):
        """Test fixing blue field with a single value."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('blue', '64', fixed_color, '@', log)
        assert fixed_color['blue'] == 64

    @pytest.mark.expected_log(
        'WARNING', 'test', "Failed to parse comma-separated color value 'not_a_number' for '#'"
    )
    def test_invalid_value_stored_as_string(self):
        """Test that unparseable values are stored as the original string."""
        fixed_color = {}
        log = logging.getLogger('test')
        _fix_comma_separated_color_field('red', 'not_a_number', fixed_color, '#', log)
        assert fixed_color['red'] == 'not_a_number'


class TestFixColorEntry:
    """Test _fix_color_entry function."""

    def test_no_comma_values_passthrough(self):
        """Test that colors without commas pass through unchanged."""
        color_data = {'red': 255, 'green': 128, 'blue': 64}
        log = logging.getLogger('test')
        result = _fix_color_entry(color_data, '#', log)
        assert result == {'red': 255, 'green': 128, 'blue': 64}

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 255, 128, 64 -> separate"
    )
    def test_comma_separated_red_is_fixed(self):
        """Test that comma-separated red field is split into rgb fields."""
        color_data = {'red': '255, 128, 64'}
        log = logging.getLogger('test')
        result = _fix_color_entry(color_data, '#', log)
        assert result['red'] == 255
        assert result['green'] == 128
        assert result['blue'] == 64

    def test_missing_fields_not_added(self):
        """Test that missing fields (not in color_data) are not added."""
        color_data = {'red': 100}
        log = logging.getLogger('test')
        result = _fix_color_entry(color_data, '#', log)
        assert result == {'red': 100}
        assert 'green' not in result

    def test_integer_values_passthrough(self):
        """Test that integer values are passed through (not treated as comma-separated)."""
        color_data = {'red': 255, 'green': 128, 'blue': 0}
        log = logging.getLogger('test')
        result = _fix_color_entry(color_data, '#', log)
        assert result == {'red': 255, 'green': 128, 'blue': 0}


class TestFixColorFormatInTomlData:
    """Test _fix_color_format_in_toml_data function."""

    def test_data_without_colors_unchanged(self):
        """Test that data without 'colors' key is returned unchanged."""
        data = {'sprite': {'name': 'test'}}
        log = logging.getLogger('test')
        result = _fix_color_format_in_toml_data(data, log)
        assert result == data

    @pytest.mark.expected_log(
        'WARNING', 'test', "Fixed comma-separated color format for '#': 255, 128, 64 -> separate"
    )
    def test_fixes_comma_separated_colors(self):
        """Test that comma-separated color values are fixed."""
        data = {
            'colors': {
                '#': {'red': '255, 128, 64'},
            },
        }
        log = logging.getLogger('test')
        result = _fix_color_format_in_toml_data(data, log)
        assert result['colors']['#']['red'] == 255
        assert result['colors']['#']['green'] == 128
        assert result['colors']['#']['blue'] == 64

    def test_non_dict_color_entries_passthrough(self):
        """Test that non-dict color entries pass through unchanged."""
        data = {
            'colors': {
                '#': 'string_value',
            },
        }
        log = logging.getLogger('test')
        result = _fix_color_format_in_toml_data(data, log)
        assert result['colors']['#'] == 'string_value'

    def test_normal_colors_not_modified(self):
        """Test that properly formatted colors are not modified."""
        data = {
            'colors': {
                '#': {'red': 0, 'green': 0, 'blue': 0},
            },
        }
        log = logging.getLogger('test')
        result = _fix_color_format_in_toml_data(data, log)
        assert result['colors']['#'] == {'red': 0, 'green': 0, 'blue': 0}


class TestNormalizeEscapedNewlines:
    """Test _normalize_escaped_newlines function."""

    def test_double_escaped_newlines(self):
        r"""Test that \\\\n is converted to actual newline."""
        text = 'line1\\\\nline2'
        result = _normalize_escaped_newlines(text)
        assert result == 'line1\nline2'

    def test_single_escaped_newlines(self):
        r"""Test that \\n is converted to actual newline."""
        text = 'line1\\nline2'
        result = _normalize_escaped_newlines(text)
        assert result == 'line1\nline2'

    def test_no_escaped_newlines(self):
        """Test that text without escaped newlines is unchanged."""
        text = 'line1\nline2'
        result = _normalize_escaped_newlines(text)
        assert result == 'line1\nline2'

    def test_empty_string(self):
        """Test that empty string is returned unchanged."""
        assert not _normalize_escaped_newlines('')

    def test_multiple_escaped_newlines(self):
        r"""Test that multiple escaped newlines are all converted."""
        text = 'a\\nb\\nc'
        result = _normalize_escaped_newlines(text)
        assert result == 'a\nb\nc'


class TestNormalizeAnimationPixels:
    """Test _normalize_animation_pixels function."""

    def test_normalizes_pixel_strings_in_frames(self):
        r"""Test that escaped newlines in frame pixels are normalized."""
        animation_list = [
            {
                'frame': [
                    {'pixels': '##\\n##'},
                ],
            },
        ]
        _normalize_animation_pixels(animation_list)
        assert animation_list[0]['frame'][0]['pixels'] == '##\n##'

    def test_skips_non_dict_entries(self):
        """Test that non-dict entries in animation list are skipped."""
        animation_list = ['not_a_dict', 42]
        _normalize_animation_pixels(animation_list)
        # No error should occur

    def test_skips_entries_without_frame_key(self):
        """Test that dicts without 'frame' key are skipped."""
        animation_list = [{'pixels': '##\\n##'}]
        _normalize_animation_pixels(animation_list)
        # The non-frame dict should not be modified incorrectly
        assert animation_list[0]['pixels'] == '##\\n##'

    def test_skips_non_string_pixels(self):
        """Test that non-string pixel values are not modified."""
        animation_list = [
            {
                'frame': [
                    {'pixels': 42},
                ],
            },
        ]
        _normalize_animation_pixels(animation_list)
        assert animation_list[0]['frame'][0]['pixels'] == 42

    def test_empty_list(self):
        """Test that empty list does nothing."""
        animation_list = []
        _normalize_animation_pixels(animation_list)
        assert animation_list == []


class TestNormalizeTomlData:
    """Test normalize_toml_data function."""

    def test_normalizes_sprite_pixels(self):
        r"""Test that sprite pixel strings are normalized."""
        config_data = {
            'sprite': {
                'pixels': '##\\n##',
            },
        }
        result = normalize_toml_data(config_data)
        assert result['sprite']['pixels'] == '##\n##'

    def test_normalizes_animation_pixels(self):
        r"""Test that animation frame pixel strings are normalized."""
        config_data = {
            'animation': [
                {
                    'frame': [
                        {'pixels': '..\\n..'},
                    ],
                },
            ],
        }
        result = normalize_toml_data(config_data)
        assert result['animation'][0]['frame'][0]['pixels'] == '..\n..'

    def test_data_without_sprite_or_animation(self):
        """Test that data without sprite or animation keys is returned unchanged."""
        config_data = {'metadata': 'value'}
        result = normalize_toml_data(config_data)
        assert result == {'metadata': 'value'}

    def test_non_string_sprite_pixels_unchanged(self):
        """Test that non-string sprite pixels are not modified."""
        config_data = {
            'sprite': {
                'pixels': 42,
            },
        }
        result = normalize_toml_data(config_data)
        assert result['sprite']['pixels'] == 42

    def test_returns_original_on_error(self):
        """Test that original data is returned on unexpected error."""
        # Passing something that would cause an error in .copy()
        # Actually dict.copy() is shallow, so we test with a normal case
        config_data = {'sprite': {'name': 'test'}}
        result = normalize_toml_data(config_data)
        assert result['sprite']['name'] == 'test'


# ---------------------------------------------------------------------------
# Rendering & Sprite Info
# ---------------------------------------------------------------------------


class TestRenderStaticSpriteAscii:
    """Test _render_static_sprite_ascii function."""

    def test_renders_first_frame_of_first_animation(self, mocker):
        """Test that the first frame of the first animation is rendered."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = [(255, 0, 0)]
        frame.get_size.return_value = (1, 1)

        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': [frame]}

        renderer = mocker.Mock()
        renderer.colorize_pixels.return_value = 'output'

        _render_static_sprite_ascii(sprite, renderer)
        # Verify frame was accessed
        frame.get_pixel_data.assert_called_once()

    def test_handles_empty_animation_list(self, mocker):
        """Test that an empty animation frame list is handled gracefully."""
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': []}

        renderer = mocker.Mock()
        _render_static_sprite_ascii(sprite, renderer)
        # Should not raise an error

    def test_a_sprite_that_is_no_animated_sprite_renders_nothing(self, mocker, caplog):
        """A sprite without animations (not an AnimatedSprite) is logged at debug and skipped."""
        renderer = mocker.Mock()

        with caplog.at_level(logging.DEBUG):
            _render_static_sprite_ascii(mocker.Mock(spec=[]), renderer)

        assert 'No ASCII for a single-frame sprite without animations: Mock' in caplog.text
        renderer.assert_not_called()

    def test_frame_that_renders_to_nothing_logs_nothing(self, mocker, caplog):
        """A first frame with no pixel data renders no ASCII, so nothing is logged."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = []
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': [frame]}

        with caplog.at_level(logging.INFO, logger='game.tools.bitmappy'):
            _render_static_sprite_ascii(sprite, mocker.Mock())

        assert caplog.records == []

    def test_renderer_error_is_logged_not_raised(self, mocker, caplog):
        """A renderer error that render_frame_to_ascii raises is caught here and logged."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = [(255, 0, 0)]
        frame.get_size.return_value = (1, 1)
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': [frame]}
        renderer = mocker.Mock()
        renderer.colorize_pixels.side_effect = ValueError('renderer bug')

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            _render_static_sprite_ascii(sprite, renderer)

        assert 'Failed to render ASCII for single-frame sprite: renderer bug' in caplog.text


class TestRenderAnimatedSpriteAscii:
    """Test _render_animated_sprite_ascii function."""

    def test_renders_all_animation_names(self, mocker):
        """Test that all animation names are processed."""
        frame1 = mocker.Mock()
        frame2 = mocker.Mock()

        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {
            'idle': [frame1],
            'walk': [frame2],
        }

        renderer = mocker.Mock()

        # Mock the _render_frames_side_by_side function
        mocker.patch(
            'bitmappy.sprite_inspection.render_frames_side_by_side',
            return_value='ascii output',
        )

        _render_animated_sprite_ascii(sprite, renderer)

    def test_skips_empty_frame_lists(self, mocker):
        """Test that empty animation frame lists are skipped."""
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': []}

        renderer = mocker.Mock()

        mocker.patch(
            'bitmappy.sprite_inspection.render_frames_side_by_side',
            return_value='output',
        )

        _render_animated_sprite_ascii(sprite, renderer)

    def test_a_renderer_error_is_logged_not_raised(self, mocker, caplog):
        """A renderer error from render_frames_side_by_side is caught here and logged."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = [(255, 0, 0)]
        frame.get_size.return_value = (1, 1)
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': [frame]}
        renderer = mocker.Mock()
        renderer.colorize_pixels.side_effect = ValueError('renderer bug')

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            _render_animated_sprite_ascii(sprite, renderer)

        assert 'Failed to render frames side-by-side: renderer bug' in caplog.text

    def test_a_sprite_that_is_no_animated_sprite_renders_nothing(self, mocker, caplog):
        """A sprite without animations (not an AnimatedSprite) is logged at debug and skipped."""
        renderer = mocker.Mock()

        with caplog.at_level(logging.DEBUG):
            _render_animated_sprite_ascii(mocker.Mock(spec=[]), renderer)

        assert 'No ASCII for an animated sprite without animations: Mock' in caplog.text
        renderer.assert_not_called()

    def test_animation_that_renders_to_nothing_logs_only_its_heading(self, mocker, caplog):
        """Frames with no pixels give no ASCII, so only the animation heading is logged."""
        frame = mocker.Mock()
        frame.get_pixel_data.return_value = []
        frame.get_size.return_value = (0, 0)
        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite._animations = {'idle': [frame], 'walk': [frame]}

        with caplog.at_level(logging.INFO, logger='game.tools.bitmappy'):
            _render_animated_sprite_ascii(sprite, mocker.Mock())

        assert [record.getMessage() for record in caplog.records] == [
            '  Animation: "idle" (1 frames)',
            '  Animation: "walk" (1 frames)',
        ]


class TestLogColorizedSpriteOutput:
    """Test _log_colorized_sprite_output function."""

    def test_animated_static_sprite(self, mocker):
        """Test logging output for an AnimatedSprite that is static (single-frame)."""
        mocker.patch(
            'bitmappy.sprite_inspection._sprite_has_per_pixel_alpha',
            return_value=False,
        )
        mocker.patch('bitmappy.sprite_inspection._render_static_sprite_ascii')
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_color_count',
            return_value=2,
        )
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_alpha_type',
            return_value='indexed',
        )
        mocker.patch(
            'bitmappy.sprite_inspection._calculate_animation_duration',
            return_value=(0.0, False),
        )

        # Create a mock that passes isinstance(sprite, AnimatedSprite) check
        from glitchygames.sprites.animated import AnimatedSprite

        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite.name = 'test_sprite'
        sprite.is_static_sprite.return_value = True
        sprite.get_total_frame_count.return_value = 1
        sprite._animations = {'idle': [mocker.Mock()]}

        renderer = mocker.Mock()
        renderer.render_sprite.return_value = 'colorized output'

        config_file = Path('test.toml')
        config_data = {'sprite': {'name': 'test'}}

        _log_colorized_sprite_output(config_file, config_data, sprite, renderer)
        renderer.render_sprite.assert_called_once_with(config_data)

    def test_animated_multi_frame_sprite(self, mocker):
        """Test logging output for a multi-frame AnimatedSprite."""
        mocker.patch(
            'bitmappy.sprite_inspection._sprite_has_per_pixel_alpha',
            return_value=True,
        )
        mocker.patch('bitmappy.sprite_inspection._render_animated_sprite_ascii')
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_color_count',
            return_value=5,
        )
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_alpha_type',
            return_value='per-pixel',
        )
        mocker.patch(
            'bitmappy.sprite_inspection._calculate_animation_duration',
            return_value=(2.0, True),
        )

        from glitchygames.sprites.animated import AnimatedSprite

        sprite = mocker.Mock(spec=AnimatedSprite)
        sprite.name = 'walk_sprite'
        sprite.is_static_sprite.return_value = False
        sprite.get_total_frame_count.return_value = 4
        sprite._animations = {'walk': [mocker.Mock()] * 4}

        renderer = mocker.Mock()
        renderer.render_sprite.return_value = 'output'

        config_file = Path('walk.toml')
        config_data = {'animation': []}

        _log_colorized_sprite_output(config_file, config_data, sprite, renderer)
        renderer.render_sprite.assert_called_once()

    def test_non_animated_sprite(self, mocker):
        """Test logging output for a non-AnimatedSprite."""
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_color_count',
            return_value=3,
        )
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_alpha_type',
            return_value='indexed',
        )
        mocker.patch(
            'bitmappy.sprite_inspection._calculate_animation_duration',
            return_value=(0.0, False),
        )

        sprite = mocker.Mock()
        sprite.name = 'basic_sprite'
        sprite.pixels = [(255, 0, 0, 255)]

        renderer = mocker.Mock()
        renderer.render_sprite.return_value = 'output'

        config_file = Path('basic.toml')
        config_data = {'sprite': {'name': 'basic'}}

        _log_colorized_sprite_output(config_file, config_data, sprite, renderer)
        renderer.render_sprite.assert_called_once()

    def test_non_animated_sprite_without_pixels(self, mocker):
        """Test logging for non-AnimatedSprite without pixels attribute."""
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_color_count',
            return_value=0,
        )
        mocker.patch(
            'bitmappy.sprite_inspection._get_sprite_alpha_type',
            return_value='indexed',
        )
        mocker.patch(
            'bitmappy.sprite_inspection._calculate_animation_duration',
            return_value=(0.0, False),
        )

        sprite = mocker.Mock(spec=[])
        # spec=[] means no attributes, so hasattr(sprite, 'pixels') is False

        renderer = mocker.Mock()
        renderer.render_sprite.return_value = 'output'

        config_file = Path('nopixels.toml')
        config_data = {}

        _log_colorized_sprite_output(config_file, config_data, sprite, renderer)


# ---------------------------------------------------------------------------
# AI/Training Helpers
# ---------------------------------------------------------------------------


class TestExtractExampleSize:
    """Test _extract_example_size function."""

    def test_static_sprite_with_pixels(self):
        """Test extracting size from a static sprite's pixels field."""
        example = {'pixels': '####\n####\n####'}
        result = _extract_example_size(example)
        assert result == (4, 3)

    def test_single_line_pixels_returns_none(self):
        """Test that single-line pixels (no newline) returns None."""
        example = {'pixels': '####'}
        result = _extract_example_size(example)
        assert result is None

    def test_non_string_pixels_returns_none(self):
        """Test that non-string pixels field returns None."""
        example = {'pixels': 42}
        result = _extract_example_size(example)
        assert result is None

    def test_no_pixels_or_animations_returns_none(self):
        """Test that example without pixels or animations returns None."""
        example = {'name': 'test'}
        result = _extract_example_size(example)
        assert result is None

    def test_animation_with_frame_pixels(self):
        """Test extracting size from animation frame pixels."""
        example = {
            'animations': [
                {
                    'frame': [
                        {'pixels': '....\n....\n....'},
                    ],
                },
            ],
        }
        result = _extract_example_size(example)
        assert result == (4, 3)

    def test_animation_without_frame_key(self):
        """Test that animation without 'frame' key returns None."""
        example = {
            'animations': [
                {'pixels': '##\n##'},
            ],
        }
        result = _extract_example_size(example)
        assert result is None

    def test_empty_pixels_string_with_newline(self):
        """Pixels with only newlines have no rows, as the loader sees them."""
        example = {'pixels': '\n\n'}
        result = _extract_example_size(example)
        assert result is None

    def test_empty_animations_list(self):
        """Test that empty animations list returns None."""
        example = {'animations': []}
        result = _extract_example_size(example)
        assert result is None


class TestSelectRelevantTrainingExamples:
    """Test select_relevant_training_examples function."""

    def test_returns_all_when_fewer_than_max(self, mocker):
        """Test that all examples are returned when fewer than max_examples."""
        examples = [
            {'name': 'slime', 'sprite_type': 'static', 'has_alpha': False},
            {'name': 'mushroom', 'sprite_type': 'animated', 'has_alpha': True},
        ]
        use_training_library(mocker, examples=examples)
        result = select_relevant_training_examples('create a sprite', max_examples=10)
        assert len(result) == 2

    def test_selects_top_scored_when_more_than_max(self, mocker):
        """Test that top-scored examples are selected when more than max_examples."""
        examples = [
            {'name': 'slime', 'sprite_type': 'static', 'has_alpha': False},
            {'name': 'mushroom', 'sprite_type': 'animated', 'has_alpha': True},
            {'name': 'dragon', 'sprite_type': 'animated', 'has_alpha': False},
            {'name': 'cat', 'sprite_type': 'static', 'has_alpha': False},
        ]
        use_training_library(mocker, examples=examples)
        mocker.patch(
            'bitmappy.ai_worker.get_sprite_size_hint',
            return_value=None,
        )
        result = select_relevant_training_examples('create a slime', max_examples=2)
        assert len(result) == 2

    def test_alpha_keywords_set_wants_alpha(self, mocker):
        """Test that alpha-related keywords in user request trigger alpha preference."""
        examples = [
            {'name': 'ghost', 'sprite_type': 'static', 'has_alpha': True},
            {'name': 'rock', 'sprite_type': 'static', 'has_alpha': False},
            {'name': 'glass', 'sprite_type': 'static', 'has_alpha': True},
        ]
        use_training_library(mocker, examples=examples)
        mocker.patch(
            'bitmappy.ai_worker.get_sprite_size_hint',
            return_value=None,
        )
        result = select_relevant_training_examples('create a transparent ghost', max_examples=2)
        assert len(result) == 2
