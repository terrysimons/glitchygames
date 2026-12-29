"""Test suite for pixel utility functions.

Tests bounding box computation, pixel transparency detection,
envelope bounding box calculation, and the pixel-row rule (normalize_pixel_rows).
"""

import pygame
import pytest

from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.sprites.pixel_utils import (
    compute_bounding_box,
    compute_bounding_box_from_pixels,
    compute_envelope_bounding_box,
    convert_pixels_to_rgb_if_possible,
    convert_pixels_to_rgba_if_needed,
    create_alpha_surface,
    create_indexed_surface,
    create_surface_from_colors,
    extract_pixel_colors,
    frame_pixels_from_rows,
    is_color_transparent,
    is_pixel_transparent,
    lookup_rgba_pixel_char,
    needs_alpha_channel,
    normalize_pixel_rows,
    palette_key_problems,
    rgba_pixels_of,
)
from tests.sprites.frame_surface_reference import (
    CountingColorMap,
    alpha_surface_pixel_by_pixel,
    canvas_surface_pixel_by_pixel,
    extract_pixel_colors_per_pixel,
    frame_pixels_per_pixel,
    indexed_surface_pixel_by_pixel,
    rgba_pixels_per_pixel,
    surface_identity,
)


class TestIsPixelTransparent:
    """Test pixel transparency detection across RGB and RGBA modes."""

    def test_the_key_is_transparent(self):
        """The transparency key, magenta at alpha 0, is transparent."""
        color_map = {'X': TRANSPARENCY_KEY_COLOR}
        assert is_pixel_transparent('X', color_map) is True

    def test_rgb_magenta_is_visible(self):
        """Only alpha 0 hides a pixel: RGB magenta (255, 0, 255) is a visible color."""
        color_map = {'X': (255, 0, 255)}
        assert is_pixel_transparent('X', color_map) is False

    def test_rgb_non_magenta_is_opaque(self):
        """Non-magenta RGB colors are opaque."""
        color_map = {'R': (255, 0, 0)}
        assert is_pixel_transparent('R', color_map) is False

    def test_rgb_black_is_opaque(self):
        """Black (0, 0, 0) in RGB mode is opaque, not transparent."""
        color_map = {'.': (0, 0, 0)}
        assert is_pixel_transparent('.', color_map) is False

    def test_rgba_alpha_zero_is_transparent(self):
        """RGBA with alpha=0 is fully transparent."""
        color_map = {'.': (0, 0, 0, 0)}
        assert is_pixel_transparent('.', color_map) is True

    def test_rgba_magenta_alpha_255_is_visible(self):
        """Opaque RGBA magenta is a visible color: only alpha 0 hides a pixel."""
        color_map = {'X': (255, 0, 255, 255)}
        assert is_pixel_transparent('X', color_map) is False

    def test_rgba_semi_transparent_is_opaque(self):
        """Semi-transparent pixels (alpha 1-254) are treated as opaque for hitbox purposes."""
        color_map = {'S': (255, 0, 0, 128)}
        assert is_pixel_transparent('S', color_map) is False

    def test_rgba_alpha_one_is_opaque(self):
        """Even alpha=1 (barely visible) is treated as opaque."""
        color_map = {'S': (100, 100, 100, 1)}
        assert is_pixel_transparent('S', color_map) is False

    def test_rgba_alpha_254_is_opaque(self):
        """Alpha=254 is treated as opaque."""
        color_map = {'S': (100, 100, 100, 254)}
        assert is_pixel_transparent('S', color_map) is False

    def test_rgba_fully_opaque_non_magenta_is_opaque(self):
        """RGBA non-magenta with alpha=255 is opaque."""
        color_map = {'R': (255, 0, 0, 255)}
        assert is_pixel_transparent('R', color_map) is False

    def test_undefined_character_is_transparent(self):
        """Characters not in color map default to magenta = transparent."""
        color_map = {'R': (255, 0, 0)}
        assert is_pixel_transparent('?', color_map) is True

    def test_rgba_non_magenta_alpha_zero_is_transparent(self):
        """Any RGBA color with alpha=0 is transparent, regardless of RGB values."""
        color_map = {'X': (255, 0, 0, 0)}
        assert is_pixel_transparent('X', color_map) is True

    def test_empty_color_map_all_transparent(self):
        """With empty color map, all characters are transparent (default to magenta)."""
        color_map: dict[str, tuple[int, ...]] = {}
        assert is_pixel_transparent('A', color_map) is True
        assert is_pixel_transparent('.', color_map) is True


