"""Shared AST helpers for the package guard scans.

Resolve a name or attribute chain in a module's source to the fully qualified name it refers
to, following imports and aliases of the watched modules. The randomness guard
(tests/test_unseeded_randomness_guard.py) and the engine-doors guard
(tests/test_engine_doors.py) each pass their own set of watched modules. ``member_imports``
finds every import of a workspace member, for the guards that the engine's source
(tests/test_workspace_config.py) and the engine's tests (tests/test_suite_collection.py) import
none. ``writing_calls`` finds every call that writes a file in place (``write_text``,
``write_bytes``, a writing ``open``), for the guards that durable files are written whole
(tests/test_ledger_write_source_guard.py). ``swallowing_handlers`` finds every handler that
catches BaseException without raising it again, for the base-exception guard
(tests/test_base_exception_handler_source_guard.py) and the in-process exit code guard
(tests/test_in_process_exit_code_guard.py), which scan different files.

``import_closure`` follows what loads with a module, read from source without importing any of
it (``module_level_imports``: the approach of the font loader's import invariant,
tests/fonts/test_font_loader.py on feature/mascot-demo, widened by two rules: a relative import
is resolved against its package, and a module's own ``__getattr__`` (PEP 562, a lazy attribute)
loads with it, since ``from package import Name`` at a module's top runs it at once).
``thread_and_process_starts`` lists every call that starts a thread or a process
(``STARTERS_BY_RECEIVER``, ``STARTERS_BY_BARE_NAME``) by the function that makes it. The browser
guards (tests/test_build_browser_bundle.py) use both.

``repository_test_files`` lists every test module and conftest, the engine's and each member's,
for the guards over the tests (tests/test_stream_redirect_source_guard.py, the drawing-test guard
in tests/test_unseeded_randomness_guard.py).

It imports no ``scripts.*`` (Part 3, Stage D, Task D9): what reads the workspace (the files the
source guards scan, the members' packages) is in tests/workspace_sources.py.
"""

from __future__ import annotations

import ast
import importlib.machinery
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple, Self

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def import_bindings(*, tree: ast.Module, watched_modules: frozenset[str]) -> dict[str, str]:
    """Map each local name bound to a watched module (or a name in one) to its qualified name.

    ``import random as r`` binds ``r`` to ``random``; ``import numpy.random`` binds
    ``numpy``; ``from numpy import random as nr`` binds ``nr`` to ``numpy.random``;
    ``from random import Random`` binds ``Random`` to ``random.Random``. Bindings are
    module-wide: an import inside a function counts too, and shadowing is ignored.

    Args:
        tree: The parsed module.
        watched_modules: The modules whose bindings are followed.

    Returns:
        Local name -> fully qualified name.

    """
    bindings: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None and alias.name in watched_modules:
                    bindings[alias.asname] = alias.name
                elif alias.asname is None and alias.name.split('.')[0] in watched_modules:
                    top_level_name = alias.name.split('.')[0]
                    bindings[top_level_name] = top_level_name
        elif isinstance(node, ast.ImportFrom) and node.module in watched_modules:
            for alias in node.names:
                bindings[alias.asname or alias.name] = f'{node.module}.{alias.name}'
    return bindings


def dynamic_import_name(*, node: ast.expr, watched_modules: frozenset[str]) -> str | None:
    """Return the watched module ``__import__('<module>')`` imports, else None.

    Args:
        node: The expression to inspect.
        watched_modules: The modules a dynamic import is reported for.

    Returns:
        The imported module's name, or None if the node is not ``__import__`` of a watched module.

    """
    is_dynamic_import = (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == '__import__'
        and bool(node.args)
    )
    if not is_dynamic_import:
        return None
    assert isinstance(node, ast.Call)
    module_argument = node.args[0]
    if isinstance(module_argument, ast.Constant) and module_argument.value in watched_modules:
        return str(module_argument.value)
    return None


