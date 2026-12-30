"""The launcher (brave_adventurer_modes): one command for both games, and its title screen.

``brave-adventurer`` starts the game ``--game`` names, else the game a recording to replay was
made in, else the title screen, which offers both games. Every game is started by its own
``main()`` or, from the title screen, by its own scene in the same engine, so each game runs as
it always has.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Self

import pygame
import pygame.freetype
import pytest
from pydantic import BaseModel, ConfigDict

import brave_adventurer
import brave_adventurer_modes
import brave_adventurer_papyrus
from brave_adventurer import game as brave_adventurer_game
from brave_adventurer.game import BraveAdventurerScene
from brave_adventurer_core.constants import HUD_SHADOW_COLOR, HUD_TEXT_COLOR
from brave_adventurer_core.fonts import GAME_FONT_CATALOG_PACKAGE, game_font
from brave_adventurer_modes import GAMES_BY_NAME, game_for_recording, launcher, recorded_game
from brave_adventurer_modes.title import (
    CARD_PADDING,
    CHOSEN_NAME_COLOR,
    GAME_CHOICES,
    HELP_TEXT,
    SUBTITLE_TEXT,
    TITLE_TEXT,
    GameChoiceCard,
    TitleScene,
)
from brave_adventurer_papyrus import game as papyrus_game
from brave_adventurer_papyrus.game import PapyrusBraveAdventurerScene
from glitchygames.checks import required
from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT
from glitchygames.engine_context import current_context
from glitchygames.exit_codes import ExitCode
from glitchygames.fonts import FontManager
from glitchygames.fonts import font_loader as loader_module
from glitchygames.fonts.catalog import CORE_FACE_IDS, FontEntry, download_url, engine_catalog
from glitchygames.fonts.downloads import FONT_DOWNLOADS_VARIABLE
from glitchygames.fonts.fetch import font_client
from glitchygames.fonts.font_cache import (
    FONT_CACHE_READ_ONLY_ROOT_VARIABLE,
    FONT_CACHE_ROOT_VARIABLE,
)
from glitchygames.fonts.font_manager import TextFont, font_file_of, render_line
from glitchygames.fonts.resolver import (
    declared_font_ids,
    game_catalog,
    game_font_package,
    missing_fonts,
)
from glitchygames.input.input_devices import InputMode
from glitchygames.logical_names import logical_name
from glitchygames.recording import FONTS_HEADER_FIELD, post_input_event
from glitchygames.replay.tools.font_cache_tools import (
    font_cache_fill_on_the_game,
    font_credits_on_the_game,
)
from glitchygames.replay.tools.golden_traces import (
    SCREEN_RESOLUTION,
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
    deterministic_environment,
    discard_environment_events,
    press,
    release,
)
from glitchygames.scenes import SceneManager
from glitchygames.scenes.builtin_scenes.game_over_scene import CenteredLineSprite
from glitchygames.tracing import read_trace_result, write_trace
from tests.display_canvas import show_canvas_on_new_display
from tests.fonts.catalog_checks import store_filled_engine_faces
from tests.fonts.font_hosts import FontHosts
from tests.input.stand_in_devices import STAND_IN_PAD
from tests.running_game_support import (
    RunningGame,
    key_repeat_frames,
    pad_button,
    pad_button_handlers,
    running_game,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from glitchygames.scenes import Scene

PROJECT_ROOT = Path(__file__).resolve().parents[4]
REPLAY_FIXTURES_DIRECTORY = Path(__file__).resolve().parent / 'fixtures' / 'replays'
CLASSIC_GOLDEN = REPLAY_FIXTURES_DIRECTORY / 'golden-classic.jsonl.gz'
PAPYRUS_GOLDEN = REPLAY_FIXTURES_DIRECTORY / 'golden-papyrus.jsonl.gz'
# Another game's recording: the launcher must refuse it, not show the title screen
MR_MUNCHER_GOLDEN = PROJECT_ROOT / 'src/games/mr-muncher/tests/fixtures/replays/golden.jsonl.gz'
FRAME_SECONDS = 1 / 60
# Frames a screen runs before a test reads its pixels
IDLE_FRAMES = 30
SCREEN_SIZE = (800, 480)


def _start_display():
    if not pygame.get_init():
        pygame.init()
    # Reopen a display of another size too: the scenes size the pit floor from it, and under
    # pytest another test may have left any size (BUGS.md #211 item 7)
    display_surface = pygame.display.get_surface()
    if display_surface is None or display_surface.get_size() != SCREEN_SIZE:
        # The harness's canvas pattern on it: a new display is black, which its black-frame
        # guard fails
        show_canvas_on_new_display(size=SCREEN_SIZE)


def _face_name(text_font: TextFont) -> str:
    """Return the face name of a text font, which is a pygame.font or a pygame.freetype font.

    Args:
        text_font: The font.

    Returns:
        The face's name.

    Raises:
        TypeError: If the font is neither a pygame.font nor a pygame.freetype font.

    """
    face = text_font.font
    if not isinstance(face, (pygame.font.Font, pygame.freetype.Font)):
        message = f'the face is a stand-in with no name: {type(face).__name__}'
        raise TypeError(message)
    return face.name


def _pixels_of_color(
    *, surface: pygame.Surface, color: tuple[int, int, int]
) -> set[tuple[int, int]]:
    """Return where a surface shows exactly a color, fully opaque.

    Returns:
        The (x, y) of each such pixel.

    """
    width, height = surface.get_size()
    return {
        (x, y)
        for y in range(height)
        for x in range(width)
        if tuple(surface.get_at((x, y))) == (*color, 255)
    }


def _replay_arguments(recording: Path) -> list[str]:
    return ['--log-level', 'warning', '--replay-trace', str(recording), '--headless']


@contextlib.contextmanager
def _engine_run(mocker) -> Generator[None]:
    """Let an engine run end inside a test as it does in a process, then clean up after it."""
    # GameEngine._shutdown quits pygame; later tests on this worker still need it
    mocker.patch('pygame.quit')
    mocker.patch('pygame.display.quit')
    # --headless sets the SDL driver variables; the test's own values come back afterwards
    mocker.patch.dict(os.environ)
    SceneManager._reset()  # the engine starts from a fresh scene manager, as a process does
    try:
        yield
    finally:
        pygame.event.clear()
        SceneManager._reset()


@contextlib.contextmanager
def _title_screen(tmp_path: Path) -> Generator[GoldenTraceSceneManager]:
    """The real engine on the title screen, stepped a frame at a time by the test.

    Yields:
        The scene manager, with the title screen active.

    """
    with deterministic_environment(save_root=tmp_path):
        manager = GoldenTraceSceneManager.install()
        try:
            with command_line([
                '--windowed',
                '--resolution',
                SCREEN_RESOLUTION,
                '--log-level',
                'warning',
                '--input-mode',
                'joystick',
            ]):
                engine = GoldenTraceEngine(game=TitleScene)
            engine.install_game(scene_class=TitleScene)
            discard_environment_events()
            yield manager
        finally:
            pygame.event.clear()
            GoldenTraceSceneManager.uninstall()


def _running_title_screen(
    *, input_mode: InputMode
) -> contextlib.AbstractContextManager[tuple[RunningGame, TitleScene]]:
    """The title screen in the engine's frame harness (1/60 frames), a stand-in pad plugged in.

    Returns:
        The running game and its title screen, for the context's length (``running_game``).

    """
    return running_game(
        scene_class=TitleScene,
        input_mode=input_mode,
        stand_in_devices=(STAND_IN_PAD,),
        frame_seconds=FRAME_SECONDS,
    )


def _marks_seen_by_the_render_phase(sprites: list[GameChoiceCard], mocker) -> list[int]:
    """Note each sprite's ``dirty`` as its update (the render phase) starts: what the draw reads.

    The draw that follows clears a mark of 1, so after the frame only the screen shows it.

    Returns:
        The list the marks are noted in, in the order the sprites are updated.

    """
    marks: list[int] = []
    for sprite in sprites:
        update = sprite.update

        def note_then_update(*arguments, sprite=sprite, update=update, **keywords):
            marks.append(sprite.dirty)
            return update(*arguments, **keywords)

        mocker.patch.object(sprite, 'update', side_effect=note_then_update)
    return marks


def _run_frames(manager: GoldenTraceSceneManager, *events: pygame.event.Event) -> None:
    """Post each event before its own frame, then run one more frame (a switch lands there)."""
    for event in events:
        post_input_event(event)
        manager.dt = FRAME_SECONDS
        manager.run_frame()
    manager.dt = FRAME_SECONDS
    manager.run_frame()


class TestTheGameFlag:
    """``--game classic|papyrus`` runs that game's own main(), without the flag."""

    @pytest.mark.parametrize(
        ('game', 'game_module', 'version'),
        [
            ('classic', brave_adventurer_game, 'Brave Adventurer 1.0\n'),
            ('papyrus', papyrus_game, 'Brave Adventurer: Papyrus Edition 1.0\n'),
        ],
    )
    def test_the_game_flag_starts_that_game_without_its_flag(
        self, mocker, capsys, game, game_module, version
    ):
        """The game's own parser sees the arguments minus --game (it would refuse the flag)."""
        mocker.patch.object(game_module, 'GameEngine', GoldenTraceEngine)
        start = mocker.patch.object(GoldenTraceEngine, 'start')
        title_screen = mocker.spy(TitleScene, '__init__')
        with command_line(['--game', game, '--version']):
            with pytest.raises(SystemExit) as exit_info:
                brave_adventurer_modes.main()
            remaining_arguments = list(sys.argv)

        assert exit_info.value.code == ExitCode.SUCCESS
        assert capsys.readouterr().out == version
        assert remaining_arguments == ['record_golden_traces', '--version']
        start.assert_not_called()
        title_screen.assert_not_called()

    def test_an_unknown_game_is_an_error(self, capsys):
        with command_line(['--game', 'pong']), pytest.raises(SystemExit) as exit_info:
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.ARGUMENT_PARSER_ERROR
        error = capsys.readouterr().err
        assert "invalid choice: 'pong'" in error
        assert 'classic' in error
        assert 'papyrus' in error

    def test_the_games_are_each_games_own_main(self):
        assert {
            'classic': brave_adventurer.main,
            'papyrus': brave_adventurer_papyrus.main,
        } == GAMES_BY_NAME
        assert [choice.name for choice in GAME_CHOICES] == list(GAMES_BY_NAME)
        assert [choice.scene_class for choice in GAME_CHOICES] == [
            BraveAdventurerScene,
            PapyrusBraveAdventurerScene,
        ]

    def test_the_flag_wins_over_a_recordings_game(self, mocker):
        """--game with another game's recording: that game's own replay refuses it."""
        mocker.patch.object(brave_adventurer_game, 'GameEngine', GoldenTraceEngine)
        with (
            _engine_run(mocker),
            command_line(['--game', 'classic', *_replay_arguments(PAPYRUS_GOLDEN)]),
            pytest.raises(SystemExit) as exit_info,
        ):
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT


