"""A test that first imports a module while sys.platform is patched fails (the guard's tests).

The guard is tests/platform_patched_imports_guard.py, checked for every item by tests/harness.py.
2026-12-12: a test that faked ``emscripten`` first-imported filelock, which picks its lock classes
from ``sys.platform`` as it loads, and every later filelock user on its Windows CI worker got a
stub lock that raises (bugs/2026-12-12-filelock-first-imported-under-a-faked-platform.md).
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from tests import platform_patched_imports_guard
from tests.inner_pytest_run import run_inner_pytest
from tests.platform_patched_imports_guard import (
    PROCESS_RECORD,
    REAL_PLATFORM,
    STAND_IN_MODULES_MARKER,
    WAYS_OUT,
    PlatformPatchedImports,
    stand_ins_left_behind,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from pytest_mock import MockerFixture

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

FAKED_PLATFORM = 'faked-platform'
# A platform the process is not on: a record made with it as the real one sees the process's own
# sys.platform as faked, so a test of the record never patches sys.platform
NOT_THIS_PLATFORM = f'not-{sys.platform}'

INNER_TESTS = f'''
import importlib
import json
import sys
from pathlib import Path

import pytest

FAKED_PLATFORM = {FAKED_PLATFORM!r}
# The stand-in packages, written by the outer test, importable once a test puts this on sys.path
STAND_INS = str(Path(__file__).parent / 'stand_ins')


def test_first_import_under_a_faked_platform(monkeypatch):
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module('inner_fresh_module')


def test_after_the_failing_one():
    """The next test is not blamed for what the one before it imported."""


def test_a_faked_platform_with_only_loaded_modules(monkeypatch):
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module('json')


def test_an_import_before_the_patch(monkeypatch):
    importlib.import_module('inner_imported_first')
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module('inner_imported_first')


def test_an_unimportable_module_is_no_import(mocker):
    mocker.patch.dict(sys.modules, {{'inner_never_written': None}})
    mocker.patch.object(sys, 'platform', FAKED_PLATFORM)
    with pytest.raises(ImportError):
        importlib.import_module('inner_never_written')


@pytest.fixture
def imports_in_its_setup(monkeypatch):
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module('inner_setup_module')


def test_an_import_in_a_fixture(imports_in_its_setup):
    """The fixture's import is this test's."""


@pytest.fixture
def stand_in_package(monkeypatch):
    monkeypatch.syspath_prepend(STAND_INS)
    yield 'inner_stand_in'
    for name in ('inner_stand_in.submodule', 'inner_stand_in'):
        sys.modules.pop(name, None)


@pytest.mark.stand_in_modules('inner_stand_in')
def test_a_named_stand_in(stand_in_package, monkeypatch):
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module(f'{{stand_in_package}}.submodule')


@pytest.mark.stand_in_modules('inner_left_stand_in')
def test_a_stand_in_left_behind(monkeypatch):
    monkeypatch.syspath_prepend(STAND_INS)
    monkeypatch.setattr(sys, 'platform', FAKED_PLATFORM)
    importlib.import_module('inner_left_stand_in')


@pytest.mark.stand_in_modules('inner_never_imported')
def test_a_stale_mark():
    """Names a stand-in it never imports."""
'''


class StandInTest:
    """What the check reads of a test (its id and marks), without a pytest item."""

    def __init__(self, *, nodeid: str, stand_ins: tuple[str, ...] = ()) -> None:
        """Make a test with an id, marked with ``stand_ins`` when given."""
        self.nodeid = nodeid
        self.marks = (
            [getattr(pytest.mark, STAND_IN_MODULES_MARKER)(*stand_ins).mark] if stand_ins else []
        )

    def iter_markers(self, name: str | None = None) -> Iterator[pytest.Mark]:
        """Yield the marks of ``name``.

        Yields:
            Each mark.
        """
        yield from (mark for mark in self.marks if name is None or mark.name == name)


def test_the_guard_judges_each_inner_test(pytester: pytest.Pytester) -> None:
    """Each inner test fails or passes as the guard's property says, with the report it names."""
    pytester.makepyfile(
        test_inner=INNER_TESTS,
        inner_fresh_module='',
        inner_imported_first='',
        inner_setup_module='',
    )
    pytester.mkdir('stand_ins')
    for package in ('inner_stand_in', 'inner_left_stand_in'):
        pytester.mkpydir(f'stand_ins/{package}')
    pytester.makepyfile(**{'stand_ins/inner_stand_in/submodule': ''})

    result = run_inner_pytest(pytester=pytester, arguments=['-rE', '-q', 'test_inner.py'])
    output = result.stdout.str()

    result.assert_outcomes(passed=9, errors=4)
    errored = {
        line.removeprefix('ERROR test_inner.py::').partition(' ')[0]
        for line in output.splitlines()
        if line.startswith('ERROR test_inner.py::')
    }
    assert errored == {
        'test_first_import_under_a_faked_platform',
        'test_an_import_in_a_fixture',
        'test_a_stand_in_left_behind',
        'test_a_stale_mark',
    }
    assert (
        'test_inner.py::test_first_import_under_a_faked_platform first imported 1 module(s) while '
        f"sys.platform was patched to '{FAKED_PLATFORM}' (really '{REAL_PLATFORM}'): "
        'inner_fresh_module.'
    ) in output
    assert 'test_an_import_in_a_fixture first imported 1 module(s)' in output
    assert 'inner_setup_module' in output
    assert 'test_a_stand_in_left_behind left its stand-in module(s) inner_left_stand_in' in output
    assert 'test_a_stale_mark names stand-in module(s) inner_never_imported' in output
    assert 'test_a_named_stand_in ' not in output.split('short test summary info')[-1]


