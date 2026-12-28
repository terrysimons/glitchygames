"""Tests for scene lighting: which sprites a scene lights, by policy, and how they draw lit."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

from glitchygames import sprite_calls as sprite_calls_module
from glitchygames.collision.bounds import opaque_bounds
from glitchygames.lighting import scene as scene_lighting_module
from glitchygames.lighting.color import linear_to_srgb
from glitchygames.lighting.lights import (
    DEFAULT_LIGHT_SET,
    AmbientLight,
    DirectionalLight,
    LightSet,
    PointLight,
    SpriteSpaceLights,
    SpriteSpacePointLight,
    lights_for_sprite,
)
from glitchygames.lighting.maps import AlbedoMap
from glitchygames.lighting.materials import MaterialMaps, set_emissive
from glitchygames.lighting.model import LightingInputs, LightingParameters, light_contributions
from glitchygames.lighting.normals import NormalParameters, flipped
from glitchygames.lighting.parameters import LayeredParameters, ParameterLayer
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE, CacheTraffic, light_frame_with_stages
from glitchygames.lighting.pools import LIGHT_POOL_CACHE, LightPoolSettings
from glitchygames.lighting.scene import (
    STEP_HISTORY_LENGTH,
    LightingStepReport,
    LitPolicy,
    SceneLighting,
    SpriteLighting,
    default_lighting_settings,
    mirrored_lights,
    sprite_world_top_left,
)
from glitchygames.lighting.shape import DistanceBevelParameters
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.frame import SpriteFrame
from glitchygames.sprites.tint import Tint, tinted
from glitchygames.testing.full_repaint import compare_each_frame_with_a_full_repaint
from glitchygames.world import CoordinateSpace, position_world_sprites

SHIPPED_SPRITES_ROOT = Path(__file__).parents[2] / 'src'
# A handful of shipped sprites of different makes (static, animated, translucent): every one is
# checked byte for byte, so a few keep the test quick while covering the kinds
SHIPPED_SPRITE_FILES = sorted(SHIPPED_SPRITES_ROOT.glob('**/resources/sprites/*.toml'))[::12]

# An asymmetric shape (a bump on its right), so a mirror of it is not itself
LAMP_TEXT = """\
[sprite]
name = "lamp"
pixels = \"\"\"
..rrrr....
.rrrrrr...
rrrbbrrrr.
rrbbbbrrrr
rrbbbbrrrr
rrrbbrrrr.
.rrrrrr...
..rrrr....
\"\"\"

[colors."."]
red = 255
green = 0
blue = 255

[colors."r"]
red = 200
green = 40
blue = 40

[colors."b"]
red = 40
green = 60
blue = 200
"""
LAMP_SIZE = (10, 8)
FROM_THE_LEFT = LightSet(directionals=(DirectionalLight(direction=(1.0, 0.0, -1.0)),))
FROM_THE_RIGHT = LightSet(directionals=(DirectionalLight(direction=(-1.0, 0.0, -1.0)),))


def lamp(*, scene: Scene | None = None, position: tuple[int, int] = (40, 40)) -> AnimatedSprite:
    """Load the lamp sprite, in the scene's group when given, at a screen position.

    Returns:
        AnimatedSprite: The sprite.

    """
    sprite = AnimatedSprite()
    sprite.load_text(text=LAMP_TEXT, source_name='lamp.toml')
    sprite.rect.topleft = position
    if scene is not None:
        scene.all_sprites.add(sprite)
    return sprite


def surface_bytes(surface: pygame.Surface) -> bytes:
    """Return a surface's pixels as RGBA bytes, with its size, colorkey and alpha.

    Returns:
        bytes: The bytes.

    """
    return repr((surface.get_size(), surface.get_colorkey(), surface.get_alpha())).encode() + (
        pygame.image.tobytes(surface, 'RGBA')
    )


def unlit_bytes() -> bytes:
    """Return a lamp's frame as drawn by a sprite in no scene.

    Returns:
        bytes: The bytes.

    """
    return surface_bytes(lamp().unlit_frame_surface())


def update_and_light(*, scene: Scene) -> None:
    """Run a frame's render phase up to the repaint, as SceneManager does: update, then light.

    Args:
        scene: The scene.

    """
    scene.update()
    scene.light_sprites()


def lit_scene(*, lights: LightSet = FROM_THE_LEFT) -> Scene:
    """Return a scene with lights.

    Returns:
        Scene: The scene.

    """
    scene = Scene()
    scene.lighting.lights = lights
    return scene


class PlainSprite(pygame.sprite.DirtySprite):
    """A sprite that is not animated, with what Scene.update() calls on every sprite."""

    def update_nested_sprites(self) -> None:
        """Hold no nested sprites."""


class GlowingLamp(AnimatedSprite):
    """A lamp class a game declares glow for."""


class WorldLamp(AnimatedSprite):
    """A lamp the engine positions from its world position."""

    COORDINATE_SPACE = CoordinateSpace.WORLD

    def __init__(self, *, world_x: float, world_y: float) -> None:
        """Load the lamp at a world position."""
        super().__init__()
        self.load_text(text=LAMP_TEXT, source_name='lamp.toml')
        self.world_x = world_x
        self.world_y = world_y


@pytest.mark.parametrize(
    'sprite_file',
    SHIPPED_SPRITE_FILES,
    ids=[str(path.relative_to(SHIPPED_SPRITES_ROOT)) for path in SHIPPED_SPRITE_FILES],
)
def test_a_scene_without_lights_draws_every_sprite_as_today(sprite_file):
    """No lights, excluded or outside opt-in: today's frame, byte for byte (a sample of sprites).

    Every twelfth shipped sprite file, a mix of static, animated and translucent ones; a sprite
    that is not animated is checked in test_a_sprite_that_is_not_animated_is_never_lit.
    """
    text = sprite_file.read_text(encoding='utf-8')
    alone = AnimatedSprite()
    alone.load_text(text=text, source_name=str(sprite_file))
    expected = surface_bytes(alone.unlit_frame_surface())

    dark_scene = Scene()
    in_dark = AnimatedSprite()
    in_dark.load_text(text=text, source_name=str(sprite_file))
    dark_scene.all_sprites.add(in_dark)
    lit = lit_scene(lights=DEFAULT_LIGHT_SET)
    excluded = AnimatedSprite()
    excluded.load_text(text=text, source_name=str(sprite_file))
    lit.all_sprites.add(excluded)
    lit.lighting.exclude(sprite=excluded)
    opt_in = lit_scene(lights=DEFAULT_LIGHT_SET)
    opt_in.lighting.policy = LitPolicy.OPT_IN
    not_included = AnimatedSprite()
    not_included.load_text(text=text, source_name=str(sprite_file))
    opt_in.all_sprites.add(not_included)
    for scene in (dark_scene, lit, opt_in):
        update_and_light(scene=scene)
        update_and_light(scene=scene)

    for sprite in (in_dark, excluded, not_included):
        assert sprite.lighting is None
        assert sprite.unlit_frame_surface() is sprite._get_current_surface()
        assert surface_bytes(sprite.unlit_frame_surface()) == expected
        assert surface_bytes(sprite.image) == expected


def test_a_sprite_that_is_not_animated_is_never_lit():
    """A plain DirtySprite in a lit scene keeps its own image, untouched."""
    scene = lit_scene()
    image = pygame.Surface((4, 4))
    image.fill((10, 20, 30))
    plain = PlainSprite()
    plain.image = image
    plain.rect = image.get_rect()
    scene.all_sprites.add(plain)

    update_and_light(scene=scene)

    assert not scene.lighting.is_lit(sprite=plain)
    assert plain.image is image
    assert image.get_at((0, 0))[:3] == (10, 20, 30)


def test_the_lighting_step_decides_once_per_class_whether_a_sprite_is_animated(mocker):
    """Each sprite class is asked about once, not each sprite each frame.

    The test gap (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md): tests checked
    which sprites were lit, never how often the step asked each sprite's type (an ABC check, per
    sprite per frame).
    """
    scene = lit_scene()
    for _ in range(5):
        image = pygame.Surface((4, 4))
        plain = PlainSprite()
        plain.image = image
        plain.rect = image.get_rect()
        scene.all_sprites.add(plain)
    decisions = mocker.patch.object(
        sprite_calls_module, 'issubclass', wraps=issubclass, create=True
    )

    for _ in range(3):
        update_and_light(scene=scene)

    # One decision for the class by the scene's update pass, one by the lighting step: neither
    # asks again per sprite or per frame
    assert decisions.call_count == 2
    assert not any(scene.lighting.is_lit(sprite=sprite) for sprite in scene.all_sprites)


def test_all_animated_lights_every_animated_sprite():
    """Every animated sprite in a scene with lights draws lit, its image the lit frame."""
    scene = lit_scene()
    sprites = [lamp(scene=scene, position=(10, 10)), lamp(scene=scene, position=(60, 10))]

    update_and_light(scene=scene)

    for sprite in sprites:
        assert scene.lighting.is_lit(sprite=sprite)
        assert sprite.lighting is not None
        assert sprite.image is sprite.lit_frame_surface()
        assert surface_bytes(sprite.image) != unlit_bytes()


def test_an_excluded_sprite_is_not_lit():
    """Excluding a lit sprite unbinds it and puts its unlit frame back."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    assert surface_bytes(sprite.image) != unlit_bytes()

    scene.lighting.exclude(sprite=sprite)
    update_and_light(scene=scene)

    assert not scene.lighting.is_lit(sprite=sprite)
    assert sprite.lighting is None
    assert surface_bytes(sprite.image) == unlit_bytes()


