"""Fail a test that first imports a module while ``sys.platform`` is patched.

A module that picks its definitions from ``sys.platform`` as it is first imported is built for the
faked platform if a test has patched ``sys.platform`` at that moment, and stays that way for the
rest of the process: every later test on the worker gets it. filelock does this (its lock classes,
filelock 4.3.0's ``filelock/__init__.py`` and ``filelock/_native/``): a test that faked
``emscripten`` and then wrote ``mocker.patch('filelock.FileLock')`` (the string form imports the
package) left every later filelock user on a Windows CI worker with a stub lock that raises
(bugs/2026-12-12-filelock-first-imported-under-a-faked-platform.md). The property this guard
holds: **no module is first imported while ``sys.platform`` differs from its real value.**

How it detects a first import under a patched platform: an ``import`` audit hook
(``sys.addaudithook``), installed once when this module is imported. CPython raises the ``import``
event only when a module is about to be loaded (not for a name already in ``sys.modules``), from
any route (``import``, ``importlib.import_module``, a string ``mock.patch`` target) and any
thread. An import made by another thread (a thread an earlier test left running, a desktop lookup
thread) counts against the test that has faked the platform at that moment, so such a failure
can look like a flake; the module it names leads to the thread. The hook compares ``sys.platform``
with ``REAL_PLATFORM`` (read as this module is
imported, before any test runs) and records the module and the faked value when they differ. It
cannot be removed, by a test or anything else, which is why it is a hook and not a
``sys.meta_path`` finder (a finder ahead of it, pytest's assertion rewriter, answers first for
test modules, and a test can replace the list).

What it costs: the hook runs for every audit event in the process (each ``open``, ``exec``,
``time.sleep``, ``object.__getattr__`` ...), returning after one string comparison for every event
but ``import``: about 175 ns an event more than no hook (M-series Mac, 2026-12-12). A test raises
a median of 240 events and a mean of 799, so about 0.1 ms; the busiest, a scripted replay session
that sleeps in a loop, raised 390,000 (about 70 ms of a multi-second test); about 6 CPU-seconds
over the whole suite. The check at a test's end costs about 0.5 microseconds for a test naming no
stand-in (nearly all), and about 180 for one that names some (a scan of ``sys.modules``, 1,051
modules loaded). The method is in the bug record.

Which tests it judges: everything from the start of a test's setup to the end of its teardown,
fixtures included (tests/harness.py starts the watch in ``pytest_runtest_setup`` and checks it in
``end_of_item_problems``). An import made between tests, while collecting, is not judged. Each
record is judged once: an in-process inner run with the harness (``runpytest_inprocess``) judges
its own tests' records, and the outer test that ran it is then not failed for them again.

A test stand-in module, one the test builds and removes itself (a package written to
``tmp_path``), may be first imported under a patched platform: nothing outlives the test to be
built wrongly. Such a test names each one with ``@pytest.mark.stand_in_modules('name', ...)``
(``STAND_IN_MODULES_MARKER``): a named module and its submodules are allowed, and the guard then
fails the test if a named module, or any submodule of one, is still in ``sys.modules`` after its
teardown (the stand-in outlived the test), or if a named module was never first imported under a
patched platform (the mark is stale).

What it reports: the test, each faked platform with the modules first imported under it (a
package's submodules counted after its name), the real platform, and the ways out.

Lazy set-up that reads ``sys.platform``: asyncio picks its default event loop policy on first
use, importing ``unix_events`` or ``windows_events`` by the platform then, and keeps that policy for
the process. A worker whose first asyncio use is a test faking ``emscripten`` would get a Unix
policy on Windows (#372's Windows job, 2026-12-13). ``set_up_platform_lazy_state`` makes that first
use at session start, on the real platform, in every process (the controller and each xdist
worker): bugs/2026-12-13-asyncio-set-up-under-a-faked-platform.md.

Tests: tests/test_platform_patched_imports_guard.py.
"""

from __future__ import annotations

