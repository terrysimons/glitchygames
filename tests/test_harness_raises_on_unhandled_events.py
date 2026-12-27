"""The harness runs every game a test starts with ``--no-unhandled-events``.

These tests read the options of games that run (the engine's, its scene's, and a child's, by the
recording it makes or by how it ends), never the harness's source
(tests/unhandled_events_raise.py). Without the flag a test passes while its scene drops events
nobody handles, which hid that plain scenes raised on key chords and window focus
(bugs/2026-12-15-plain-scenes-raise-on-key-chords-and-window-focus.md).
"""

from __future__ import annotations

import os
import sys
import textwrap
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames.engine.game_engine import current_engine
from glitchygames.events.base import HashableEvent, UnhandledEventError
from glitchygames.exit_codes import ExitCode
from glitchygames.process import OutputCapture, run_command
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.children import replay_recording_headless
from glitchygames.scenes import Scene
from glitchygames.tracing import read_trace_result
from tests.child_games_raise import CHILD_GAME_WATCH_FILE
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
CHILD_TIMEOUT_SECONDS = 60.0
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
    post_input_event(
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


# Starts a stand-in game in a process of its own, the player's default in it unless said
START_A_CHILD_GAME = textwrap.dedent(
    """
    import os
    import sys

    import pytest

    from glitchygames.process import OutputCapture, run_command
    from tests.inner_pytest_run import PROJECT_ROOT
    from tests.stand_in_games import (
        write_stand_in_game,
        write_stand_in_game_with_a_players_default,
    )


    def start(
        directory,
        *,
        write=write_stand_in_game_with_a_players_default,
        flags=(),
        tool=False,
        first='',
        started_in=None,
    ):
        game = write(directory=directory)
        options = ['--headless', '--target-fps', '0', '--resolution', '320x240', *flags]
        program = ['-c', f'{first}import {game.package}; {game.package}.main()']
        if tool:
            recording = str(directory / 'run.jsonl.gz')
            program = ['-m', 'glitchygames', 'record-trace', game.console_script, recording]
            options = ['--', *options[1:]]
        environment = {
            **os.environ,
            'SDL_VIDEODRIVER': 'dummy',
            'SDL_AUDIODRIVER': 'dummy',
            'PYTHONPATH': os.pathsep.join((
                os.environ['PYTHONPATH'], str(directory), str(PROJECT_ROOT)
            )),
        }
        if started_in is not None:
            environment['PYTEST_CURRENT_TEST'] = started_in
        finished = run_command(
            command=[sys.executable, *program, *options],
            environment=environment,
            timeout_seconds=60,
            capture_output=OutputCapture.TOGETHER,
        )
        assert finished.returncode == 0, finished.stdout


    opts_out = pytest.mark.unhandled_events_allowed(reason='a run without the flag')
    """
)
# The first test starts its game through a command, the second through a replay tool's child (a
# grandchild), the last from a program that loads the harness but is no pytest run
INNER_CHILD_GAME_TESTS = START_A_CHILD_GAME + textwrap.dedent(
    """
    def test_a_without_the_flag(tmp_path):
        start(tmp_path)


    def test_b_without_the_flag_through_a_tool(tmp_path):
        start(tmp_path, tool=True)


    @opts_out
    def test_c_opted_out(tmp_path):
        start(tmp_path)


    def test_d_starts_no_game_after_the_opted_out_one():
        pass


    def test_e_the_flag_in_its_command(tmp_path):
        start(tmp_path, flags=('--no-unhandled-events',))


    def test_f_the_games_own_default(tmp_path):
        start(tmp_path, write=write_stand_in_game, tool=True)


    def test_g_without_the_flag_in_a_program_that_imports_the_harness(tmp_path):
        start(tmp_path, first='import tests.harness; ')
    """
)
# A process a test left behind still names that test in the PYTEST_CURRENT_TEST it inherited, so
# one started with a finished test's is such a process to the guard, with no timing to rely on
INNER_LATE_GAME_TESTS = START_A_CHILD_GAME + textwrap.dedent(
    """
    def test_a_left_a_process():
        pass


    @opts_out
    def test_b_opted_out_and_left_a_process():
        pass


    @opts_out
    def test_c_runs_when_the_first_ones_game_is_built(tmp_path):
        start(tmp_path, started_in='test_inner_late_games.py::test_a_left_a_process (call)')


    def test_d_runs_when_the_second_ones_game_is_built(tmp_path):
        left_by = 'test_inner_late_games.py::test_b_opted_out_and_left_a_process (call)'
        start(tmp_path, started_in=left_by)
    """
)
MODULE_FIXTURE_STARTING_A_GAME = textwrap.dedent(
    """
    @pytest.fixture(scope='module')
    def recorded_once(tmp_path_factory):
        start(tmp_path_factory.mktemp('recorded-once'))


    """
)
INNER_WIDER_FIXTURE_TESTS = (
    START_A_CHILD_GAME
    + MODULE_FIXTURE_STARTING_A_GAME
    + textwrap.dedent(
        """
        @opts_out
        def test_a_opted_out_and_asks_first(recorded_once):
            pass


        def test_b_asks_next(recorded_once):
            pass
        """
    )
)
# The outer fixture starts its game before it asks for the inner one, which starts none
INNER_NESTED_FIXTURE_TESTS = START_A_CHILD_GAME + textwrap.dedent(
    """
    @pytest.fixture(scope='module')
    def inner():
        pass


    @pytest.fixture(scope='module')
    def outer(request, tmp_path_factory):
        start(tmp_path_factory.mktemp('outer'))
        request.getfixturevalue('inner')


    @opts_out
    def test_a_opted_out_and_asks_first(outer):
        pass
    """
)
INNER_CLASS_AND_SESSION_FIXTURE_TESTS = START_A_CHILD_GAME + textwrap.dedent(
    """
    @pytest.fixture(scope='session')
    def for_the_session(tmp_path_factory):
        start(tmp_path_factory.mktemp('session'))


    @pytest.fixture(scope='class')
    def for_the_class(tmp_path_factory):
        start(tmp_path_factory.mktemp('class'))


    @opts_out
    class TestAnOptedOutClass:
        def test_a_asks(self, for_the_class):
            pass


    class TestAnotherClass:
        @opts_out
        def test_b_asks(self, for_the_class):
            pass


    @opts_out
    def test_c_asks(for_the_session):
        pass
    """
)
INNER_OPTED_OUT_MODULE_TESTS = (
    START_A_CHILD_GAME
    + MODULE_FIXTURE_STARTING_A_GAME
    + textwrap.dedent(
        """
        pytestmark = opts_out


        def test_a_asks(recorded_once):
            pass
        """
    )
)


def run_inner_child_games(
    *, pytester: pytest.Pytester, module: str, source: str
) -> pytest.RunResult:
    """Run an inner test file whose tests start child games, under the harness.

    Returns:
        The inner run's result.

    """
    return run_inner_pytest(
        pytester=pytester,
        arguments=['-rE', str(pytester.makepyfile(**{module: source}))],
        plugins=('tests.harness', 'glitchygames.testing.frame_fingerprints'),
        timeout_seconds=INNER_RUN_TIMEOUT_SECONDS,
    )


def test_a_child_game_without_the_flag_fails_the_test_that_started_it(pytester: pytest.Pytester):
    """By the running game's option, however it was started; a test that opts out is let be."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_child_games', source=INNER_CHILD_GAME_TESTS
    )

    # Every test body passes; the guard then fails three of them as they are torn down
    result.assert_outcomes(passed=7, errors=3)
    for test_name in (
        'test_a_without_the_flag',
        'test_b_without_the_flag_through_a_tool',
        'test_g_without_the_flag_in_a_program_that_imports_the_harness',
    ):
        result.stdout.fnmatch_lines([
            f'*::{test_name} started a game in a child process without --no-unhandled-events*',
            '*stand_in_rally:StandInRallyScene: *',
        ])


def test_a_game_built_after_its_test_ended_is_told_as_that_tests(pytester: pytest.Pytester):
    """It fails the test running by then, naming the one that started it, whose marker decides."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_late_games', source=INNER_LATE_GAME_TESTS
    )

    result.assert_outcomes(passed=4, errors=1)
    result.stdout.fnmatch_lines([
        '*ERROR at teardown of test_c_runs_when_the_first_ones_game_is_built*',
        (
            '*::test_a_left_a_process, which had already finished (reported by *::test_c_runs_when*'
            'started a game in a child process without --no-unhandled-events*'
        ),
    ])


