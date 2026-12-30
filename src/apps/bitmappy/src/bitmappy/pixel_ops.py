"""Pixel operations and ASCII rendering for the Bitmappy editor."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from glitchygames.color import MAX_COLOR_CHANNEL_VALUE, RGBA_COMPONENT_COUNT, TRANSPARENCY_KEY_COLOR

from .constants import LOG

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from glitchygames.sprites.animated import SpriteFrame


class PixelColorizer(Protocol):
    """What frame rendering needs of a renderer: its colorize_pixels (ASCIIRenderer has it)."""

    def colorize_pixels(self, pixels: str, colors: Mapping[str, tuple[int, ...]]) -> str:
        """Return the pixel rows drawn in each glyph's color."""
        ...


def brush_color_for(
    *, color: tuple[int, int, int, int], erasing: bool
) -> tuple[int, int, int, int]:
    """Return the color painting leaves: the transparency key while erasing, else the color.

    The mouse and the controllers paint through this one rule. Opaque magenta is a color like any
    other (sprite format version 2); only the eraser paints the key.

    Returns:
        tuple[int, int, int, int]: The RGBA color.

    """
    return TRANSPARENCY_KEY_COLOR if erasing else color


def _get_visible_width(text: str) -> int:
    """Get the visible width of text, excluding ANSI escape sequences.

    Args:
        text: Text possibly containing ANSI color codes

    Returns:
        int: Visible character count

    """
    import re

    # Remove ANSI escape sequences (color codes, etc.)
    ansi_escape = re.compile(r'\x1b\[[0-9;]*m')
    return len(ansi_escape.sub('', text))


def _combine_row_frames(row_frames: list[list[str]], separator: str) -> list[str]:
    """Combine multiple frame line lists horizontally into a single row.

    Args:
        row_frames: List of frame line lists.
        separator: String to place between frames.

    Returns:
        List of combined lines for this row.

    """
    max_lines = max(len(lines) for lines in row_frames)

    # Pad frames to have the same number of lines
    for lines in row_frames:
        if lines and len(lines) < max_lines:
            width = _get_visible_width(lines[0]) if lines else 0
            lines.extend([' ' * width] * (max_lines - len(lines)))

    # Combine frames horizontally
    row_lines: list[str] = []
    for line_idx in range(max_lines):
        line_parts: list[str] = []
        for frame_lines in row_frames:
            if line_idx < len(frame_lines):
                line_parts.append(frame_lines[line_idx])
            else:
                line_parts.append('')
        row_lines.append(separator.join(line_parts))
    return row_lines


