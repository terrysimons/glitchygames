"""Tests of tests/circleci_test_split.py and tests/circleci_split_records.py: a machine's share.

The splitter is CircleCI's own command, which runs only in a CircleCI job, so it is stood in for
by its contract: it is given a file listing names (here, test files), one a line, and prints the
ones this machine runs, one a line, each a name it was given, dividing the same list the same way
on every machine.
"""

from __future__ import annotations

import contextlib
import html
import os
import random
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Literal

import pytest

from glitchygames.process import OutputCapture, run_command
from tests import circleci_split_records, circleci_test_split
from tests.circleci_split_records import (
    RECORDS_DIRECTORY_NAME,
    MachineRecord,
    audit_directory,
    audit_run,
    read_record,
    record_lines,
)
from tests.circleci_test_split import (
    CIRCLECI_SPLIT,
    CURRENT_TEST_VARIABLE,
    DEALT_TEST_FILES,
    DEFAULT_SPLIT_RECORD,
    HEAVY_MARKER,
    NODE_INDEX_VARIABLE,
    NODE_TOTAL_VARIABLE,
    SPLIT_RECORD_DIRECTORY,
    SPLIT_VARIABLE,
    SPLITTER_COMMAND,
    candidate_test_files,
    check_machine,
    choose_share,
    deal_tests,
    file_name,
    junit_test_name,
    repeated_junit_names,
    run_circleci_splitter,
    skips_file,
    split_files,
    split_names,
    split_record_path,
)
from tests.leaked_state_guard import NUMPY_GLOBAL_RANDOM, environment_holds, numpy_random_state

if TYPE_CHECKING:
    from collections.abc import Generator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The audit's own run in a child Python: a second is plenty, a minute is far more than it needs
AUDIT_TIMEOUT_SECONDS = 60.0

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

INNER_RUN_ARGUMENTS = ('-p', 'tests.circleci_test_split', '-p', 'no:randomly', '--assert=plain')
# Two inner test files; the stand-in splitters below keep test_kept.py
INNER_TESTS = {
    'test_kept': 'def test_one():\n    pass\n\ndef test_two():\n    pass\n',
    'test_left_out': 'def test_three():\n    pass\n',
}
# An inner dealt file: nine heavy cases and one light test
INNER_DEALT_FILE = 'test_heavy.py'
INNER_DEALT_TESTS = f"""
import pytest

@pytest.mark.{HEAVY_MARKER}(reason='a replay in a child process')
@pytest.mark.parametrize('case', range(9))
def test_replay(case):
    pass

def test_light():
    pass
"""


def finished(*, returncode: int, stdout: str, stderr: str) -> SimpleNamespace:
    """Return a finished child as ``run_command`` does (``returncode``, ``stdout``, ``stderr``).

    Returns:
        The stand-in result.

    """
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class StandInSplitter:
    """Keeps the names given at its making, of those it is given, recording each list given."""

    def __init__(self, *kept: str) -> None:
        """Keep ``kept``, given nothing yet."""
        self.kept = kept
        self.given: list[list[str]] = []

    def __call__(self, file_list: str) -> str:
        """Record the list and print the kept names it holds, one a line.

        Returns:
            The kept names, one a line.

        """
        names = file_list.splitlines()
        self.given.append(names)
        return ''.join(f'{name}\n' for name in names if name in self.kept)


class EveryNthSplitter:
    """As CircleCI's: every machine given one list keeps its own every ``total``-th name."""

    def __init__(self, *, index: int, total: int) -> None:
        """Be machine ``index`` of ``total``."""
        self.index = index
        self.total = total

    def __call__(self, name_list: str) -> str:
        """Keep this machine's names of the list, in the list's order.

        Returns:
            The kept names, one a line.

        """
        names = name_list.splitlines()
        return ''.join(f'{name}\n' for name in names[self.index :: self.total])


def split_environment(
    monkeypatch: pytest.MonkeyPatch, *, node_index: int = 0, node_total: int = 2
) -> None:
    """Set the split on, as a CircleCI machine (this process may itself be split).

    And as a run no test started: ``PYTEST_CURRENT_TEST`` is removed (pytest sets it at the
    start of each phase, so this holds for the test body), or the inner run would be nested and
    split nothing.
    """
    monkeypatch.delenv(CURRENT_TEST_VARIABLE, raising=False)
    monkeypatch.setenv(SPLIT_VARIABLE, CIRCLECI_SPLIT)
    monkeypatch.setenv(NODE_TOTAL_VARIABLE, str(node_total))
    monkeypatch.setenv(NODE_INDEX_VARIABLE, str(node_index))
    monkeypatch.delenv('PYTEST_XDIST_WORKER', raising=False)


def deal_the_inner_dealt_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the inner run's ``test_heavy.py`` the one dealt file (its rootdir is pytester's)."""
    monkeypatch.setattr(circleci_test_split, 'DEALT_TEST_FILES', (INNER_DEALT_FILE,))


# --- Naming tests as their JUnit report does (still held unique: tests/test_suite_collection.py)


@pytest.mark.parametrize(
    ('node_id', 'name'),
    [
        ('tests/test_a.py::test_one', 'tests.test_a.test_one'),
        ('tests/test_a.py::TestThing::test_two', 'tests.test_a.TestThing.test_two'),
        (
            'tests/deep/test_b.py::test_three[a/b-c\\d-[x]]',
            'tests.deep.test_b.test_three[a/b-c\\d-[x]]',
        ),
        (
            'src/games/x/tests/fixtures/replays/golden.jsonl.gz::golden',
            'src.games.x.tests.fixtures.replays.golden.jsonl.gz.golden',
        ),
    ],
)
def test_a_test_is_named_as_its_xunit1_junit_report_names_it(node_id, name):
    """classname.name: the file's dotted path without .py, then each part; parameters whole."""
    assert junit_test_name(node_id=node_id) == name


