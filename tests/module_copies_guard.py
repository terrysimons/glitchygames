"""Find project modules loaded twice: a module object other than ``sys.modules``' still in use.

A module is loaded twice when its entry leaves ``sys.modules`` while modules already hold it,
and it is imported again. The holders keep the first copy (``from glitchygames import
pixel_snap`` binds it in the importer's globals, and a package keeps its submodules as
attributes); everything imported afterwards gets the second. Each copy has its own module
state, its own ``ContextSlot`` objects among it, so a reset of one (the harness's) misses the
other (the game's).

coverage does this to the project when a run names a dotted source
(``--cov=glitchygames.sprites.hud_label``): it imports the source's parents to find the module
inside ``sys_modules_saved()`` (coverage/inorout.py, 7.17.0), which deletes every module imported
in the block from ``sys.modules`` afterwards. The project's pytest plugin has imported
``glitchygames`` before coverage starts, so the package keeps the deleted submodules as
attributes, and the harness binds them from there. 2026-11-27: 8 Brave Adventurer tests failed
that way (bugs/2026-11-27-a-dotted-coverage-source-loaded-the-engine-twice.md).

``modules_loaded_twice`` looks where a first copy stays: every project module's globals and
every package's attributes, for a project module that is not the one ``sys.modules`` holds by its
name. tests/harness.py stops the run at its start when it finds any (``pytest_sessionstart``).

That check comes too late when the first copy holds an extension module that cannot load twice:
numpy, once the early import reaches it (sprites/frame_surface.py does), fails the harness's own
import with "cannot load module more than once per process" before any session starts. So the
cause itself is checked first, when this module is imported, as tests.sdl_defaults does its work
(the harness imports it before the engine):
``stop_if_a_dotted_coverage_source_names_a_project_module`` reads the running coverage's sources
and stops on a dotted name inside a project package (``dotted_project_coverage_sources``).
Tests: tests/test_module_copies_guard.py.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING

import coverage
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterable

# What the run is told when it stops, after the modules' names
MODULES_LOADED_TWICE_ADVICE = (
    'Each copy keeps its own state, so the harness resets one while the code under test reads '
    'the other, and tests fail on state another test left. The usual cause is a dotted --cov '
    '(such as --cov=glitchygames.sprites.hud_label): coverage imports the source package to find '
    'the module and then takes what it imported out of sys.modules. Measure with the package, '
    '--cov=glitchygames (or the member package), and read one file with '
    '`coverage report --include=<path>`.'
)

# A package's __main__ is run as a script, never imported by name, and run afresh each time
# (glitchygames.testing.entry_points.run_package_as_main takes the last run's out of sys.modules
# first): its earlier runs' copies are expected, and hold no state anything else reads
SCRIPT_MODULE_SUFFIX = '.__main__'

# The engine's package, whose installed directory is the project's too
ENGINE_PACKAGE_NAME = 'glitchygames'

# How many of the modules' names the message lists
NAMES_LISTED = 5


def _is_under(*, module: object, roots: tuple[Path, ...]) -> bool:
    """Tell whether a module is in one of the roots.

    A module's file decides. A namespace package (a directory with no ``__init__.py``, as
    ``src``, ``src.apps`` and the members' ``tests`` are) has no file but a ``__path__`` that is no
    list: its folders decide. A module with neither is not.
    """
    file = getattr(module, '__file__', None)
    if isinstance(file, str):
        files = [file]
    else:
        folders = getattr(module, '__path__', None)
        try:
            files = [folder for folder in folders if isinstance(folder, str)] if folders else []
        except TypeError:
            files = []
    return any(Path(file).resolve().is_relative_to(root) for file in files for root in roots)


def modules_loaded_twice(*, roots: Iterable[Path]) -> list[str]:
    """Return the project modules some project module holds in a copy ``sys.modules`` does not.

    Args:
        roots: The directories whose modules are the project's (the checkout's ``src`` and
            ``tests``, and the installed engine's directory).

    Returns:
        The copied modules' names, sorted, each once.

    """
    resolved_roots = tuple(root.resolve() for root in roots)
    project_modules = [
        module
        for module in list(sys.modules.values())
        if _is_under(module=module, roots=resolved_roots)
    ]
    twice: set[str] = set()
    for holder in project_modules:
        # Not vars(): a library may put an object without a __dict__ in sys.modules
        for value in list(getattr(holder, '__dict__', {}).values()):
            if (
                isinstance(value, types.ModuleType)
                and _is_under(module=value, roots=resolved_roots)
                and not value.__name__.endswith(SCRIPT_MODULE_SUFFIX)
                and sys.modules.get(value.__name__) is not value
            ):
                twice.add(value.__name__)
    return sorted(twice)


def _second_copies(
    *, roots: Iterable[Path]
) -> list[tuple[dict[str, object], str, str, types.ModuleType]]:
    """Find what each project package holds as an attribute that ``sys.modules`` does not.

    Returns:
        One entry per copy: the package's attributes, the attribute's name, the module's name
        and the module.

    """
    resolved_roots = tuple(root.resolve() for root in roots)
    found: list[tuple[dict[str, object], str, str, types.ModuleType]] = []
    for package in list(sys.modules.values()):
        attributes = getattr(package, '__dict__', None)
        # Whether it is a package: a regular package's __path__ is a list, a namespace
        # package's is not (and it has no __file__), and a module has none
        if not isinstance(attributes, dict) or '__path__' not in attributes:
            continue
        for attribute, value in list(attributes.items()):
            if (
                isinstance(value, types.ModuleType)
                and sys.modules.get(value.__name__) is not value
                and not value.__name__.endswith(SCRIPT_MODULE_SUFFIX)
                and _is_under(module=value, roots=resolved_roots)
            ):
                found.append((attributes, attribute, value.__name__, value))
    return found


def packages_holding_other_copies(*, roots: Iterable[Path]) -> list[str]:
    """Return the modules a project package holds in a copy ``sys.modules`` does not.

    The cheap form of ``modules_loaded_twice`` that the harness runs after every test (about
    0.7 ms against 70 ms, measured): a normal import binds the module as its package's
    attribute, so a module held but dropped from ``sys.modules`` is seen from its package alone.
    A holder that is no package, whose package attribute is gone as well, is not seen here (the
    full check, at a run's start and at each inner run's start, still sees it).

    Args:
        roots: The directories whose modules are the project's.

    Returns:
        The copied modules' names, sorted, each once.

    """
    return sorted({name for _, _, name, _ in _second_copies(roots=roots)})


def put_back_second_copies(*, roots: Iterable[Path]) -> list[str]:
    """Return the second copies packages hold, and take each out of its package.

    The harness runs this after every test, so one leak fails the test that made it and the next
    tests start clean (the rule of tests/leaked_state_guard.py: state is put back where it can be).
    The package's attribute becomes the module ``sys.modules`` holds under the name, or goes when
    it holds none (the next import binds it again). This repairs the leak after it was reported;
    the test that made it still fails.

    Args:
        roots: The directories whose modules are the project's.

    Returns:
        The copied modules' names, sorted, each once.

    """
    copies = _second_copies(roots=roots)
    for attributes, attribute, name, _ in copies:
        current = sys.modules.get(name)
        if isinstance(current, types.ModuleType):
            attributes[attribute] = current
        else:
            del attributes[attribute]
    return sorted({name for _, _, name, _ in copies})


def second_copy_message(*, test: str, names: list[str]) -> str:
    """Say which test left modules held twice, and what usually does that inside a test.

    Args:
        test: The test's node id.
        names: The modules (``put_back_second_copies``), at least one.

    Returns:
        The message.

    """
    listed = ', '.join(names[:NAMES_LISTED])
    more = f' and {len(names) - NAMES_LISTED} more' if len(names) > NAMES_LISTED else ''
    return (
        f'{test} left a module held twice: {listed}{more} is the attribute of its package but '
        'not the module sys.modules holds (the package attribute is put back for the next test). '
        'A restore of sys.modules (mock.patch.dict, pytester), or a pop or a delitem, took the '
        'module out after it was first imported inside the test: see tests/held_modules.py and '
        'bugs/2026-12-12-a-restore-of-sys-modules-dropped-a-module-its-package-kept.md.'
    )


def modules_loaded_twice_message(*, names: list[str]) -> str:
    """Say which modules are loaded twice, why that breaks tests, and what to run instead.

    Args:
        names: The modules (``modules_loaded_twice``), at least one.

    Returns:
        The message.

    """
    listed = ', '.join(names[:NAMES_LISTED])
    more = f' and {len(names) - NAMES_LISTED} more' if len(names) > NAMES_LISTED else ''
    return f'{listed}{more} loaded twice. {MODULES_LOADED_TWICE_ADVICE}'


def stop_if_modules_are_loaded_twice(*, roots: Iterable[Path]) -> None:
    """End the run before any test when a project module is loaded twice.

    Args:
        roots: The directories whose modules are the project's.

    """
    names = modules_loaded_twice(roots=roots)
    if names:
        pytest.exit(
            modules_loaded_twice_message(names=names), returncode=pytest.ExitCode.USAGE_ERROR
        )


def dotted_project_coverage_sources(*, sources: Iterable[str], roots: Iterable[Path]) -> list[str]:
    """Return the coverage sources that name a module inside a project package by its dots.

    Such a source is what loads the project twice (this module's docstring). A source that is a
    directory, a top-level package (``glitchygames``) or another project's module is left alone.
    The package is found by its top-level name only, which imports nothing.

    Args:
        sources: Coverage's ``source`` and ``source_pkgs`` entries.
        roots: The directories whose modules are the project's.

    Returns:
        The dotted project sources, in the order given.

    """
    resolved_roots = tuple(root.resolve() for root in roots)
    dotted = []
    for source in sources:
        if '.' not in source or Path(source).exists():
            continue
        top_level = source.split('.', maxsplit=1)[0]
        if not top_level.isidentifier():
            continue
        spec = importlib.util.find_spec(top_level)
        origin = None if spec is None else spec.origin
        if origin is not None and any(
            Path(origin).resolve().is_relative_to(root) for root in resolved_roots
        ):
            dotted.append(source)
    return dotted


def dotted_coverage_source_message(*, sources: list[str]) -> str:
    """Say which coverage sources load the project twice, why that breaks tests, and what to run.

    Args:
        sources: The dotted project sources (``dotted_project_coverage_sources``), at least one.

    Returns:
        The message.

    """
    named = ', '.join(f'--cov={source}' for source in sources)
    return (
        f"{named} would load the project's modules twice (a dotted --cov). "
        f'{MODULES_LOADED_TWICE_ADVICE}'
    )


def stop_if_a_dotted_coverage_source_names_a_project_module(*, roots: Iterable[Path]) -> None:
    """End the run, before the engine is imported, when coverage measures a dotted source.

    Run first in tests/harness.py: by the time ``pytest_sessionstart`` looks for copies, the
    second import may already have failed (numpy cannot load twice). The installed engine's
    directory counts as the project's too (``nox -s test`` runs an installed copy); it is found
    by name, without importing the engine.

    Args:
        roots: The checkout's directories whose modules are the project's.

    Raises:
        SystemExit: With pytest's USAGE_ERROR, when a source is dotted (after saying so).

    """
    running = coverage.Coverage.current()
    if running is None:
        return
    engine = importlib.util.find_spec(ENGINE_PACKAGE_NAME)
    engine_roots = () if engine is None or engine.origin is None else (Path(engine.origin).parent,)
    sources = [*(running.config.source or ()), *(running.config.source_pkgs or ())]
    dotted = dotted_project_coverage_sources(sources=sources, roots=(*roots, *engine_roots))
    if dotted:
        # Not pytest.exit: raised while pytest imports a plugin, it becomes an import error and
        # the run ends as TESTS_FAILED. SystemExit ends it with the code given, after the message
        sys.stdout.write(f'{dotted_coverage_source_message(sources=dotted)}\n')
        sys.stdout.flush()
        raise SystemExit(pytest.ExitCode.USAGE_ERROR)


# Run on import, before the harness imports the engine (this module's docstring)
stop_if_a_dotted_coverage_source_names_a_project_module(
    roots=(Path(__file__).resolve().parent.parent / 'src', Path(__file__).resolve().parent)
)
