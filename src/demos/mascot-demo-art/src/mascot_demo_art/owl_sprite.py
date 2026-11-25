"""Assemble an owl's sprite file from its drawing modules: the one build every owl shares.

An owl's drawing modules each give ``animations()``, a list of ``(namespace, frame interval,
frames)`` where a frame is its ``OwlFrame``'s rows of palette characters (``height`` rows of
``width``), and may add colors of their own.
``sprite_text`` puts the animations in the demo's order (idle, walk and fly in each direction,
then the ten emotes), checks every frame and color, and writes the file with the engine's writer
(``write_sprite_toml``) in the form the engine saves: the version header, every frame naming its
namespace, the ``[sprite]`` name the demo shows and the ``8-bit+`` profile. No pygame display is
needed, so the build runs anywhere.
"""

from collections.abc import Callable, Collection, Mapping  # ruff: ignore[typing-only-standard-library-import] - pydantic reads them at runtime
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field

from glitchygames.sprites.animated import TRANSPARENCY_KEY_GLYPH
from glitchygames.sprites.sprite_file_schema import validate_sprite_file
from glitchygames.sprites.sprite_toml import parse_sprite_toml, write_sprite_toml
from mascot_demo_art.roster import display_name

# The square every owl's drawing code draws its figure in, in its own coordinates (0 to 31 on both
# axes): the owls' frame until 2026-11-24. Each owl's frame (``OwlFrame``) holds it at its center
FIGURE_SIZE: Final = 32
# 8-bit+ (the NES's 64-color master palette) allows 64 colors per sprite, the key among them
MAXIMUM_COLORS: Final = 64
PROFILE: Final = '8-bit+'
# The animation namespaces' parts, in the demo's order
DIRECTIONS: Final = ('s', 'se', 'e', 'ne', 'n', 'nw', 'w', 'sw')
MOVEMENTS: Final = ('idle', 'walk', 'fly')
EMOTES: Final = (
    'happy',
    'laugh',
    'love',
    'surprised',
    'confused',
    'sad',
    'angry',
    'sleepy',
    'thinking',
    'idea',
)
EMOTE_PREFIX: Final = 'emote'
# The module every build includes (``--only`` adds one more)
BASE_MODULE: Final = 'idle'
OPAQUE_ALPHA: Final = 255
# The glyph every owl writes its magenta transparency key as: the engine's own, outside the
# ordinary glyphs. Each owl's ``KEY`` is this, so no owl chooses a key of its own
TRANSPARENCY_KEY: Final = TRANSPARENCY_KEY_GLYPH
# The 64 characters the owl briefs draw with: the period, the letters, the digits and the key
BRIEF_CHARACTERS: Final = frozenset(
    '.aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789' + TRANSPARENCY_KEY
)
# The brief's colors in the order an owl reserves them for its modules ('.' stays transparent in
# bitmaps, so it is never a color), the modules that may add colors, and how many each reserves.
# '@' is not among them: it was the owls' key until 2026-11-23, and stays unreserved
RESERVABLE_CHARACTERS: Final = 'aAbBcCdDeEfFgGhHiIjJkKlLmMnNoOpPqQrRsStTuUvVwWxXyYzZ0123456789'
EXTENDING_MODULES: Final = ('locomotion', 'emotes_a', 'emotes_b')
CHARACTERS_PER_MODULE: Final = 8
FLIGHT_PREFIX: Final = 'fly_'

type Frame = list[str]
type Animation = tuple[str, float, list[Frame]]
type Color = tuple[int, int, int, int]


class OwlSpriteError(ValueError):
    """An owl's drawing modules give something its sprite file cannot hold."""