def test_the_names_this_process_reports_match_its_junit_report(pytester):
    """The names ``junit_test_name`` gives are those pytest's own xunit1 report writes, joined."""
    pytester.makepyfile(
        test_names="""
        import pytest

        class TestGroup:
            def test_in_a_class(self):
                pass

        @pytest.mark.parametrize('value', ['a/b', 'c\\\\d', '[x]', 'with space'])
        def test_with_parameters(value):
            pass
        """
    )

    result = pytester.runpytest_inprocess(
        '-p',
        'no:randomly',
        '-o',
        'junit_family=xunit1',
        '--junitxml=report.xml',
        '-q',
        '--collect-only',
    )
    node_ids = [line for line in result.stdout.lines if '::' in line]
    pytester.runpytest_inprocess(
        '-p', 'no:randomly', '-o', 'junit_family=xunit1', '--junitxml=report.xml', '-q'
    )
    # The report's own attributes, unescaped (no XML parser: bandit refuses the standard one)
    report = (pytester.path / 'report.xml').read_text(encoding='utf-8')
    reported = {
        f'{html.unescape(classname)}.{html.unescape(name)}'
        for classname, name in re.findall(r'<testcase classname="([^"]*)" name="([^"]*)"', report)
    }

    assert len(node_ids) == 5
    assert {junit_test_name(node_id=node_id) for node_id in node_ids} == reported


def test_no_repeated_name_among_distinct_tests():
    """Every test's name is its own: nothing found."""
    assert (
        repeated_junit_names(
            node_ids=['tests/a.py::test_x[1]', 'tests/a.py::test_x[2]', 'tests/b.py::test_x']
        )
        == []
    )


def test_the_same_name_from_two_files_is_found():
    """A class in one file and a module of the class's name in a folder name one test alike."""
    assert repeated_junit_names(
        node_ids=[
            'tests/test_a.py::TestThing::test_y',
            'tests/test_a/TestThing.py::test_y',
            'tests/test_b.py::test_y',
        ]
    ) == ['tests.test_a.TestThing.test_y']


def test_names_that_drop_the_parameters_are_found_repeated():
    """A naming that loses the parameters (planted) makes every case of a test one name."""

    def without_parameters(*, node_id: str) -> str:
        return junit_test_name(node_id=node_id.partition('[')[0])

    assert repeated_junit_names(
        node_ids=['tests/a.py::test_x[1]', 'tests/a.py::test_x[2]', 'tests/a.py::test_z'],
        name_of=without_parameters,
    ) == ['tests.a.test_x']


# --- Listing and splitting the files