def test_opt_in_lights_only_included_sprites():
    """Under opt-in only the included sprite is lit; including one takes it out of excluded."""
    scene = lit_scene()
    scene.lighting.policy = LitPolicy.OPT_IN
    included = lamp(scene=scene, position=(10, 10))
    other = lamp(scene=scene, position=(60, 10))
    scene.lighting.exclude(sprite=included)
    scene.lighting.include(sprite=included)

    update_and_light(scene=scene)

    assert included.lighting is not None
    assert surface_bytes(included.image) != unlit_bytes()
    assert other.lighting is None
    assert surface_bytes(other.image) == unlit_bytes()


def test_removing_the_lights_unbinds_every_sprite():
    """A scene whose lights are taken away draws every sprite unlit again."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)

    scene.lighting.lights = None
    update_and_light(scene=scene)

    assert sprite.lighting is None
    assert surface_bytes(sprite.image) == unlit_bytes()


def test_a_sprite_that_leaves_the_scene_is_unbound():
    """A sprite taken out of the scene's group draws unlit after the next refresh."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)

    scene.all_sprites.remove(sprite)
    update_and_light(scene=scene)

    assert sprite.lighting is None


def test_another_scenes_binding_is_left_alone():
    """A scene unbinds only what it bound: a sprite another scene lit since keeps that lighting."""
    first = lit_scene()
    sprite = lamp(scene=first)
    update_and_light(scene=first)
    second = lit_scene(lights=FROM_THE_RIGHT)
    second.all_sprites.add(sprite)
    update_and_light(scene=second)
    binding = sprite.lighting

    first.all_sprites.remove(sprite)
    update_and_light(scene=first)

    assert sprite.lighting is binding


def test_a_sprite_without_a_frame_is_not_bound():
    """An animated sprite with no frames yet has nothing to light."""
    scene = lit_scene()
    empty = AnimatedSprite()
    scene.all_sprites.add(empty)

    update_and_light(scene=scene)

    assert empty.lighting is None


def test_a_moving_light_changes_the_sprites_image():
    """A light moved to the other side relights the sprite; its rect and visibility stay."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    lit_from_the_left = surface_bytes(sprite.image)
    rect, visible = sprite.rect.copy(), sprite.visible

    scene.lighting.lights = LightSet(points=(PointLight(world_x=100.0, world_y=44.0),))
    update_and_light(scene=scene)

    assert surface_bytes(sprite.image) != lit_from_the_left
    assert sprite.image is sprite.lit_frame_surface()
    assert sprite.rect == rect
    assert sprite.visible == visible
    assert sprite.dirty


def test_a_light_moving_within_its_band_does_not_redraw(mocker):
    """A new binding with the same quantized key leaves image alone."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    image = sprite.image
    redraws = mocker.spy(sprite, '_update_surface_and_mark_dirty')

    scene.lighting.lights = LightSet(points=(PointLight(world_x=0.001, world_y=44.0),))
    update_and_light(scene=scene)

    redraws.assert_not_called()
    assert sprite.image is image


def test_a_still_light_and_sprite_do_not_relight(mocker):
    """The second frame of a still scene does no lighting work at all."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    light_frames = mocker.spy(scene_lighting_module, 'light_frame')
    placed_lights = mocker.spy(scene_lighting_module, 'lights_for_sprite')
    materials = mocker.spy(scene_lighting_module, 'material_parameters_for')
    redraws = mocker.spy(sprite, '_update_surface_and_mark_dirty')
    bindings = mocker.spy(sprite, 'set_lighting')

    update_and_light(scene=scene)
    sprite.lit_frame_surface()

    light_frames.assert_not_called()
    placed_lights.assert_not_called()
    materials.assert_not_called()
    redraws.assert_not_called()
    bindings.assert_not_called()


def test_a_moved_sprite_is_rebound_without_new_settings(mocker):
    """A sprite that moves gets a new binding but keeps its worked-out settings."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    first = sprite.lighting
    materials = mocker.spy(scene_lighting_module, 'material_parameters_for')

    sprite.rect.topleft = (70, 40)
    update_and_light(scene=scene)

    assert sprite.lighting is not first
    assert sprite.lighting is not None
    assert first is not None
    assert sprite.lighting.settings is first.settings
    materials.assert_not_called()