def test_a_record_notes_only_imports_while_the_platform_differs() -> None:
    """Other audit events, and imports on the real platform, are not recorded."""
    on_this_platform = PlatformPatchedImports(real_platform=sys.platform)
    elsewhere = PlatformPatchedImports(real_platform=NOT_THIS_PLATFORM)

    for record in (on_this_platform, elsewhere):
        record.record('open', ('a_file', 'r', 0))
        record.record('import', ('some_module', None, [], [], []))

    assert on_this_platform.imports == []
    assert elsewhere.imports == [('some_module', sys.platform)]


def test_a_tests_problems_are_read_from_its_watch() -> None:
    """Records before the test's watch are not its; its own are grouped by package."""
    record = PlatformPatchedImports(real_platform=NOT_THIS_PLATFORM)
    record.record('import', ('before_the_watch',))
    since = record.watch()
    for module in ('filelock', 'filelock._api', 'filelock._native', 'numpy.fft'):
        record.record('import', (module,))

    problems = record.problems(test=StandInTest(nodeid='test_x.py::test_x'), since=since)

    assert problems == [
        (
            f'test_x.py::test_x first imported 4 module(s) while sys.platform was patched to '
            f'{sys.platform!r} (really {NOT_THIS_PLATFORM!r}): filelock (and 2 more of '
            f'filelock), numpy.fft. {WAYS_OUT}'
        )
    ]


def stand_in_record() -> PlatformPatchedImports:
    """Return a record holding a stand-in package's first imports under a faked platform.

    Returns:
        The record, its watch at 0.
    """
    record = PlatformPatchedImports(real_platform=NOT_THIS_PLATFORM)
    record.record('import', ('stand_in_package.game',))
    record.record('import', ('stand_in_package',))
    return record


def test_named_stand_ins_are_allowed_but_must_be_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A named stand-in and its submodules pass while it is gone; a left one is reported."""
    test = StandInTest(nodeid='test_y.py::test_y', stand_ins=('stand_in_package',))
    monkeypatch.delitem(sys.modules, 'stand_in_package', raising=False)

    assert stand_in_record().problems(test=test, since=0) == []

    monkeypatch.setitem(sys.modules, 'stand_in_package', sys.modules[__name__])

    assert stand_in_record().problems(test=test, since=0) == [
        (
            'test_y.py::test_y left its stand-in module(s) stand_in_package in sys.modules: a '
            f'module named by @pytest.mark.{STAND_IN_MODULES_MARKER} may be built under a faked '
            'platform only because the test removes it before it ends'
        )
    ]


def test_the_process_record_is_on_the_real_platform() -> None:
    """The harness's record compares with the platform the process started on."""
    assert PROCESS_RECORD.real_platform == REAL_PLATFORM == sys.platform


def test_a_stand_ins_submodule_left_behind_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """The package gone but a submodule left: the submodule is built for the faked platform."""
    record = PlatformPatchedImports(real_platform=NOT_THIS_PLATFORM)
    since = record.watch()
    for module in ('stand_in_package', 'stand_in_package._native', 'stand_in_package._native.os'):
        record.record('import', (module,))
    test = StandInTest(nodeid='test_z.py::test_z', stand_ins=('stand_in_package',))
    monkeypatch.delitem(sys.modules, 'stand_in_package', raising=False)
    monkeypatch.delitem(sys.modules, 'stand_in_package._native', raising=False)
    monkeypatch.setitem(sys.modules, 'stand_in_package._native.os', sys.modules[__name__])

    problems = record.problems(test=test, since=since)

    assert problems == [
        (
            'test_z.py::test_z left its stand-in module(s) stand_in_package._native.os in '
            f'sys.modules: a module named by @pytest.mark.{STAND_IN_MODULES_MARKER} may be built '
            'under a faked platform only because the test removes it before it ends'
        )
    ]