def test_an_opted_out_test_does_not_excuse_a_wider_fixtures_game(pytester: pytest.Pytester):
    """The module's fixture is told as its own, though the test that asked first opted out."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_wider_fixture', source=INNER_WIDER_FIXTURE_TESTS
    )

    result.assert_outcomes(passed=2, errors=1)
    result.stdout.fnmatch_lines([
        (
            '*the fixture recorded_once of test_inner_wider_fixture.py started a game in a child*'
            'in the pytestmark of the module or class*'
        )
    ])


def test_a_fixtures_game_stays_its_own_when_it_asks_for_another_fixture(
    pytester: pytest.Pytester,
):
    """The inner fixture's setup does not hand the outer one's game to the opted-out test."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_nested', source=INNER_NESTED_FIXTURE_TESTS
    )

    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(['*the fixture outer of test_inner_nested.py started a game*'])


def test_a_class_excuses_its_fixture_and_nothing_excuses_a_session_fixture(
    pytester: pytest.Pytester,
):
    """The message says so; a marker on the asking test excuses neither."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_scopes', source=INNER_CLASS_AND_SESSION_FIXTURE_TESTS
    )

    result.assert_outcomes(passed=3, errors=2)
    result.stdout.fnmatch_lines([
        '*the fixture for_the_class of test_inner_scopes.py::TestAnotherClass started a game*',
        '*the fixture for_the_session of the session started a game*session fixture cannot be*',
    ])


def test_an_opted_out_modules_fixture_may_start_a_game_without_the_flag(
    pytester: pytest.Pytester,
):
    """The module's own marker covers its fixtures."""
    result = run_inner_child_games(
        pytester=pytester, module='test_inner_opted_out', source=INNER_OPTED_OUT_MODULE_TESTS
    )

    result.assert_outcomes(passed=1)


