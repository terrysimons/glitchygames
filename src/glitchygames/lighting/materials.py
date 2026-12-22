"""Materials: how shiny each pixel is, and which colors glow.

`material_maps` turns a sprite's color regions and its `MaterialParameters` into per-pixel maps:
specular strength and shininess (the Blinn-Phong highlight's weight and exponent) and an emissive
mask, the pixels lighting never darkens.

Glow belongs to the art, not the file (the owner: no sprite format change), so a game declares it
in code, per sprite file and class, with `set_emissive`. Every sprite of that class loaded from
that source then glows alike, and `material_parameters_for` gives its parameters with the game's
layer on top of the engine defaults. A declaration matches a sprite loaded from the declared
source whose class is the declared class or a subclass of it (the owner,
2026-11-24: glow reaches subclasses). When several declarations match (a class's and its
parent's), the one for the class nearest the sprite's own in its method resolution order wins,
so a declaration for a subclass beats its parent's for that subclass and leaves the parent's
sprites as they were.

How a source is matched, with plain string comparisons (no filesystem call per match):

- The loader records that it read a file: a sprite loaded from a file has `source_path`, the
  file's resolved absolute path in forward slashes, taken once at the load. One file can be
  spelled `sprites/owl.toml`, `./sprites/owl.toml`, `sprites/owl` (a file without an extension,
  which the loader reads as TOML) or an absolute path; all give one `source_path`.
- `set_emissive` resolves its source name once, when called, into the declaration's
  `source_path`, whether or not the file exists yet (`Path.resolve(strict=False)`), so a relative
  declaration made before the file is written still matches. A relative name resolves against
  the working directory at that call: a `chdir` between `set_emissive` and loading the sprite (or
  between loading it and calling `set_emissive`) changes what a relative declaration names.
- A sprite with a `source_path` matches a declaration's `source_path`. A sprite whose text did not
  come from a file (`load_text`: the AI console's `'#3'`, the spawn path's
  `"spawned sprite 'owl'"`, a game's own name, or `'<data>'` for a sprite never loaded) has no
  `source_path` and matches a declaration's `source_name` exactly, as written.
- Declared twice for one class under two spellings of one file, the declaration set last wins.

A sprite that is not an `AnimatedSprite` (a `BitmappySprite`) keeps no source and never glows.

The matching is shared: `declaration_for_sprite` picks a sprite's declaration from any
declarations made per class and source (`DeclaredForSource`), and `declared_source_path` resolves
a declared name, so the per-sprite ambient (`glitchygames.lighting.ambient`) matches exactly as
glow does.

The declarations are per running game: an engine context slot (glitchygames.engine_context), so
one game's glow never reaches another game running in the same process (the Arcade). The slot
holds a tuple of frozen declarations that `set_emissive` replaces whole, never changes in place.
"""

from __future__ import annotations

import functools
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Protocol, Self

import numpy as np
import pydantic
import pygame

from glitchygames.engine_context import ContextSlot, SlotRestore, current_context
from glitchygames.lighting.maps import NumpyArray, StageMap, fingerprint_arrays, frozen_copy
from glitchygames.lighting.parameters import LayeredParameters, ParameterLayer
from glitchygames.sprites.animated import AnimatedSprite

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from glitchygames.lighting.regions import RegionMap
    from glitchygames.sprites.root_sprite import RootSprite

_BYTE_MAXIMUM = 255.0

type ColorChannel = Annotated[int, pydantic.Field(ge=0, le=255)]
type SrgbColor = tuple[ColorChannel, ColorChannel, ColorChannel]