class OwlFrame(BaseModel):
    """An owl's frame: the size of every frame in its sprite file, its figure at the center.

    One per owl, its one source: the owl's canvases (``CanvasSettings.frame``, or a whole canvas
    of its own) and its ``OwlCharacter`` read the same ``FRAME`` constant, and the build refuses a
    frame of another size. The drawing code keeps drawing in its own coordinates, its figure in
    the ``FIGURE_SIZE`` square from 0 to 31, and the frame pads that square by the same number of
    pixels on opposite sides (the owner asked, 2026-11-23, for each owl's frame to hold everything
    it draws in every frame of every animation). So the figure's anchor is the frame's center:
    the demo places an owl by its frame's center, its figure lands where every other owl's does
    (the feet on one ground line, nothing jumping when Tab switches owls), and a mirrored view
    (Grimwire's) maps the frame onto itself. Both sides are even, so the center is a whole pixel.

    Attributes:
        width: The frame's width in pixels: even, and at least ``FIGURE_SIZE``.
        height: Its height in pixels: even, and at least ``FIGURE_SIZE``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    width: Annotated[int, Field(ge=FIGURE_SIZE, multiple_of=2)]
    height: Annotated[int, Field(ge=FIGURE_SIZE, multiple_of=2)]

    @property
    def figure_left(self) -> int:
        """The frame column the figure's column 0 is drawn in (the padding on each side)."""
        return (self.width - FIGURE_SIZE) // 2

    @property
    def figure_top(self) -> int:
        """The frame row the figure's row 0 is drawn in (the padding above and below)."""
        return (self.height - FIGURE_SIZE) // 2

    def bounds(self) -> tuple[int, int, int, int]:
        """Return the frame in the drawing code's coordinates, where the figure is 0 to 31.

        Returns:
            (first column, past-the-last column, first row, past-the-last row): a pixel is in
            the frame when ``first <= x < past_the_last`` on each axis.

        """
        return (
            -self.figure_left,
            self.width - self.figure_left,
            -self.figure_top,
            self.height - self.figure_top,
        )


class DrawingModule(BaseModel):
    """One of an owl's drawing modules: its animations and the colors it adds to the palette."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    animations: Callable[[], list[Animation]]
    # Character -> (red, green, blue) or (red, green, blue, alpha)
    palette_extension: Mapping[str, tuple[int, ...]] = Field(default_factory=dict)
    # The characters this module may add, when the owl reserves some per module; None: any
    # character the palette does not hold yet
    reserved_characters: str | None = None


def check_eye_name(*, name: str, known: Collection[str]) -> None:
    """Refuse an eye name an owl has no shape or state for, rather than draw a dark eye.

    For an owl whose eye names stay open text (its emotes pass shapes of their own), checked in
    every frame, seen or not, so a misspelt name fails the build instead of blanking the eye.

    Args:
        name: The pose's eye name, after any alias; ``''`` (a dark eye) is always allowed.
        known: Every name the owl can draw in this frame.

    Raises:
        OwlSpriteError: If the name is neither ``''`` nor known.

    """
    if name and name not in known:
        message = f'eye {name!r}: no such eye (one of {sorted(known)})'
        raise OwlSpriteError(message)


def reserved_module_glyphs(*, palette: Mapping[str, object]) -> dict[str, str]:
    """Return the characters reserved for each module's colors: 8 each, from those still free.

    For an owl whose modules each add their own colors to its palette (``DrawingModule``'s
    ``reserved_characters``), so no two modules can take the same character.

    Args:
        palette: The owl's base palette (only its characters are read).

    Returns:
        Module name -> its reserved characters, in ``RESERVABLE_CHARACTERS``' order.

    """
    free = [glyph for glyph in RESERVABLE_CHARACTERS if glyph not in palette]
    return {
        module: ''.join(free[index * CHARACTERS_PER_MODULE : (index + 1) * CHARACTERS_PER_MODULE])
        for index, module in enumerate(EXTENDING_MODULES)
    }


class PosePreview(BaseModel):
    """How the triage tool's ``pose`` draws one of an owl's poses facing a direction.

    Attributes:
        pose_class: The owl's pose model; ``pose`` builds one from the fields it is given.
        draw: (direction, pose) -> the frame's rows.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    pose_class: type[BaseModel]
    draw: Callable[[str, Any], Frame]


