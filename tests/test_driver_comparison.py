"""tests/driver_comparison.py: a local run compares the dummy driver's frames with the native's.

The decisions (which drivers, whether to compare, how the workers are split, the child's command
and environment) are tested directly. The whole comparison runs end to end in a pytest
subprocess (pytester) comparing dummy with dummy (GLITCHYGAMES_COMPARE_WITH_DRIVER), so it runs
on every machine; an inner test that draws differently in the comparison's second run stands in
for a driver difference.
"""

from __future__ import annotations

import os
import re
import signal
import sys
import textwrap
from pathlib import Path

import pytest

from glitchygames.process import start_command
from glitchygames.testing.frame_fingerprints import (
    FINGERPRINTS_OPTION,
    FINGERPRINTS_VARIABLE,
    OWNER_VARIABLE,
    SEED_VARIABLE,
)
from glitchygames.testing.regressed_seeds import FRESH_SEED_KEY_VARIABLE
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.child_process_guard import kill_if_running
from tests.driver_comparison import (
    CI_VARIABLE,
    COMPARE_WITH_VARIABLE,
    COMPARISON_ACTIVE_VARIABLE,
    DUMMY_ONLY_OPTION,
    MAC_BACKGROUND_APP_VARIABLE,
    OUTPUT_PARTS,
    DriverComparison,
    NativeDrivers,
    child_pytest_command,
    comparison_skip_reason,
    driver_environment,
    failure_summary_lines,
    native_drivers,
    new_fresh_seed_key,
    split_workers,
)
from tests.sdl_defaults import SDL_DRIVER_VARIABLES
from tests.signal_handlers import LAUNCHER_SIGINT, sigint_as_launched
from tests.wait_for_work import wait_for_exit, wait_until

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# A pytest run of the inner project (two runs, and two image re-runs) takes a few seconds
SUBPROCESS_TIMEOUT_SECONDS = 300
# The inner project loads the comparison and the recorder as this project's root conftest does
INNER_CONFTEST = textwrap.dedent(
    """
    pytest_plugins = ['tests.driver_comparison', 'glitchygames.testing.frame_fingerprints']
    """
)
# The inner tests' window: at least 72 wide, which every window manager (XQuartz's) allows
INNER_WINDOW_SIZE = (96, 64)
INNER_WINDOW_PIXELS = INNER_WINDOW_SIZE[0] * INNER_WINDOW_SIZE[1]
# Inner tests: one draws the same in both runs; one draws red in the first run and its re-run
# (recording into dummy/ and dummy-images/) and green in the second run and its re-run. Both
# draw, so both carry draws_frames: the second run runs only the tests that do
INNER_TESTS = textwrap.dedent(
    f"""
    import os
    from pathlib import Path

    import pygame
    import pytest


    def present(color):
        pygame.init()
        display = pygame.display.set_mode({INNER_WINDOW_SIZE})
        display.fill(color)
        pygame.display.flip()


    @pytest.mark.draws_frames
    def test_same_everywhere():
        present((10, 20, 30))


    @pytest.mark.draws_frames
    def test_differs_in_the_second_run(request):
        # Not recording at all (--dummy-only): a first run
        directory = request.config.getoption({FINGERPRINTS_OPTION!r}) or os.environ.get(
            {FINGERPRINTS_VARIABLE!r}, 'dummy'
        )
        first_run = Path(directory).name in {{'dummy', 'dummy-images'}}
        present((200, 0, 0) if first_run else (0, 200, 0))
    """
)
DIFFERING_TEST = 'test_inner.py::test_differs_in_the_second_run'


def no_comparison_environment(**overrides: str) -> dict[str, str]:
    """Return an environment in which nothing stops a comparison, with overrides.

    Returns:
        No comparison, CI or SDL driver variables; the overrides added.

    """
    return {'HOME': '/home/tester', **overrides}