class TestRecordings:
    """A recording to replay starts the game it was made in, without the title screen."""

    @pytest.mark.parametrize(
        ('golden', 'game'), [(CLASSIC_GOLDEN, 'classic'), (PAPYRUS_GOLDEN, 'papyrus')]
    )
    def test_a_recording_names_its_game(self, golden, game):
        assert game_for_recording(path=golden) == game

    def test_a_recording_of_another_game_names_none(self):
        assert game_for_recording(path=MR_MUNCHER_GOLDEN) is None
        assert recorded_game(path=MR_MUNCHER_GOLDEN) == 'games.mr_muncher.game:MrMuncherScene'

    def test_an_unreadable_recording_names_no_game(self, tmp_path):
        assert game_for_recording(path=tmp_path / 'missing.jsonl.gz') is None

    def test_a_recording_without_a_game_names_none(self, tmp_path):
        """A recording made before logical names has no ``game`` in its header."""
        path = tmp_path / 'before-logical-names.jsonl.gz'
        trace = read_trace_result(path=CLASSIC_GOLDEN).trace
        del trace['game']
        write_trace(path=path, trace=trace)

        assert recorded_game(path=path) is None
        assert game_for_recording(path=path) is None

    def test_a_recording_without_a_game_is_refused_until_the_game_is_named(self, tmp_path, caplog):
        path = tmp_path / 'before-logical-names.jsonl.gz'
        trace = read_trace_result(path=CLASSIC_GOLDEN).trace
        del trace['game']
        write_trace(path=path, trace=trace)

        with command_line(_replay_arguments(path)), pytest.raises(SystemExit) as exit_info:
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        assert 'made before logical names' in caplog.text
        assert '--game classic or --game papyrus' in caplog.text

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('golden', 'game_module'),
        [(CLASSIC_GOLDEN, brave_adventurer_game), (PAPYRUS_GOLDEN, papyrus_game)],
    )
    def test_a_recording_starts_its_own_game(self, mocker, golden, game_module):
        """Each golden replays clean through the launcher: its own game ran, not the title."""
        mocker.patch.object(game_module, 'GameEngine', GoldenTraceEngine)
        title_screen = mocker.spy(TitleScene, '__init__')
        with (
            _engine_run(mocker),
            command_line(_replay_arguments(golden)),
            pytest.raises(SystemExit) as exit_info,
        ):
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.SUCCESS
        title_screen.assert_not_called()

    def test_a_recording_of_another_game_is_an_error(self, mocker, caplog):
        """A Mr. Muncher recording: a clear refusal naming both games, not the title screen."""
        title_screen = mocker.spy(TitleScene, '__init__')
        with (
            command_line(_replay_arguments(MR_MUNCHER_GOLDEN)),
            pytest.raises(SystemExit) as exit_info,
        ):
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.UNUSABLE_INPUT
        title_screen.assert_not_called()
        assert 'games.mr_muncher.game:MrMuncherScene' in caplog.text
        assert logical_name(scene_class=BraveAdventurerScene) in caplog.text
        assert logical_name(scene_class=PapyrusBraveAdventurerScene) in caplog.text

    def test_a_missing_recording_is_refused_by_the_engine(self, mocker, tmp_path):
        """With no header to read, the engine refuses it as it refuses any missing recording."""
        mocker.patch.object(launcher, 'GameEngine', GoldenTraceEngine)
        with (
            _engine_run(mocker),
            command_line(_replay_arguments(tmp_path / 'missing.jsonl.gz')),
            pytest.raises(SystemExit) as exit_info,
        ):
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.MISSING_INPUT


