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
from glitchygames.fonts import FontManager
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.ui import TextSprite
from tests.demo_runs import engine_run_environment, run_demo_main
from tests.running_game_support import running_game

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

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


@pytest.fixture
def running() -> Generator[tuple[RunningGame, dt_demo.Game]]:
    """Run the demo in the engine's frame harness, its frames taking no time until told.

    Yields:
        The running game and the demo's scene.

    """
    with running_game(scene_class=dt_demo.Game) as (game, scene):
        yield game, scene


def _start_the_square(game: RunningGame) -> None:
    """Press Space, which starts the square, in a frame that takes no time."""
    game.key_down(pygame.K_SPACE)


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
def test_space_starts_the_square_moving_frame_rate_independently(running) -> None:
    """After Space the square moves 300 pixels a second and the clock counts the seconds."""
    game, scene = running
    _start_the_square(game)

    # Two short frames move it as far as one long frame would
    game.run_frame_taking(0.25)
    game.run_frame_taking(0.25)

    assert scene.screen is not None
    assert _shows(scene.screen, image=_demo_text('Time: 0.5'), topleft=(0, 0))
    square_left = SQUARE_SPEED // 2
    assert (
        _rgb(scene.screen, (square_left + SQUARE_SIZE // 2, _square_center_y(scene))) == (WHITE[:3])
    )
    assert _rgb(scene.screen, (SQUARE_SIZE // 2, _square_center_y(scene))) == BLACK_RGB


@pytest.mark.draws_frames
def test_other_keys_do_not_start_it(running, mocker: MockerFixture) -> None:
    """A key down while Space is not held leaves the square where it is."""
    game, scene = running
    pressed = mocker.spy(scene, 'on_key_down_event')
    game.key_down(pygame.K_a)
    assert pressed.call_count == 1

    game.run_frame_taking(0.5)

    assert scene.screen is not None
    assert _shows(scene.screen, image=_demo_text('Time: 0.0'), topleft=(0, 0))
    assert _rgb(scene.screen, (SQUARE_SIZE // 2, _square_center_y(scene))) == WHITE[:3]


@pytest.mark.draws_frames
def test_crossing_the_screen_shows_the_time_it_took(running) -> None:
    """When the square has left the screen, the time it took is shown, and kept."""
    game, scene = running
    assert scene.screen is not None
    crossing_seconds = (scene.screen_width + 1) / SQUARE_SPEED
    _start_the_square(game)
    game.run_frame_taking(crossing_seconds)

    record_text = _demo_text(f'Time: {round(crossing_seconds, 2)}')
    record_position = (scene.screen_width // 4, scene.screen_height // 2)
    assert _shows(scene.screen, image=record_text, topleft=record_position)

    # Later frames keep the first crossing time, while the clock runs on
    game.run_frame_taking(1.0)

    assert _shows(scene.screen, image=record_text, topleft=record_position)
    assert _shows(
        scene.screen, image=_demo_text(f'Time: {round(crossing_seconds + 1.0, 2)}'), topleft=(0, 0)
    )


@pytest.mark.draws_frames
def test_a_frame_given_its_own_time_leaves_the_runs_frame_time_as_it_was(running) -> None:
    """After ``run_frame_taking`` (the shared stage's), a plain frame takes the run's own time.

    The run's frames take no time here (``running_game``'s ``frame_seconds``): the long frame
    moves the square, and the plain frame after it leaves it, and the clock, where they were.
    """
    game, scene = running
    _start_the_square(game)

    game.run_frame_taking(0.25)
    assert scene.rect_pos == pytest.approx(SQUARE_SPEED * 0.25)
    position_after_the_long_frame = scene.rect_pos
    time_after_the_long_frame = scene.game_time

    game.run_frame()

    assert scene.rect_pos == position_after_the_long_frame
    assert scene.game_time == time_after_the_long_frame


@pytest.mark.draws_frames
def test_the_square_is_a_sprite_that_follows_its_position(running) -> None:
    """The square is a sprite of the scene's group, at the whole pixel of its position."""
    game, scene = running
    _start_the_square(game)

    for _ in range(3):
        game.run_frame_taking(0.1234)

    assert scene.square in scene.all_sprites
    assert scene.rect_pos == pytest.approx(SQUARE_SPEED * 0.1234 * 3)
    assert scene.square.rect.x == int(scene.rect_pos)
    assert scene.square.rect.y == scene.screen_height // 2 + SQUARE_BELOW_MIDDLE
    assert scene.square.rect.size == (SQUARE_SIZE, SQUARE_SIZE)


@pytest.mark.draws_frames
def test_the_record_line_is_hidden_until_the_square_crosses(running) -> None:
    """The crossing time is a text sprite, hidden until the square has left the screen."""
    game, scene = running
    assert isinstance(scene.record_line, TextSprite)
    _start_the_square(game)
    game.run_frame_taking(scene.screen_width / SQUARE_SPEED / 2)

    assert not scene.record_line.visible

    game.run_frame_taking(scene.screen_width / SQUARE_SPEED)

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
def test_update_draws_only_sprites(running) -> None:
    """update() draws nothing on the screen: everything shown is the sprite group's.

    Space starts the square on the engine's frame; the crossing's logic, update() and the
    group's drawing are then called alone, to tell what each draws.
    """
    game, scene = running
    assert scene.screen is not None
    background = (0, 0, 0)
    assert scene.background_color is not None
    assert scene.background_color[:3] == background
    _start_the_square(game)
    scene.screen.fill(background)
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


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with running_game(scene_class=dt_demo.Game) as (game, _scene):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
