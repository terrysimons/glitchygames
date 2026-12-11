"""Run one CircleCI machine's share of the suite: whole files by timings, the heavy files dealt.

One machine ran the whole suite on Linux and stopped at CircleCI's one-hour job limit (jobs 3705
and 3707: 60.4 and 60.6 minutes, one Python each). With ``parallelism: N`` CircleCI starts N
copies of a job (``CIRCLE_NODE_INDEX`` 0 to ``CIRCLE_NODE_TOTAL`` - 1), and each runs a share
(the owner, 2026-11-18: "yes", and "Do it for windows too").

On only when ``GLITCHYGAMES_TEST_SPLIT`` is ``circleci`` (the split CI jobs set it); unset, it
does nothing, and any other value stops the run. A run a test started (``PYTEST_CURRENT_TEST`` set
when it configures: pytester, in process or as a child, or a tool's pytest) inherits a split
machine's variables and is never split: #286's Windows job (5096) split a pytester run's one test
away to another machine. The same rule as the draws_frames check
(glitchygames.testing.frame_fingerprints).

**The hybrid split** (the owner, 2026-12-10). A machine imports only its own test files, except
the few that hold the heaviest tests, which every machine imports and whose tests are dealt out:

1. **Every test file is listed before any is imported** (``candidate_test_files``: each
   ``python_files`` module and each golden replay, ``glitchygames.testing.replays``' rule, in the
   directories pytest recurses into, from the paths pytest was given).
2. **Ordinary files go whole to one machine, by timings.** Every listed file but the dealt ones
   (``DEALT_TEST_FILES``), sorted, goes once to ``circleci tests split --split-by=timings
   --timings-type=filename`` (through ``glitchygames.process.run_command``), which prints this
   machine's files. Sorted, because every machine must give the splitter the same list to get
   shares that fit together. Its timings are each file's time in the stored JUnit reports
   (``file`` attribute, ``junit_family=xunit1``: ``noxfile.py`` sets it with this variable); a
   file it has no timing for it weighs by name, and it says so on its standard error, which is
   kept in ``test-results/test-split-messages-<pid>.txt``. A listed file another machine runs is
   skipped before pytest imports it (``pytest_ignore_collect``), unless pytest was named it on
   its command line (pytest never skips those: the test session's wall_clock run names its three
   files), when its tests are collected and deselected.
3. **The dealt files are collected on every machine and their tests dealt round-robin.** These
   are the files holding tests marked ``heavy_replay(reason)`` (the most taxing: a replay in a
   child process and the like). Their heavy tests, sorted by node id, then their other tests,
   sorted, go round-robin: the first to machine 0, the next to machine 1, and so on, the second
   round going on from where the first stopped, so the machines' heavy counts differ by at most
   one, and so do their dealt counts, from a test's first run, with no timing data needed.

Why: each machine collected the whole suite and deselected all but its share from #286
(2026-11-23) until 2026-12-10, and importing every test module cost about 320 MiB a machine
(macOS, measured 2026-12-10, .ledger/briefs/item-share-only-collection-design.md); the deselected
items themselves were at most 85 MiB of it. Before #286 the split was file by file (#230), so all
42 cases of tests/test_every_recording_replays_inside_an_inner_game.py (1,585 s summed, up to
153 s a case) shared one machine: on #285's Windows job (5051) that machine's tests took 1,914 s
against 1,312 and 1,297 s, and the owner called concentrating the most taxing tests on one
machine the worst case (load, timeouts and races, not only time). The hybrid keeps the heavy
tests spread and the memory saving. Its costs: the timing balance is per file for every other
file (CircleCI's per-file timings of jobs 6596 and 6648, split largest file first, put six
machines within 7% of each other, no ordinary file over 38% of a machine's time; CircleCI's own
splitter must confirm it), and a module-scoped fixture of a dealt file is set up on each machine
that runs one of its tests.

**Every collected test runs on exactly one machine**, checked three ways:

- At run time, on every machine: a test collected from a file the listing missed stops the run
  (no machine's share accounts for it, and every machine would run it); so does a heavy test in a
  file outside ``DEALT_TEST_FILES`` (it would go whole to one machine), and a file the splitter
  names that it was not given.
- After the job: each machine's record (below) is audited by the coverage-combine job
  (tests/circleci_split_records.py): every listed file and every dealt test kept exactly once.
- The unit invariant over simulated machines (tests/test_circleci_test_split.py).

Each machine runs its share alone, so none reaches the 100% coverage rule: the test session turns
the rule off with this variable, and a job after the split ones combines their coverage data and
applies it (``nox -s coverage-combine``).

The share is written to ``test-results/test-split-<report>.txt`` (tests/circleci_split_records.py
has the format: every file given to the splitter and every dealt test, the kept ones marked), for
the job's artifacts and the audit, ``<report>`` being the run's JUnit report's name without
``.xml`` (``split_record_path``): a machine runs pytest twice (the test session's wall_clock run
follows the main one), and one file for both let the second overwrite the first's record (job
5210's machine 0 kept only "2 of 5 tests"). A run with no JUnit report writes
``test-results/test-split.txt``. The kept files and tests, given to pytest with the machine's
printed seed, replay its order: pytest-randomly's keys depend on each item's own name, never on
what else was collected. Under pytest-xdist each worker lists the files and asks the splitter for
the same list, and only the first worker writes the record.

``junit_test_name`` and ``repeated_junit_names`` name tests as the xunit1 JUnit report does; the
split no longer uses them (CircleCI's per-test results still do), and
tests/test_suite_collection.py holds every test's name unique with them. Registered in the root
conftest.py's ``pytest_plugins``. Tests: tests/test_circleci_test_split.py.
"""