def qualified_name(
    *, node: ast.expr, bindings: dict[str, str], watched_modules: frozenset[str]
) -> str | None:
    """Resolve a name or attribute chain through the import bindings.

    Args:
        node: The name, attribute chain or ``__import__`` call to resolve.
        bindings: The module's bindings, from ``import_bindings``.
        watched_modules: The modules ``__import__`` calls are resolved for.

    Returns:
        The fully qualified name (``random.uniform``), or None if it is not from a watched module.

    """
    if isinstance(node, ast.Name):
        return bindings.get(node.id)
    if isinstance(node, ast.Attribute):
        owner = qualified_name(node=node.value, bindings=bindings, watched_modules=watched_modules)
        return None if owner is None else f'{owner}.{node.attr}'
    return dynamic_import_name(node=node, watched_modules=watched_modules)


# The calls that load (or, for find_spec, look up) a module named by a string. find_spec
# imports a dotted name's parent package, and a test that only looks a member up still
# depends on it, so it counts too
STRING_LOADS = frozenset({
    'builtins.__import__',
    'importlib.__import__',
    'importlib.import_module',
    'importlib.util.find_spec',
    'pytest.importorskip',
})

# The modules whose bindings resolve a STRING_LOADS call
STRING_LOAD_MODULES = frozenset({'builtins', 'importlib', 'importlib.util', 'pytest'})


class MemberImport(NamedTuple):
    """One import of a member's package in a module.

    Attributes:
        line: Its line.
        module: The module imported (``brave_adventurer.player``).
        name: The name a ``from`` import takes from it (``Player``); None for ``import`` and for a
            string load (``importlib.import_module('paddleslap')``).

    """

    line: int
    module: str
    name: str | None

    def describe(self: Self) -> str:
        """The import as the source spells it (``from brave_adventurer.player import Player``)."""
        if self.name is None:
            return f'import {self.module}'
        return f'from {self.module} import {self.name}'


def string_loaded_module(*, call: ast.Call, bindings: dict[str, str]) -> str | None:
    """Return the module a call loads by a literal name, else None.

    Args:
        call: The call.
        bindings: The module's bindings of ``importlib``, from ``import_bindings``.

    Returns:
        The literal module name a ``STRING_LOADS`` call or ``__import__`` is given, else None.

    """
    is_dunder_import = isinstance(call.func, ast.Name) and call.func.id == '__import__'
    called = qualified_name(
        node=call.func, bindings=bindings, watched_modules=frozenset({'importlib'})
    )
    if not (is_dunder_import or called in STRING_LOADS) or not call.args:
        return None
    module_argument = call.args[0]
    if isinstance(module_argument, ast.Constant) and isinstance(module_argument.value, str):
        return module_argument.value
    return None


def member_imports(*, tree: ast.Module, member_packages: frozenset[str]) -> list[MemberImport]:
    """Return every import of a member package in a module, at any level, in line order.

    Module-level and function-level ``import`` and absolute ``from ... import`` count, and so does
    a string load (``importlib.import_module('<member>...')``, ``__import__('<member>...')``)
    with a literal name. A relative import is never a member's.

    Args:
        tree: The parsed module.
        member_packages: The members' import packages.

    Returns:
        The imports.

    """
    bindings = import_bindings(tree=tree, watched_modules=STRING_LOAD_MODULES)
    found: list[MemberImport] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                MemberImport(line=node.lineno, module=alias.name, name=None)
                for alias in node.names
                if alias.name.split('.')[0] in member_packages
            )
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            if node.module.split('.')[0] in member_packages:
                found.extend(
                    MemberImport(line=node.lineno, module=node.module, name=alias.name)
                    for alias in node.names
                )
        elif isinstance(node, ast.Call):
            loaded = string_loaded_module(call=node, bindings=bindings)
            if loaded is not None and loaded.split('.')[0] in member_packages:
                found.append(MemberImport(line=node.lineno, module=loaded, name=None))
    # A name of None (a plain import) sorts before any name on the same line and module
    return sorted(
        found,
        key=lambda member_import: (
            member_import.line,
            member_import.module,
            member_import.name or '',
        ),
    )


