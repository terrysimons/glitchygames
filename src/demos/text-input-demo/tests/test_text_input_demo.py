"""Test the Text Input demo (the text_input_demo package): real pygame and display.

The demo runs with its ``text-input-demo`` console script or ``python -m text_input_demo``.
It shows one InputBox on a yellow background: a click or Tab gives it the keyboard, typing
edits its text, Return submits it (logged), Tab or Escape (released) gives the keyboard back.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import TYPE_CHECKING

import pygame
import pytest

import text_input_demo
from glitchygames.display_mode import set_display_mode
from glitchygames.events import KeyEvent
from glitchygames.fonts.font_manager import bundled_font_path
from glitchygames.process import OutputCapture, run_command
from glitchygames.ui.input_settings import holds_input_focus
from tests.demo_runs import engine_run_environment, run_demo_main
from tests.display_canvas import show_canvas_on_new_display
from tests.running_game_support import key_event, running_game

if TYPE_CHECKING:
    from collections.abc import Generator

    from pytest_mock import MockerFixture

    from tests.running_game_support import RunningGame

# Where the demo puts its input box, and its size
BOX_TOPLEFT = (320, 240)
BOX_SIZE = (200, 20)
# The box's border colour (InputBox's default colour), and the yellow background
BOX_BORDER_RGB = (233, 248, 215)
YELLOW_RGB = (255, 255, 0)
BLACK_RGB = (0, 0, 0)
WHITE_RGB = (255, 255, 255)
# How long the import probe's interpreter may take (it starts in well under a second)
CHILD_TIMEOUT_SECONDS = 60.0
# The demo's starting text
STARTING_TEXT = 'Test'
# InputBox's text: the bundled font at 14 points, 4 pixels in from the box's left edge, its line
# centered vertically (it sat 4 pixels down, on the bottom edge of the 20 pixel box)
BOX_FONT_SIZE = 14
TEXT_LEFT_INSET = 4
# A display the demo's box at (320, 240) fits on (the tests' default 800x600 would too; the
# demo runs set their own size)
DEMO_DISPLAY_SIZE = (640, 480)


@pytest.fixture
def engine_run(mocker: MockerFixture) -> Generator[None]:
    """Let the test start a real engine (see demo_runs.engine_run_environment).

    Yields:
        None, while the environment is in place.

    """
    yield from engine_run_environment(mocker)


@pytest.fixture(autouse=True)
def key_repeat_restored() -> Generator[None]:
    """Put pygame's key repeat back after the test (the demo and its InputBox set it).

    Yields:
        None, while the test runs.

    """
    delay, interval = pygame.key.get_repeat()
    yield
    pygame.key.set_repeat(delay, interval)


@pytest.fixture(autouse=True)
def event_queue_emptied() -> Generator[None]:
    """Start and end the test with an empty event queue (a QUIT left behind ends a later run).

    Yields:
        None, while the test runs.

    """
    pygame.event.clear()
    yield
    pygame.event.clear()


@pytest.fixture(autouse=True)
def cursor_hidden(mocker: MockerFixture) -> None:
    """Hold the frame clock in the first half of a second, when the box's cursor is hidden.

    The cursor blinks with the frame clock (shown in the second half of each second), which a
    run advances by the measured frame times; the pictures compared here have no cursor.
    """
    mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.0)


@pytest.fixture
def scene() -> text_input_demo.Game:
    """Return the demo's scene, set up, on a display its box fits on.

    Returns:
        The scene.

    """
    set_display_mode(size=DEMO_DISPLAY_SIZE)
    game = text_input_demo.Game(options={})
    game.setup()
    return game


def _key(event_type: int, key: int, *, unicode: str = '') -> KeyEvent:
    """Return a key event.

    Returns:
        The event.

    """
    return KeyEvent(event_type, key=key, mod=0, unicode=unicode, scancode=0)


def _expected_box(*, text: str, text_rgb: tuple[int, int, int]) -> pygame.Surface:
    """Draw the box as InputBox draws it with ``text`` (no cursor): black, text, border.

    Returns:
        The box's picture.

    """
    # pygame.font's own font: the reference the engine's text must reproduce byte for byte
    font = pygame.font.Font(bundled_font_path(font_name='Vera'), BOX_FONT_SIZE)
    text_inset = (TEXT_LEFT_INSET, (BOX_SIZE[1] - font.get_height()) // 2)
    box = pygame.Surface(BOX_SIZE)
    box.fill(BLACK_RGB)
    box.blit(font.render(text, antialias=True, color=text_rgb), text_inset)
    pygame.draw.rect(box, BOX_BORDER_RGB, (0, 0, *BOX_SIZE), 1)
    return box


def _shows_box(screen: pygame.Surface, *, text: str, text_rgb: tuple[int, int, int]) -> bool:
    """Return whether the screen shows the box holding ``text`` (any pixel format).

    Returns:
        True when every pixel of the box matches.

    """
    expected = _expected_box(text=text, text_rgb=text_rgb)
    actual = screen.subsurface(pygame.Rect(BOX_TOPLEFT, BOX_SIZE))
    return pygame.image.tobytes(expected, 'RGB') == pygame.image.tobytes(actual, 'RGB')


def _draw_frame(scene: text_input_demo.Game) -> pygame.Surface:
    """Draw one frame as the scene manager does: update, then render.

    Returns:
        The screen.

    """
    assert scene.screen is not None
    scene.update()
    scene.render(scene.screen)
    return scene.screen


def _rgb(screen: pygame.Surface, position: tuple[int, int]) -> tuple[int, int, int]:
    """Return the colour of one screen pixel, without its alpha.

    Returns:
        The red, green and blue values.

    """
    color = screen.get_at(position)
    return (color.r, color.g, color.b)


@pytest.fixture
def running() -> Generator[tuple[RunningGame, text_input_demo.Game]]:
    """Run the demo in the engine's frame harness (its 800x480 display fits the box).

    Yields:
        The running game and the demo's scene.

    """
    with running_game(scene_class=text_input_demo.Game) as (game, scene):
        yield game, scene


def _type(game: RunningGame, text: str) -> None:
    """Type ``text``: a key down carrying each character, a frame each (as before, no releases)."""
    for character in text:
        game.run_frame(key_event(event_type=pygame.KEYDOWN, key=ord(character), unicode=character))


def _screen_after_a_frame(game: RunningGame, scene: text_input_demo.Game) -> pygame.Surface:
    """Run one more frame, and return the screen it drew.

    Returns:
        The screen.

    """
    game.run_frame()
    assert scene.screen is not None
    return scene.screen


# A lone release of the left button in the top-left corner, away from the box (the demo gives
# its box the keyboard on any release)
RELEASE_IN_THE_CORNER = pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(0, 0), button=1)


@pytest.mark.draws_frames
def test_first_frame_shows_the_box_with_its_text_on_yellow(scene: text_input_demo.Game) -> None:
    """The box shows 'Test' in white, as it does after typing (BUGS.md #178 item 30).

    The rest of the screen is yellow.
    """
    screen = _draw_frame(scene)

    assert _shows_box(screen, text=STARTING_TEXT, text_rgb=WHITE_RGB)
    assert _rgb(screen, (10, 10)) == YELLOW_RGB
    assert scene.input_box.is_active is False


def test_setup_sets_the_key_repeat_delay(scene: text_input_demo.Game) -> None:
    """Held keys repeat after 350 ms."""
    assert pygame.key.get_repeat()[0] == 350


@pytest.mark.draws_frames
def test_typing_before_a_click_changes_nothing(running, mocker: MockerFixture) -> None:
    """Without the keyboard, key downs leave the text alone."""
    game, scene = running
    pressed = mocker.spy(scene, 'on_key_down_event')

    _type(game, 'ab')

    assert pressed.call_count == 2
    assert _shows_box(_screen_after_a_frame(game, scene), text=STARTING_TEXT, text_rgb=WHITE_RGB)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_a_click_gives_the_box_the_keyboard(running) -> None:
    """After a click, typed characters appear in the box (redrawn in white)."""
    game, scene = running
    game.run_frame(RELEASE_IN_THE_CORNER)
    assert scene.input_box.is_active is True
    _type(game, 'ab')

    assert _shows_box(
        _screen_after_a_frame(game, scene), text=f'{STARTING_TEXT}ab', text_rgb=WHITE_RGB
    )


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_the_scenes_cleanup_lets_go_of_the_boxs_focus(running) -> None:
    """A focused box holds SDL's key repeat; the scene's cleanup gives it back (like N2)."""
    game, scene = running
    game.run_frame(RELEASE_IN_THE_CORNER)
    assert holds_input_focus(holder=scene.input_box) is True

    scene.cleanup()

    assert scene.input_box.is_active is False
    assert holds_input_focus(holder=scene.input_box) is False


def test_the_box_belongs_to_the_scene_so_a_forgotten_release_is_named(
    scene: text_input_demo.Game,
) -> None:
    """The box's parent is the scene, which is how the cleanup fixture finds the scene to check."""
    assert scene.input_box.parent is scene


@pytest.mark.draws_frames
def test_tab_gives_the_box_the_keyboard_and_takes_it_back(running) -> None:
    """Releasing Tab gives the box the keyboard; releasing it again takes it back.

    Each Tab comes as a lone release, as before the move.
    """
    game, scene = running
    game.key_up(pygame.K_TAB)
    assert scene.input_box.is_active is True
    _type(game, 'a')
    game.key_up(pygame.K_TAB)
    assert scene.input_box.is_active is False
    _type(game, 'b')

    assert _shows_box(
        _screen_after_a_frame(game, scene), text=f'{STARTING_TEXT}a', text_rgb=WHITE_RGB
    )


@pytest.mark.draws_frames
def test_releasing_escape_in_the_box_takes_the_keyboard_back_without_quitting(running) -> None:
    """Escape while typing leaves the box, and does not quit the demo.

    Its press leaves the box the keyboard; its release takes it back.
    """
    game, scene = running
    game.key_up(pygame.K_TAB)
    game.key_down(pygame.K_ESCAPE)
    assert scene.input_box.is_active is True

    game.key_up(pygame.K_ESCAPE)

    assert scene.input_box.is_active is False
    assert not pygame.event.peek(pygame.QUIT)


@pytest.mark.draws_frames
def test_escape_outside_the_box_quits_on_its_release_not_its_press(running) -> None:
    """Escape quits when released; its press alone does not (it was routed as a release)."""
    game, _scene = running
    game.key_down(pygame.K_ESCAPE)

    assert not pygame.event.peek(pygame.QUIT)

    game.key_up(pygame.K_ESCAPE)

    assert pygame.event.peek(pygame.QUIT)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_return_submits_the_text(running, caplog: pytest.LogCaptureFixture) -> None:
    """Return logs the box's text as submitted and leaves the text as it is."""
    game, scene = running
    game.key_up(pygame.K_TAB)
    _type(game, 'ok')

    with caplog.at_level(logging.INFO, logger='game'):
        game.key_down(pygame.K_RETURN, unicode='\r')

    submitted = [record.getMessage() for record in caplog.records if 'Got text input' in record.msg]
    assert submitted == [
        f'{scene.name} Got text input from: {scene.input_box.name}: {STARTING_TEXT}ok'
    ]
    assert _shows_box(
        _screen_after_a_frame(game, scene), text=f'{STARTING_TEXT}ok', text_rgb=WHITE_RGB
    )


def test_the_box_joins_the_sprite_group_it_is_given() -> None:
    """The group passed in is the scene's, and the box's only group (BUGS.md #178 item 31).

    Without one the scene makes its own. The box was also put in a second group.
    """
    show_canvas_on_new_display(size=DEMO_DISPLAY_SIZE)
    group: pygame.sprite.LayeredDirty[pygame.sprite.DirtySprite] = pygame.sprite.LayeredDirty()

    game = text_input_demo.Game(options={}, groups=group)

    assert game.all_sprites is group
    assert game.input_box.groups() == [group]
    default_game = text_input_demo.Game(options={})
    assert default_game.input_box.groups() == [default_game.all_sprites]


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_main_runs_the_demo_and_types_into_the_box(mocker: MockerFixture) -> None:
    """``python -m text_input_demo`` (or its console script): a click and typing show in the box."""
    script = run_demo_main(
        mocker=mocker,
        module=text_input_demo,
        main=text_input_demo.main,
        resolution='x'.join(str(length) for length in DEMO_DISPLAY_SIZE),
        events_by_frame={
            0: [
                pygame.event.Event(
                    pygame.MOUSEBUTTONUP, pos=(330, 245), button=1, touch=False, window=None
                )
            ],
            1: [
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode='x', scancode=0, window=None
                )
            ],
        },
    )

    assert all(isinstance(seen, text_input_demo.Game) for seen in script.scenes_seen)
    screen = pygame.display.get_surface()
    assert screen is not None
    assert _shows_box(screen, text=f'{STARTING_TEXT}x', text_rgb=WHITE_RGB)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run')
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_return_in_the_running_demo_submits_the_text_once(mocker: MockerFixture) -> None:
    """Real key events: Tab focuses the box, Return submits it once, and it keeps the keyboard."""
    submitted = mocker.spy(text_input_demo.Game, 'on_input_box_submit_event')

    script = run_demo_main(
        mocker=mocker,
        module=text_input_demo,
        main=text_input_demo.main,
        resolution='x'.join(str(length) for length in DEMO_DISPLAY_SIZE),
        events_by_frame={
            frame: [
                pygame.event.Event(
                    event_type, key=key, mod=0, unicode=unicode, scancode=0, window=None
                )
            ]
            for frame, (event_type, key, unicode) in enumerate([
                (pygame.KEYUP, pygame.K_TAB, ''),
                (pygame.KEYDOWN, pygame.K_RETURN, '\r'),
                (pygame.KEYDOWN, pygame.K_x, 'x'),
            ])
        },
    )

    game = script.scenes_seen[0]
    assert isinstance(game, text_input_demo.Game)
    submitted.assert_called_once_with(game, game.input_box)
    assert game.input_box.text == f'{STARTING_TEXT}x'


def test_importing_the_demo_leaves_the_game_loggers_level_alone() -> None:
    """Importing the demo sets no log level (BUGS.md #235): the engine's --log-level does.

    It once set the shared ``game`` logger to DEBUG at import, so every ``game.*`` logger in
    a process that imported it, the serial test suite included, logged at DEBUG. Checked in a
    fresh interpreter: this one imported the demo at collection.
    """
    probe = (
        'import logging; import text_input_demo; '
        "print(logging.getLevelName(logging.getLogger('game').level))"
    )

    completed = run_command(
        command=[sys.executable, '-c', probe],
        environment=os.environ,
        timeout_seconds=CHILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines()[-1] == 'NOTSET'


@pytest.mark.draws_frames
def test_one_escape_asks_to_quit_once():
    """One Esc, pressed then let go, asks to quit once: on its release, as every scene does.

    Each half counts (``RunningGame.quits_asked_for_by``), so a press that quit as well would
    show (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with running_game(scene_class=text_input_demo.Game) as (game, _scene):
        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 1)