from __future__ import annotations

import collections
import fnmatch
import os
import re
import shutil
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Final

import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames.process import OutputCapture, run_command
from glitchygames.testing.replays import RECORDING_SUFFIX, is_under_replay_fixtures
from glitchygames.tracing import is_bookmarked_copy
from tests.circleci_split_records import MachineRecord, record_lines

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence

SPLIT_VARIABLE: Final = 'GLITCHYGAMES_TEST_SPLIT'
CIRCLECI_SPLIT: Final = 'circleci'
NODE_TOTAL_VARIABLE: Final = 'CIRCLE_NODE_TOTAL'
NODE_INDEX_VARIABLE: Final = 'CIRCLE_NODE_INDEX'
# pytest sets this while a test runs: a pytest that configures with it set was started by a
# test (pytester, a tool's pytest) and splits nothing (as glitchygames.testing.frame_fingerprints)
CURRENT_TEST_VARIABLE: Final = 'PYTEST_CURRENT_TEST'
SPLITTER_COMMAND: Final = ('tests', 'split', '--split-by=timings', '--timings-type=filename')
# The marker of a test dealt out round-robin
HEAVY_MARKER: Final = 'heavy_replay'
# The files every machine collects and deals out test by test: exactly those that use the heavy
# marker (tests/test_circleci_test_split.py holds the list to them), from the repository root
DEALT_TEST_FILES: Final = (
    'tests/replay/tools/test_an_unseen_game.py',
    'tests/test_every_recording_replays_inside_an_inner_game.py',
)
# A run's share record: SPLIT_RECORD_DIRECTORY / f'test-split-<JUnit report stem>.txt', or
# DEFAULT_SPLIT_RECORD for a run with no JUnit report (split_record_path)
SPLIT_RECORD_DIRECTORY: Final = Path('test-results')
DEFAULT_SPLIT_RECORD: Final = SPLIT_RECORD_DIRECTORY / 'test-split.txt'
# Each process's list for the splitter, and what the splitter said on its standard error (under
# pytest-xdist each worker writes its own)
SPLIT_INPUT: Final = Path('test-results') / f'test-split-input-{os.getpid()}.txt'
SPLIT_MESSAGES: Final = Path('test-results') / f'test-split-messages-{os.getpid()}.txt'
# The splitter reads timings and prints names: seconds, never minutes
SPLITTER_TIMEOUT_SECONDS: Final = 120.0


class FileSplit(BaseModel):
    """This machine's split of the listed files, made once a run, before any is imported."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Every listed test file, named as pytest names a test's file (``file_name``)
    listed: tuple[str, ...]
    # Those given to the splitter (every listed file but the dealt ones), sorted
    split: tuple[str, ...]
    # Those of them this machine runs
    kept: frozenset[str]


class MachineShare(BaseModel):
    """What this machine runs of what it collected."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    # Every collected test of the dealt files (node ids), sorted
    dealt: tuple[str, ...]
    # Those this machine runs
    kept_dealt: frozenset[str]
    # The collected tests another machine runs: the dealt ones dealt elsewhere, and those of a
    # file pytest was named on its command line (which pytest_ignore_collect cannot skip) that
    # the splitter gave another machine
    elsewhere: frozenset[str]


