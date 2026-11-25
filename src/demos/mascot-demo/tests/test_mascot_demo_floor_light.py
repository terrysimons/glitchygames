"""Test the Mascot demo's floor light (mascot_demo.floor_light): the ground's pool of light.

The spec (the owner, 2026-11-24): a circle of the backdrop's floor around the firefly, cut from
the backdrop the scene draws (one source of truth), lit over an ambient of its own (white at 1.0:
the art as stored, the firefly's light added), on a layer just above the backdrop and below the
far trunks and the floor pieces, out to where the light still shows (about 100 native pixels).
Its edge does not show: at the dimmest and the brightest level its border is within 4 levels of
the backdrop beside it. Its center is visibly brighter at the brightest level. It is behind the
option ``--forest-floor-light {on,off}`` (default on) and the F key; off, no such sprite exists
and the floor is the backdrop as before. Graphics only: on and off, the same served frames give
every other sprite the same rect, visibility and draw order; only pixels differ.
"""

from __future__ import annotations

import argparse
import math
from typing import TYPE_CHECKING

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.events.base import HashableEvent
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.scene import LitPolicy
from glitchygames.tracing import StableSpriteIds, sample_scene_frame
from glitchygames.world import position_world_sprites
from mascot_demo import floor_light
from mascot_demo.floor_light import FloorLightPatch
from mascot_demo.forest import FLOOR_LIGHT_LAYER, ForestLayer, ForestPieceSprite

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

DEMO_DISPLAY_SIZE = (1728, 972)
WINDOW_SIZES = [DEMO_DISPLAY_SIZE, (1366, 768), (800, 480)]
FRAME_SECONDS = 0.1
THROB_CYCLE_SECONDS = 1.6
THROB_LEVELS = 8
DIMMEST_LEVEL = 0
BRIGHTEST_LEVEL = THROB_LEVELS - 1
# The spec's radius, in native pixels, and how far from the backdrop the edge may be
RADIUS_NATIVE = 100
SEAM_TOLERANCE = 4
# The brightest level brightens the floor under the firefly by at least this much
CENTER_GAIN = 30
MAGENTA = (255, 0, 255)
# Frames run in the on-and-off comparison, walking and flying
COMPARED_FRAMES = 40