POINT_ON_THE_LEFT = LightSet(points=(PointLight(world_x=-20.0, world_y=30.0, height=12.0),))


def mirrored_about(*, lights: LightSet, center_x: float) -> LightSet:
    """Mirror a world light set about a vertical line.

    Returns:
        LightSet: The mirrored lights.

    """
    return lights.model_copy(
        update={
            'points': tuple(
                point.model_copy(update={'world_x': 2 * center_x - point.world_x})
                for point in lights.points
            ),
            'directionals': tuple(
                DirectionalLight(direction=(-sun.direction[0], sun.direction[1], sun.direction[2]))
                for sun in lights.directionals
            ),
        }
    )


@pytest.mark.parametrize('lights', [FROM_THE_LEFT, POINT_ON_THE_LEFT], ids=['sun', 'point'])
def test_a_flipped_scaled_sprite_is_lit_like_its_mirror(lights):
    """Mirrored at 2x, lit from the left: the mirror of the unmirrored one lit from the right.

    The engine draws a mirrored sprite's image mirrored; the light from the right is the left one
    mirrored about the sprite's center line.
    """
    flipped_scene = lit_scene(lights=lights)
    flipped = lamp(scene=flipped_scene, position=(0, 0))
    flipped.scale = 2
    flipped.mirrored = True
    update_and_light(scene=flipped_scene)
    drawn_width = LAMP_SIZE[0] * 2
    # Scaling keeps the rect's center, so the sprite's center line is its rect's
    unflipped_scene = lit_scene(lights=mirrored_about(lights=lights, center_x=flipped.rect.centerx))
    unflipped = lamp(scene=unflipped_scene, position=(0, 0))
    unflipped.scale = 2
    update_and_light(scene=unflipped_scene)
    assert unflipped.rect == flipped.rect

    mirror_of_unflipped = pygame.transform.flip(unflipped.image, flip_x=True, flip_y=False)

    assert flipped.image.get_size() == (drawn_width, LAMP_SIZE[1] * 2)
    assert surface_bytes(flipped.image) == surface_bytes(mirror_of_unflipped)
    # Not trivially so: the unmirrored sprite itself is lit differently
    assert surface_bytes(flipped.image) != surface_bytes(unflipped.image)


SQUARE_TEXT = """\
[sprite]
name = "square"
pixels = \"\"\"
rrrrrrrr
rrrrrrrr
rrrrrrrr
rrrrrrrr
rrrrrrrr
rrrrrrrr
rrrrrrrr
rrrrrrrr
\"\"\"

[colors."r"]
red = 200
green = 40
blue = 40
"""


def edge_brightness(surface: pygame.Surface) -> tuple[int, int]:
    """Return the summed red of a surface's leftmost and rightmost columns.

    Returns:
        tuple[int, int]: Left, right.

    """
    width, height = surface.get_size()
    left = sum(surface.get_at((0, row))[0] for row in range(height))
    right = sum(surface.get_at((width - 1, row))[0] for row in range(height))
    return (left, right)


@pytest.mark.parametrize('mirrored', [False, True], ids=['unmirrored', 'mirrored'])
def test_a_mirrored_sprite_lit_from_the_left_is_lit_on_its_left(mirrored):
    """Light falls on the side it comes from, in the image as drawn, mirrored or not."""
    scene = lit_scene()
    square = AnimatedSprite()
    square.load_text(text=SQUARE_TEXT, source_name='square.toml')
    square.mirrored = mirrored
    scene.all_sprites.add(square)

    update_and_light(scene=scene)

    left, right = edge_brightness(square.image)
    assert square.lighting is not None
    assert left > right


def test_a_mirrored_faded_sprite_keeps_its_look_under_a_moving_light():
    """Every frame of a moving light, image is the lit frame mirrored and faded."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    sprite.mirrored = True
    sprite.alpha = 100
    images = set()
    for light_x in (0.0, 30.0, 60.0, 90.0, 120.0):
        scene.lighting.lights = LightSet(points=(PointLight(world_x=light_x, world_y=44.0),))
        update_and_light(scene=scene)
        assert_lit_images_are_current(scene=scene)

        mirrored_frame = pygame.transform.flip(
            sprite.lit_frame_surface(), flip_x=True, flip_y=False
        )
        assert sprite.image.get_alpha() == 100
        assert pygame.image.tobytes(sprite.image, 'RGBA') == (
            pygame.image.tobytes(mirrored_frame, 'RGBA')
        )
        images.add(pygame.image.tobytes(sprite.image, 'RGBA'))

    # The light really moved the lighting: the frames differ
    assert len(images) > 1


def test_a_scaled_sprite_is_lit_at_native_size_then_scaled():
    """At 2x under a sun, the drawn frame is the 1x lit frame scaled, pixel for pixel."""
    native_scene = lit_scene()
    native = lamp(scene=native_scene)
    update_and_light(scene=native_scene)
    scaled_scene = lit_scene()
    scaled = lamp(scene=scaled_scene)
    scaled.scale = 2
    update_and_light(scene=scaled_scene)

    expected = pygame.transform.scale(native.lit_frame_surface(), (20, 16))

    assert surface_bytes(scaled.lit_frame_surface()) == surface_bytes(expected)
    assert scaled.image is scaled.lit_frame_surface()


def test_a_world_sprite_is_lit_where_it_is_in_the_world():
    """Moving the camera moves a world sprite on screen but not its light."""
    lights = LightSet(points=(PointLight(world_x=0.0, world_y=44.0),))
    scene = lit_scene(lights=lights)
    sprite = WorldLamp(world_x=40.0, world_y=40.0)
    scene.all_sprites.add(sprite)
    screen_size = (scene.screen_width, scene.screen_height)
    position_world_sprites(sprites=scene.all_sprites, camera=scene.camera, screen_size=screen_size)
    update_and_light(scene=scene)
    before = surface_bytes(sprite.image)
    binding = sprite.lighting
    # The same lamp in screen space at the same place (the camera at the origin) is lit alike
    screen_scene = lit_scene(lights=lights)
    on_screen = lamp(scene=screen_scene, position=(40, 40))
    update_and_light(scene=screen_scene)
    assert surface_bytes(on_screen.image) == before

    scene.camera.snap_to(30, 0)
    position_world_sprites(sprites=scene.all_sprites, camera=scene.camera, screen_size=screen_size)
    update_and_light(scene=scene)

    assert sprite.rect.topleft != (40, 40)
    assert sprite.lighting is binding
    assert surface_bytes(sprite.image) == before
    # Where its rect now is on screen, a screen sprite would be lit differently
    moved_on_screen = lamp(scene=screen_scene, position=(int(sprite.rect.x), int(sprite.rect.y)))
    update_and_light(scene=screen_scene)
    assert surface_bytes(moved_on_screen.image) != before


def test_a_world_sprite_is_lit_from_its_drawn_top_left():
    """A world sprite's lighting position is its world position plus its draw offset."""
    sprite = WorldLamp(world_x=12.5, world_y=-3.0)

    assert sprite_world_top_left(sprite=sprite) == (12.5, -3.0)
    assert sprite_world_top_left(sprite=lamp(position=(7, 9))) == (7.0, 9.0)


