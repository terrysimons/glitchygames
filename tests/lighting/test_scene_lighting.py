"""Tests for scene lighting: which sprites a scene lights, by policy, and how they draw lit."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pygame
import pytest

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
from glitchygames.lighting.pipeline import LIT_FRAME_CACHE, light_frame_with_stages
from glitchygames.lighting.scene import (
    LitPolicy,
    SceneLighting,
    SpriteLighting,
    default_lighting_settings,
    mirrored_lights,
    sprite_world_top_left,
)
from glitchygames.lighting.shape import DistanceBevelParameters
from glitchygames.scenes import Scene
from glitchygames.sprites.animated import AnimatedSprite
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
    return surface_bytes(lamp().drawn_frame_surface())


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
    expected = surface_bytes(alone.drawn_frame_surface())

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
        scene.update()
        scene.update()

    for sprite in (in_dark, excluded, not_included):
        assert sprite.lighting is None
        assert sprite.drawn_frame_surface() is sprite._get_current_surface()
        assert surface_bytes(sprite.drawn_frame_surface()) == expected
        assert surface_bytes(sprite.image) == expected


def test_a_sprite_that_is_not_animated_is_never_lit():
    """A plain DirtySprite in a lit scene keeps its own image, untouched."""
    scene = lit_scene()
    plain = PlainSprite()
    plain.image = pygame.Surface((4, 4))
    plain.image.fill((10, 20, 30))
    plain.rect = plain.image.get_rect()
    image = plain.image
    scene.all_sprites.add(plain)

    scene.update()

    assert not scene.lighting.is_lit(sprite=plain)
    assert plain.image is image
    assert plain.image.get_at((0, 0))[:3] == (10, 20, 30)


def test_all_animated_lights_every_animated_sprite():
    """Every animated sprite in a scene with lights draws lit, its image the lit frame."""
    scene = lit_scene()
    sprites = [lamp(scene=scene, position=(10, 10)), lamp(scene=scene, position=(60, 10))]

    scene.update()

    for sprite in sprites:
        assert scene.lighting.is_lit(sprite=sprite)
        assert sprite.lighting is not None
        assert sprite.image is sprite.drawn_frame_surface()
        assert surface_bytes(sprite.image) != unlit_bytes()


def test_an_excluded_sprite_is_not_lit():
    """Excluding a lit sprite unbinds it and puts its unlit frame back."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    scene.update()
    assert surface_bytes(sprite.image) != unlit_bytes()

    scene.lighting.exclude(sprite=sprite)
    scene.update()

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

    scene.update()

    assert included.lighting is not None
    assert surface_bytes(included.image) != unlit_bytes()
    assert other.lighting is None
    assert surface_bytes(other.image) == unlit_bytes()


def test_removing_the_lights_unbinds_every_sprite():
    """A scene whose lights are taken away draws every sprite unlit again."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    scene.update()

    scene.lighting.lights = None
    scene.update()

    assert sprite.lighting is None
    assert surface_bytes(sprite.image) == unlit_bytes()


def test_a_sprite_that_leaves_the_scene_is_unbound():
    """A sprite taken out of the scene's group draws unlit after the next refresh."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    scene.update()

    scene.all_sprites.remove(sprite)
    scene.update()

    assert sprite.lighting is None


def test_another_scenes_binding_is_left_alone():
    """A scene unbinds only what it bound: a sprite another scene lit since keeps that lighting."""
    first = lit_scene()
    sprite = lamp(scene=first)
    first.update()
    second = lit_scene(lights=FROM_THE_RIGHT)
    second.all_sprites.add(sprite)
    second.update()
    binding = sprite.lighting

    first.all_sprites.remove(sprite)
    first.update()

    assert sprite.lighting is binding


def test_a_sprite_without_a_frame_is_not_bound():
    """An animated sprite with no frames yet has nothing to light."""
    scene = lit_scene()
    empty = AnimatedSprite()
    scene.all_sprites.add(empty)

    scene.update()

    assert empty.lighting is None


def test_a_moving_light_changes_the_sprites_image():
    """A light moved to the other side relights the sprite; its rect and visibility stay."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    scene.update()
    lit_from_the_left = surface_bytes(sprite.image)
    rect, visible = sprite.rect.copy(), sprite.visible

    scene.lighting.lights = LightSet(points=(PointLight(world_x=100.0, world_y=44.0),))
    scene.update()

    assert surface_bytes(sprite.image) != lit_from_the_left
    assert sprite.image is sprite.drawn_frame_surface()
    assert sprite.rect == rect
    assert sprite.visible == visible
    assert sprite.dirty


def test_a_light_moving_within_its_band_does_not_redraw(mocker):
    """A new binding with the same quantized key leaves image alone."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    scene.update()
    image = sprite.image
    redraws = mocker.spy(sprite, '_update_surface_and_mark_dirty')

    scene.lighting.lights = LightSet(points=(PointLight(world_x=0.001, world_y=44.0),))
    scene.update()

    redraws.assert_not_called()
    assert sprite.image is image


