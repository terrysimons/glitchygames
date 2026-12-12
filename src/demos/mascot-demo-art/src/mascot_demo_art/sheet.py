"""Render one or more owls' character sheets into one PNG: one labeled row per animation.

    uv run python -m mascot_demo_art.sheet OWL [OWL ...] --output OUT.png
        [--sprite SPRITE.toml ...] [--animation NAME ...] [--scale SCALE]

Each OWL is read from the sprite file the demo ships (``src/mascot_demo/sprites/<owl>.toml``, in
the repository checkout: ``demo_files``);
``--sprite`` adds a sprite file read from anywhere, such as one ``python -m
mascot_demo_art.build OWL --output FILE`` just wrote, to check an edit before it replaces
the demo's file (``hertz --sprite /tmp/hertz.toml`` puts the shipped and the edited owl one above
the other). One owl is the usual sheet; several are stacked, each its own block, in the order
given. ``--animation NAME`` keeps only that animation, or, when no animation has that name, the
ones whose names start with it (``--animation idle_s --animation emote_`` shows idle_s and every
emote: a few rows to compare across owls).

Every file is checked with the engine's schema and loaded with the engine's loader first. In a
block, the animations are grouped into sections, idle, walk, fly (by name prefix) and emotes; any
other animation goes under Other. Each row shows the first frame on a light panel (so it reads on
light too), then every frame, each at its frame's own size (owls' frames differ in size: each
holds everything its owl draws). Prints each sprite's color count. ``python -m
mascot_demo_art.build OWL --sheet`` renders the demo's ``sheets/<owl>-sheet.png`` with
``render_character_sheet``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pygame
from pydantic import BaseModel, ConfigDict

from glitchygames.exit_codes import ExitCode
from glitchygames.fonts.font_manager import TextFont, bundled_font
from mascot_demo_art.demo_files import DemoNotFoundError, demo_directory
from mascot_demo_art.sheet_drawing import (
    chosen_names,
    frame_colors,
    frame_surface,
    load_checked_sprite,
    owl_sprite_path,
    start_pygame,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.sprites.frame import SpriteFrame

BACKGROUND: Final = (22, 22, 30)
PANEL: Final = (34, 34, 46)
LIGHT_PANEL: Final = (205, 205, 212)
TEXT: Final = (230, 230, 240)
ACCENT: Final = (79, 227, 255)
SECTIONS: Final = (('Idle', 'idle_'), ('Walk', 'walk_'), ('Fly', 'fly_'), ('Emotes', 'emote_'))
DEFAULT_SCALE: Final = 4
# Layout, in sheet pixels
MARGIN: Final = 18
GAP: Final = 6
LABEL_WIDTH: Final = 150
TITLE_HEIGHT: Final = 70
HEADER_HEIGHT: Final = 44
# Vera Bold point sizes, matched by line height to the default-font sizes they replaced (40, 30
# and 24; bugs/2026-11-27-text-in-pygames-default-font-differs-by-platform.md)
TITLE_FONT_SIZE: Final = 23
HEADER_FONT_SIZE: Final = 17
LABEL_FONT_SIZE: Final = 13
# An animation row's panel reaches this far past the frames on each side, and its label sits in
ROW_PANEL_INSET: Final = 12
ROW_PANEL_PADDING: Final = 2
ROW_PANEL_RADIUS: Final = 4
LABEL_INSET: Final = 24
# Half a label line: the label's top sits this far above the row's middle
LABEL_HALF_HEIGHT: Final = 8
HEADER_TEXT_OFFSET: Final = 12

type Animations = list[tuple[str, list[SpriteFrame]]]
# A row of the sheet: a section header (its title, no frames) or an animation and its frames
type SheetRow = tuple[str, list[SpriteFrame] | None]
# One owl's block on a sheet: its heading line (name, color count, frame size, color budget) and the
# animations it shows, in the file's order
type OwlBlock = tuple[str, Animations]
# A frame's (width, height) on the sheet, in sheet pixels
type Tile = tuple[int, int]


class SheetSource(BaseModel):
    """One sprite file a sheet shows, and the title its block carries.

    Attributes:
        sprite_path: The sprite file.
        title: The block's title (the owl's file stem, or the file's).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    sprite_path: Path
    title: str


def block_tile(*, block: OwlBlock, scale: int) -> Tile:
    """Return the size a block's frames take on the sheet: its first frame's, scaled.

    Every frame of an owl is the same size (its ``OwlFrame``), so the first stands for all.

    Returns:
        (width, height) in sheet pixels.

    """
    _heading, animations = block
    width, height = animations[0][1][0].get_size()
    return (width * scale, height * scale)


def row_height(*, row: SheetRow, tile: Tile) -> int:
    """Return a row's height on the sheet.

    Returns:
        The height in pixels.

    """
    return HEADER_HEIGHT if row[1] is None else tile[1] + GAP