class ChooseThenQuit:
    """A supervisor playing a player on the title screen: Down, Space, then Q in the game."""

    def __init__(self: Self) -> None:
        """Hold the input, frame by frame (posted one frame ahead, as a player's arrives)."""
        self.events_by_frame: dict[int, pygame.event.Event] = {
            2: press(pygame.K_DOWN),
            3: release(pygame.K_DOWN),
            5: press(pygame.K_SPACE),
            6: release(pygame.K_SPACE),
            20: press(pygame.K_q),
        }

    def on_frame(self: Self, *, frame_number: int, scene: Scene | None) -> None:
        """Post the next frame's input (the Supervisor protocol's hook; the scene is unused)."""
        event = self.events_by_frame.get(frame_number + 1)
        if event is not None:
            post_input_event(event)


class TestTheTitleScreen:
    """The title screen offers both games and starts the chosen one in the same engine."""

    def test_the_title_screen_has_its_own_logical_name(self):
        assert logical_name(scene_class=TitleScene) == (
            'games.brave_adventurer_modes.title:TitleScene'
        )

    @pytest.mark.draws_frames
    def test_it_shows_both_games_with_how_each_differs(self, tmp_path):
        with _title_screen(tmp_path) as manager:
            scene = manager.active_scene
            assert isinstance(scene, TitleScene)
            cards = [sprite for sprite in scene.all_sprites if isinstance(sprite, GameChoiceCard)]

            assert [card.choice for card in cards] == list(GAME_CHOICES)
            assert [card.selected for card in cards] == [True, False]
            assert 'code' in GAME_CHOICES[0].description
            assert 'Egyptian' in GAME_CHOICES[1].description
            assert 'sprite-sheet' in GAME_CHOICES[1].description

    @pytest.mark.draws_frames
    def test_the_cards_are_drawn_in_tiny5(self, tmp_path):
        """The cards' fonts: the game's declared face, one cached font each, on its 8-px grid."""
        with _title_screen(tmp_path) as manager:
            scene = manager.active_scene
            assert isinstance(scene, TitleScene)
            cards = [sprite for sprite in scene.all_sprites if isinstance(sprite, GameChoiceCard)]

            assert all(card._name_font is game_font(size=32) for card in cards)
            assert all(card._description_font is game_font(size=16) for card in cards)
            for card in cards:
                for font in (card._name_font, card._description_font):
                    assert font.font.name == 'Tiny5'
                    assert font.point_size % 8 == 0

    @pytest.mark.draws_frames
    def test_the_title_lines_are_drawn_in_tiny5(self, tmp_path):
        """Each line is the face's own render at a multiple of 8 px, never a scaled image."""
        with _title_screen(tmp_path) as manager:
            scene = manager.active_scene
            assert isinstance(scene, TitleScene)
            lines = [s for s in scene.all_sprites if isinstance(s, CenteredLineSprite)]
            expected = [
                (TITLE_TEXT, HUD_SHADOW_COLOR, 48),
                (TITLE_TEXT, CHOSEN_NAME_COLOR, 48),
                (SUBTITLE_TEXT, HUD_TEXT_COLOR, 24),
                (HELP_TEXT, HUD_TEXT_COLOR, 16),
            ]
            assert len(lines) == len(expected)
            for line, (text, color, size) in zip(lines, expected, strict=True):
                drawn = render_line(font=game_font(size=size), text=text, color=color)
                assert pygame.image.tobytes(line.image, 'RGBA') == pygame.image.tobytes(
                    drawn, 'RGBA'
                ), text

    @pytest.mark.draws_frames
    def test_nothing_on_the_title_screen_is_clipped_or_overlaps(self, tmp_path):
        """Invariant, read on the screen after idle frames: every line whole and apart.

        Whatever the game's face measures: each line and card lies on the screen, the title,
        subtitle, cards and help never meet, each card's text fits inside it, and the screen
        shows every pixel of each line's ink (a clipped line would show fewer).
        """
        with _title_screen(tmp_path) as manager:
            scene = manager.active_scene
            assert isinstance(scene, TitleScene)
            for _ in range(IDLE_FRAMES):
                manager.dt = FRAME_SECONDS
                manager.run_frame()
            screen = required(pygame.display.get_surface(), what='the display')
            screen_rect = screen.get_rect()
            lines = [s for s in scene.all_sprites if isinstance(s, CenteredLineSprite)]
            cards = [s for s in scene.all_sprites if isinstance(s, GameChoiceCard)]
            # The title's shadow sits under the title by design: the title stands for both
            _, title, subtitle, help_line = lines
            apart = [title.rect.union(lines[0].rect), subtitle.rect, *(c.rect for c in cards)]
            apart.append(help_line.rect)
            for rect in (*apart, *(line.rect for line in lines)):
                assert screen_rect.contains(rect), rect
            for index, rect in enumerate(apart):
                assert rect.collidelist(apart[index + 1 :]) == -1, rect
            for card in cards:
                inner_width = card.rect.width - 2 * CARD_PADDING
                for font, text in (
                    (card._name_font, card.choice.title),
                    (card._description_font, card.choice.description),
                ):
                    assert font.size(text)[0] <= inner_width, text
            for line, color in (
                (title, CHOSEN_NAME_COLOR),
                (subtitle, HUD_TEXT_COLOR),
                (help_line, HUD_TEXT_COLOR),
            ):
                ink = _pixels_of_color(surface=line.image, color=color)
                on_screen = _pixels_of_color(surface=screen.subsurface(line.rect), color=color)
                assert ink
                assert on_screen == ink

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('keys', 'scene_class'),
        [
            ((), BraveAdventurerScene),
            ((pygame.K_DOWN,), PapyrusBraveAdventurerScene),
            ((pygame.K_RIGHT,), PapyrusBraveAdventurerScene),
            ((pygame.K_UP,), PapyrusBraveAdventurerScene),
            ((pygame.K_LEFT,), PapyrusBraveAdventurerScene),
            ((pygame.K_DOWN, pygame.K_DOWN), BraveAdventurerScene),
        ],
        ids=['classic', 'down', 'right', 'up-wraps', 'left-wraps', 'down-down'],
    )
    @pytest.mark.parametrize('choose_key', [pygame.K_SPACE, pygame.K_RETURN])
    def test_choosing_on_the_title_screen_starts_that_game(
        self, tmp_path, keys, scene_class, choose_key
    ):
        with _title_screen(tmp_path) as manager:
            moves = [event for key in keys for event in (press(key), release(key))]
            _run_frames(manager, *moves, press(choose_key))
            # The press only arms the choice: the game starts on its release
            assert isinstance(manager.active_scene, TitleScene)

            _run_frames(manager, release(choose_key))

            assert type(manager.active_scene) is scene_class
            assert (
                manager.active_scene.options
                is required(manager.game_engine, what="the manager's game engine").OPTIONS
            )

    @pytest.mark.draws_frames
    def test_a_release_without_its_press_on_the_title_screen_chooses_nothing(self, tmp_path):
        with _title_screen(tmp_path) as manager:
            _run_frames(manager, release(pygame.K_SPACE), press(pygame.K_a), release(pygame.K_a))

            assert isinstance(manager.active_scene, TitleScene)

    @pytest.mark.draws_frames
    def test_q_quits_on_its_press(self, tmp_path):
        with _title_screen(tmp_path) as manager:
            _run_frames(manager, press(pygame.K_q))

            assert manager.quit_requested
            assert isinstance(manager.active_scene, TitleScene)

    @pytest.mark.draws_frames
    def test_a_held_q_asks_to_quit_once(self, tmp_path, mocker):
        """Q held, with key repeat on: one QUIT for its press, none for SDL's repeats of it.

        A repeat is a press of a key already down, each here in a frame of its own
        (bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md).
        """
        with _title_screen(tmp_path) as manager:
            quit_events = mocker.spy(manager, 'on_quit_event')
            _run_frames(manager, press(pygame.K_q), press(pygame.K_q), press(pygame.K_q))

            assert quit_events.call_count == 1

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_ESCAPE, pygame.K_p], ids=['Escape', 'P'])
    def test_escape_and_p_do_nothing_on_the_title_screen(self, tmp_path, key):
        """The browser's touch Pause button sends P (Escape before 2026-12-19): neither quits."""
        with _title_screen(tmp_path) as manager:
            _run_frames(manager, press(key))
            _run_frames(manager, release(key))

            assert not manager.quit_requested
            assert isinstance(manager.active_scene, TitleScene)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('input_mode', [InputMode.CONTROLLER, InputMode.JOYSTICK])
    def test_a_gamepad_chooses_with_the_d_pad_and_a(self, input_mode):
        """The engine dispatches an opened pad's buttons to the scene's handlers."""
        with _running_title_screen(input_mode=input_mode) as (game, scene):
            for button_number, pressed in (
                (pygame.CONTROLLER_BUTTON_DPAD_DOWN, True),
                (pygame.CONTROLLER_BUTTON_DPAD_DOWN, False),
                (pygame.CONTROLLER_BUTTON_A, True),
            ):
                game.run_frame(
                    pad_button(input_mode=input_mode, button=button_number, pressed=pressed)
                )
            # The press only arms the choice: nothing is switched to yet
            assert game.manager.active_scene is scene

            game.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_A, pressed=False)
            )

            assert isinstance(game.manager.active_scene, PapyrusBraveAdventurerScene)
            # The game chosen draws its first frame
            game.settle(frames=1)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'quit_button', [pygame.CONTROLLER_BUTTON_B, pygame.CONTROLLER_BUTTON_BACK]
    )
    def test_a_gamepads_b_or_back_quits(self, quit_button):
        with _running_title_screen(input_mode=InputMode.CONTROLLER) as (game, _scene):
            game.run_frame(
                pad_button(input_mode=InputMode.CONTROLLER, button=quit_button, pressed=True)
            )

            # Posted by the press, for the next frame's events
            assert [event.type for event in pygame.event.get()] == [pygame.QUIT]

    @pytest.mark.draws_frames
    def test_moving_redraws_both_cards(self, mocker):
        with _running_title_screen(input_mode=InputMode.CONTROLLER) as (game, scene):
            cards = [sprite for sprite in scene.all_sprites if isinstance(sprite, GameChoiceCard)]
            images_before = [pygame.image.tobytes(card.image, 'RGBA') for card in cards]
            # Each card's mark to redraw, read in the render phase (before the draw clears it)
            marked = _marks_seen_by_the_render_phase(cards, mocker)

            game.run_frame(
                pad_button(
                    input_mode=InputMode.CONTROLLER,
                    button=pygame.CONTROLLER_BUTTON_DPAD_UP,
                    pressed=True,
                )
            )

            assert [card.selected for card in cards] == [False, True]
            assert marked == [1, 1]
            assert [pygame.image.tobytes(card.image, 'RGBA') for card in cards] != images_before

    @pytest.mark.draws_frames
    def test_an_unbound_gamepad_button_does_nothing(self, mocker):
        with _running_title_screen(input_mode=InputMode.CONTROLLER) as (game, scene):
            pressed_handler, released_handler = pad_button_handlers(input_mode=InputMode.CONTROLLER)
            pressed = mocker.spy(scene, pressed_handler)
            released = mocker.spy(scene, released_handler)

            for is_pressed in (True, False):
                game.run_frame(
                    pad_button(
                        input_mode=InputMode.CONTROLLER,
                        button=pygame.CONTROLLER_BUTTON_X,
                        pressed=is_pressed,
                    )
                )

            assert pressed.call_count == 1
            assert released.call_count == 1
            assert [card.selected for card in scene.cards] == [True, False]
            assert game.manager.active_scene is scene
            assert scene.next_scene is None
            assert not pygame.event.get(pygame.QUIT)
            assert not game.manager.quit_requested

    def test_the_title_screen_draws_into_the_groups_it_is_given(self):
        _start_display()
        groups = pygame.sprite.LayeredDirty()

        scene = TitleScene(options={}, groups=groups)

        assert scene.all_sprites is groups
        assert set(scene.cards) <= set(groups)

    def test_the_version_flag_still_works(self, mocker, capsys):
        mocker.patch.object(launcher, 'GameEngine', GoldenTraceEngine)
        start = mocker.patch.object(GoldenTraceEngine, 'start')
        for version_flag in ('-v', '--version'):
            with command_line([version_flag]), pytest.raises(SystemExit) as exit_info:
                brave_adventurer_modes.main()

            assert exit_info.value.code == ExitCode.SUCCESS
            assert capsys.readouterr().out == 'Brave Adventurer 1.0\n'
        start.assert_not_called()

    def test_the_help_names_the_game_flag(self, mocker, capsys):
        mocker.patch.object(launcher, 'GameEngine', GoldenTraceEngine)
        with command_line(['--help']), pytest.raises(SystemExit) as exit_info:
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.SUCCESS
        assert '--game {classic,papyrus}' in capsys.readouterr().out

    def test_without_a_game_or_a_recording_the_title_screen_starts(self, mocker):
        started_games = []

        class RecordingEngine:
            def __init__(self, *, game):
                started_games.append(game)

            def start(self):
                started_games.append('started')

        mocker.patch.object(launcher, 'GameEngine', RecordingEngine)
        with command_line(['--log-level', 'warning']):
            brave_adventurer_modes.main()

        assert started_games == [TitleScene, 'started']

    @pytest.mark.draws_frames
    def test_a_recording_made_from_the_launcher_replays_through_it(self, mocker, tmp_path):
        """It names the title screen first, then the game; the launcher replays it from there.

        The live session gets the test harness's fixed dt (tests/live_frame_time.py). Measured, each
        frame's dt is wall-clock time (the frame after the switch to the game holds the game's
        construction, 30 ms or so, different on every run), and Papyrus's scarabs bob by the dt
        they accumulate, so every run, on either driver, presented different frames.
        """
        recording = tmp_path / 'from-the-title.jsonl.gz'
        with (
            _engine_run(mocker),
            deterministic_environment(save_root=tmp_path / 'saves'),
        ):
            manager = GoldenTraceSceneManager.install()
            with command_line([
                '--windowed',
                '--resolution',
                SCREEN_RESOLUTION,
                '--log-level',
                'warning',
                '--record-trace',
                str(recording),
            ]):
                engine = GoldenTraceEngine(game=TitleScene)
            manager.add_supervisor(supervisor=ChooseThenQuit())
            discard_environment_events()
            engine.start()

        trace = read_trace_result(path=recording).trace
        scenes = [frame['scene'] for frame in trace['frames']]
        assert trace['game'] == logical_name(scene_class=TitleScene)
        # The recording pins the declared face as it resolved: by id and its file's SHA-256
        [tiny5] = [
            entry for entry in trace[FONTS_HEADER_FIELD] if entry['font_id'] == 'tiny5-regular'
        ]
        catalog = game_catalog(game_package='brave_adventurer_core')
        assert catalog is not None
        assert (
            tiny5['sha256']
            == required(catalog.entry(font_id='tiny5-regular'), what='Tiny5').files[0].sha256
        )
        assert scenes[0] == TitleScene.__name__
        assert scenes[-1] == PapyrusBraveAdventurerScene.__name__
        assert recorded_game(path=recording) == logical_name(scene_class=TitleScene)
        assert game_for_recording(path=recording) is None

        mocker.patch.object(launcher, 'GameEngine', GoldenTraceEngine)
        with (
            _engine_run(mocker),
            command_line(_replay_arguments(recording)),
            pytest.raises(SystemExit) as exit_info,
        ):
            brave_adventurer_modes.main()

        assert exit_info.value.code == ExitCode.SUCCESS


