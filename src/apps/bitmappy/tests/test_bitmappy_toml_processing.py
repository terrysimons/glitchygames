"""Tests for bitmappy.toml_processing.

Covers the permissive regex TOML parser's edge cases, the color-field repair helpers, and the
shared color quantization, glyph mapping and TOML generation utilities used by the PNG import
(file_io) and the AI integration (ai_manager).
"""

import logging
import tomllib
from typing import Any

import pytest

from bitmappy.constants import TRANSPARENT_GLYPH
from bitmappy.toml_processing import (
    _ensure_array_of_tables,
    _fix_comma_separated_color_field,
    _fix_list_color_field,
    _is_sub_path,
    _parse_toml_with_regex,
    _strip_inline_comment,
    build_color_to_glyph_mapping,
    build_pixel_string_from_pixels,
    collect_unique_colors_from_pixels,
    color_distance,
    normalize_toml_data,
    quantize_colors_if_needed,
    sprite_color,
    sprite_text_from_pixels,
)
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites import CORE_SPRITE_GLYPHS, SPRITE_GLYPHS
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text

LOG = logging.getLogger('test.toml_processing')


# ---------------------------------------------------------------------------
# Regex parser edge cases
# ---------------------------------------------------------------------------


class TestParseTomlWithRegexEdgeCases:
    """Edge cases of the last-resort regex TOML parser."""

    def test_section_under_an_array_of_tables_nests_in_its_last_entry(self):
        """A [animation.extra] header after [[animation]] goes into the last animation."""
        content = '[[animation]]\nnamespace = "idle"\n[animation.extra]\nspeed = 2\n'

        data = _parse_toml_with_regex(content, LOG)

        assert data == {'animation': [{'namespace': 'idle', 'extra': {'speed': 2}}]}

    def test_section_outside_the_array_path_leaves_the_array(self):
        """A [colors] header after [[animation]] starts a top-level table again."""
        content = '[[animation]]\nnamespace = "idle"\n[colors]\ncount = 1\n'

        data = _parse_toml_with_regex(content, LOG)

        assert data == {'animation': [{'namespace': 'idle'}], 'colors': {'count': 1}}

    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        "Failed to parse line 4: c = 2 - 'int' object does not support item",
    )
    def test_key_under_a_scalar_section_is_skipped_with_a_warning(self, caplog):
        """A key whose section path runs through a scalar value cannot be stored."""
        content = '[a]\nb = 1\n[a.b]\nc = 2\n'

        with caplog.at_level(logging.WARNING, logger=LOG.name):
            data = _parse_toml_with_regex(content, LOG)

        assert data == {'a': {'b': 1}}
        assert any('Failed to parse line 4' in message for message in caplog.messages)

    def test_unterminated_multiline_string_reads_to_the_end(self):
        """A triple-quoted string with no closing quotes takes every remaining line."""
        content = '[sprite]\npixels = """\n##\n..'

        data = _parse_toml_with_regex(content, LOG)

        assert data == {'sprite': {'pixels': '\n##\n..'}}

    @pytest.mark.expected_log('WARNING', 'test.toml_processing', 'Skipped section header at line 3')
    @pytest.mark.expected_log(
        'WARNING', 'test.toml_processing', 'Skipped line 4 under a skipped section header'
    )
    @pytest.mark.parametrize(
        ('header', 'expected_data'),
        [
            # A section under a key that already holds a non-table value (TypeError before)
            ('[a.b]', {'a': 2, 'kept': {'d': 3}}),
            ('[[a.b]]', {'a': 2, 'kept': {'d': 3}}),
            # A quoted key with no closing quote (ValueError before)
            ('["unterminated]', {'a': 2, 'kept': {'d': 3}}),
            ('[["unterminated]]', {'a': 2, 'kept': {'d': 3}}),
        ],
        ids=['section-under-a-value', 'array-under-a-value', 'unterminated', 'array-unterminated'],
    )
    def test_section_header_that_cannot_be_placed_is_skipped(self, caplog, header, expected_data):
        """A header it cannot place is skipped with its keys; parsing goes on (BUGS.md #177).

        Its keys must not land in the section before it, and the next header starts afresh.
        """
        content = f'a = 1\na = 2\n{header}\nc = 1\n[kept]\nd = 3\n'

        with caplog.at_level(logging.WARNING, logger=LOG.name):
            data = _parse_toml_with_regex(content, LOG)

        assert data == expected_data
        assert any('Skipped section header at line 3' in message for message in caplog.messages)
        assert any('Skipped line 4' in message for message in caplog.messages)

    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        'Skipped line 4 under a skipped section header: pixels = """',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        "Skipped section header at line 3: [a.b] - argument of type 'int' is",
    )
    def test_multiline_string_under_a_skipped_section_is_skipped_whole(self):
        """A skipped section's triple-quoted value is read and dropped, not parsed as lines."""
        content = 'a = 1\na = 2\n[a.b]\npixels = """\n[fake]\nx = 1\n"""\n[kept]\nd = 3\n'

        data = _parse_toml_with_regex(content, LOG)

        assert data == {'a': 2, 'kept': {'d': 3}}

    @pytest.mark.expected_log('WARNING', 'test.toml_processing', 'Unrecognized line 2: junk')
    def test_unrecognized_line_is_ignored(self, caplog):
        """A line that is neither a header nor key = value is reported and skipped."""
        with caplog.at_level(logging.WARNING, logger=LOG.name):
            data = _parse_toml_with_regex('[sprite]\njunk\n', LOG)

        assert data == {'sprite': {}}
        assert any('Unrecognized line 2' in message for message in caplog.messages)


