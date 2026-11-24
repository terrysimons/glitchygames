"""Test the Delta Time demo (the dt_demo package): real pygame, the real display.

The demo runs with its ``dt-demo`` console script or ``python -m dt_demo``. Space starts a white
square moving at 300 pixels per second, frame-rate independently; the time it takes to cross the
screen is shown when it leaves.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING, Literal

import pygame
import pytest

import dt_demo
from glitchygames.color import WHITE
from glitchygames.events.base import HashableEvent
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.ui import TextSprite
from tests.demo_runs import engine_run_environment, run_demo_main

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

# The demo's square: 40 pixels wide, its top 30 pixels below the middle of the screen
SQUARE_SIZE = 40
SQUARE_BELOW_MIDDLE = 30
# Pixels per second the square moves once started
SQUARE_SPEED = 300
# Size of the demo's text (the bundled font)
DEMO_FONT_SIZE = 40
BLACK_RGB = (0, 0, 0)


@pytest.fixture
def engine_run(mocker: MockerFixture) -> Generator[None]:
    """Let the test start a real engine (see demo_runs.engine_run_environment).

    Yields:
        None, while the environment is in place.

    """
    yield from engine_run_environment(mocker)


def _hold_keys(*keys: int) -> None:
    """Make the frame's polled input hold exactly ``keys``."""
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=0,
            mouse_position=(0, 0),
            mouse_buttons=(False, False, False),
            mouse_focused=True,
            held_key_codes=frozenset(keys),
        )
    )


def _key_down(key: int) -> HashableEvent:
    """Return a KEYDOWN event for ``key``.

    Returns:
        The event.

    """
    return HashableEvent(pygame.KEYDOWN, key=key, mod=0, unicode='', scancode=0)


def _demo_text(text: str) -> pygame.Surface:
    """Render ``text`` as the demo draws it: the bundled font, size 40, white, antialiased.

    Returns:
        The rendered text.

    """
    # pygame.font's own font: the reference the engine's text must reproduce byte for byte
    font = pygame.font.Font(bundled_font_path(font_name='Vera'), DEMO_FONT_SIZE)
    return font.render(text, antialias=True, color=WHITE)


def _shows(screen: pygame.Surface, *, image: pygame.Surface, topleft: tuple[int, int]) -> bool:
    """Return whether ``screen`` shows ``image`` on black at ``topleft`` (any pixel format).

    Returns:
        True when every pixel of that region matches.

    """
    expected = pygame.Surface(image.get_size())
    expected.fill(BLACK_RGB)
    expected.blit(image, (0, 0))
    actual = screen.subsurface(pygame.Rect(topleft, image.get_size()))
    return pygame.image.tobytes(expected, 'RGB') == pygame.image.tobytes(actual, 'RGB')


def _square_center_y(scene: dt_demo.Game) -> int:
    """Return the y of the middle of the demo's square.

    Returns:
        The y coordinate.

    """
    return scene.screen_height // 2 + SQUARE_BELOW_MIDDLE + SQUARE_SIZE // 2


def _rgb(screen: pygame.Surface, position: tuple[int, int]) -> tuple[int, int, int]:
    """Return the colour of one screen pixel, without its alpha.

    Returns:
        The red, green and blue values.

    """
    color = screen.get_at(position)
    return (color.r, color.g, color.b)


def _draw_frame(scene: dt_demo.Game) -> None:
    """Draw one frame as the scene manager does: the scene's update, then its sprite group."""
    scene.update()
    assert scene.screen is not None
    scene.render(scene.screen)


def _start_the_square(scene: dt_demo.Game) -> None:
    """Press Space, which starts the square."""
    _hold_keys(pygame.K_SPACE)
    scene.on_key_down_event(_key_down(pygame.K_SPACE))


@pytest.fixture
def scene() -> dt_demo.Game:
    """Return the demo's scene, on the test display.

    Returns:
        The scene.

    """
    return dt_demo.Game(options={})