class TestHeldKeysOnTheTitleScreen:
    """A held key on the title screen: the arrows repeat, every other key acts once."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('key', 'step'),
        [(pygame.K_DOWN, 1), (pygame.K_RIGHT, 1), (pygame.K_UP, -1), (pygame.K_LEFT, -1)],
        ids=['Down', 'Right', 'Up', 'Left'],
    )
    def test_a_held_arrow_moves_the_choice_on_every_repeat(self, key, step):
        """An arrow held with SDL's repeats moves the choice for the press and for each repeat.

        The choice is read after every frame: it changes on the press's frame and on each
        repeat's, and on no other (the menu has two cards, so only the frame-by-frame
        sequence tells one move from six).
        """
        with _running_title_screen(input_mode=InputMode.JOYSTICK) as (game, scene):
            game.settle(frames=1)
            frames = 40
            moving_frames = {0, *key_repeat_frames(frames=frames)}
            assert len(moving_frames) > 1
            choice = scene.selected_index
            seen: list[int] = []

            def note_the_choice(frame: int) -> None:
                seen.append(scene.selected_index)

            game.hold_key(key, frames=frames, after_each_frame=note_the_choice)

            expected: list[int] = []
            for frame in range(frames):
                if frame in moving_frames:
                    choice = (choice + step) % len(GAME_CHOICES)
                expected.append(choice)
            assert seen == expected

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_SPACE, pygame.K_RETURN], ids=['Space', 'Return'])
    def test_a_held_choose_key_arms_the_choice_once(self, mocker, key):
        """Choose, held with SDL's repeats, still acts once (only the arrows opt into repeats)."""
        with _running_title_screen(input_mode=InputMode.JOYSTICK) as (game, scene):
            game.settle(frames=1)
            pressed = mocker.spy(scene, '_on_action_pressed')
            started = mocker.patch.object(scene, 'start_chosen_game')

            game.hold_key(key, frames=40)

            assert pressed.call_count == 1
            started.assert_called_once_with()

    @pytest.mark.draws_frames
    def test_a_held_q_quits_once(self, mocker):
        """Q held with SDL's repeats asks the scene manager to quit once."""
        with _running_title_screen(input_mode=InputMode.JOYSTICK) as (game, scene):
            game.settle(frames=1)
            quit_request = mocker.spy(scene.scene_manager, 'quit')

            game.hold_key(pygame.K_q, frames=40)

            assert quit_request.call_count == 1


