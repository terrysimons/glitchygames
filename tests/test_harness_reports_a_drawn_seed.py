"""A failed test that drew its master seed at random names it (tests/harness.py).

fresh_random_streams leaves every test unseeded, so a test that never sets a seed plays a new
game each run; the Zombies yard test failed once in about 9000 seeds on CI, and nothing said which
seed (bugs/2026-12-12-zombies-yard-test-played-the-zombies.md). The harness's
pytest_runtest_makereport adds the seed to a failed test's report and its junit properties.

The inner runs use pytest's default junit family, xunit2, whose schema has no testcase
``<properties>``: pytest writes them anyway (``record_property`` warns about it), and CI's split
machines write xunit1 (noxfile.py), where they are valid. The inner runs are serial
(tests/inner_pytest_run.py turns xdist off); a worker's report carries ``user_properties`` to the
controller as any report does.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

from tests.harness import DRAWN_SEED_PROPERTY, DRAWN_SEED_SECTION, drawn_seed_note
from tests.inner_pytest_run import run_inner_pytest
from tests.stand_in_games import STAND_IN_GAME_FRAMES, write_stand_in_game

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120.0
# The seeds the inner tests' secrets draws return, and the seed one of them gives itself
DRAWN_SEED = 4242424242
TEARDOWN_DRAWN_SEED = 5151515151
BOTH_DRAWN_SEED = 6161616161
GIVEN_SEED = 7

INNER_TESTS = f"""
import pytest

from glitchygames import randomness


def draw_unseeded(mocker, seed):
    mocker.patch.object(randomness.secrets, 'randbits', return_value=seed)
    return randomness.random_stream('inner').random()


@pytest.fixture
def fails_in_teardown():
    yield
    raise RuntimeError('planted teardown failure')


def test_draws_and_fails(mocker):
    draw_unseeded(mocker, {DRAWN_SEED})
    assert False, 'planted failure'


def test_draws_and_passes(mocker):
    draw_unseeded(mocker, {DRAWN_SEED})


def test_seeds_itself_and_fails(mocker):
    draw_unseeded(mocker, {DRAWN_SEED})
    randomness.reset_streams(seed={GIVEN_SEED})
    randomness.random_stream('inner').random()
    assert False, 'planted failure'


def test_draws_nothing_and_fails():
    assert False, 'planted failure'


def test_draws_and_fails_in_teardown(mocker, fails_in_teardown):
    draw_unseeded(mocker, {TEARDOWN_DRAWN_SEED})


def test_draws_and_fails_in_call_and_teardown(mocker, fails_in_teardown):
    draw_unseeded(mocker, {BOTH_DRAWN_SEED})
    assert False, 'planted failure'
"""


# pytest's junit writer: <testcase classname=".." name=".." ...>, then <property name=".."
# value=".." /> inside it. Read as text: our own run's file, and the XML parsers are flagged
TESTCASE_NAME = re.compile(r'<testcase [^>]*\bname="([^"]+)"')
PROPERTY = re.compile(r'<property name="([^"]+)" value="([^"]*)"')


def junit_properties(path: Path) -> dict[str, list[list[tuple[str, str]]]]:
    """Return each inner test's junit properties, by test name, one list per testcase element.

    A test that fails in its call and again in teardown has two elements of one name (pytest's
    own behavior), so each element's properties are kept, in the order written.

    Returns:
        Test name -> each element's (property name, value) pairs.

    """
    properties: dict[str, list[list[tuple[str, str]]]] = {}
    for testcase in path.read_text(encoding='utf-8').split('<testcase ')[1:]:
        name = TESTCASE_NAME.match(f'<testcase {testcase}')
        if name is None:
            pytest.fail(f'a junit testcase without a name: {testcase[:200]}')
        testcase_body = testcase.split('</testcase>', maxsplit=1)[0]
        properties.setdefault(name.group(1), []).append(PROPERTY.findall(testcase_body))
    return properties


def use_dummy_drivers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the inner run the project on its path and SDL's dummy drivers."""
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')


