"""A restore of ``sys.modules`` keeps the modules a surviving package holds (tests/held_modules.py).

The end of ``mock.patch.dict(sys.modules)`` is planted here in this process, with a package made
in ``tmp_path`` (and the engine's lazily imported ``glitchygames.loading.loading_screen`` for the
case that failed #348's Windows job); pytester's restore is tested in tests/test_inner_runs.py.
"""

from __future__ import annotations

import importlib
import sys
import types
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from tests.harness import PROJECT_ROOT, end_of_item_problems
from tests.held_modules import (
    HELD_MODULES_MARK,
    UNPATCH_METHOD_NAME,
    keep_held_modules_in_patch_dict,
    modules_a_surviving_package_holds,
)
from tests.module_copies_guard import packages_holding_other_copies

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from pytest_mock import MockerFixture

LAZILY_IMPORTED_MODULE = 'glitchygames.loading.loading_screen'


def write_package(*, directory: Path, name: str) -> None:
    """Write a package ``name`` with a subpackage ``inner`` holding a module ``leaf``."""
    (directory / name / 'inner').mkdir(parents=True)
    (directory / name / '__init__.py').write_text('', encoding='utf-8')
    (directory / name / 'inner' / '__init__.py').write_text('', encoding='utf-8')
    (directory / name / 'inner' / 'leaf.py').write_text('VALUE = 1\n', encoding='utf-8')


def test_a_project_module_first_imported_in_a_patch_dict_block_is_not_left_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The test_compare_trace fixture's block: the package keeps the attribute, so does the dict."""
    package_name, _, module_name = LAZILY_IMPORTED_MODULE.rpartition('.')
    package = importlib.import_module(package_name)
    monkeypatch.delitem(sys.modules, LAZILY_IMPORTED_MODULE, raising=False)
    monkeypatch.delattr(package, module_name, raising=False)

    with mock.patch.dict(sys.modules):
        imported = importlib.import_module(LAZILY_IMPORTED_MODULE)

    assert sys.modules[LAZILY_IMPORTED_MODULE] is imported
    assert getattr(package, module_name) is imported


def test_a_module_under_a_package_the_block_brought_in_is_dropped_with_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing holds a package that did not exist before the block, so all of it goes."""
    write_package(directory=tmp_path, name='held_modules_new_package')
    monkeypatch.syspath_prepend(str(tmp_path))

    with mock.patch.dict(sys.modules):
        importlib.import_module('held_modules_new_package.inner.leaf')

    assert not [name for name in sys.modules if name.startswith('held_modules_new_package')]


def test_a_nested_package_under_a_surviving_one_is_kept_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The subpackage and its module, both new, are held down the chain from a surviving package."""
    write_package(directory=tmp_path, name='held_modules_old_package')
    monkeypatch.syspath_prepend(str(tmp_path))
    old_package = importlib.import_module('held_modules_old_package')
    try:
        with mock.patch.dict(sys.modules):
            leaf = importlib.import_module('held_modules_old_package.inner.leaf')

        assert sys.modules['held_modules_old_package.inner.leaf'] is leaf
        assert sys.modules['held_modules_old_package.inner'].leaf is leaf
        assert old_package.inner.leaf is leaf
    finally:
        for name in [name for name in sys.modules if name.startswith('held_modules_old_package')]:
            del sys.modules[name]


def test_a_stub_put_under_a_surviving_package_as_a_dotted_key_is_dropped() -> None:
    """Nothing binds the stub as the package's attribute, so it goes as it always did."""
    stub = types.ModuleType('glitchygames.events.held_modules_stub')

    with mock.patch.dict(sys.modules, {'glitchygames.events.held_modules_stub': stub}):
        assert sys.modules['glitchygames.events.held_modules_stub'] is stub

    assert 'glitchygames.events.held_modules_stub' not in sys.modules


def test_a_package_with_a_getattr_hook_is_not_asked_for_the_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rule reads the package's own attributes: a PEP 562 hook may import or warn."""
    package = types.ModuleType('held_modules_hooked')
    asked: list[str] = []

    def hook(name: str) -> object:
        asked.append(name)
        raise AttributeError(name)

    vars(package)['__getattr__'] = hook
    monkeypatch.setitem(sys.modules, 'held_modules_hooked', package)
    monkeypatch.setitem(
        sys.modules, 'held_modules_hooked.child', types.ModuleType('held_modules_hooked.child')
    )

    assert not modules_a_surviving_package_holds(taken={}, name='held_modules_hooked.child')
    assert asked == []


def test_a_module_popped_and_imported_again_in_a_block_is_the_reverse_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The restore puts the old object back while the package keeps the new: the check sees it."""
    write_package(directory=tmp_path, name='held_modules_reverse_package')
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.import_module('held_modules_reverse_package.inner.leaf')
    try:
        with mock.patch.dict(sys.modules):
            del sys.modules['held_modules_reverse_package.inner.leaf']
            importlib.import_module('held_modules_reverse_package.inner.leaf')

        assert packages_holding_other_copies(roots=(tmp_path,)) == [
            'held_modules_reverse_package.inner.leaf'
        ]
    finally:
        for name in [name for name in sys.modules if name.startswith('held_modules_reverse')]:
            del sys.modules[name]


def test_a_second_install_does_nothing_and_an_install_is_undone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run's install is marked, so an inner run loading the harness adds no wrapper."""
    patch_dict_class = type(mock.patch.dict({}))
    installed = vars(patch_dict_class)[UNPATCH_METHOD_NAME]
    assert getattr(installed, HELD_MODULES_MARK)

    keep_held_modules_in_patch_dict()()

    assert vars(patch_dict_class)[UNPATCH_METHOD_NAME] is installed
    # What stands under every wrapper, #351's recorder's too
    unmarked = installed
    while getattr(unmarked, HELD_MODULES_MARK, False):
        unmarked = unmarked.__wrapped__
    monkeypatch.setattr(patch_dict_class, UNPATCH_METHOD_NAME, unmarked)
    uninstall = keep_held_modules_in_patch_dict()
    assert vars(patch_dict_class)[UNPATCH_METHOD_NAME] is not unmarked
    uninstall()
    assert vars(patch_dict_class)[UNPATCH_METHOD_NAME] is unmarked
    uninstall()
    assert vars(patch_dict_class)[UNPATCH_METHOD_NAME] is unmarked


