"""A failed test that drew its master seed at random names it (tests/harness.py).

fresh_random_streams leaves every test unseeded, so a test that never sets a seed plays a new
game each run; the Zombies yard test failed once in about 9000 seeds on CI, and nothing said which
seed (bugs/2026-12-12-zombies-yard-test-played-the-zombies.md). The harness's
pytest_runtest_makereport adds the seed to a failed test's report and its junit properties.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.harness import DRAWN_SEED_PROPERTY, DRAWN_SEED_SECTION
from tests.inner_pytest_run import run_inner_pytest

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUBPROCESS_TIMEOUT_SECONDS = 120.0
# The seed the inner tests' secrets draw returns, and the seed one of them gives itself
DRAWN_SEED = 4242424242
GIVEN_SEED = 7

INNER_TESTS = f"""
from glitchygames import randomness


def draw_unseeded(mocker):
    mocker.patch.object(randomness.secrets, 'randbits', return_value={DRAWN_SEED})
    return randomness.random_stream('inner').random()


def test_draws_and_fails(mocker):
    draw_unseeded(mocker)
    assert False, 'planted failure'


def test_draws_and_passes(mocker):
    draw_unseeded(mocker)


def test_seeds_itself_and_fails(mocker):
    draw_unseeded(mocker)
    randomness.reset_streams(seed={GIVEN_SEED})
    randomness.random_stream('inner').random()
    assert False, 'planted failure'


def test_draws_nothing_and_fails():
    assert False, 'planted failure'
"""


# pytest's junit writer: <testcase classname=".." name=".." ...>, then <property name=".."
# value=".." /> inside it. Read as text: our own run's file, and the XML parsers are flagged
TESTCASE_NAME = re.compile(r'<testcase [^>]*\bname="([^"]+)"')
PROPERTY = re.compile(r'<property name="([^"]+)" value="([^"]*)"')


def junit_properties(path: Path) -> dict[str, list[tuple[str, str]]]:
    """Return each inner test's junit properties, by test name.

    Returns:
        Test name -> (property name, value) pairs.

    """
    properties: dict[str, list[tuple[str, str]]] = {}
    for testcase in path.read_text(encoding='utf-8').split('<testcase ')[1:]:
        name = TESTCASE_NAME.match(f'<testcase {testcase}')
        if name is None:
            pytest.fail(f'a junit testcase without a name: {testcase[:200]}')
        testcase_body = testcase.split('</testcase>', maxsplit=1)[0]
        properties[name.group(1)] = PROPERTY.findall(testcase_body)
    return properties


def test_only_a_failed_test_that_drew_its_seed_reports_it(pytester, monkeypatch):
    """The seed is named in the failure and in junit; a pass, a given seed or no draw add none."""
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    tests = pytester.makepyfile(test_drawn_seed=INNER_TESTS)
    junit = pytester.path / 'junit.xml'

    result = run_inner_pytest(
        pytester=pytester,
        # -rA prints the sections of passed tests too, so a pass's would show
        arguments=['-rA', f'--junitxml={junit}', str(tests)],
        timeout_seconds=SUBPROCESS_TIMEOUT_SECONDS,
    )

    result.assert_outcomes(passed=1, failed=3)
    output = result.stdout.str()
    assert output.count(DRAWN_SEED_SECTION) == 1
    result.stdout.fnmatch_lines([
        f'*{DRAWN_SEED_SECTION}*',
        (
            f'master seed {DRAWN_SEED}, drawn at random: replay with '
            f'glitchygames.randomness.reset_streams(seed={DRAWN_SEED})*'
        ),
    ])
    assert junit_properties(junit) == {
        'test_draws_and_fails': [(DRAWN_SEED_PROPERTY, str(DRAWN_SEED))],
        'test_draws_and_passes': [],
        'test_seeds_itself_and_fails': [],
        'test_draws_nothing_and_fails': [],
    }