def sheet_rows(*, animations: Animations) -> list[SheetRow]:
    """Return a block's rows: each section's header, then its animations.

    Returns:
        The rows, in order.

    """
    rows: list[SheetRow] = []
    groups = [
        (title, [(name, frames) for name, frames in animations if name.startswith(prefix)])
        for title, prefix in SECTIONS
    ]
    others = [
        (name, frames)
        for name, frames in animations
        if not any(name.startswith(prefix) for _, prefix in SECTIONS)
    ]
    for title, members in [*groups, ('Other', others)]:
        if members:
            rows.append((title, None))
            rows.extend(members)
    return rows


def block_height(*, block: OwlBlock, tile: Tile) -> int:
    """Return a block's height: its title, then every row.

    Returns:
        The height in pixels.

    """
    _heading, animations = block
    rows = sheet_rows(animations=animations)
    return TITLE_HEIGHT + sum(row_height(row=row, tile=tile) for row in rows)


def _draw_animation_row(
    sheet: pygame.Surface,
    *,
    row: tuple[str, list[SpriteFrame]],
    top: int,
    tile: Tile,
    label_font: TextFont,
) -> None:
    """Draw one animation's row: its panel, label, frame 0 on light, then every frame."""
    name, frames = row
    tile_width, tile_height = tile
    panel = (
        ROW_PANEL_INSET,
        top - ROW_PANEL_PADDING,
        sheet.get_width() - 2 * ROW_PANEL_INSET,
        tile_height + 2 * ROW_PANEL_PADDING,
    )
    pygame.draw.rect(sheet, PANEL, panel, border_radius=ROW_PANEL_RADIUS)
    label = label_font.render(name, antialias=True, color=TEXT)
    sheet.blit(label, (LABEL_INSET, top + tile_height // 2 - LABEL_HALF_HEIGHT))
    light_x = MARGIN + LABEL_WIDTH
    pygame.draw.rect(sheet, LIGHT_PANEL, (light_x, top, tile_width, tile_height))
    sheet.blit(pygame.transform.scale(frame_surface(frames[0]), tile), (light_x, top))
    for index, frame in enumerate(frames):
        frame_x = light_x + (index + 1) * (tile_width + GAP)
        sheet.blit(pygame.transform.scale(frame_surface(frame), tile), (frame_x, top))


def _draw_block(sheet: pygame.Surface, *, block: OwlBlock, top: int, tile: Tile) -> None:
    """Draw one owl's block from ``top``: its heading, then each section's header and rows."""
    title_font = bundled_font(bold=True, size=TITLE_FONT_SIZE)
    header_font = bundled_font(bold=True, size=HEADER_FONT_SIZE)
    label_font = bundled_font(bold=True, size=LABEL_FONT_SIZE)
    heading, animations = block
    sheet.blit(title_font.render(heading, antialias=True, color=ACCENT), (MARGIN, top + MARGIN))
    row_top = top + TITLE_HEIGHT
    for row in sheet_rows(animations=animations):
        name, frames = row
        if frames is None:
            header = header_font.render(name, antialias=True, color=ACCENT)
            sheet.blit(header, (MARGIN, row_top + HEADER_TEXT_OFFSET))
        else:
            _draw_animation_row(
                sheet, row=(name, frames), top=row_top, tile=tile, label_font=label_font
            )
        row_top += row_height(row=row, tile=tile)


def draw_sheet(*, blocks: Sequence[OwlBlock], scale: int) -> pygame.Surface:
    """Draw a sheet: each owl's block, one above the other, each at its own frame size.

    Args:
        blocks: The owls' blocks, top to bottom.
        scale: How many sheet pixels each sprite pixel takes.

    Returns:
        The sheet: as wide as its widest block.

    """
    tiles = [block_tile(block=block, scale=scale) for block in blocks]
    width = max(
        MARGIN
        + LABEL_WIDTH
        + (max(len(frames) for _, frames in animations) + 1) * (tile_width + GAP)
        + MARGIN
        for (_, animations), (tile_width, _tile_height) in zip(blocks, tiles, strict=True)
    )
    height = (
        sum(block_height(block=block, tile=tile) for block, tile in zip(blocks, tiles, strict=True))
        + MARGIN
    )
    sheet = pygame.Surface((width, height))
    sheet.fill(BACKGROUND)
    top = 0
    for block, tile in zip(blocks, tiles, strict=True):
        _draw_block(sheet, block=block, top=top, tile=tile)
        top += block_height(block=block, tile=tile)
    return sheet


class SheetError(ValueError):
    """A sheet would show nothing: the patterns asked for pick no animation of a sprite."""


def owl_block(*, source: SheetSource, patterns: Sequence[str]) -> OwlBlock:
    """Check and load one sprite file, report it, and return its block.

    Args:
        source: The sprite file and its title.
        patterns: Keep only the animations these pick (``matching_names``; all, for none).

    Returns:
        The block.

    Raises:
        SheetError: If the patterns pick no animation.

    """
    sprite, color_budget = load_checked_sprite(sprite_path=source.sprite_path)
    every_animation: Animations = list(sprite.animations.items())
    colors = {
        color for _, frames in every_animation for frame in frames for color in frame_colors(frame)
    }
    sys.stdout.write(
        f'{source.title}: schema ok, animations={len(every_animation)} '
        f'sprite_colors={len(colors)}\n'
    )
    chosen = chosen_names(patterns=patterns, names=[name for name, _ in every_animation])
    animations = [(name, frames) for name, frames in every_animation if name in chosen]
    if not animations:
        message = f'{source.title}: no animation is or starts with {", ".join(patterns)}'
        raise SheetError(message)
    for name, frames in animations:
        sys.stdout.write(f'  {name}: {len(frames)} frames\n')
    width, height = animations[0][1][0].get_size()
    heading = f'{source.title}  ({len(colors)} colors, {width}x{height}, {color_budget})'
    return (heading, animations)


def render_sheet(
    *,
    sources: Sequence[SheetSource],
    output_path: Path,
    scale: int,
    patterns: Sequence[str] = (),
) -> pygame.Surface:
    """Check each sprite file, render their blocks into one sheet and save it as a PNG.

    Args:
        sources: The sprite files, top to bottom.
        output_path: The PNG to write.
        scale: How many sheet pixels each sprite pixel takes.
        patterns: Keep only the animations these pick (``matching_names``; all, for none).

    Returns:
        The sheet.

    """
    start_pygame()
    blocks = [owl_block(source=source, patterns=patterns) for source in sources]
    sheet = draw_sheet(blocks=blocks, scale=scale)
    pygame.image.save(sheet, str(output_path))
    return sheet


def render_character_sheet(*, sprite_path: Path, output_path: Path, scale: int) -> pygame.Surface:
    """Check one sprite file, render its sheet and save it as a PNG (the build's ``--sheet``).

    Args:
        sprite_path: The sprite file; its stem is the sheet's title.
        output_path: The PNG to write.
        scale: How many sheet pixels each sprite pixel takes.

    Returns:
        The sheet.

    """
    source = SheetSource(sprite_path=sprite_path, title=sprite_path.stem)
    return render_sheet(sources=[source], output_path=output_path, scale=scale)


def parse_arguments(*, arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the command line.

    Args:
        arguments: The arguments after the program name.

    Returns:
        The parsed arguments.

    """
    parser = argparse.ArgumentParser(
        prog='python -m mascot_demo_art.sheet',
        description="Render one or more owls' character sheets into one PNG.",
    )
    parser.add_argument(
        'owls', nargs='*', metavar='OWL', help="owl file stems (hertz): the demo's sprite files"
    )
    parser.add_argument('--output', type=Path, required=True, help='the PNG to write')
    parser.add_argument(
        '--sprite',
        type=Path,
        action='append',
        default=[],
        help='also show this sprite file (a fresh build, say); repeatable',
    )
    parser.add_argument(
        '--animation',
        action='append',
        default=[],
        metavar='NAME',
        help='show only this animation, or those starting with it; repeatable',
    )
    parser.add_argument('--scale', type=int, default=DEFAULT_SCALE)
    parsed = parser.parse_args(arguments)
    if not parsed.owls and not parsed.sprite:
        parser.error('name at least one OWL or --sprite')
    return parsed


def main(arguments: Sequence[str] | None = None) -> int:
    """Render the sheet the command line names.

    Args:
        arguments: The command line after the program name (None: ``sys.argv``'s).

    Returns:
        The exit code.

    """
    parsed = parse_arguments(arguments=sys.argv[1:] if arguments is None else arguments)
    try:
        demo = demo_directory()
    except DemoNotFoundError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.MISSING_INPUT
    sources = [
        *(
            SheetSource(sprite_path=owl_sprite_path(demo=demo, stem=stem), title=stem)
            for stem in parsed.owls
        ),
        *(SheetSource(sprite_path=path, title=path.stem) for path in parsed.sprite),
    ]
    missing = [source.sprite_path for source in sources if not source.sprite_path.is_file()]
    if missing:
        sys.stderr.write(f'no sprite file: {", ".join(str(path) for path in missing)}\n')
        return ExitCode.MISSING_INPUT
    try:
        sheet = render_sheet(
            sources=sources,
            output_path=parsed.output,
            scale=parsed.scale,
            patterns=parsed.animation,
        )
    except SheetError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    sys.stdout.write(f'wrote {parsed.output} {sheet.get_width()}x{sheet.get_height()}\n')
    return ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