class TestIsSubPath:
    """Test _is_sub_path."""

    def test_longer_path_with_the_same_prefix_is_a_sub_path(self):
        """['animation', 'frame'] is under ['animation']."""
        assert _is_sub_path(['animation'], ['animation', 'frame']) is True

    def test_longer_path_with_a_different_prefix_is_not_a_sub_path(self):
        """['colors', 'x'] is not under ['animation']."""
        assert _is_sub_path(['animation'], ['colors', 'x']) is False

    def test_same_length_path_is_not_a_sub_path(self):
        """A path is not a sub path of itself."""
        assert _is_sub_path(['animation'], ['animation']) is False


class TestEnsureArrayOfTables:
    """Test _ensure_array_of_tables."""

    def test_missing_intermediate_key_is_created_as_a_table(self):
        """[[animation.frame]] with no animation yet creates animation as a table."""
        data: dict = {}

        _ensure_array_of_tables(data, ['animation', 'frame'])

        assert data == {'animation': {'frame': [{}]}}

    def test_existing_scalar_table_is_replaced_by_an_array(self):
        """A key that already holds a table becomes a one-entry array."""
        data: dict = {'frame': {'old': 1}}

        _ensure_array_of_tables(data, ['frame'])

        assert data == {'frame': [{}]}

    def test_intermediate_array_navigates_into_its_last_entry(self):
        """[[animation.frame]] appends to the frame list of the last animation."""
        data: dict = {'animation': [{'namespace': 'a'}, {'namespace': 'b'}]}

        _ensure_array_of_tables(data, ['animation', 'frame'])

        assert data == {'animation': [{'namespace': 'a'}, {'namespace': 'b', 'frame': [{}]}]}


class TestStripInlineComment:
    """Test _strip_inline_comment."""

    def test_unquoted_value_is_cut_at_the_comment(self):
        """An unquoted value loses everything from the first '#'."""
        assert _strip_inline_comment('5 # five') == '5'

    def test_quoted_value_keeps_hashes_inside_the_quotes(self):
        """A '#' inside the quoted string is part of the value."""
        assert _strip_inline_comment('"#" # glyph') == '"#"'

    def test_quoted_value_without_a_comment_is_unchanged(self):
        """A quoted value with nothing after it is returned as is."""
        assert _strip_inline_comment('"abc"') == '"abc"'

    def test_unclosed_quote_is_returned_unchanged(self):
        """A value with no closing quote cannot hold a comment."""
        assert _strip_inline_comment('"abc # not a comment') == '"abc # not a comment'

    def test_unquoted_value_without_a_comment_is_unchanged(self):
        """An unquoted value with no '#' is returned as is."""
        assert _strip_inline_comment('42') == '42'


# ---------------------------------------------------------------------------
# Color field repair
# ---------------------------------------------------------------------------


class TestFixCommaSeparatedColorFieldBranches:
    """Branches of _fix_comma_separated_color_field not covered elsewhere."""

    def test_field_other_than_red_green_or_blue_sets_nothing(self):
        """An alpha field with comma-separated values is not one this repair handles."""
        fixed_color: dict = {}

        _fix_comma_separated_color_field('alpha', '1, 2', fixed_color, 'x', LOG)

        assert fixed_color == {}

    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        "Failed to parse comma-separated color value '7,' for 'x': invalid",
    )
    def test_unparseable_value_keeps_the_raw_string(self):
        """'7,' has an empty second value, so red keeps the raw string."""
        fixed_color: dict = {}

        _fix_comma_separated_color_field('red', '7,', fixed_color, 'x', LOG)

        assert fixed_color == {'red': '7,'}