@pytest.mark.draws_frames
def test_before_space_the_square_waits_at_the_left_edge(scene: dt_demo.Game) -> None:
    """Time passes but nothing moves until Space: the clock shows 0 and the square is at x 0."""
    scene.dt_tick(0.5)
    _draw_frame(scene)

    assert scene.screen is not None
    assert _shows(scene.screen, image=_demo_text('Time: 0.0'), topleft=(0, 0))
    assert _rgb(scene.screen, (SQUARE_SIZE // 2, _square_center_y(scene))) == WHITE[:3]
    assert _rgb(scene.screen, (SQUARE_SIZE * 2, _square_center_y(scene))) == BLACK_RGB


@pytest.mark.draws_frames
def test_space_starts_the_square_moving_frame_rate_independently(scene: dt_demo.Game) -> None:
    """After Space the square moves 300 pixels a second and the clock counts the seconds."""
    _hold_keys(pygame.K_SPACE)
    scene.on_key_down_event(_key_down(pygame.K_SPACE))

    # Two short frames move it as far as one long frame would
    scene.dt_tick(0.25)
    scene.dt_tick(0.25)
    _draw_frame(scene)

    assert scene.screen is not None
    assert _shows(scene.screen, image=_demo_text('Time: 0.5'), topleft=(0, 0))
    square_left = SQUARE_SPEED // 2
    assert (
        _rgb(scene.screen, (square_left + SQUARE_SIZE // 2, _square_center_y(scene))) == (WHITE[:3])
    )
    assert _rgb(scene.screen, (SQUARE_SIZE // 2, _square_center_y(scene))) == BLACK_RGB


@pytest.mark.draws_frames
def test_other_keys_do_not_start_it(scene: dt_demo.Game) -> None:
    """A key down while Space is not held leaves the square where it is."""
    _hold_keys(pygame.K_a)
    scene.on_key_down_event(_key_down(pygame.K_a))

    scene.dt_tick(0.5)
    _draw_frame(scene)

    assert scene.screen is not None
    assert _shows(scene.screen, image=_demo_text('Time: 0.0'), topleft=(0, 0))
    assert _rgb(scene.screen, (SQUARE_SIZE // 2, _square_center_y(scene))) == WHITE[:3]


@pytest.mark.draws_frames
def test_crossing_the_screen_shows_the_time_it_took(scene: dt_demo.Game) -> None:
    """When the square has left the screen, the time it took is shown, and kept."""
    assert scene.screen is not None
    crossing_seconds = (scene.screen_width + 1) / SQUARE_SPEED
    _hold_keys(pygame.K_SPACE)
    scene.on_key_down_event(_key_down(pygame.K_SPACE))
    scene.dt_tick(crossing_seconds)
    _draw_frame(scene)

    record_text = _demo_text(f'Time: {round(crossing_seconds, 2)}')
    record_position = (scene.screen_width // 4, scene.screen_height // 2)
    assert _shows(scene.screen, image=record_text, topleft=record_position)

    # Later frames keep the first crossing time, while the clock runs on
    scene.dt_tick(1.0)
    _draw_frame(scene)

    assert _shows(scene.screen, image=record_text, topleft=record_position)
    assert _shows(
        scene.screen, image=_demo_text(f'Time: {round(crossing_seconds + 1.0, 2)}'), topleft=(0, 0)
    )


@pytest.mark.draws_frames
def test_the_square_is_a_sprite_that_follows_its_position(scene: dt_demo.Game) -> None:
    """The square is a sprite of the scene's group, at the whole pixel of its position."""
    _start_the_square(scene)

    for _ in range(3):
        scene.dt_tick(0.1234)
        _draw_frame(scene)

    assert scene.square in scene.all_sprites
    assert scene.rect_pos == pytest.approx(SQUARE_SPEED * 0.1234 * 3)
    assert scene.square.rect.x == int(scene.rect_pos)
    assert scene.square.rect.y == scene.screen_height // 2 + SQUARE_BELOW_MIDDLE
    assert scene.square.rect.size == (SQUARE_SIZE, SQUARE_SIZE)


@pytest.mark.draws_frames
def test_the_record_line_is_hidden_until_the_square_crosses(scene: dt_demo.Game) -> None:
    """The crossing time is a text sprite, hidden until the square has left the screen."""
    assert isinstance(scene.record_line, TextSprite)
    _start_the_square(scene)
    scene.dt_tick(scene.screen_width / SQUARE_SPEED / 2)
    _draw_frame(scene)

    assert not scene.record_line.visible

    scene.dt_tick(scene.screen_width / SQUARE_SPEED)
    _draw_frame(scene)

    assert scene.record_line.visible
    assert scene.record_line in scene.all_sprites


def test_the_lines_are_text_sprites(scene: dt_demo.Game) -> None:
    """The time and FPS lines are text sprites of the scene's group."""
    assert isinstance(scene.time_line, TextSprite)
    assert isinstance(scene.fps_line, TextSprite)
    assert {scene.time_line, scene.fps_line} <= set(scene.all_sprites)


@pytest.mark.draws_frames
def test_the_fps_line_keeps_one_rect_whatever_the_fps(scene: dt_demo.Game) -> None:
    """The FPS line's rect is the same for very different FPS values (Ruling R14).

    The FPS is measured: a replay under ``--replay-fps real`` serves this machine's, so a rect
    that followed the text would diverge on a faster or slower machine.
    """
    scene.fps = 5.0
    _draw_frame(scene)
    slow_rect = scene.fps_line.rect.copy()

    scene.fps = 12345.67
    _draw_frame(scene)

    assert scene.fps_line.text == 'FPS: 12345.67'
    assert scene.fps_line.rect == slow_rect
    assert slow_rect.topleft == (0, dt_demo.FPS_LINE_TOP)


# Each narrower than the line's widest text, so some of the line is right of the text
@pytest.mark.draws_frames
@pytest.mark.parametrize('frames_per_second', [0.0, 60.01, 9876.5])
def test_the_fps_line_shows_its_text_at_its_left(
    scene: dt_demo.Game, frames_per_second: float
) -> None:
    """The fixed-size FPS line looks as the text did when drawn alone: same font, same place."""
    scene.fps = frames_per_second
    _draw_frame(scene)

    assert scene.screen is not None
    expected_text = _demo_text(f'FPS: {round(frames_per_second, 2)}')
    assert _shows(scene.screen, image=expected_text, topleft=(0, dt_demo.FPS_LINE_TOP))
    # Right of the text, to the line's fixed edge, the line is transparent: black shows
    text_width, text_height = expected_text.get_size()
    line_right = scene.fps_line.rect.right
    beyond_text = pygame.Rect(
        text_width, dt_demo.FPS_LINE_TOP, line_right - text_width, text_height
    )
    assert beyond_text.width > 0
    region = scene.screen.subsurface(beyond_text)
    assert pygame.image.tobytes(region, 'RGB') == bytes(BLACK_RGB) * (
        beyond_text.width * beyond_text.height
    )


@pytest.mark.draws_frames
def test_update_draws_only_sprites(scene: dt_demo.Game) -> None:
    """update() draws nothing on the screen: everything shown is the sprite group's."""
    assert scene.screen is not None
    background = (0, 0, 0)
    assert scene.background_color is not None
    assert scene.background_color[:3] == background
    scene.screen.fill(background)
    _start_the_square(scene)
    scene.dt_tick((scene.screen_width + 1) / SQUARE_SPEED)

    scene.update()

    width, height = scene.screen.get_size()
    assert pygame.image.tobytes(scene.screen, 'RGB') == bytes(background) * (width * height)

    # Drawing the group then shows the frame
    scene.render(scene.screen)

    record_position = (scene.screen_width // 4, scene.screen_height // 2)
    assert _shows(scene.screen, image=_demo_text(scene.record_line.text), topleft=record_position)


def test_the_text_uses_the_bundled_font_never_a_system_font(mocker: MockerFixture) -> None:
    """The demo never asks for a system font (it asked for Calibri: BUGS.md #173 item 3)."""
    system_font = mocker.patch.object(pygame.font, 'SysFont')

    dt_demo.Game(options={})

    system_font.assert_not_called()


def test_the_scene_draws_the_sprite_group_it_is_given() -> None:
    """A sprite group passed in is the scene's group; without one the scene makes its own."""
    group: pygame.sprite.LayeredDirty[pygame.sprite.DirtySprite] = pygame.sprite.LayeredDirty()

    assert dt_demo.Game(options={}, groups=group).all_sprites is group
    assert isinstance(dt_demo.Game(options={}).all_sprites, pygame.sprite.LayeredDirty)


def test_args_add_only_the_version_flag() -> None:
    """The demo adds -v/--version, which stores nothing, and no -b/--balls (BUGS.md #178)."""
    parser = argparse.ArgumentParser()
    dt_demo.Game.args(parser)

    assert parser.parse_args([]) == argparse.Namespace()


@pytest.mark.parametrize('version_flag', ['-v', '--version'])
def test_version_flag_prints_the_version_and_exits(
    capsys: pytest.CaptureFixture[str], version_flag: str
) -> None:
    """-v/--version prints the demo's name and version and exits (BUGS.md #178 item 25)."""
    parser = argparse.ArgumentParser()
    dt_demo.Game.args(parser)

    with pytest.raises(SystemExit) as exit_info:
        parser.parse_args([version_flag])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == 'Delta Time Demo 1.0\n'


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
def test_main_runs_the_demo_until_it_quits(mocker: MockerFixture) -> None:
    """``python -m dt_demo`` (and ``dt-demo``) runs the demo, which draws its first frames."""
    script = run_demo_main(mocker=mocker, module=dt_demo, main=dt_demo.main)

    assert script.scenes_seen
    assert all(isinstance(seen, dt_demo.Game) for seen in script.scenes_seen)
    screen = pygame.display.get_surface()
    assert screen is not None
    assert _shows(screen, image=_demo_text('Time: 0.0'), topleft=(0, 0))


@pytest.mark.draws_frames
@pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
def test_the_demo_text_follows_the_font_system(
    font_system: Literal['auto', 'freetype', 'pygame'],
) -> None:
    """Gap: every engine text site drew with pygame.font whatever --font-system said."""
    FontManager.set_font_system(font_system=font_system)
    scene = dt_demo.Game(options={})

    _draw_frame(scene)

    assert scene.font.is_freetype is (font_system == 'freetype')