class OwlCharacter(BaseModel):
    """An owl: its file stem, frame, base palette, transparency key and drawing modules."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    stem: str
    # The size of every frame (the owl's ``FRAME``, which its canvases read too)
    frame: OwlFrame
    palette: Mapping[str, Color]
    transparency_key: str
    modules: tuple[DrawingModule, ...]
    # The characters the frames may use, when the owl holds them to a set narrower than its
    # palette (Cantrip and Diode: their brief's characters); None: any palette character
    allowed_characters: frozenset[str] | None = None
    # The characters a flight frame's outermost rows and columns may hold, so a flying owl never
    # touches the canvas edge (Diode: the key and its translucent shadows); None: no check
    flight_border_characters: frozenset[str] | None = None
    # The ``[colors]`` order: True writes the transparency key first and the rest sorted (Ohm and
    # Grimwire); False sorts them all, which puts the key ('\u2588') after every ordinary glyph
    transparency_key_first: bool = False
    # How the triage tool draws a chosen pose (None: the owl offers no pose preview)
    pose_preview: PosePreview | None = None

    def module_names(self) -> tuple[str, ...]:
        """Return the names of the modules ``--only`` can choose (every one but the base).

        Returns:
            The module names, in the owl's order.

        """
        return tuple(module.name for module in self.modules if module.name != BASE_MODULE)


def animation_order(*, namespace: str) -> tuple[int, int]:
    """Return where an animation goes in the file: movements by direction, then the emotes.

    Args:
        namespace: The animation's namespace (``walk_ne``, ``emote_happy``).

    Returns:
        A sort key.

    Raises:
        OwlSpriteError: If the namespace is none the demo plays.

    """
    kind, _, rest = namespace.partition('_')
    if kind in MOVEMENTS and rest in DIRECTIONS:
        return (MOVEMENTS.index(kind), DIRECTIONS.index(rest))
    if kind == EMOTE_PREFIX and rest in EMOTES:
        return (len(MOVEMENTS), EMOTES.index(rest))
    message = f'{namespace}: no animation the demo plays'
    raise OwlSpriteError(message)


def collect_animations(
    *, character: OwlCharacter, only: str | None = None
) -> tuple[list[Animation], dict[str, Color]]:
    """Run an owl's drawing modules and gather their animations and palette.

    Args:
        character: The owl.
        only: Build just the base module and this one (None: every module).

    Returns:
        The animations in the demo's order, and the palette with every module's colors.

    Raises:
        OwlSpriteError: If a module adds a character the palette already holds or one not
            reserved for it.

    """
    palette = dict(character.palette)
    animations: list[Animation] = []
    for module in character.modules:
        if only is not None and module.name not in {BASE_MODULE, only}:
            continue
        for character_name, color in module.palette_extension.items():
            if character_name in palette:
                message = f'{module.name}: {character_name!r} is already in the palette'
                raise OwlSpriteError(message)
            reserved = module.reserved_characters
            if reserved is not None and character_name not in reserved:
                message = f'{module.name}: {character_name!r} is not reserved for it ({reserved})'
                raise OwlSpriteError(message)
            palette[character_name] = _with_alpha(color=color)
        animations.extend(module.animations())
    animations.sort(key=lambda animation: animation_order(namespace=animation[0]))
    return animations, palette


def _with_alpha(*, color: tuple[int, ...]) -> Color:
    """Return a color as (red, green, blue, alpha), opaque when it gives no alpha.

    Returns:
        The color with its alpha.

    Raises:
        OwlSpriteError: If the color has neither three nor four channels.

    """
    match color:
        case (red, green, blue):
            return (red, green, blue, OPAQUE_ALPHA)
        case (red, green, blue, alpha):
            return (red, green, blue, alpha)
        case _:
            message = f'{color}: a color has three or four channels'
            raise OwlSpriteError(message)


def used_characters(
    *, animations: list[Animation], palette: Mapping[str, Color], frame: OwlFrame
) -> set[str]:
    """Check every frame's shape and return the palette characters the frames use.

    Args:
        animations: The animations.
        palette: The palette.
        frame: The owl's frame, the size every frame must be.

    Returns:
        The characters used.

    Raises:
        OwlSpriteError: If an animation has no frames, a frame is not the owl's frame's size, or
            a frame uses a character the palette lacks.

    """
    used: set[str] = set()
    for namespace, _frame_interval, frames in animations:
        if not frames:
            message = f'{namespace}: no frames'
            raise OwlSpriteError(message)
        for frame_index, rows in enumerate(frames):
            if len(rows) != frame.height or any(len(row) != frame.width for row in rows):
                message = f'{namespace} frame {frame_index}: not {frame.width}x{frame.height}'
                raise OwlSpriteError(message)
            for row in rows:
                used.update(row)
    unknown = used - set(palette)
    if unknown:
        message = f'characters not in the palette: {sorted(unknown)}'
        raise OwlSpriteError(message)
    return used


def check_character_rules(
    *, character: OwlCharacter, animations: list[Animation], used: set[str]
) -> None:
    """Check the frames against the owl's own declared rules (allowed and flight border characters).

    Args:
        character: The owl.
        animations: The animations, already shape-checked by ``used_characters``.
        used: The characters the frames use.

    Raises:
        OwlSpriteError: If the frames use a character the owl does not allow, or a flight frame
            touches the canvas edge.

    """
    allowed = character.allowed_characters
    if allowed is not None and not used <= allowed:
        message = f'{character.stem}: characters it does not allow: {sorted(used - allowed)}'
        raise OwlSpriteError(message)
    border_characters = character.flight_border_characters
    if border_characters is None:
        return
    for namespace, _frame_interval, frames in animations:
        if not namespace.startswith(FLIGHT_PREFIX):
            continue
        for frame_index, rows in enumerate(frames):
            border = {*rows[0], *rows[-1], *(row[0] for row in rows), *(row[-1] for row in rows)}
            if not border <= border_characters:
                message = f'{namespace} frame {frame_index}: touches the canvas edge'
                raise OwlSpriteError(message)


def sprite_document(*, character: OwlCharacter, only: str | None = None) -> dict[str, Any]:
    """Return an owl's sprite document, as ``parse_sprite_toml`` gives a file's.

    Args:
        character: The owl.
        only: Build just the base module and this one (None: every module).

    Returns:
        The document: header, ``[sprite]``, every animation and the colors the frames use, in
        the owl's color order.

    Raises:
        OwlSpriteError: If the sprite holds more colors than its profile allows (or any of
            ``collect_animations``'s, ``used_characters``'s and ``check_character_rules``'s
            refusals).

    """
    animations, palette = collect_animations(character=character, only=only)
    used = used_characters(animations=animations, palette=palette, frame=character.frame)
    check_character_rules(character=character, animations=animations, used=used)
    key = character.transparency_key
    characters = (
        [key, *sorted(used - {key})] if character.transparency_key_first else sorted(used | {key})
    )
    if len(characters) > MAXIMUM_COLORS:
        message = f'{character.stem}: {len(characters)} colors (limit {MAXIMUM_COLORS})'
        raise OwlSpriteError(message)
    return {
        'glitchygames': {'kind': 'sprite', 'version': 1},
        'sprite': {'name': display_name(stem=character.stem), 'profile': PROFILE},
        'animation': [
            {
                'namespace': namespace,
                'frame_interval': frame_interval,
                'loop': True,
                'frame': [
                    {
                        'namespace': namespace,
                        'frame_index': frame_index,
                        'pixels': pixel_text(rows=rows),
                    }
                    for frame_index, rows in enumerate(frames)
                ],
            }
            for namespace, frame_interval, frames in animations
        ],
        'colors': {
            character_name: color_table(color=palette[character_name])
            for character_name in characters
        },
    }


def pixel_text(*, rows: Frame) -> str:
    """Return a frame's rows as a sprite file's ``pixels`` value (one row per line).

    Shared with the forest's pieces (``forest.build``), which write the same way.

    Returns:
        The pixel text.

    """
    return ''.join(f'{row}\n' for row in rows)


def color_table(*, color: Color) -> dict[str, int]:
    """Return a color as its ``[colors]`` table, with ``alpha`` only when it is not opaque.

    Shared with the forest's pieces (``forest.build``).

    Returns:
        The table.

    """
    red, green, blue, alpha = color
    table = {'red': red, 'green': green, 'blue': blue}
    if alpha != OPAQUE_ALPHA:
        table['alpha'] = alpha
    return table


def sprite_text(*, character: OwlCharacter, only: str | None = None) -> str:
    """Return an owl's sprite file, written by the engine and checked against its schema.

    Args:
        character: The owl.
        only: Build just the base module and this one (None: every module).

    Returns:
        The file's text, in the engine's canonical saved form.

    """
    return checked_sprite_text(
        document=sprite_document(character=character, only=only),
        source_name=f'{character.stem}.toml',
    )


def checked_sprite_text(*, document: Mapping[str, Any], source_name: str) -> str:
    """Write a sprite document with the engine's writer, and check the text against its schema.

    The one writing path every generated sprite file takes: the owls' (``sprite_text``) and the
    forest's pieces' (``forest.build``).

    Args:
        document: The sprite document, as ``parse_sprite_toml`` gives a file's.
        source_name: The file's name, for the schema check's messages.

    Returns:
        The file's text, in the engine's canonical saved form.

    """
    text = write_sprite_toml(data=document)
    validate_sprite_file(
        data=parse_sprite_toml(text=text, source_name=source_name), source_name=source_name
    )
    return text