class TestFixListColorField:
    """Test _fix_list_color_field."""

    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        "Fixed list color format for 'x': [255, 128, 0] -> separate fields",
    )
    def test_red_with_three_values_splits_into_all_fields(self):
        """[255, 128, 0] under red becomes red, green and blue."""
        fixed_color: dict = {}

        _fix_list_color_field('red', [255, 128, 0], fixed_color, 'x', LOG)

        assert fixed_color == {'red': 255, 'green': 128, 'blue': 0}

    @pytest.mark.expected_log(
        'WARNING', 'test.toml_processing', "Fixed list color format for 'x': [9] -> separate fields"
    )
    def test_red_with_one_value_sets_only_red(self):
        """[9] under red sets red alone."""
        fixed_color: dict = {}

        _fix_list_color_field('red', [9], fixed_color, 'x', LOG)

        assert fixed_color == {'red': 9}

    @pytest.mark.expected_log(
        'WARNING',
        'test.toml_processing',
        "Fixed list color format for 'x': [9, 8] -> separate fields",
    )
    def test_red_with_two_values_sets_red_and_green(self):
        """[9, 8] under red sets red and green."""
        fixed_color: dict = {}

        _fix_list_color_field('red', [9, 8], fixed_color, 'x', LOG)

        assert fixed_color == {'red': 9, 'green': 8}

    def test_green_and_blue_take_their_first_value(self):
        """Lists under green and blue keep their first number."""
        fixed_color: dict = {}

        _fix_list_color_field('green', [10, 11], fixed_color, 'x', LOG)
        _fix_list_color_field('blue', [12.7], fixed_color, 'x', LOG)

        assert fixed_color == {'green': 10, 'blue': 12}

    def test_list_without_numbers_sets_nothing(self):
        """A list of strings has no usable value."""
        fixed_color: dict = {}

        _fix_list_color_field('blue', ['x'], fixed_color, 'x', LOG)
        _fix_list_color_field('red', ['x'], fixed_color, 'x', LOG)

        assert fixed_color == {}


# ---------------------------------------------------------------------------
# Shared color utilities
# ---------------------------------------------------------------------------


class TestNormalizeTomlDataErrors:
    """Error handling of normalize_toml_data."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Error normalizing TOML data: argument of type 'NoneType' is not a",
    )
    def test_malformed_sprite_section_returns_the_input_unchanged(self):
        """A sprite section that is not a table cannot be normalized."""
        config_data = {'sprite': None}

        assert normalize_toml_data(config_data) is config_data


class TestNormalizeTomlDataLeavesTheInputAlone:
    """normalize_toml_data never changes the caller's data (BUGS.md #177)."""

    def test_nested_pixels_are_normalized_in_a_copy(self):
        """The caller's nested sprite and animation tables keep their escaped newlines."""
        config_data: dict[str, Any] = {
            'sprite': {'pixels': 'ab\\ncd'},
            'animation': [{'frame': [{'pixels': 'ef\\ngh'}]}],
        }

        normalized = normalize_toml_data(config_data)

        assert normalized['sprite']['pixels'] == 'ab\ncd'
        assert normalized['animation'][0]['frame'][0]['pixels'] == 'ef\ngh'
        assert config_data['sprite']['pixels'] == 'ab\\ncd'
        assert config_data['animation'][0]['frame'][0]['pixels'] == 'ef\\ngh'

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy',
        "Error normalizing TOML data: 'NoneType' object is not iterable",
    )
    def test_an_error_part_way_leaves_the_input_unnormalized(self):
        """Sprite pixels normalized before an animation error do not leak into the input."""
        config_data: dict[str, Any] = {
            'sprite': {'pixels': 'ab\\ncd'},
            'animation': [{'frame': None}],
        }

        result = normalize_toml_data(config_data)

        assert result is config_data
        assert config_data['sprite']['pixels'] == 'ab\\ncd'


