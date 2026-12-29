"""Test the forest's lamps (mascot_demo.lamps) and the option choosing how their light combines.

The spec (the owner, 2026-11-25: "Make all 3 of these options with feature flags so I can see how
they all interact"; kept in the forest demo for good, the same day):

- Three lamps stand on the clearing floor near the owl: a candle (one lit pixel at ``D``), a lamp
  (a 3x3 bulb, all ``D``) and the ember (5x5, a ``D`` core in a ring of four ``4``). Each one's
  cast-light grid is its frame's size, kept in the demo's code.
- Each lamp's emitters (``mascot_demo.light_combine``) become ``PointLight``s in world
  coordinates, following the sprite, with today's inverse-square falloff. The firefly's own
  light is unchanged and comes first.
- ``--light-combine per-pixel|per-patch|patch-average`` (default ``per-patch``) chooses the way of
  combining at start, and the C key cycles it; a label above the lighting mode's names it.
- Presentation (the lighting master plan's 5.8b): the choice changes pixels only. The same
  served frames give every sprite the same record (rect, visibility, id, draw order) in every
  choice. Off (no lights) has none of the lamps' lights either.
"""

from __future__ import annotations

import argparse
import contextlib
import tomllib
from typing import TYPE_CHECKING

import numpy as np
import pygame
import pytest

import mascot_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.exit_codes import ExitCode
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.lighting.lights import LightSteps
from glitchygames.randomness import reset_streams
from glitchygames.replay.tools.registry import add_game_flags, tool_flags
from glitchygames.tracing import StableSpriteIds, sample_scene_frame
from glitchygames.world import position_world_sprites
from mascot_demo.firefly import CLEARING_NATIVE, firefly_point_light, throb_levels_now
from mascot_demo.forest import FIXED_LAYER_OF, ForestLayer, native_to_world
from mascot_demo.lamps import (
    LAMP_LIGHT_COLOR,
    LAMPS,
    ForestLamp,
    LampDesign,
    LampGridError,
    lamp_point_lights,
    lamp_sprite_text,
)
from mascot_demo.light_combine import LightCombine
from mascot_demo.lighting_modes import ForestLighting
from tests.running_game_support import GameStart, running_game_from

if TYPE_CHECKING:
    from collections.abc import Generator

    from tests.running_game_support import RunningGame

DEMO_DISPLAY_SIZE = (1728, 972)
FRAME_SECONDS = 0.1
THROB_CYCLE_SECONDS = 1.6
CHOICES = ('per-pixel', 'per-patch', 'patch-average')
# The labels, as the demo words them
LABELS = {
    'per-pixel': 'lamps: per pixel, each lit pixel a light',
    'per-patch': 'lamps: per patch, its brightest glyph',
    'patch-average': 'lamps: patch average, mean times size',
}
# The lights each choice gives the scene: the firefly's one, then the candle's, the lamp's and
# the ember's (per pixel: 1, 9 and 5 lit pixels; per patch and patch average: one patch each)
LIGHT_COUNTS = {'per-pixel': 1 + 1 + 9 + 5, 'per-patch': 1 + 3, 'patch-average': 1 + 3}
# The night ambient under every light
AMBIENT_INTENSITY = 2 / 32
# Level D at the forest's brightness scale of 2.0
D_BRIGHTNESS = 13 / 15 * 2.0
# The lights' height and minimum distance in native pixels, as the module documents them
LIGHT_HEIGHT_NATIVE = 8
LIGHT_MINIMUM_DISTANCE_NATIVE = 4
# The floor light's reach around the fireflies' clearing, inside which every lamp stands
FLOOR_LIGHT_RADIUS_NATIVE = 100
# The master seed every scene's streams are reset to
TEST_SEED = 20261125
# Frames run in the choices' comparison, walking and flying
COMPARED_FRAMES = 30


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


@pytest.fixture(autouse=True)
def display() -> None:
    """Open the demo's default window before the test body (the display rule's canvas first)."""
    set_display_mode(size=DEMO_DISPLAY_SIZE)


def scene_on(
    *, combine: str | None = None, mode: str | None = None, fireflies: int | None = 1
) -> mascot_demo.Game:
    """Return the demo's scene with the options given (None: the default), its streams seeded.

    One firefly unless told otherwise, so the scene's lights are its one and the lamps'.

    Returns:
        The scene.

    """
    hold()
    reset_streams(seed=TEST_SEED)
    # Flying, so the presentation knobs are compared with the fireflies in flight
    options: dict[str, object] = {'firefly_flight': True}
    if fireflies is not None:
        options['fireflies'] = fireflies
    if combine is not None:
        options['light_combine'] = combine
    if mode is not None:
        options['forest_lighting'] = mode
    return mascot_demo.Game(options=options)


