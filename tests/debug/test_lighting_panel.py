"""Tests for the debug overlay's Lighting panel (lighting core plan, Task 10), on pixels and text.

The panel shows, for the lit sprite under the mouse (or the first lit sprite), a strip of its stage
pictures (albedo, regions, height, normals, each light's share, the lit frame) scaled up by a whole
number, the parameters it is lit with and the layer that set each, and the lighting step's figures
(its time, the sprites lit, relights, and each cache's hits, misses and size).
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.camera import Camera2D
from glitchygames.debug.overlay import DebugOverlay, DebugPanel, load_debug_font
from glitchygames.debug.panels import (
    HUD_MARGIN,
    LIGHTING_PICTURE_BACKGROUND,
    LIGHTING_STRIP_GAP,
    LIGHTING_STRIP_TOP,
    LIGHTING_TEXT_MAXIMUM_CHARACTERS,
    RENDERED_TEXT_SLOT,
    DebugFrameInfo,
    draw_lighting_panel,
    lighting_picture_scale,
)
from glitchygames.engine_context import current_context
from glitchygames.lighting.lights import AmbientLight, LightSet, PointLight
from glitchygames.lighting.parameters import ParameterLayer
from glitchygames.lighting.scene import LitPolicy
from glitchygames.scenes import Scene
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.frame import SpriteFrame

if TYPE_CHECKING:
    from collections.abc import Iterator

# An asymmetric sprite, so a light on one side is told from the other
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
# A point light between the two lamps, so each is lit from a different side
BETWEEN_THE_LAMPS = LightSet(
    ambient=AmbientLight(intensity=0.3),
    points=(PointLight(world_x=60.0, world_y=304.0, height=8.0, intensity=1.5),),
)
FIRST_LAMP_POSITION = (20, 300)
SECOND_LAMP_POSITION = (90, 300)
# Frames run in each of the two runs of the drawn-output test
LIT_FRAME_COUNT = 6


def lamp(*, scene: Scene, position: tuple[int, int]) -> AnimatedSprite:
    """Load the lamp into the scene's group at a screen position.

    Returns:
        The sprite.

    """
    sprite = AnimatedSprite()
    sprite.load_text(text=LAMP_TEXT, source_name='lamp.toml')
    sprite.rect.topleft = position
    scene.all_sprites.add(sprite)
    return sprite


def lit_scene_with_two_lamps() -> tuple[Scene, AnimatedSprite, AnimatedSprite]:
    """Return a scene lit by a point light between two lamps, after its lighting step.

    Returns:
        The scene, the first lamp and the second.

    """
    scene = Scene()
    scene.lighting.lights = BETWEEN_THE_LAMPS
    first = lamp(scene=scene, position=FIRST_LAMP_POSITION)
    second = lamp(scene=scene, position=SECOND_LAMP_POSITION)
    scene.update()
    scene.light_sprites()
    return scene, first, second


def frame_info(*, mouse_position: tuple[int, int] | None) -> DebugFrameInfo:
    """Return the frame readings with the mouse where given.

    Returns:
        The readings.

    """
    return DebugFrameInfo(
        target_fps=60.0,
        audio=None,
        rumble_levels=(0.0, 0.0),
        screen_shake_offset=(0.0, 0.0),
        mouse_position=mouse_position,
    )


def rendered_text(mocker, *, overlay: DebugOverlay) -> list[str]:
    """Make the overlay's font record every line it renders.

    Returns:
        The list the rendered lines are appended to.

    """
    real_font = load_debug_font()
    rendered: list[str] = []
    spy = mocker.Mock()
    spy.render.side_effect = lambda text, *args, **kwargs: (
        rendered.append(text) or real_font.render(text, *args, **kwargs)
    )
    mocker.patch.object(DebugOverlay, 'font', new_callable=mocker.PropertyMock, return_value=spy)
    return rendered


def forget_rendered(rendered: list[str]) -> None:
    """Start recording again: empty the list and the overlay's cache of rendered lines.

    The overlay renders a line once and reuses it while it does not change, so a second draw of
    the same lines renders (and records) nothing unless the cache is emptied too.
    """
    rendered.clear()
    current_context().value(slot=RENDERED_TEXT_SLOT).clear()


def draw_panel(
    *, surface: pygame.Surface, scene: Scene, mouse_position: tuple[int, int] | None
) -> DebugOverlay:
    """Draw the Lighting panel of the scene onto the surface.

    Returns:
        The overlay that drew it.

    """
    overlay = DebugOverlay(visible=True)
    overlay.panel = DebugPanel.LIGHTING
    draw_lighting_panel(
        surface=surface,
        overlay=overlay,
        info=frame_info(mouse_position=mouse_position),
        scene=scene,
        screen_offset=(0, 0),
    )
    return overlay


@pytest.mark.draws_frames
def test_the_lighting_panel_shows_each_stage_of_the_sprite_under_the_mouse(mocker) -> None:
    """The strip is the stage pictures of the lamp under the mouse, each scaled by a whole number.

    In order: albedo, regions, height, normals, each light's share (the ambient, then the point),
    and the lit frame, side by side from the left margin, each on the picture background; the
    height, normals and shares with the sprite's alpha, so the magenta key around the sprite,
    lit, does not read as light. The
    second lamp is lit from its left and the first from its right, so their strips differ: the
    strip is the hovered lamp's.
    """
    # The panel prints the step's time: a still diagnostic clock, so every driver draws the same
    mocker.patch('glitchygames.lighting.scene.clock.measured_seconds', return_value=10.0)
    scene, _first, second = lit_scene_with_two_lamps()
    display = pygame.display.get_surface()
    assert display is not None
    display.fill((0, 0, 0))
    hover = (SECOND_LAMP_POSITION[0] + 2, SECOND_LAMP_POSITION[1] + 2)

    draw_panel(surface=display, scene=scene, mouse_position=hover)

    stages = second.lighting_stages()
    assert stages is not None
    # The maps opaque everywhere take the sprite's alpha, so nothing outside it reads as light
    alpha = stages.albedo.alpha.T

    def masked(picture: pygame.Surface) -> pygame.Surface:
        masked_picture = picture.copy()
        pygame.surfarray.pixels_alpha(masked_picture)[:] = alpha
        return masked_picture

    pictures = [
        stages.albedo.as_surface(),
        stages.regions.as_surface(),
        masked(stages.height.as_surface()),
        masked(stages.normals.as_surface()),
        *(masked(stages.contributions.as_surface(index)) for index in range(2)),
        stages.lit.surface,
    ]
    assert stages.contributions.labels == ('ambient', 'point 0')
    scale = lighting_picture_scale(
        picture_size=LAMP_SIZE, picture_count=len(pictures), surface_width=display.get_width()
    )
    assert scale > 1
    scaled_size = (LAMP_SIZE[0] * scale, LAMP_SIZE[1] * scale)
    left = HUD_MARGIN
    for picture in pictures:
        expected = pygame.Surface(scaled_size).convert(display)
        expected.fill(LIGHTING_PICTURE_BACKGROUND)
        expected.blit(pygame.transform.scale(picture, scaled_size), (0, 0))
        drawn = display.subsurface(pygame.Rect((left, LIGHTING_STRIP_TOP), scaled_size))
        assert pygame.image.tobytes(drawn, 'RGB') == pygame.image.tobytes(expected, 'RGB')
        left += scaled_size[0] + LIGHTING_STRIP_GAP


def run_lit_frames(
    mocker, *, measured_seconds: Iterator[float], draw_the_panel: bool
) -> list[tuple[bytes, ...]]:
    """Run frames of a lit scene, as SceneManager does, with the diagnostic clock given.

    Each frame moves the second lamp (so its light key changes and it relights), mirrors the
    first from the third frame on, runs the lighting step and renders the scene. With
    draw_the_panel, the Lighting panel is then drawn on a copy of the frame, as `_present_frame`
    draws the overlay on the presented frame and puts the clean one back.

    Returns:
        Per frame: the rendered frame's bytes, then each lamp's image bytes.

    """
    mocker.patch(
        'glitchygames.lighting.scene.clock.measured_seconds',
        side_effect=lambda: next(measured_seconds),
    )
    scene = Scene()
    scene.lighting.lights = BETWEEN_THE_LAMPS
    first = lamp(scene=scene, position=FIRST_LAMP_POSITION)
    second = lamp(scene=scene, position=SECOND_LAMP_POSITION)
    frame_surface = pygame.Surface((640, 480))
    overlay = DebugOverlay(visible=True)
    frames: list[tuple[bytes, ...]] = []
    for frame_index in range(LIT_FRAME_COUNT):
        second.rect.x += 7
        first.mirrored = frame_index >= 2
        scene.update()
        scene.light_sprites()
        scene.render(frame_surface)
        frames.append((
            pygame.image.tobytes(frame_surface, 'RGB'),
            pygame.image.tobytes(first.image, 'RGBA'),
            pygame.image.tobytes(second.image, 'RGBA'),
        ))
        if draw_the_panel:
            draw_lighting_panel(
                surface=frame_surface.copy(),
                overlay=overlay,
                info=frame_info(
                    mouse_position=(int(second.rect.left) + 1, int(second.rect.top) + 1)
                ),
                scene=scene,
                screen_offset=(0, 0),
            )
    return frames


def test_the_measured_step_time_never_reaches_what_is_drawn(mocker) -> None:
    """Gap: nothing pinned that the step's diagnostic time is debug output only (5.8b).

    Two runs of one lit scene, the diagnostic clock wildly different (jumping by powers of ten in
    one, standing still in the other), the panel drawn every frame in one and never in the
    other: every frame the scene renders, and every sprite's image, is the same in both.
    """
    jumping = (float(10 ** (index % 9)) for index in itertools.count())
    still = itertools.repeat(0.0)

    with_the_panel = run_lit_frames(mocker, measured_seconds=jumping, draw_the_panel=True)
    without_the_panel = run_lit_frames(mocker, measured_seconds=still, draw_the_panel=False)

    # The run really relights: the moving lamp's image changes from frame to frame
    assert len({frame[2] for frame in with_the_panel}) > 1
    for frame_index, (drawn, plain) in enumerate(
        zip(with_the_panel, without_the_panel, strict=True)
    ):
        assert drawn == plain, f'frame {frame_index} differs'


def test_without_the_mouse_on_a_lit_sprite_the_panel_shows_the_first(mocker) -> None:
    """The mouse off every lit sprite (or outside the window): the first lit sprite is shown.

    Below the figures (the strip and the parameters) the panel is then exactly the first lamp's
    as when the mouse is on it, and not the second's; the sprite line says which way it was found.
    """
    scene, first, second = lit_scene_with_two_lamps()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    def strip_and_parameters(*, mouse_position: tuple[int, int] | None) -> bytes:
        surface = pygame.Surface((640, 480))
        draw_lighting_panel(
            surface=surface,
            overlay=overlay,
            info=frame_info(mouse_position=mouse_position),
            scene=scene,
            screen_offset=(0, 0),
        )
        below_the_figures = pygame.Rect(0, LIGHTING_STRIP_TOP, 640, 480 - LIGHTING_STRIP_TOP)
        return pygame.image.tobytes(surface.subsurface(below_the_figures), 'RGB')

    off_the_lamps = strip_and_parameters(mouse_position=(600, 20))
    assert rendered[7].startswith('sprite: AnimatedSprite (first lit)')
    forget_rendered(rendered)
    no_mouse = strip_and_parameters(mouse_position=None)
    assert rendered[7].startswith('sprite: AnimatedSprite (first lit)')
    forget_rendered(rendered)
    on_the_first = strip_and_parameters(
        mouse_position=(int(first.rect.left) + 1, int(first.rect.top) + 1)
    )
    assert rendered[7].startswith('sprite: AnimatedSprite (under the mouse)')
    on_the_second = strip_and_parameters(
        mouse_position=(int(second.rect.left) + 1, int(second.rect.top) + 1)
    )

    assert off_the_lamps == no_mouse == on_the_first
    assert on_the_second != on_the_first


def test_a_hidden_sprite_under_the_mouse_is_not_shown(mocker) -> None:
    """A hidden (or culled) lit sprite keeps its last rect: the mouse there does not pick it.

    Hiding the first lamp too makes the fallback the first of all lit sprites.
    """
    scene, first, second = lit_scene_with_two_lamps()
    second.visible = 0
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    def sprite_line() -> str:
        forget_rendered(rendered)
        draw_lighting_panel(
            surface=pygame.Surface((640, 480)),
            overlay=overlay,
            info=frame_info(mouse_position=(int(second.rect.left) + 1, int(second.rect.top) + 1)),
            scene=scene,
            screen_offset=(0, 0),
        )
        return rendered[7]

    assert sprite_line() == 'sprite: AnimatedSprite (first lit)   frame: lamp 0'
    first.visible = 0
    assert sprite_line() == 'sprite: AnimatedSprite (first lit)   frame: lamp 0'


def test_the_panel_names_each_parameters_source(mocker) -> None:
    """Every parameter of the shown sprite is listed with its value and the layer that set it.

    The game sets the bevel width; the rest are the engine's defaults.
    """
    scene, _first, _second = lit_scene_with_two_lamps()
    scene.lighting.shape_parameters = scene.lighting.shape_parameters.with_layer(
        layer=ParameterLayer.GAME, values={'bevel_width': 2.0}
    )
    scene.update()
    scene.light_sprites()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((640, 480)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )

    for line in (
        'shape: distance-bevel',
        '  bevel_width = 2.0  GAME',
        '  smoothing_passes = 1  ENGINE',
        'normals: central-differences',
        '  strength = 1.0  ENGINE',
        'materials',
        '  shininess = 24.0  ENGINE',
        'light model: lambert',
        '  specular_enabled = True  ENGINE',
    ):
        assert line in rendered


def test_the_panel_shows_what_the_lighting_step_did(mocker) -> None:
    """The step's figures: lights, policy, sprites lit, time, relights, cache traffic and sizes."""
    mocker.patch('glitchygames.lighting.scene.clock.measured_seconds', side_effect=[10.0, 10.5])
    scene, _first, _second = lit_scene_with_two_lamps()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((640, 480)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )

    summary = rendered[:9]
    assert (
        summary[0] == 'lights: 2 (ambient, 0 directional, 1 point)   policy: all-animated   lit: 2'
    )
    assert summary[1] == 'step: 500.00 ms   last 1: mean 500.00, max 500.00'
    assert summary[2] == 'relights: 2'
    # One frame: the second lamp's light misses the lit frame but hits the first's shape side
    assert summary[3].startswith('shape cache: 1 hits, 1 misses   1 entries   ')
    assert summary[3].endswith(' / 64 MiB')
    assert summary[4].startswith('lit frame cache: 0 hits, 2 misses   2 entries   ')
    assert summary[4].endswith(' / 128 MiB')
    # Neither lamp is lit from pools
    assert summary[5] == 'light pool cache: 0 hits, 0 misses   0 entries   0.00 / 32 MiB'
    assert summary[6].startswith('scaled store: 0 hits, 2 misses   2 entries   ')
    assert summary[7] == 'sprite: AnimatedSprite (first lit)   frame: lamp 0'
    # The light key without its size and steps: the ambient's bands, then the point's
    assert summary[8].startswith("light key: (('ambient', ")
    assert "('point', " in summary[8]