import asyncio
import sys
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    import pytest

# The platform this process really runs on, read before any test could patch it
REAL_PLATFORM = sys.platform

# The mark naming a test's own stand-in modules (registered by tests/harness.py)
STAND_IN_MODULES_MARKER = 'stand_in_modules'
STAND_IN_MODULES_MARKER_HELP = (
    f'{STAND_IN_MODULES_MARKER}(*names): modules this test builds and removes itself (a stand-in '
    'package in tmp_path); they and their submodules may be first imported while sys.platform is '
    'patched, and each must be gone from sys.modules after teardown '
    '(tests/platform_patched_imports_guard.py)'
)

WAYS_OUT = (
    'A module that reads sys.platform as it is imported is then built for the faked platform for '
    'the rest of the process. Import it before patching the platform; make it unimportable when '
    "the test means it must not be needed (mocker.patch.dict(sys.modules, {'name': None})); or, "
    'for a module the test builds and removes itself, name it with '
    f'@pytest.mark.{STAND_IN_MODULES_MARKER}(...) (tests/platform_patched_imports_guard.py)'
)


def set_up_platform_lazy_state() -> None:
    """Make the first use of what the standard library sets up lazily by ``sys.platform``.

    asyncio's default event loop policy is chosen on first use: making and closing one event loop
    here, on the real platform, chooses it before any test can patch the platform.
    """
    asyncio.new_event_loop().close()


class JudgedTest(Protocol):
    """What the check reads of a test: its id and its marks (a ``pytest.Item`` is one)."""

    @property
    def nodeid(self) -> str:
        """The test's id, as reports name it."""
        ...

    def iter_markers(self, name: str | None = None) -> Iterator[pytest.Mark]:
        """Yield the test's marks, the nearest first, of ``name`` alone when given."""
        ...


class PlatformPatchedImports:
    """A record of first imports made while ``sys.platform`` differed from ``real_platform``.

    The process has one, ``PROCESS_RECORD``, whose ``record`` is the audit hook; the guard's
    tests make their own, so they never write the record that judges them.
    """

    def __init__(self, *, real_platform: str) -> None:
        """Start an empty record.

        Args:
            real_platform: The platform the process really runs on.

        """
        self.real_platform = real_platform
        # In order, as (the module, the faked platform): plain tuples, as the hook builds nothing
        # that could itself import. Only appended to (a test's watch is where the list ended at
        # its setup), so an in-process inner run's tests, watching inside an outer test, never
        # hide the outer test's records. At most one entry per module ever loaded; in a clean
        # run none
        self.imports: list[tuple[str, str]] = []
        # The indices into imports some test has been judged on: a test's span includes an
        # in-process inner run's, whose tests judged those records first
        self.judged: set[int] = set()

    def record(self, event: str, arguments: tuple[object, ...]) -> None:
        """Record a module about to be first imported while ``sys.platform`` is patched.

        The audit hook. It must never raise: an audit hook's exception is raised from the
        audited operation.

        Args:
            event: The audit event's name.
            arguments: The event's arguments (``import``: the module's name first).

        """
        if event != 'import':
            return
        # getattr: a test that deleted sys.platform must not make every audited operation raise
        platform = getattr(sys, 'platform', None)
        if platform == self.real_platform:
            return
        self.imports.append((str(arguments[0]), str(platform)))

    def watch(self) -> int:
        """Start watching for a test: the mark from which its records are read.

        Returns:
            How many records there are now.

        """
        return len(self.imports)

    def problems(self, *, test: JudgedTest, since: int) -> list[str]:
        """Check a torn-down test's first imports under a patched platform, and its stand-ins.

        Args:
            test: The test, after its teardown.
            since: Its watch's start (``watch``, at its setup).

        The records read are then judged: a test whose span holds them (the outer test of an
        in-process inner run) is not judged on them again.

        Returns:
            One message per problem; nothing when the test first imported nothing under a
            patched platform but its named stand-ins, and those are gone.

        """
        stand_ins = stand_in_module_names(test=test)
        span = range(since, len(self.imports))
        records = [self.imports[index] for index in span if index not in self.judged]
        self.judged.update(span)
        problems: list[str] = []
        modules_by_platform: dict[str, list[str]] = {}
        for module, platform in records:
            if not _is_named(module=module, names=stand_ins):
                modules_by_platform.setdefault(platform, []).append(module)
        for platform, modules in modules_by_platform.items():
            problems.append(
                f'{test.nodeid} first imported {len(modules)} module(s) while sys.platform was '
                f'patched to {platform!r} (really {self.real_platform!r}): '
                f'{_modules_by_package(modules=modules)}. {WAYS_OUT}'
            )
        left = stand_ins_left_behind(stand_ins=stand_ins)
        if left:
            problems.append(
                f'{test.nodeid} left its stand-in module(s) {", ".join(left)} in sys.modules: a '
                f'module named by @pytest.mark.{STAND_IN_MODULES_MARKER} may be built under a '
                'faked platform only because the test removes it before it ends'
            )
        stale = [
            name
            for name in stand_ins
            if not any(_is_named(module=module, names=(name,)) for module, _ in records)
        ]
        if stale:
            problems.append(
                f'{test.nodeid} names stand-in module(s) {", ".join(stale)} with '
                f'@pytest.mark.{STAND_IN_MODULES_MARKER}, but none was first imported while '
                'sys.platform was patched: remove them from the mark'
            )
        return problems