def module_name_of(*, relative: Path) -> str:
    """Return the module a Python file is imported as, from its path below its import root.

    Args:
        relative: Its path below the directory on ``sys.path`` (``tests/replay/helpers.py``).

    Returns:
        Its module (``tests.replay.helpers``; a package's ``__init__.py`` is the package).

    """
    parts = list(relative.with_suffix('').parts)
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


def parent_modules(*, module: str) -> set[str]:
    """Return the packages above a module: importing it runs each of their ``__init__``.

    Returns:
        ``{'a', 'a.b'}`` for ``a.b.c``.

    """
    parts = module.split('.')
    return {'.'.join(parts[:depth]) for depth in range(1, len(parts))}


def pytest_plugin_names(*, tree: ast.Module) -> list[str]:
    """Return the plugins a conftest's module-level ``pytest_plugins`` names.

    Args:
        tree: The conftest's parsed source.

    Returns:
        The plugin module names: one string, or each string in a list or tuple, in order.

    """
    names: list[str] = []
    for node in tree.body:
        if not (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == 'pytest_plugins'
                for target in node.targets
            )
        ):
            continue
        values = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
        names.extend(
            value.value
            for value in values
            if isinstance(value, ast.Constant) and isinstance(value.value, str)
        )
    return names


def imported_module_names(
    *, tree: ast.Module, module: str, is_package: bool, followed: str, target: str
) -> set[str]:
    """Return every module of two packages a module may import, at any level.

    Absolute imports, relative imports (resolved against ``module``) and literal string loads
    (``importlib.import_module``, ``__import__``) count. For ``from X import y`` both ``X`` and
    ``X.y`` are named (``y`` may be a submodule). Every package above a ``followed`` module named,
    and above ``module`` itself, is named too: importing a module runs their ``__init__``.

    Args:
        tree: The module's parsed source.
        module: Its module name.
        is_package: Whether it is a package's ``__init__.py``.
        followed: The package whose modules a walk follows (``tests``, ``glitchygames``).
        target: The package a walk looks for (``scripts``).

    Returns:
        The module names (some may name no module: a function imported by ``from``).

    """
    named: set[str] = set()
    for found in member_imports(tree=tree, member_packages=frozenset({followed, target})):
        named.add(found.module)
        if found.name is not None:
            named.add(f'{found.module}.{found.name}')
    package = module if is_package else module.rpartition('.')[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            resolved = resolved_module(node=node, package=package)
            if resolved is None:
                continue
            named.add(resolved)
            named.update(f'{resolved}.{alias.name}' for alias in node.names)
    followed_parents = {
        parent
        for name in named
        if name.partition('.')[0] == followed
        for parent in parent_modules(module=name)
    }
    return named | followed_parents | parent_modules(module=module)


def path_to_package(
    *, graph: Mapping[str, frozenset[str]], module: str, target: str
) -> list[str] | None:
    """Return the shortest chain of imports from a module to a module of ``target``.

    Only modules in ``graph`` are followed. Where one module names several of ``target``'s
    modules, the chain ends at the module imported: ``scripts.tool`` for ``from scripts.tool
    import THING`` (not ``scripts``, nor ``scripts.tool.THING``) and for ``from scripts import
    tool``; ``scripts`` only for a bare ``import scripts``.

    Args:
        graph: Module name -> the module names it imports.
        module: Where the chain starts.
        target: The package looked for (``scripts``).

    Returns:
        ``[module, ..., '<target>[.<name>]']``, or None when it reaches none.

    """
    came_from: dict[str, str | None] = {module: None}
    queue = [module]
    while queue:
        current = queue.pop(0)
        imported = sorted(graph.get(current, frozenset()))
        reached = [name for name in imported if name.partition('.')[0] == target]
        if reached:
            submodules = [name for name in reached if '.' in name] or reached
            chain = [min(submodules, key=lambda name: (len(name), name)), current]
            previous = came_from[current]
            while previous is not None:
                chain.append(previous)
                previous = came_from[previous]
            return chain[::-1]
        for name in imported:
            if name in graph and name not in came_from:
                came_from[name] = current
                queue.append(name)
    return None


# Path methods that write a file in place
IN_PLACE_WRITE_METHODS = frozenset({'write_text', 'write_bytes'})
# Characters of an open mode that write
WRITING_MODE_CHARACTERS = frozenset('wax+')


def called_name(*, function: ast.expr) -> str:
    """Return the name a call is made by: ``open`` for ``open(...)``, ``load`` for ``x.load()``.

    Returns:
        The name or attribute called, or ``''`` for anything else (a call of a call, a subscript).

    """
    if isinstance(function, ast.Attribute):
        return function.attr
    if isinstance(function, ast.Name):
        return function.id
    return ''


def opens_for_writing(*, call: ast.Call) -> bool:
    """Return whether a call writes a file: ``write_text``, ``write_bytes`` or a writing ``open``.

    An ``open`` whose mode is not a literal counts as writing: the scan can't tell.

    Returns:
        True for a writing call.

    """
    function = call.func
    name = called_name(function=function)
    if name in IN_PLACE_WRITE_METHODS:
        return True
    if name != 'open':
        return False
    # Path.open(mode) takes the mode first; open(file, mode) second
    position = 0 if isinstance(function, ast.Attribute) else 1
    mode: ast.expr | None = call.args[position] if len(call.args) > position else None
    mode = next((keyword.value for keyword in call.keywords if keyword.arg == 'mode'), mode)
    if mode is None:
        return False
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return True
    return not WRITING_MODE_CHARACTERS.isdisjoint(mode.value)


def writing_calls(*, source: str) -> list[tuple[str, int]]:
    """Return each call that writes a file, with the top-level function or class it is in.

    Returns:
        (its function or class name, or ``<module>`` outside any, line) for each writing call.

    """
    found: list[tuple[str, int]] = []
    for node in ast.parse(source).body:
        is_named = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        owner = node.name if is_named else None
        found.extend(
            (owner or '<module>', call.lineno)
            for call in ast.walk(node)
            if isinstance(call, ast.Call) and opens_for_writing(call=call)
        )
    return found


# Path methods that read or write a file's bytes, so its line ends are never translated
BYTE_METHODS = frozenset({'read_bytes', 'write_bytes'})
# TOML calls that take a binary file
BINARY_TOML_CALLS = frozenset({('tomllib', 'load'), ('tomli_w', 'dump')})
# newline= values that turn text mode's line-end translation off
UNTRANSLATED_NEWLINES = frozenset({'', '\n'})


def _skips_line_end_translation(*, call: ast.Call) -> bool:
    """Return whether a call reads or writes a file without text mode's line-end translation.

    That is ``tomllib.load`` or ``tomli_w.dump`` (a binary file), ``read_bytes`` or
    ``write_bytes``, an ``open`` whose literal mode is binary, or any call passing an empty or
    line-feed ``newline``.

    Returns:
        True for such a call.

    """
    function = call.func
    name = called_name(function=function)
    owner = (
        function.value.id
        if isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name)
        else ''
    )
    if (owner, name) in BINARY_TOML_CALLS or name in BYTE_METHODS:
        return True
    for keyword in call.keywords:
        value = keyword.value
        is_text = isinstance(value, ast.Constant) and isinstance(value.value, str)
        if keyword.arg == 'newline' and is_text and value.value in UNTRANSLATED_NEWLINES:
            return True
    if name != 'open':
        return False
    # Path.open(mode) takes the mode first; open(file, mode) second
    position = 0 if isinstance(function, ast.Attribute) else 1
    mode: ast.expr | None = call.args[position] if len(call.args) > position else None
    mode = next((keyword.value for keyword in call.keywords if keyword.arg == 'mode'), mode)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and 'b' in mode.value