def test_glow_reaches_the_sprites_settings_on_the_scenes_materials():
    """A sprite with declared glow is lit with the scene's materials plus its glow layer."""
    scene = lit_scene()
    scene.lighting.settings = scene.lighting.settings.model_copy(
        update={
            'materials': scene.lighting.settings.materials.with_layer(
                layer=ParameterLayer.GAME, values={'specular_strength': 0.5}
            )
        }
    )
    plain = lamp(scene=scene, position=(10, 10))
    set_emissive(sprite_class=GlowingLamp, source_name='lamp.toml', colors=((40, 60, 200),))
    glowing = GlowingLamp()
    glowing.load_text(text=LAMP_TEXT, source_name='lamp.toml')
    scene.all_sprites.add(glowing)
    update_and_light(scene=scene)

    assert glowing.lighting is not None
    assert plain.lighting is not None
    materials = glowing.lighting.settings.materials.resolve()
    assert materials.emissive_colors == ((40, 60, 200),)
    assert materials.specular_strength == 0.5
    assert plain.lighting.settings is scene.lighting.settings
    assert surface_bytes(glowing.image) != surface_bytes(plain.image)


def test_a_sprite_without_glow_shares_the_scenes_settings():
    """No glow of its own: the sprite is lit with the scene's settings object itself."""
    scene = lit_scene()
    sprite = lamp(scene=scene)

    update_and_light(scene=scene)

    assert sprite.lighting is not None
    assert sprite.lighting.settings is scene.lighting.settings


def test_new_scene_settings_relight_the_sprites():
    """Changing the scene's settings (here its light model) relights its sprites."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    before = surface_bytes(sprite.image)

    scene.lighting.settings = scene.lighting.settings.model_copy(
        update={'light_model': 'half-lambert'}
    )
    update_and_light(scene=scene)

    assert surface_bytes(sprite.image) != before


def test_the_scene_parameters_are_views_of_its_settings():
    """shape, normal and model parameters read and replace the settings' own."""
    lighting = SceneLighting()
    shape = LayeredParameters(defaults=DistanceBevelParameters(bevel_width=2.0))
    normals = LayeredParameters(defaults=NormalParameters())
    model = LayeredParameters(defaults=LightingParameters(specular_enabled=False))

    lighting.shape_parameters = shape
    lighting.normal_parameters = normals
    lighting.model_parameters = model

    assert lighting.shape_parameters.fingerprint() == shape.fingerprint()
    assert lighting.normal_parameters.fingerprint() == normals.fingerprint()
    assert lighting.model_parameters.fingerprint() == model.fingerprint()
    assert lighting.settings.shape_parameters is lighting.shape_parameters


def test_a_new_scene_lighting_lights_nothing():
    """The defaults: no lights, all-animated, the engine's default settings."""
    lighting = SceneLighting()

    assert lighting.lights is None
    assert lighting.policy is LitPolicy.ALL_ANIMATED
    defaults = default_lighting_settings()
    assert (lighting.settings.shape_key_part, lighting.settings.lit_key_part) == (
        defaults.shape_key_part,
        defaults.lit_key_part,
    )
    assert not lighting.is_lit(sprite=lamp())


def test_mirrored_lights_mirror_about_the_frame_center():
    """A point's x mirrors about width / 2 and a sun's direction x is negated."""
    lights = SpriteSpaceLights(
        points=(
            SpriteSpacePointLight(
                x=1.5, y=2.0, height=3.0, color=(1, 2, 3), intensity=0.5, minimum_distance=2.0
            ),
        ),
        directionals=(DirectionalLight(direction=(1.0, 0.5, -1.0), intensity=0.25),),
        ambient=AmbientLight(intensity=0.3),
        sprite_width=10,
        sprite_height=8,
    )

    mirrored = mirrored_lights(lights=lights)

    assert mirrored.points[0] == lights.points[0].model_copy(update={'x': 8.5})
    assert mirrored.directionals[0] == DirectionalLight(direction=(-1.0, 0.5, -1.0), intensity=0.25)
    assert mirrored.ambient == lights.ambient
    assert (mirrored.sprite_width, mirrored.sprite_height) == (10, 8)
    assert mirrored_lights(lights=mirrored) == lights


def test_a_binding_works_out_lights_once_per_frame_size_and_flip(mocker):
    """lights_for keeps its result per size and flip."""
    binding = SpriteLighting(
        light_set=FROM_THE_LEFT,
        sprite_world_x=0.0,
        sprite_world_y=0.0,
        scale=1,
        settings=default_lighting_settings(),
    )
    placed_lights = mocker.spy(scene_lighting_module, 'lights_for_sprite')

    first = binding.lights_for(sprite_size=LAMP_SIZE, flipped=False)
    again = binding.lights_for(sprite_size=LAMP_SIZE, flipped=False)
    flipped = binding.lights_for(sprite_size=LAMP_SIZE, flipped=True)

    assert first is again
    assert flipped == mirrored_lights(lights=first)
    assert placed_lights.call_count == 2


def test_lit_frames_come_from_the_shared_cache():
    """Two sprites of one frame under one light share one lit-frame cache entry."""
    scene = lit_scene()
    lamp(scene=scene, position=(0, 0))
    lamp(scene=scene, position=(60, 0))

    update_and_light(scene=scene)

    assert len(LIT_FRAME_CACHE) == 1