def test_a_long_light_key_is_cut_to_the_panels_line_length(mocker) -> None:
    """A key too long for one line (many lights) ends in an ellipsis at the line length."""
    scene, _first, _second = lit_scene_with_two_lamps()
    scene.lighting.lights = BETWEEN_THE_LAMPS.model_copy(
        update={
            'points': tuple(
                PointLight(world_x=10.0 * index, world_y=280.0, height=8.0) for index in range(8)
            )
        }
    )
    scene.light_sprites()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((640, 480)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )

    key_line = rendered[8]
    assert len(key_line) == LIGHTING_TEXT_MAXIMUM_CHARACTERS
    assert key_line.endswith('...')


def test_a_lit_sprite_whose_frame_cannot_be_lit_has_no_stages(mocker) -> None:
    """A bound sprite with an 8-bit frame draws unlit: the panel names it and says why."""
    scene = Scene()
    scene.lighting.lights = BETWEEN_THE_LAMPS
    sprite = AnimatedSprite()
    sprite.add_animation('still', [SpriteFrame(pygame.Surface((6, 6), depth=8))])
    sprite.set_animation('still')
    scene.all_sprites.add(sprite)
    scene.light_sprites()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((640, 480)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )

    assert rendered[7:] == [
        'sprite: AnimatedSprite (first lit)   frame: still 0',
        'no stages: the frame has under 24 bits per pixel, so it draws unlit',
    ]