# This run's split, or None when the run is not split (unset, a run a test started, or the
# pytest-xdist controller, which collects nothing: each worker splits for itself)
_SPLIT_KEY: Final = pytest.StashKey[FileSplit | None]()
# Whether a test started this run (PYTEST_CURRENT_TEST set at configure): then it splits nothing
_NESTED_KEY: Final = pytest.StashKey[bool]()
# pytest-xdist's controller plugin (xdist/plugin.py registers it under this name)
XDIST_CONTROLLER_PLUGIN: Final = 'dsession'


def junit_test_name(*, node_id: str) -> str:
    """Return a test's name as its JUnit report names it (xunit1): ``classname.name``.

    pytest's junitxml derives both attributes from the node id (``mangle_test_address``,
    _pytest/junitxml.py, pytest 9.1): the file's path, its ``.py`` dropped and its ``/``s made
    dots, then each ``::`` part, the last one keeping its parameters whole. The classname is
    every part but the last; the name is the last.

    Args:
        node_id: The test's node id (``/``-separated on every platform).

    Returns:
        The classname and the name, joined by a dot.

    """
    path, open_bracket, parameters = node_id.partition('[')
    names = path.split('::')
    names[0] = re.sub(r'\.py$', '', names[0].replace('/', '.'))
    names[-1] += open_bracket + parameters
    return '.'.join(names)


def repeated_junit_names(
    *, node_ids: Sequence[str], name_of: Callable[..., str] = junit_test_name
) -> list[str]:
    """Return each JUnit name two or more of the tests share, sorted.

    Args:
        node_ids: The tests' node ids.
        name_of: Names a test from its node id (``junit_test_name``).

    Returns:
        The repeated names; empty when every test's is its own.

    """
    counts = collections.Counter(name_of(node_id=node_id) for node_id in node_ids)
    return sorted(name for name, count in counts.items() if count > 1)


def check_machine(*, index: int, total: int) -> None:
    """Refuse a machine that is not one of ``total``: ``total`` at least 1, ``index`` below it.

    An index at or past the total would be dealt no test and leave a share unrun on every
    machine, silently.

    Args:
        index: This machine's index, from 0.
        total: The number of machines.

    Raises:
        pytest.UsageError: If ``total`` is below 1 or ``index`` is not in ``range(total)``.

    """
    if total < 1 or not 0 <= index < total:
        message = (
            f'a CircleCI machine is one of {NODE_TOTAL_VARIABLE} (at least 1), numbered from 0 '
            f'by {NODE_INDEX_VARIABLE}: not machine {index} of {total}'
        )
        raise pytest.UsageError(message)


def _is_test_file(*, path: Path, python_files: Sequence[str]) -> bool:
    if any(fnmatch.fnmatch(path.name, pattern) for pattern in python_files):
        return True
    # A golden replay, as glitchygames.testing.replays' pytest_collect_file takes one
    return (
        path.name.endswith(RECORDING_SUFFIX)
        and is_under_replay_fixtures(directory=path.parent)
        and not is_bookmarked_copy(path=path)
    )


def _walk(*, directory: Path, norecursedirs: Sequence[str]) -> Iterator[Path]:
    for entry in sorted(directory.iterdir()):
        if entry.is_dir():
            # pytest's own skips: a norecursedirs name, or a virtual environment
            if any(fnmatch.fnmatch(entry.name, pattern) for pattern in norecursedirs):
                continue
            if (entry / 'pyvenv.cfg').is_file():
                continue
            yield from _walk(directory=entry, norecursedirs=norecursedirs)
        elif entry.is_file():
            yield entry


def file_name(*, path: Path, root: Path) -> str:
    """Return a test file's name as pytest names it: relative to the root, the platform's way.

    As a test's JUnit ``file`` attribute and ``Item.location`` name it (``os.path.relpath``), so
    the names the split lists, keeps and checks are the splitter's timing names. A forward-slash
    name never matched a Windows location, so every Windows worker stopped (CircleCI job 3919).

    Args:
        path: The file.
        root: pytest's rootdir.

    Returns:
        The file's name.

    """
    return os.path.relpath(path, root)


def is_dealt_file(*, name: str) -> bool:
    """Tell whether a listed file is one of ``DEALT_TEST_FILES``, on any platform.

    Args:
        name: The file's name (``file_name``).

    Returns:
        True if every machine collects it and deals out its tests.

    """
    return PurePath(name).as_posix() in DEALT_TEST_FILES