class TestNativeDrivers:
    """native_drivers picks the platform's own display and sound drivers."""

    @pytest.mark.parametrize(
        ('platform', 'environment', 'expected'),
        [
            ('darwin', {}, NativeDrivers(video='cocoa', audio='coreaudio')),
            ('win32', {}, NativeDrivers(video='windows', audio='wasapi')),
            (
                'linux',
                {'WAYLAND_DISPLAY': 'wayland-0', 'DISPLAY': ':0'},
                NativeDrivers(video='wayland', audio='dummy'),
            ),
            ('linux', {'DISPLAY': ':0'}, NativeDrivers(video='x11', audio='dummy')),
            ('linux', {}, None),
            ('freebsd14', {'DISPLAY': ':0'}, None),
            (
                'linux',
                {COMPARE_WITH_VARIABLE: 'dummy'},
                NativeDrivers(video='dummy', audio='dummy'),
            ),
            (
                'linux',
                {COMPARE_WITH_VARIABLE: 'cocoa'},
                NativeDrivers(video='cocoa', audio='coreaudio'),
            ),
        ],
        ids=[
            'macOS',
            'Windows',
            'Linux Wayland first',
            'Linux X11',
            'Linux without a display',
            'another platform',
            'named driver',
            'named native driver keeps its audio',
        ],
    )
    def test_the_platforms_drivers(self, platform, environment, expected):
        """By platform, and on Linux by the display variables; a named driver wins."""
        assert native_drivers(platform=platform, environment=environment) == expected


class TestSkipReason:
    """comparison_skip_reason: why a run stays on one driver (None: it compares)."""

    def test_a_plain_local_run_compares(self):
        """No reason on macOS with both SDL variables defaulted."""
        assert (
            comparison_skip_reason(
                environment=no_comparison_environment(),
                platform='darwin',
                variables_defaulted=SDL_DRIVER_VARIABLES,
                dummy_only=False,
                collect_only=False,
            )
            is None
        )

    @pytest.mark.parametrize(
        ('case', 'reason'),
        [
            ({'environment': {COMPARISON_ACTIVE_VARIABLE: '1'}}, 'inside a driver comparison'),
            ({'environment': {CI_VARIABLE: 'true'}}, 'CI runs'),
            ({'dummy_only': True}, '--dummy-only given'),
            ({'variables_defaulted': ('SDL_AUDIODRIVER',)}, 'SDL_VIDEODRIVER set by the invoker'),
            ({'variables_defaulted': ()}, 'SDL_VIDEODRIVER and SDL_AUDIODRIVER set'),
            ({'collect_only': True}, 'collection only'),
            ({'platform': 'linux'}, 'no native display on linux'),
        ],
        ids=[
            'inside a comparison',
            'CI',
            'dummy only',
            'video driver set',
            'both drivers set',
            'collect only',
            'no display',
        ],
    )
    def test_reasons_to_stay_on_one_driver(self, case, reason):
        """Each reason, the rest of the run as a plain local macOS run."""
        found = comparison_skip_reason(
            environment=no_comparison_environment(**case.get('environment', {})),
            platform=case.get('platform', 'darwin'),
            variables_defaulted=case.get('variables_defaulted', SDL_DRIVER_VARIABLES),
            dummy_only=case.get('dummy_only', False),
            collect_only=case.get('collect_only', False),
        )

        assert found is not None
        assert reason in found

    def test_a_ci_value_other_than_true_is_not_ci(self):
        """The CI variable counts as CI only when it is 'true' (as noxfile.py reads it)."""
        assert (
            comparison_skip_reason(
                environment=no_comparison_environment(**{CI_VARIABLE: 'false'}),
                platform='darwin',
                variables_defaulted=SDL_DRIVER_VARIABLES,
                dummy_only=False,
                collect_only=False,
            )
            is None
        )


