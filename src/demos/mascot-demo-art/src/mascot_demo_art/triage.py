"""Triage an owl while drawing it: zoom in on frames, check them, or measure its clipping.

    uv run python -m mascot_demo_art.triage zoom OWL [SELECTION ...] --output OUT.png
        [--sprite SPRITE.toml] [--scale SCALE] [--background demo|light|gray|checker] [--flat]
    uv run python -m mascot_demo_art.triage check OWL [--sprite SPRITE.toml]
        [--sides left,right] [--soft GLYPHS] [--animation NAME ...]
        [--frame-count NAME=LEAST[-MOST] ...]
    uv run python -m mascot_demo_art.triage clip OWL [--sprite SPRITE.toml]
        [--margin N]
    uv run python -m mascot_demo_art.triage pose OWL [DIRECTION ...] --output OUT.png
        [--set FIELD=VALUE ...] [--scale SCALE] [--background demo|light|gray|checker]

Each reads the sprite file the demo ships for OWL (``src/mascot_demo/sprites/<owl>.toml``, in the
repository checkout: ``demo_files``), or
with ``--sprite`` another file, such as one ``python -m mascot_demo_art.build OWL --only
MODULE --output FILE`` just wrote (a module tried out alone), checked with the engine's schema
first.

``zoom`` draws frames large, one row per animation, over a background (``demo``: the demo's dark
blue, the default; ``light``; ``gray``; ``checker``: a gray checkerboard that shows
transparency). A SELECTION is ``NAME[:FRAMES]``: NAME is an animation's name (``idle_s``: that one
alone), or else a prefix every animation starting with it matches (``fly_``, ``emote_``);
FRAMES is a comma-separated list of frame indexes (all frames when left out). No selection shows
every animation. ``--flat`` puts every chosen frame in one row. Prints the colors each frame
uses and the chosen frames' total (the magenta key counts as one, as the color profiles count it).

``check`` reports, for each frame of the chosen animations (all, or those ``--animation`` picks,
as a zoom's NAME does), any solid pixel on the canvas sides named (``left,right`` by default: a
crest or an antenna may reach the top, a shadow the bottom) and a frame that repeats the one
before it; and for the owl, any animation the demo plays that the file lacks (a partial build
from ``--only`` lacks most), any glyph outside the brief's 64 characters and any color close
enough to the magenta key to read as transparent. Solid means not the transparency key, not a
translucent color (alpha below 255: halos, glows, shadows) and not a ``--soft`` glyph. Each
``--frame-count NAME=LEAST[-MOST]`` also reports every animation NAME picks (as ``--animation``
does) whose frame count is outside that range (``--frame-count idle=4-6 --frame-count walk=6``:
an owl's own brief, as Tempest's was). It exits 0 when it finds nothing and 65
(``UNUSABLE_INPUT``) otherwise.

``clip`` reports, from the sprite file, the frames whose visible pixels touch each side, and,
from a build of the owl's drawing code with the canvas recorder on, every paint dropped off the
canvas by the drawing function that drew it, with how far past each side it reaches; with
``--margin N`` the canvas grows N pixels on every side and it adds what the frames hold, the
size the frame would need (``mascot_demo_art.clipping``; every owl's canvas keeps
its glyphs in ``mascot_demo_art.canvas_bounds.GlyphGrid``, which records them). It exits
0 when it finds nothing and 65 otherwise. ``clip`` and ``pose`` exit 66 (``MISSING_INPUT``) with
"no owl named OWL" when ``owls/`` holds no such owl; a module the owl's own code imports that is
missing is raised as it is, never reported as a missing owl.

``pose`` draws one pose of the owl's drawing code facing each DIRECTION named (all eight when
none is), in one row, as ``zoom`` draws frames: the owl's pose model with each ``--set
FIELD=VALUE`` (the value read as JSON when it parses, else as text: ``--set wing_spread=12
--set mood=sad``), nothing else changed. It needs an owl whose ``CHARACTER`` has a
``pose_preview`` (Cantrip, Farad, Retort and Tempest), and refuses any other by name.

These replace the per-owl helpers the owls were first drawn with (``zoom.py``, ``preview.py``,
``preview_module.py``, ``view.py``, ``strip.py``, ``edges.py``, ``edgecheck.py``,
``check_edges.py``, ``check.py``, ``checks.py`` and their shell wrappers, and the pose previews
``preview.py`` and Tempest's ``zoom.py``; the originals are in #346's "the owl generator scripts,
exactly as written"), and the earlier ``render_sprite_sheet``
(``zoom OWL --background checker --scale 6``).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

import pygame
from pydantic import BaseModel, ConfigDict, ValidationError

from glitchygames.exit_codes import ExitCode
from mascot_demo_art.build import UnknownOwlError, load_character
from mascot_demo_art.clipping import (
    ClipError,
    Side,
    drop_report,
    edge_report,
    measure_owl,
    touched_sides,
)
from mascot_demo_art.demo_files import DemoNotFoundError, demo_directory
from mascot_demo_art.owl_sprite import (
    BASE_MODULE,
    BRIEF_CHARACTERS,
    DIRECTIONS,
    EMOTE_PREFIX,
    EMOTES,
    MOVEMENTS,
    OPAQUE_ALPHA,
    Animation,
    DrawingModule,
    OwlCharacter,
    OwlSpriteError,
    sprite_text,
)
from mascot_demo_art.sheet_drawing import (
    MAGENTA,
    checked_sprite_file,
    chosen_names,
    frame_colors,
    frame_surface,
    load_checked_sprite,
    matching_names,
    owl_sprite_path,
    start_pygame,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from glitchygames.sprites.frame import SpriteFrame
    from glitchygames.sprites.sprite_file_schema import SpriteFile

# The backgrounds zoom draws on; 'demo' is the demo's own (mascot_demo.game.BACKGROUND_COLOR)
BACKGROUNDS: Final = MappingProxyType({
    'demo': (38, 54, 80),
    'light': (200, 200, 208),
    'gray': (90, 90, 90),
})
CHECKER_BACKGROUND: Final = 'checker'
# The checkerboard's two grays (render_sprite_sheet's, before it joined this tool)
CHECKER_DARK: Final = (90, 90, 90)
CHECKER_LIGHT: Final = (120, 120, 120)
DEFAULT_BACKGROUND: Final = 'demo'
DEFAULT_ZOOM_SCALE: Final = 8
# Space around each frame, in sheet pixels
PADDING: Final = 4
# A selection's name and its frame indexes are split by this; the indexes by commas
FRAMES_SEPARATOR: Final = ':'
# A color this close to the magenta key reads as transparent to the eye (tempest's checks.py's
# test): red and blue above the first, green below the second
MAGENTA_LIKE_RED_AND_BLUE_ABOVE: Final = 180
MAGENTA_LIKE_GREEN_BELOW: Final = 100

type Selected = list[tuple[str, list[SpriteFrame]]]


# The sides most owls keep clear (a crest, an antenna or a shadow may reach the top or bottom)
DEFAULT_SIDES: Final = (Side.LEFT, Side.RIGHT)


# A pose preview's frames are shown as this movement's animations (idle_s, idle_e, ...)
POSE_MOVEMENT: Final = 'idle'
# A pose's direction comes from the pose command's DIRECTION arguments, never from --set (a
# pose model that holds one would be drawn facing each DIRECTION all the same)
DIRECTION_FIELD: Final = 'direction'
# Any frame interval does: a pose preview is drawn, never played
POSE_FRAME_INTERVAL: Final = 1.0
# A --set's field and value, and a --frame-count's name and range, are split by this
ASSIGNMENT_SEPARATOR: Final = '='
RANGE_SEPARATOR: Final = '-'


class TriageError(ValueError):
    """A selection names no animation, or a frame the animation does not have."""


class FrameCountRule(BaseModel):
    """How many frames the animations a name picks must have (``--frame-count``).

    Attributes:
        pattern: An animation's name, or a prefix (``matching_names``).
        least: The fewest frames allowed.
        most: The most frames allowed.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    pattern: str
    least: int
    most: int