def test_a_moving_light_keeps_at_most_a_frame_count_of_mirrors():
    """Lit mirrors live in the lit cache, emptied on each new light key and on an unbind."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    sprite.mirrored = True
    frame_count = sum(len(frames) for frames in sprite.animation_data.values())
    for light_x in range(-200, 200, 7):
        scene.lighting.lights = LightSet(points=(PointLight(world_x=float(light_x), world_y=44.0),))
        update_and_light(scene=scene)

    mirrors = [key for key in sprite._lit_surface_cache if key[-1] == 'mirrored']
    assert 1 <= len(mirrors) <= frame_count

    scene.lighting.lights = None
    update_and_light(scene=scene)

    assert not sprite._lit_surface_cache


def _encoded(*, total: np.ndarray) -> np.ndarray:
    """Encode linear totals to 8-bit sRGB as the free output does.

    Returns:
        np.ndarray: The bytes.

    """
    return np.rint(linear_to_srgb(values=np.clip(total, 0.0, 1.0)) * 255.0).astype(np.uint8)


@pytest.mark.parametrize('lights', [FROM_THE_LEFT, POINT_ON_THE_LEFT], ids=['sun', 'point'])
def test_mirrored_lights_light_as_the_mirrored_frame_with_flipped_normals(lights):
    """Lighting with mirrored lights, then mirroring, is lighting the mirror with normals.flipped.

    The equivalence the docstrings claim (lighting/scene.py, AnimatedSprite.lit_frame_surface):
    the frame lit with its lights mirrored about its center line, mirrored, is byte for byte the
    mirrored frame (albedo and materials mirrored) lit with flipped normals and the lights as
    they are.
    """
    sprite = lamp()
    settings = default_lighting_settings()
    world_lights = lights_for_sprite(
        light_set=lights, sprite_world_x=40.0, sprite_world_y=40.0, scale=1, sprite_size=LAMP_SIZE
    )
    stages = light_frame_with_stages(
        frame_surface=sprite.unlit_frame_surface(),
        frame_fingerprint='lamp',
        lights=world_lights,
        settings=settings,
    )
    model = settings.light_model
    parameters = settings.model_parameters.resolve()

    with_mirrored_lights = light_contributions(
        inputs=LightingInputs(
            albedo=stages.albedo,
            normals=stages.normals,
            materials=stages.materials,
            lights=mirrored_lights(lights=world_lights),
        ),
        model=model,
        parameters=parameters,
    )
    mirrored_frame = light_contributions(
        inputs=LightingInputs(
            albedo=AlbedoMap(
                color=stages.albedo.color[:, ::-1],
                alpha=stages.albedo.alpha[:, ::-1],
                opaque=stages.albedo.opaque[:, ::-1],
            ),
            normals=flipped(normals=stages.normals),
            materials=MaterialMaps(
                specular_strength=stages.materials.specular_strength[:, ::-1],
                shininess=stages.materials.shininess[:, ::-1],
                emissive=stages.materials.emissive[:, ::-1],
            ),
            lights=world_lights,
        ),
        model=model,
        parameters=parameters,
    )

    assert np.array_equal(
        _encoded(total=with_mirrored_lights.total)[:, ::-1], _encoded(total=mirrored_frame.total)
    )
    # Not trivially so: the frame lit with the lights as they are differs
    assert not np.array_equal(
        _encoded(total=with_mirrored_lights.total), _encoded(total=stages.contributions.total)
    )


# The lighting step (owner, 2026-11-24): one step after Scene.update() and before the repaint, so
# a lit sprite is lit at most once per frame, after all of the frame's logic and movement. These
# drive frames through SceneManager._render_scene, the render phase every frame runs


@pytest.fixture
def manager():
    """Return a fresh scene manager drawing on the real display.

    Yields:
        SceneManager: The scene manager.

    """
    SceneManager._reset()
    scene_manager = SceneManager()
    scene_manager.screen = pygame.display.get_surface()
    yield scene_manager
    SceneManager._reset()


def show(*, manager: SceneManager, scene: Scene) -> None:
    """Make a scene active and render its first frame, then clear its scene-wide redraw.

    Args:
        manager: The scene manager.
        scene: The scene.

    """
    manager.active_scene = scene
    manager.frame_number = 0
    manager._render_scene()
    scene.dirty = 0


def render_next(*, manager: SceneManager) -> None:
    """Render the next frame's render phase (Scene.update, the lighting step, the repaint).

    Args:
        manager: The scene manager.

    """
    manager.frame_number += 1
    manager._render_scene()


def two_frame_lamp(*, scene: Scene, position: tuple[int, int] = (40, 40)) -> AnimatedSprite:
    """Return a lamp with two different frames (the lamp, then its mirror), in a scene.

    Returns:
        AnimatedSprite: The sprite, on its first frame and not playing.

    """
    surface = lamp().unlit_frame_surface()
    mirror = pygame.transform.flip(surface, flip_x=True, flip_y=False)
    sprite = AnimatedSprite()
    sprite.add_animation('glow', [SpriteFrame(surface.copy()), SpriteFrame(mirror)])
    sprite.set_animation('glow')
    sprite.stop()
    sprite.rect.topleft = position
    scene.all_sprites.add(sprite)
    return sprite


LEFT_POINT = LightSet(points=(PointLight(world_x=0.0, world_y=44.0),))
RIGHT_POINT = LightSet(points=(PointLight(world_x=120.0, world_y=44.0),))


@pytest.mark.draws_frames
@pytest.mark.parametrize('change', ['frame', 'look'])
def test_a_light_change_and_a_frame_or_look_change_light_the_sprite_once(manager, mocker, change):
    """One frame changing both the light and the sprite's frame (or look) lights it once.

    The game changes the sprite in its logic (here, before the render phase) and the light moves
    in the same frame: the lighting step lights the sprite once, from the new light, at the end.
    """
    scene = lit_scene(lights=LEFT_POINT)
    sprite = two_frame_lamp(scene=scene)
    show(manager=manager, scene=scene)
    light_frames = mocker.spy(scene_lighting_module, 'light_frame')

    if change == 'frame':
        sprite.set_frame(1)
    else:
        sprite.mirrored = True
    scene.lighting.lights = RIGHT_POINT
    render_next(manager=manager)

    assert light_frames.call_count == 1
    assert sprite.lighting is not None
    assert sprite.lighting.light_set is RIGHT_POINT
    assert_lit_images_are_current(scene=scene)


class LampMovedInUpdate(AnimatedSprite):
    """A screen-space lamp that moves its rect in update(), after the frame's logic."""

    def __init__(self, *, step: int) -> None:
        """Load the lamp, moving step pixels right each update."""
        super().__init__()
        self.load_text(text=LAMP_TEXT, source_name='lamp.toml')
        self.step = step

    def update(self, dt: float = 0.016) -> None:
        """Move right by step pixels."""
        super().update(dt)
        self.rect.x += self.step