class MaterialParameters(pydantic.BaseModel):
    """A sprite's material: its specular highlight and the sRGB colors that glow.

    `emissive_colors` are sRGB colors exactly as the sprite file writes them (0-255 per channel).
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    specular_strength: float = pydantic.Field(default=0.0, ge=0.0, allow_inf_nan=False)
    shininess: float = pydantic.Field(default=24.0, gt=0.0, allow_inf_nan=False)
    emissive_colors: tuple[SrgbColor, ...] = ()


class MaterialMaps(StageMap):
    """Per pixel (H, W): specular strength and shininess (float64), and the emissive mask (bool)."""

    specular_strength: np.ndarray
    shininess: np.ndarray
    emissive: np.ndarray

    @pydantic.field_validator('specular_strength', mode='after')
    @classmethod
    def _check_specular_strength(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.float64, dimensions=2, name='specular_strength')

    @pydantic.field_validator('shininess', mode='after')
    @classmethod
    def _check_shininess(cls, value: NumpyArray) -> np.ndarray:
        """Require float64 (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.float64, dimensions=2, name='shininess')

    @pydantic.field_validator('emissive', mode='after')
    @classmethod
    def _check_emissive(cls, value: NumpyArray) -> np.ndarray:
        """Require bool (H, W); keep a read-only copy.

        Returns:
            np.ndarray: The copy.

        """
        return frozen_copy(array=value, dtype=np.bool_, dimensions=2, name='emissive')

    @pydantic.model_validator(mode='after')
    def _check_shapes_agree(self) -> Self:
        """Require all three maps to share one height and width.

        Returns:
            Self: These maps.

        Raises:
            ValueError: If the shapes differ.

        """
        if not self.specular_strength.shape == self.shininess.shape == self.emissive.shape:
            message = 'specular_strength, shininess and emissive must share one height and width'
            raise ValueError(message)
        return self

    @pydantic.computed_field
    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of the three maps, usable as a cache key.

        Returns:
            str: The SHA-256 hex digest.

        """
        return fingerprint_arrays(self.specular_strength, self.shininess, self.emissive)

    def as_surface(self) -> pygame.Surface:
        """Render the maps: emissive pixels white, the rest specular strength in grays, opaque.

        Specular strength is clipped to 0-1 for the picture (0 black, 1 white).

        Returns:
            pygame.Surface: A per-pixel-alpha surface of the same size.

        """
        rows, columns = self.emissive.shape
        gray = np.rint(np.clip(self.specular_strength, 0.0, 1.0) * _BYTE_MAXIMUM)
        gray = np.where(self.emissive, _BYTE_MAXIMUM, gray).astype(np.uint8)
        surface = pygame.Surface((columns, rows), pygame.SRCALPHA, 32)
        pygame.surfarray.pixels3d(surface)[:] = np.repeat(gray.T[:, :, None], 3, axis=2)
        pygame.surfarray.pixels_alpha(surface)[:] = 255
        return surface


def material_maps(*, regions: RegionMap, parameters: MaterialParameters) -> MaterialMaps:
    """Make the per-pixel material maps from a sprite's color regions.

    Inside the sprite every pixel takes the parameters' specular strength; outside it, zero.
    Shininess is the parameters' everywhere. A pixel is emissive when it is inside the sprite and
    its region's color (rounded sRGB, `RegionMap.colors`) is one of `emissive_colors`.

    Args:
        regions (RegionMap): The sprite's color regions.
        parameters (MaterialParameters): The resolved material parameters.

    Returns:
        MaterialMaps: Specular strength, shininess and the emissive mask.

    """
    inside = regions.labels >= 0
    glowing_colors = set(parameters.emissive_colors)
    region_glows = np.array([color in glowing_colors for color in regions.colors], dtype=np.bool_)
    emissive = np.zeros(regions.labels.shape, dtype=np.bool_)
    emissive[inside] = region_glows[regions.labels[inside]]
    return MaterialMaps(
        specular_strength=np.where(inside, parameters.specular_strength, 0.0),
        shininess=np.full(regions.labels.shape, parameters.shininess, dtype=np.float64),
        emissive=emissive,
    )


class GlowDeclaration(pydantic.BaseModel):
    """The colors that glow on every sprite of one class loaded from one source, and who said so.

    `source_name` is the name as declared, which a sprite not loaded from a file matches exactly;
    `source_path` is that name resolved as a path when declared, which a sprite loaded from a file
    matches by its own `source_path`.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    sprite_class: type[AnimatedSprite]
    source_name: str
    source_path: str
    colors: tuple[SrgbColor, ...]
    layer: ParameterLayer


class _GlowDeclarations(pydantic.BaseModel):
    """Holds an engine context's glow declarations; `declarations` is replaced whole on a set."""

    model_config = pydantic.ConfigDict(extra='forbid')

    declarations: tuple[GlowDeclaration, ...] = ()


def _capture_glow_declarations(glow: _GlowDeclarations) -> SlotRestore:
    """Capture the context's glow declarations (an immutable tuple).

    Rule 7 of glitchygames/engine_context.py.

    Args:
        glow: The context's value.

    Returns:
        Puts it back in place.

    """
    declarations = glow.declarations

    def restore() -> None:
        # Only when the build changed it: assigning a pydantic field marks it set
        if glow.declarations is not declarations:
            glow.declarations = declarations

    return restore


# Each engine context's glow declarations (glitchygames.engine_context)
GLOW_DECLARATIONS_SLOT: ContextSlot[_GlowDeclarations] = ContextSlot(
    name='glitchygames.lighting.materials.glow_declarations',
    factory=_GlowDeclarations,
    capture=_capture_glow_declarations,
)