def hold(*scancodes: int) -> None:
    """Make the frame's polled input hold exactly these keys."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(scancodes),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


def scene_on(size: tuple[int, int], *, floor_light_option: str | None = None) -> mascot_demo.Game:
    """Return the demo's scene on a window, with the option given (None: left to its default).

    Returns:
        The scene.

    """
    set_display_mode(size=size)
    hold()
    options = {} if floor_light_option is None else {'forest_floor_light': floor_light_option}
    return mascot_demo.Game(options=options)


@pytest.fixture
def scene() -> mascot_demo.Game:
    """Return the demo's scene on its default window, the floor light on by default.

    Returns:
        The scene.

    """
    return scene_on(DEMO_DISPLAY_SIZE)


def seconds_of_level(level: int) -> float:
    """Return a time in the middle of a throb level's band, on the cycle's rising half.

    Returns:
        The seconds.

    """
    pulse = (level + 0.5) / THROB_LEVELS
    return math.acos(1 - 2 * pulse) / (2 * math.pi) * THROB_CYCLE_SECONDS


def light_at_level(scene: mascot_demo.Game, mocker: MockerFixture, *, level: int) -> None:
    """Run a frame at a throb level: logic, update and the lighting step."""
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=seconds_of_level(level))
    scene.dt_tick(FRAME_SECONDS)
    scene.update()
    scene.light_sprites()


def render(scene: mascot_demo.Game) -> pygame.Surface:
    """Place the world sprites from the camera and render the whole scene.

    Returns:
        The screen.

    """
    assert scene.screen is not None
    position_world_sprites(
        sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
    )
    scene.all_sprites.repaint_rect(scene.screen.get_rect())
    scene.render(scene.screen)
    return scene.screen


def native_rgb(surface: pygame.Surface, *, scale: int) -> np.ndarray:
    """Return a scaled surface's native pixels' red, green and blue, (width, height, 3).

    Returns:
        The array.

    """
    return pygame.surfarray.array3d(surface)[::scale, ::scale].astype(np.int64)


def the_backdrop(scene: mascot_demo.Game) -> ForestPieceSprite:
    """Return the scene's backdrop.

    Returns:
        The backdrop.

    """
    (backdrop,) = [
        piece for piece in scene.forest_pieces if piece.forest_piece.layer is ForestLayer.BACKDROP
    ]
    return backdrop


def open_floor_point(scene: mascot_demo.Game) -> tuple[int, int]:
    """Return a screen point near the firefly where only the backdrop and the patch draw.

    The first, going out from just below the firefly, whose backdrop pixel is not black (the
    light only scales a color, so black stays black).

    Returns:
        The point.

    Raises:
        AssertionError: If there is none within 12 native pixels.

    """
    backdrop = the_backdrop(scene)
    others = [
        sprite
        for sprite in scene.all_sprites
        if sprite is not backdrop and not isinstance(sprite, FloorLightPatch)
    ]
    scale = scene.owl_scale
    for step in range(3, 13):
        point = (
            round(scene.firefly.body.world_x),
            round(scene.firefly.body.world_y + step * scale),
        )
        pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
        if sum(pixel[:3]) and not any(sprite.rect.collidepoint(point) for sprite in others):
            return point
    message = 'no open, colored floor pixel below the firefly'
    raise AssertionError(message)


def the_patch(scene: mascot_demo.Game) -> FloorLightPatch:
    """Return the scene's floor light, which must be on.

    Returns:
        The patch.

    """
    assert scene.floor_light is not None
    return scene.floor_light


def circle_masks(patch: FloorLightPatch, scene: mascot_demo.Game) -> tuple[np.ndarray, np.ndarray]:
    """Return the patch's pixels (not the key) and its circle's border, in native pixels.

    The border is the circle's outermost ring (the last native pixel and a half inside the
    radius); the cut's sides where it reaches the backdrop's own edge are not border, as no
    backdrop lies beside them.

    Returns:
        The patch's pixels and the border, (width, height) booleans.

    """
    scale = patch.scale
    unlit = native_rgb(patch.unlit_frame_surface(), scale=scale)
    inside = np.any(unlit != np.array(MAGENTA), axis=2)
    center_x = (scene.firefly.body.world_x - patch.world_x) / scale
    center_y = (scene.firefly.body.world_y - patch.world_y) / scale
    columns, rows = np.meshgrid(
        np.arange(inside.shape[0]) + 0.5, np.arange(inside.shape[1]) + 0.5, indexing='ij'
    )
    distance = np.hypot(columns - center_x, rows - center_y)
    return inside, inside & (distance > RADIUS_NATIVE - 1.5)


@pytest.fixture(params=WINDOW_SIZES, ids=[f'{width}x{height}' for width, height in WINDOW_SIZES])
def scene_on_each_window(request: pytest.FixtureRequest) -> mascot_demo.Game:
    """Return the demo's scene on each window size.

    The display is set in a fixture, so the test display rule shows its canvas on the new
    display before the test body.

    Returns:
        The scene.

    """
    return scene_on(request.param)


def test_the_floor_light_is_cut_from_the_backdrop_the_scene_draws(
    scene_on_each_window: mascot_demo.Game,
) -> None:
    """Its pixels are the backdrop's at the same place, at every window size.

    A circle of 100 native pixels around the firefly, the rest of its square the transparency key.
    """
    scene = scene_on_each_window
    patch = the_patch(scene)
    backdrop = the_backdrop(scene)
    scale = patch.scale
    offset_x = round((patch.world_x - backdrop.world_x) / scale)
    offset_y = round((patch.world_y - backdrop.world_y) / scale)
    patch_pixels = native_rgb(patch.unlit_frame_surface(), scale=scale)
    backdrop_pixels = native_rgb(backdrop.unlit_frame_surface(), scale=scale)
    width, height = patch_pixels.shape[:2]
    under = backdrop_pixels[offset_x : offset_x + width, offset_y : offset_y + height]
    inside, _ = circle_masks(patch, scene)

    assert (patch.world_x - backdrop.world_x) % scale == 0
    assert (patch.world_y - backdrop.world_y) % scale == 0
    assert np.array_equal(patch_pixels[inside], under[inside])
    assert (patch_pixels[~inside] == np.array(MAGENTA)).all()
    assert patch.scale == scene.owl_scale
    assert max(width, height) <= 2 * RADIUS_NATIVE + 1
    # The circle is whole where the backdrop's art reaches: it spans 200 native pixels across
    assert inside.sum(axis=0).max() >= 2 * RADIUS_NATIVE - 1


@pytest.mark.parametrize('level', [DIMMEST_LEVEL, BRIGHTEST_LEVEL], ids=['dimmest', 'brightest'])
def test_the_floor_light_has_no_seam(
    scene: mascot_demo.Game, mocker: MockerFixture, level: int
) -> None:
    """Lit, its border is within 4 levels of the unlit backdrop beside it, at both ends."""
    light_at_level(scene, mocker, level=level)
    patch = the_patch(scene)
    lit = native_rgb(patch.image, scale=patch.scale)
    unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
    _, border = circle_masks(patch, scene)

    assert patch.lighting is not None
    assert border.sum() > 2 * math.pi * RADIUS_NATIVE / 2
    assert np.abs(lit - unlit)[border].max() <= SEAM_TOLERANCE


def test_the_floor_light_is_brighter_at_its_center_at_the_brightest_level(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """Under the firefly the floor gains at least 30 levels at the brightest level, less dim."""
    gains = {}
    for level in (DIMMEST_LEVEL, BRIGHTEST_LEVEL):
        light_at_level(scene, mocker, level=level)
        patch = the_patch(scene)
        lit = native_rgb(patch.image, scale=patch.scale)
        unlit = native_rgb(patch.unlit_frame_surface(), scale=patch.scale)
        gains[level] = int((lit - unlit).max())
        # The light only adds
        assert (lit >= unlit).all()

    assert gains[BRIGHTEST_LEVEL] >= CENTER_GAIN
    assert gains[DIMMEST_LEVEL] < gains[BRIGHTEST_LEVEL]


@pytest.mark.draws_frames
def test_on_the_floor_light_is_drawn_over_the_backdrop_below_what_stands_on_it(
    scene: mascot_demo.Game, mocker: MockerFixture
) -> None:
    """It is drawn above the backdrop and below the far trunks and floor pieces, lit.

    On screen, the floor beside the firefly is the patch's lit pixel, brighter than the backdrop's.
    """
    light_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
    patch = the_patch(scene)
    layers = scene.all_sprites
    backdrop = the_backdrop(scene)
    standing = [
        piece
        for piece in scene.forest_pieces
        if piece.forest_piece.layer in {ForestLayer.FAR, ForestLayer.FLOOR, ForestLayer.MIDDLE}
    ]

    assert layers.get_layer_of_sprite(patch) == FLOOR_LIGHT_LAYER
    assert layers.get_layer_of_sprite(backdrop) < FLOOR_LIGHT_LAYER
    assert all(layers.get_layer_of_sprite(piece) > FLOOR_LIGHT_LAYER for piece in standing)
    screen = render(scene)
    point = open_floor_point(scene)
    patch_pixel = patch.image.get_at((point[0] - patch.rect.x, point[1] - patch.rect.y))
    backdrop_pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
    assert screen.get_at(point)[:3] == patch_pixel[:3]
    assert sum(patch_pixel[:3]) > sum(backdrop_pixel[:3])


@pytest.mark.draws_frames
def test_off_there_is_no_floor_light_and_the_floor_is_the_backdrop(mocker: MockerFixture) -> None:
    """``--forest-floor-light off``: no patch sprite, and the floor is drawn as the backdrop."""
    scene = scene_on(DEMO_DISPLAY_SIZE, floor_light_option='off')
    light_at_level(scene, mocker, level=BRIGHTEST_LEVEL)
    backdrop = the_backdrop(scene)

    assert scene.floor_light is None
    assert not any(isinstance(sprite, FloorLightPatch) for sprite in scene.all_sprites)
    screen = render(scene)
    point = open_floor_point(scene)
    backdrop_pixel = backdrop.image.get_at((point[0] - backdrop.rect.x, point[1] - backdrop.rect.y))
    assert screen.get_at(point)[:3] == backdrop_pixel[:3]
    assert backdrop.lighting is None


def test_the_f_key_turns_the_floor_light_off_and_on(scene: mascot_demo.Game) -> None:
    """F takes the patch out of the scene, F again cuts a new one and puts it back, lit."""
    event = HashableEvent(pygame.KEYDOWN, key=0, mod=0, unicode='', scancode=pygame.KSCAN_F)
    first = the_patch(scene)

    scene.on_key_down_event(event)

    assert scene.floor_light is None
    assert scene.floor_light_on is False
    assert first not in scene.all_sprites

    scene.on_key_down_event(event)

    second = the_patch(scene)
    assert scene.floor_light_on is True
    assert second in scene.all_sprites
    assert scene.all_sprites.get_layer_of_sprite(second) == FLOOR_LIGHT_LAYER
    assert scene.lighting.is_lit(sprite=second)


def test_the_floor_light_is_lit_under_either_policy(scene: mascot_demo.Game) -> None:
    """Included in the lighting, so the opt-in policy (mode A) lights it too; no lights, none."""
    patch = the_patch(scene)

    scene.apply_lighting(policy=LitPolicy.OPT_IN, lights_on=True)
    assert scene.lighting.is_lit(sprite=patch)
    scene.apply_lighting(policy=LitPolicy.ALL_ANIMATED, lights_on=True)
    assert scene.lighting.is_lit(sprite=patch)
    scene.apply_lighting(policy=LitPolicy.ALL_ANIMATED, lights_on=False)
    assert not scene.lighting.is_lit(sprite=patch)


def test_the_option_takes_on_or_off_defaults_to_on_and_says_graphics_only() -> None:
    """``--forest-floor-light`` is on or off, on by default; its help says it never changes play."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).forest_floor_light == 'on'
    assert parser.parse_args(['--forest-floor-light', 'off']).forest_floor_light == 'off'
    with pytest.raises(SystemExit):
        parser.parse_args(['--forest-floor-light', 'dim'])
    help_text = ' '.join(parser.format_help().split())
    assert '--forest-floor-light {on,off}' in help_text
    assert 'Graphics only: turning it off changes how the floor looks and the cost' in help_text
    assert 'never the game' in help_text