def make_suite(*, root: Path, files: dict[str, str]) -> None:
    """Write test files (their text by path from ``root``)."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')


def list_suite(*, root: Path, start_paths: list[Path] | None = None) -> list[str]:
    """Return ``candidate_test_files`` for a suite, with this project's pytest settings.

    Returns:
        The listed files.

    """
    return candidate_test_files(
        start_paths=[root] if start_paths is None else start_paths,
        root=root,
        python_files=['test_*.py'],
        norecursedirs=['build', '__pycache__'],
    )


def test_every_test_file_and_golden_replay_is_listed_and_nothing_else(tmp_path):
    """The files pytest would collect: ``python_files`` and golden replays.

    Never a file in a ``norecursedirs`` folder or a virtual environment, nor a helper module, nor
    a recording outside ``fixtures/replays``. (A bookmarked copy is left out by the collector's
    own rule, ``is_bookmarked_copy``, which reads the trace's header.)
    """
    make_suite(
        root=tmp_path,
        files={
            'tests/test_a.py': '',
            'tests/helpers.py': '',
            'tests/deep/test_b.py': '',
            'tests/build/test_built.py': '',
            'tests/venv/test_in_venv.py': '',
            'tests/venv/pyvenv.cfg': '',
            'game/tests/fixtures/replays/golden.jsonl.gz': '',
            'game/tests/fixtures/other.jsonl.gz': '',
        },
    )

    listed = list_suite(root=tmp_path)

    assert sorted(listed) == sorted(
        str(Path(name))
        for name in (
            'tests/test_a.py',
            'tests/deep/test_b.py',
            'game/tests/fixtures/replays/golden.jsonl.gz',
        )
    )


def test_a_file_is_named_as_pytest_names_its_tests_file(pytester):
    """``file_name`` is a test's JUnit ``file`` attribute (its location), the platform's way."""
    pytester.makepyfile(**{'deep/test_where': 'def test_here():\n    pass\n'})
    items, _recorder = pytester.inline_genitems('-p', 'no:randomly')

    assert [item.location[0] for item in items] == [
        file_name(path=items[0].path, root=pytester.path)
    ]


def test_every_listed_file_goes_to_the_splitter_once_sorted_and_dealt_files_never(monkeypatch):
    """Sorted, whatever the order listed: every machine must give the splitter one list.

    The dealt files are collected on every machine instead, so the splitter never sees them.
    """
    monkeypatch.setattr(circleci_test_split, 'DEALT_TEST_FILES', ('tests/test_dealt.py',))
    splitter = StandInSplitter(str(Path('tests/test_b.py')))
    listed = [
        str(Path(name))
        for name in ('tests/test_c.py', 'tests/test_dealt.py', 'tests/test_b.py', 'a/test_a.py')
    ]

    split = split_files(listed=listed, run_splitter=splitter)

    assert splitter.given == [sorted(name for name in listed if 'dealt' not in name)]
    assert split.kept == frozenset({str(Path('tests/test_b.py'))})
    assert split.listed == tuple(listed)


def test_the_names_kept_are_the_ones_the_splitter_prints():
    """Its blank lines and surrounding spaces aside."""
    kept = split_names(names=['a', 'b', 'c'], run_splitter=lambda _list: '\n a \n\nc\n')

    assert kept == frozenset({'a', 'c'})


def test_a_file_the_splitter_was_not_given_stops_the_run():
    """A name it made up (or a name spelled another way) would match no file: refused, named."""
    with pytest.raises(pytest.UsageError, match=r'named files it was not given: elsewhere'):
        split_names(names=['a'], run_splitter=lambda _list: 'a\nelsewhere\n')


def test_a_name_given_twice_stops_the_run():
    """Every machine must give the splitter one list of distinct names."""
    with pytest.raises(pytest.UsageError, match=r'given these twice: a'):
        split_names(names=['a', 'b', 'a'], run_splitter=lambda name_list: name_list)


def test_nothing_to_split_asks_no_splitter():
    """A run given only dealt files (or none) keeps no file and runs no splitter."""
    assert (
        split_names(
            names=[], run_splitter=lambda _list: pytest.fail('the splitter ran for no names')
        )
        == frozenset()
    )


@pytest.mark.parametrize(('index', 'total'), [(3, 3), (4, 3), (-1, 3), (0, 0), (0, -2)])
def test_a_machine_outside_the_total_stops_the_run(index, total):
    """An index at or past the total would run no share at all: refused."""
    with pytest.raises(pytest.UsageError, match=f'not machine {index} of {total}'):
        check_machine(index=index, total=total)
    with pytest.raises(pytest.UsageError):
        deal_tests(
            heavy_node_ids=[], other_node_ids=['tests/a.py::test_one'], index=index, total=total
        )


@pytest.mark.parametrize(('index', 'total'), [(0, 1), (0, 3), (2, 3), (5, 6)])
def test_a_machine_within_the_total_is_accepted(index, total):
    """Every index from 0 to the total less one is a machine."""
    check_machine(index=index, total=total)


# --- Dealing the dealt files' tests


@pytest.mark.parametrize(
    ('heavy_count', 'other_count', 'total'),
    [
        # More heavy tests than machines
        (42, 0, 3),
        (43, 5, 3),
        (44, 61, 3),
        (7, 1, 2),
        (214, 61, 6),
        (38, 2, 6),
        # Fewer
        (2, 0, 3),
        (5, 3, 6),
        (1, 1, 6),
        (0, 4, 3),
        # As many
        (3, 3, 3),
        (6, 0, 6),
        # One machine
        (214, 61, 1),
        (1, 0, 1),
        (0, 0, 1),
    ],
)
def test_the_machines_heavy_and_dealt_counts_each_differ_by_at_most_one(
    heavy_count, other_count, total
):
    """Dealt round-robin in a stable order, heavy first, the others going on from there.

    Every machine gets ``heavy_count // total`` heavy tests or one more, and the same for all the
    dealt tests: the dealt files' other tests are spread across the machines too. The shares
    are disjoint and hold every dealt test.
    """
    heavy = [f'tests/test_heavy.py::test_case[{number}]' for number in range(heavy_count)]
    others = [f'tests/test_heavy.py::test_light[{number}]' for number in range(other_count)]
    shares = [
        deal_tests(
            heavy_node_ids=list(reversed(heavy)),
            other_node_ids=[*others, *heavy],
            index=index,
            total=total,
        )
        for index in range(total)
    ]
    heavy_counts = [len(share & set(heavy)) for share in shares]
    counts = [len(share) for share in shares]
    count = heavy_count + other_count

    assert sorted(node_id for share in shares for node_id in share) == sorted(heavy + others)
    assert set(heavy_counts) <= {heavy_count // total, heavy_count // total + 1}
    assert set(counts) <= {count // total, count // total + 1}


def test_a_heavy_test_outside_the_dealt_files_stops_the_run_naming_both():
    """Its file would go whole to one machine, its heavy tests with it."""
    split = split_files(listed=['tests/test_new.py'], run_splitter=lambda name_list: name_list)

    with pytest.raises(
        pytest.UsageError,
        match=rf'outside DEALT_TEST_FILES \({re.escape(DEALT_TEST_FILES[0])}.*: '
        r'tests/test_new\.py::test_heavy \(tests/test_new\.py\)',
    ):
        choose_share(
            split=split,
            test_files={'tests/test_new.py::test_heavy': 'tests/test_new.py'},
            heavy_node_ids=['tests/test_new.py::test_heavy'],
            index=0,
            total=1,
        )


def test_a_test_from_a_file_the_listing_missed_stops_the_run_naming_it():
    """No machine's share accounts for it, and every machine would run it."""
    split = split_files(listed=['tests/test_a.py'], run_splitter=lambda name_list: name_list)

    with pytest.raises(pytest.UsageError, match=r'did not list .*: tests/test_unlisted\.py'):
        choose_share(
            split=split,
            test_files={
                'tests/test_a.py::test_one': 'tests/test_a.py',
                'tests/test_unlisted.py::test_two': 'tests/test_unlisted.py',
            },
            heavy_node_ids=[],
            index=0,
            total=1,
        )


def test_the_dealt_files_are_exactly_the_test_files_that_use_the_heavy_marker():
    """DEALT_TEST_FILES is every test file whose text uses the marker, and no other.

    A heavy test in a file missing from the list stops the run (all its file's tests would go to
    one machine), and a listed file without one deals for nothing. A marker applied some way the
    text does not show (a conftest adding it to items) is not detected: list it here by hand.
    """
    marker_use = re.compile(rf'pytest\.mark\.{HEAVY_MARKER}\b')
    test_files = sorted(
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in [
            *(PROJECT_ROOT / 'tests').rglob('test_*.py'),
            *(PROJECT_ROOT / 'src').glob('*/*/tests/**/test_*.py'),
        ]
    )
    users = [
        path
        for path in test_files
        if marker_use.search((PROJECT_ROOT / path).read_text(encoding='utf-8'))
    ]

    assert users, f'no test file uses the {HEAVY_MARKER} marker: the detection is stale'
    assert list(DEALT_TEST_FILES) == users


# --- Every test runs on exactly one machine (the unit invariant)

# A stand-in suite: each file's tests, a heavy one marked by its name. tests/test_dealt.py is the
# dealt file; the replay is a golden replay's one test
SIMULATED_SUITE = {
    'tests/test_dealt.py': [
        *(f'tests/test_dealt.py::test_replay_heavy[{case}]' for case in range(13)),
        *(f'tests/test_dealt.py::test_light[{case}]' for case in range(4)),
    ],
    'tests/test_alpha.py': [f'tests/test_alpha.py::test_{case}' for case in range(5)],
    'tests/deep/test_beta.py': [f'tests/deep/test_beta.py::test_{case}' for case in range(9)],
    'tests/deep/test_gamma.py': ['tests/deep/test_gamma.py::test_only'],
    'tests/timing/test_wall_clock.py': [f'tests/timing/test_wall_clock.py::test_{c}' for c in 'xy'],
    'game/tests/test_game_one.py': [
        f'game/tests/test_game_one.py::test_{case}' for case in range(3)
    ],
    'game/tests/fixtures/replays/golden.jsonl.gz': [
        'game/tests/fixtures/replays/golden.jsonl.gz::game/golden'
    ],
}
# The paths each run is given: the main run (the whole suite), and a run given only some files,
# as the test session's wall_clock run is
SIMULATED_RUNS = {
    'whole suite': None,
    'wall_clock files': ['tests/timing/test_wall_clock.py', 'tests/deep/test_gamma.py'],
}


def simulate_machine(*, root: Path, start: list[str] | None, index: int, total: int) -> set[str]:
    """Return the tests one machine runs, as the plugin chooses them, collecting only its files.

    The machine lists the files, splits them (CircleCI's splitter stood in for), collects every
    file it does not skip (``skips_file``, the import-time rule), in its own rolled order, and
    keeps those tests and its dealt share (``choose_share``, the plugin's own checks).

    Returns:
        The node ids it runs.

    """
    start_paths = None if start is None else [root / name for name in start]
    split = split_files(
        listed=list_suite(root=root, start_paths=start_paths),
        run_splitter=EveryNthSplitter(index=index, total=total),
    )
    in_scope = [name for name in SIMULATED_SUITE if start is None or name in start]
    collected = [
        str(Path(name)) for name in in_scope if not skips_file(name=str(Path(name)), split=split)
    ]
    turn = index % len(collected) if collected else 0
    collected = collected[turn:] + collected[:turn]
    test_files = {
        node_id: name for name in collected for node_id in SIMULATED_SUITE[Path(name).as_posix()]
    }
    share = choose_share(
        split=split,
        test_files=test_files,
        heavy_node_ids=[node_id for node_id in test_files if '_heavy' in node_id],
        index=index,
        total=total,
    )
    return set(test_files) - share.elsewhere


@pytest.mark.parametrize('run', list(SIMULATED_RUNS))
@pytest.mark.parametrize('total', [1, 2, 3, 4, 5, 6])
def test_every_collected_test_runs_on_exactly_one_machine(tmp_path, monkeypatch, run, total):
    """The invariant: the machines' shares, files and dealt tests, together hold every test once.

    Each simulated machine collects only its own files and the dealt file, in its own order (as
    each CI machine rolls its own), with the plugin's own listing, skip rule and checks. A listing
    that drops a file stops every machine (planted 2026-12-10: every whole-suite case failed). The
    second run is given only some files, as the test session's wall_clock run is.
    """
    monkeypatch.setattr(circleci_test_split, 'DEALT_TEST_FILES', ('tests/test_dealt.py',))
    make_suite(root=tmp_path, files=dict.fromkeys(SIMULATED_SUITE, ''))
    start = SIMULATED_RUNS[run]
    expected = sorted(
        node_id
        for name, node_ids in SIMULATED_SUITE.items()
        if start is None or name in start
        for node_id in node_ids
    )

    shares = [
        simulate_machine(root=tmp_path, start=start, index=index, total=total)
        for index in range(total)
    ]

    assert sorted(node_id for share in shares for node_id in share) == expected


# --- The plugin, through pytest's hooks


def test_a_run_a_test_started_keeps_all_its_tests_under_a_split_environment(pytester, monkeypatch):
    """A nested run (pytester, a tool's pytest) inherits a CI machine's split variables: inactive.

    #286's Windows job (5096) ran this module's own tests on a split machine: a pytester run
    inherited GLITCHYGAMES_TEST_SPLIT and the node index, asked the real splitter, and its one
    test went to another machine. A pytest that configures while PYTEST_CURRENT_TEST is set was
    started by a test, as the draws_frames check rules (glitchygames.testing.frame_fingerprints).
    """
    assert not environment_holds(name=CURRENT_TEST_VARIABLE, value=None)
    monkeypatch.setenv(SPLIT_VARIABLE, CIRCLECI_SPLIT)
    monkeypatch.setenv(NODE_TOTAL_VARIABLE, '3')
    monkeypatch.setenv(NODE_INDEX_VARIABLE, '1')
    monkeypatch.setattr(
        circleci_test_split,
        'run_circleci_splitter',
        lambda _list: pytest.fail('a nested run asked the splitter'),
    )
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=3)
    assert not (pytester.path / DEFAULT_SPLIT_RECORD).exists()