class TestComputeBoundingBox:
    """Test tight bounding box computation from pixel grids."""

    def test_simple_square(self):
        """Compute bounding box for a simple opaque square surrounded by transparency."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (255, 0, 0),
        }
        pixel_lines = [
            '....',
            '.XX.',
            '.XX.',
            '....',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 1, 'width': 2, 'height': 2}

    def test_full_frame_opaque(self):
        """When the entire frame is opaque, bounding box equals frame dimensions."""
        color_map = {'X': (255, 0, 0)}
        pixel_lines = [
            'XXX',
            'XXX',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 0, 'offset_y': 0, 'width': 3, 'height': 2}

    def test_fully_transparent_returns_none(self):
        """Fully transparent frame returns None."""
        color_map = {'.': TRANSPARENCY_KEY_COLOR}
        pixel_lines = [
            '...',
            '...',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result is None

    def test_single_pixel(self):
        """Single opaque pixel gives 1x1 bounding box."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (255, 0, 0),
        }
        pixel_lines = [
            '....',
            '..X.',
            '....',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 2, 'offset_y': 1, 'width': 1, 'height': 1}

    def test_top_left_corner(self):
        """Pixel at top-left corner."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (255, 0, 0),
        }
        pixel_lines = [
            'X...',
            '....',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 0, 'offset_y': 0, 'width': 1, 'height': 1}

    def test_bottom_right_corner(self):
        """Pixel at bottom-right corner."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (255, 0, 0),
        }
        pixel_lines = [
            '....',
            '...X',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 3, 'offset_y': 1, 'width': 1, 'height': 1}

    def test_asymmetric_padding(self):
        """Bounding box with different padding on each side."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (0, 0, 255),
        }
        pixel_lines = [
            '......',
            '..XX..',
            '..XXX.',
            '..XX..',
            '......',
            '......',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 2, 'offset_y': 1, 'width': 3, 'height': 3}

    def test_rgba_alpha_zero_transparency(self):
        """Bounding box respects RGBA alpha=0 as transparent."""
        color_map = {
            '.': (0, 0, 0, 0),
            'X': (255, 0, 0, 255),
        }
        pixel_lines = [
            '....',
            '.XX.',
            '....',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 1, 'width': 2, 'height': 1}

    def test_semi_transparent_included_in_bounding_box(self):
        """Semi-transparent pixels (alpha 1-254) are included in the bounding box."""
        color_map = {
            '.': (0, 0, 0, 0),
            'S': (255, 0, 0, 128),
            'X': (255, 0, 0, 255),
        }
        pixel_lines = [
            '....',
            '.SX.',
            '....',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 1, 'width': 2, 'height': 1}

    def test_undefined_chars_are_transparent(self):
        """Characters not in color map are transparent (default to magenta)."""
        color_map = {
            'X': (255, 0, 0),
        }
        pixel_lines = [
            '????',
            '?XX?',
            '????',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 1, 'width': 2, 'height': 1}

    def test_brave_adventurer_style_magenta(self):
        """Test with the block character style used by brave adventurer sprites."""
        magenta_char = '\u2588'  # █
        color_map = {
            magenta_char: TRANSPARENCY_KEY_COLOR,
            'H': (40, 30, 20),
            'S': (180, 130, 80),
        }
        pixel_lines = [
            f'{magenta_char}{magenta_char}HH{magenta_char}{magenta_char}',
            f'{magenta_char}HHHH{magenta_char}',
            f'{magenta_char}HSSH{magenta_char}',
            f'{magenta_char}{magenta_char}HH{magenta_char}{magenta_char}',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 0, 'width': 4, 'height': 4}

    def test_empty_pixel_lines(self):
        """Empty pixel lines returns None."""
        color_map = {'X': (255, 0, 0)}
        result = compute_bounding_box([], color_map)
        assert result is None

    def test_inconsistent_row_widths(self):
        """Handles inconsistent row widths gracefully."""
        color_map = {
            '.': TRANSPARENCY_KEY_COLOR,
            'X': (255, 0, 0),
        }
        pixel_lines = [
            '.X',
            '.X...',
            '.X',
        ]
        result = compute_bounding_box(pixel_lines, color_map)
        assert result == {'offset_x': 1, 'offset_y': 0, 'width': 1, 'height': 3}


class TestComputeEnvelopeBoundingBox:
    """Test union envelope computation across multiple bounding boxes."""

    def test_identical_boxes(self):
        """Envelope of identical boxes equals the single box."""
        boxes = [
            {'offset_x': 2, 'offset_y': 1, 'width': 4, 'height': 3},
            {'offset_x': 2, 'offset_y': 1, 'width': 4, 'height': 3},
        ]
        result = compute_envelope_bounding_box(boxes)
        assert result == {'offset_x': 2, 'offset_y': 1, 'width': 4, 'height': 3}

    def test_overlapping_boxes(self):
        """Envelope encompasses both overlapping boxes."""
        boxes = [
            {'offset_x': 1, 'offset_y': 1, 'width': 3, 'height': 3},
            {'offset_x': 2, 'offset_y': 2, 'width': 4, 'height': 4},
        ]
        result = compute_envelope_bounding_box(boxes)
        assert result == {'offset_x': 1, 'offset_y': 1, 'width': 5, 'height': 5}

    def test_non_overlapping_boxes(self):
        """Envelope spans the gap between non-overlapping boxes."""
        boxes = [
            {'offset_x': 0, 'offset_y': 0, 'width': 2, 'height': 2},
            {'offset_x': 8, 'offset_y': 8, 'width': 2, 'height': 2},
        ]
        result = compute_envelope_bounding_box(boxes)
        assert result == {'offset_x': 0, 'offset_y': 0, 'width': 10, 'height': 10}

    def test_single_box(self):
        """Envelope of a single box equals that box."""
        boxes = [
            {'offset_x': 3, 'offset_y': 5, 'width': 10, 'height': 8},
        ]
        result = compute_envelope_bounding_box(boxes)
        assert result == {'offset_x': 3, 'offset_y': 5, 'width': 10, 'height': 8}

    def test_empty_list_returns_none(self):
        """Envelope of no boxes returns None."""
        result = compute_envelope_bounding_box([])
        assert result is None

    def test_many_frames(self):
        """Envelope of many frames finds the outer bounds."""
        boxes = [
            {'offset_x': 4, 'offset_y': 0, 'width': 12, 'height': 25},
            {'offset_x': 2, 'offset_y': 0, 'width': 14, 'height': 25},
            {'offset_x': 1, 'offset_y': 0, 'width': 17, 'height': 25},
            {'offset_x': 0, 'offset_y': 0, 'width': 18, 'height': 27},
        ]
        result = compute_envelope_bounding_box(boxes)
        assert result == {'offset_x': 0, 'offset_y': 0, 'width': 18, 'height': 27}


class TestNeedsAlphaChannel:
    """needs_alpha_channel looks at every pixel until one needs alpha."""

    def test_opaque_rgb_pixels_before_the_key_are_skipped(self):
        """Ordinary RGB pixels do not need alpha, but a later key pixel (alpha 0) does."""
        assert needs_alpha_channel(pixels=[(1, 2, 3), (4, 5, 6), TRANSPARENCY_KEY_COLOR]) is True

    def test_rgb_magenta_needs_no_alpha(self):
        """RGB magenta is an opaque color like any other, so it needs no alpha channel."""
        assert needs_alpha_channel(pixels=[(1, 2, 3), (255, 0, 255)]) is False

    def test_all_opaque_pixels_need_no_alpha(self):
        """Opaque pixels (RGB or RGBA alpha 255) need no alpha channel."""
        assert needs_alpha_channel(pixels=[(1, 2, 3), (4, 5, 6, 255)]) is False

    def test_pixels_of_other_lengths_are_ignored(self):
        """A pixel that is neither RGB nor RGBA (here a 2-tuple) never asks for alpha."""
        assert needs_alpha_channel(pixels=[(255, 0), (1, 2, 3)]) is False


class TestConvertPixelsToRgbIfPossible:
    """Opaque RGBA pixels collapse to RGB."""

    def test_opaque_rgba_pixels_collapse_to_rgb(self):
        """All-opaque RGBA pixels become RGB; RGB pixels pass through unchanged."""
        converted = convert_pixels_to_rgb_if_possible(pixels=[(1, 2, 3, 255), (4, 5, 6)])

        assert converted == [(1, 2, 3), (4, 5, 6)]


class TestLookupRgbaPixelChar:
    """Magenta lookups fail clearly when the map has no magenta entry."""

    def test_magenta_pixel_without_a_magenta_entry_raises(self):
        """An RGBA magenta pixel with neither RGB nor RGBA magenta in the map is a KeyError."""
        with pytest.raises(KeyError, match='255, 0, 255'):
            lookup_rgba_pixel_char(
                pixel=(255, 0, 255, 255), color_map={(0, 0, 0): '.'}, map_uses_alpha=False
            )


class TestKeyLookupForms:
    """The key pixel takes the key's glyph; magenta in another form never stands in for it.

    Since version 2 opaque magenta is a color (the owner, 2026-11-28): were it to stand in, a
    transparent pixel would be saved with a visible magenta's glyph and load back solid.
    """

    def test_the_key_pixel_finds_the_key_glyph(self):
        assert (
            lookup_rgba_pixel_char(
                pixel=TRANSPARENCY_KEY_COLOR,
                color_map={TRANSPARENCY_KEY_COLOR: '█', (255, 0, 255, 255): 'B'},
                map_uses_alpha=True,
            )
            == '█'
        )

    @pytest.mark.parametrize(
        'map_key', [(255, 0, 255, 255), (255, 0, 255)], ids=['opaque-rgba', 'rgb']
    )
    def test_a_map_with_only_another_magenta_form_has_no_key(self, map_key):
        """Without the key's own entry the lookup fails; it never takes a magenta color's glyph."""
        with pytest.raises(KeyError):
            lookup_rgba_pixel_char(
                pixel=TRANSPARENCY_KEY_COLOR, color_map={map_key: 'B'}, map_uses_alpha=True
            )


class TestExtractPixelColors:
    """extract_pixel_colors reads characters through the color map."""

    def test_characters_outside_the_frame_read_as_the_key(self):
        """A row longer than the width, or rows past the height, are the key, not mapped."""
        color_map: dict[str, tuple[int, ...]] = {'#': (10, 20, 30)}

        pixels = extract_pixel_colors(
            pixel_lines=['##', '#'], width=1, height=1, color_map=color_map
        )

        assert pixels == [(10, 20, 30), TRANSPARENCY_KEY_COLOR, TRANSPARENCY_KEY_COLOR]

    def test_unmapped_characters_read_as_the_key(self):
        """A character with no color map entry is the transparency key, magenta at alpha 0."""
        pixels = extract_pixel_colors(pixel_lines=['?'], width=1, height=1, color_map={})

        assert pixels == [TRANSPARENCY_KEY_COLOR]


class TestIsColorTransparent:
    """is_color_transparent applies the transparency rules to resolved color tuples."""

    def test_rgba_alpha_zero_is_transparent(self):
        """Any RGBA color with alpha 0 is transparent."""
        assert is_color_transparent(color=(12, 34, 56, 0)) is True

    def test_rgba_opaque_magenta_is_visible(self):
        """Opaque RGBA magenta is a visible color: only alpha 0 hides a pixel."""
        assert is_color_transparent(color=(255, 0, 255, 255)) is False

    def test_semi_transparent_magenta_is_visible(self):
        """Magenta with a partial alpha is visibly drawn, so it counts as opaque."""
        assert is_color_transparent(color=(255, 0, 255, 128)) is False

    def test_no_rgb_color_is_transparent(self):
        """An RGB color has no alpha, so it is opaque, magenta too."""
        assert is_color_transparent(color=(255, 0, 255)) is False
        assert is_color_transparent(color=(255, 0, 254)) is False


class TestComputeBoundingBoxFromPixels:
    """The bounding box of resolved pixel data, without a color map."""

    MAGENTA = TRANSPARENCY_KEY_COLOR

    def test_box_spans_the_visible_pixels(self):
        """A 4x3 frame with visible pixels at (1, 0) and (2, 2) is boxed from (1, 0), 2x3."""
        pixels: list[tuple[int, ...]] = [self.MAGENTA] * 12
        pixels[1] = (1, 1, 1)
        pixels[2 * 4 + 2] = (2, 2, 2, 255)

        assert compute_bounding_box_from_pixels(pixels=pixels, width=4, height=3) == {
            'offset_x': 1,
            'offset_y': 0,
            'width': 2,
            'height': 3,
        }

    def test_fully_transparent_frame_has_no_box(self):
        """A frame of only transparent pixels answers None."""
        pixels = [self.MAGENTA, (0, 0, 0, 0)]

        assert compute_bounding_box_from_pixels(pixels=pixels, width=2, height=1) is None

    def test_pixels_beyond_width_times_height_are_ignored(self):
        """Extra trailing pixels past width * height do not grow the box."""
        pixels = [(1, 1, 1), self.MAGENTA, (9, 9, 9)]

        assert compute_bounding_box_from_pixels(pixels=pixels, width=2, height=1) == {
            'offset_x': 0,
            'offset_y': 0,
            'width': 1,
            'height': 1,
        }


class TestSurfaceCreationClipsToTheFrame:
    """Characters outside width x height are not drawn on either surface kind."""

    def test_alpha_surface_ignores_characters_outside_the_frame(self):
        """A 1x1 alpha surface draws only the first character; the rest are dropped."""
        color_map = {'#': (10, 20, 30), '@': (40, 50, 60, 70)}

        surface = create_alpha_surface(
            width=1, height=1, pixel_lines=['#@', '@@'], color_map=color_map
        )

        assert surface.get_size() == (1, 1)
        assert tuple(surface.get_at((0, 0))) == (10, 20, 30, 255)

    def test_indexed_surface_ignores_characters_outside_the_frame(self):
        """A 1x1 indexed surface draws only the first character; the rest are dropped."""
        color_map = {'#': (10, 20, 30), '@': (40, 50, 60, 255)}

        surface = create_indexed_surface(
            width=1, height=1, pixel_lines=['#@', '@@'], color_map=color_map
        )

        assert surface.get_size() == (1, 1)
        assert tuple(surface.get_at((0, 0)))[:3] == (10, 20, 30)


# Frames the two builders must agree on: (width, height, rows). The rows may be ragged, shorter
# or longer than the frame, empty, or hold glyphs the palette lacks (the spec of the builders:
# a pixel no row reaches keeps the fill, a glyph without a color is the key, characters outside
# width x height are dropped)
BUILDER_CASES = {
    'rectangle': (3, 2, ['#.@', '@.#']),
    'one-pixel': (1, 1, ['#']),
    'wide': (9, 1, ['#.@#.@#.@']),
    'tall': (1, 5, ['#', '.', '@', '.', '#']),
    'missing-glyph': (2, 2, ['#?', '?.']),
    'short-row': (3, 2, ['#.@', '#']),
    'short-rows-all': (4, 3, ['#', '', '.']),
    'fewer-rows-than-height': (2, 3, ['#.']),
    'long-row': (2, 2, ['#.@@@', '.#@@@']),
    'more-rows-than-height': (2, 1, ['#.', '.#', '@@']),
    'padding-glyph': (2, 1, ['#\x00']),
    'non-ascii-glyph': (2, 1, ['\u2588\u00e9']),
    'empty-rows': (2, 2, []),
}
BUILDER_COLORS = {
    '#': (10, 20, 30),
    '.': (200, 100, 50, 255),
    '@': (255, 0, 255),
    '\u2588': TRANSPARENCY_KEY_COLOR,
    '\u00e9': (1, 2, 3),
}
TRANSLUCENT_COLORS = {**BUILDER_COLORS, '.': (200, 100, 50, 77), '@': (255, 0, 255, 255)}


@pytest.mark.parametrize('case_name', list(BUILDER_CASES))
class TestArrayBuildersMatchThePerPixelOnes:
    """create_alpha_surface and create_indexed_surface build what their set_at loops built."""

    def test_alpha_surface_is_the_per_pixel_surface(self, case_name):
        """The same pixels, alpha, flags and size, whatever the rows hold."""
        width, height, rows = BUILDER_CASES[case_name]

        built = create_alpha_surface(width, height, rows, dict(TRANSLUCENT_COLORS))
        reference = alpha_surface_pixel_by_pixel(width, height, rows, TRANSLUCENT_COLORS)

        assert surface_identity(built) == surface_identity(reference)
        assert pygame.image.tobytes(built, 'RGBA') == pygame.image.tobytes(reference, 'RGBA')

    def test_indexed_surface_is_the_per_pixel_surface(self, case_name):
        """The same pixels, flags and size, whatever the rows hold."""
        width, height, rows = BUILDER_CASES[case_name]

        built = create_indexed_surface(width, height, rows, dict(BUILDER_COLORS))
        reference = indexed_surface_pixel_by_pixel(width, height, rows, BUILDER_COLORS)

        assert surface_identity(built) == surface_identity(reference)
        assert pygame.image.tobytes(built, 'RGB') == pygame.image.tobytes(reference, 'RGB')


# Canvas pixel lists the builder must agree with the set_at loops on: (width, height, colors)
CANVAS_CASES = {
    'rgba': (2, 2, [(1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9, 0), (255, 0, 255, 255)]),
    'rgb': (2, 2, [(1, 2, 3), (4, 5, 6), (7, 8, 9), (255, 0, 255)]),
    'mixed': (2, 2, [(1, 2, 3), (4, 5, 6, 77), (7, 8, 9, 0), (255, 0, 255)]),
    'short-list': (3, 2, [(1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9)]),
    'short-list-whole-rows': (2, 3, [(1, 2, 3, 255)] * 4),
    'long-list': (2, 1, [(1, 2, 3, 255), (4, 5, 6, 128), (7, 8, 9), (7, 8, 9)]),
    'one-pixel': (1, 1, [(9, 8, 7, 6)]),
    'colors-as-lists': (2, 1, [[1, 2, 3], [4, 5, 6, 7]]),
    'no-pixels': (3, 3, []),
    'no-width': (0, 3, [(1, 2, 3)]),
    'no-height': (3, 0, [(1, 2, 3)]),
}


@pytest.mark.parametrize('case_name', list(CANVAS_CASES))
class TestSurfaceFromColorsMatchesThePerPixelLoop:
    """create_surface_from_colors builds what Bitmappy's two set_at loops built."""

    def test_surface_is_the_per_pixel_surface(self, case_name):
        """The same pixels, alpha, flags and size, whatever the list holds."""
        width, height, colors = CANVAS_CASES[case_name]

        built = create_surface_from_colors(width=width, height=height, colors=colors)
        reference = canvas_surface_pixel_by_pixel(width, height, colors)

        assert surface_identity(built) == surface_identity(reference)
        assert pygame.image.tobytes(built, 'RGBA') == pygame.image.tobytes(reference, 'RGBA')