def parse_frame_count(text: str) -> FrameCountRule:
    """Parse ``NAME=LEAST[-MOST]`` (argparse's type for ``--frame-count``).

    Returns:
        The rule.

    Raises:
        argparse.ArgumentTypeError: If it is not a name, an equals sign and one or two counts.

    """
    pattern, separator, counts = text.partition(ASSIGNMENT_SEPARATOR)
    least, _, most = counts.partition(RANGE_SEPARATOR)
    most = most or least
    if not (pattern and separator and least.isdigit() and most.isdigit()):
        message = f'{text!r}: a frame count is NAME=LEAST or NAME=LEAST-MOST (idle=4-6)'
        raise argparse.ArgumentTypeError(message)
    return FrameCountRule(pattern=pattern, least=int(least), most=int(most))


def parse_field(text: str) -> tuple[str, object]:
    """Parse ``FIELD=VALUE`` (argparse's type for ``--set``): the value as JSON, else as text.

    Returns:
        (field, value).

    Raises:
        argparse.ArgumentTypeError: If there is no field before an equals sign.

    """
    field, separator, typed = text.partition(ASSIGNMENT_SEPARATOR)
    if not (field and separator):
        message = f'{text!r}: a field is set as FIELD=VALUE (wing_spread=12)'
        raise argparse.ArgumentTypeError(message)
    try:
        value: object = json.loads(typed)
    except json.JSONDecodeError:
        value = typed
    return field, value