def stand_ins_left_behind(*, stand_ins: tuple[str, ...]) -> list[str]:
    """Return the named stand-ins, and their submodules, still in ``sys.modules``.

    The submodules too: an import that fails drops only the module it failed in, and a submodule
    left behind, built for the faked platform, is what the next import binds. A test naming no
    stand-in (nearly every test) costs nothing: the scan of ``sys.modules`` (a thousand modules
    and more, about 0.1 ms) is not run. It reads a snapshot, so a thread importing meanwhile
    cannot change the dictionary under it.

    Args:
        stand_ins: The names the test's marks give.

    Returns:
        The modules, sorted.

    """
    if not stand_ins:
        return []
    return sorted(
        module for module in tuple(sys.modules) if _is_named(module=module, names=stand_ins)
    )


def _is_named(*, module: str, names: Iterable[str]) -> bool:
    """Tell whether a module is one of ``names`` or a submodule of one.

    Returns:
        True for a named module or a submodule of one.
    """
    return any(module == name or module.startswith(f'{name}.') for name in names)


def stand_in_module_names(*, test: JudgedTest) -> tuple[str, ...]:
    """Return the modules a test names as its own stand-ins, from every mark on it.

    Args:
        test: The test.

    Returns:
        The names, in the order the marks give them.

    """
    return tuple(
        str(name)
        for marker in test.iter_markers(name=STAND_IN_MODULES_MARKER)
        for name in marker.args
    )


def _modules_by_package(*, modules: Iterable[str]) -> str:
    """Name modules shortly: each top-level package once, with its other modules counted.

    Returns:
        ``filelock (and 20 more of filelock), numpy.fft (and 3 more of numpy)``: each package
        named by the first of its modules imported.
    """
    first_by_package: dict[str, str] = {}
    count_by_package: dict[str, int] = {}
    for module in modules:
        package = module.partition('.')[0]
        first_by_package.setdefault(package, module)
        count_by_package[package] = count_by_package.get(package, 0) + 1
    named: list[str] = []
    for package, first in first_by_package.items():
        others = count_by_package[package] - 1
        named.append(f'{first} (and {others} more of {package})' if others else first)
    return ', '.join(named)


# The process's record, read from REAL_PLATFORM; its hook is installed once, as this module is
# imported (an audit hook cannot be removed). The harness watches and checks it for every item
PROCESS_RECORD = PlatformPatchedImports(real_platform=REAL_PLATFORM)
sys.addaudithook(PROCESS_RECORD.record)
