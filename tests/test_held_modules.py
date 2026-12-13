"""A restore of ``sys.modules`` keeps the modules a surviving package holds (tests/held_modules.py).

The end of ``mock.patch.dict(sys.modules)`` is planted here in this process, with a package made
in ``tmp_path`` (and the engine's lazily imported ``glitchygames.fonts.loading_screen`` for the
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
from tests.held_modules import modules_a_surviving_package_holds

if TYPE_CHECKING:
    from pathlib import Path

    from pytest_mock import MockerFixture

LAZILY_IMPORTED_MODULE = 'glitchygames.fonts.loading_screen'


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
    monkeypatch.setitem(sys.modules, 'held_modules_old_package', old_package)

    with mock.patch.dict(sys.modules):
        leaf = importlib.import_module('held_modules_old_package.inner.leaf')

    assert sys.modules['held_modules_old_package.inner.leaf'] is leaf
    assert sys.modules['held_modules_old_package.inner'].leaf is leaf
    for name in ('held_modules_old_package.inner.leaf', 'held_modules_old_package.inner'):
        sys.modules.pop(name, None)
    sys.modules.pop('held_modules_old_package', None)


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


def test_a_pytester_test_that_leaves_a_second_copy_fails_by_name(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The conservation invariant: after a pytester test, no project module is held twice."""
    file = PROJECT_ROOT / 'src' / 'held_modules_planted' / '__init__.py'
    package = types.ModuleType('held_modules_planted')
    package.__file__ = str(file)
    stale = types.ModuleType('held_modules_planted.state')
    stale.__file__ = str(file.with_name('state.py'))
    current = types.ModuleType('held_modules_planted.state')
    current.__file__ = stale.__file__
    vars(package)['state'] = stale
    monkeypatch.setitem(sys.modules, 'held_modules_planted', package)
    monkeypatch.setitem(sys.modules, 'held_modules_planted.state', current)
    item = mocker.Mock(spec=pytest.Function)
    item.fixturenames = ['pytester']
    item.stash = pytest.Stash()
    item.nodeid = 'tests/planted.py::test_it'

    problems = end_of_item_problems(item=item)

    assert len(problems) == 1
    assert 'held_modules_planted.state loaded twice' in problems[0]
    item.fixturenames = []
    assert end_of_item_problems(item=item) == []