def test_unset_the_plugin_runs_every_test(pytester, monkeypatch):
    """Through pytest's hooks: no variable, no splitter, nothing deselected."""
    monkeypatch.delenv(SPLIT_VARIABLE, raising=False)
    monkeypatch.setattr(
        circleci_test_split,
        'run_circleci_splitter',
        lambda _list: pytest.fail('the splitter ran with the split off'),
    )
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=3)


def test_set_the_plugin_runs_only_the_kept_files_and_records_the_share(pytester, monkeypatch):
    """The kept files' tests run, the others are never collected; the share is written."""
    split_environment(monkeypatch, node_index=1)
    splitter = StandInSplitter('test_kept.py')
    monkeypatch.setattr(circleci_test_split, 'run_circleci_splitter', splitter)
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=2)
    assert splitter.given == [['test_kept.py', 'test_left_out.py']]
    record = (pytester.path / DEFAULT_SPLIT_RECORD).read_text(encoding='utf-8').splitlines()
    assert record == [
        '# CircleCI machine 1 of 2: 1 of 2 files, 0 of 0 dealt tests (0 of 0 heavy)',
        'kept file test_kept.py',
        '     file test_left_out.py',
    ]


def test_a_machine_never_imports_a_file_outside_its_share(pytester, monkeypatch):
    """Another machine's file is skipped before import: one that fails to import breaks nothing."""
    split_environment(monkeypatch)
    monkeypatch.setattr(
        circleci_test_split, 'run_circleci_splitter', StandInSplitter('test_kept.py')
    )
    pytester.makepyfile(
        test_kept=INNER_TESTS['test_kept'],
        test_elsewhere='raise RuntimeError("imported on the wrong machine")\n',
    )

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=2)
    assert 'imported on the wrong machine' not in result.stdout.str()