class TestUnreachedPixels:
    """A pixel no row reaches is what the caller says (the transparency key unless told)."""

    def test_default_is_the_transparency_key(self):
        """Without a keyword the unreached pixel is the key, as it was."""
        surface = create_alpha_surface(2, 1, ['#'], BUILDER_COLORS)

        assert tuple(surface.get_at((1, 0))) == TRANSPARENCY_KEY_COLOR

    def test_a_caller_may_leave_them_transparent_black(self):
        """``BitmappySprite.inflate`` leaves an unreached pixel as a new surface has it."""
        surface = create_alpha_surface(2, 1, ['#'], BUILDER_COLORS, unreached=(0, 0, 0, 0))

        assert tuple(surface.get_at((1, 0))) == (0, 0, 0, 0)
        assert tuple(surface.get_at((0, 0))) == (10, 20, 30, 255)


class TestSurfaceBuildersLookUpEachGlyphOnce:
    """The cost of a frame's image follows its glyphs, never its pixels (the cold-load cost).

    The loops these builders replaced asked the color map once per pixel and wrote each pixel
    with its own call; a 48 x 48 frame of three glyphs took 2,304 lookups and writes.
    """

    ROWS = ['#.@' * 16] * 48

    def test_alpha_surface_asks_the_palette_once_per_distinct_glyph(self):
        """Three glyphs in 2,304 pixels: three lookups."""
        color_map = CountingColorMap(TRANSLUCENT_COLORS)

        create_alpha_surface(48, 48, self.ROWS, color_map)

        assert color_map.lookups == 3

    def test_indexed_surface_asks_the_palette_once_per_distinct_glyph(self):
        """Three glyphs in 2,304 pixels: three lookups."""
        color_map = CountingColorMap(BUILDER_COLORS)

        create_indexed_surface(48, 48, self.ROWS, color_map)

        assert color_map.lookups == 3

    def test_an_empty_frame_asks_nothing(self):
        """A frame of no pixels builds an empty surface and reads no palette."""
        color_map = CountingColorMap(BUILDER_COLORS)

        alpha = create_alpha_surface(0, 0, [], color_map)
        indexed = create_indexed_surface(0, 4, ['#'], color_map)

        assert alpha.get_size() == (0, 0)
        assert indexed.get_size() == (0, 4)
        assert color_map.lookups == 0


