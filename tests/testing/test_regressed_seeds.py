"""The seeded tests' helper (glitchygames/testing/regressed_seeds.py).

A fresh seed every run, every saved seed, the failed report naming the seed, and one fresh seed
per test across every run of a driver comparison
(bugs/2026-12-16-driver-comparison-compared-two-different-games.md). The runs that need a key of
their own, or the report hook, are pytester runs in this process, loading the plugin with ``-p``
(its docstring turns off assertion rewriting for it, as the suite imported it already).
"""

from __future__ import annotations

import json
import textwrap
from typing import TYPE_CHECKING

import pytest

from glitchygames.testing import regressed_seeds
from glitchygames.testing.frame_fingerprints import SeededDraws
from glitchygames.testing.regressed_seeds import (
    DEFAULT_SEED_BITS,
    FRESH_CASE,
    FRESH_SEED_KEY_OPTION,
    FRESH_SEED_KEY_VARIABLE,
    REPORT_SECTION,
    SeedFixtures,
)

if TYPE_CHECKING:
    from pathlib import Path

PLUGIN_MODULE = 'glitchygames.testing.regressed_seeds'
# Where the inner tests write the seeds they resolved (set by the outer test)
SEEDS_OUTPUT_VARIABLE = 'REGRESSED_SEEDS_TEST_OUTPUT'
# Two fresh-seeded inner tests (two vectors) and a saved seed, each writing its seed down
INNER_SEEDED_TESTS = textwrap.dedent(
    f"""
    import json
    import os
    from pathlib import Path

    import pytest

    from glitchygames.testing import regressed_seeds


    @pytest.mark.parametrize('vector', ['one', 'two'])
    @pytest.mark.parametrize('seed_case', regressed_seeds.seed_cases(saved=[7]))
    def test_writes_its_seed(seed_case, vector, request):
        seed = regressed_seeds.resolve_seed(seed_case, node=request.node, saved_in='nowhere')
        output = Path(os.environ[{SEEDS_OUTPUT_VARIABLE!r}])
        seeds = json.loads(output.read_text(encoding='utf-8')) if output.exists() else {{}}
        seeds[request.node.nodeid] = seed
        output.write_text(json.dumps(seeds), encoding='utf-8')
    """
)
FRESH_ONE = 'test_seeded.py::test_writes_its_seed[random-one]'
FRESH_TWO = 'test_seeded.py::test_writes_its_seed[random-two]'
SAVED_ONE = 'test_seeded.py::test_writes_its_seed[7-one]'


@pytest.fixture
def seeded_project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """An inner project of seeded tests, run with no key this run may carry.

    Returns:
        A function running it with some arguments and returning each test's seed.

    """
    monkeypatch.delenv(FRESH_SEED_KEY_VARIABLE, raising=False)
    pytester.makepyfile(test_seeded=INNER_SEEDED_TESTS)

    def run(*arguments: str) -> dict[str, int]:
        output = tmp_path / f'seeds-{len(list(tmp_path.glob("seeds-*")))}.json'
        monkeypatch.setenv(SEEDS_OUTPUT_VARIABLE, str(output))
        pytester.runpytest_inprocess('-p', PLUGIN_MODULE, *arguments).assert_outcomes(passed=4)
        return json.loads(output.read_text(encoding='utf-8'))

    return run


def derived_seed(*, key: str, nodeid: str) -> int:
    """Return the fresh seed a key gives a test: what every run of one comparison draws.

    Returns:
        The seed.

    """
    return SeededDraws(key=f'{key}:{nodeid}').randbits(DEFAULT_SEED_BITS)


class TestCases:
    """The cases: a fresh one, then every saved seed."""

    def test_a_fresh_case_then_the_saved_seeds_in_order(self):
        assert regressed_seeds.seed_cases(saved=(5, 3, 9)) == [FRESH_CASE, 5, 3, 9]

    def test_no_saved_seeds_is_the_fresh_case_alone(self):
        assert regressed_seeds.seed_cases() == ['random']

    def test_saved_seeds_come_from_the_fixture_file_by_vector(self, tmp_path):
        (tmp_path / 'a_test.json').write_text('{"default": [7, 9], "other": [1]}', encoding='utf-8')
        fixtures = SeedFixtures(directory=tmp_path)

        assert fixtures.saved(test='a_test') == [7, 9]
        assert fixtures.cases(test='a_test', vector='other') == ['random', 1]
        assert fixtures.saved(test='a_test', vector='none') == []

    def test_a_test_without_a_fixture_file_has_no_saved_seeds(self, tmp_path):
        assert SeedFixtures(directory=tmp_path).cases(test='never_failed') == ['random']