def render_frames_side_by_side(
    frames: list[SpriteFrame],
    renderer: PixelColorizer,
    separator: str = '  ',
) -> str:
    """Render multiple frames side-by-side as ASCII art, wrapping to screen width.

    Args:
        frames: List of SpriteFrame objects to render
        renderer: What colours the rows (an ASCIIRenderer)
        separator: String to place between frames (default: two spaces)

    Returns:
        str: ASCII representation with frames arranged horizontally, wrapping at screen width

    """
    if not frames:
        return ''

    import shutil

    # Get terminal width
    terminal_width = shutil.get_terminal_size().columns

    # Render each frame to ASCII
    frame_outputs: list[list[str]] = []
    for frame in frames:
        ascii_output = render_frame_to_ascii(frame, renderer)
        if ascii_output:
            frame_outputs.append(ascii_output.split('\n'))
        else:
            # If rendering failed, use empty placeholder
            width, height = frame.get_size()
            frame_outputs.append([' ' * width] * height)

    # frame_outputs has one entry per frame, and there is at least one frame
    # Calculate frame width (visible characters only, excluding ANSI codes)
    frame_width = _get_visible_width(frame_outputs[0][0]) if frame_outputs[0] else 0
    separator_width = len(separator)

    # Calculate how many frames fit per row
    frames_per_row = max(1, (terminal_width + separator_width) // (frame_width + separator_width))

    # Split frames into rows
    frame_rows = [
        frame_outputs[i : i + frames_per_row] for i in range(0, len(frame_outputs), frames_per_row)
    ]

    # Render each row and combine vertically
    all_rows: list[str] = []
    for row_frames in frame_rows:
        row_lines = _combine_row_frames(row_frames, separator)

        # Add this row to all rows
        all_rows.append('\n'.join(row_lines))

    # Combine all rows vertically with a blank line separator
    return '\n\n'.join(all_rows)


def _rgba_of(pixel: tuple[int, ...]) -> tuple[int, ...]:
    """Return a pixel as RGBA: an RGB pixel is opaque.

    Returns:
        tuple[int, ...]: The (red, green, blue, alpha).

    """
    return pixel if len(pixel) == RGBA_COMPONENT_COUNT else (*pixel[:3], MAX_COLOR_CHANNEL_VALUE)


def _build_color_to_glyph_map(pixels: Sequence[tuple[int, ...]]) -> dict[tuple[int, ...], str]:
    """Map each distinct RGBA color in pixel data to a glyph of its own.

    Colors that differ only in alpha are different colors (the key and opaque magenta, a
    translucent green and an opaque one), so each gets its own glyph.

    Args:
        pixels: List of pixel tuples (RGB or RGBA; an RGB pixel is opaque).

    Returns:
        Dictionary mapping RGBA tuples to glyph characters.

    """
    from glitchygames.sprites import glyphs_for_color_count

    # dict.fromkeys keeps each pixel, then each color, once, in first-seen order: a frame holds
    # few colors in many pixels, so the RGBA form is worked out per distinct pixel
    distinct_colors = list(dict.fromkeys(map(_rgba_of, dict.fromkeys(map(tuple, pixels)))))

    # One glyph per color, never wrapped: two colors sharing a glyph drew one in the other's color
    glyphs = glyphs_for_color_count(len(distinct_colors))
    unique_colors: dict[tuple[int, ...], str] = dict(zip(distinct_colors, glyphs, strict=True))

    if unique_colors:
        LOG.debug(f'render_frame_to_ascii: Found {len(unique_colors)} unique colors')

    return unique_colors


def _build_ascii_grid(
    pixels: Sequence[tuple[int, ...]],
    width: int,
    height: int,
    color_map: Mapping[tuple[int, ...], str],
) -> str:
    """Build an ASCII grid string from pixel data and a color-to-glyph map.

    Args:
        pixels: List of pixel tuples (RGB or RGBA).
        width: Frame width in pixels.
        height: Frame height in pixels.
        color_map: Dictionary mapping RGBA tuples to glyph characters.

    Returns:
        Multiline string of glyph characters.

    """
    # Each distinct pixel's glyph is looked up once and taken by pixel; a row is a slice, and a
    # pixel the data lacks leaves its row short, as it always did
    visible_pixels = list(map(tuple, pixels[: width * height]))
    glyph_of_pixel = {
        pixel: color_map.get(_rgba_of(pixel), ' ') for pixel in dict.fromkeys(visible_pixels)
    }
    glyphs = ''.join(map(glyph_of_pixel.__getitem__, visible_pixels))
    return '\n'.join(glyphs[row * width : (row + 1) * width] for row in range(height))


def _build_renderer_color_dict(
    color_map: dict[tuple[int, ...], str],
) -> dict[str, tuple[int, ...]]:
    """Build the ASCII renderer's glyph-to-RGBA dictionary: each glyph stands for its color.

    Args:
        color_map: Dictionary mapping RGBA tuples to glyph characters.

    Returns:
        Dictionary mapping glyph characters to RGBA tuples.

    """
    return {char: rgba for rgba, char in color_map.items()}


def render_frame_to_ascii(frame: SpriteFrame, renderer: PixelColorizer) -> str:
    """Render a sprite frame to ASCII art.

    Args:
        frame: SpriteFrame object to render
        renderer: What colours the rows (an ASCIIRenderer)

    Returns:
        str: ASCII representation of the frame, or empty string on error

    """
    # A frame whose pixels cannot be read or laid out renders as nothing rather than raising
    try:
        glyph_grid = _build_frame_glyph_grid(frame)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        LOG.debug(f'Error rendering frame to ASCII: {e}')
        return ''
    if glyph_grid is None:
        return ''

    pixels_str, colors_dict = glyph_grid
    try:
        return renderer.colorize_pixels(pixels_str, colors_dict)
    except (AttributeError, KeyError, TypeError) as e:
        LOG.debug(f'Error colorizing pixels: {e}')
        return pixels_str


def _build_frame_glyph_grid(
    frame: SpriteFrame,
) -> tuple[str, dict[str, tuple[int, ...]]] | None:
    """Lay a frame's pixels out as a glyph grid, with the glyphs' colors for the renderer.

    Args:
        frame: SpriteFrame object to lay out.

    Returns:
        The glyph grid and the glyph-to-RGBA dictionary, or None when the frame has no pixels.

    """
    pixels = frame.get_pixel_data()
    if not pixels:
        return None

    width, height = frame.get_size()
    color_map = _build_color_to_glyph_map(pixels)
    pixels_str = _build_ascii_grid(pixels, width, height, color_map)
    colors_dict = _build_renderer_color_dict(color_map)
    return pixels_str, colors_dict