class TestWorkersAndCommands:
    """The worker split, the child's command and its environment."""

    @pytest.mark.parametrize(
        ('workers', 'expected'),
        [(0, (0, 0)), (1, (1, 1)), (2, (1, 1)), (3, (1, 2)), (16, (5, 11))],
    )
    def test_the_native_run_takes_two_thirds_of_the_workers(self, workers, expected):
        """Together the usual count; each run at least one worker."""
        assert split_workers(workers=workers) == expected

    def test_the_child_command_appends_its_options(self, tmp_path):
        """This interpreter's pytest, the arguments, then its options: drawing tests only."""
        command = child_pytest_command(
            arguments=['tests/a.py', '-k', 'name'],
            workers=4,
            coverage_loaded=True,
            directory=tmp_path,
            basetemp=tmp_path / 'temporary',
        )

        assert command == [
            sys.executable,
            '-m',
            'pytest',
            'tests/a.py',
            '-k',
            'name',
            '-n',
            '4',
            '--no-cov',
            '--draws-frames-only',
            f'--junitxml={tmp_path / "junit.xml"}',
            '-o',
            f'cache_dir={tmp_path / "cache"}',
            f'--basetemp={tmp_path / "temporary"}',
        ]

    def test_without_xdist_or_coverage_their_options_are_left_out(self, tmp_path):
        """No -n without xdist; no --no-cov without pytest-cov."""
        command = child_pytest_command(
            arguments=[],
            workers=None,
            coverage_loaded=False,
            directory=tmp_path,
            basetemp=tmp_path / 'temporary',
        )

        assert '-n' not in command
        assert '--no-cov' not in command

    def test_the_child_environment_names_its_drivers(self):
        """Its drivers, inside-a-comparison, background app; this run's recording dropped."""
        environment = driver_environment(
            environment={
                'HOME': '/home/tester',
                FINGERPRINTS_VARIABLE: '/runs/dummy',
                SEED_VARIABLE: '1',
                OWNER_VARIABLE: '123',
            },
            drivers=NativeDrivers(video='cocoa', audio='coreaudio'),
        )

        assert environment == {
            'HOME': '/home/tester',
            'SDL_VIDEODRIVER': 'cocoa',
            'SDL_AUDIODRIVER': 'coreaudio',
            COMPARISON_ACTIVE_VARIABLE: '1',
            MAC_BACKGROUND_APP_VARIABLE: '1',
        }

    def test_the_child_keeps_the_comparisons_fresh_seed_key(self):
        """The native run and the re-runs derive their fresh seeds from this run's key."""
        environment = driver_environment(
            environment={'HOME': '/home/tester', FRESH_SEED_KEY_VARIABLE: 'abc123'},
            drivers=NativeDrivers(video='cocoa', audio='coreaudio'),
        )

        assert environment[FRESH_SEED_KEY_VARIABLE] == 'abc123'

    def test_each_comparison_draws_a_new_fresh_seed_key(self):
        """A key from the system: two comparisons play different games."""
        keys = {new_fresh_seed_key() for _ in range(3)}

        assert len(keys) == 3
        assert all(len(key) == 16 for key in keys)

    def test_failure_lines_come_from_the_short_summary(self):
        """FAILED and ERROR lines, in order."""
        log_text = 'tests/a.py::t PASSED\nFAILED tests/a.py::t - x\nnoise\nERROR tests/b.py::u\n'

        assert failure_summary_lines(log_text=log_text) == [
            'FAILED tests/a.py::t - x',
            'ERROR tests/b.py::u',
        ]