def candidate_test_files(
    *,
    start_paths: Sequence[Path],
    root: Path,
    python_files: Sequence[str],
    norecursedirs: Sequence[str],
) -> list[str]:
    """Return every test file pytest would collect from the paths, without importing any.

    Args:
        start_paths: What pytest was given (its arguments, or ``testpaths``), resolved.
        root: The rootdir the names are relative to.
        python_files: pytest's ``python_files`` patterns.
        norecursedirs: pytest's ``norecursedirs`` patterns (directory names, any depth).

    Returns:
        Each file once (``file_name``), in the order pytest finds them.

    """
    found: dict[str, None] = {}
    for start in start_paths:
        if start.is_file():
            files: Iterator[Path] = iter((start,))
        else:
            files = _walk(directory=start, norecursedirs=norecursedirs)
        for path in files:
            if path == start or _is_test_file(path=path, python_files=python_files):
                found[file_name(path=path, root=root)] = None
    return list(found)


def split_names(*, names: Sequence[str], run_splitter: Callable[[str], str]) -> frozenset[str]:
    """Return this machine's names: those the splitter keeps of every name, given sorted.

    Args:
        names: Every name to split, in any order (each once).
        run_splitter: Runs the splitter on the list (one name a line) and returns what it
            prints, one kept name a line.

    Returns:
        The names this machine runs; none, without asking the splitter, when there are none.

    Raises:
        pytest.UsageError: If a name is given twice, or the splitter names one it wasn't given.

    """
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        message = f'the test split was given these twice: {", ".join(repeated)}'
        raise pytest.UsageError(message)
    given = sorted(names)
    if not given:
        return frozenset()
    answer = run_splitter(''.join(f'{name}\n' for name in given))
    kept = frozenset(line.strip() for line in answer.splitlines() if line.strip())
    unknown = sorted(kept - set(given))
    if unknown:
        message = f'the test splitter named files it was not given: {", ".join(unknown)}'
        raise pytest.UsageError(message)
    return kept


def split_files(*, listed: Sequence[str], run_splitter: Callable[[str], str]) -> FileSplit:
    """Split the listed files: every one but the dealt files goes to the splitter, sorted.

    Args:
        listed: Every listed test file (``candidate_test_files``).
        run_splitter: As ``split_names``.

    Returns:
        The split: the listed files, those given to the splitter, and those this machine keeps.

    """
    split = sorted(name for name in listed if not is_dealt_file(name=name))
    kept = split_names(names=split, run_splitter=run_splitter)
    return FileSplit(listed=tuple(listed), split=tuple(split), kept=kept)


def skips_file(*, name: str, split: FileSplit) -> bool:
    """Tell whether this machine skips a file before importing it: another machine runs it.

    A dealt file is never skipped (every machine collects it), and neither is a file the
    listing missed (collected, it stops the run: ``check_collected_files``).

    Args:
        name: The file's name (``file_name``).
        split: This machine's split.

    Returns:
        True if the file was given to the splitter and this machine did not get it.

    """
    return name in split.split and name not in split.kept


def check_collected_files(*, collected_files: Iterable[str], split: FileSplit) -> None:
    """Refuse a collected test from a file the listing missed.

    Such a file was never given to the splitter, so no machine's share accounts for it, and
    every machine would collect and run it.

    Args:
        collected_files: The collected tests' files (``file_name``).
        split: This machine's split.

    Raises:
        pytest.UsageError: Naming each such file.

    """
    unlisted = sorted(set(collected_files) - set(split.listed))
    if unlisted:
        message = (
            'tests were collected from files the test split did not list (so no machine '
            f'accounts for them; tests/circleci_test_split.py): {", ".join(unlisted)}'
        )
        raise pytest.UsageError(message)


def check_heavy_tests_are_dealt(*, heavy_files: Mapping[str, str]) -> None:
    """Refuse a heavy test outside the dealt files: its file would go whole to one machine.

    Args:
        heavy_files: Each collected heavy test's node id, and its file (``file_name``).

    Raises:
        pytest.UsageError: Naming each such test and its file, and the dealt files.

    """
    outside = sorted(
        f'{node_id} ({name})'
        for node_id, name in heavy_files.items()
        if not is_dealt_file(name=name)
    )
    if outside:
        message = (
            f'tests marked {HEAVY_MARKER} in a file outside DEALT_TEST_FILES '
            f'({", ".join(DEALT_TEST_FILES)}; tests/circleci_test_split.py), which would put '
            f'all of its tests on one machine: {", ".join(outside)}'
        )
        raise pytest.UsageError(message)