class TestTheGamesFonts:
    """Brave's faces: its own catalog's Tiny5, declared with its fallback and Vera."""

    @pytest.mark.parametrize(
        'entry_class', [TitleScene, BraveAdventurerScene, PapyrusBraveAdventurerScene]
    )
    def test_every_entry_reads_the_one_catalog_in_brave_adventurer_core(self, entry_class):
        """The launcher, classic and Papyrus (so their replays) name the same catalog package."""
        assert entry_class.FONT_CATALOG_PACKAGE == 'brave_adventurer_core'
        assert game_font_package(game_class=entry_class) == 'brave_adventurer_core'
        catalog = game_catalog(game_package='brave_adventurer_core')
        assert catalog is not None
        # The game's face is in it (only there), and every declared face is checked at start
        assert catalog.entry(font_id='tiny5-regular') is not None
        assert engine_catalog().entry(font_id='tiny5-regular') is None
        assert declared_font_ids(game_class=entry_class, font_name_option=None) == (
            'tiny5-regular',
            'vera',
        )

    def test_the_title_screen_declares_tiny5_and_vera_not_the_fallback(self):
        """The launcher's first scene declares the faces, so its loading screen fetches them.

        Tiny5 (the game's own catalog, downloaded) and Vera (the engine's own). Not Press Start
        2P, the pixel role's face that draws Tiny5's text when it cannot be had: the fallback
        chain finds it undeclared, and declaring it would make it required.
        """
        assert TitleScene.FONTS == ('tiny5-regular', 'vera')

    def test_a_title_screen_built_with_no_engine_draws_tiny5(self):
        """The game names its catalog to the font lookup (``game_font``): no engine is needed."""
        _start_display()
        assert current_context().value(slot=CURRENT_ENGINE_SLOT).engine is None

        scene = TitleScene(options={})

        title_font = game_font(size=TITLE_SIZE)
        assert (_face_name(title_font), title_font.point_size) == ('Tiny5', TITLE_SIZE)
        assert scene.cards
        for card in scene.cards:
            assert _face_name(card._name_font) == 'Tiny5'
            assert _face_name(card._description_font) == 'Tiny5'

    def test_the_title_screen_names_tiny5_as_the_screen_font(self):
        """The launcher is the class the engine is given: its games' engine screens read it."""
        assert TitleScene.SCREEN_FONT == 'tiny5-regular'