def parse_selection(*, selection: str, animation_names: Sequence[str]) -> list[tuple[str, str]]:
    """Split a ``NAME[:FRAMES]`` selection into the animations it matches, each with its frames.

    Args:
        selection: The selection as typed (``idle_s:0,2``, ``fly_``).
        animation_names: The sprite's animations, in the file's order.

    Returns:
        (animation name, frame indexes as typed, '' for all) for each matching animation.

    Raises:
        TriageError: If no animation matches.

    """
    name, _, frames = selection.partition(FRAMES_SEPARATOR)
    matches = matching_names(pattern=name, names=animation_names)
    if not matches:
        message = f'{selection}: no animation is or starts with {name!r}'
        raise TriageError(message)
    return [(match, frames) for match in matches]


def chosen_frames(*, animation: str, frames: list[SpriteFrame], indexes: str) -> list[SpriteFrame]:
    """Return an animation's frames a comma-separated index list names (all, for '').

    Args:
        animation: The animation's name, for the error.
        frames: Its frames.
        indexes: The indexes as typed (``0,2``), or '' for every frame.

    Returns:
        The frames, in the order named.

    Raises:
        TriageError: If an index is not a whole number or the animation has no such frame.

    """
    if not indexes:
        return frames
    chosen: list[SpriteFrame] = []
    for typed in indexes.split(','):
        if not typed.strip().isdigit() or int(typed) >= len(frames):
            message = f'{animation}: no frame {typed!r} (it has {len(frames)})'
            raise TriageError(message)
        chosen.append(frames[int(typed)])
    return chosen


def select_frames(*, animations: Selected, selections: Sequence[str], flat: bool) -> Selected:
    """Return the rows a zoom draws: one per matched animation, or all in one row when flat.

    Args:
        animations: The sprite's animations and their frames, in the file's order.
        selections: The selections as typed (none: every animation, every frame).
        flat: Put every chosen frame in one row.

    Returns:
        (row label, frames) for each row.

    """
    by_name = dict(animations)
    if selections:
        rows: Selected = [
            (name, chosen_frames(animation=name, frames=by_name[name], indexes=indexes))
            for selection in selections
            for name, indexes in parse_selection(selection=selection, animation_names=list(by_name))
        ]
    else:
        rows = list(animations)
    if flat:
        return [(' '.join(name for name, _ in rows), [frame for _, row in rows for frame in row])]
    return rows


def draw_checkerboard(
    sheet: pygame.Surface, *, origin: tuple[int, int], size: tuple[int, int], scale: int
) -> None:
    """Draw a checkerboard of sprite-pixel squares behind a frame."""
    origin_x, origin_y = origin
    for row in range(size[1]):
        for column in range(size[0]):
            color = CHECKER_LIGHT if (row + column) % 2 else CHECKER_DARK
            square = (origin_x + column * scale, origin_y + row * scale, scale, scale)
            pygame.draw.rect(sheet, color, square)