def untranslated_text_calls(*, source: str) -> list[tuple[str, int]]:
    """Return each call that skips text mode's line-end translation, with where it is.

    Text mode reads CRLF and a lone CR as LF and writes LF as the OS's line end, so a file a
    person edits on any OS loads the same (the owner, 2026-11-22).

    Returns:
        (its top-level function or class name, or ``<module>`` outside any, line) for each.

    """
    found: list[tuple[str, int]] = []
    for node in ast.parse(source).body:
        is_named = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        owner = node.name if is_named else None
        found.extend(
            (owner or '<module>', call.lineno)
            for call in ast.walk(node)
            if isinstance(call, ast.Call) and _skips_line_end_translation(call=call)
        )
    return found


# A call ``receiver.name(...)`` starts a thread or a process when its receiver's last name is a
# key here and its name is in the key's set: threading, the standard library's process and pool
# starters, asyncio's thread and subprocess helpers, and glitchygames.process, the engine's one
# launcher (``process.run_command``)
STARTERS_BY_RECEIVER: Final[dict[str, frozenset[str]]] = {
    'threading': frozenset({'Thread', 'Timer'}),
    '_thread': frozenset({'start_new_thread', 'start_new', 'start_joinable_thread'}),
    # get_context starts nothing itself: its result has the other three, on any receiver
    'multiprocessing': frozenset({'Process', 'Pool', 'Manager', 'get_context'}),
    'futures': frozenset({'ThreadPoolExecutor', 'ProcessPoolExecutor'}),
    'subprocess': frozenset({
        'Popen',
        'run',
        'call',
        'check_call',
        'check_output',
        'getoutput',
        'getstatusoutput',
    }),
    'os': frozenset({'fork', 'forkpty', 'system', 'popen', 'posix_spawn', 'posix_spawnp'}),
    'asyncio': frozenset({'to_thread', 'create_subprocess_exec', 'create_subprocess_shell'}),
    'process': frozenset({'run_command', 'start_command'}),
}
# os's spawn* and exec* families, matched by prefix on an ``os.`` call
OS_STARTER_PREFIXES: Final[tuple[str, ...]] = ('spawn', 'exec')
# A bare call of one of these names (imported by name) starts one
STARTERS_BY_BARE_NAME: Final[frozenset[str]] = frozenset({
    'Thread',
    'Popen',
    'ThreadPoolExecutor',
    'ProcessPoolExecutor',
    'start_new_thread',
    'start_joinable_thread',
    'run_command',
    'start_command',
})
# A call of this name starts a thread whatever its receiver (an event loop's executor)
STARTERS_ON_ANY_RECEIVER: Final[frozenset[str]] = frozenset({'run_in_executor'})
# The function name a module-level call is listed under
MODULE_LEVEL: Final[str] = '<module>'


