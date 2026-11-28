r"""The sprite file schema: every value a sprite file holds, checked once, at load.

A sprite file's values were trusted as written: a ``frame_interval`` of text loaded without a word
and crashed the game on its first frame, in ``AnimatedSprite.update`` (reproduced 2026-11-17).
The loaders now pass the parsed file through ``validate_sprite_file`` first, so a bad value fails
at load, naming the file and the field. It is pygame-free on purpose:
plans/2026-11-17-sprite-generation-in-the-ai-service.md moves it into the
``glitchygames-sprite-format`` package, so the engine's loader and the AI service accept exactly the
same files.

Rules:

1. Values are checked strictly: text is never a number, a boolean never a number, and a number
   never text.
2. ``frame_interval`` is a positive number of seconds (``0.25`` is a quarter of a second), on an
   animation or a frame. Color channels and alpha are whole numbers from 0 to 255. A hitbox's
   width and height are whole numbers from 0, its offsets whole numbers. A frame index is a whole
   number from 0. ``loop`` is a boolean. ``tags`` is a list of text.
3. The optional ``[glitchygames]`` header is ``kind = "sprite"`` and ``version = N`` (see
   ``sprite_toml``: no header is version 0; the loaders convert older versions up and refuse
   newer ones before this check). Inside the sections the engine reads (``[sprite]``, each
   ``[[animation]]`` and its frames, each color, each hitbox, each ``[[transition]]``) an unknown
   key is refused, so a misspelling fails at load. A top-level table the engine does not read is
   kept: games keep data of their own beside the sprite (Drawing Fire's ``swatches``).
4. Only types and ranges are checked here, and version 2's rules (rule 5). The pixel rows and
   their glyphs keep their own rules (``pixel_utils.normalize_pixel_rows`` repairs rows,
   ``palette_key_problems`` reports keys), and a ``frame_anchor``'s name is checked by the loader
   that knows the anchors.
5. Version 2 (plans/2026-11-25-sprite-cleanup.md, Task 5b): ``[colors."█"]`` is declared, as
   exactly (255, 0, 255, 0), the transparency key; ``color_budget`` and ``color_palette`` hold one
   of their named values (``sprite_toml.COLOR_BUDGETS``, ``COLOR_PALETTES``), and version 1's
   ``profile`` and ``color_space`` are refused (the loader's migration renames them in an older
   file before this check). Opaque magenta under another glyph is an ordinary color, and a color
   of its own at alpha 0 is allowed (per-pixel alpha). The sprite loaders repair a missing or
   wrong key, and report it, before this check (``sprite_toml.transparency_key_repairs``); the
   repository's checks validate a shipped file as written, so one needing that repair fails.
6. The backslash is never a glyph (the owner, 2026-11-28): in pixel text ``\n`` is always a row
   break, which the loaders repair an escaped one into (``sprite_toml.escaped_newline_repairs``),
   so a palette declaring ``[colors."\\"]`` is refused.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

if TYPE_CHECKING:
    from pydantic_core import ErrorDetails

from glitchygames.sprites.sprite_toml import (
    COLOR_BUDGETS,
    COLOR_PALETTES,
    CURRENT_SPRITE_FORMAT_VERSION,
    ROW_BREAK_ESCAPE,
    TRANSPARENCY_KEY_ENTRY,
    TRANSPARENCY_KEY_GLYPH,
)

# Whole numbers from 0 to 255: a color channel or an alpha
ColorValue = Annotated[int, Field(ge=0, le=255)]
# A positive number of seconds
Seconds = Annotated[float, Field(gt=0)]
WholeNumberFromZero = Annotated[int, Field(ge=0)]


class _Section(BaseModel):
    """A section the engine reads: strict values, no unknown keys (rules 1 and 3)."""

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)


class Header(_Section):
    """The ``[glitchygames]`` header: ``kind = "sprite"`` and the format ``version``.

    ``sprite_toml.upgrade_sprite_document`` (through ``glitchygames.file_header``) reads the
    header first and gives each problem its message; this model is the same rule for a document
    checked on its own. A file with no header is version 0 and needs none.
    """

    kind: Literal['sprite']
    version: Annotated[int, Field(ge=1, le=CURRENT_SPRITE_FORMAT_VERSION)]


class Hitbox(_Section):
    """A ``hitbox`` table, on the sprite or a frame."""

    offset_x: int = 0
    offset_y: int = 0
    width: WholeNumberFromZero = 0
    height: WholeNumberFromZero = 0


class Color(_Section):
    """One glyph's color in ``[colors]``; a missing channel is 0, as the loader reads it."""

    red: ColorValue = 0
    green: ColorValue = 0
    blue: ColorValue = 0
    alpha: ColorValue | None = None


