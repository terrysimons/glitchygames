"""The harness runs every game a test starts with ``--no-unhandled-events``.

These tests read the options of games that run (the engine's, its scene's, and a child's, by the
recording it makes or by how it ends), never the harness's source
(tests/unhandled_events_raise.py). Without the flag a test passes while its scene drops events
nobody handles, which hid that plain scenes raised on key chords and window focus
(bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md).
"""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.engine.game_engine import current_engine
from glitchygames.events.base import HashableEvent, UnhandledEventError
from glitchygames.exit_codes import ExitCode
from glitchygames.replay.tools.children import replay_recording_headless
from glitchygames.scenes import Scene
from glitchygames.tracing import read_trace_result
from tests.inner_pytest_run import run_inner_pytest
from tests.replay.replay_helpers import rewrite_recording
from tests.stand_in_games import (
    record_stand_in_game,
    use_stand_in_game,
    write_stand_in_game_with_a_players_default,
)
from tests.world.frame_harness import running_scene

if TYPE_CHECKING:
    from typing import Any

    from glitchygames.scenes import SceneManager

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

INNER_RUN_TIMEOUT_SECONDS = 120.0
# The frame of a stand-in game's recording given a mouse wheel turn
MOUSE_WHEEL_FRAME = 5
ALLOWED_REASON = 'checks the run a player gets'


class NoMouseScene(Scene):
    """A stand-in game with no handler for the mouse's motion."""

    NAME = 'No Mouse'
    VERSION = '1.0'


def run_a_frame_with_mouse_motion(*, manager: SceneManager) -> None:
    """Post one mouse motion and run one frame step of the live loop."""
    frame_start_seconds = manager.begin_frames()
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEMOTION, pos=(8, 8), rel=(1, 0), buttons=(0, 0, 0))
    )
    manager.run_frame_step(frame_start_seconds=frame_start_seconds, paced=False)


def test_a_running_game_has_the_flag_and_raises_on_an_unhandled_event():
    """No test asked for it: the engine's and the scene's options have it, and it works."""
    with running_scene(NoMouseScene) as manager:
        assert current_engine().options['no_unhandled_events'] is True
        assert manager.active_scene is not None
        assert manager.active_scene.options['no_unhandled_events'] is True

        with pytest.raises(UnhandledEventError):
            run_a_frame_with_mouse_motion(manager=manager)


@pytest.mark.unhandled_events_allowed(reason=ALLOWED_REASON)
@pytest.mark.draws_frames
def test_a_test_that_opts_out_runs_its_game_as_a_player_does():
    """The flag is off by default for players: the event is dropped without a word."""
    with running_scene(NoMouseScene) as manager:
        assert current_engine().options['no_unhandled_events'] is False

        run_a_frame_with_mouse_motion(manager=manager)


def test_the_shared_child_launchers_run_their_games_with_the_flag(tmp_path, monkeypatch):
    """A child that records has it, and so does one replaying a recording made without it.

    The recording holds the options its child ran with. A replaying child writes none, so its
    game shows it: given the recording with the option off, as every committed one has it, and
    one mouse wheel turn its scene has no handler for, it ends on that event.
    """
    install_directory = tmp_path / 'site-packages'
    install_directory.mkdir()
    # Its own default is the player's, so only the launchers can give it the flag
    game = write_stand_in_game_with_a_players_default(directory=install_directory)
    use_stand_in_game(install_directory=install_directory, monkeypatch=monkeypatch)

    recording_path = record_stand_in_game(game=game, path=tmp_path / 'rally.jsonl.gz')
    assert read_trace_result(path=recording_path).trace['options']['no_unhandled_events'] is True

    def turn_the_flag_off_and_turn_the_wheel(trace: dict[str, Any]) -> None:
        trace['options']['no_unhandled_events'] = False
        trace['frames'][MOUSE_WHEEL_FRAME]['event_batches'][0].append({
            **HashableEvent(pygame.MOUSEWHEEL, x=0, y=1, flipped=False).to_json(),
            'origin': 'external',
        })

    rewrite_recording(recording_path=recording_path, change=turn_the_flag_off_and_turn_the_wheel)
    completed = replay_recording_headless(console_script=game.console_script, path=recording_path)

    assert completed.returncode == ExitCode.INTERNAL_ERROR, completed.stdout
    assert 'UnhandledEventError: Unhandled event: MouseWheel' in completed.stdout