def test_a_collected_file_the_listing_missed_stops_the_run_naming_it(pytester, monkeypatch):
    """A listing that misses a file (planted) would leave it to every machine: refused."""
    split_environment(monkeypatch)
    listing = circleci_test_split.candidate_test_files
    monkeypatch.setattr(
        circleci_test_split,
        'candidate_test_files',
        lambda **arguments: [name for name in listing(**arguments) if 'left_out' not in name],
    )
    monkeypatch.setattr(circleci_test_split, 'run_circleci_splitter', lambda name_list: name_list)
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(['*did not list*: test_left_out.py*'])


def test_a_heavy_test_outside_the_dealt_files_stops_the_run(pytester, monkeypatch):
    """Through pytest's hooks: a marked test in an ordinary file is refused, naming it."""
    split_environment(monkeypatch)
    monkeypatch.setattr(circleci_test_split, 'run_circleci_splitter', lambda name_list: name_list)
    pytester.makepyfile(test_heavy=INNER_DEALT_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f'*{HEAVY_MARKER} in a file outside DEALT_TEST_FILES*'])


def test_a_dealt_files_tests_are_dealt_across_the_machines(pytester, monkeypatch):
    """Three machines, nine heavy cases and one light test: three heavy each, the light one next.

    The dealt file never reaches the splitter, and an ordinary file's tests stay together on one
    machine.
    """
    deal_the_inner_dealt_file(monkeypatch)
    pytester.makepyfile(test_heavy=INNER_DEALT_TESTS, test_kept=INNER_TESTS['test_kept'])
    passed = []
    for index in range(3):
        split_environment(monkeypatch, node_index=index, node_total=3)
        splitter = StandInSplitter('test_kept.py') if index == 2 else StandInSplitter()
        monkeypatch.setattr(circleci_test_split, 'run_circleci_splitter', splitter)

        result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, '-v')

        assert splitter.given == [['test_kept.py']]
        passed.append(result.parseoutcomes()['passed'])
        record = read_record(text=(pytester.path / DEFAULT_SPLIT_RECORD).read_text('utf-8'))
        assert sum(record.tests.values()) == (4 if index == 0 else 3)
        assert re.findall(r'test_replay\[\d\] PASSED', result.stdout.str()).__len__() == 3

    # Machine 0: three heavy and the light test; machine 2: three heavy and the kept file's two
    assert passed == [4, 3, 5]


def test_the_heavy_marker_is_registered(pytester):
    """Under --strict-markers a marked test is collected: the plugin registers the marker."""
    pytester.makepyfile(
        test_marked=f"""
        import pytest

        @pytest.mark.{HEAVY_MARKER}(reason='heavy')
        def test_marked():
            pass
        """
    )

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, '--strict-markers')

    result.assert_outcomes(passed=1)


# A shuffled inner run, as the test session's (noxfile.RANDOM_ORDER_PYTEST_ARGUMENTS): reorder
# only, leaving random's state as it was, which this process's state guard checks
SHUFFLED_RUN_ARGUMENTS = (
    '-p',
    'tests.circleci_test_split',
    '-p',
    'randomly',
    '--randomly-dont-reset-seed',
)


@contextlib.contextmanager
def global_random_states_kept() -> Generator[None]:
    """Put random's and numpy's global states back after in-process pytest-randomly runs.

    pytest-randomly seeds both as it shuffles, in this process: this suite's state guard
    (tests/leaked_state_guard.py) would fail the test for it.

    Yields:
        Nothing: the block runs, then both states are put back.

    """
    random_state = random.getstate()
    numpy_state = numpy_random_state()
    try:
        yield
    finally:
        random.setstate(random_state)
        NUMPY_GLOBAL_RANDOM.set_state(numpy_state)


def collected_order(result: pytest.RunResult) -> list[str]:
    """Return the node ids a ``--collect-only -q`` run printed, in its order.

    Returns:
        The node ids.

    """
    return [line for line in result.stdout.lines if '::' in line]