def test_a_module_the_block_added_with_no_package_is_dropped() -> None:
    """A top-level module is nobody's attribute: it goes as patch.dict always took it."""
    with mock.patch.dict(sys.modules):
        sys.modules['held_modules_top_level'] = types.ModuleType('held_modules_top_level')

    assert 'held_modules_top_level' not in sys.modules


def test_a_patch_of_another_dictionary_is_unchanged() -> None:
    """Only ``sys.modules`` is restored this way."""
    other = {'kept': 1}

    with mock.patch.dict(other):
        other['added'] = 2

    assert other == {'kept': 1}


def test_a_module_whose_package_is_gone_is_not_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """A dotted name with no package in ``sys.modules`` is no one's attribute."""
    orphan = types.ModuleType('held_modules_orphan.child')
    monkeypatch.setitem(sys.modules, 'held_modules_orphan.child', orphan)

    assert not modules_a_surviving_package_holds(taken={}, name='held_modules_orphan.child')


def test_a_module_the_snapshots_own_preserve_names_is_kept() -> None:
    """Pytester's own ``zope*`` and ``readline*`` still survive its restore."""
    assert modules_a_surviving_package_holds(
        taken={}, name='zope.anything', kept_otherwise=lambda name: name.startswith('zope')
    )


def test_a_test_that_leaves_a_second_copy_is_named(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The conservation invariant, after every test: the test that leaves a second copy is named."""
    file = PROJECT_ROOT / 'src' / 'held_modules_planted' / '__init__.py'
    package = types.ModuleType('held_modules_planted')
    package.__file__ = str(file)
    package.__path__ = []
    stale = types.ModuleType('held_modules_planted.state')
    stale.__file__ = str(file.with_name('state.py'))
    current = types.ModuleType('held_modules_planted.state')
    current.__file__ = stale.__file__
    vars(package)['state'] = stale
    monkeypatch.setitem(sys.modules, 'held_modules_planted', package)
    monkeypatch.setitem(sys.modules, 'held_modules_planted.state', current)
    item = mocker.Mock(spec=pytest.Function)
    item.stash = pytest.Stash()
    item.nodeid = 'tests/planted.py::test_it'

    problems = end_of_item_problems(item=item)

    assert any(
        'tests/planted.py::test_it' in problem and 'held_modules_planted.state' in problem
        for problem in problems
    )
    # The advice is for a test that restored or popped sys.modules, not for a dotted --cov
    assert all('--cov' not in problem for problem in problems)
    assert any('tests/held_modules.py' in problem for problem in problems)


LEAKS_THEN_PASSES = f"""
import sys


def test_leaks():
    del sys.modules['{LAZILY_IMPORTED_MODULE}']


def test_innocent():
    pass


def test_another_innocent():
    pass
"""


@pytest.fixture
def lazily_imported_module_put_back(pytester: pytest.Pytester) -> Iterator[types.ModuleType]:
    """Import the lazily imported module, and leave it held once, where pytester's restore keeps it.

    Run alone, the module is first imported here, after the harness made ``pytester`` and took
    its snapshot of ``sys.modules`` (the harness's autouse ``inner_runs_keep_their_order``). The
    inner run's repair takes the module out of its package; the inner run's own restore puts it
    back in ``sys.modules`` only; pytester's restore at its teardown then drops it, as no package
    holds it. An attribute put back after that (a ``monkeypatch.setattr`` undo: monkeypatch is
    pytester's own fixture, so it is torn down last) left the module held twice. This fixture
    needs ``pytester``, so its teardown runs before pytester's: it puts the module back in both
    places, and pytester's restore keeps it (tests/held_modules.py).

    Yields:
        The module, as ``sys.modules`` and its package hold it.

    """
    package_name, _, module_name = LAZILY_IMPORTED_MODULE.rpartition('.')
    module = importlib.import_module(LAZILY_IMPORTED_MODULE)
    yield module
    sys.modules[LAZILY_IMPORTED_MODULE] = module
    setattr(sys.modules[package_name], module_name, module)


@pytest.mark.usefixtures('lazily_imported_module_put_back')
def test_a_second_copy_fails_only_the_test_that_made_it(pytester: pytest.Pytester) -> None:
    """One leak fails one test: the next tests start clean, and the copy is named once.

    Read from the inner run's reports, not its terminal output, whose short summary repeats or
    cuts the message by the terminal's width.
    """
    pytester.makepyfile(test_inner=LEAKS_THEN_PASSES)

    recorder = pytester.inline_run('-p', 'tests.harness', '-p', 'no:cacheprovider')

    recorder.assertoutcome(passed=3, failed=1)
    reports_naming_the_copy = [
        report
        for report in recorder.getreports('pytest_runtest_logreport')
        if 'left a module held twice' in report.longreprtext
    ]
    assert [(report.nodeid, report.when) for report in reports_naming_the_copy] == [
        ('test_inner.py::test_leaks', 'teardown')
    ]
    assert reports_naming_the_copy[0].longreprtext.count(LAZILY_IMPORTED_MODULE) == 1
    assert 'test_inner.py::test_leaks left a module held twice' in (
        reports_naming_the_copy[0].longreprtext
    )