class Frame(_Section):
    """One ``[[animation.frame]]``."""

    namespace: str | None = None
    frame_index: WholeNumberFromZero | None = None
    frame_interval: Seconds | None = None
    pixels: str | None = None
    hitbox: Hitbox | None = None


class Animation(_Section):
    """One ``[[animation]]``."""

    namespace: str | None = None
    frame_interval: Seconds | None = None
    loop: bool | None = None
    frame: list[Frame] = Field(default_factory=list)


class Transition(_Section):
    """One ``[[transition]]``: from one animation to another, on a condition."""

    from_animation: str | None = Field(default=None, alias='from')
    to: str | None = None
    when: str | None = None


class Sprite(_Section):
    """The ``[sprite]`` table."""

    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    frame_anchor: str | None = None
    # How many colors one sprite may use, and the palette it picks them from (3b); a missing one
    # means "Modern" and "32-bit RGBA"
    color_budget: str | None = None
    color_palette: str | None = None
    pixels: str | None = None
    hitbox: Hitbox | None = None

    @model_validator(mode='after')
    def _color_keys_are_named_values(self) -> Self:
        """Refuse a color key whose value is not one of its names.

        Returns:
            The checked section.

        Raises:
            ValueError: Naming the key, the value and every name it may hold.

        """
        for key, value, names in (
            ('color_budget', self.color_budget, COLOR_BUDGETS),
            ('color_palette', self.color_palette, COLOR_PALETTES),
        ):
            if value is not None and value not in names:
                msg = f'{key} {value!r} is not one of {", ".join(names)}'
                raise ValueError(msg)
        return self


class SpriteFile(BaseModel):
    """A whole sprite file. Top-level tables the engine does not read are kept (rule 3)."""

    model_config = ConfigDict(frozen=True, extra='allow', strict=True)

    glitchygames: Header | None = None
    sprite: Sprite | None = None
    animation: list[Animation] = Field(default_factory=list)
    transition: list[Transition] = Field(default_factory=list)
    colors: dict[str, Color] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _transparency_key_is_declared(self) -> Self:
        """Refuse a palette without the key, or with the block glyph as anything but the key.

        Returns:
            The checked file.

        Raises:
            ValueError: Naming what the palette has and what the key must be.

        """
        key = self.colors.get(TRANSPARENCY_KEY_GLYPH)
        written = 'red = 255, green = 0, blue = 255, alpha = 0'
        if key is None:
            msg = (
                f'colors: no [colors."{TRANSPARENCY_KEY_GLYPH}"]; a palette declares the '
                f'transparency key: {written}'
            )
            raise ValueError(msg)
        if key.model_dump() != dict(TRANSPARENCY_KEY_ENTRY):
            color = (key.red, key.green, key.blue, key.alpha)
            msg = (
                f'colors.{TRANSPARENCY_KEY_GLYPH} is {color}; the transparency key is exactly '
                f'{written}'
            )
            raise ValueError(msg)
        return self

    @model_validator(mode='after')
    def _no_backslash_glyph(self) -> Self:
        """Refuse a palette that gives a color to the backslash (rule 6).

        Returns:
            The checked file.

        Raises:
            ValueError: Naming the backslash and why it cannot be a glyph.

        """
        if ROW_BREAK_ESCAPE in self.colors:
            msg = (
                'colors: the backslash is never a glyph: in pixel text \\n is always a row '
                'break; give that color another glyph'
            )
            raise ValueError(msg)
        return self


# Version 1's color keys, each with the version 2 key it became (rule 5)
RENAMED_COLOR_KEYS = {'profile': 'color_budget', 'color_space': 'color_palette'}


def _problem(*, detail: ErrorDetails) -> str:
    """Return one problem's message: version 1's color keys name the key each became.

    Returns:
        The message.

    """
    location = detail['loc']
    key = location[-1] if location else None
    if (
        detail['type'] == 'extra_forbidden'
        and location[:1] == ('sprite',)
        and key in (RENAMED_COLOR_KEYS)
    ):
        return f"version 1's name; version 2 writes {RENAMED_COLOR_KEYS[str(key)]}"
    return detail['msg']


class SpriteFileError(ValueError):
    """A sprite file holds a value of the wrong type or range, or an unknown key."""


def validate_sprite_file(*, data: dict[str, Any], source_name: str) -> SpriteFile:
    """Check a parsed sprite file's values (rules 1 to 4).

    Args:
        data: The file as ``tomllib`` read it.
        source_name: The file, for the error (its path or name).

    Returns:
        The checked file.

    Raises:
        SpriteFileError: Naming the file and each field that is wrong, and why.
    """
    try:
        return SpriteFile.model_validate(data)
    except ValidationError as error:
        problems = '; '.join(
            f'{".".join(str(part) for part in detail["loc"])}: {_problem(detail=detail)}'
            for detail in error.errors()
        )
        message = f'{source_name}: {problems}'
        raise SpriteFileError(message) from error