def test_a_machines_shuffled_order_replays_from_its_record(pytester, monkeypatch):
    """Its record's kept files and tests, given to pytest with its seed, repeat its order.

    pytest-randomly's keys depend on each item's own name, so a share collected alone shuffles
    as the whole suite does, filtered to the share: what the failure message's replay says.
    """
    deal_the_inner_dealt_file(monkeypatch)
    pytester.makepyfile(
        test_heavy=INNER_DEALT_TESTS,
        test_kept=INNER_TESTS['test_kept'],
        test_left_out=INNER_TESTS['test_left_out'],
        test_more='def test_four():\n    pass\n\ndef test_five():\n    pass\n',
    )
    shuffled = (*SHUFFLED_RUN_ARGUMENTS, '--randomly-seed=4242', '-q', '--collect-only')
    monkeypatch.setattr(
        circleci_test_split,
        'run_circleci_splitter',
        StandInSplitter('test_kept.py', 'test_more.py'),
    )

    with global_random_states_kept():
        whole = collected_order(pytester.runpytest_inprocess(*shuffled))
        split_environment(monkeypatch, node_index=1, node_total=2)
        machine = collected_order(pytester.runpytest_inprocess(*shuffled))
        record = read_record(text=(pytester.path / DEFAULT_SPLIT_RECORD).read_text('utf-8'))
        monkeypatch.delenv(SPLIT_VARIABLE)
        named = [
            *(name for name, kept in record.files.items() if kept),
            *(node_id for node_id, kept in record.tests.items() if kept),
        ]
        replayed = collected_order(pytester.runpytest_inprocess(*shuffled, *named))

    assert machine == [node_id for node_id in whole if node_id in set(machine)]
    assert replayed == machine
    assert len(machine) == 2 + 2 + 5
    assert machine != sorted(machine)


@pytest.mark.parametrize(
    ('junit_report', 'record'),
    [
        (None, DEFAULT_SPLIT_RECORD),
        ('', DEFAULT_SPLIT_RECORD),
        ('test-results/junit.xml', SPLIT_RECORD_DIRECTORY / 'test-split-junit.txt'),
        (
            'test-results/junit-wall-clock.xml',
            SPLIT_RECORD_DIRECTORY / 'test-split-junit-wall-clock.txt',
        ),
    ],
)
def test_a_runs_share_record_is_named_after_its_junit_report(junit_report, record):
    """Each report its own record; a run with no report writes the default one."""
    assert split_record_path(junit_report=junit_report) == record


def test_two_runs_on_one_machine_each_keep_their_own_share_record(pytester, monkeypatch):
    """The test session's main run and its wall_clock run each leave their share.

    Both wrote test-results/test-split.txt until 2026-11-23, so the second (the wall_clock run)
    overwrote the first's: job 5210's machine 0 kept only "2 of 5 tests (0 of 0 heavy, dealt)".
    The second run lists only the files it is given.
    """
    split_environment(monkeypatch)
    monkeypatch.setattr(
        circleci_test_split, 'run_circleci_splitter', StandInSplitter('test_kept.py')
    )
    pytester.makepyfile(**INNER_TESTS)

    main = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, '--junitxml=test-results/junit.xml')
    wall_clock = pytester.runpytest_inprocess(
        *INNER_RUN_ARGUMENTS, '--junitxml=test-results/junit-wall-clock.xml', 'test_left_out.py'
    )

    main.assert_outcomes(passed=2)
    # Named on the command line, test_left_out.py is collected, and deselected: another
    # machine's, as the splitter said
    wall_clock.assert_outcomes(deselected=1)
    main_record = pytester.path / SPLIT_RECORD_DIRECTORY / 'test-split-junit.txt'
    wall_clock_record = pytester.path / SPLIT_RECORD_DIRECTORY / 'test-split-junit-wall-clock.txt'
    assert main_record.read_text(encoding='utf-8').splitlines()[0] == (
        '# CircleCI machine 0 of 2: 1 of 2 files, 0 of 0 dealt tests (0 of 0 heavy)'
    )
    assert wall_clock_record.read_text(encoding='utf-8').splitlines() == [
        '# CircleCI machine 0 of 2: 0 of 1 files, 0 of 0 dealt tests (0 of 0 heavy)',
        '     file test_left_out.py',
    ]
    assert not (pytester.path / DEFAULT_SPLIT_RECORD).exists()


def test_an_xdist_worker_after_the_first_writes_no_record(pytester, monkeypatch):
    """Every worker splits alike; only the first (or no worker) writes the share's file."""
    split_environment(monkeypatch)
    monkeypatch.setenv('PYTEST_XDIST_WORKER', 'gw1')
    monkeypatch.setattr(
        circleci_test_split, 'run_circleci_splitter', StandInSplitter('test_kept.py')
    )
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    result.assert_outcomes(passed=2)
    assert not (pytester.path / DEFAULT_SPLIT_RECORD).exists()


# Each xdist worker's stand-in splitter and dealt file: the inner run's conftest.py sets them in
# the worker's own process (the outer test's monkeypatch does not reach a worker). Only in a
# worker: the in-process controller imports this conftest too, in this test's own process
WORKER_SPLITTER_CONFTEST = f"""
import os

from tests import circleci_test_split


def every_other_file(name_list):
    names = name_list.splitlines()
    index = int(os.environ['CIRCLE_NODE_INDEX'])
    return ''.join(f'{{name}}\\n' for name in names[index::2])


if os.environ.get('PYTEST_XDIST_WORKER'):
    circleci_test_split.run_circleci_splitter = every_other_file
    circleci_test_split.DEALT_TEST_FILES = ({INNER_DEALT_FILE!r},)
"""


def test_every_xdist_worker_keeps_the_same_share_and_the_controller_splits_nothing(
    pytester, monkeypatch
):
    """Two workers each list the files and ask the splitter: one share, each test run once.

    pytest-xdist itself stops a run whose workers collected different tests, so a pass means
    both kept the same share.

    The controller collects nothing, so it never lists or splits (the stand-in fails it if
    asked: a controller's run of the plugin's split is in this process).
    """
    split_environment(monkeypatch, node_index=1, node_total=2)
    monkeypatch.setenv('PYTHONPATH', str(PROJECT_ROOT))
    monkeypatch.setattr(
        circleci_test_split,
        'run_circleci_splitter',
        lambda _list: pytest.fail('the xdist controller asked the splitter'),
    )
    pytester.makeconftest(WORKER_SPLITTER_CONFTEST)
    pytester.makepyfile(
        test_heavy=INNER_DEALT_TESTS,
        test_kept=INNER_TESTS['test_kept'],
        test_left_out=INNER_TESTS['test_left_out'],
    )

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS, '-n', '2', '-v')

    # Machine 1 of 2: test_left_out.py (sorted list's second), and five of the dealt ten
    result.assert_outcomes(passed=1 + 5)
    assert 'PASSED test_left_out.py::test_three' in result.stdout.str()