class ReachedModule(BaseModel):
    """A module the closure reached: its source file and the module that first imported it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    name: str
    file: Path
    # None for an entry point
    importer: str | None
    # Every module it imports as it loads (``module_level_imports``), relative ones resolved
    imports: tuple[str, ...]


class StartSite(BaseModel):
    """A call that starts a thread or a process, by the module and function that make it."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    module: str
    # The dotted path of classes and functions around the call (``MODULE_LEVEL`` at the top)
    function: str
    line: int
    call: str

    @property
    def key(self) -> str:
        """The site's name in an audit: ``module:function``."""
        return f'{self.module}:{self.function}'


def is_type_checking_test(*, test: ast.expr) -> bool:
    """Say whether an ``if`` test is ``TYPE_CHECKING`` or ``typing.TYPE_CHECKING``.

    Returns:
        bool: True when the block under it never runs.
    """
    return (isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING') or (
        isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING'
    )


def resolved_module(*, node: ast.ImportFrom, package: str) -> str | None:
    """Return the module a ``from ... import`` names, a relative one resolved against ``package``.

    Returns:
        The dotted name, or None for a relative import with no package to resolve it against
        (or one reaching above the top package).
    """
    if node.level == 0:
        return node.module
    if not package:
        return None
    parts = package.split('.')
    if node.level - 1 >= len(parts):
        return None
    base = parts[: len(parts) - (node.level - 1)]
    return '.'.join([*base, node.module] if node.module else base)