class TestColorDistance:
    """Test color_distance."""

    def test_returns_the_squared_euclidean_distance(self):
        """(0, 0, 0) to (1, 2, 3) is 1 + 4 + 9."""
        assert color_distance((0, 0, 0), (1, 2, 3)) == 14

    def test_identical_colors_are_zero_apart(self):
        """A color is at distance 0 from itself."""
        assert color_distance((5, 6, 7), (5, 6, 7)) == 0


class TestSpriteColor:
    """Test sprite_color: a pixel's color as the sprite draws it."""

    @pytest.mark.parametrize(
        ('pixel', 'expected'),
        [
            ((1, 2, 3), (1, 2, 3, 255)),
            ((1, 2, 3, 255), (1, 2, 3, 255)),
            ((1, 2, 3, 128), (1, 2, 3, 128)),
            ((255, 0, 255), (255, 0, 255, 255)),
            ((255, 0, 255, 255), (255, 0, 255, 255)),
            ((1, 2, 3, 0), TRANSPARENCY_KEY_COLOR),
            (TRANSPARENCY_KEY_COLOR, TRANSPARENCY_KEY_COLOR),
        ],
        ids=['rgb', 'opaque', 'translucent', 'rgb magenta', 'opaque magenta', 'alpha 0', 'key'],
    )
    def test_only_alpha_zero_is_the_key(self, pixel, expected):
        """Alpha 0 is the key whatever the color; every other alpha, magenta too, is kept."""
        assert sprite_color(pixel) == expected


class TestQuantizeColorsIfNeeded:
    """Test quantize_colors_if_needed."""

    def test_colors_within_the_limit_are_returned_unchanged(self):
        """Fewer colors than the limit need no quantization."""
        colors = {(0, 0, 0, 255), (255, 255, 255, 255)}

        assert quantize_colors_if_needed(colors, max_colors=2) is colors

    def test_the_key_keeps_its_own_slot(self):
        """Two colors and the key with a limit of two: the colors share one group, the key stays."""
        colors = {(0, 0, 0, 255), (1, 1, 1, 255), TRANSPARENCY_KEY_COLOR}

        result = quantize_colors_if_needed(colors, max_colors=2)

        assert len(result) == 2
        assert TRANSPARENCY_KEY_COLOR in result
        assert result <= colors

    def test_near_colors_merge_into_one_group(self):
        """Colors closer than the grouping threshold collapse into one representative."""
        colors = {(10, 10, 10, 255), (11, 11, 11, 255), (12, 12, 12, 255), (250, 250, 250, 255)}

        result = quantize_colors_if_needed(colors, max_colors=3)

        assert len(result) == 2
        assert (250, 250, 250, 255) in result
        assert len(result & {(10, 10, 10, 255), (11, 11, 11, 255), (12, 12, 12, 255)}) == 1

    def test_far_colors_beyond_the_group_limit_join_the_closest_group(self):
        """When every group slot is used, a far color still joins its closest group."""
        colors = {(0, 0, 0, 255), (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)}

        result = quantize_colors_if_needed(colors, max_colors=2)

        assert len(result) == 2
        assert result <= colors

    @pytest.mark.parametrize(
        ('colors', 'max_colors'),
        [
            ({(0, 0, 0, 255), (255, 255, 255, 255), TRANSPARENCY_KEY_COLOR}, 1),
            ({(0, 0, 0, 255), (255, 255, 255, 255)}, 0),
        ],
        ids=['the key takes the only slot', 'no slot'],
    )
    def test_no_room_for_colors_raises_a_clear_error(self, colors, max_colors):
        """A limit that leaves no slot for colors is refused clearly (BUGS.md #109)."""
        with pytest.raises(ValueError, match='leaves no palette slot for colors'):
            quantize_colors_if_needed(colors, max_colors=max_colors)

    def test_logs_through_the_given_logger(self, caplog):
        """Quantization reports its result on the logger passed in."""
        colors = {(0, 0, 0, 255), (255, 255, 255, 255)}

        with caplog.at_level(logging.INFO, logger=LOG.name):
            quantize_colors_if_needed(colors, max_colors=1, log=LOG)

        assert any('Quantized to 1 representative colors' in m for m in caplog.messages)