def test_only_a_failed_test_that_drew_its_seed_reports_it(pytester, monkeypatch):
    """A failure in call or teardown names the seed once; a pass, a given seed or no draw don't."""
    use_dummy_drivers(monkeypatch)
    tests = pytester.makepyfile(test_drawn_seed=INNER_TESTS)
    junit = pytester.path / 'junit.xml'

    result = run_inner_pytest(
        pytester=pytester,
        # -rA prints the sections of passed tests too, so a pass's would show
        arguments=['-rA', f'--junitxml={junit}', str(tests)],
        timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=2, failed=4, errors=2)
    output = result.stdout.str()
    for seed in (DRAWN_SEED, TEARDOWN_DRAWN_SEED, BOTH_DRAWN_SEED):
        assert output.count(drawn_seed_note(seed=seed)) == 1, seed
    assert output.count(DRAWN_SEED_SECTION) == 3
    elements = junit_properties(junit)
    # Across all of a test's elements: a call and teardown failure is named exactly once
    assert {
        name: [pair for element in each for pair in element] for name, each in elements.items()
    } == {
        'test_draws_and_fails': [(DRAWN_SEED_PROPERTY, str(DRAWN_SEED))],
        'test_draws_and_passes': [],
        'test_seeds_itself_and_fails': [],
        'test_draws_nothing_and_fails': [],
        'test_draws_and_fails_in_teardown': [(DRAWN_SEED_PROPERTY, str(TEARDOWN_DRAWN_SEED))],
        'test_draws_and_fails_in_call_and_teardown': [(DRAWN_SEED_PROPERTY, str(BOTH_DRAWN_SEED))],
    }


# An inner test that runs the stand-in game through a GameEngine given no seed (unless
# REPLAY_SEED names one) and fails with what the run played, as JSON in its message. It writes
# no file: the outer test reads the result from the inner run's output once it has ended
ENGINE_TEST = """
import json
import os

from glitchygames.engine import GameEngine
from glitchygames.replay.tools.golden_traces import command_line
from {package} import {scene_name}


# The stand-in's scene, keeping the mover's position after every frame
class WatchedScene({scene_name}):
    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.mover_positions = []

    def dt_tick(self, dt):
        super().dt_tick(dt)
        self.mover_positions.append(self.mover.rect.x)


# Headless: a plain window, as SDL's dummy driver has no renderer for a SCALED one
ARGUMENTS = ['--headless', '--log-level', 'warning']


def test_an_engine_run_fails():
    replay_seed = os.environ.get('REPLAY_SEED')
    seed_arguments = [] if replay_seed is None else ['--random-seed', replay_seed]
    with command_line([*ARGUMENTS, *seed_arguments]):
        engine = GameEngine(game=WatchedScene)
    engine.start()
    scene = engine.running_game.instance
    played = {{'seed': engine.random_seed, 'mover_positions': scene.mover_positions}}
    assert False, 'played ' + json.dumps(played)
"""
# The reported seed in the note (drawn_seed_note's first words)
REPORTED_SEED = re.compile(r'master seed (\d+), drawn at random')
# The engine test's failure line, holding what its run played
PLAYED = re.compile(r'^E +AssertionError: played (\{.*\})$', re.MULTILINE)


class PlayedRun(BaseModel):
    """What an inner engine run played: its master seed and the mover's x after each frame."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    seed: int
    mover_positions: tuple[int, ...]


def played_in(result: pytest.RunResult) -> PlayedRun:
    """Return what an inner engine run played, from its one failure message.

    Returns:
        The run.

    """
    played = PLAYED.findall(result.stdout.str())
    if len(played) != 1:
        pytest.fail(f'expected one "played" failure line, found {len(played)}')
    return PlayedRun.model_validate_json(played[0])


def test_a_failed_engine_run_names_the_engines_seed_and_it_replays_the_run(
    pytester, monkeypatch, tmp_path
):
    """A GameEngine given no seed draws one; the failure names it, and --random-seed replays it.

    The replay is a second inner run of the same test given that seed: it plays the same game,
    the mover at the same place after every frame (it steps by draws from the seeded stream, so
    another seed moves it differently), and, its seed given, is not named.
    """
    game = write_stand_in_game(directory=tmp_path / 'install', package='stand_in_seeded')
    use_dummy_drivers(monkeypatch)
    monkeypatch.setenv(
        'PYTHONPATH', os.pathsep.join((str(game.install_directory), str(PROJECT_ROOT)))
    )
    tests = pytester.makepyfile(
        test_engine_seed=ENGINE_TEST.format(package=game.package, scene_name=game.scene_name)
    )

    first = run_inner_pytest(
        pytester=pytester, arguments=[str(tests)], timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS
    )

    first.assert_outcomes(failed=1)
    played = played_in(first)
    reported = REPORTED_SEED.findall(first.stdout.str())
    assert reported == [str(played.seed)]
    # The game ran its frames to its own quit, so the sequence below has something to compare
    assert len(played.mover_positions) >= STAND_IN_GAME_FRAMES
    assert drawn_seed_note(seed=played.seed) in first.stdout.str()

    monkeypatch.setenv('REPLAY_SEED', reported[0])
    replay = run_inner_pytest(
        pytester=pytester, arguments=[str(tests)], timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS
    )

    replay.assert_outcomes(failed=1)
    assert played_in(replay) == played
    assert DRAWN_SEED_SECTION not in replay.stdout.str()