# The cases whose rows are a rectangle: what normalize_pixel_rows always gives the planner
RECTANGULAR_CASES = [
    name
    for name, (case_width, case_height, case_rows) in BUILDER_CASES.items()
    if len(case_rows) == case_height and all(len(row) == case_width for row in case_rows)
]


@pytest.mark.parametrize('color_map', [BUILDER_COLORS, TRANSLUCENT_COLORS], ids=['opaque', 'alpha'])
class TestFramePixelsFromRows:
    """The plan stage's pixels come from the glyphs: the per-pixel plan's, one lookup each."""

    @pytest.mark.parametrize('case_name', RECTANGULAR_CASES)
    def test_pixels_are_the_per_pixel_plan(self, case_name, color_map):
        """The same pixels and the same alpha decision, tuple for tuple."""
        width, height, rows = BUILDER_CASES[case_name]

        planned = frame_pixels_from_rows(
            rows=rows, width=width, height=height, color_map=dict(color_map)
        )

        assert planned == frame_pixels_per_pixel(rows, width, height, color_map)

    @pytest.mark.parametrize('case_name', list(BUILDER_CASES))
    def test_a_pixel_for_every_place_in_the_frame(self, case_name, color_map):
        """However ragged the rows, the frame has width x height pixels (none dropped)."""
        width, height, rows = BUILDER_CASES[case_name]

        pixels, _needs_alpha = frame_pixels_from_rows(
            rows=rows, width=width, height=height, color_map=dict(color_map)
        )

        assert len(pixels) == width * height

    def test_asks_the_palette_once_per_distinct_glyph(self, color_map):
        """Three glyphs in 2,304 pixels: three lookups (the loop it replaced took 2,304)."""
        counting = CountingColorMap(color_map)

        frame_pixels_from_rows(rows=['#.@' * 16] * 48, width=48, height=48, color_map=counting)

        assert counting.lookups == 3

    def test_every_pixel_of_a_color_shares_one_tuple(self, color_map):
        """A frame holds one tuple per color, not one per pixel (the memory rule)."""
        pixels, _needs_alpha = frame_pixels_from_rows(
            rows=['##', '##'], width=2, height=2, color_map=dict(color_map)
        )

        assert all(pixel is pixels[0] for pixel in pixels)

    def test_glyphs_of_one_color_share_one_tuple(self, color_map):
        """Two glyphs that map to one color share the tuple too."""
        pixels, _needs_alpha = frame_pixels_from_rows(
            rows=['ab'], width=2, height=1, color_map={'a': (1, 2, 3), 'b': (1, 2, 3)}
        )

        assert pixels[0] is pixels[1]

    def test_an_empty_frame_asks_nothing(self, color_map):
        """No pixels, no alpha, and the palette is not read."""
        counting = CountingColorMap(color_map)

        assert frame_pixels_from_rows(rows=[], width=0, height=0, color_map=counting) == (
            [],
            False,
        )
        assert counting.lookups == 0