@contextlib.contextmanager
def running_on(
    *, combine: str | None = None, mode: str | None = None
) -> Generator[tuple[RunningGame, mascot_demo.Game]]:
    """Run the demo on its default window with the options given (None: the default).

    One firefly, flying, its streams seeded, as ``scene_on`` makes the scene; everything asked
    for as a player asks (``--resolution``, ``--fireflies``, ``--firefly-flight``,
    ``--light-combine``, ``--forest-lighting``). A frame takes no game time unless the test
    runs it with ``run_frame_taking``.

    Yields:
        The running game and the demo's scene.

    """
    width, height = DEMO_DISPLAY_SIZE
    arguments = ['--resolution', f'{width}x{height}', '--fireflies', '1', '--firefly-flight']
    if combine is not None:
        arguments.extend(['--light-combine', combine])
    if mode is not None:
        arguments.extend(['--forest-lighting', mode])
    start = GameStart(random_seed=TEST_SEED, extra_arguments=tuple(arguments))
    with running_game_from(scene_class=mascot_demo.Game, start=start) as (game, scene):
        # The window asked for, checked: a case named for one window must never run on another
        assert (scene.screen_width, scene.screen_height) == (width, height)
        yield game, scene


def frame(scene: mascot_demo.Game) -> None:
    """Run a frame: logic, update and the lighting step."""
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


def lamp_named(scene: mascot_demo.Game, name: str) -> ForestLamp:
    """Return the scene's lamp of one name.

    Returns:
        The lamp.

    """
    (lamp,) = [lamp for lamp in scene.lamps if lamp.design.name == name]
    return lamp


def test_the_three_lamps_and_their_light_grids() -> None:
    """The candle, the lamp and the ember, each grid its frame's size, with the brief's glyphs."""
    designs = {design.name: design for design in LAMPS}

    assert list(designs) == ['candle', 'lamp', 'ember']
    for design in LAMPS:
        rows = design.light.split('\n')
        assert len(rows) == len(design.pixels)
        assert all(len(row) == len(design.pixels[0]) for row in rows)
    assert designs['candle'].light.count('D') == 1
    assert designs['candle'].light.replace('D', '').replace('\n', '') == '█' * (3 * 5 - 1)
    assert designs['lamp'].light.split('\n')[1:4] == ['█DDD█'] * 3
    assert designs['lamp'].light.count('D') == 9
    assert designs['ember'].pixels == ('██o██', '█oyo█', 'oyWyo', '█oyo█', '██o██')
    assert designs['ember'].light == '█████\n██4██\n█4D4█\n██4██\n█████'


def test_a_light_grid_not_the_frames_size_is_refused() -> None:
    """A grid a row short, or an empty one, is not the frame's size: the lamp is refused."""
    candle = LAMPS[0]
    for light in ('█D█\n███\n███\n███', ''):
        design = candle.model_copy(update={'light': light})
        with pytest.raises(LampGridError, match='not the size of its frame'):
            lamp_sprite_text(design=design)


def test_an_art_glyph_with_no_color_is_refused() -> None:
    """A pixel whose glyph has no color names the glyph."""
    design = LampDesign(
        name='odd',
        pixels=('█q█',),
        colors=(('f', (255, 200, 64)),),
        light='█D█',
        glowing=('f',),
        native_x=0,
        native_y=0,
    )
    with pytest.raises(LampGridError, match='no color for q'):
        lamp_sprite_text(design=design)


def test_a_lamp_with_quotes_and_backslashes_in_its_name_and_glyphs_writes_valid_toml() -> None:
    """The lamp's name and each glyph go through the shared TOML escaping, whatever they hold.

    Test gap closed: the writer built ``name = "{name}"`` and ``[colors."{glyph}"]`` by hand.
    """
    design = LampDesign(
        name='a"b\\c',
        pixels=('"\\',),
        colors=(('"', (1, 2, 3)), ('\\', (4, 5, 6))),
        light='DD',
        glowing=('"',),
        native_x=0,
        native_y=0,
    )

    document = tomllib.loads(lamp_sprite_text(design=design))

    assert document['sprite']['name'] == 'a"b\\c'
    assert document['colors']['"'] == {'red': 1, 'green': 2, 'blue': 3}
    assert document['colors']['\\'] == {'red': 4, 'green': 5, 'blue': 6}