def deal_tests(
    *, heavy_node_ids: Iterable[str], other_node_ids: Iterable[str], index: int, total: int
) -> frozenset[str]:
    """Return the dealt files' tests machine ``index`` of ``total`` runs: every ``total``-th.

    The heavy tests, sorted, then the others, sorted, are dealt as one round-robin, so the second
    round goes on from where the first stopped. Any count deals evenly: each machine gets
    ``count // total`` heavy tests or one more, and the same holds for all the dealt tests;
    with fewer tests than machines the first ones get one each; one machine gets them all.

    Args:
        heavy_node_ids: The dealt files' heavy tests, in any order.
        other_node_ids: Their other tests, in any order.
        index: This machine's index, from 0.
        total: The number of machines.

    Returns:
        This machine's dealt tests.

    """
    check_machine(index=index, total=total)
    heavy = sorted(set(heavy_node_ids))
    others = sorted(set(other_node_ids) - set(heavy))
    return frozenset([*heavy, *others][index::total])


def choose_share(
    *,
    split: FileSplit,
    test_files: Mapping[str, str],
    heavy_node_ids: Collection[str],
    index: int,
    total: int,
) -> MachineShare:
    """Check what a machine collected, deal out the dealt files' tests, and find the rest's.

    Args:
        split: This machine's split.
        test_files: Each collected test's node id, and its file (``file_name``).
        heavy_node_ids: Those of the tests marked heavy.
        index: This machine's index, from 0.
        total: The number of machines.

    Returns:
        The dealt files' tests, those this machine runs, and every collected test another
        machine runs.

    """
    check_collected_files(collected_files=test_files.values(), split=split)
    check_heavy_tests_are_dealt(
        heavy_files={node_id: test_files[node_id] for node_id in heavy_node_ids}
    )
    dealt = sorted(node_id for node_id, name in test_files.items() if is_dealt_file(name=name))
    kept = deal_tests(heavy_node_ids=heavy_node_ids, other_node_ids=dealt, index=index, total=total)
    named_elsewhere = {
        node_id for node_id, name in test_files.items() if skips_file(name=name, split=split)
    }
    return MachineShare(
        dealt=tuple(dealt),
        kept_dealt=kept,
        elsewhere=frozenset(named_elsewhere | set(dealt) - kept),
    )


def run_circleci_splitter(name_list: str) -> str:
    """Run ``circleci tests split`` on the file list, returning this machine's share.

    The list goes in a file the splitter is given by name (``SPLIT_INPUT``), and what it says on
    its standard error in another (``SPLIT_MESSAGES``), both kept with the job's test results.

    Returns:
        What the splitter prints: this machine's files, one a line.

    Raises:
        pytest.UsageError: If there is no ``circleci`` command or the splitter fails.

    """
    circleci = shutil.which('circleci')
    if circleci is None:
        message = f'{SPLIT_VARIABLE}={CIRCLECI_SPLIT} needs the circleci command (a CircleCI job)'
        raise pytest.UsageError(message)
    SPLIT_INPUT.parent.mkdir(parents=True, exist_ok=True)
    SPLIT_INPUT.write_text(name_list, encoding='utf-8')
    result = run_command(
        command=[circleci, *SPLITTER_COMMAND, str(SPLIT_INPUT)],
        environment=os.environ,
        timeout_seconds=SPLITTER_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
    )
    SPLIT_MESSAGES.write_text(result.stderr or '', encoding='utf-8')
    if result.returncode != 0:
        error = (result.stderr or '').strip()
        message = f'circleci tests split failed ({result.returncode}): {error}'
        raise pytest.UsageError(message)
    return result.stdout or ''


def _split_requested() -> bool:
    value = os.environ.get(SPLIT_VARIABLE)
    if value is None:
        return False
    if value != CIRCLECI_SPLIT:
        message = f'{SPLIT_VARIABLE} must be {CIRCLECI_SPLIT!r} or unset, not {value!r}'
        raise pytest.UsageError(message)
    for variable in (NODE_TOTAL_VARIABLE, NODE_INDEX_VARIABLE):
        if variable not in os.environ:
            message = f'{SPLIT_VARIABLE}={CIRCLECI_SPLIT} needs {variable} (a CircleCI job)'
            raise pytest.UsageError(message)
    return True