def module_level_imports(*, node: ast.AST, package: str = '') -> list[str]:
    """List the modules a module imports as it loads.

    Everything runs but function bodies and ``if TYPE_CHECKING:`` blocks (class bodies, ``with``,
    ``try``, ``match`` and loops are walked), except a module-level ``def __getattr__`` (PEP 562),
    whose imports run the moment ``from module import Name`` asks it for a name, so they count.
    Two limits of that rule: every module-level ``__getattr__`` is followed whether or not any
    importer asks it for a lazy name (more is read than loads: the safe direction), and only its
    ``import`` statements are, never a string import inside it (``importlib.import_module(...)``,
    ``__import__``), which this reads nowhere.

    ``import a.b.c`` lists ``a.b.c``; ``from a.b import c`` lists ``a.b`` and ``a.b.c`` (``c`` may
    be a module). Parent packages are not listed: the caller adds each prefix, since importing
    ``a.b.c`` runs every parent's ``__init__``. A relative import is resolved against
    ``package`` (the module's own package: itself for an ``__init__``); with none it is skipped.

    Returns:
        list[str]: The dotted names.
    """
    names: list[str] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Lambda):
            continue
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            if isinstance(node, ast.Module) and child.name == '__getattr__':
                names.extend(
                    imported
                    for statement in child.body
                    for inner in ast.walk(statement)
                    if isinstance(inner, ast.Import | ast.ImportFrom)
                    for imported in module_level_imports(
                        node=ast.Module(body=[inner], type_ignores=[]), package=package
                    )
                )
            continue
        if isinstance(child, ast.If) and is_type_checking_test(test=child.test):
            for orelse_node in child.orelse:
                names.extend(
                    module_level_imports(
                        node=ast.Module(body=[orelse_node], type_ignores=[]), package=package
                    )
                )
            continue
        if isinstance(child, ast.Import):
            names.extend(alias.name for alias in child.names)
        elif isinstance(child, ast.ImportFrom):
            module = resolved_module(node=child, package=package)
            if module is not None:
                names.append(module)
                names.extend(f'{module}.{alias.name}' for alias in child.names)
        else:
            names.extend(module_level_imports(node=child, package=package))
    return names


def module_source(
    *, module_name: str, search_locations: Sequence[str] | None = None
) -> tuple[Path, bool] | None:
    """Find a module's source file the way the import system would, without importing anything.

    Args:
        module_name: The dotted name.
        search_locations: Where its top package is looked for; None is ``sys.path``.

    Returns:
        The source file and whether the module is a package (its ``__init__.py``), or None when
        no Python source of that name is found (a name imported from a module, a builtin, an
        extension).
    """
    parts = module_name.split('.')
    specification = importlib.machinery.PathFinder.find_spec(
        parts[0], None if search_locations is None else list(search_locations)
    )
    for length in range(2, len(parts) + 1):
        if specification is None or specification.submodule_search_locations is None:
            return None
        # The bare name, not the dotted one: a namespace package's search path is worked out from
        # its parent in ``sys.modules`` (the parent must be imported), and nothing is imported here
        specification = importlib.machinery.PathFinder.find_spec(
            parts[length - 1], list(specification.submodule_search_locations)
        )
    if specification is None or specification.origin is None:
        return None
    origin = Path(specification.origin)
    if origin.suffix != '.py':
        return None
    return origin, specification.submodule_search_locations is not None