def test_any_other_value_of_the_variable_stops_the_run(pytester, monkeypatch):
    """Only ``circleci`` is a split: a typo never runs the whole suite, or none of it, quietly."""
    monkeypatch.delenv(CURRENT_TEST_VARIABLE, raising=False)
    monkeypatch.setenv(SPLIT_VARIABLE, 'circle')
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"*{SPLIT_VARIABLE} must be 'circleci' or unset, not 'circle'*"])


@pytest.mark.parametrize('missing', [NODE_TOTAL_VARIABLE, NODE_INDEX_VARIABLE])
def test_the_split_without_circlecis_node_variables_stops_the_run(pytester, monkeypatch, missing):
    """Outside a CircleCI job with ``parallelism`` the split has no machine to be: refused."""
    split_environment(monkeypatch)
    monkeypatch.delenv(missing)
    pytester.makepyfile(**INNER_TESTS)

    result = pytester.runpytest_inprocess(*INNER_RUN_ARGUMENTS)

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f'*needs {missing}*'])


def test_the_splitter_is_given_the_list_in_a_file_and_its_answer_returned(mocker, tmp_path):
    """``circleci tests split ... <file>``: the list written to the file named, the answer read."""
    input_path = tmp_path / 'test-results' / 'input.txt'
    mocker.patch.object(circleci_test_split, 'SPLIT_INPUT', input_path)
    mocker.patch.object(circleci_test_split.shutil, 'which', return_value='/bin/circleci')
    given: dict[str, object] = {}

    def stand_in_run_command(*, command, environment, timeout_seconds, capture_output):
        given['command'] = list(command)
        given['list'] = Path(command[-1]).read_text(encoding='utf-8')
        given['capture_output'] = capture_output
        del environment, timeout_seconds
        return finished(returncode=0, stdout='a\n', stderr='no matching timings\n')

    mocker.patch.object(circleci_test_split, 'run_command', side_effect=stand_in_run_command)

    mocker.patch.object(circleci_test_split, 'SPLIT_MESSAGES', tmp_path / 'messages.txt')
    answer = run_circleci_splitter('a\nb\n')

    assert answer == 'a\n'
    assert (tmp_path / 'messages.txt').read_text(encoding='utf-8') == 'no matching timings\n'
    assert given['command'] == ['/bin/circleci', *SPLITTER_COMMAND, str(input_path)]
    assert '--timings-type=filename' in SPLITTER_COMMAND
    assert given['list'] == 'a\nb\n'
    assert given['capture_output'] == circleci_test_split.OutputCapture.APART


def test_a_failing_splitter_stops_the_run_naming_its_error(mocker, tmp_path):
    """Its exit status and standard error, in the refusal."""
    mocker.patch.object(circleci_test_split, 'SPLIT_INPUT', tmp_path / 'input.txt')
    mocker.patch.object(circleci_test_split, 'SPLIT_MESSAGES', tmp_path / 'messages.txt')
    mocker.patch.object(circleci_test_split.shutil, 'which', return_value='/bin/circleci')
    mocker.patch.object(
        circleci_test_split,
        'run_command',
        return_value=finished(returncode=2, stdout='', stderr='no timings\n'),
    )

    with pytest.raises(pytest.UsageError, match=r'failed \(2\): no timings'):
        run_circleci_splitter('a.py\n')


def test_no_circleci_command_stops_the_run(mocker):
    """Set outside a CircleCI job, where there is no ``circleci``: refused, saying so."""
    mocker.patch.object(circleci_test_split.shutil, 'which', return_value=None)

    with pytest.raises(pytest.UsageError, match=r'needs the circleci command'):
        run_circleci_splitter('a.py\n')


# --- The share record and the audit after the job


def test_a_record_reads_back_as_written_odd_names_included():
    """Names with spaces, brackets, slashes and backslashes survive the record."""
    record = MachineRecord(
        index=2,
        total=3,
        files={'tests/test a.py': True, 'tests\\windows\\test_b.py': False},
        tests={'tests/t.py::test_x[a/b c\\d [x]]': True, 'tests/t.py::test_y': False},
    )

    lines = record_lines(record=record, heavy_tests=frozenset({'tests/t.py::test_y'}))

    assert lines[0] == '# CircleCI machine 2 of 3: 1 of 2 files, 1 of 2 dealt tests (0 of 1 heavy)'
    assert read_record(text='\n'.join(lines) + '\n') == record


@pytest.mark.parametrize(
    'text',
    ['', 'kept file tests/a.py\n', '# CircleCI machine 0 of 1: x\nkept tests/a.py\n'],
    ids=['empty', 'no header', 'no kind'],
)
def test_a_text_that_is_not_a_record_is_refused(text):
    """The audit reads only what the plugin writes."""
    with pytest.raises(ValueError, match='not a test split record'):
        read_record(text=text)


def machine_records(*, total: int) -> list[MachineRecord]:
    """Return ``total`` machines' records that hold every file and dealt test once.

    Returns:
        The records, machine 0 first.

    """
    files = [f'tests/test_{number}.py' for number in range(7)]
    tests = [f'tests/test_dealt.py::test_case[{number}]' for number in range(5)]
    return [
        MachineRecord(
            index=index,
            total=total,
            files={name: position % total == index for position, name in enumerate(files)},
            tests={name: position % total == index for position, name in enumerate(tests)},
        )
        for index in range(total)
    ]