def test_the_lamps_stand_on_their_bases_on_the_floor_layer() -> None:
    """Each lamp's frame is centered on its base, on the floor layer, inside the floor light.

    Inside: its base is within the floor light's reach of the clearing the fireflies fly in.

    Drawn at the owl's scale, the art as designed (its transparency key transparent).
    """
    scene = scene_on()
    window_size = (scene.screen_width, scene.screen_height)
    clearing_left, clearing_top, clearing_right, clearing_bottom = CLEARING_NATIVE
    for lamp in scene.lamps:
        design = lamp.design
        base_x, base_y = native_to_world(
            native_x=design.native_x,
            native_y=design.native_y,
            scale=scene.owl_scale,
            window_size=window_size,
        )
        assert lamp.rect.size == (
            len(design.pixels[0]) * scene.owl_scale,
            len(design.pixels) * scene.owl_scale,
        )
        assert lamp.world_x + lamp.rect.width / 2 == pytest.approx(base_x, abs=scene.owl_scale)
        assert lamp.world_y + lamp.rect.height == base_y
        assert scene.all_sprites.get_layer_of_sprite(lamp) == FIXED_LAYER_OF[ForestLayer.FLOOR]
        distance = np.hypot(
            max(clearing_left - design.native_x, 0, design.native_x - clearing_right),
            max(clearing_top - design.native_y, 0, design.native_y - clearing_bottom),
        )
        assert distance < FLOOR_LIGHT_RADIUS_NATIVE


@pytest.mark.parametrize('combine', CHOICES)
def test_each_choice_gives_the_scene_its_lights(combine: str) -> None:
    """The firefly's light first, unchanged, then each lamp's: 16 per pixel, 4 otherwise."""
    scene = scene_on(combine=combine)
    frame(scene)
    lights = scene.lighting.lights

    assert lights is not None
    assert len(lights.points) == LIGHT_COUNTS[combine]
    (level,) = throb_levels_now(fireflies=scene.fireflies)
    assert lights.points[0] == firefly_point_light(firefly=scene.firefly, level=level)
    assert lights.ambient.intensity == AMBIENT_INTENSITY
    assert lights.steps == LightSteps()
    assert lights.directionals == ()
    for light in lights.points[1:]:
        assert light.color == LAMP_LIGHT_COLOR
        assert light.height == LIGHT_HEIGHT_NATIVE * scene.owl_scale
        assert light.minimum_distance == LIGHT_MINIMUM_DISTANCE_NATIVE * scene.owl_scale


def test_the_lamps_lights_stand_where_their_lit_pixels_are() -> None:
    """In world pixels: the lamp's top-left plus each emitter's native position times the scale.

    The lamp's bulb per patch is one light at its center (2.5, 2.5) at D; per pixel, nine at
    D, one per bulb pixel; patch average one at 9 times D.
    """
    scene = scene_on()
    lamp = lamp_named(scene, 'lamp')
    scale = scene.owl_scale

    (per_patch,) = lamp_point_lights(lamps=[lamp], combine=LightCombine.PER_PATCH)
    assert (per_patch.world_x, per_patch.world_y) == (
        lamp.world_x + 2.5 * scale,
        lamp.world_y + 2.5 * scale,
    )
    assert per_patch.intensity == pytest.approx(D_BRIGHTNESS)
    per_pixel = lamp_point_lights(lamps=[lamp], combine=LightCombine.PER_PIXEL)
    assert sorted((light.world_x, light.world_y) for light in per_pixel) == sorted(
        (lamp.world_x + (column + 0.5) * scale, lamp.world_y + (row + 0.5) * scale)
        for row in (1, 2, 3)
        for column in (1, 2, 3)
    )
    assert all(light.intensity == pytest.approx(D_BRIGHTNESS) for light in per_pixel)
    (average,) = lamp_point_lights(lamps=[lamp], combine=LightCombine.PATCH_AVERAGE)
    assert average.intensity == pytest.approx(9 * D_BRIGHTNESS)