def test_a_record_is_judged_once() -> None:
    """A test whose span holds records another test was judged on is not judged on them again."""
    record = PlatformPatchedImports(real_platform=NOT_THIS_PLATFORM)
    outer_since = record.watch()
    inner_since = record.watch()
    record.record('import', ('inner_module',))
    inner_problems = record.problems(test=StandInTest(nodeid='inner'), since=inner_since)
    record.record('import', ('outer_module',))

    outer_problems = record.problems(test=StandInTest(nodeid='outer'), since=outer_since)

    assert len(inner_problems) == 1
    assert 'inner_module' in inner_problems[0]
    assert len(outer_problems) == 1
    assert 'outer_module' in outer_problems[0]
    assert 'inner_module' not in outer_problems[0]


def test_a_missing_sys_platform_never_makes_the_hook_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    """With sys.platform deleted, every audited operation still works; an import is recorded."""
    record = PlatformPatchedImports(real_platform=sys.platform)
    monkeypatch.delattr(sys, 'platform')
    record.record('open', ('a_file', 'r', 0))
    record.record('import', ('some_module',))
    monkeypatch.undo()

    assert record.imports == [('some_module', 'None')]


INNER_IN_PROCESS_TEST = f"""
import importlib
import sys


def test_first_import_under_a_faked_platform(monkeypatch):
    monkeypatch.setattr(sys, 'platform', {FAKED_PLATFORM!r})
    importlib.import_module('inner_in_process_module')
"""


def test_an_in_process_inner_run_fails_only_its_own_test(pytester: pytest.Pytester) -> None:
    """The inner test that imported is failed by the inner run's harness, and this test is not.

    This test is itself judged by the harness: were the inner record judged twice, it would fail
    at its teardown with the inner test's report.
    """
    pytester.makepyfile(test_inner=INNER_IN_PROCESS_TEST, inner_in_process_module='')

    result = pytester.runpytest_inprocess(
        '-p', 'tests.harness', '-p', 'no:randomly', '-p', 'no:cacheprovider'
    )

    result.assert_outcomes(passed=1, errors=1)
    assert 'first imported 1 module(s)' in result.stdout.str()
    assert 'inner_in_process_module' in result.stdout.str()


MID_SCAN_MODULE = 'platform_guard_imported_mid_scan'


def test_an_import_during_the_left_behind_scan_cannot_break_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The scan reads a snapshot: a module added while it runs raises nothing.

    Each comparison of a module with the stand-ins adds an entry to ``sys.modules`` first, as a
    thread importing during teardown would; a scan of the live dictionary raises "dictionary
    changed size during iteration".
    """
    compare = platform_patched_imports_guard._is_named

    def import_then_compare(*, module: str, names: Iterable[str]) -> bool:
        sys.modules.setdefault(MID_SCAN_MODULE, sys.modules[__name__])
        return compare(module=module, names=names)

    monkeypatch.setattr(platform_patched_imports_guard, '_is_named', import_then_compare)
    monkeypatch.delitem(sys.modules, MID_SCAN_MODULE, raising=False)

    left = stand_ins_left_behind(stand_ins=('platform_guard_stand_in',))
    imported_mid_scan = MID_SCAN_MODULE in sys.modules
    monkeypatch.delitem(sys.modules, MID_SCAN_MODULE, raising=False)

    assert left == []
    assert imported_mid_scan


def test_a_test_naming_no_stand_in_never_scans_the_modules(mocker: MockerFixture) -> None:
    """Nearly every test names none, and pays nothing: no module is compared."""
    compared = mocker.spy(platform_patched_imports_guard, '_is_named')

    assert stand_ins_left_behind(stand_ins=()) == []
    assert compared.call_count == 0


ASYNCIO_UNDER_A_FAKED_PLATFORM = """
import asyncio
import sys

REAL_PLATFORM = sys.platform


def test_an_event_loop_made_under_a_faked_platform_is_the_real_platforms(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'linux' if REAL_PLATFORM == 'win32' else 'win32')
    loop = asyncio.new_event_loop()
    try:
        assert ('Proactor' in type(loop).__name__) == (REAL_PLATFORM == 'win32')
    finally:
        loop.close()
"""


def test_asyncio_is_set_up_for_the_real_platform_before_any_test(pytester: pytest.Pytester) -> None:
    """A worker's first asyncio use may be under a faked platform: the harness set it up first.

    asyncio picks its default event loop policy on first use, importing ``unix_events`` or
    ``windows_events`` by ``sys.platform`` then, and keeps it for the process. 2026-12-13, #372's
    Windows job (CircleCI 7455, seed 3082737582): the first asyncio use on a worker was a font test
    faking ``emscripten``, so asyncio imported ``unix_events`` on Windows and the guard failed it
    (bugs/2026-12-13-asyncio-set-up-under-a-faked-platform.md). The inner test is a worker's first:
    it fakes the other platform family before its first event loop.
    """
    pytester.makepyfile(test_inner=ASYNCIO_UNDER_A_FAKED_PLATFORM)

    result = run_inner_pytest(pytester=pytester, arguments=['-rE', '-q', 'test_inner.py'])

    result.assert_outcomes(passed=1)
