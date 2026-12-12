"""Tests for a sprite's own ambient light (glitchygames.lighting.ambient).

The contract (the module docstring): a sprite may declare, per class and source as glow is
declared, an ambient light in place of the scene's. White at 1.0 shows its art exactly as stored
where no light reaches, brighter where one does. It is quantized and keyed like any ambient, so
two sprites differing only by ambient never share a lit frame. Presentation only.
"""

from __future__ import annotations

from typing import cast

import numpy as np
import pydantic
import pygame
import pytest

from glitchygames.lighting.ambient import ambient_declarations, ambient_for, set_ambient
from glitchygames.lighting.lights import AmbientLight, LightSet, PointLight, lights_for_sprite
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE
from glitchygames.lighting.scene import SpriteLighting, default_lighting_settings
from glitchygames.scenes import Scene
from glitchygames.sprites.animated import AnimatedSprite

# A flat field of one color, wide enough for a light at one end to fade before the other
FIELD_WIDTH = 64
FIELD_HEIGHT = 8
FIELD_COLOR = (60, 120, 80)
FIELD_TEXT = '\n'.join([
    '[sprite]',
    'name = "field"',
    'pixels = """',
    *(['g' * FIELD_WIDTH] * FIELD_HEIGHT),
    '"""',
    '',
    '[colors."g"]',
    f'red = {FIELD_COLOR[0]}',
    f'green = {FIELD_COLOR[1]}',
    f'blue = {FIELD_COLOR[2]}',
    '',
])
FIELD_SOURCE = 'field.toml'
# The night: the scene's ambient, low; the sprite's own, the art as stored
NIGHT = AmbientLight(intensity=0.0625)
AS_STORED = AmbientLight(intensity=1.0)
# A point light over the field's left end, low enough to fade well before its right end
LEFT_LIGHT = PointLight(world_x=10.0, world_y=14.0, height=4.0, intensity=1.0)
FIELD_POSITION = (10, 10)
# Far from the light, the added light stays within this of the stored color (a channel's step)
FAR_TOLERANCE = 2
# Near it, at least this much brighter
NEAR_GAIN = 40


class AsStoredField(AnimatedSprite):
    """A field class a game declares the stored-look ambient for."""


class PlainField(AnimatedSprite):
    """A field class with no ambient of its own: lit over the scene's."""


def field(*, sprite_class: type[AnimatedSprite], scene: Scene) -> AnimatedSprite:
    """Load the field in the scene at its position.

    Returns:
        The sprite.

    """
    sprite = sprite_class()
    sprite.load_text(text=FIELD_TEXT, source_name=FIELD_SOURCE)
    sprite.rect.topleft = FIELD_POSITION
    scene.all_sprites.add(sprite)
    return sprite


def lit_scene(*, lights: LightSet) -> Scene:
    """Return a scene lit by these lights.

    Returns:
        The scene.

    """
    scene = Scene()
    scene.lighting.lights = lights
    return scene


def light(scene: Scene) -> None:
    """Run the render phase up to the repaint: update, then the lighting step."""
    scene.update()
    scene.light_sprites()


def rgb(surface: pygame.Surface) -> np.ndarray:
    """Return a surface's red, green and blue as signed integers, (width, height, 3).

    Returns:
        The array.

    """
    return pygame.surfarray.array3d(surface).astype(np.int64)


def test_a_sprite_at_ambient_one_with_no_light_draws_as_stored():
    """White ambient 1.0 and no light reaching it: byte for byte its stored frame."""
    set_ambient(sprite_class=AsStoredField, source_name=FIELD_SOURCE, ambient=AS_STORED)
    scene = lit_scene(lights=LightSet(ambient=NIGHT))
    sprite = field(sprite_class=AsStoredField, scene=scene)

    light(scene)

    assert sprite.lighting is not None
    assert sprite.image is not sprite.unlit_frame_surface()
    stored = sprite.unlit_frame_surface()
    assert pygame.image.tobytes(sprite.image, 'RGBA') == pygame.image.tobytes(stored, 'RGBA')


def test_a_sprite_at_ambient_one_is_brighter_near_a_light_and_unchanged_far():
    """The light only adds: near it the field is brighter, far from it it is as stored."""
    set_ambient(sprite_class=AsStoredField, source_name=FIELD_SOURCE, ambient=AS_STORED)
    scene = lit_scene(lights=LightSet(points=(LEFT_LIGHT,), ambient=NIGHT))
    sprite = field(sprite_class=AsStoredField, scene=scene)

    light(scene)

    gain = rgb(sprite.image) - rgb(sprite.unlit_frame_surface())
    assert (gain >= 0).all()
    assert gain[:4].max() >= NEAR_GAIN
    assert gain[-8:].max() <= FAR_TOLERANCE


def test_a_sprite_without_its_own_ambient_is_lit_over_the_scenes():
    """Under the night ambient, a plain field far from the light is far darker than stored."""
    set_ambient(sprite_class=AsStoredField, source_name=FIELD_SOURCE, ambient=AS_STORED)
    scene = lit_scene(lights=LightSet(points=(LEFT_LIGHT,), ambient=NIGHT))
    plain = field(sprite_class=PlainField, scene=scene)

    light(scene)

    assert plain.lighting is not None
    assert plain.lighting.ambient is None
    darkening = rgb(plain.unlit_frame_surface()) - rgb(plain.image)
    assert darkening[-8:].min() > NEAR_GAIN


