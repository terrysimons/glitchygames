"""A sprite's own ambient light: the floor its art is lit over, in place of the scene's.

Presentation only: a graphics-fidelity knob. A sprite's ambient changes how it is drawn and what
lighting it costs, never anything the game can read or act on. No light value a game reads
(now, or a later gameplay light level per cell, computed from the light sources alone) ever comes
from it.

The scene's ambient (`LightSet.ambient`) is the floor under every lit sprite: art stored flat
and unshaded, lit at the night's ambient, comes out dark. Some art is stored already as it should
look at the scene's ambient: a painted backdrop, its night darkness drawn in. Lit at the scene's
ambient, it would come out far darker than the same art drawn unlit beside it. Such a sprite
declares its own ambient, which replaces the scene's for it alone: the light only adds. An
ambient of white at intensity 1.0 shows the art exactly as stored where no light reaches, and
brighter where one does.

A game declares it in code, as glow is (`glitchygames.lighting.materials.set_emissive`): per
sprite class and source with `set_ambient`, matched by the same rules
(`materials.declaration_for_sprite`: the source's path or exact name, the class or a subclass,
the nearest class in the method resolution order winning). No sprite format change.

Where it enters: the scene's lighting step gives each lit sprite's binding its declared ambient
(`SpriteLighting.ambient`), and `lights.lights_for_sprite` puts it in the sprite's lights in place
of the light set's. From there it is an ambient light like any other: quantized on the same
color and intensity bands (`SpriteSpaceLights.key()`), so it is part of the lit-frame cache key
(two sprites differing only by ambient never share a lit frame), and the light model adds it
where it adds the scene's (`model.light_contributions`). Emissive pixels ignore it, as they ignore
every light.

The declarations are per running game: an engine context slot (glitchygames.engine_context), a
tuple of frozen declarations `set_ambient` replaces whole.
"""

from __future__ import annotations

import pydantic

from glitchygames.engine_context import ContextSlot, SlotRestore, current_context
from glitchygames.lighting.lights import (
    AmbientLight,
)
from glitchygames.lighting.materials import declaration_for_sprite, declared_source_path
from glitchygames.sprites.animated import AnimatedSprite


class AmbientDeclaration(pydantic.BaseModel):
    """The ambient light every sprite of one class loaded from one source is lit over.

    `source_name` is the name as declared, which a sprite not loaded from a file matches exactly;
    `source_path` is that name resolved as a path when declared, which a sprite loaded from a file
    matches by its own `source_path`.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra='forbid')

    sprite_class: type[AnimatedSprite]
    source_name: str
    source_path: str
    ambient: AmbientLight


class _AmbientDeclarations(pydantic.BaseModel):
    """Holds an engine context's ambient declarations; replaced whole on a set."""

    model_config = pydantic.ConfigDict(extra='forbid')

    declarations: tuple[AmbientDeclaration, ...] = ()


def _capture_ambient_declarations(ambient: _AmbientDeclarations) -> SlotRestore:
    """Capture the context's ambient declarations (an immutable tuple).

    Rule 7 of glitchygames/engine_context.py.

    Args:
        ambient: The context's value.

    Returns:
        Puts it back in place.

    """
    declarations = ambient.declarations

    def restore() -> None:
        # Only when the build changed it: assigning a pydantic field marks it set
        if ambient.declarations is not declarations:
            ambient.declarations = declarations

    return restore


# Each engine context's ambient declarations (glitchygames.engine_context)
AMBIENT_DECLARATIONS_SLOT: ContextSlot[_AmbientDeclarations] = ContextSlot(
    name='glitchygames.lighting.ambient.ambient_declarations',
    factory=_AmbientDeclarations,
    capture=_capture_ambient_declarations,
)


def set_ambient(
    *, sprite_class: type[AnimatedSprite], source_name: str, ambient: AmbientLight
) -> None:
    """Declare the ambient light every sprite of a class loaded from a source is lit over.

    In this engine context only. It replaces the scene's ambient for those sprites; a later call
    for the same class and source replaces the earlier one. Presentation only (see the module
    docstring).

    Args:
        sprite_class (type[AnimatedSprite]): The sprite class; its subclasses take it too unless
            a declaration of their own says otherwise.
        source_name (str): The source the sprites are loaded from: a sprite file's name in any
            spelling of its path (a relative one resolved against the working directory now),
            or exactly the name a text load was given.
        ambient (AmbientLight): The ambient light (white at 1.0: the art as stored, plus lights).

    A class that is not an AnimatedSprite raises a pydantic ValidationError and records nothing.

    """
    declaration = AmbientDeclaration(
        sprite_class=sprite_class,
        source_name=source_name,
        source_path=declared_source_path(source_name=source_name),
        ambient=ambient,
    )
    holder = current_context().value(slot=AMBIENT_DECLARATIONS_SLOT)
    kept = tuple(
        existing
        for existing in holder.declarations
        if (existing.sprite_class, existing.source_name)
        != (declaration.sprite_class, declaration.source_name)
    )
    holder.declarations = (*kept, declaration)


def ambient_declarations() -> tuple[AmbientDeclaration, ...]:
    """Return this engine context's ambient declarations, in the order last set.

    Returns:
        tuple[AmbientDeclaration, ...]: The declarations (immutable).

    """
    return current_context().value(slot=AMBIENT_DECLARATIONS_SLOT).declarations


def ambient_for(*, sprite: object) -> AmbientLight | None:
    """Return the ambient light a sprite declared for itself, if any.

    Args:
        sprite (object): The sprite.

    Returns:
        AmbientLight | None: Its declared ambient, or None: lit over the scene's.

    """
    if not isinstance(sprite, AnimatedSprite):
        return None
    declaration = declaration_for_sprite(sprite=sprite, declarations=ambient_declarations())
    return None if declaration is None else declaration.ambient