@pytest.mark.parametrize('color_map', [BUILDER_COLORS, TRANSLUCENT_COLORS], ids=['opaque', 'alpha'])
class TestExtractPixelColorsReadsEachGlyphOnce:
    """extract_pixel_colors is the per-pixel lookup's answer, from one lookup per distinct glyph.

    The test gap: the save-side check and the plan reference decoded rows one pixel at a time,
    and no test counted the palette lookups of ``extract_pixel_colors``.
    """

    @pytest.mark.parametrize('case_name', list(BUILDER_CASES))
    def test_the_colors_are_the_per_pixel_lookups(self, case_name, color_map):
        """Every case, ragged rows and missing glyphs too: the same colors in the same order."""
        width, height, rows = BUILDER_CASES[case_name]

        colors = extract_pixel_colors(rows, width, height, dict(color_map))

        assert colors == extract_pixel_colors_per_pixel(rows, width, height, color_map)

    def test_asks_the_palette_once_per_distinct_glyph(self, color_map):
        """Three glyphs in 2,304 pixels: three lookups (the loop took 2,304)."""
        counting = CountingColorMap(color_map)

        colors = extract_pixel_colors(['#.@' * 16] * 48, 48, 48, counting)

        assert len(colors) == 48 * 48
        assert counting.lookups == 3

    def test_a_color_is_the_palettes_own_tuple(self, color_map):
        """The frame holds the palette's tuples, as the loop gave (no copy per pixel)."""
        colors = extract_pixel_colors(['##'], 2, 1, dict(color_map))

        assert colors[0] is color_map['#']
        assert colors[1] is color_map['#']