def test_the_cache_keys_differ_by_ambient():
    """The sprite's ambient is in its light key, quantized like the scene's, and in the cache."""
    lights = LightSet(points=(LEFT_LIGHT,), ambient=NIGHT)

    def key(ambient: AmbientLight | None) -> tuple[object, ...]:
        return (
            SpriteLighting(
                light_set=lights,
                sprite_world_x=0.0,
                sprite_world_y=0.0,
                scale=1,
                settings=default_lighting_settings(),
                ambient=ambient,
            )
            .lights_for(sprite_size=(FIELD_WIDTH, FIELD_HEIGHT), flipped=False)
            .key()
        )

    assert key(None) != key(AS_STORED)
    assert key(None) == key(NIGHT)
    assert (
        key(None)
        == lights_for_sprite(
            light_set=lights,
            sprite_world_x=0.0,
            sprite_world_y=0.0,
            scale=1,
            sprite_size=(FIELD_WIDTH, FIELD_HEIGHT),
        ).key()
    )
    # Within one intensity band (1/32), the same key
    assert key(AS_STORED) == key(AmbientLight(intensity=1.0 + 1 / 128))
    settings = default_lighting_settings()
    bindings = [
        SpriteLighting(
            light_set=lights,
            sprite_world_x=0.0,
            sprite_world_y=0.0,
            scale=1,
            settings=settings,
            ambient=ambient,
        )
        for ambient in (None, AS_STORED)
    ]
    size = (FIELD_WIDTH, FIELD_HEIGHT)
    assert bindings[0].change_key(sprite_size=size) != bindings[1].change_key(sprite_size=size)


def test_two_sprites_differing_only_by_ambient_never_share_a_lit_frame():
    """The same frame under the same lights, one with its own ambient: two cache entries."""
    set_ambient(sprite_class=AsStoredField, source_name=FIELD_SOURCE, ambient=AS_STORED)
    scene = lit_scene(lights=LightSet(points=(LEFT_LIGHT,), ambient=NIGHT))
    as_stored = field(sprite_class=AsStoredField, scene=scene)
    plain = field(sprite_class=PlainField, scene=scene)

    light(scene)

    assert len(LIT_FRAME_CACHE) == 2
    assert pygame.image.tobytes(as_stored.image, 'RGB') != pygame.image.tobytes(plain.image, 'RGB')


def test_a_new_declaration_rebinds_the_sprite():
    """Declaring an ambient after a sprite was lit relights it with the new ambient."""
    scene = lit_scene(lights=LightSet(ambient=NIGHT))
    sprite = field(sprite_class=AsStoredField, scene=scene)
    light(scene)
    assert sprite.lighting is not None
    assert sprite.lighting.ambient is None

    set_ambient(sprite_class=AsStoredField, source_name=FIELD_SOURCE, ambient=AS_STORED)
    light(scene)

    assert sprite.lighting.ambient == AS_STORED
    stored = sprite.unlit_frame_surface()
    assert pygame.image.tobytes(sprite.image, 'RGBA') == pygame.image.tobytes(stored, 'RGBA')


def test_an_ambient_is_matched_by_class_and_source_like_glow(tmp_path, monkeypatch):
    """An ambient is matched as glow is: by class and source, the nearest class winning.

    A subclass takes its parent's ambient and its own beats it; other sources and plain sprites
    take none; a file is matched by its path in any spelling; the last declaration wins.
    """

    class Child(AsStoredField):
        """A subclass of the declared class."""

    monkeypatch.chdir(tmp_path)
    path = tmp_path / FIELD_SOURCE
    path.write_text(FIELD_TEXT, encoding='utf-8')
    dim = AmbientLight(intensity=0.5)
    set_ambient(sprite_class=AsStoredField, source_name=f'./{FIELD_SOURCE}', ambient=dim)
    set_ambient(sprite_class=AsStoredField, source_name=f'./{FIELD_SOURCE}', ambient=AS_STORED)
    from_file = Child()
    from_file.load(str(path))
    other_source = AsStoredField()
    other_source.load_text(text=FIELD_TEXT, source_name='other.toml')

    assert ambient_for(sprite=from_file) == AS_STORED
    assert ambient_for(sprite=other_source) is None
    assert ambient_for(sprite=pygame.sprite.Sprite()) is None
    set_ambient(sprite_class=Child, source_name=str(path), ambient=dim)
    assert ambient_for(sprite=from_file) == dim
    assert len(ambient_declarations()) == 2


def test_a_class_that_is_not_animated_is_refused():
    """Only an AnimatedSprite class can declare an ambient; nothing is recorded otherwise."""
    with pytest.raises(pydantic.ValidationError, match='sprite_class'):
        set_ambient(
            sprite_class=cast('type[AnimatedSprite]', pygame.sprite.Sprite),
            source_name=FIELD_SOURCE,
            ambient=AS_STORED,
        )
    assert ambient_declarations() == ()
