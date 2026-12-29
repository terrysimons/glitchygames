"""Keep the modules a package holds when a test's restore of ``sys.modules`` drops them.

Two things restore ``sys.modules`` from a snapshot, by clearing the dictionary and putting back
what it held at the snapshot: ``mock.patch.dict(sys.modules)`` at the patch's end (a test's
``mocker.patch.dict(sys.modules)``), and pytester's ``SysModulesSnapshot.restore`` at the end of
every in-process inner run (``runpytest_inprocess``) and of every test that uses ``pytester``
(which keeps only ``zope*`` and ``readline*``). A project module imported meanwhile for the first
time, one only a lazy import brings in (``glitchygames.loading.loading_screen``, imported inside a
method when a game prepares its fonts), is dropped, while its package keeps it as an attribute:
the module is held but is not the one ``sys.modules`` gives the next import, so the next inner
run's start finds the project loaded twice and stops (tests/module_copies_guard.py;
bugs/2026-12-12-a-restore-of-sys-modules-dropped-a-module-its-package-kept.md).

``modules_a_surviving_package_holds`` is the property that prevents it: a module new since the
snapshot is kept when a package that survives the restore holds it as an attribute, so
``sys.modules`` and the packages never disagree. It is worded as that property, not as a list of
the project's packages, so it needs no upkeep when a package is added, and it covers a library's
lazily imported module too. A module whose package does not survive (an inner run's own test
modules, a package it brought in whole), and a stub put under a surviving package as a dotted
``values`` key (nothing binds it as the package's attribute), are dropped as before.

The trade-off: a module first imported inside a block used to be dropped, so the next import made
a fresh copy; now the next import gets the copy the block made, with whatever the block had
patched. That copy was already what ``from package import module`` returned, so the two routes
now agree. A name popped and imported again inside a block (the snapshot's own name) is the
reverse case this does not cover: the restore puts the old object back while the package keeps
the new one; ``packages_holding_other_copies`` (tests/module_copies_guard.py) finds it.

The harness installs both (``keep_held_modules_in_patch_dict`` once, in ``pytest_configure``;
``keep_held_modules_in_pytester`` for each test that uses ``pytester``; tests/harness.py), and
checks after every test that no project package holds a module in a copy ``sys.modules`` does not
have (``put_back_second_copies`` in ``end_of_item_problems``, which also puts the package's
attribute back), so the test that leaks is the one named, once. tests/module_removals.py wraps the
same methods to record removals; each wrapper calls what it replaced, and this one carries the
recorder's mark over (``functools.wraps``), so the two stack in either order.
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
    # Not getattr: a package's __getattr__ (PEP 562) may import or warn on an unknown name
    return package is not None and vars(package).get(attribute) is module


HELD_MODULES_MARK = '_glitchygames_keeps_held_modules'
# The method of ``mock.patch.dict``'s class that ends a patch
UNPATCH_METHOD_NAME = '_unpatch_dict'


def keep_held_modules_in_patch_dict() -> Callable[[], None]:
    """Make the end of ``patch.dict(sys.modules)`` keep the modules a surviving package holds.

    Installed once for the run (the harness's ``pytest_configure``), so it covers a patch of any
    lifetime: a scoped fixture's, one started and stopped by hand, one ending after a test's
    ``monkeypatch.undo()``. A second install (an inner run loading the harness again) finds the
    mark and does nothing.

    Returns:
        A function that puts the method back (a no-op for the install that did nothing).

    """
    patch_dict_class = type(mock.patch.dict({}))
    original_unpatch = vars(patch_dict_class)[UNPATCH_METHOD_NAME]
    if getattr(original_unpatch, HELD_MODULES_MARK, False):
        return lambda: None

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

    setattr(unpatch_keeping_held_modules, HELD_MODULES_MARK, True)
    setattr(patch_dict_class, UNPATCH_METHOD_NAME, unpatch_keeping_held_modules)

    def uninstall() -> None:
        if vars(patch_dict_class).get(UNPATCH_METHOD_NAME) is unpatch_keeping_held_modules:
            setattr(patch_dict_class, UNPATCH_METHOD_NAME, original_unpatch)

    return uninstall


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