def _source_of(
    *, module_name: str, entry_point: str, search_locations: Sequence[str] | None
) -> tuple[Path, bool] | None:
    """Look a module up for ``import_closure``, naming the entry point and module on a failure.

    Returns:
        What ``module_source`` returns.

    Raises:
        ModuleNotFoundError: The import system refused the lookup; the message names the entry
            point whose closure was being read and the module it could not find.
    """
    try:
        return module_source(module_name=module_name, search_locations=search_locations)
    except ModuleNotFoundError as error:
        what = (
            'cannot find it'
            if module_name == entry_point
            else f'cannot find module {module_name!r}'
        )
        message = f'reading the closure of entry point {entry_point!r}: {what} ({error})'
        raise ModuleNotFoundError(message, name=module_name) from error


def import_closure(
    *,
    entry_points: Iterable[str],
    followed_packages: frozenset[str],
    search_locations: Sequence[str] | None = None,
) -> dict[str, ReachedModule]:
    """Follow what loads with each entry point, through every module of the followed packages.

    Each entry point's parent packages are read too, as Python runs every parent's
    ``__init__`` before the module itself: the outermost first, each deeper one chained after the
    one above it, the outermost after the entry point. A parent with no ``__init__.py`` (a
    namespace package) is left out of the chain. A module outside
    ``followed_packages`` is listed among its importer's ``imports`` but not followed (the
    standard library, third-party packages).

    Args:
        entry_points: The modules to start from.
        followed_packages: The top-level packages whose modules are read and followed.
        search_locations: Where top packages are looked for; None is ``sys.path``.

    Returns:
        Every reached module with a Python source, by name.

    Raises:
        ModuleNotFoundError: An entry point has no Python source (a mistyped name), named in the
            message.
    """
    reached: dict[str, ReachedModule] = {}
    # (module, its importer, the entry point whose closure this is, for error messages)
    pending: list[tuple[str, str | None, str]] = []
    for entry_point in entry_points:
        if (
            _source_of(
                module_name=entry_point, entry_point=entry_point, search_locations=search_locations
            )
            is None
        ):
            message = (
                f'entry point {entry_point!r} has no Python source '
                f'(searched {"sys.path" if search_locations is None else list(search_locations)})'
            )
            raise ModuleNotFoundError(message, name=entry_point)
        pending.append((entry_point, None, entry_point))
        # Loading order: the outermost package first, each deeper one after it
        previous = entry_point
        for parent in sorted(parent_modules(module=entry_point), key=lambda name: name.count('.')):
            # A parent with no source (a namespace package) runs no __init__: it is not in the
            # closure, so the next one links to the nearest ancestor that is
            if (
                _source_of(
                    module_name=parent, entry_point=entry_point, search_locations=search_locations
                )
                is None
            ):
                continue
            pending.append((parent, previous, entry_point))
            previous = parent
    looked_up: set[str] = set()
    while pending:
        module_name, importer, entry_point = pending.pop(0)
        if module_name in looked_up:
            continue
        looked_up.add(module_name)
        found = _source_of(
            module_name=module_name, entry_point=entry_point, search_locations=search_locations
        )
        if found is None:
            continue
        file, is_package = found
        package = module_name if is_package else module_name.rpartition('.')[0]
        imports = tuple(
            module_level_imports(node=ast.parse(file.read_text(encoding='utf-8')), package=package)
        )
        reached[module_name] = ReachedModule(
            name=module_name, file=file, importer=importer, imports=imports
        )
        for imported in imports:
            if imported.partition('.')[0] in followed_packages:
                pending.extend(
                    (name, module_name, entry_point)
                    for name in sorted(parent_modules(module=imported) | {imported})
                )
    return reached


def import_chain(*, closure: dict[str, ReachedModule], module_name: str) -> list[str]:
    """Return how the closure reached a module: from its entry point down to the module.

    Returns:
        The module names, the entry point first.
    """
    chain = [module_name]
    importer = closure[module_name].importer
    while importer is not None:
        chain.append(importer)
        importer = closure[importer].importer
    return chain[::-1]