def test_a_still_light_and_sprite_do_not_relight(mocker):
    """The second frame of a still scene does no lighting work at all."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    scene.update()
    light_frames = mocker.spy(scene_lighting_module, 'light_frame')
    placed_lights = mocker.spy(scene_lighting_module, 'lights_for_sprite')
    materials = mocker.spy(scene_lighting_module, 'material_parameters_for')
    redraws = mocker.spy(sprite, '_update_surface_and_mark_dirty')
    bindings = mocker.spy(sprite, 'set_lighting')

    scene.update()
    sprite.drawn_frame_surface()

    light_frames.assert_not_called()
    placed_lights.assert_not_called()
    materials.assert_not_called()
    redraws.assert_not_called()
    bindings.assert_not_called()


def test_a_moved_sprite_is_rebound_without_new_settings(mocker):
    """A sprite that moves gets a new binding but keeps its worked-out settings."""
    scene = lit_scene(lights=LightSet(points=(PointLight(world_x=0.0, world_y=44.0),)))
    sprite = lamp(scene=scene)
    scene.update()
    first = sprite.lighting
    materials = mocker.spy(scene_lighting_module, 'material_parameters_for')

    sprite.rect.topleft = (70, 40)
    scene.update()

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
    flipped_scene.update()
    drawn_width = LAMP_SIZE[0] * 2
    # Scaling keeps the rect's center, so the sprite's center line is its rect's
    unflipped_scene = lit_scene(lights=mirrored_about(lights=lights, center_x=flipped.rect.centerx))
    unflipped = lamp(scene=unflipped_scene, position=(0, 0))
    unflipped.scale = 2
    unflipped_scene.update()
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

    scene.update()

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
        scene.update()

        mirrored_frame = pygame.transform.flip(
            sprite.drawn_frame_surface(), flip_x=True, flip_y=False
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
    native_scene.update()
    scaled_scene = lit_scene()
    scaled = lamp(scene=scaled_scene)
    scaled.scale = 2
    scaled_scene.update()

    expected = pygame.transform.scale(native.drawn_frame_surface(), (20, 16))

    assert surface_bytes(scaled.drawn_frame_surface()) == surface_bytes(expected)
    assert scaled.image is scaled.drawn_frame_surface()


def test_a_world_sprite_is_lit_where_it_is_in_the_world():
    """Moving the camera moves a world sprite on screen but not its light."""
    lights = LightSet(points=(PointLight(world_x=0.0, world_y=44.0),))
    scene = lit_scene(lights=lights)
    sprite = WorldLamp(world_x=40.0, world_y=40.0)
    scene.all_sprites.add(sprite)
    screen_size = (scene.screen_width, scene.screen_height)
    position_world_sprites(sprites=scene.all_sprites, camera=scene.camera, screen_size=screen_size)
    scene.update()
    before = surface_bytes(sprite.image)
    binding = sprite.lighting
    # The same lamp in screen space at the same place (the camera at the origin) is lit alike
    screen_scene = lit_scene(lights=lights)
    on_screen = lamp(scene=screen_scene, position=(40, 40))
    screen_scene.update()
    assert surface_bytes(on_screen.image) == before

    scene.camera.snap_to(30, 0)
    position_world_sprites(sprites=scene.all_sprites, camera=scene.camera, screen_size=screen_size)
    scene.update()

    assert sprite.rect.topleft != (40, 40)
    assert sprite.lighting is binding
    assert surface_bytes(sprite.image) == before
    # Where its rect now is on screen, a screen sprite would be lit differently
    moved_on_screen = lamp(scene=screen_scene, position=sprite.rect.topleft)
    screen_scene.update()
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
    scene.update()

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

    scene.update()

    assert sprite.lighting is not None
    assert sprite.lighting.settings is scene.lighting.settings


def test_new_scene_settings_relight_the_sprites():
    """Changing the scene's settings (here its light model) relights its sprites."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    scene.update()
    before = surface_bytes(sprite.image)

    scene.lighting.settings = scene.lighting.settings.model_copy(
        update={'light_model': 'half-lambert'}
    )
    scene.update()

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

    scene.update()

    assert len(LIT_FRAME_CACHE) == 1


def test_a_moving_light_keeps_at_most_a_frame_count_of_mirrors():
    """Lit mirrors live in the lit cache, emptied on each new light key and on an unbind."""
    scene = lit_scene()
    sprite = lamp(scene=scene)
    sprite.mirrored = True
    frame_count = sum(len(frames) for frames in sprite.animation_data.values())
    for light_x in range(-200, 200, 7):
        scene.lighting.lights = LightSet(points=(PointLight(world_x=float(light_x), world_y=44.0),))
        scene.update()

    mirrors = [key for key in sprite._lit_surface_cache if key[-1] == 'mirrored']
    assert 1 <= len(mirrors) <= frame_count

    scene.lighting.lights = None
    scene.update()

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

    The equivalence the docstrings claim (lighting/scene.py, AnimatedSprite.drawn_frame_surface):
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
        frame_surface=sprite.drawn_frame_surface(),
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