def test_the_lights_follow_a_lamp_that_moves() -> None:
    """The same set while nothing moves; a moved lamp's lights move with it, the rest stay."""
    scene = scene_on(combine='per-patch')
    first = scene.scene_light_set(levels=(0,))
    assert scene.scene_light_set(levels=(0,)) is first

    candle = lamp_named(scene, 'candle')
    candle.world_x += 3 * scene.owl_scale
    moved = scene.scene_light_set(levels=(0,))

    assert moved is not first
    assert moved.points[1].world_x == first.points[1].world_x + 3 * scene.owl_scale
    assert moved.points[0] == first.points[0]
    assert moved.points[2:] == first.points[2:]


def test_the_lights_follow_the_firefly_that_moves() -> None:
    """A moved firefly gives a new set with its light where it is now."""
    scene = scene_on()
    first = scene.scene_light_set(levels=(0,))
    scene.firefly.body.world_x += scene.owl_scale

    moved = scene.scene_light_set(levels=(0,))

    assert moved is not first
    assert moved.points[0].world_x == scene.firefly.body.world_x


@pytest.mark.draws_frames
def test_c_cycles_the_choices_and_applies_each_at_once() -> None:
    """From per-pixel, C gives per-patch, patch-average, then per-pixel; the lights follow at once.

    The label names each choice on the press, in the press's own frame, before any later frame's
    logic. Its release changes nothing.
    """
    with running_on(combine='per-pixel') as (game, scene):

        def shown() -> tuple[str, int, str]:
            lights = scene.lighting.lights
            assert lights is not None
            return scene.light_combine.value, len(lights.points), scene.light_combine_label.text

        records = [shown()]
        for _ in range(4):
            game.key_down(pygame.K_c)
            records.append(shown())
            game.key_up(pygame.K_c)
            assert shown() == records[-1]

    seen = [choice for choice, _, _ in records[:4]]
    assert seen == [*CHOICES, 'per-pixel']
    assert [count for _, count, _ in records[:4]] == [LIGHT_COUNTS[choice] for choice in seen]
    assert [label for _, _, label in records[:4]] == [LABELS[choice] for choice in seen]
    assert records[4][0] == 'per-patch'


@pytest.mark.draws_frames
@pytest.mark.parametrize('combine', CHOICES)
def test_off_has_none_of_the_lamps_lights(combine: str) -> None:
    """Lighting mode Off has no lights at all, whichever way the lamps' would combine.

    C reaches the scene and changes the choice, so no lights is what Off does with it.
    """
    with running_on(combine=combine, mode='off') as (game, scene):
        game.run_frame_taking(FRAME_SECONDS)

        assert scene.lighting.lights is None
        game.key_down(pygame.K_c)
        assert scene.light_combine is LightCombine(combine).next()
        game.key_up(pygame.K_c)
        game.run_frame_taking(FRAME_SECONDS)
        assert scene.light_combine is LightCombine(combine).next()
        assert scene.lighting.lights is None
        assert all(lamp.lighting is None for lamp in scene.lamps)