class TestNormalizePixelRows:
    """The one rule for pixel rows (docs/specs/2026-10-30-unified-pixel-rows-design.md)."""

    def test_rectangle_is_unchanged_and_unreported(self):
        """Rows that already form a rectangle come back as they are, with no repairs."""
        result = normalize_pixel_rows('ab\nab', 'ab')
        assert result.rows == ('ab', 'ab')
        assert (result.width, result.height) == (2, 2)
        assert result.repairs == ()

    def test_long_row_widens_never_truncates(self):
        """A sword's crossguard widens the frame instead of being cut off."""
        result = normalize_pixel_rows('x\nxxxx\nx\nx', 'x')
        assert result.rows == ('x\0\0\0', 'xxxx', 'x\0\0\0', 'x\0\0\0')
        assert result.repairs == (
            'row widths differ (1, 4); short rows padded with transparent pixels to 4',
        )

    def test_mode_cannot_cut_a_row(self):
        """Two short rows don't outvote the long one: nothing is cut."""
        result = normalize_pixel_rows('abcd\nab\nab', 'abcd')
        assert result.rows[0] == 'abcd'

    def test_blank_interior_line_is_a_transparent_row(self):
        """A blank line between rows stays, as a transparent row, and is reported."""
        result = normalize_pixel_rows('ab\n\nab', 'ab')
        assert result.rows == ('ab', '\0\0', 'ab')
        assert result.repairs == ('blank line between rows (line 2); drawn as transparent rows',)

    def test_outer_blank_lines_and_trailing_whitespace_are_tidied(self):
        """Outer blank lines and trailing whitespace go without a report.

        'ab' is not short: before its trailing spaces were trimmed it was 'ab  ', length 4,
        at least the width of 3.
        """
        result = normalize_pixel_rows('\n\nab  \n ab\t\n\n', 'ab')
        assert result.rows == ('ab\0', ' ab')
        assert result.repairs == ()

    def test_shared_indentation_is_removed(self):
        """Indentation every row shares is TOML layout, not art."""
        result = normalize_pixel_rows('    ab\n    ab', 'ab')
        assert result.rows == ('ab', 'ab')
        assert result.repairs == ()

    def test_shared_tab_indentation_is_removed(self):
        """A shared tab prefix is removed like spaces."""
        result = normalize_pixel_rows('\tab\n\tab', 'ab')
        assert result.rows == ('ab', 'ab')
        assert result.repairs == ()

    def test_unshared_indentation_stays_and_is_not_reported(self):
        """A pyramid drawn with spaces as its transparent pixels stays a pyramid."""
        result = normalize_pixel_rows('  x  \n xxx \nxxxxx', 'x')
        assert result.rows == ('  x\0\0', ' xxx\0', 'xxxxx')
        assert result.repairs == ()

    def test_the_shorter_shared_indentation_is_removed(self):
        """Two spaces on one row and four on the other share two; the other two stay as art."""
        result = normalize_pixel_rows('  ab  \n    ab', 'ab')
        assert result.rows == ('ab\0\0', '  ab')
        assert result.repairs == ()

    def test_a_shared_prefix_past_the_indentation_stays(self):
        """Rows sharing their first glyph too lose only the indentation, never art."""
        result = normalize_pixel_rows('  ab\n  ac', 'abc')
        assert result.rows == ('ab', 'ac')
        assert result.repairs == ()

    def test_a_single_rows_indentation_is_removed(self):
        """One row shares its indentation with itself."""
        result = normalize_pixel_rows('   ab', 'ab')
        assert result.rows == ('ab',)
        assert result.repairs == ()

    def test_mixed_prefix_characters_are_not_shared(self):
        """A prefix is shared character for character; a tab is not a space."""
        result = normalize_pixel_rows(' \tab\n\t ab', 'ab')
        assert result.rows == (' \tab', '\t ab')
        assert result.repairs == ("glyphs not in the palette: '\\t'; drawn transparent",)

    def test_crlf_is_tidied_not_reported(self):
        """Windows line endings load like Unix ones."""
        result = normalize_pixel_rows('ab\r\nab\r\n', 'ab')
        assert result.rows == ('ab', 'ab')
        assert result.repairs == ()

    def test_unknown_glyph_is_reported_space_is_not(self):
        """A glyph missing from the palette is reported; a space never is."""
        result = normalize_pixel_rows('aq a\na  a', 'a')
        assert result.repairs == ("glyphs not in the palette: 'q'; drawn transparent",)

    @pytest.mark.parametrize('pixels', ['', '\n  \n'])
    def test_blank_text_has_no_rows(self, pixels):
        """Blank pixel text has no rows and nothing to report."""
        result = normalize_pixel_rows(pixels, 'a')
        assert result.rows == ()
        assert (result.width, result.height) == (0, 0)
        assert result.repairs == ()

    def test_each_code_point_is_one_pixel(self):
        """A combining mark and an emoji's variation selector are pixels of their own."""
        assert normalize_pixel_rows('ée', 'é').width == 3
        assert normalize_pixel_rows('❤️', '❤️').width == 2

    def test_strict_raises_with_every_repair(self):
        """Strict mode raises one error naming the block and every repair."""
        with pytest.raises(ValueError, match=r'^walk frame 0: row widths differ .*; blank line'):
            normalize_pixel_rows('ab\n\na', 'ab', strict=True, label='walk frame 0')

    def test_palette_key_problems(self):
        """Keys that aren't one code point, and U+0000 (the padding glyph), are reported."""
        expected = 'palette keys that are not one code point: ' + ', '.join(
            sorted([repr('\x00'), repr('❤️')])
        )
        assert palette_key_problems(['a', '❤️', '\x00', 'b']) == (expected,)
        assert palette_key_problems(['a']) == ()


