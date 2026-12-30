"""The per-pixel frame builder AnimatedSprite used before its one-array write, as a reference.

``frame_surface.build_frame_surface`` builds a frame's drawn surface with one numpy
write (sprite clean-up Task 5b step 2, option A). This is the same surface built pixel by pixel,
as the engine built it until then, under today's rule (only alpha 0 hides; the colorkey is
magenta unless the frame draws opaque magenta): the conservation test
(tests/test_workspace_sprite_files.py) compares the two on every repository sprite frame, and the
benchmark (tests/benchmarks/test_sprite_frame_benchmarks.py) times them.
"""

from __future__ import annotations

from collections import UserDict
from typing import TYPE_CHECKING, Any

import numpy as np
import pygame

from glitchygames.color import (
    MAGENTA_TRANSPARENCY_KEY,
    MAX_COLOR_CHANNEL_VALUE,
    RGBA_COMPONENT_COUNT,
    TRANSPARENCY_KEY_COLOR,
)
from glitchygames.sprites.frame_surface import colorkey_for
from glitchygames.sprites.pixel_utils import (
    _with_alpha,
    convert_pixels_to_rgb_if_possible,
    convert_pixels_to_rgba_if_needed,
    is_color_transparent,
    lookup_pixel_char,
    needs_alpha_channel,
    opaque_surface,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


class CountingColorMap(UserDict):
    """A color map that counts how many times it is asked for a glyph."""

    lookups = 0

    def __getitem__(self, key):
        """Count the lookup, then answer it.

        Returns:
            The glyph's color.

        """
        self.lookups += 1
        return super().__getitem__(key)


class CountingSurface(pygame.Surface):
    """A surface that counts its ``set_at`` calls: a builder that writes per pixel shows here."""

    set_at_calls = 0

    def set_at(self, *arguments: Any) -> None:
        """Count the call, then write the pixel."""
        self.set_at_calls += 1
        super().set_at(*arguments)


def frame_surface_pixel_by_pixel(
    width: int, height: int, pixels: Sequence[tuple[int, ...]]
) -> pygame.Surface:
    """Build a frame's drawn surface one ``set_at`` per pixel.

    Returns:
        pygame.Surface: The surface.

    """
    pixels_to_draw = pixels[: width * height]
    has_translucent_pixels = any(
        len(pixel) == RGBA_COMPONENT_COUNT and 0 < pixel[3] < MAX_COLOR_CHANNEL_VALUE
        for pixel in pixels_to_draw
    )
    if has_translucent_pixels:
        surface = pygame.Surface((width, height), pygame.SRCALPHA)
        transparent_color: tuple[int, ...] = TRANSPARENCY_KEY_COLOR
    else:
        surface = opaque_surface(width, height)
        visible = np.array(
            [pixel[:3] for pixel in pixels_to_draw if not is_color_transparent(pixel)]
            or [(0, 0, 0)],
            dtype=np.uint8,
        )
        colorkey = colorkey_for(visible=visible)
        surface.set_colorkey(colorkey)
        transparent_color = colorkey
    for pixel_index, pixel in enumerate(pixels_to_draw):
        position = (pixel_index % width, pixel_index // width)
        surface.set_at(position, transparent_color if is_color_transparent(pixel) else pixel)
    return surface


def alpha_surface_pixel_by_pixel(
    width: int,
    height: int,
    pixel_lines: Sequence[str],
    color_map: Mapping[str, tuple[int, ...]],
) -> pygame.Surface:
    """Build a loaded frame's image with per-pixel alpha, one ``set_at`` per pixel.

    This is ``pixel_utils.create_alpha_surface`` as it was before its array write.

    Returns:
        pygame.Surface: The surface.

    """
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    surface.fill(TRANSPARENCY_KEY_COLOR)
    for y, row in enumerate(pixel_lines):
        for x, char in enumerate(row):
            if x < width and y < height:
                surface.set_at((x, y), _with_alpha(color_map.get(char, TRANSPARENCY_KEY_COLOR)))
    return surface


def indexed_surface_pixel_by_pixel(
    width: int,
    height: int,
    pixel_lines: Sequence[str],
    color_map: Mapping[str, tuple[int, ...]],
) -> pygame.Surface:
    """Build a loaded frame's opaque image, one ``set_at`` per pixel.

    This is ``pixel_utils.create_indexed_surface`` as it was before its array write.

    Returns:
        pygame.Surface: The surface.

    """
    surface = opaque_surface(width, height)
    surface.fill(MAGENTA_TRANSPARENCY_KEY)
    for y, row in enumerate(pixel_lines):
        for x, char in enumerate(row):
            if x < width and y < height:
                color = color_map.get(char, TRANSPARENCY_KEY_COLOR)
                if len(color) == RGBA_COMPONENT_COUNT:
                    red, green, blue, alpha = color
                    if alpha == MAX_COLOR_CHANNEL_VALUE:
                        surface.set_at((x, y), (red, green, blue))
                    else:
                        surface.set_at((x, y), (255, 0, 255))
                else:
                    surface.set_at((x, y), color)
    return surface


def glyph_rows_of_pixels(
    width: int, height: int, pixels: Sequence[tuple[int, ...]]
) -> tuple[list[str], dict[str, tuple[int, ...]]]:
    """Return glyph rows and a color map that draw a frame's pixels: a glyph per distinct color.

    Returns:
        The rows and the glyph-to-color map.

    """
    glyph_of_color: dict[tuple[int, ...], str] = {}
    glyphs = [
        glyph_of_color.setdefault(pixel, chr(0x100 + len(glyph_of_color))) for pixel in pixels
    ]
    color_map = {glyph: color for color, glyph in glyph_of_color.items()}
    rows = [''.join(glyphs[row * width : (row + 1) * width]) for row in range(height)]
    return rows, color_map


def inflate_pixel_by_pixel(
    width: int,
    height: int,
    pixels: Sequence[str],
    color_map: Mapping[str, tuple[int, ...]],
) -> pygame.Surface:
    """Build a static sprite's image as ``BitmappySprite.inflate`` did, one ``set_at`` per pixel.

    A glyph the color map lacks is the transparency key; the surface is the display's converted
    per-pixel alpha one, as it was.

    Returns:
        pygame.Surface: The image.

    """
    image = pygame.Surface((width, height), pygame.SRCALPHA).convert_alpha()
    for y, row in enumerate(pixels):
        for x, glyph in enumerate(row):
            image.set_at((x, y), color_map.get(glyph, TRANSPARENCY_KEY_COLOR))
    return image


def canvas_surface_pixel_by_pixel(
    width: int, height: int, pixels: Sequence[Sequence[int]]
) -> pygame.Surface:
    """Build Bitmappy's canvas surface as its two loops did, one ``set_at`` per pixel.

    Returns:
        pygame.Surface: The per-pixel alpha surface of the pixels there are.

    """
    surface = pygame.Surface((width, height), pygame.SRCALPHA)
    for y in range(height):
        for x in range(width):
            pixel_num = y * width + x
            if pixel_num >= len(pixels):
                continue
            surface.set_at((x, y), pixels[pixel_num])
    return surface


def slider_border_pixel_by_pixel(surface: pygame.Surface, width: int, height: int) -> None:
    """Draw the alpha slider's gradient border on a surface as the slider manager's loops did."""
    surface.fill((0, 0, 0, 0))
    for x in range(int(width)):
        pixel_alpha = int((255 * x) / width) if width > 0 else 0
        pixel_color = (pixel_alpha, 0, pixel_alpha, pixel_alpha)
        if x < width - 1:
            surface.set_at((x, 0), pixel_color)
            surface.set_at((x, height - 1), pixel_color)
    for y in range(int(height)):
        surface.set_at((0, y), (0, 0, 0, 0))
        surface.set_at((width - 1, y), (255, 0, 255, 255))


def loaded_image_pixel_by_pixel(
    width: int, height: int, pixels: Sequence[tuple[int, ...]]
) -> pygame.Surface:
    """Build a loaded frame's image from its pixels with the per-pixel loops the loader had.

    The loader built the image from the rows and the color map, one ``set_at`` per pixel; a
    frame's pixels are those same colors, so each distinct color gets a glyph of its own here
    and the old builders run on those rows.

    Returns:
        pygame.Surface: The frame's image, per-pixel alpha when a pixel has an alpha below 255.

    """
    rows, color_map = glyph_rows_of_pixels(width, height, pixels)
    if needs_alpha_channel(pixels):
        return alpha_surface_pixel_by_pixel(width, height, rows, color_map)
    return indexed_surface_pixel_by_pixel(width, height, rows, color_map)


def extract_pixel_colors_per_pixel(
    pixel_lines: Sequence[str],
    width: int,
    height: int,
    color_map: Mapping[str, tuple[int, ...]],
) -> list[tuple[int, ...]]:
    """Look up each glyph's color one pixel at a time, as ``extract_pixel_colors`` did.

    ``extract_pixel_colors`` now reads the palette once per distinct glyph; the conservation
    tests compare the two on synthetic rows and on every repository sprite.

    Returns:
        One color per character of the rows, the key outside width x height.

    """
    pixels: list[tuple[int, ...]] = []
    for y, row in enumerate(pixel_lines):
        for x, char in enumerate(row):
            if x < width and y < height:
                pixels.append(color_map.get(char, TRANSPARENCY_KEY_COLOR))
            else:
                pixels.append(TRANSPARENCY_KEY_COLOR)
    return pixels


def glyph_colors_per_pixel(
    rows: Sequence[str], color_map: Mapping[str, object]
) -> tuple[list[list[object]], set[str]]:
    """Give each row's colors one glyph at a time, as Bitmappy's ``_glyph_colors`` did.

    Returns:
        The colors row by row (an unknown glyph is the key) and the unknown glyphs found.

    """
    unknown_glyphs: set[str] = set()
    colors: list[list[object]] = []
    for row in rows:
        row_colors: list[object] = []
        for glyph in row:
            if glyph in color_map:
                row_colors.append(color_map[glyph])
            else:
                unknown_glyphs.add(glyph)
                row_colors.append(TRANSPARENCY_KEY_COLOR)
        colors.append(row_colors)
    return colors, unknown_glyphs


def frame_pixels_per_pixel(
    rows: Sequence[str], width: int, height: int, color_map: Mapping[str, tuple[int, ...]]
) -> tuple[list[tuple[int, ...]], bool]:
    """Plan a frame's pixels one pixel at a time, as ``AnimatedSprite._frame_plan`` did.

    ``frame_pixels_from_rows`` finds the same colors with one lookup per distinct glyph; the
    conservation tests compare the two on every repository sprite frame.

    Returns:
        The pixels (RGBA when a pixel has an alpha below 255, else RGB) and whether alpha is needed.

    """
    raw_pixels = extract_pixel_colors_per_pixel(list(rows), width, height, dict(color_map))
    needs_alpha = needs_alpha_channel(raw_pixels)
    if needs_alpha:
        return convert_pixels_to_rgba_if_needed(raw_pixels), needs_alpha
    return convert_pixels_to_rgb_if_possible(raw_pixels), needs_alpha


def toml_chars_per_pixel(
    pixels: Sequence[tuple[int, ...]],
    width: int,
    height: int,
    color_map: Mapping[tuple[int, ...], str],
) -> list[str]:
    """Write each pixel's glyph one lookup at a time, as ``_convert_pixels_to_toml_chars`` did.

    ``AnimatedSprite._convert_pixels_to_toml_chars`` now finds each distinct pixel's glyph once;
    the conservation tests compare the two on synthetic pixels and every repository sprite frame.

    Returns:
        One string per row; a place past the last pixel is a dot.

    """
    map_uses_alpha = (
        any(len(key) == RGBA_COMPONENT_COUNT for key in color_map) if color_map else False
    )
    rows: list[str] = []
    for y in range(height):
        row_chars: list[str] = []
        for x in range(width):
            pixel_index = y * width + x
            if pixel_index < len(pixels):
                row_chars.append(
                    lookup_pixel_char(pixels[pixel_index], color_map, map_uses_alpha=map_uses_alpha)
                )
            else:
                row_chars.append('.')
        rows.append(''.join(row_chars))
    return rows


def surface_pixels_per_pixel(surface: pygame.Surface) -> list[tuple[int, int, int, int]]:
    """Read a surface one ``get_at`` at a time, as ``SpriteFrame.get_pixel_data`` did.

    Returns:
        The surface's (red, green, blue, alpha) pixels, row by row.

    """
    width, height = surface.get_size()
    pixels: list[tuple[int, int, int, int]] = []
    for y in range(height):
        for x in range(width):
            color = surface.get_at((x, y))
            pixels.append((color.r, color.g, color.b, color.a))
    return pixels


def surface_identity(surface: pygame.Surface) -> tuple[object, ...]:
    """Return what makes two frame surfaces draw the same: size, flags, key, bytes.

    Returns:
        tuple[object, ...]: The identity.

    """
    return (
        surface.get_size(),
        surface.get_flags() & pygame.SRCALPHA,
        surface.get_colorkey(),
        pygame.image.tobytes(surface, 'RGBA'),
    )


def canonical_pixels_per_pixel(
    pixels: Sequence[tuple[int, int, int, int]],
) -> list[tuple[int, int, int, int]]:
    """Make each pixel canonical one call at a time, as ``sprite_text_from_frames`` did.

    Returns:
        The pixels; a fully transparent one is the transparency key.

    """
    return [canonical_pixel_per_pixel(pixel=pixel) for pixel in pixels]


def canonical_pixel_per_pixel(*, pixel: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """The old ``sprite_text._canonical_pixel``: alpha 0 is the key, whatever its RGB.

    Returns:
        The pixel, or the transparency key (magenta at alpha 0) when its alpha is 0.

    """
    if pixel[3] == 0:
        return (*MAGENTA_TRANSPARENCY_KEY, 0)
    return pixel


def rgba_pixels_per_pixel(pixels: Sequence[tuple[int, ...]]) -> list[tuple[int, int, int, int]]:
    """Convert pixels to RGBA one at a time, as the canvas's ``get_pixel_data`` did.

    Returns:
        Each pixel as RGBA, an RGB pixel fully opaque.

    """
    rgba_pixels: list[tuple[int, int, int, int]] = []
    for pixel in pixels:
        if len(pixel) == RGBA_COMPONENT_COUNT:
            rgba_pixels.append((pixel[0], pixel[1], pixel[2], pixel[3]))
        else:
            rgba_pixels.append((pixel[0], pixel[1], pixel[2], MAX_COLOR_CHANNEL_VALUE))
    return rgba_pixels