class TestTheGamesFontCredits:
    """``font-credits`` on each game lists the face it draws with, its designer and copyright."""

    @pytest.mark.parametrize(
        'game', [TitleScene, BraveAdventurerScene, PapyrusBraveAdventurerScene]
    )
    def test_the_credits_list_tiny5_with_its_designer_and_copyright(self, game, capsys):
        assert font_credits_on_the_game(options={'font_name': 'Vera'}, game=game) == (
            ExitCode.SUCCESS
        )

        lines = capsys.readouterr().out.splitlines()
        heading = 'Tiny5 (tiny5-regular, OFL-1.1), designed by Stefan Schmidt'
        assert heading in lines
        assert lines[lines.index(heading) + 1] == (
            '    Copyright 2026 The Tiny5 Project Authors (https://github.com/Gissio/font_Tiny5)'
        )
        # The fallback is not declared, so not credited as one of the game's faces
        assert not [line for line in lines if 'press-start-2p-regular' in line]


# --- the engine downloads the game's face (the owner, 2026-12-07: "download it through the
# engine, to test that layer"): a real start, an empty cache, the hosts behind a test transport

TINY5_ID = 'tiny5-regular'
PRESS_START_ID = 'press-start-2p-regular'
TITLE_SIZE = 48
# Long enough for the title screen to have drawn every line at least once
CAPTURE_FRAME = 5