def keep(
    record: MachineRecord, *, kind: Literal['files', 'tests'], name: str, kept: bool
) -> MachineRecord:
    """Return a record with one file's or test's mark changed.

    Returns:
        The changed record.

    """
    if kind == 'files':
        return record._replace(files=record.files | {name: kept})
    return record._replace(tests=record.tests | {name: kept})


@pytest.mark.parametrize('total', [1, 2, 3, 6])
def test_the_audit_passes_when_every_file_and_dealt_test_ran_once(total):
    """Every machine's record, every listed file and dealt test kept by exactly one."""
    assert audit_run(run='test-split-junit.txt', records=machine_records(total=total)) == []


def planted_missing_machine(records: list[MachineRecord]) -> list[MachineRecord]:
    """Machine 1 left no record (its files and tests ran nowhere the audit can see).

    Returns:
        The records.

    """
    return [record for record in records if record.index != 1]


def planted_file_kept_twice(records: list[MachineRecord]) -> list[MachineRecord]:
    """Machine 0 also kept machine 1's first file.

    Returns:
        The records.

    """
    return [keep(records[0], kind='files', name='tests/test_1.py', kept=True), *records[1:]]


def planted_dealt_test_kept_twice(records: list[MachineRecord]) -> list[MachineRecord]:
    """Machine 2 also ran machine 0's first dealt test.

    Returns:
        The records.

    """
    changed = keep(records[2], kind='tests', name='tests/test_dealt.py::test_case[0]', kept=True)
    return [*records[:2], changed, *records[3:]]


def planted_dealt_test_never_kept(records: list[MachineRecord]) -> list[MachineRecord]:
    """Machine 1 skipped its first dealt test.

    Returns:
        The records.

    """
    changed = keep(records[1], kind='tests', name='tests/test_dealt.py::test_case[1]', kept=False)
    return [records[0], changed, *records[2:]]


def planted_disagreeing_lists(records: list[MachineRecord]) -> list[MachineRecord]:
    """Machine 2 was given one more file than the others, and kept it.

    Returns:
        The records.

    """
    return [*records[:2], keep(records[2], kind='files', name='tests/test_x.py', kept=True)]


@pytest.mark.parametrize(
    ('plant', 'problem'),
    [
        (planted_missing_machine, r'no record from machine\(s\) \[1\] of 3'),
        (planted_file_kept_twice, r'files more than one machine ran: tests/test_1\.py'),
        (
            planted_dealt_test_kept_twice,
            r'dealt tests more than one machine ran: tests/test_dealt\.py::test_case\[0\]',
        ),
        (
            planted_dealt_test_never_kept,
            r'dealt tests no machine ran: tests/test_dealt\.py::test_case\[1\]',
        ),
        (planted_disagreeing_lists, r'not given the same files'),
    ],
    ids=['missing machine', 'file twice', 'dealt test twice', 'dealt test never', 'lists differ'],
)
def test_the_audit_names_each_planted_fault(plant, problem):
    """A missing machine, a file or dealt test kept twice or never, or lists that differ."""
    problems = audit_run(run='test-split-junit.txt', records=plant(machine_records(total=3)))

    assert [line for line in problems if re.search(problem, line)], problems


def write_records(*, directory: Path, records: list[MachineRecord], run: str) -> None:
    """Write records as save-coverage-share-* leaves them: one folder a machine."""
    for record in records:
        path = directory / RECORDS_DIRECTORY_NAME / f'node-{record.index}' / run
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(record_lines(record=record, heavy_tests=frozenset())) + '\n')


def test_the_audit_reads_each_run_of_a_jobs_coverage_data_on_its_own(tmp_path, capsys):
    """The main run's and the wall_clock run's records are audited apart; a fault names its run."""
    write_records(directory=tmp_path, records=machine_records(total=3), run='test-split-junit.txt')
    write_records(
        directory=tmp_path,
        records=planted_missing_machine(machine_records(total=3)),
        run='test-split-junit-wall-clock.txt',
    )

    problems = audit_directory(directory=tmp_path)
    status = circleci_split_records.main([str(tmp_path)])

    assert problems
    assert {problem.split(':')[0] for problem in problems} == {'test-split-junit-wall-clock.txt'}
    assert 'test-split-junit-wall-clock.txt: no record from machine(s) [1] of 3' in problems
    assert status == 1
    assert 'test split audit: test-split-junit-wall-clock.txt' in capsys.readouterr().err


def test_the_audit_runs_on_the_standard_library_alone(tmp_path):
    """The combine job installs only coverage: the audit runs with no site-packages at all.

    ``python -S`` leaves site-packages off the path, so an import of pytest, pydantic or the
    engine fails it. From the repository root, as ``nox -s coverage-combine`` runs it.
    """
    write_records(directory=tmp_path, records=machine_records(total=2), run='test-split-junit.txt')

    completed = run_command(
        command=[sys.executable, '-S', '-m', 'tests.circleci_split_records', str(tmp_path)],
        environment={name: value for name, value in os.environ.items() if name != 'PYTHONPATH'},
        timeout_seconds=AUDIT_TIMEOUT_SECONDS,
        capture_output=OutputCapture.TOGETHER,
        working_directory=PROJECT_ROOT,
    )

    assert completed.returncode == 0, completed.stdout
    assert 'every file and dealt test ran once' in (completed.stdout or '')


def test_the_audit_passes_a_jobs_complete_records_and_refuses_none(tmp_path, capsys):
    """Complete records pass (status 0); a directory with no records at all is refused."""
    write_records(directory=tmp_path, records=machine_records(total=2), run='test-split-junit.txt')

    assert circleci_split_records.main([str(tmp_path)]) == 0
    assert 'every file and dealt test ran once' in capsys.readouterr().out
    assert audit_directory(directory=tmp_path / 'empty') == [
        f'no test split records in {tmp_path / "empty" / RECORDS_DIRECTORY_NAME}'
    ]
    assert circleci_split_records.main([]) == 2