class TestBuildColorToGlyphMapping:
    """Test build_color_to_glyph_mapping."""

    def test_colors_get_glyphs_in_sorted_color_order(self):
        """Colors are assigned SPRITE_GLYPHS in ascending color order."""
        mapping = build_color_to_glyph_mapping({(9, 9, 9, 255), (1, 1, 1, 255)})

        assert mapping == {(1, 1, 1, 255): SPRITE_GLYPHS[0], (9, 9, 9, 255): SPRITE_GLYPHS[1]}

    def test_the_key_gets_the_block_and_opaque_magenta_a_glyph_of_its_own(self):
        """Only the key is the block; opaque magenta is an ordinary color."""
        mapping = build_color_to_glyph_mapping(
            {TRANSPARENCY_KEY_COLOR, (255, 0, 255, 255)},
            log=LOG,
        )

        assert mapping == {
            TRANSPARENCY_KEY_COLOR: TRANSPARENT_GLYPH,
            (255, 0, 255, 255): SPRITE_GLYPHS[0],
        }

    def test_without_the_single_char_limit_each_color_up_to_1000_gets_its_own_glyph(self):
        """Not forced to the core 64, 200 colors get 200 distinct glyphs (the old slice gave 64)."""
        colors = {(index, 0, 0, 255) for index in range(200)}

        mapping = build_color_to_glyph_mapping(colors)

        assert len(set(mapping.values())) == 200
        assert ''.join(mapping[color] for color in sorted(colors)) == SPRITE_GLYPHS[:200]

    def test_colors_beyond_the_single_char_glyphs_share_the_closest_glyph(self):
        """With 64 glyphs, the 65th color reuses its nearest mapped color's glyph, not the block."""
        colors = {(index, 0, 0, 255) for index in range(64)} | {
            (63, 0, 1, 255),
            TRANSPARENCY_KEY_COLOR,
        }

        mapping = build_color_to_glyph_mapping(colors, force_single_char_glyphs=True)

        assert len(mapping) == 66
        assert set(mapping.values()) == set(CORE_SPRITE_GLYPHS) | {TRANSPARENT_GLYPH}
        # (63, 0, 1) sorts after (63, 0, 0), so it is the one left over
        assert mapping[63, 0, 1, 255] == mapping[63, 0, 0, 255]


class TestSpriteTextFromPixels:
    """Test sprite_text_from_pixels: the one path from pixels to sprite text."""

    @staticmethod
    def _drawn_colors(sprite_text: str) -> list[tuple[int, int, int, int]]:
        """Return every pixel's declared color, alpha 255 when unwritten.

        Returns:
            The pixels' colors, row by row.

        """
        document = tomllib.loads(sprite_text)
        colors = {
            glyph: (color['red'], color['green'], color['blue'], color.get('alpha', 255))
            for glyph, color in document['colors'].items()
        }
        return [colors[glyph] for glyph in document['sprite']['pixels'].replace('\n', '')]

    @pytest.mark.parametrize(
        'pixels',
        [
            [(0, 0, 0), (255, 255, 255), (255, 255, 255, 255), (0, 0, 0)],
            [(255, 0, 255, 255), (255, 0, 255, 0), (255, 0, 255, 128), (255, 0, 255)],
            [(1, 2, 3, 0), (4, 5, 6, 1), (7, 8, 9, 254), (10, 11, 12, 255)],
        ],
        ids=['opaque', 'magenta at every alpha', 'alpha edges'],
    )
    def test_every_pixel_draws_as_its_source_color(self, pixels):
        """Without quantization, each pixel is declared as sprite_color reads its source."""
        content = sprite_text_from_pixels(pixels, width=2, height=2, name='picture')

        assert self._drawn_colors(content) == [sprite_color(pixel) for pixel in pixels]

    def test_content_names_the_sprite_and_starts_with_the_format_header(self):
        """The sprite is named as asked and written at the current version, key declared."""
        content = sprite_text_from_pixels([(0, 0, 0)], width=1, height=1, name='imported_from_hero')
        document = tomllib.loads(content)

        assert content.startswith('[glitchygames]\nkind = "sprite"\nversion = 2\n\n[sprite]\n')
        assert document['sprite']['name'] == 'imported_from_hero'
        assert document['colors'][TRANSPARENT_GLYPH] == {
            'red': 255,
            'green': 0,
            'blue': 255,
            'alpha': 0,
        }

    def test_a_glyph_two_colors_share_is_defined_once_with_the_first(self, mocker):
        """Past the glyph limit two colors can share a glyph: it is defined once (BUGS.md #171)."""
        mocker.patch(
            'bitmappy.toml_processing.build_color_to_glyph_mapping',
            return_value={(1, 1, 1, 255): 'a', (0, 0, 0, 255): 'a'},
        )

        content = sprite_text_from_pixels([(0, 0, 0), (1, 1, 1)], width=2, height=1, name='x')

        assert tomllib.loads(content)['colors'] == {
            'a': {'red': 0, 'green': 0, 'blue': 0},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }

    def test_the_text_is_the_engine_writers_text(self):
        """The text is the engine writer's: its loaded sprite writes it back unchanged."""
        pixels = [(0, 0, 0), (255, 255, 255, 128), (255, 0, 255, 0), (255, 0, 255)]

        content = sprite_text_from_pixels(pixels, width=2, height=2, name='hero')

        assert content == sprite_to_text(sprite=sprite_from_text(text=content, source_name='hero'))

    def test_many_colors_are_quantized_to_the_single_char_glyphs(self):
        """Forced to single characters, 80 colors use only the core 64 glyphs and the block."""
        pixels = [(index * 3, 0, 0) for index in range(80)] + [(0, 0, 0, 0)]

        content = sprite_text_from_pixels(
            pixels, width=81, height=1, name='x', force_single_char_glyphs=True
        )

        glyphs = set(tomllib.loads(content)['sprite']['pixels'].strip())
        assert glyphs <= set(CORE_SPRITE_GLYPHS) | {TRANSPARENT_GLYPH}
        assert TRANSPARENT_GLYPH in glyphs

    def test_no_pixels_raises_value_error(self):
        """A picture with no colors cannot be written."""
        with pytest.raises(ValueError, match='No colors found'):
            sprite_text_from_pixels([], width=0, height=0, name='x')


