"""Flatten a shaded sprite: each material keeps a base tone and at most one shadow tone.

The owner, 2026-11-27: Bitmappy's redrawn library (#346, "every sprite 8-bit+") looks 3D, shaded
as if lit from the upper left with highlights, shadows and smooth ramps. This writes a flat
version of each sprite, ``<stem>.8-bit+-flattened.sprite.gg.toml``, to ``OUTPUT_DIRECTORY``
(``sprite-comparison/flattened``, kept out of git by the owner's ``.git/info/exclude``), never
beside the sprite: a copy in Bitmappy's library folder would ship in its package. The sprite
itself is left as it is.

How a sprite is flattened, the same way every run:

- its visible colors are grouped into materials, most used first: each color joins the first
  material of its alpha and kind (near black, the outline and the deepest shadows; gray; or a
  hue) whose first color, its base, is within ``MATERIAL_HUE_DEGREES`` of its hue (in OKLab),
  else it starts a material of its own. Measuring from the base, not from any member, keeps a
  gradient (a flame's red to yellow) from chaining into one material, while a ramp's warm
  highlights and cool shadows still join their base;
- each material keeps its base, the color it uses most, and at most one shadow, the most used of
  its colors darker than the base by at least ``SHADOW_LIGHTNESS_STEP``; a lighter color (a
  highlight) becomes the base, and a darker one becomes whichever of base and shadow is nearer in
  lightness;
- a color merged into another loses its glyph, and its pixels take the kept color's glyph;
- everything else is kept: the transparency key and every transparent pixel, translucent colors'
  alpha, sizes, frames, timings, hitboxes, the header, ``color_budget`` and ``color_palette``. The
  file is written by the engine's writer, so it is sprite format version 2.

Usage, from the repository root::

    uv run python -m scripts.flatten_sprite_shading              # every Bitmappy library sprite
    uv run python -m scripts.flatten_sprite_shading --dry-run    # colors in -> out, nothing written
    uv run python -m scripts.flatten_sprite_shading path/to/sprite.toml
    uv run python -m scripts.flatten_sprite_shading --output-directory some/folder
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

from glitchygames.sprites import sprite_toml

# Bitmappy's sample library, the default when no path is given
LIBRARY = Path('src/apps/bitmappy/src/bitmappy/resources/sprites')
# What a flattened sprite's file name adds to its stem
FLATTENED_SUFFIX = '.8-bit+-flattened.sprite.gg.toml'
# Where the flattened copies go by default: apart from the library, which ships in Bitmappy's
# package
OUTPUT_DIRECTORY = Path('sprite-comparison/flattened')
# OKLab lightness below which a color is near black: the outline and the deepest shadows
NEAR_BLACK_LIGHTNESS = 0.25
# OKLab chroma below which a color is a gray
GRAY_CHROMA = 0.04
# How far a color's hue may be from its material's base hue (OKLab degrees)
MATERIAL_HUE_DEGREES = 20.0
# How much darker than the base a color must be to be the material's shadow
SHADOW_LIGHTNESS_STEP = 0.05
# Decimal places the color math is rounded to, so a comparison never turns on a last bit
PRECISION = 9
OPAQUE = 255
DESCRIPTION = 'Flatten a shaded sprite: each material keeps a base tone and at most one shadow.'

type Rgba = tuple[int, int, int, int]


def _linear(channel: int) -> float:
    """Return an sRGB channel (0-255) as linear light (0-1).

    Returns:
        float: The linear value.

    """
    value = channel / 255
    if value <= 0.04045:  # ruff: ignore[magic-value-comparison] - the sRGB transfer function's break point
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def oklab(rgba: Rgba) -> tuple[float, float, float]:
    """Return a color's OKLab lightness, a and b (Björn Ottosson's OKLab, 2020).

    Source: https://bottosson.github.io/posts/oklab/ (the linear sRGB to OKLab matrices).

    Returns:
        tuple[float, float, float]: Lightness (0-1), a and b.

    """
    red, green, blue = (_linear(channel) for channel in rgba[:3])
    long_cone = 0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue
    medium_cone = 0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue
    short_cone = 0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue
    long_root, medium_root, short_root = (
        math.copysign(abs(value) ** (1 / 3), value)
        for value in (long_cone, medium_cone, short_cone)
    )
    lightness = 0.2104542553 * long_root + 0.7936177850 * medium_root - 0.0040720468 * short_root
    a = 1.9779984951 * long_root - 2.4285922050 * medium_root + 0.4505937099 * short_root
    b = 0.0259040371 * long_root + 0.7827717662 * medium_root - 0.8086757660 * short_root
    return round(lightness, PRECISION), round(a, PRECISION), round(b, PRECISION)


def _rgba(color: dict[str, int]) -> Rgba:
    return (
        color.get('red', 0),
        color.get('green', 0),
        color.get('blue', 0),
        color.get('alpha', OPAQUE),
    )


def _animations(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the document's ``[[animation]]`` tables (none for a static sprite).

    Returns:
        list[dict[str, Any]]: The tables.

    """
    animations: list[dict[str, Any]] = document.get('animation') or []
    return animations