def test_the_panel_says_when_nothing_is_lit(mocker) -> None:
    """No lights says so; lights that light no sprite (opt-in, none included) say that instead."""
    scene = Scene()
    lamp(scene=scene, position=FIRST_LAMP_POSITION)
    scene.update()
    scene.light_sprites()
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)
    surface = pygame.Surface((640, 480))

    draw_lighting_panel(
        surface=surface,
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )
    assert rendered == ['lighting: nothing lit (the scene has no lights)']

    forget_rendered(rendered)
    scene.lighting.lights = BETWEEN_THE_LAMPS
    scene.lighting.policy = LitPolicy.OPT_IN
    scene.light_sprites()
    draw_lighting_panel(
        surface=surface,
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )
    assert rendered[0] == 'lights: 2 (ambient, 0 directional, 1 point)   policy: opt-in   lit: 0'
    assert rendered[-1] == 'lighting: nothing lit (no sprite matches the opt-in policy)'


def test_a_scene_without_lighting_says_so(mocker) -> None:
    """A scene object with no lighting (an inspected stand-in) is named, not an error."""
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((320, 240)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=mocker.Mock(spec=['camera'], camera=Camera2D(320, 240)),
        screen_offset=(0, 0),
    )

    assert rendered == ['lighting: nothing lit (the scene has no lights)']