class TestCollectUniqueColorsFromPixels:
    """Test collect_unique_colors_from_pixels."""

    def test_collects_each_pixels_sprite_color(self):
        """RGB pixels are opaque, RGBA keep their alpha, alpha 0 is the key; duplicates collapse."""
        pixels = [(1, 2, 3), (1, 2, 3, 255), (4, 5, 6, 0), (7, 8, 9, 9)]

        assert collect_unique_colors_from_pixels(pixels) == {
            (1, 2, 3, 255),
            TRANSPARENCY_KEY_COLOR,
            (7, 8, 9, 9),
        }

    def test_short_pixels_are_skipped(self):
        """Pixels with fewer than three components are not colors."""
        assert collect_unique_colors_from_pixels([(1, 2), (7, 8, 9)]) == {(7, 8, 9, 255)}


class TestBuildPixelStringFromPixels:
    """Test build_pixel_string_from_pixels."""

    def test_flat_pixels_become_rows_of_glyphs(self):
        """Pixels are read row-major into width-long rows."""
        mapping = {(0, 0, 0, 255): '#', (255, 255, 255, 255): '.'}
        pixels = [(0, 0, 0), (255, 255, 255), (255, 255, 255, 255), (0, 0, 0)]

        assert build_pixel_string_from_pixels(pixels, 2, 2, mapping) == '#.\n.#'

    def test_any_alpha_zero_pixel_is_the_block(self):
        """An alpha-0 pixel of any color is the key's glyph."""
        mapping = {(0, 0, 0, 255): '#', TRANSPARENCY_KEY_COLOR: TRANSPARENT_GLYPH}

        pixel_string = build_pixel_string_from_pixels([(0, 0, 0), (9, 9, 9, 0)], 2, 1, mapping)

        assert pixel_string == f'#{TRANSPARENT_GLYPH}'

    def test_unmapped_color_uses_the_closest_glyph(self):
        """A pixel color missing from the mapping takes its nearest color's glyph."""
        mapping = {(0, 0, 0, 255): '#', (255, 255, 255, 255): '.'}

        pixel_string = build_pixel_string_from_pixels([(240, 240, 240), (10, 0, 0)], 2, 1, mapping)

        assert pixel_string == '.#'

    def test_missing_pixels_are_filled_with_the_transparent_glyph(self):
        """Positions beyond the pixel list are transparent."""
        mapping = {(0, 0, 0, 255): '#'}

        pixel_string = build_pixel_string_from_pixels([(0, 0, 0)], 2, 2, mapping)

        assert pixel_string == f'#{TRANSPARENT_GLYPH}\n{TRANSPARENT_GLYPH * 2}'


def test_png_import_glyphs_need_no_escaping():
    """The PNG import writes pixel rows unescaped: safe only while its glyphs are plain."""
    assert '\\' not in SPRITE_GLYPHS
    assert '"' not in SPRITE_GLYPHS