def _frames(animation: dict[str, Any]) -> list[dict[str, Any]]:
    """Return an animation's ``[[animation.frame]]`` tables.

    Returns:
        list[dict[str, Any]]: The tables.

    """
    frames: list[dict[str, Any]] = animation.get('frame') or []
    return frames


def _pixel_strings(document: dict[str, Any]) -> list[str]:
    """Return every pixel string the document draws: its static pixels and every frame's.

    Returns:
        list[str]: The strings.

    """
    strings: list[str] = []
    sprite: dict[str, Any] = document.get('sprite', {})
    if 'pixels' in sprite:
        strings.append(sprite['pixels'])
    for animation in _animations(document):
        strings.extend(str(frame['pixels']) for frame in _frames(animation) if 'pixels' in frame)
    return strings


def _hue_degrees(a: float, b: float) -> float:
    return math.degrees(math.atan2(b, a)) % 360


def _hue_distance(first: float, second: float) -> float:
    difference = abs(first - second) % 360
    return min(difference, 360 - difference)


def _kind(color: Rgba) -> str:
    """Return a color's kind: near black, gray or chromatic.

    Returns:
        str: The kind.

    """
    lightness, a, b = oklab(color)
    if lightness < NEAR_BLACK_LIGHTNESS:
        return 'near black'
    if math.hypot(a, b) < GRAY_CHROMA:
        return 'gray'
    return 'chromatic'


def _materials(usage: dict[Rgba, int]) -> list[list[Rgba]]:
    """Group visible colors into materials (see the module docstring), in a fixed order.

    Returns:
        list[list[Rgba]]: Each material's colors, its base (most used) first.

    """
    materials: list[list[Rgba]] = []
    for color in sorted(usage, key=lambda color: (-usage[color], color)):
        kind = _kind(color)
        hue = _hue_degrees(*oklab(color)[1:])
        for material in materials:
            base = material[0]
            if base[3] != color[3] or _kind(base) != kind:
                continue
            if kind == 'chromatic' and (
                _hue_distance(hue, _hue_degrees(*oklab(base)[1:])) > MATERIAL_HUE_DEGREES
            ):
                continue
            material.append(color)
            break
        else:
            materials.append([color])
    return materials


def _flat_tones(material: list[Rgba], usage: dict[Rgba, int]) -> dict[Rgba, Rgba]:
    """Map each of a material's colors to its base or its shadow.

    Returns:
        dict[Rgba, Rgba]: Each color's flat tone.

    """

    def most_used(colors: list[Rgba]) -> Rgba:
        return min(colors, key=lambda color: (-usage[color], color))

    base = most_used(material)
    base_lightness = oklab(base)[0]
    darker = [
        color for color in material if oklab(color)[0] < base_lightness - SHADOW_LIGHTNESS_STEP
    ]
    shadow = most_used(darker) if darker else None
    tones: dict[Rgba, Rgba] = {}
    for color in material:
        lightness = oklab(color)[0]
        if shadow is None or lightness >= base_lightness:
            tones[color] = base
            continue
        shadow_lightness = oklab(shadow)[0]
        nearer_shadow = abs(lightness - shadow_lightness) < abs(lightness - base_lightness)
        tones[color] = shadow if nearer_shadow else base
    return tones