def test_before_the_first_lighting_step_the_panel_says_the_step_has_not_run(mocker) -> None:
    """Lights given but no step run yet: no figures to show, and no sprite is lit."""
    scene = Scene()
    scene.lighting.lights = BETWEEN_THE_LAMPS
    lamp(scene=scene, position=FIRST_LAMP_POSITION)
    overlay = DebugOverlay(visible=True)
    rendered = rendered_text(mocker, overlay=overlay)

    draw_lighting_panel(
        surface=pygame.Surface((640, 480)),
        overlay=overlay,
        info=frame_info(mouse_position=None),
        scene=scene,
        screen_offset=(0, 0),
    )

    assert rendered[0].endswith('lit: n/a')
    assert rendered[1] == 'step: not run yet'
    assert rendered[2] == 'relights: n/a'


@pytest.mark.parametrize(
    ('picture_size', 'picture_count', 'surface_width', 'expected_scale'),
    [
        ((10, 8), 7, 1728, 8),  # capped by the largest scale
        ((32, 32), 7, 1728, 4),  # by the strip's height
        ((40, 20), 7, 640, 2),  # by the window's width
        ((300, 20), 7, 640, 1),  # never below one, even past the width
    ],
)
def test_the_pictures_scale_by_a_whole_number_to_fit_the_strip(
    picture_size, picture_count, surface_width, expected_scale
) -> None:
    """The scale is the largest whole number that fits the strip's height and the window."""
    assert (
        lighting_picture_scale(
            picture_size=picture_size, picture_count=picture_count, surface_width=surface_width
        )
        == expected_scale
    )


