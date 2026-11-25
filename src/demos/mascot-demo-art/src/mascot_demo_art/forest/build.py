"""Rebuild the forest's sprite files: ``uv run python -m mascot_demo_art.forest.build``.

Each piece in ``FOREST_PIECES`` is drawn and written to the demo's
``src/mascot_demo/sprites/forest/<piece>.toml`` in the repository checkout (``demo_files``), or
into ``--output-directory DIR``. A piece's file is a static sprite (``[sprite]`` with its
``pixels``: the engine loads it as a one-frame ``AnimatedSprite``) written by the same writer the
owls' files are (``owl_sprite.checked_sprite_text``): the version header, the piece's name, the
``8-bit+`` profile, and its colors with the ``█`` transparency key, sorted. No pygame display is
needed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from glitchygames.exit_codes import ExitCode
from mascot_demo_art.demo_files import DemoNotFoundError, forest_sprites_directory
from mascot_demo_art.forest.backdrop import draw_backdrop
from mascot_demo_art.forest.ground import draw_moss, draw_roots, draw_stones
from mascot_demo_art.forest.pieces import FOREST_PIECES, KEY_COLOR
from mascot_demo_art.owl_sprite import (
    MAXIMUM_COLORS,
    OPAQUE_ALPHA,
    PROFILE,
    TRANSPARENCY_KEY,
    checked_sprite_text,
    color_table,
    pixel_text,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from mascot_demo_art.forest.pieces import ForestPiece, PieceArt


class ForestSpriteError(ValueError):
    """A forest piece has no drawing, or its drawing is something its sprite file cannot hold."""


def piece_art(*, piece: ForestPiece) -> PieceArt:
    """Draw a piece with its drawing.

    Args:
        piece: The piece.

    Returns:
        Its art.

    Raises:
        ForestSpriteError: If the forest has no drawing for the piece.

    """
    match piece.name:
        case 'backdrop':
            return draw_backdrop(piece=piece)
        case 'moss':
            return draw_moss(piece=piece)
        case 'roots':
            return draw_roots(piece=piece)
        case 'stones':
            return draw_stones(piece=piece)
        case _:
            message = f'{piece.name}: no drawing for this piece'
            raise ForestSpriteError(message)


def piece_file_text(*, piece: ForestPiece, art: PieceArt) -> str:
    """Check a piece's art against the piece and its profile, and return its sprite file.

    Args:
        piece: The piece.
        art: Its art.

    Returns:
        The file's text, in the engine's canonical saved form.

    Raises:
        ForestSpriteError: If the art is not the piece's size, gives a glyph two colors (the key
            among them: the writer adds it), uses a glyph with no color, or
            holds more colors than the 8-bit+ profile allows (the key, which every file holds,
            counted).

    """
    if len(art.rows) != piece.height or any(len(row) != piece.width for row in art.rows):
        message = f'{piece.name}: not {piece.width}x{piece.height}'
        raise ForestSpriteError(message)
    palette = ((TRANSPARENCY_KEY, KEY_COLOR), *art.palette)
    glyphs = [glyph for glyph, _color in palette]
    repeated = sorted({glyph for glyph in glyphs if glyphs.count(glyph) > 1})
    if repeated:
        message = f'{piece.name}: glyphs given more than one color: {repeated}'
        raise ForestSpriteError(message)
    unknown = set(''.join(art.rows)) - set(glyphs)
    if unknown:
        message = f'{piece.name}: glyphs with no color: {sorted(unknown)}'
        raise ForestSpriteError(message)
    if len(palette) > MAXIMUM_COLORS:
        message = f'{piece.name}: {len(palette)} colors (limit {MAXIMUM_COLORS})'
        raise ForestSpriteError(message)
    document: dict[str, Any] = {
        'glitchygames': {'kind': 'sprite', 'version': 1},
        'sprite': {
            'name': piece.name,
            'profile': PROFILE,
            'pixels': pixel_text(rows=list(art.rows)),
        },
        'colors': {
            glyph: color_table(color=(*color, OPAQUE_ALPHA)) for glyph, color in sorted(palette)
        },
    }
    return checked_sprite_text(document=document, source_name=f'{piece.name}.toml')


def piece_sprite_text(*, piece: ForestPiece) -> str:
    """Return a piece's sprite file: its drawing, checked and written by the engine's writer.

    Args:
        piece: The piece.

    Returns:
        The file's text.

    """
    return piece_file_text(piece=piece, art=piece_art(piece=piece))


def parse_arguments(*, arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        arguments: The arguments after the program name.

    Returns:
        The parsed arguments.

    """
    parser = argparse.ArgumentParser(
        prog='python -m mascot_demo_art.forest.build',
        description="Rebuild the forest's sprite files from their drawing code.",
    )
    parser.add_argument(
        '--output-directory',
        type=Path,
        help="write the files here (default: the demo's sprites/forest/)",
    )
    return parser.parse_args(arguments)


def main(arguments: Sequence[str] | None = None) -> int:
    """Rebuild every forest piece's sprite file.

    Args:
        arguments: The command line after the program name (None: ``sys.argv``'s).

    Returns:
        The exit code.

    """
    parsed = parse_arguments(arguments=sys.argv[1:] if arguments is None else arguments)
    output_directory: Path | None = parsed.output_directory
    if output_directory is None:
        try:
            output_directory = forest_sprites_directory()
        except DemoNotFoundError as error:
            sys.stderr.write(f'{error}\n')
            return ExitCode.MISSING_INPUT
    output_directory.mkdir(parents=True, exist_ok=True)
    for piece in FOREST_PIECES:
        output = output_directory / f'{piece.name}.toml'
        output.write_text(piece_sprite_text(piece=piece), encoding='utf-8')
        sys.stdout.write(f'wrote {output}\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