@pytest.fixture
def inner_project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    """A project of two inner tests, run where a comparison would start (dummy vs dummy).

    The variables this run itself may carry (a comparison in progress, CI, chosen drivers,
    recording) are removed, so the inner run decides for itself.

    Returns:
        The pytester.

    """
    for name in (
        COMPARISON_ACTIVE_VARIABLE,
        CI_VARIABLE,
        FINGERPRINTS_VARIABLE,
        SEED_VARIABLE,
        OWNER_VARIABLE,
        FRESH_SEED_KEY_VARIABLE,
        *SDL_DRIVER_VARIABLES,
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(COMPARE_WITH_VARIABLE, 'dummy')
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    pytester.makeconftest(INNER_CONFTEST)
    pytester.makepyfile(test_inner=INNER_TESTS)
    return pytester


class TestEndToEnd:
    """The whole comparison in a pytest subprocess."""

    def test_a_frame_difference_fails_the_run_with_images(self, inner_project):
        """The differing test is reported with its images; the run fails though tests pass."""
        result = inner_project.runpytest_subprocess(timeout=SUBPROCESS_TIMEOUT_SECONDS)

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.assert_outcomes(passed=2)
        result.stdout.fnmatch_lines([
            '*driver comparison: dummy vs dummy-2*',
            '*Driver differences: 1*',
            f'*{DIFFERING_TEST}: present 0 differs (pixels)*',
            '*Re-run of 1 tests*',
            f'*present 0: {INNER_WINDOW_PIXELS} of {INNER_WINDOW_PIXELS} pixels*difference-frame*',
        ])
        differences = inner_project.path.joinpath(*OUTPUT_PARTS, 'differences')
        assert len(list(differences.glob('*/difference-frame-0.png'))) == 1

    def test_dummy_only_runs_one_driver(self, inner_project):
        """--dummy-only: no comparison, said in the summary; the tests pass."""
        result = inner_project.runpytest_subprocess(
            DUMMY_ONLY_OPTION, timeout=SUBPROCESS_TIMEOUT_SECONDS
        )

        assert result.ret == pytest.ExitCode.OK
        result.stdout.fnmatch_lines(['*driver comparison: off (--dummy-only given)*'])

    def test_a_run_with_no_drawing_tests_passes_and_says_so(self, inner_project):
        """Nothing selected draws: the second run has nothing to run, and that is no failure."""
        inner_project.makepyfile(test_plain='def test_plain():\n    pass\n')

        result = inner_project.runpytest_subprocess(
            'test_plain.py', timeout=SUBPROCESS_TIMEOUT_SECONDS
        )

        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines(['*no drawing tests selected: nothing to compare*'])
        assert 'failed' not in result.stdout.str().split('driver comparison', 1)[1]

    def test_only_drawing_tests_are_recorded_on_either_side(self, inner_project):
        """A test that draws nothing is recorded on neither driver, so neither lists it."""
        inner_project.makepyfile(test_plain='def test_plain():\n    pass\n')

        result = inner_project.runpytest_subprocess(timeout=SUBPROCESS_TIMEOUT_SECONDS)

        result.assert_outcomes(passed=3)
        result.stdout.fnmatch_lines(['*Recorded on dummy only: 0*'])

    def test_a_drawing_test_with_a_fresh_seed_plays_the_same_game_in_both_runs(self, inner_project):
        """Both runs (and the re-runs) of a fresh-seeded test get one seed: they compare equal.

        The inner test draws its fresh seed through the shared helper and paints a color made of
        it. Each run drew its own seed from the system before, so the two runs painted different
        colors and the comparison failed with every test passing
        (bugs/2026-12-16-driver-comparison-compared-two-different-games.md).
        """
        inner_project.makepyfile(
            test_fresh_seed=textwrap.dedent(
                f"""
                import pygame
                import pytest

                from glitchygames.testing import regressed_seeds


                @pytest.mark.draws_frames
                @pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases())
                def test_paints_its_seed(seed_case, request):
                    seed = regressed_seeds.resolve_seed(
                        seed_case, node=request.node, saved_in='nowhere', bits=24
                    )
                    pygame.init()
                    display = pygame.display.set_mode({INNER_WINDOW_SIZE})
                    display.fill(((seed >> 16) & 255, (seed >> 8) & 255, seed & 255))
                    pygame.display.flip()
                """
            )
        )

        result = inner_project.runpytest_subprocess(
            'test_fresh_seed.py', timeout=SUBPROCESS_TIMEOUT_SECONDS
        )

        assert result.ret == pytest.ExitCode.OK
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines([
            '*driver comparison: dummy vs dummy-2*',
            '*: 1 tests in both*',
            '*Driver differences: 0*',
            '*Fresh seed key: * (every run of this comparison)*',
        ])
        # Nothing differs: no test to replay
        assert 'Replay a differing test' not in result.stdout.str()

    def test_a_comparison_draws_a_new_key_whatever_the_environment_holds(
        self, inner_project, monkeypatch
    ):
        """Only ``--fresh-seed-key`` sets a comparison's key; the variable carries it to children.

        A key exported in a shell would otherwise fix every comparison's fresh games for good.
        """
        monkeypatch.setenv(FRESH_SEED_KEY_VARIABLE, 'exported')

        result = inner_project.runpytest_subprocess(timeout=SUBPROCESS_TIMEOUT_SECONDS)

        key_line = re.search(r'Fresh seed key: (?P<key>\S+) ', result.stdout.str())
        assert key_line is not None, result.stdout.str()
        assert re.fullmatch(r'[0-9a-f]{16}', key_line['key']), key_line['key']

    def test_a_differing_fresh_case_names_the_command_that_replays_its_game(
        self, inner_project, monkeypatch
    ):
        """The summary names the key, and the command that plays a differing test's game again.

        A fresh case that differs between the drivers reports no seed (it passed): the key is the
        only handle on its game. The command, run, draws the very seed both runs drew.
        """
        seeds_path = inner_project.path / 'seeds.txt'
        monkeypatch.setenv('INNER_SEEDS_PATH', str(seeds_path))
        inner_project.makepyfile(
            test_fresh_seed=textwrap.dedent(
                f"""
                import os
                from pathlib import Path

                import pygame
                import pytest

                from glitchygames.testing import regressed_seeds


                @pytest.mark.draws_frames
                @pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases())
                def test_paints_its_seed(seed_case, request):
                    seed = regressed_seeds.resolve_seed(
                        seed_case, node=request.node, saved_in='nowhere', bits=24
                    )
                    with Path(os.environ['INNER_SEEDS_PATH']).open('a', encoding='utf-8') as file:
                        file.write(f'{{seed}}\\n')
                    # The second run paints the seed's complement: a driver difference
                    directory = request.config.getoption({FINGERPRINTS_OPTION!r}) or (
                        os.environ.get({FINGERPRINTS_VARIABLE!r}, 'dummy')
                    )
                    if Path(directory).name not in {{'dummy', 'dummy-images'}}:
                        seed ^= 0xFFFFFF
                    pygame.init()
                    display = pygame.display.set_mode({INNER_WINDOW_SIZE})
                    display.fill(((seed >> 16) & 255, (seed >> 8) & 255, seed & 255))
                    pygame.display.flip()
                """
            )
        )
        fresh_test = 'test_fresh_seed.py::test_paints_its_seed[random]'

        result = inner_project.runpytest_subprocess(
            'test_fresh_seed.py', timeout=SUBPROCESS_TIMEOUT_SECONDS
        )

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        output = result.stdout.str()
        key_line = re.search(r'Fresh seed key: (?P<key>[0-9a-f]+) ', output)
        assert key_line is not None, output
        key = key_line['key']
        command = f"pytest --no-cov --fresh-seed-key={key} '{fresh_test}'"
        # As regular expressions: fnmatch would read the node id's brackets as a set
        result.stdout.re_match_lines([
            rf'.*{re.escape(fresh_test)}: present 0 differs \(pixels\)',
            r'Replay a differing test with this comparison',
            rf'\s*{re.escape(command)}$',
        ])
        compared_seeds = seeds_path.read_text(encoding='utf-8').split()
        # The dummy run, the second run and both image re-runs: one game
        assert len(compared_seeds) == 4
        assert len(set(compared_seeds)) == 1
        seeds_path.unlink()

        # The command as printed, so a comparison again (both drivers, the image re-runs); the
        # repository's root conftest loads the seeds plugin (so its --fresh-seed-key), this
        # inner project's does not
        replay = inner_project.runpytest_subprocess(
            '-p',
            'glitchygames.testing.regressed_seeds',
            '--no-cov',
            f'--fresh-seed-key={key}',
            fresh_test,
            timeout=SUBPROCESS_TIMEOUT_SECONDS,
        )

        # It differs again, as compared: the same game in every run, under the same key
        assert replay.ret == pytest.ExitCode.TESTS_FAILED
        replay.assert_outcomes(passed=1)
        assert seeds_path.read_text(encoding='utf-8').split() == compared_seeds
        replay.stdout.re_match_lines([
            rf'.*{re.escape(fresh_test)}: present 0 differs \(pixels\)',
            rf'Fresh seed key: {key} ',
            rf'\s*{re.escape(command)}$',
            r'Re-run of 1 tests',
        ])

    def test_a_failure_in_the_second_run_fails_this_run(self, inner_project):
        """A test failing only in the comparison's second run is listed, and fails the run."""
        inner_project.makepyfile(
            test_fails_second=textwrap.dedent(
                f"""
                import os

                import pygame
                import pytest


                @pytest.mark.draws_frames
                def test_fails_in_the_second_run():
                    pygame.init()
                    pygame.display.set_mode({INNER_WINDOW_SIZE})
                    pygame.display.flip()
                    # Not asserted on os.environ itself: pytest would print all of it
                    compared = {FINGERPRINTS_VARIABLE!r} in os.environ
                    assert compared
                """
            )
        )

        result = inner_project.runpytest_subprocess(
            'test_fails_second.py', timeout=SUBPROCESS_TIMEOUT_SECONDS
        )

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines([
            '*The dummy-2 run failed (1 listed):*',
            '*FAILED test_fails_second.py::test_fails_in_the_second_run*',
        ])


# A stand-in test that starts a child in a session of its own (as a test of the engine's tools
# starts the tool it checks), writes the child's pid where it is told, then waits to be stopped;
# its cleanup ends the child
TEST_STARTING_A_SESSION_CHILD = PUBLISH_FILE_SOURCE + textwrap.dedent(
    """
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path


    def test_starts_a_session_child_and_waits():
        child = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True
        )
        try:
            publish_file(os.environ['STAND_IN_CHILD_PID'], str(child.pid))
            time.sleep(120)
        finally:
            child.kill()
            child.wait()
    """
)


def process_exists(*, pid: int) -> bool:
    """Tell whether a process (not an unreaped zombie of this one) still exists.

    Returns:
        True while signal 0 reaches it.

    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def written_pid(*, path: Path, log_path: Path) -> int:
    """Wait for the stand-in test to write its child's pid; return it.

    Returns:
        The pid.

    """
    wait_until(
        lambda: path.exists() and path.read_text(encoding='utf-8'),
        what=lambda: (
            f"the stand-in test's child pid; the run's log:\n{log_path.read_text(encoding='utf-8')}"
        ),
    )
    return int(path.read_text(encoding='utf-8'))


@pytest.mark.skipif(sys.platform == 'win32', reason='process groups and SIGINT are POSIX')
class TestStoppingTheNativeRun:
    """Stopping the native run lets its tests clean up: nothing they started is left running."""

    @LAUNCHER_SIGINT
    def test_a_stopped_native_run_leaves_no_process_its_tests_started(
        self, request, tmp_path, launcher_ignores_sigint
    ):
        """``stop_native_run`` stops the run as Ctrl-C does, so every test's cleanup runs.

        It stopped the run's group with SIGTERM, which pytest does not handle: each xdist worker
        died at once, no ``finally`` ran, and a child a test had started in a session of its own
        (outside the group) was left running (BUGS.md #275; the triage reproduced it 4 of 4).

        Also with SIGINT ignored where the run is started, as under a gate launched with
        ``cmd &``: ``start_command`` starts the run with SIGINT at its default, so the SIGINT
        still reaches every worker (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-
        load.md).
        """
        (tmp_path / 'pytest.ini').write_text('[pytest]\n', encoding='utf-8')
        (tmp_path / 'test_stand_in.py').write_text(TEST_STARTING_A_SESSION_CHILD, encoding='utf-8')
        child_pid_path = tmp_path / 'child.pid'
        comparison = DriverComparison(
            config=request.config,
            native=NativeDrivers(video='dummy', audio='dummy'),
            native_workers=2,
            output=tmp_path / 'comparison',
            fresh_seed_key='a-key',
        )
        comparison.native_log = (tmp_path / 'native.log').open('w', encoding='utf-8')
        with sigint_as_launched(ignored=launcher_ignores_sigint):
            comparison.native_process = start_command(
                command=[
                    sys.executable,
                    '-m',
                    'pytest',
                    '-c',
                    str(tmp_path / 'pytest.ini'),
                    '--rootdir',
                    str(tmp_path),
                    '-p',
                    'no:cacheprovider',
                    '-n',
                    '2',
                    str(tmp_path / 'test_stand_in.py'),
                ],
                environment={**os.environ, 'STAND_IN_CHILD_PID': str(child_pid_path)},
                output=comparison.native_log,
            )
        child_pid = None
        try:
            child_pid = written_pid(path=child_pid_path, log_path=tmp_path / 'native.log')

            comparison.stop_native_run()

            wait_until(
                lambda: not process_exists(pid=child_pid),
                what='the stand-in test cleaning up its child (it left it running)',
            )
            assert comparison.native_process.returncode is not None
        finally:
            comparison.stop_native_run()
            if child_pid is not None:
                kill_if_running(pid=child_pid)

    def test_what_a_native_run_left_running_is_killed_named_and_its_directory_removed(
        self, request, tmp_path
    ):
        """The sweep after the native run: a process naming its ``--basetemp`` is killed.

        The backstop for a worker that died hard (no cleanup ran there): its tests' children
        name their ``tmp_path``, inside the run's temporary directory.
        """
        comparison = DriverComparison(
            config=request.config,
            native=NativeDrivers(video='dummy', audio='dummy'),
            native_workers=2,
            output=tmp_path / 'comparison',
            fresh_seed_key='a-key',
        )
        native_temporary = tmp_path / 'native-temporary'
        comparison.native_temporary = native_temporary
        game = native_temporary / 'popen-gw0' / 'test_a0' / 'game.py'
        game.parent.mkdir(parents=True)
        with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
            left_behind = start_command(
                command=[sys.executable, '-c', 'import time; time.sleep(60)', str(game)],
                environment=os.environ,
                output=output,
            )
            try:
                lines = comparison.sweep_native_run()

                wait_for_exit(child=left_behind, what='the sweep killing the process it names')
            finally:
                if left_behind.poll() is None:
                    left_behind.kill()
                left_behind.wait()

        # The command as ps shows it: a framework build (Homebrew's Python) shows the
        # interpreter inside Python.app, not sys.executable, so any Python is accepted there
        assert len(lines) == 1
        named = re.fullmatch(
            rf'left running by the dummy-2 run \(now killed\): pid {left_behind.pid}: '
            rf'(?P<interpreter>.+) -c import time; time\.sleep\(60\) {re.escape(str(game))}',
            lines[0],
        )
        assert named is not None, lines[0]
        assert Path(named['interpreter']).name.lower().startswith('python'), lines[0]
        assert left_behind.returncode == -signal.SIGKILL
        assert not (tmp_path / 'native-temporary').exists()
        assert comparison.sweep_native_run() == []