class TestFreshSeeds:
    """A plain run draws from the system; a comparison's runs derive one seed from the key."""

    def test_plain_runs_draw_a_new_fresh_seed_each_run(self, seeded_project):
        first = seeded_project()
        second = seeded_project()

        assert first[FRESH_ONE] != second[FRESH_ONE]
        assert first[FRESH_TWO] != second[FRESH_TWO]
        assert all(0 <= seed < 2**DEFAULT_SEED_BITS for seed in [*first.values()])

    def test_every_run_with_one_key_plays_the_same_fresh_games(self, seeded_project):
        """As every run of one comparison does, whichever process, worker or order runs it."""
        first = seeded_project(f'{FRESH_SEED_KEY_OPTION}=comparison-a')
        second = seeded_project(f'{FRESH_SEED_KEY_OPTION}=comparison-a', '-p', 'no:cacheprovider')

        assert first == second
        assert first[FRESH_ONE] == derived_seed(key='comparison-a', nodeid=FRESH_ONE)
        # Each test (each vector) its own seed
        assert first[FRESH_ONE] != first[FRESH_TWO]

    def test_another_key_plays_other_fresh_games(self, seeded_project):
        """A new comparison draws a new key: its fresh cases try new games."""
        first = seeded_project(f'{FRESH_SEED_KEY_OPTION}=comparison-a')
        second = seeded_project(f'{FRESH_SEED_KEY_OPTION}=comparison-b')

        assert first[FRESH_ONE] != second[FRESH_ONE]

    def test_the_variable_gives_the_key_without_the_option(self, seeded_project, monkeypatch):
        """A local run's comparison hands its workers and child runs the key this way."""
        monkeypatch.setenv(FRESH_SEED_KEY_VARIABLE, 'from-variable')

        seeds = seeded_project()

        assert seeds[FRESH_ONE] == derived_seed(key='from-variable', nodeid=FRESH_ONE)

    def test_the_option_wins_over_the_variable(self, seeded_project, monkeypatch):
        monkeypatch.setenv(FRESH_SEED_KEY_VARIABLE, 'from-variable')

        seeds = seeded_project(f'{FRESH_SEED_KEY_OPTION}=from-option')

        assert seeds[FRESH_ONE] == derived_seed(key='from-option', nodeid=FRESH_ONE)

    def test_a_saved_seed_means_the_same_game_with_or_without_a_key(self, seeded_project):
        """No saved seed changes meaning: a key touches the fresh cases only."""
        assert seeded_project()[SAVED_ONE] == 7
        assert seeded_project(f'{FRESH_SEED_KEY_OPTION}=comparison-a')[SAVED_ONE] == 7

    @pytest.mark.parametrize('bits', [1, 31, 32, 64])
    def test_a_fresh_seed_has_the_bits_asked_for(self, bits, request, monkeypatch):
        """With a key and without: the width a test's seeds always had (64 for a master seed)."""
        for key in (None, 'a-key'):
            if key is None:
                monkeypatch.delenv(FRESH_SEED_KEY_VARIABLE, raising=False)
            else:
                monkeypatch.setenv(FRESH_SEED_KEY_VARIABLE, key)
            seeds = [regressed_seeds.fresh_seed(node=request.node, bits=bits) for _ in range(8)]
            assert all(0 <= seed < 2**bits for seed in seeds), key


class TestReport:
    """A failed seeded test reports its seed and where to save it; others add nothing."""

    def test_a_resolved_seed_is_recorded_on_the_running_test(self, request):
        seed = regressed_seeds.resolve_seed(12, node=request.node, saved_in='under "x" in y.json')

        assert seed == 12
        assert regressed_seeds.recorded_seed(request.node) == 12
        assert regressed_seeds.seed_report(request.node) == (
            'seed 12: save it under "x" in y.json, and keep it once the fix is in'
        )

    def test_a_test_without_a_seed_reports_none(self, request):
        assert regressed_seeds.seed_report(request.node) is None
        assert regressed_seeds.recorded_seed(request.node) is None

    def test_fixture_files_name_their_vector_and_file(self, request, tmp_path):
        fixtures = SeedFixtures(directory=tmp_path / 'regressed_seeds')

        fixtures.resolve(42, node=request.node, test='test_y', vector='players-4')

        assert regressed_seeds.seed_report(request.node) == (
            'seed 42: save it under "players-4" in regressed_seeds/test_y.json, '
            'and keep it once the fix is in'
        )
        assert fixtures.failure_note(seed=42, test='test_y', vector='players-4') == (
            regressed_seeds.seed_report(request.node)
        )

    def test_a_failure_by_any_exception_carries_the_section(self, pytester):
        """An exception as surely as an assertion; a passing seeded test adds nothing."""
        pytester.makepyfile(
            test_report=textwrap.dedent(
                """
                import pytest

                from glitchygames.testing import regressed_seeds


                @pytest.mark.parametrize('fails', [True, False])
                def test_seeded(fails, request):
                    regressed_seeds.resolve_seed(5, node=request.node, saved_in='SAVED in here')
                    if fails:
                        raise RuntimeError('broke')


                def test_unseeded_failure():
                    raise RuntimeError('broke too')
                """
            )
        )

        result = pytester.runpytest_inprocess('-p', PLUGIN_MODULE)

        result.assert_outcomes(passed=1, failed=2)
        reports = {
            report.nodeid: report
            for report in result.reprec.getreports('pytest_runtest_logreport')
            if report.when == 'call'
        }
        sections = {nodeid: dict(report.sections) for nodeid, report in reports.items()}
        assert sections['test_report.py::test_seeded[True]'][REPORT_SECTION] == (
            'seed 5: save it SAVED in here, and keep it once the fix is in'
        )
        assert REPORT_SECTION not in sections['test_report.py::test_seeded[False]']
        assert REPORT_SECTION not in sections['test_report.py::test_unseeded_failure']