def _separate_tuples(color: tuple[int, ...], count: int) -> list[tuple[int, ...]]:
    """Return count equal tuples, each its own object (as a loader building them one by one)."""
    return [tuple(channel for channel in color) for _ in range(count)]


class TestConvertedPixelsShareOneTuplePerColor:
    """A frame's pixels hold one tuple per color, not one per pixel.

    A tuple per pixel cost about 89 bytes each: a game building sixteen zombies held 746 MiB of
    them (bugs/2026-11-18-sprite-frames-held-a-tuple-per-pixel.md).
    """

    def test_converting_to_rgba_shares_one_tuple_per_color(self):
        """Equal pixels come back as the same tuple, with alpha added once per color."""
        pixels = _separate_tuples((1, 2, 3), 4) + _separate_tuples((255, 0, 255), 3)

        result = convert_pixels_to_rgba_if_needed(pixels)

        assert result == [(1, 2, 3, 255)] * 4 + [(255, 0, 255, 255)] * 3
        assert len({id(pixel) for pixel in result}) == 2

    def test_converting_to_rgb_shares_one_tuple_per_color(self):
        """Opaque RGBA pixels come back as RGB, one tuple per color."""
        pixels = _separate_tuples((1, 2, 3, 255), 4) + _separate_tuples((4, 5, 6, 255), 3)

        result = convert_pixels_to_rgb_if_possible(pixels)

        assert result == [(1, 2, 3)] * 4 + [(4, 5, 6)] * 3
        assert len({id(pixel) for pixel in result}) == 2

    def test_rgba_pixels_already_rgba_share_one_tuple_per_color(self):
        """Pixels that already carry alpha are kept, one tuple per color."""
        pixels = _separate_tuples((1, 2, 3, 128), 4)

        result = convert_pixels_to_rgba_if_needed(pixels)

        assert result == [(1, 2, 3, 128)] * 4
        assert len({id(pixel) for pixel in result}) == 1


def test_rgba_pixels_of_equals_the_per_pixel_conversion_and_shares_one_tuple_per_color():
    """RGB pixels become opaque RGBA, RGBA ones stay, empty input is empty, order is kept."""
    pixels = [(1, 2, 3), (1, 2, 3, 255), (1, 2, 3, 0), (1, 2, 3), (4, 5, 6, 7), (1, 2, 3)]

    result = rgba_pixels_of(pixels)

    assert result == rgba_pixels_per_pixel(pixels)
    assert rgba_pixels_of([]) == []
    assert result[0] is result[3] is result[5]


class _CountedPixel(tuple):
    """A pixel that counts how often its length is asked (the conversion's first question)."""

    __slots__ = ()
    length_questions = 0

    def __len__(self) -> int:
        type(self).length_questions += 1
        return super().__len__()


def test_rgba_pixels_of_converts_each_distinct_pixel_once():
    """A frame of 100 pixels of two colors asks about two pixels, not 100."""
    _CountedPixel.length_questions = 0
    pixels = [_CountedPixel((1, 2, 3))] * 50 + [_CountedPixel((4, 5, 6, 7))] * 50

    rgba_pixels_of(pixels)

    assert _CountedPixel.length_questions == 2