def _tiny5_entry() -> FontEntry:
    catalog = required(game_catalog(game_package=GAME_FONT_CATALOG_PACKAGE), what='the catalog')
    return required(catalog.entry(font_id=TINY5_ID), what='Tiny5')


def _tiny5_url() -> str:
    return download_url(source=_tiny5_entry().files[0].sources[0], file_format='ttf')


class MissingTiny5(BaseModel):
    """How Tiny5 goes missing at a launch: the options given, what the host has, if it is asked."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    arguments: tuple[str, ...]
    served: bool
    asked: bool


@pytest.fixture
def pinned_tiny5(filled_font_cache: Path) -> bytes:
    """Return Tiny5's pinned bytes, as the fill stored them (the tests never download).

    Returns:
        The file's bytes, of the SHA-256 the catalog pins.
    """
    pinned = _tiny5_entry().files[0].sha256
    for path in (filled_font_cache / 'fonts' / TINY5_ID).glob('*'):
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() == pinned:
            return content
    pytest.fail(
        f'the filled font cache {filled_font_cache} holds no {TINY5_ID} of SHA-256 {pinned}'
    )


class CaptureThenQuit:
    """A supervisor: once the title screen has drawn, note what it shows, then press Q."""

    def __init__(self: Self) -> None:
        """Nothing captured yet."""
        self.screen: pygame.Surface | None = None
        self.title_font_file: Path | None = None
        self.lines: list[CenteredLineSprite] = []

    def on_frame(self: Self, *, frame_number: int, scene: Scene | None) -> None:
        """At the capture frame: the screen, the title's font file and the lines; then quit."""
        if frame_number != CAPTURE_FRAME:
            return
        self.screen = required(pygame.display.get_surface(), what='the display').copy()
        self.title_font_file = font_file_of(font=game_font(size=TITLE_SIZE))
        if scene is not None:
            self.lines = [s for s in scene.all_sprites if isinstance(s, CenteredLineSprite)]
        post_input_event(press(pygame.K_q))


@pytest.fixture
def empty_font_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker) -> Path:
    """An empty cache root of the test's own, downloads allowed (to the doubles only).

    Returns:
        The cache root.
    """
    root = tmp_path / 'font-cache'
    monkeypatch.setenv(FONT_CACHE_ROOT_VARIABLE, str(root))
    monkeypatch.delenv(FONT_CACHE_READ_ONLY_ROOT_VARIABLE, raising=False)
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    # The test windows are hidden and answer nothing (Tiny5 is redistributable: never asked)
    mocker.patch.object(loader_module, 'player_can_answer', return_value=False)
    mocker.patch('glitchygames.clock.raw_sleep')
    return root


def _hosts_serving(*, content: bytes | None, mocker) -> FontHosts:
    """Every download session's client talks to doubles serving Tiny5's file (None: nothing).

    Returns:
        The doubles.
    """
    hosts = FontHosts()
    if content is not None:
        hosts.serve_jsdelivr(url=_tiny5_url(), content=content)
    mocker.patch(
        'glitchygames.fonts.session.font_client',
        side_effect=lambda: font_client(transport=hosts.transport()),
    )
    return hosts


def _start_the_title_screen(
    *, mocker, tmp_path: Path, extra_arguments: tuple[str, ...] = ()
) -> CaptureThenQuit:
    """Start the real engine on the launcher, as `brave-adventurer` does, until Q.

    Returns:
        What the supervisor captured.
    """
    supervisor = CaptureThenQuit()
    with _engine_run(mocker), deterministic_environment(save_root=tmp_path / 'saves'):
        manager = GoldenTraceSceneManager.install()
        with command_line([
            '--windowed',
            '--resolution',
            SCREEN_RESOLUTION,
            '--log-level',
            'warning',
            *extra_arguments,
        ]):
            engine = GoldenTraceEngine(game=TitleScene)
        manager.add_supervisor(supervisor=supervisor)
        discard_environment_events()
        engine.start()
    return supervisor


def _title_line(supervisor: CaptureThenQuit) -> CenteredLineSprite:
    """Return the title (the shadow, the title, the subtitle, the help: the screen's order).

    Returns:
        The title's line.
    """
    assert len(supervisor.lines) == 4
    return supervisor.lines[1]