def _machine() -> tuple[int, int]:
    index = int(os.environ[NODE_INDEX_VARIABLE])
    total = int(os.environ[NODE_TOTAL_VARIABLE])
    check_machine(index=index, total=total)
    return index, total


def split_record_path(*, junit_report: str | None) -> Path:
    """Return where a run writes its share: named after its JUnit report, so each run has its own.

    Args:
        junit_report: The run's ``--junitxml`` path, or None when it writes no report.

    Returns:
        ``test-results/test-split-<report stem>.txt``, or ``test-results/test-split.txt``
        without a report.

    """
    if not junit_report:
        return DEFAULT_SPLIT_RECORD
    return SPLIT_RECORD_DIRECTORY / f'test-split-{Path(junit_report).stem}.txt'


def _start_paths(config: pytest.Config) -> list[Path]:
    # config.args: the arguments, or testpaths when none were given, from the invocation folder
    invocation = config.invocation_params.dir
    return [(invocation / argument.split('::')[0]).resolve() for argument in config.args]


def pytest_configure(config: pytest.Config) -> None:
    """Register the heavy marker, and note whether a test started this run."""
    config.stash[_NESTED_KEY] = bool(os.environ.get(CURRENT_TEST_VARIABLE))
    config.addinivalue_line(
        'markers',
        f'{HEAVY_MARKER}(reason): one of the most taxing tests (a replay in a child process and '
        'the like); a split CI job deals these out round-robin, so no machine gets them all. '
        'Its file must be in DEALT_TEST_FILES (tests/circleci_test_split.py)',
    )


@pytest.hookimpl(tryfirst=True)
def pytest_collection(session: pytest.Session) -> None:
    """List every test file, and ask the splitter which this machine collects.

    Before collection starts, so a refusal stops the run as a usage error rather than as one
    collector's error; never in a run a test started, nor in the pytest-xdist controller, which
    collects nothing (each worker splits for itself).
    """
    config = session.config
    split = None
    if (
        not config.stash.get(_NESTED_KEY, False)
        and not config.pluginmanager.has_plugin(XDIST_CONTROLLER_PLUGIN)
        and _split_requested()
    ):
        _machine()
        listed = candidate_test_files(
            start_paths=_start_paths(config),
            root=config.rootpath,
            python_files=config.getini('python_files'),
            norecursedirs=config.getini('norecursedirs'),
        )
        split = split_files(listed=listed, run_splitter=run_circleci_splitter)
    config.stash[_SPLIT_KEY] = split


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Skip a listed test file another machine runs, before pytest imports it.

    Returns:
        True to skip it; None leaves every other path to pytest.

    """
    split = config.stash.get(_SPLIT_KEY, None)
    # A path outside the rootdir is never listed under the name pytest would give it here
    if (
        split is None
        or not collection_path.is_file()
        or not collection_path.is_relative_to(config.rootpath)
    ):
        return None
    if skips_file(name=file_name(path=collection_path, root=config.rootpath), split=split):
        return True
    return None


def _write_record(*, record: Path, lines: Sequence[str]) -> None:
    if os.environ.get('PYTEST_XDIST_WORKER') not in {None, 'gw0'}:
        return
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text('\n'.join(lines) + '\n', encoding='utf-8')


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Check what was collected, deal out the dealt files' tests, and record the share.

    Run last, after any deselection (``-m``) and reordering. A run a test started (pytester, a
    tool's pytest) inherits a split machine's variables and splits nothing: its tests are the
    test's own, never a share of the job's.
    """
    split = config.stash.get(_SPLIT_KEY, None)
    if split is None:
        return
    index, total = _machine()
    heavy = frozenset(
        item.nodeid for item in items if item.get_closest_marker(HEAVY_MARKER) is not None
    )
    share = choose_share(
        split=split,
        test_files={item.nodeid: file_name(path=item.path, root=config.rootpath) for item in items},
        heavy_node_ids=heavy,
        index=index,
        total=total,
    )
    _write_record(
        record=split_record_path(junit_report=config.option.xmlpath),
        lines=record_lines(
            record=MachineRecord(
                index=index,
                total=total,
                files={name: name in split.kept for name in split.split},
                tests={node_id: node_id in share.kept_dealt for node_id in share.dealt},
            ),
            heavy_tests=heavy,
        ),
    )
    deselected = [item for item in items if item.nodeid in share.elsewhere]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if item.nodeid not in share.elsewhere]
