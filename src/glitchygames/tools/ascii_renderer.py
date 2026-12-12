#!/usr/bin/env python3
"""ASCII renderer for BitmappySprite colorized terminal output.

This module provides ASCII rendering capabilities for displaying
BitmappySprite objects with colorized terminal output.

Each pixel is one cell, a block in the color Bitmappy's canvas would show for it over a two-tone
checkerboard (``glitchygames.ui.checkerboard``): the checks alternate cell by cell, the top-left
one light; a transparent pixel (alpha 0, or a row's padding) shows its check, a translucent one
its color blended over the check, and an opaque one its own color, magenta included. Without
color support the pixels are returned as their glyphs.
"""

from typing import TYPE_CHECKING, Any, cast

from glitchygames.sprites.pixel_utils import PADDING_GLYPH, normalize_pixel_rows
from glitchygames.ui.checkerboard import check_color, color_over

from .terminal_utils import ColorMapper, TerminalDetector

if TYPE_CHECKING:
    from collections.abc import Mapping


class ASCIIRenderer:
    """Renders BitmappySprite objects as colorized ASCII art."""

    def __init__(self) -> None:
        """Initialize the ASCII renderer with color mapping and terminal detection."""
        self.color_mapper = ColorMapper()
        self.detector = TerminalDetector()
        self._render_cache: dict[str, str] = {}

    def _get_pixel_char(self, _char: str) -> str:
        """Get ASCII character for pixel.

        Args:
            _char: Character from sprite pixels (unused; all pixels render as blocks)

        Returns:
            str: ASCII character to display

        """
        # Always render pixels as a solid block; color comes from the pixel's mapped RGB
        return '█'

    def extract_colors_from_toml(
        self,
        toml_data: dict[str, Any],
    ) -> dict[str, tuple[int, int, int, int]]:
        """Extract color mappings from TOML data with alpha channel support.

        Args:
            toml_data: Parsed TOML data

        The document is at the current sprite format version (``parse_sprite_toml`` upgrades an
        older one), so each color is as the file gives it: opaque magenta is a color, and only
        alpha 0 is transparent.

        Returns:
            Dict mapping characters to RGBA tuples

        """
        colors: dict[str, tuple[int, int, int, int]] = {}

        if 'colors' in toml_data:
            colors_section: dict[str, Any] = toml_data['colors']

            for key, value in colors_section.items():
                if (
                    isinstance(value, dict)
                    and 'red' in value
                    and 'green' in value
                    and 'blue' in value
                ):
                    color_data = cast('dict[str, int]', value)
                    r: int = color_data['red']
                    g: int = color_data['green']
                    b: int = color_data['blue']

                    # Default alpha to 255 (opaque) if not specified
                    a: int = color_data.get('alpha', color_data.get('a', 255))
                    colors[key] = (r, g, b, a)

        return colors

    def extract_pixels_from_toml(self, toml_data: dict[str, Any]) -> str | None:
        """Extract pixels string from TOML data.

        Args:
            toml_data: Parsed TOML data

        Returns:
            str: Pixels string or None if not found

        """
        # Check for static sprite pixels
        if 'sprite' in toml_data and 'pixels' in toml_data['sprite']:
            return toml_data['sprite']['pixels']

        # Check for animated sprite pixels (first frame)
        if 'animation' in toml_data and len(toml_data['animation']) > 0:
            first_anim = toml_data['animation'][0]
            if 'frame' in first_anim and len(first_anim['frame']) > 0:
                first_frame = first_anim['frame'][0]
                if 'pixels' in first_frame:
                    return first_frame['pixels']

        return None

    def colorize_pixels(self, pixels: str, colors: Mapping[str, tuple[int, ...]]) -> str:
        """Colorize pixels string with terminal colors, transparency shown over checks.

        Args:
            pixels: Raw pixels string
            colors: Each glyph's color, (R, G, B) or (R, G, B, A)

        Returns:
            str: Colorized pixels string: a mapped or padded pixel is a block in the color it
            shows over its check; any other character is kept as it is.

        """
        if not self.detector.has_color_support():
            return pixels

        reset_code = self.color_mapper.get_reset_code()
        colorized_lines: list[str] = []
        # The loader's rows (normalize_pixel_rows): a padded pixel is transparent
        for row, line in enumerate(normalize_pixel_rows(pixels, colors.keys()).rows):
            cells: list[str] = []
            for column, char in enumerate(line):
                check = check_color(column=column, row=row)
                if char == PADDING_GLYPH:
                    shown = check
                elif char in colors:
                    shown = color_over(color=colors[char], background=check)
                else:
                    cells.append(char)
                    continue
                color_code = self.color_mapper.get_color_code(*shown)
                cells.append(f'{color_code}{self._get_pixel_char(char)}{reset_code}')
            colorized_lines.append(''.join(cells))

        return '\n'.join(colorized_lines)

    def _colorize_colors_section(self, colors: dict[str, tuple[int, int, int]]) -> str:
        """Colorize the colors section output using proper Bitmappy format.

        Args:
            colors: Color mapping dictionary

        Returns:
            str: Colorized colors section in proper Bitmappy format

        """
        if not self.detector.has_color_support():
            # Return plain TOML format using proper Bitmappy structure
            lines = ['[colors]']
            for char, (r, g, b) in colors.items():
                lines.extend([
                    f'[colors."{char}"]',
                    f'red = {r}',
                    f'green = {g}',
                    f'blue = {b}',
                    '',
                ])
            return '\n'.join(lines)

        lines = ['[colors]']
        for char, (r, g, b) in colors.items():
            color_code = self.color_mapper.get_color_code(r, g, b)
            reset_code = self.color_mapper.get_reset_code()

            # Colorize the character key
            colorized_char = f'{color_code}{char}{reset_code}'
            lines.extend([
                f'[colors."{colorized_char}"]',
                f'red = {r}',
                f'green = {g}',
                f'blue = {b}',
                '',
            ])

        return '\n'.join(lines)

    def render_sprite(self, sprite_data: dict[str, Any]) -> str:
        """Render a sprite as colorized ASCII.

        Args:
            sprite_data: TOML data for the sprite

        Returns:
            str: Colorized ASCII representation

        """
        # Create cache key
        cache_key = str(hash(str(sprite_data)))
        if cache_key in self._render_cache:
            return self._render_cache[cache_key]

        # Extract data
        colors = self.extract_colors_from_toml(sprite_data)
        pixels = self.extract_pixels_from_toml(sprite_data)

        if not pixels:
            return 'No pixels data found'

        # Build output
        output_lines: list[str] = []

        # Add sprite section
        if 'sprite' in sprite_data:
            sprite_section = sprite_data['sprite']
            output_lines.append('[sprite]')

            if 'name' in sprite_section:
                output_lines.append(f'name = "{sprite_section["name"]}"')

            # pixels is not empty: an empty one returned above
            output_lines.append('pixels = """')
            colorized_pixels = self.colorize_pixels(pixels, colors)
            output_lines.extend((colorized_pixels, '"""'))

        # Skip colors section - just show the colorized pixels

        result = '\n'.join(output_lines)

        # Cache the result
        self._render_cache[cache_key] = result
        return result

    def clear_cache(self) -> None:
        """Clear the render cache."""
        self._render_cache.clear()
        self.color_mapper.clear_cache()
