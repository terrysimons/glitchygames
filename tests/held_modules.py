"""Keep the modules a package holds when a test's restore of ``sys.modules`` drops them.

Two things restore ``sys.modules`` from a snapshot, by clearing the dictionary and putting back
what it held at the snapshot: ``mock.patch.dict(sys.modules)`` at the patch's end (a test's
``mocker.patch.dict(sys.modules)``), and pytester's ``SysModulesSnapshot.restore`` at the end of
every in-process inner run (``runpytest_inprocess``) and of every test that uses ``pytester``
(which keeps only ``zope*`` and ``readline*``). A project module imported meanwhile for the first
time, one only a lazy import brings in (``glitchygames.fonts.loading_screen``, imported inside a
method when a game prepares its fonts), is dropped, while its package keeps it as an attribute:
the module is held but is not the one ``sys.modules`` gives the next import, so the next inner
run's start finds the project loaded twice and stops (tests/module_copies_guard.py;
bugs/2026-12-12-a-restore-of-sys-modules-dropped-a-module-its-package-kept.md).

``modules_a_surviving_package_holds`` is the property that prevents it: a module new since the
snapshot is kept when a package that survives the restore holds it as an attribute, so
``sys.modules`` and the packages never disagree. It is worded as that property, not as a list of
the project's packages, so it needs no upkeep when a package is added, and it covers a library's
lazily imported module too. A module whose package does not survive (an inner run's own test
modules, a package it brought in whole) is dropped as before: the isolation those restores exist
for.

The harness installs both (``keep_held_modules_in_patch_dict`` for every test,
``keep_held_modules_in_pytester`` for a test that uses ``pytester``; tests/harness.py), and checks
after each test that no project module is held in a copy ``sys.modules`` does not have
(``end_of_item_problems``). tests/module_removals.py wraps the same methods to record removals;
each wrapper calls what it replaced, and this one carries the recorder's mark over
(``functools.wraps``), so the two stack in either order.
Tests: tests/test_held_modules.py, tests/test_inner_runs.py.
"""

from __future__ import annotations

import functools
import sys
from typing import TYPE_CHECKING, Any
from unittest import mock

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import ModuleType

    import pytest


def modules_a_surviving_package_holds(
    *,
    taken: Mapping[str, ModuleType],
    name: str,
    kept_otherwise: Callable[[str], bool] | None = None,
) -> bool:
    """Tell whether a restore of ``sys.modules`` to ``taken`` keeps a module.

    Args:
        taken: The modules ``sys.modules`` held when the snapshot was taken (what the restore
            puts back).
        name: The module's name, in ``sys.modules`` now.
        kept_otherwise: The snapshot's own ``preserve`` (pytester's), or None.

    Returns:
        True when the snapshot's own ``preserve`` keeps it, or when it is new since the snapshot
        and its package, one the restore puts back or this keeps, holds it as an attribute.

    """
    if kept_otherwise is not None and kept_otherwise(name):
        return True
    module = sys.modules.get(name)
    package_name, _, attribute = name.rpartition('.')
    if module is None or name in taken or not package_name:
        return False
    package = taken.get(package_name)
    if package is None and modules_a_surviving_package_holds(
        taken=taken, name=package_name, kept_otherwise=kept_otherwise
    ):
        package = sys.modules.get(package_name)
    return package is not None and getattr(package, attribute, None) is module


def keep_held_modules_in_patch_dict(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the end of ``patch.dict(sys.modules)`` keep the modules a surviving package holds.

    Args:
        monkeypatch: Undoes the change at the test's end; a patch ending meanwhile is kept.

    """
    patch_dict_class = type(mock.patch.dict({}))
    original_unpatch = vars(patch_dict_class)['_unpatch_dict']

    @functools.wraps(original_unpatch)
    def unpatch_keeping_held_modules(patch: Any) -> None:
        if patch.in_dict is sys.modules:
            taken = patch._original
            held = {
                name: module
                for name, module in list(sys.modules.items())
                if modules_a_surviving_package_holds(taken=taken, name=name)
            }
            taken.update(held)
        original_unpatch(patch)

    monkeypatch.setattr(patch_dict_class, '_unpatch_dict', unpatch_keeping_held_modules)


def keep_held_modules_in_pytester(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every snapshot of ``sys.modules`` pytester takes keep the modules a package holds.

    Imported here, not at the top: pytester imported before ``-p pytester`` could ask for it
    would make pytest warn that it is too late to rewrite its asserts (tests/module_removals.py).

    Args:
        monkeypatch: Undoes the change at the test's end; the snapshots taken meanwhile keep
            their ``preserve``.

    """
    from _pytest.pytester import SysModulesSnapshot

    original_init = SysModulesSnapshot.__init__

    def init_keeping_held_modules(
        self: SysModulesSnapshot, preserve: Callable[[str], bool] | None = None
    ) -> None:
        taken = dict(sys.modules)

        def keep(name: str) -> bool:
            return modules_a_surviving_package_holds(
                taken=taken, name=name, kept_otherwise=preserve
            )

        original_init(self, preserve=keep)

    monkeypatch.setattr(SysModulesSnapshot, '__init__', init_keeping_held_modules)