def _receiver_name(*, node: ast.expr) -> str | None:
    """Return the last name of a call's receiver (``process`` for ``glitchygames.process``).

    Returns:
        The name, or None for a receiver that is not a name or an attribute.
    """
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def starts_a_thread_or_process(*, call: ast.Call) -> str | None:
    """Say whether a call starts a thread or a process, by the rules above.

    Returns:
        The call as written (``threading.Thread``), or None for any other call.
    """
    function = call.func
    if isinstance(function, ast.Name):
        return function.id if function.id in STARTERS_BY_BARE_NAME else None
    if not isinstance(function, ast.Attribute):
        return None
    receiver = _receiver_name(node=function.value)
    starts = (
        function.attr in STARTERS_ON_ANY_RECEIVER
        or (receiver is not None and function.attr in STARTERS_BY_RECEIVER.get(receiver, ()))
        or (receiver == 'os' and function.attr.startswith(OS_STARTER_PREFIXES))
    )
    return f'{receiver}.{function.attr}' if starts else None


def thread_and_process_starts(*, module_name: str, source: str) -> list[StartSite]:
    """List every call in a module's source that starts a thread or a process.

    Returns:
        The sites, in source order.
    """
    sites: list[StartSite] = []

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            inner_scope = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner_scope = (*scope, child.name)
            elif isinstance(child, ast.Call):
                written = starts_a_thread_or_process(call=child)
                if written is not None:
                    sites.append(
                        StartSite(
                            module=module_name,
                            function='.'.join(scope) or MODULE_LEVEL,
                            line=child.lineno,
                            call=written,
                        )
                    )
            visit(child, inner_scope)

    visit(ast.parse(source), ())
    return sites


def catches_everything(handler: ast.ExceptHandler) -> bool:
    """Tell whether a handler catches BaseException: bare, by name, or in a tuple.

    Returns:
        True when it does.

    """
    if handler.type is None:
        return True
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(ast.unparse(name) in {'BaseException', 'builtins.BaseException'} for name in names)


def ends_by_raising_again(handler: ast.ExceptHandler) -> bool:
    """Tell whether a handler's last statement is a bare ``raise`` (or raises the caught name).

    Returns:
        True when it does.

    """
    last = handler.body[-1]
    if not isinstance(last, ast.Raise):
        return False
    return last.exc is None or (
        handler.name is not None
        and isinstance(last.exc, ast.Name)
        and last.exc.id == handler.name
        and last.cause is None
    )


def swallowing_handlers(*, source: str) -> list[int]:
    """Return the lines of handlers and suppressions that can swallow a BaseException.

    Returns:
        Each offending ``except`` or ``suppress`` line, in order.

    """
    lines = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.ExceptHandler)
            and catches_everything(node)
            and not ends_by_raising_again(node)
        ):
            lines.append(node.lineno)
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) in {'contextlib.suppress', 'suppress'}
            and any(ast.unparse(argument) == 'BaseException' for argument in node.args)
        ):
            lines.append(node.lineno)
    return sorted(lines)


# Folders that hold installed packages or tool caches, not the repository's tests
SKIPPED_FOLDERS = frozenset({'.venv', '.nox', '.git', 'node_modules', '.tox'})


def _is_test_file(*, path: Path) -> bool:
    """Return whether a path is a test module or a conftest."""
    return (
        path.name == 'conftest.py'
        or path.name.startswith('test_')
        or path.name.endswith('_test.py')
    )


def repository_test_files(*, project_root: Path) -> list[Path]:
    """Return every test file and conftest of the engine's tests and of each member's tests.

    Moved here from tests/test_stream_redirect_source_guard.py, so the guards over the tests
    (that one and tests/test_unseeded_randomness_guard.py's drawing-test guard) share one walk;
    a plain folder walk, so it reads no workspace and reaches no ``scripts.*``.

    Args:
        project_root: The repository.

    Returns:
        The files, sorted.

    """
    roots = [project_root / 'tests']
    roots.extend(
        folder
        for folder in (project_root / 'src').rglob('tests')
        if folder.is_dir() and not SKIPPED_FOLDERS.intersection(folder.parts)
    )
    return sorted({
        path for root in roots for path in root.rglob('*.py') if _is_test_file(path=path)
    })