SHOW_THE_SITECUSTOMIZE = (
    "import sys; module = sys.modules['sitecustomize']; "
    "print(module.__file__, module.__name__, getattr(module, 'RAN', None))"
)


@pytest.mark.parametrize(
    ('source', 'program', 'said'),
    [
        pytest.param('RAN = "it ran"\n', SHOW_THE_SITECUSTOMIZE, 'it ran', id='runs'),
        pytest.param(
            'raise ValueError("broken on purpose")\n',
            'print("the program still runs")',
            'ValueError: broken on purpose',
            id='raises',
        ),
        pytest.param(
            'import no_such_module_anywhere\n',
            'print("the program still runs")',
            "No module named 'no_such_module_anywhere'",
            id='fails-to-import',
        ),
        pytest.param('raise SystemExit(7)\n', 'print("never")', 'SystemExit: 7', id='exits'),
    ],
)
def test_the_childrens_watch_runs_the_next_sitecustomize_as_python_would(
    tmp_path, source, program, said
):
    """A child with another sitecustomize on its path ends and prints as it does without ours."""
    (tmp_path / 'sitecustomize.py').write_text(source, encoding='utf-8')

    def run_with(*, python_path: str) -> tuple[int, str, list[str]]:
        finished = run_command(
            command=[sys.executable, '-c', program],
            environment={**os.environ, 'PYTHONPATH': python_path},
            timeout_seconds=CHILD_TIMEOUT_SECONDS,
            capture_output=OutputCapture.APART,
        )
        # Without a traceback's frames: the watch is one of them when the next one ends Python
        messages = [line for line in finished.stderr.splitlines() if not line.startswith(' ')]
        return finished.returncode, finished.stdout, messages

    alone = run_with(python_path=str(tmp_path))
    after_the_watch = run_with(
        python_path=os.pathsep.join((str(CHILD_GAME_WATCH_FILE.parent), str(tmp_path)))
    )

    assert said in '\n'.join((alone[1], *alone[2]))
    assert after_the_watch == alone


# Runs the first sitecustomize on the path that isn't itself, searching from the start
SEARCHES_FROM_THE_START = textwrap.dedent(
    """
    import importlib.util
    import os
    import sys
    from importlib.machinery import PathFinder

    if 'searched' in sys.modules:
        raise RuntimeError('ran twice')
    sys.modules['searched'] = sys
    others = [entry for entry in sys.path if entry != os.path.dirname(__file__)]
    spec = PathFinder.find_spec('sitecustomize', others)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    """
)


@pytest.mark.parametrize(
    ('other', 'watch_position'),
    [
        pytest.param(
            CHILD_GAME_WATCH_FILE.read_text(encoding='utf-8'), 0, id='another-watch-after-it'
        ),
        pytest.param(SEARCHES_FROM_THE_START, 0, id='one-that-searches-from-the-start-after-it'),
        pytest.param(SEARCHES_FROM_THE_START, 1, id='one-that-searches-from-the-start-before-it'),
    ],
)
def test_the_childrens_watch_never_goes_round_in_circles(tmp_path, other, watch_position):
    """Two that run each other end, and the sitecustomize after both still has its turn, once."""
    folders = [tmp_path / 'other', tmp_path / 'last']
    for folder, source in zip(folders, (other, 'print("the last ran")\n'), strict=True):
        folder.mkdir()
        (folder / 'sitecustomize.py').write_text(source, encoding='utf-8')

    folders.insert(watch_position, CHILD_GAME_WATCH_FILE.parent)

    finished = run_command(
        command=[sys.executable, '-c', 'print("the program ran")'],
        environment={**os.environ, 'PYTHONPATH': os.pathsep.join(map(str, folders))},
        timeout_seconds=CHILD_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
    )

    assert not finished.stderr
    assert finished.stdout.splitlines() == ['the last ran', 'the program ran']