def flattened_document(*, document: dict[str, Any]) -> dict[str, Any]:
    """Return a sprite document with its shading flattened (see the module docstring).

    Returns:
        dict[str, Any]: The flattened document; the given one is not changed.

    """
    colors: dict[str, dict[str, int]] = document['colors']
    key = sprite_toml.TRANSPARENCY_KEY_GLYPH
    usage_by_glyph: dict[str, int] = {}
    for string in _pixel_strings(document):
        for glyph in string:
            if glyph != '\n':
                usage_by_glyph[glyph] = usage_by_glyph.get(glyph, 0) + 1
    glyph_of: dict[Rgba, str] = {}
    usage: dict[Rgba, int] = {}
    for glyph, color in colors.items():
        rgba = _rgba(color)
        if glyph == key or rgba[3] == 0:
            continue
        glyph_of.setdefault(rgba, glyph)
        usage[rgba] = usage.get(rgba, 0) + usage_by_glyph.get(glyph, 0)
    tones: dict[Rgba, Rgba] = {}
    for material in _materials(usage):
        tones.update(_flat_tones(material, usage))
    # Each glyph draws its color's flat tone, under the glyph that tone's color had
    table = {
        glyph: glyph_of[tones[_rgba(color)]]
        for glyph, color in colors.items()
        if _rgba(color) in tones and glyph_of[tones[_rgba(color)]] != glyph
    }
    translation = {ord(old): new for old, new in table.items()}
    flattened: dict[str, Any] = {**document}
    flattened['colors'] = {glyph: color for glyph, color in colors.items() if glyph not in table}
    sprite: dict[str, Any] = document.get('sprite', {})
    if 'pixels' in sprite:
        flattened['sprite'] = {**sprite, 'pixels': str(sprite['pixels']).translate(translation)}
    if _animations(document):
        flattened['animation'] = [
            {
                **animation,
                'frame': [
                    {**frame, 'pixels': str(frame['pixels']).translate(translation)}
                    if 'pixels' in frame
                    else frame
                    for frame in _frames(animation)
                ],
            }
            for animation in _animations(document)
        ]
    return flattened


def visible_color_count(document: dict[str, Any]) -> int:
    """Return how many distinct visible colors a document defines.

    Returns:
        int: The count.

    """
    return len({_rgba(color) for color in document['colors'].values() if _rgba(color)[3] != 0})


def flattened_text(*, text: str, source_name: str) -> str:
    """Return a sprite file's text flattened, written by the engine's writer.

    Returns:
        str: The flattened file's text.

    """
    document = sprite_toml.parse_sprite_toml(text=text, source_name=source_name)
    return sprite_toml.write_sprite_toml(data=flattened_document(document=document))


def library_sprites(*, library: Path = LIBRARY) -> list[Path]:
    """Return the library's sprites: every ``<stem>.<budget>.sprite.gg.toml`` file in it.

    Comparison copies live apart from the library (``sprite-comparison/``), so every file counts.

    Returns:
        list[Path]: The files, sorted.

    """
    return sorted(library.glob('*.toml'))


def flattened_path(sprite_file: Path, *, output_directory: Path) -> Path:
    """Return where a sprite's flattened version is written: in the output directory.

    Returns:
        Path: The path.

    """
    return output_directory / (sprite_file.name.split('.', maxsplit=1)[0] + FLATTENED_SUFFIX)


def main(argv: list[str] | None = None) -> int:
    """Flatten the given sprites (or the library's) and report each one's colors in and out.

    Returns:
        int: The exit code (0).

    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument(
        'paths', nargs='*', type=Path, help="sprite files (default: Bitmappy's library)"
    )
    parser.add_argument('--dry-run', action='store_true', help='report only; write nothing')
    parser.add_argument(
        '--output-directory',
        type=Path,
        default=OUTPUT_DIRECTORY,
        help=f'where the flattened copies are written (default: {OUTPUT_DIRECTORY})',
    )
    arguments = parser.parse_args(argv)
    if not arguments.dry_run:
        arguments.output_directory.mkdir(parents=True, exist_ok=True)
    for sprite_file in arguments.paths or library_sprites():
        text = sprite_file.read_text(encoding='utf-8')
        before = sprite_toml.parse_sprite_toml(text=text, source_name=str(sprite_file))
        after = flattened_document(document=before)
        colors_in, colors_out = visible_color_count(before), visible_color_count(after)
        sys.stdout.write(f'{sprite_file.name}: {colors_in} -> {colors_out} colors\n')
        if not arguments.dry_run:
            flattened_path(sprite_file, output_directory=arguments.output_directory).write_text(
                sprite_toml.write_sprite_toml(data=after), encoding='utf-8'
            )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