@pytest.mark.draws_frames
def test_a_screen_sprite_moved_in_update_is_lit_from_its_new_position(manager):
    """A sprite moved in update() is lit where it is drawn this frame, not one frame late."""
    scene = lit_scene(lights=LEFT_POINT)
    moving = LampMovedInUpdate(step=0)
    moving.rect.topleft = (0, 40)
    scene.all_sprites.add(moving)
    show(manager=manager, scene=scene)

    moving.step = 80
    render_next(manager=manager)

    assert moving.rect.topleft == (80, 40)
    assert_lit_images_are_current(scene=scene)
    reference_scene = lit_scene(lights=LEFT_POINT)
    lamp(scene=reference_scene, position=(0, 40))
    at_the_new_place = lamp(scene=reference_scene, position=(80, 40))
    update_and_light(scene=reference_scene)
    assert surface_bytes(moving.image) == surface_bytes(at_the_new_place.image)


@pytest.mark.draws_frames
def test_a_still_scene_does_no_lighting_work(manager, mocker):
    """Once lit, frames of a still scene neither bind, relight, nor work out a light key."""
    scene = lit_scene(lights=LEFT_POINT)
    sprite = lamp(scene=scene)
    show(manager=manager, scene=scene)
    image = sprite.image
    light_frames = mocker.spy(scene_lighting_module, 'light_frame')
    placed_lights = mocker.spy(scene_lighting_module, 'lights_for_sprite')
    bindings = mocker.spy(sprite, 'set_lighting')
    change_keys = mocker.spy(SpriteLighting, 'change_key')

    for _ in range(3):
        render_next(manager=manager)

    light_frames.assert_not_called()
    placed_lights.assert_not_called()
    bindings.assert_not_called()
    change_keys.assert_not_called()
    assert sprite.image is image


@pytest.mark.draws_frames
def test_hitboxes_and_visible_pixels_are_the_same_lit_and_unlit(manager):
    """Lighting changes colors only: the hitbox, the visible bounds and the mask are the frame's."""
    lit = lit_scene(lights=LEFT_POINT)
    lit_sprite = lamp(scene=lit)
    lit_sprite.mirrored = True
    show(manager=manager, scene=lit)
    unlit_sprite = lamp()
    unlit_sprite.mirrored = True

    assert surface_bytes(lit_sprite.image) != surface_bytes(unlit_sprite.image)
    assert lit_sprite.hitbox == unlit_sprite.hitbox
    assert opaque_bounds(lit_sprite.image) == opaque_bounds(unlit_sprite.image)
    lit_mask = pygame.mask.from_surface(lit_sprite.image)
    unlit_mask = pygame.mask.from_surface(unlit_sprite.image)
    assert lit_mask.overlap_area(unlit_mask, (0, 0)) == lit_mask.count() == unlit_mask.count()


HALF_RED = Tint(color=(255, 0, 0), strength=0.5)
WHITE_FLASH = Tint(color=(255, 255, 255))