@pytest.mark.draws_frames
def test_the_floor_light_changes_only_pixels(mocker: MockerFixture) -> None:
    """The same served frames, on and off: every other sprite's record is the same; pixels differ.

    The recording's frame sample (rect, visibility, draw order) of each sprite but the patch is
    identical frame for frame, walking, flying and through the throb; the on run's only extra
    record is the patch's own, which never moves.
    """
    frame_clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)
    records = {}
    screens = {}
    for option in ('on', 'off'):
        scene = scene_on(DEMO_DISPLAY_SIZE, floor_light_option=option)
        ids = StableSpriteIds()
        frames = []
        for frame_number in range(COMPARED_FRAMES):
            frame_clock.return_value = frame_number * FRAME_SECONDS
            hold(pygame.KSCAN_LEFT, *([pygame.KSCAN_SPACE] if frame_number % 2 else []))
            scene.dt_tick(FRAME_SECONDS)
            scene.update()
            scene.light_sprites()
            assert scene.screen is not None
            position_world_sprites(
                sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
            )
            frames.append(
                sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=ids)
            )
        records[option] = frames
        screens[option] = pygame.surfarray.array3d(render(scene)).copy()

    def without_the_patch(frame: dict) -> list[dict]:
        return [sprite for sprite in frame['sprites'] if not sprite['id'].startswith('Floor')]

    for on_frame, off_frame in zip(records['on'], records['off'], strict=True):
        assert without_the_patch(on_frame) == off_frame['sprites']
        (patch_record,) = [
            sprite for sprite in on_frame['sprites'] if sprite['id'].startswith('Floor')
        ]
        assert patch_record == {
            'id': 'FloorLightPatch#0',
            'rect': records['on'][0]['sprites'][1]['rect'],
            'visible': True,
        }
    assert not np.array_equal(screens['on'], screens['off'])


def test_a_floor_light_cut_keeps_the_circle_and_keys_the_rest() -> None:
    """A cut of a small art: the pixels within the radius of the center, the square clipped."""
    text = 'header\npixels = """\nabcde\nfghij\nklmno\npqrst\n"""\nfooter'

    cut, left, top = floor_light.floor_light_text(
        text=text, center_column=1.5, center_row=1.5, radius=1.2
    )

    assert (left, top) == (0, 0)
    assert cut == 'header\npixels = """\n█b█\nfgh\n█l█\n"""\nfooter'