class DeclaredForSource(Protocol):
    """A declaration made for the sprites of one class loaded from one source (glow, ambient)."""

    @property
    def sprite_class(self) -> type[AnimatedSprite]:
        """The class declared for; its subclasses match too."""
        ...

    @property
    def source_name(self) -> str:
        """The source as declared, which a sprite not loaded from a file matches exactly."""
        ...

    @property
    def source_path(self) -> str:
        """The declared name resolved as a path, which a file's `source_path` matches."""
        ...


def declared_source_path(*, source_name: str) -> str:
    """Resolve a declared source name as a path, now, whether or not the file exists yet.

    Args:
        source_name (str): The name as declared (a relative one resolves against the working
            directory now).

    Returns:
        str: The resolved absolute path in forward slashes.

    """
    return Path(source_name).resolve(strict=False).as_posix()


def declaration_for_sprite[DeclarationT: DeclaredForSource](
    *, sprite: RootSprite, declarations: Sequence[DeclarationT]
) -> DeclarationT | None:
    """Return the declaration that applies to a sprite, by its source and its class.

    A declaration matches a sprite loaded from its source (the sprite's `source_path`, else its
    exact `source_name`) whose class is the declared class or a subclass. Among those, the one for
    the class nearest the sprite's own in its method resolution order wins; for one class, the
    declaration last in `declarations` wins (two spellings of one file). See the module docstring.

    Args:
        sprite (RootSprite): The sprite. Only an `AnimatedSprite` keeps a source; any other
            sprite matches nothing.
        declarations (Sequence[DeclarationT]): The declarations, in the order they were set.

    Returns:
        DeclarationT | None: The declaration, or None when none applies.

    """
    if not isinstance(sprite, AnimatedSprite):
        return None
    source_path = sprite.source_path
    declared_for_source = {
        declaration.sprite_class: declaration
        for declaration in declarations
        if (
            declaration.source_path == source_path
            if source_path is not None
            else declaration.source_name == sprite.source_name
        )
    }
    for sprite_class in type(sprite).__mro__:
        declaration = declared_for_source.get(sprite_class)
        if declaration is not None:
            return declaration
    return None


def set_emissive(
    *,
    sprite_class: type[AnimatedSprite],
    source_name: str,
    colors: Iterable[tuple[int, int, int]],
    layer: ParameterLayer = ParameterLayer.GAME,
) -> None:
    """Declare the colors that glow on every sprite of a class loaded from a source.

    In this engine context only. A later call for the same class and source replaces the earlier
    one; colors given twice are kept once, in first-given order.

    Args:
        sprite_class (type[AnimatedSprite]): The sprite class; its subclasses glow alike unless
            a declaration of their own says otherwise.
        source_name (str): The source the sprites are loaded from: a sprite file's name in any
            spelling of its path (a relative one resolved against the working directory now),
            or exactly the name a text load was given.
        colors (Iterable[tuple[int, int, int]]): sRGB colors as the sprite file writes them.
        layer (ParameterLayer): The layer the glow is recorded on (the game's, by default).

    A color outside 0-255, or a class that is not an AnimatedSprite, raises a pydantic
    ValidationError and records nothing.

    """
    declaration = GlowDeclaration(
        sprite_class=sprite_class,
        source_name=source_name,
        source_path=declared_source_path(source_name=source_name),
        colors=tuple(dict.fromkeys(colors)),
        layer=layer,
    )
    holder = current_context().value(slot=GLOW_DECLARATIONS_SLOT)
    kept = tuple(
        existing
        for existing in holder.declarations
        if (existing.sprite_class, existing.source_name)
        != (declaration.sprite_class, declaration.source_name)
    )
    holder.declarations = (*kept, declaration)


def glow_declarations() -> tuple[GlowDeclaration, ...]:
    """Return this engine context's glow declarations, in the order last set.

    Returns:
        tuple[GlowDeclaration, ...]: The declarations (immutable).

    """
    return current_context().value(slot=GLOW_DECLARATIONS_SLOT).declarations


def material_parameters_for(*, sprite: RootSprite) -> LayeredParameters[MaterialParameters]:
    """Return a sprite's material parameters: engine defaults, plus its declared glow.

    Args:
        sprite (RootSprite): The sprite. Only an `AnimatedSprite` keeps the source glow is
            declared for; any other sprite gets the defaults.

    Returns:
        LayeredParameters[MaterialParameters]: The defaults, with `emissive_colors` set on the
            declaration's layer when this context declared glow for the sprite's source (its
            file's `source_path`, else its exact `source_name`) and its class or a base of it;
            the declaration for the class nearest in the sprite's method resolution order wins.

    """
    parameters = LayeredParameters(defaults=MaterialParameters())
    declaration = declaration_for_sprite(sprite=sprite, declarations=glow_declarations())
    if declaration is None:
        return parameters
    return parameters.with_layer(
        layer=declaration.layer, values={'emissive_colors': declaration.colors}
    )