@pytest.mark.parametrize('mode', ['a', 'b'])
def test_the_lamps_are_lit_and_their_glowing_pixels_show_as_drawn(mode: str) -> None:
    """In A and B each lamp is lit; its flame, bulb or ember pixels keep their stored colors."""
    scene = scene_on(mode=mode)
    frame(scene)
    scale = scene.owl_scale
    glowing_pixels = {'candle': (1, 0), 'lamp': (2, 2), 'ember': (2, 2)}

    for lamp in scene.lamps:
        assert lamp.lighting is not None, lamp.design.name
        column, row = glowing_pixels[lamp.design.name]
        at = (column * scale + scale // 2, row * scale + scale // 2)
        assert lamp.image.get_at(at)[:3] == lamp.unlit_frame_surface().get_at(at)[:3]


@pytest.mark.draws_frames
def test_tab_keeps_the_choice() -> None:
    """The next owl comes in under the same way of combining, its lights unchanged.

    The press's frame takes no game time, so its logic keeps the scene's light set (one is kept
    per throb levels and choice) and the set read before the press is the one Tab must leave.
    Tab's release changes nothing.
    """
    with running_on(combine='patch-average') as (game, scene):
        before = scene.lighting.lights
        assert before is not None
        game.key_down(pygame.K_TAB)

        assert scene.active_owl.name == 'Grimwire'
        assert scene.light_combine is LightCombine.PATCH_AVERAGE
        assert scene.lighting.lights is before
        game.key_up(pygame.K_TAB)
        assert scene.active_owl.name == 'Grimwire'
        assert scene.light_combine is LightCombine.PATCH_AVERAGE


@pytest.mark.parametrize('combine', CHOICES)
def test_the_option_sets_the_starting_choice(combine: str) -> None:
    """``--light-combine`` parses each choice, and a scene given it starts in that choice."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args(['--light-combine', combine]).light_combine == combine
    scene = scene_on(combine=combine)
    assert scene.light_combine is LightCombine(combine)
    assert scene.light_combine_label.text == LABELS[combine]


def test_the_option_defaults_to_per_patch() -> None:
    """With no option, the parser and the scene start per patch; the help says graphics only."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    assert parser.parse_args([]).light_combine == 'per-patch'
    assert scene_on().light_combine is LightCombine.PER_PATCH
    help_text = ' '.join(parser.format_help().split())
    assert '--light-combine {per-pixel,per-patch,patch-average}' in help_text
    assert 'Graphics only' in help_text
    assert '(default: per-patch)' in help_text


def test_an_unknown_choice_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """``--light-combine average``: argparse refuses it, with its usage error's status."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    with pytest.raises(SystemExit) as exit_information:
        parser.parse_args(['--light-combine', 'average'])

    assert exit_information.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert "invalid choice: 'average'" in capsys.readouterr().err


def test_the_option_clashes_with_no_tool_option() -> None:
    """No tool or tool option has the flag, and the game's parser builds with every tool flag."""
    parser = argparse.ArgumentParser()
    mascot_demo.Game.args(parser)

    add_game_flags(parser=parser)

    assert '--light-combine' not in tool_flags()
    assert '--light-combine' in parser.format_help()


@pytest.mark.draws_frames
def test_the_label_names_the_choice_above_the_lighting_label() -> None:
    """One rect for every choice, right-aligned with the lighting label just above it.

    Clear of the help lines and of the lighting label, on the text layer.
    """
    with running_on(combine='per-pixel') as (game, scene):
        label = scene.light_combine_label
        rects = []
        for _ in CHOICES:
            assert scene.font.size(label.text)[0] <= label.rect.width
            rects.append(label.rect.copy())
            game.press_key(pygame.K_c)

        assert all(rect == rects[0] for rect in rects)
        lighting_rect = scene.lighting_label.rect
        assert rects[0].right == lighting_rect.right
        assert rects[0].bottom <= lighting_rect.top
        assert lighting_rect.top - rects[0].bottom <= scene.owl_scale
        assert pygame.Rect((0, 0), DEMO_DISPLAY_SIZE).contains(rects[0])
        assert all(not rects[0].colliderect(line.rect) for line in scene.legend_lines)
        assert scene.all_sprites.get_layer_of_sprite(
            label
        ) == scene.all_sprites.get_layer_of_sprite(scene.lighting_label)


def test_the_legend_names_the_key() -> None:
    """The help lines tell the player C switches the lamps."""
    scene = scene_on()

    assert any('C: lamps' in line.text for line in scene.legend_lines)


@pytest.mark.draws_frames
def test_the_choices_change_only_pixels() -> None:
    """The same served frames in each choice: every sprite's record is the same; pixels differ.

    The recording's frame sample (id, rect, visibility, draw order) of every sprite, the labels
    included, is identical frame for frame, walking, flying and through the throb; only the
    screens differ, each choice from each other.
    """
    records = {}
    screens = {}
    for combine in CHOICES:
        scene = scene_on(combine=combine, mode=ForestLighting.B.value, fireflies=None)
        ids = StableSpriteIds()
        frames = []
        for frame_number in range(COMPARED_FRAMES):
            hold(pygame.KSCAN_LEFT, *([pygame.KSCAN_SPACE] if frame_number % 2 else []))
            frame(scene)
            assert scene.screen is not None
            position_world_sprites(
                sprites=scene.all_sprites, camera=scene.camera, screen_size=scene.screen.get_size()
            )
            frames.append(
                sample_scene_frame(frame_number=frame_number, scene=scene, sprite_ids=ids)
            )
        records[combine] = frames
        screens[combine] = pygame.surfarray.array3d(render(scene)).copy()

    assert records['per-pixel'] == records['per-patch'] == records['patch-average']
    assert not np.array_equal(screens['per-pixel'], screens['per-patch'])
    assert not np.array_equal(screens['per-patch'], screens['patch-average'])
    assert not np.array_equal(screens['per-pixel'], screens['patch-average'])