def draw_zoom(*, rows: Selected, scale: int, background: str) -> pygame.Surface:
    """Draw the rows' frames large over a background.

    Args:
        rows: (row label, frames) for each row.
        scale: How many sheet pixels each sprite pixel takes.
        background: A name in BACKGROUNDS, or ``checker``.

    Returns:
        The sheet.

    """
    frame_width, frame_height = rows[0][1][0].get_size()
    cell = (frame_width * scale + 2 * PADDING, frame_height * scale + 2 * PADDING)
    most_frames = max(len(frames) for _, frames in rows)
    sheet = pygame.Surface((cell[0] * most_frames, cell[1] * len(rows)))
    sheet.fill(BACKGROUNDS.get(background, CHECKER_DARK))
    for row_index, (_label, frames) in enumerate(rows):
        for column_index, frame in enumerate(frames):
            size = frame.get_size()
            origin = (column_index * cell[0] + PADDING, row_index * cell[1] + PADDING)
            if background == CHECKER_BACKGROUND:
                draw_checkerboard(sheet, origin=origin, size=size, scale=scale)
            scaled = pygame.transform.scale(
                frame_surface(frame), (size[0] * scale, size[1] * scale)
            )
            sheet.blit(scaled, origin)
    return sheet


def report_colors(*, rows: Selected) -> None:
    """Print the colors each frame uses and how many the frames use together."""
    every_color: set[tuple[int, ...]] = set()
    for label, frames in rows:
        counts: list[str] = []
        for frame in frames:
            colors = frame_colors(frame)
            every_color |= colors
            counts.append(str(len(colors)))
        sys.stdout.write(f'{label}: {len(frames)} frames, colors per frame {" ".join(counts)}\n')
    sys.stdout.write(f'colors in these frames: {len(every_color)}\n')