def play_a_lit_frame(*, frame: int, scene: Scene, sprites: dict[str, AnimatedSprite]) -> None:
    """Change what a game changes in one frame's logic: frames, places, the look, visibility.

    Args:
        frame: The frame number.
        scene: The lit scene (its light moves every third frame).
        sprites: The sprites by role: animating, moving, tinted, mirroring, blinking.

    """
    sprites['animating'].set_frame(frame % 2)
    # A game marks a sprite it moves (how-a-frame-runs.md, dirty sprites)
    sprites['moving'].rect.x += 7
    sprites['moving'].dirty = 1
    sprites['tinted'].set_look(
        mirrored=frame % 4 >= 2,
        # Its own cadence (four frames each), so a tint holds across light moves and a stale
        # tinted lit frame would show
        tint=WHITE_FLASH if (frame // 4) % 2 == 0 else HALF_RED,
        alpha=None if frame % 5 == 0 else 150 + frame,
    )
    sprites['mirroring'].mirrored = frame % 2 == 1
    sprites['blinking'].visible = frame % 3 != 1
    # The light moves on every third frame, so most look and frame changes meet a still light
    if frame % 3 == 0:
        scene.lighting.lights = LightSet(
            points=(PointLight(world_x=float(frame * 23 % 200), world_y=44.0),)
        )


def lit_frame_roles(*, scene: Scene) -> dict[str, AnimatedSprite]:
    """Return a lit scene's sprites by role (play_a_lit_frame), each in the scene.

    Returns:
        dict[str, AnimatedSprite]: The sprites.

    """
    return {
        'animating': two_frame_lamp(scene=scene, position=(10, 40)),
        'moving': lamp(scene=scene, position=(0, 90)),
        'tinted': two_frame_lamp(scene=scene, position=(60, 40)),
        'mirroring': lamp(scene=scene, position=(110, 40)),
        'blinking': lamp(scene=scene, position=(160, 40)),
    }


def expected_lit_image(*, sprite: AnimatedSprite) -> pygame.Surface:
    """Build a lit sprite's image afresh: its lit frame, mirrored, tinted, then faded.

    Independent of the sprite's mirror and tint caches, so a stale cached look cannot hide on
    both sides of the comparison (only the lit frame itself comes from the sprite).

    Returns:
        pygame.Surface: The image the lighting step should show.

    """
    surface = sprite.lit_frame_surface()
    if sprite.mirrored:
        surface = pygame.transform.flip(surface, flip_x=True, flip_y=False)
    if sprite.tint is not None:
        surface = tinted(surface=surface, tint=sprite.tint)
    if sprite.alpha is not None:
        surface = surface.copy()
        surface.set_alpha(sprite.alpha)
    return surface


def assert_lit_images_are_current(*, scene: Scene) -> None:
    """The invariant after the lighting step: every bound sprite shows its lit frame with its look.

    Args:
        scene: The scene, just past its lighting step.

    """
    for sprite in scene.all_sprites:
        if (
            isinstance(sprite, AnimatedSprite)
            and sprite.lighting is not None
            and sprite.get_current_frame() is not None
        ):
            assert surface_bytes(sprite.image) == surface_bytes(
                expected_lit_image(sprite=sprite)
            ), f'{sprite!r} shows a stale image after the lighting step'


@pytest.mark.draws_frames
def test_frames_with_lights_and_a_moving_light_equal_a_full_repaint(manager):
    """Lit sprites that animate, move, mirror, flash, fade and blink are repainted right.

    #269's check on every frame, with the lighting invariant: after each lighting step every
    bound sprite's image is its lit frame with its look.
    """
    scene = lit_scene(lights=LEFT_POINT)
    scene.background_color = (10, 20, 30)
    sprites = lit_frame_roles(scene=scene)
    frame_count = 24
    with compare_each_frame_with_a_full_repaint() as comparison:
        show(manager=manager, scene=scene)
        assert_lit_images_are_current(scene=scene)
        images = {role: sprite.image for role, sprite in sprites.items()}
        for frame in range(1, frame_count + 1):
            play_a_lit_frame(frame=frame, scene=scene, sprites=sprites)
            render_next(manager=manager)
            assert_lit_images_are_current(scene=scene)

    assert comparison.compared == frame_count + 1
    assert comparison.mismatch_count == 0
    assert all(sprite.lighting is not None for sprite in sprites.values())
    # The light and the looks really relit them on later frames, not only on the first
    assert all(sprite.image is not images[role] for role, sprite in sprites.items())


@pytest.mark.draws_frames
def test_unlit_sprites_draw_exactly_as_before_through_the_render_phase(manager):
    """No lights: image after the render phase is the unlit (mirrored) frame itself."""
    scene = Scene()
    sprite = lamp(scene=scene)
    sprite.mirrored = True
    expected = pygame.image.tobytes(
        pygame.transform.flip(lamp().unlit_frame_surface(), flip_x=True, flip_y=False), 'RGBA'
    )
    show(manager=manager, scene=scene)
    render_next(manager=manager)

    assert sprite.lighting is None
    assert sprite.image is sprite._get_current_surface(mirrored=True)
    assert pygame.image.tobytes(sprite.image, 'RGBA') == expected


def test_during_frame_logic_image_is_the_unlit_frame_with_its_look():
    """A frame or look change rebuilds image unlit; the lighting step lights it."""
    scene = lit_scene(lights=LEFT_POINT)
    sprite = two_frame_lamp(scene=scene)
    update_and_light(scene=scene)
    assert sprite.image is sprite.lit_frame_with_look()

    sprite.set_frame(1)

    assert sprite.image is sprite.unlit_frame_with_look()
    assert surface_bytes(sprite.image) != surface_bytes(sprite.lit_frame_with_look())

    scene.light_sprites()

    assert surface_bytes(sprite.image) == surface_bytes(sprite.lit_frame_with_look())


def test_a_tinted_lit_sprite_is_tinted_from_its_lit_colors():
    """The tint applies after lighting: half white over the lit frame, not over the unlit one."""
    scene = lit_scene(lights=LEFT_POINT)
    sprite = lamp(scene=scene)
    half_white = Tint(color=(255, 255, 255), strength=0.5)
    sprite.tint = half_white
    update_and_light(scene=scene)

    assert surface_bytes(sprite.image) == surface_bytes(
        tinted(surface=sprite.lit_frame_surface(), tint=half_white)
    )
    assert surface_bytes(sprite.image) != surface_bytes(
        tinted(surface=sprite.unlit_frame_surface(), tint=half_white)
    )


def test_a_lit_sprite_pinned_at_dirty_2_stays_pinned():
    """Relighting marks a clean sprite dirty 1 but never turns a pinned dirty 2 into a 1."""
    scene = lit_scene(lights=LEFT_POINT)
    pinned = lamp(scene=scene, position=(10, 40))
    pinned.dirty = 2
    clean = lamp(scene=scene, position=(60, 40))
    clean.dirty = 0

    scene.light_sprites()

    assert (pinned.dirty, clean.dirty) == (2, 1)


def test_a_hidden_lit_sprite_is_relit_but_not_marked():
    """A hidden sprite relit stays unmarked: a mark would cost a needless repaint of its area."""
    scene = lit_scene(lights=LEFT_POINT)
    hidden = lamp(scene=scene)
    hidden.visible = False
    hidden.dirty = 0

    scene.light_sprites()

    assert hidden.dirty == 0
    assert hidden.image is hidden.lit_frame_with_look()


def test_a_game_set_image_on_a_lit_sprite_is_replaced_by_the_lit_one():
    """A lit sprite's image is the engine's: one a game set itself is relit at the step."""
    scene = lit_scene(lights=LEFT_POINT)
    sprite = lamp(scene=scene)
    update_and_light(scene=scene)
    lit_image = sprite.image

    sprite.image = sprite.unlit_frame_surface().copy()
    scene.light_sprites()

    assert surface_bytes(sprite.image) == surface_bytes(lit_image)


def test_an_unbound_sprite_whose_image_was_rebuilt_keeps_it():
    """Unbound after a frame change already rebuilt image unlit: nothing more is drawn."""
    scene = lit_scene(lights=LEFT_POINT)
    sprite = two_frame_lamp(scene=scene)
    update_and_light(scene=scene)
    sprite.set_frame(1)
    unlit = sprite.image

    scene.lighting.exclude(sprite=sprite)
    scene.light_sprites()

    assert sprite.image is unlit
    assert sprite.apply_lighting() is False


def test_the_lighting_step_reports_its_work_for_the_debug_panel(mocker) -> None:
    """Gap: the step kept no figures, so the Lighting panel (and Task 6) had nothing to read.

    Two lamps of one frame under one sun: the first frame lights both (two relights), the first
    missing every cache and the second hitting the first's lit frame; each misses its own scaled
    store. The step's time is two readings of the diagnostic clock. A still second frame does no
    work, and says so.
    """
    mocker.patch(
        'glitchygames.lighting.scene.clock.measured_seconds', side_effect=[10.0, 10.5, 11.0, 11.0]
    )
    scene = lit_scene()
    lamp(scene=scene, position=(10, 10))
    lamp(scene=scene, position=(40, 10))

    update_and_light(scene=scene)
    first = scene.lighting.last_step_report
    update_and_light(scene=scene)
    second = scene.lighting.last_step_report

    assert first == LightingStepReport(
        step_seconds=0.5,
        lit_sprite_count=2,
        relight_count=2,
        shape_cache=CacheTraffic(hits=0, misses=1),
        lit_frame_cache=CacheTraffic(hits=1, misses=1),
        light_pool_cache=CacheTraffic(hits=0, misses=0),
        scaled_store=CacheTraffic(hits=0, misses=2),
    )
    assert second == LightingStepReport(
        step_seconds=0.0,
        lit_sprite_count=2,
        relight_count=0,
        shape_cache=CacheTraffic(hits=0, misses=0),
        lit_frame_cache=CacheTraffic(hits=0, misses=0),
        light_pool_cache=CacheTraffic(hits=0, misses=0),
        scaled_store=CacheTraffic(hits=0, misses=0),
    )
    assert scene.lighting.step_seconds_history() == (0.5, 0.0)


def test_the_step_time_history_keeps_the_newest_steps() -> None:
    """The history the panel averages holds the newest STEP_HISTORY_LENGTH steps, oldest first."""
    scene = lit_scene()
    lamp(scene=scene)
    for _ in range(STEP_HISTORY_LENGTH + 3):
        update_and_light(scene=scene)

    assert len(scene.lighting.step_seconds_history()) == STEP_HISTORY_LENGTH


def test_a_scene_without_lights_reports_no_lighting_step() -> None:
    """No lights and nothing to unbind: the step returns at once and reports nothing.

    Taking the lights away clears the last report and the step times, so the panel never shows
    stale ones.
    """
    scene = Scene()
    lamp(scene=scene)
    update_and_light(scene=scene)
    assert scene.lighting.last_step_report is None
    assert scene.lighting.step_seconds_history() == ()

    scene.lighting.lights = FROM_THE_LEFT
    update_and_light(scene=scene)
    assert scene.lighting.last_step_report is not None
    scene.lighting.lights = None
    update_and_light(scene=scene)  # unbinds the lamp
    update_and_light(scene=scene)  # nothing left to unbind
    assert scene.lighting.last_step_report is None
    # The history goes with the report: a mean of steps from before would be stale
    assert scene.lighting.step_seconds_history() == ()


def test_a_lit_sprite_gives_the_stages_it_is_lit_with() -> None:
    """The panel's stage maps are those of the frame as the sprite is lit, mirror and scale too.

    An unlit sprite has none. A lit one's stages light its native frame with its own lights
    (mirrored when it is), so their lit frame, scaled as the sprite draws it, is its lit frame.
    """
    scene = lit_scene()
    sprite = lamp(scene=scene)
    assert sprite.lighting_stages() is None

    sprite.scale = 2
    sprite.mirrored = True
    update_and_light(scene=scene)
    stages = sprite.lighting_stages()

    assert stages is not None
    assert stages.albedo.color.shape[:2] == (LAMP_SIZE[1], LAMP_SIZE[0])
    # lit_frame_surface: the frame lit (its lights mirrored) and scaled, before the look mirrors it
    drawn = pygame.transform.scale(stages.lit.surface, (LAMP_SIZE[0] * 2, LAMP_SIZE[1] * 2))
    assert surface_bytes(drawn) == surface_bytes(sprite.lit_frame_surface())


def test_the_scaled_store_reports_its_entries_and_bytes() -> None:
    """A lit sprite's store of lit frames as drawn: one entry per frame and mirror it drew."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    assert sprite.lit_surface_store_size == (0, 0)

    update_and_light(scene=scene)
    entries, byte_count = sprite.lit_surface_store_size

    assert entries == 1
    assert byte_count == sprite.image.get_width() * sprite.image.get_height() * (
        sprite.image.get_bytesize()
    )


# Pools reaching past the lamp, as the floor light's do past its patch
LAMP_POOLS = LightPoolSettings(cutoff_irradiance=1e-3, fade_fraction=0.25)


def test_a_sprite_lit_from_pools_follows_its_light_and_never_misses_while_it_moves() -> None:
    """Pooled, a moving light hits its one pool; the sprite is relit at each new pixel corner.

    Its lit frames are never put in the lit-frame cache, the step reports the pool cache's
    traffic, and its rect never changes. Taken back to keyed lighting it misses the lit-frame
    cache again, and its change key is a keyed one.
    """
    scene = lit_scene(lights=POINT_ON_THE_LEFT)
    sprite = lamp(scene=scene, position=(10, 10))
    scene.lighting.light_with_pools(sprite=sprite, settings=LAMP_POOLS)
    rect = sprite.rect.copy()
    images = []
    for step in range(6):
        scene.lighting.lights = POINT_ON_THE_LEFT.model_copy(
            update={
                'points': (
                    POINT_ON_THE_LEFT.points[0].model_copy(update={'world_x': -20.0 + 7 * step}),
                )
            }
        )
        update_and_light(scene=scene)
        report = scene.lighting.last_step_report
        assert report is not None
        assert report.relight_count == 1
        assert report.lit_frame_cache == CacheTraffic(hits=0, misses=0)
        assert report.light_pool_cache == CacheTraffic(hits=int(step > 0), misses=int(step == 0))
        images.append(pygame.image.tobytes(sprite.image, 'RGBA'))

    assert scene.lighting.pools_for(sprite=sprite) is LAMP_POOLS
    assert sprite.lighting is not None
    assert sprite.lighting.pools is LAMP_POOLS
    assert len(LIT_FRAME_CACHE) == 0
    assert len(LIGHT_POOL_CACHE) == 1
    assert len(set(images)) == len(images)
    assert sprite.rect == rect

    scene.lighting.light_with_pools(sprite=sprite, settings=None)
    update_and_light(scene=scene)
    report = scene.lighting.last_step_report
    assert report is not None
    assert scene.lighting.pools_for(sprite=sprite) is None
    assert sprite.lighting is not None
    assert sprite.lighting.pools is None
    assert report.relight_count == 1
    assert report.lit_frame_cache.misses == 1
    assert report.light_pool_cache == CacheTraffic(hits=0, misses=0)
    assert sprite.rect == rect


def test_a_pooled_sprite_within_one_pixel_corner_is_not_relit() -> None:
    """A light moving less than to the next corner keeps the pooled key, so the image stays."""
    scene = lit_scene(lights=POINT_ON_THE_LEFT)
    sprite = lamp(scene=scene, position=(10, 10))
    scene.lighting.light_with_pools(sprite=sprite, settings=LAMP_POOLS)
    update_and_light(scene=scene)
    image = sprite.image
    nudged = POINT_ON_THE_LEFT.points[0].model_copy(update={'world_x': -19.8})

    scene.lighting.lights = POINT_ON_THE_LEFT.model_copy(update={'points': (nudged,)})
    update_and_light(scene=scene)

    report = scene.lighting.last_step_report
    assert report is not None
    assert report.relight_count == 0
    assert sprite.image is image


def test_a_mirrored_pooled_sprite_is_lit_as_its_mirror_with_the_light_mirrored() -> None:
    """Pools mirror as keyed lighting does: the light's x mirrored about the frame's center."""
    left_scene = lit_scene(lights=POINT_ON_THE_LEFT)
    plain = lamp(scene=left_scene, position=(0, 0))
    left_scene.lighting.light_with_pools(sprite=plain, settings=LAMP_POOLS)
    right_scene = lit_scene(
        lights=mirrored_about(lights=POINT_ON_THE_LEFT, center_x=LAMP_SIZE[0] / 2)
    )
    mirrored = lamp(scene=right_scene, position=(0, 0))
    mirrored.mirrored = True
    right_scene.lighting.light_with_pools(sprite=mirrored, settings=LAMP_POOLS)

    update_and_light(scene=left_scene)
    update_and_light(scene=right_scene)

    flipped_back = pygame.transform.flip(mirrored.image, flip_x=True, flip_y=False)
    assert pygame.image.tobytes(flipped_back, 'RGBA') == pygame.image.tobytes(plain.image, 'RGBA')