class TestTheEngineDownloadsTheGamesFace:
    """From an empty font cache, the engine's own download layer makes Tiny5 ready, then draws it.

    The font loader (fonts/font_loader.py), its download session (fonts/session.py), the fetcher
    and the cache's verified write all run as in a player's first launch; only the network is a
    double (tests/fonts/font_hosts.py) serving the bytes the catalog pins.
    """

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    def test_a_first_launch_downloads_tiny5_verifies_it_and_draws_with_it(
        self, empty_font_cache, pinned_tiny5, mocker, tmp_path
    ):
        content = pinned_tiny5
        hosts = _hosts_serving(content=content, mocker=mocker)
        assert missing_fonts(font_ids=(TINY5_ID,), game_package=GAME_FONT_CATALOG_PACKAGE)

        supervisor = _start_the_title_screen(mocker=mocker, tmp_path=tmp_path)

        # Asked once, stored under the empty root, and verified: nothing is missing now
        assert hosts.requested == [_tiny5_url()]
        stored = list((empty_font_cache / 'fonts' / TINY5_ID).glob('*.ttf'))
        assert [path.read_bytes() for path in stored] == [content]
        assert missing_fonts(font_ids=(TINY5_ID,), game_package=GAME_FONT_CATALOG_PACKAGE) == ()
        # The game drew with the downloaded file, read off the screen
        assert supervisor.title_font_file is not None
        assert supervisor.title_font_file.is_relative_to(empty_font_cache)
        title = _title_line(supervisor)
        # The engine has ended: game_font still reads Brave's catalog (it names the package)
        expected = render_line(
            font=game_font(size=TITLE_SIZE),
            text=TITLE_TEXT,
            color=CHOSEN_NAME_COLOR,
        )
        assert pygame.image.tobytes(title.image, 'RGBA') == pygame.image.tobytes(expected, 'RGBA')
        screen = required(supervisor.screen, what='the captured screen')
        ink = _pixels_of_color(surface=title.image, color=CHOSEN_NAME_COLOR)
        assert ink
        assert _pixels_of_color(surface=screen.subsurface(title.rect), color=CHOSEN_NAME_COLOR) == (
            ink
        )

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.parametrize(
        'case',
        [
            # The host has no such file (404): asked once, nothing stored
            MissingTiny5(arguments=(), served=False, asked=True),
            # The player turned downloads off: the host is never asked, though it has the file
            MissingTiny5(arguments=('--no-font-downloads',), served=True, asked=False),
        ],
        ids=['the-download-fails', 'downloads-refused'],
    )
    @pytest.mark.expected_log('WARNING', 'game.fonts', TINY5_ID, count=1)
    def test_without_tiny5_the_fallback_policy_draws_press_start_2p(
        self, empty_font_cache, pinned_tiny5, mocker, tmp_path, case
    ):
        """--missing-fonts fallback: the pixel role's core face draws the game's text.

        Press Start 2P downloads on demand like Tiny5 (only Vera ships): here an earlier launch
        left it in the cache.
        """
        store_filled_engine_faces(root=empty_font_cache, font_ids=(PRESS_START_ID,))
        hosts = _hosts_serving(content=pinned_tiny5 if case.served else None, mocker=mocker)

        supervisor = _start_the_title_screen(
            mocker=mocker,
            tmp_path=tmp_path,
            extra_arguments=('--missing-fonts', 'fallback', *case.arguments),
        )

        assert hosts.requested == ([_tiny5_url()] if case.asked else [])
        assert not (tmp_path / 'font-cache' / 'fonts' / TINY5_ID).exists()
        # The file drawn is Press Start 2P's cached copy
        assert supervisor.title_font_file is not None
        press_start = required(engine_catalog().entry(font_id=PRESS_START_ID), what='the face')
        assert hashlib.sha256(supervisor.title_font_file.read_bytes()).hexdigest() == (
            press_start.files[0].sha256
        )
        expected = render_line(
            font=FontManager.text_font(
                font_config={'font_name': PRESS_START_ID, 'font_size': TITLE_SIZE}
            ),
            text=TITLE_TEXT,
            color=CHOSEN_NAME_COLOR,
        )
        title = _title_line(supervisor)
        assert pygame.image.tobytes(title.image, 'RGBA') == pygame.image.tobytes(expected, 'RGBA')

    @pytest.mark.draws_frames
    @pytest.mark.frames_vary(
        reason='how many chunks arrive in each loader frame follows the real counter'
    )
    @pytest.mark.expected_log('ERROR', 'game.fonts', 'cannot start')
    def test_without_tiny5_the_default_policy_refuses_to_start(
        self, empty_font_cache, mocker, tmp_path, capsys
    ):
        """--missing-fonts error (the default, decision 15): no frame, the font and the fixes."""
        _hosts_serving(content=None, mocker=mocker)

        with pytest.raises(SystemExit) as exit_information:
            _start_the_title_screen(mocker=mocker, tmp_path=tmp_path)

        assert exit_information.value.code == ExitCode.SERVICE_UNAVAILABLE
        standard_error = capsys.readouterr().err
        assert TINY5_ID in standard_error
        assert '--missing-fonts fallback' in standard_error


class TestTheFontCacheFill:
    """``font-cache-fill`` on Brave fetches its own catalog's face (the doubles, no network)."""

    @pytest.mark.parametrize(
        'game', [TitleScene, BraveAdventurerScene, PapyrusBraveAdventurerScene]
    )
    def test_the_fill_fetches_tiny5_into_the_cache(
        self, empty_font_cache, pinned_tiny5, game, capsys
    ):
        # The core faces an earlier fill downloaded (their hosts are not these doubles)
        store_filled_engine_faces(root=empty_font_cache, font_ids=CORE_FACE_IDS)
        hosts = FontHosts()
        hosts.serve_jsdelivr(url=_tiny5_url(), content=pinned_tiny5)

        status = font_cache_fill_on_the_game(
            options={}, game=game, client_factory=lambda: font_client(transport=hosts.transport())
        )

        assert status == ExitCode.SUCCESS
        assert hosts.requested == [_tiny5_url()]
        assert f'fetched {TINY5_ID}' in capsys.readouterr().out.splitlines()
        assert missing_fonts(font_ids=(TINY5_ID,), game_package=GAME_FONT_CATALOG_PACKAGE) == ()


@pytest.mark.draws_frames
def test_one_escape_asks_for_no_quit(mocker):
    """One Esc, pressed then let go, asks for no quit: Escape does nothing on the title.

    Each half counts (``RunningGame.quits_asked_for_by``): the base scene's quit on Esc's release
    never fires here
    (bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md).
    """
    with _running_title_screen(input_mode=InputMode.JOYSTICK) as (game, scene):
        releases = mocker.spy(scene, 'on_key_up_event')

        if not isinstance(game.manager.active_scene, TitleScene):
            pytest.fail(f'The title screen is not up: {game.manager.active_scene}')

        assert game.quits_asked_for_by(pygame.K_ESCAPE) == (0, 0)
        # The release arrived
        assert releases.call_count == 1