def test_the_overlay_draws_the_lighting_panel_when_it_is_selected(mocker) -> None:
    """F4 reaches it, with no game annotations over its text."""
    overlay = DebugOverlay(visible=True)
    overlay.panel = DebugPanel.LIGHTING
    draw = mocker.patch('glitchygames.debug.overlay.panels.draw_lighting_panel')
    scene = mocker.Mock()
    hook = scene.debug_draw
    info = frame_info(mouse_position=None)

    overlay.draw(pygame.Surface((320, 240)), scene=scene, screen_offset=(3, 4), frame_info=info)

    draw.assert_called_once()
    assert draw.call_args.kwargs['scene'] is scene
    assert draw.call_args.kwargs['screen_offset'] == (3, 4)
    assert draw.call_args.kwargs['info'] is info
    hook.assert_not_called()


def test_f4_reaches_the_lighting_panel_after_ai_then_wraps_to_all() -> None:
    """The Lighting panel is the last in declaration order."""
    overlay = DebugOverlay(visible=True)
    overlay.panel = DebugPanel.AI
    overlay.cycle_panel()
    assert overlay.panel is DebugPanel.LIGHTING
    overlay.cycle_panel()
    assert overlay.panel is DebugPanel.ALL


def test_the_overlay_font_is_the_debug_font() -> None:
    """The panel draws in the overlay's font: the engine's bundled debug font."""
    assert DebugOverlay().font is load_debug_font()