# An item a collector makes, as the golden replays' ReplayItem is: no fixture reaches it
COLLECTOR_CONFTEST = textwrap.dedent(
    """
    import pytest

    from glitchygames.engine.game_engine import current_engine
    from glitchygames.replay.tools.children import headless_replay_arguments
    from glitchygames.scenes import Scene
    from tests.world.frame_harness import running_scene


    class RunsAGame(pytest.Item):
        def runtest(self):
            with running_scene(Scene):
                assert current_engine().options['no_unhandled_events'] is True
            replayed = headless_replay_arguments(recording=self.path)
            assert '--no-unhandled-events' in replayed


    class ItemFile(pytest.File):
        def collect(self):
            yield RunsAGame.from_parent(self, name='runs_a_game')


    def pytest_collect_file(file_path, parent):
        if file_path.suffix == '.item':
            return ItemFile.from_parent(parent, path=file_path)
        return None
    """
)
# The flag is each test's own: gone for a test that opts out, though the test before it had it, and
# back for the next one. An opt-out needs a reason in words
INNER_OPT_OUT_TESTS = textwrap.dedent(
    """
    import pytest

    from glitchygames.engine.game_engine import current_engine
    from glitchygames.scenes import Scene
    from tests.world.frame_harness import running_scene


    def flag_of_a_running_game():
        with running_scene(Scene):
            return current_engine().options['no_unhandled_events']


    def test_a_has_the_flag():
        assert flag_of_a_running_game() is True


    @pytest.mark.unhandled_events_allowed(reason='a run without the flag')
    def test_b_opted_out():
        assert flag_of_a_running_game() is False


    def test_c_the_next_test_has_it_again():
        assert flag_of_a_running_game() is True


    @pytest.mark.unhandled_events_allowed
    def test_d_opted_out_without_a_reason():
        pass


    @pytest.mark.unhandled_events_allowed(reason=None)
    def test_e_opted_out_with_no_reason_in_words():
        pass


    @pytest.mark.unhandled_events_allowed(reason=' ')
    def test_f_opted_out_with_a_blank_reason():
        pass
    """
)


def test_an_item_a_collector_makes_runs_its_game_with_the_flag(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
):
    """The harness sets it for every item, not only for test functions."""
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    pytester.makeconftest(COLLECTOR_CONFTEST)
    item_file = pytester.path / 'game.item'
    item_file.write_text('', encoding='utf-8')

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(item_file)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=1)


def test_an_opt_out_lasts_one_test_and_needs_a_reason(pytester: pytest.Pytester):
    """The flag goes and comes back around an opted-out test; a marker with no reason fails."""
    tests = pytester.makepyfile(test_inner_opt_out=INNER_OPT_OUT_TESTS)

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(tests)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=3, errors=3)
    result.stdout.fnmatch_lines([
        f'*{test_name} is marked unhandled_events_allowed without a reason*'
        for test_name in (
            'test_d_opted_out_without_a_reason',
            'test_e_opted_out_with_no_reason_in_words',
            'test_f_opted_out_with_a_blank_reason',
        )
    ])


# Each test starts stand-in games in processes of their own, the player's default in each unless
# said: the first through a command, the second through a replay tool's child (a grandchild)
INNER_CHILD_GAME_TESTS = textwrap.dedent(
    """
    import os
    import sys

    import pytest

    from glitchygames.process import OutputCapture, run_command
    from tests.stand_in_games import (
        use_stand_in_game,
        write_stand_in_game,
        write_stand_in_game_with_a_players_default,
    )


    @pytest.fixture
    def run_child_game(tmp_path, monkeypatch):
        def run(*, write=write_stand_in_game_with_a_players_default, flags=(), tool=False):
            game = write(directory=tmp_path)
            use_stand_in_game(install_directory=tmp_path, monkeypatch=monkeypatch)
            recording = str(tmp_path / 'run.jsonl.gz')
            options = ['--headless', '--target-fps', '0', '--resolution', '320x240', *flags]
            program = ['-c', f'import {game.package}; {game.package}.main()']
            if tool:
                program = ['-m', 'glitchygames', 'record-trace', game.console_script, recording]
                options = ['--', *options[1:]]
            finished = run_command(
                command=[sys.executable, *program, *options],
                environment={**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy'},
                timeout_seconds=60,
                capture_output=OutputCapture.TOGETHER,
            )
            assert finished.returncode == 0, finished.stdout

        return run


    def test_a_without_the_flag(run_child_game):
        run_child_game()


    def test_b_without_the_flag_through_a_tool(run_child_game):
        run_child_game(tool=True)


    @pytest.mark.unhandled_events_allowed(reason='a run without the flag')
    def test_c_opted_out(run_child_game):
        run_child_game()


    def test_d_starts_no_game_after_the_opted_out_one():
        pass


    def test_e_the_flag_in_its_command(run_child_game):
        run_child_game(flags=('--no-unhandled-events',))


    def test_f_the_games_own_default(run_child_game):
        run_child_game(write=write_stand_in_game, tool=True)
    """
)


def test_a_child_game_without_the_flag_fails_the_test_that_started_it(pytester: pytest.Pytester):
    """By the running game's option, however it was started; a test that opts out is let be."""
    tests = pytester.makepyfile(test_inner_child_games=INNER_CHILD_GAME_TESTS)

    result = run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(tests)],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )

    # Every test body passes; the guard then fails two of them as they are torn down
    result.assert_outcomes(passed=6, errors=2)
    for test_name in ('test_a_without_the_flag', 'test_b_without_the_flag_through_a_tool'):
        result.stdout.fnmatch_lines([
            f'*::{test_name} started a game in a child process without --no-unhandled-events*',
            '*stand_in_rally:StandInRallyScene: *',
        ])