class ZoomView(BaseModel):
    """How a zoom draws its frames.

    Attributes:
        scale: How many sheet pixels each sprite pixel takes.
        background: A name in BACKGROUNDS, or ``checker``.
        flat: Put every chosen frame in one row.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    scale: int = DEFAULT_ZOOM_SCALE
    background: str = DEFAULT_BACKGROUND
    flat: bool = False


def zoom(
    *, sprite_path: Path, output_path: Path, selections: Sequence[str], view: ZoomView
) -> pygame.Surface:
    """Check a sprite file, draw the chosen frames large and save the PNG.

    Args:
        sprite_path: The sprite file.
        output_path: The PNG to write.
        selections: ``NAME[:FRAMES]`` each (none: every animation).
        view: The scale, background and layout.

    Returns:
        The sheet.

    """
    start_pygame()
    sprite, _color_budget = load_checked_sprite(sprite_path=sprite_path)
    rows = select_frames(
        animations=list(sprite.animations.items()), selections=selections, flat=view.flat
    )
    report_colors(rows=rows)
    sheet = draw_zoom(rows=rows, scale=view.scale, background=view.background)
    pygame.image.save(sheet, str(output_path))
    return sheet


def soft_glyphs(*, sprite_file: SpriteFile, extra: str) -> frozenset[str]:
    """Return the glyphs a solid-pixel check ignores: the key, translucent colors and ``extra``.

    Returns:
        The glyphs.

    """
    return frozenset(
        glyph
        for glyph, color in sprite_file.colors.items()
        if (color.red, color.green, color.blue) == MAGENTA
        or (color.alpha is not None and color.alpha < OPAQUE_ALPHA)
    ) | frozenset(extra)


def color_problems(*, sprite_file: SpriteFile) -> list[str]:
    """Return a line for each glyph outside the brief's 64 and each color close to the key.

    Args:
        sprite_file: The checked sprite file.

    Returns:
        The problems, in the file's color order.

    """
    problems: list[str] = []
    for glyph, color in sprite_file.colors.items():
        if glyph not in BRIEF_CHARACTERS:
            problems.append(f"glyph {glyph!r} is not one of the brief's 64 characters")
        is_key = (color.red, color.green, color.blue) == MAGENTA
        if (
            not is_key
            and color.red > MAGENTA_LIKE_RED_AND_BLUE_ABOVE
            and color.blue > MAGENTA_LIKE_RED_AND_BLUE_ABOVE
            and color.green < MAGENTA_LIKE_GREEN_BELOW
        ):
            rgb = (color.red, color.green, color.blue)
            problems.append(f'glyph {glyph!r} {rgb} is close to the magenta key')
    return problems


def missing_animations(*, names: Sequence[str]) -> list[str]:
    """Return the animations the demo plays that a sprite lacks, in the demo's order.

    Returns:
        The missing animations' names.

    """
    expected = [
        *(f'{movement}_{direction}' for movement in MOVEMENTS for direction in DIRECTIONS),
        *(f'{EMOTE_PREFIX}_{emote}' for emote in EMOTES),
    ]
    return [name for name in expected if name not in names]


def frame_problems(
    *, sprite_file: SpriteFile, soft: frozenset[str], sides: Sequence[Side], patterns: Sequence[str]
) -> list[str]:
    """Return a line for each frame touching a side or repeating the frame before it.

    Args:
        sprite_file: The checked sprite file.
        soft: The glyphs that are not solid.
        sides: The sides solid pixels must not touch.
        patterns: Check only the animations these pick (``matching_names``; all, for none).

    Returns:
        The problems, in the file's order.

    """
    problems: list[str] = []
    names = [animation.namespace or '' for animation in sprite_file.animation]
    chosen = chosen_names(patterns=patterns, names=names)
    for name, animation in zip(names, sprite_file.animation, strict=True):
        if name not in chosen:
            continue
        previous: list[str] | None = None
        for index, frame in enumerate(animation.frame):
            rows: list[str] = [] if frame.pixels is None else frame.pixels.split()
            if not rows:
                continue
            touched = touched_sides(rows=rows, soft=soft, sides=sides)
            if touched:
                problems.append(f'{name} frame {index}: solid pixels on {", ".join(touched)}')
            if rows == previous:
                problems.append(f'{name} frame {index}: repeats frame {index - 1}')
            previous = rows
    return problems


def frame_count_problems(*, sprite_file: SpriteFile, rules: Sequence[FrameCountRule]) -> list[str]:
    """Return a line for each animation a rule picks whose frame count is outside its range.

    Returns:
        The problems, rule by rule, each in the file's order.

    """
    counts = {
        animation.namespace or '': len(animation.frame) for animation in sprite_file.animation
    }
    problems: list[str] = []
    for rule in rules:
        expected = str(rule.least) if rule.least == rule.most else f'{rule.least}-{rule.most}'
        problems.extend(
            f'{name}: {counts[name]} frames (expected {expected})'
            for name in matching_names(pattern=rule.pattern, names=list(counts))
            if not rule.least <= counts[name] <= rule.most
        )
    return problems


def check(
    *,
    sprite_path: Path,
    extra_soft: str,
    sides: Sequence[Side],
    patterns: Sequence[str],
    frame_counts: Sequence[FrameCountRule] = (),
) -> list[str]:
    """Check a sprite file against the schema, then report its frames' and animations' problems.

    Args:
        sprite_path: The sprite file.
        extra_soft: Glyphs to count as not solid besides the key and translucent colors.
        sides: The sides solid pixels must not touch.
        patterns: Check only the animations these pick (``matching_names``; all, for none).
        frame_counts: The frame-count ranges to hold animations to (none: no count is checked).

    Returns:
        The problems (none: the owl passes).

    """
    sprite_file = checked_sprite_file(sprite_path=sprite_path)
    names = [animation.namespace or '' for animation in sprite_file.animation]
    soft = soft_glyphs(sprite_file=sprite_file, extra=extra_soft)
    problems = [f'missing animation {name}' for name in missing_animations(names=names)]
    problems.extend(color_problems(sprite_file=sprite_file))
    problems.extend(
        frame_problems(sprite_file=sprite_file, soft=soft, sides=sides, patterns=patterns)
    )
    problems.extend(frame_count_problems(sprite_file=sprite_file, rules=frame_counts))
    return problems


def pose_sprite_text(
    *, character: OwlCharacter, directions: Sequence[str], fields: Sequence[tuple[str, object]]
) -> str:
    """Draw one pose facing each direction and return it as a sprite file's text.

    Each direction's frame is the animation ``idle_<direction>``, in the demo's direction order,
    written and checked by the build's own writer.

    Args:
        character: The owl.
        directions: The directions to draw it facing.
        fields: The pose's fields to set; the rest keep the pose model's defaults.

    Returns:
        The sprite file's text.

    Raises:
        TriageError: If the owl has no pose preview, a field sets the direction, or the fields
            make no pose.

    """
    preview = character.pose_preview
    if preview is None:
        message = f'{character.stem}: its CHARACTER has no pose_preview, so no pose can be drawn'
        raise TriageError(message)
    if any(field == DIRECTION_FIELD for field, _value in fields):
        message = (
            f'{character.stem}: --set {DIRECTION_FIELD} is refused: the DIRECTION arguments '
            f'choose the directions drawn ({", ".join(DIRECTIONS)})'
        )
        raise TriageError(message)
    try:
        pose = preview.pose_class.model_validate(dict(fields))
    except ValidationError as error:
        message = f'{character.stem}: no such pose: {error}'
        raise TriageError(message) from error
    animations: list[Animation] = [
        (f'{POSE_MOVEMENT}_{direction}', POSE_FRAME_INTERVAL, [preview.draw(direction, pose)])
        for direction in directions
    ]
    posed = character.model_copy(
        update={'modules': (DrawingModule(name=BASE_MODULE, animations=lambda: animations),)}
    )
    return sprite_text(character=posed)


def parse_sides(text: str) -> tuple[Side, ...]:
    """Parse ``left,right,top`` into sides (argparse's type for ``--sides``).

    Returns:
        The sides.

    Raises:
        argparse.ArgumentTypeError: If one is not a side.

    """
    try:
        return tuple(Side(part.strip()) for part in text.split(','))
    except ValueError as error:
        message = f'{text!r}: sides are {", ".join(side.value for side in Side)}'
        raise argparse.ArgumentTypeError(message) from error


def build_parser() -> argparse.ArgumentParser:
    """Return the command line's parser, with its ``zoom``, ``check`` and ``clip`` subcommands.

    Returns:
        The parser.

    """
    parser = argparse.ArgumentParser(
        prog='python -m mascot_demo_art.triage',
        description="Zoom in on an owl's frames, or check them for problems.",
    )
    commands = parser.add_subparsers(dest='command', required=True)
    zoom_parser = commands.add_parser('zoom', help='draw chosen frames large')
    check_parser = commands.add_parser('check', help="check the owl's frames")
    clip_parser = commands.add_parser(
        'clip', help='report edge-touching frames and paints dropped off the canvas'
    )
    pose_parser = commands.add_parser('pose', help='draw one pose facing chosen directions')
    for command in (zoom_parser, check_parser, clip_parser, pose_parser):
        command.add_argument('owl', metavar='OWL', help="the owl's file stem (hertz)")
    for command in (zoom_parser, check_parser, clip_parser):
        command.add_argument(
            '--sprite', type=Path, help="read this sprite file instead of the demo's"
        )
    pose_parser.add_argument(
        'directions', nargs='*', metavar='DIRECTION', help=f'one of {", ".join(DIRECTIONS)}'
    )
    pose_parser.add_argument(
        '--set',
        dest='fields',
        action='append',
        type=parse_field,
        default=[],
        metavar='FIELD=VALUE',
        help="set one of the pose's fields; repeatable",
    )
    for command in (zoom_parser, pose_parser):
        command.add_argument('--output', type=Path, required=True, help='the PNG to write')
        command.add_argument('--scale', type=int, default=DEFAULT_ZOOM_SCALE)
        command.add_argument(
            '--background', choices=[*BACKGROUNDS, CHECKER_BACKGROUND], default=DEFAULT_BACKGROUND
        )
    zoom_parser.add_argument('selections', nargs='*', metavar='SELECTION', help='NAME[:FRAMES]')
    zoom_parser.add_argument('--flat', action='store_true', help='every frame in one row')
    check_parser.add_argument(
        '--sides', type=parse_sides, default=DEFAULT_SIDES, help='left,right,top,bottom'
    )
    check_parser.add_argument('--soft', default='', help='more glyphs that are not solid')
    check_parser.add_argument(
        '--animation',
        action='append',
        default=[],
        metavar='NAME',
        help='check only this animation, or those starting with it; repeatable',
    )
    check_parser.add_argument(
        '--frame-count',
        dest='frame_counts',
        action='append',
        type=parse_frame_count,
        default=[],
        metavar='NAME=LEAST[-MOST]',
        help='the frames the animations NAME picks must have; repeatable',
    )
    clip_parser.add_argument(
        '--margin',
        type=int,
        default=0,
        help='grow the canvas this many pixels on every side and report what the frames hold',
    )
    return parser


def run_zoom(*, parsed: argparse.Namespace, sprite_path: Path) -> int:
    """Run ``zoom``.

    Returns:
        The exit code.

    """
    try:
        sheet = zoom(
            sprite_path=sprite_path,
            output_path=parsed.output,
            selections=parsed.selections,
            view=ZoomView(scale=parsed.scale, background=parsed.background, flat=parsed.flat),
        )
    except TriageError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    sys.stdout.write(f'wrote {parsed.output} {sheet.get_width()}x{sheet.get_height()}\n')
    return ExitCode.SUCCESS


def run_pose(*, parsed: argparse.Namespace) -> int:
    """Run ``pose``: draw the pose from the owl's drawing code and zoom in on it.

    Returns:
        The exit code.

    """
    unknown = [direction for direction in parsed.directions if direction not in DIRECTIONS]
    if unknown:
        sys.stderr.write(f'no direction {", ".join(unknown)} (one of {", ".join(DIRECTIONS)})\n')
        return ExitCode.OPTIONS_REFUSED
    try:
        character = load_character(stem=parsed.owl)
        text = pose_sprite_text(
            character=character,
            directions=parsed.directions or DIRECTIONS,
            fields=parsed.fields,
        )
    except UnknownOwlError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.MISSING_INPUT
    except (TriageError, OwlSpriteError) as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    with tempfile.TemporaryDirectory() as folder:
        sprite_path = Path(folder) / f'{parsed.owl}-pose.toml'
        sprite_path.write_text(text, encoding='utf-8')
        sheet = zoom(
            sprite_path=sprite_path,
            output_path=parsed.output,
            selections=(),
            view=ZoomView(scale=parsed.scale, background=parsed.background, flat=True),
        )
    sys.stdout.write(f'wrote {parsed.output} {sheet.get_width()}x{sheet.get_height()}\n')
    return ExitCode.SUCCESS


def run_clip(*, parsed: argparse.Namespace, sprite_path: Path) -> int:
    """Run ``clip``: the sprite file's edge-touching frames, then a measured build's drops.

    Returns:
        The exit code: success when no frame touches an edge and no paint is dropped.

    """
    lines = edge_report(sprite_file=checked_sprite_file(sprite_path=sprite_path))
    try:
        character = load_character(stem=parsed.owl)
        measurement = measure_owl(character=character, margin=parsed.margin)
    except UnknownOwlError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.MISSING_INPUT
    except (ClipError, OwlSpriteError) as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.UNUSABLE_INPUT
    findings = len(lines) + len(measurement.dropped)
    lines.extend(drop_report(measurement=measurement, margin=parsed.margin, frame=character.frame))
    for line in lines:
        sys.stdout.write(f'{parsed.owl}: {line}\n')
    sys.stdout.write(f'{parsed.owl}: {len(measurement.dropped)} paints dropped off the canvas\n')
    return ExitCode.UNUSABLE_INPUT if findings else ExitCode.SUCCESS


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the subcommand the command line names.

    Args:
        arguments: The command line after the program name (None: ``sys.argv``'s).

    Returns:
        The exit code.

    """
    parsed = build_parser().parse_args(sys.argv[1:] if arguments is None else arguments)
    if parsed.command == 'pose':
        return run_pose(parsed=parsed)
    try:
        demo = demo_directory()
    except DemoNotFoundError as error:
        sys.stderr.write(f'{error}\n')
        return ExitCode.MISSING_INPUT
    sprite_path: Path = parsed.sprite or owl_sprite_path(demo=demo, stem=parsed.owl)
    if not sprite_path.is_file():
        sys.stderr.write(f'no sprite file: {sprite_path}\n')
        return ExitCode.MISSING_INPUT
    if parsed.command == 'zoom':
        return run_zoom(parsed=parsed, sprite_path=sprite_path)
    if parsed.command == 'clip':
        return run_clip(parsed=parsed, sprite_path=sprite_path)
    problems = check(
        sprite_path=sprite_path,
        extra_soft=parsed.soft,
        sides=parsed.sides,
        patterns=parsed.animation,
        frame_counts=parsed.frame_counts,
    )
    for problem in problems:
        sys.stdout.write(f'{parsed.owl}: {problem}\n')
    sys.stdout.write(f'{parsed.owl}: {len(problems)} problems\n')
    return ExitCode.UNUSABLE_INPUT if problems else ExitCode.SUCCESS


if __name__ == '__main__':
    raise SystemExit(main())
