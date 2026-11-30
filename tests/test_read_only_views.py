"""Read-only views (glitchygames.read_only_views) and the guard that engine code never reads one.

A view answers the current engine context's value when read on its class and an object's own
state when read on an instance; writing one raises. ``VIEW_CHECKS`` holds each view's check
that it answers per context (``test_every_view_has_a_check`` fails for a view without one), and
``test_the_engine_never_reads_a_view`` keeps the engine reading its own state (plans/
2026-10-27-engine-context-2-engine-state.md, Task 1).
"""

from __future__ import annotations

import abc
import ast
import functools
import re
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames import events
from glitchygames.engine import GameEngine, current_engine
from glitchygames.engine_context import EngineContext
from glitchygames.fonts import FontManager
from glitchygames.performance import WRITE_INSTEAD as PERFORMANCE_WRITE_INSTEAD
from glitchygames.performance import AdaptiveClamping
from glitchygames.read_only_views import (
    ClassOnlyView,
    ReadOnlyView,
    ReadOnlyViewError,
    ReadOnlyViews,
    ReadOnlyViewsABC,
    ViewBase,
    ViewReadError,
)
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine
from glitchygames.scenes import Scene, SceneManager
from glitchygames.scenes.scene import SCENE_MANAGERS_SLOT
from glitchygames.sources import reset_sources
from glitchygames.sprites import Sprite
from glitchygames.sprites.sprite import sprite_counters
from tests.ast_scanning import PROJECT_ROOT, qualified_name
from tests.benchmarks.test_engine_context_benchmarks import READ_RATIO_LIMITS
from tests.child_scans import scan_in_child
from tests.engine_source import ENGINE_DIRECTORY

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping, Sequence

    from pytest_mock import MockerFixture

# The view descriptors, by the name a class body calls them with
READ_ONLY_VIEW_NAME = 'ReadOnlyView'
CLASS_ONLY_VIEW_NAME = 'ClassOnlyView'
VIEW_DESCRIPTOR_NAMES = frozenset({READ_ONLY_VIEW_NAME, CLASS_ONLY_VIEW_NAME})
# The keywords a view takes its read functions with
VIEW_READ_KEYWORDS = frozenset({'read_current', 'read_own'})
# The mark naming a module's views (answered by its module-level __getattr__)
MODULE_VIEWS_MARK = 'READ_ONLY_MODULE_VIEWS'
MODULE_GETATTR = '__getattr__'
# The module the views are defined in: allowed to name every view
READ_ONLY_VIEWS_SOURCE = PROJECT_ROOT / ENGINE_DIRECTORY / 'read_only_views.py'
STAND_IN_GAME_NAME = 'Read-only views stand-in'
# What make_stand_in_engine's command line gives (its smoke test checks them)
STAND_IN_RESOLUTION = (800, 600)
STAND_IN_TARGET_FPS = 30
# The second engine's --target-fps in a view check (two engines told apart)
SECOND_STAND_IN_TARGET_FPS = 50
# Event types no engine handler maps (pygame refuses types past NUMEVENTS), one per engine in the
# UNIMPLEMENTED_EVENTS check
FIRST_UNIMPLEMENTED_EVENT_TYPE = pygame.NUMEVENTS - 1
SECOND_UNIMPLEMENTED_EVENT_TYPE = pygame.NUMEVENTS - 2
# Each context's game's --font-size in the FontManager.OPTIONS check (two contexts told apart)
FIRST_FONT_SIZE = 14
SECOND_FONT_SIZE = 20

# Every view, as 'GameEngine.OPTIONS' or 'glitchygames.performance.performance_manager', with
# the check that it answers per context: (*, first, second, mocker) -> None
VIEW_CHECKS: dict[str, Callable[..., None]] = {}


class ViewScanError(Exception):
    """A view declaration the scan cannot read (a mark naming what no __getattr__ answers)."""


# What the stand-in class-level view reads (a box, so the test can change it between reads)
SHOWN_BOX: list[int] = [0]


def _current_shown(owner: type) -> int | None:
    return SHOWN_BOX[0] if owner is StandInOwner else None


class StandInOwner(metaclass=ReadOnlyViews):
    """A stand-in owner whose instances keep their own state under lowercase names."""

    SHOWN = ReadOnlyView[int | None, int](
        read_current=_current_shown,
        read_own=lambda owner: owner.shown,
        write_instead='owner.shown',
    )
    kept = ClassOnlyView[int | None](read_current=_current_shown, write_instead='owner.kept')
    plain = 0

    def __init__(self, *, shown: int) -> None:
        """Keep the instance's own state."""
        self.shown = shown

    def keep(self, kept: int | None) -> None:
        """Hold the instance's own ``kept`` (declared here, as an engine declares its game)."""
        self.kept: int | None = kept


class StandInScene(Scene):
    """The game scene of a stand-in engine (the engine never builds it)."""

    NAME = STAND_IN_GAME_NAME
    VERSION = '1.0'


class OtherStandInScene(StandInScene):
    """Another stand-in game scene, so two engines' games can differ."""


def make_stand_in_engine(
    *, mocker: MockerFixture, target_fps: int, scene_class: type[Scene] = StandInScene
) -> GameEngine:
    """Make an engine of a stand-in scene in the current context (registered as its engine).

    The command line is patched as tests/events/test_events_integration.py's
    ``start_engine_with_scene`` gives it (a plain window: GoldenTraceEngine).

    Args:
        mocker: pytest-mock's fixture.
        target_fps: The engine's --target-fps.
        scene_class: The engine's game (StandInScene unless given).

    Returns:
        The engine, constructed (not started).

    """
    mocker.patch.object(
        sys,
        'argv',
        [
            'test_read_only_views',
            '--windowed',
            '--resolution',
            'x'.join(str(length) for length in STAND_IN_RESOLUTION),
            '--log-level',
            'warning',
            '--target-fps',
            str(target_fps),
        ],
    )
    return GoldenTraceEngine(game=scene_class)


# --- The scan: where views are declared, and where engine code reads them ---


@dataclass
class ScannedClass:
    """A class as the scan sees it: its base classes' names and the views its body declares."""

    base_names: set[str] = field(default_factory=set[str])
    # View name -> READ_ONLY_VIEW_NAME or CLASS_ONLY_VIEW_NAME
    view_kinds: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class ScannedFile:
    """What one file declares: its classes, its module views and the definitions allowed."""

    module_name: str
    tree: ast.Module
    classes: dict[str, ScannedClass]
    module_views: frozenset[str]
    # The statements that define views: reading a view's name inside them is allowed
    definitions: list[ast.stmt]


def engine_source_files() -> list[Path]:
    """Return every Python file of the engine's source.

    Returns:
        The files, sorted.

    """
    return sorted((PROJECT_ROOT / ENGINE_DIRECTORY).rglob('*.py'))


def module_name_of_file(*, source_path: Path) -> str:
    """Return the module a file is imported as: its packages are the directories above it.

    Args:
        source_path: A Python file.

    Returns:
        The dotted name (a package's ``__init__.py`` is the package; a file in a directory
        that is not a package is a top-level module).

    """
    parts = [] if source_path.stem == '__init__' else [source_path.stem]
    directory = source_path.parent
    while (directory / '__init__.py').exists():
        parts.insert(0, directory.name)
        directory = directory.parent
    return '.'.join(parts)


def view_descriptor_kind(value: ast.expr | None) -> str | None:
    """Return which view a class-body value makes (``ReadOnlyView[...](...)`` or not), else None.

    Args:
        value: The assigned value.

    Returns:
        READ_ONLY_VIEW_NAME, CLASS_ONLY_VIEW_NAME or None.

    """
    if not isinstance(value, ast.Call):
        return None
    called = value.func.value if isinstance(value.func, ast.Subscript) else value.func
    if isinstance(called, ast.Name):
        name = called.id
    elif isinstance(called, ast.Attribute):
        name = called.attr
    else:
        return None
    return name if name in VIEW_DESCRIPTOR_NAMES else None


def assigned_name_and_value(statement: ast.stmt) -> tuple[str, ast.expr | None] | None:
    """Return the name and value of ``NAME = value`` or ``NAME: type = value``, else None.

    Args:
        statement: A statement.

    Returns:
        The name and value, or None for any other statement.

    """
    if (
        isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
    ):
        return statement.targets[0].id, statement.value
    if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
        return statement.target.id, statement.value
    return None


def base_class_names(class_definition: ast.ClassDef) -> set[str]:
    """Return the names of a class's bases (``events.EventManager`` -> ``EventManager``).

    Args:
        class_definition: The class.

    Returns:
        The names.

    """
    names: set[str] = set()
    for base in class_definition.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def marked_module_views(*, tree: ast.Module, source_path: Path) -> list[ast.stmt]:
    """Return the module's view mark and ``__getattr__`` when it marks views, else nothing.

    Args:
        tree: The parsed module.
        source_path: Its file, for the errors.

    Returns:
        ``[mark, __getattr__]``, or ``[]`` for a module without the mark.

    Raises:
        ViewScanError: If the mark is not a ``frozenset({...})`` of string literals, the module
            has no module-level ``__getattr__``, the ``__getattr__`` takes no positional name
            parameter, or it never compares its argument with a marked name.

    """
    marks = [
        statement
        for statement in tree.body
        if (assigned := assigned_name_and_value(statement)) is not None
        and assigned[0] == MODULE_VIEWS_MARK
    ]
    if not marks:
        return []
    (mark,) = marks
    marked_names = marked_view_names(mark=mark, source_path=source_path)
    getattr_definitions = [
        statement
        for statement in tree.body
        if isinstance(statement, ast.FunctionDef) and statement.name == MODULE_GETATTR
    ]
    if not getattr_definitions:
        message = f'{source_path}: {MODULE_VIEWS_MARK} without a module-level {MODULE_GETATTR}'
        raise ViewScanError(message)
    (getattr_definition,) = getattr_definitions
    positional_parameters = [*getattr_definition.args.posonlyargs, *getattr_definition.args.args]
    if not positional_parameters:
        message = (
            f'{source_path}:{getattr_definition.lineno}: {MODULE_GETATTR} takes no positional '
            'name parameter, so the scan cannot see which names it answers'
        )
        raise ViewScanError(message)
    unanswered = marked_names - compared_names(
        function=getattr_definition, argument=positional_parameters[0].arg
    )
    if unanswered:
        message = (
            f'{source_path}:{mark.lineno}: {MODULE_VIEWS_MARK} marks {sorted(unanswered)}, '
            f'which {MODULE_GETATTR} never compares its argument with'
        )
        raise ViewScanError(message)
    return [mark, getattr_definition]


def marked_view_names(*, mark: ast.stmt, source_path: Path) -> frozenset[str]:
    """Return the names a ``READ_ONLY_MODULE_VIEWS = frozenset({...})`` mark lists.

    Args:
        mark: The mark's assignment.
        source_path: Its file, for the error.

    Returns:
        The names.

    Raises:
        ViewScanError: If the value is not ``frozenset({...})`` of string literals.

    """
    assigned = assigned_name_and_value(mark)
    value = None if assigned is None else assigned[1]
    elements = (
        value.args[0].elts
        if isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == 'frozenset'
        and len(value.args) == 1
        and isinstance(value.args[0], ast.Set)
        else None
    )
    names = [
        element.value
        for element in elements or []
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    ]
    if elements is None or len(names) != len(elements):
        message = (
            f'{source_path}:{mark.lineno}: {MODULE_VIEWS_MARK} must be frozenset({{...}}) of '
            'string literals'
        )
        raise ViewScanError(message)
    return frozenset(names)


def compared_names(*, function: ast.FunctionDef, argument: str) -> frozenset[str]:
    """Return the strings a function compares its argument with (``==`` or ``in``).

    Args:
        function: A module ``__getattr__(name)``.
        argument: Its parameter's name (``name``).

    Returns:
        The strings.

    """
    names: set[str] = set()
    for node in ast.walk(function):
        if not (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == argument
        ):
            continue
        for operator, comparator in zip(node.ops, node.comparators, strict=True):
            if isinstance(operator, ast.Eq):
                candidates = [comparator]
            elif isinstance(operator, ast.In) and isinstance(
                comparator, (ast.Tuple, ast.List, ast.Set)
            ):
                candidates = comparator.elts
            else:
                continue
            names.update(
                candidate.value
                for candidate in candidates
                if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str)
            )
    return frozenset(names)


@pytest.fixture(autouse=True, scope='module')
def parsed_files_freed_after_this_file() -> Iterator[None]:
    """Let go of every parsed file when this file's tests are done.

    ``scanned_file`` keeps each file's syntax tree. The engine's (about 100 MiB in all, which kept
    for the rest of a serial run pushed CircleCI's 2 GB Linux job past its memory limit on
    2026-11-17) are parsed only in the child processes the guards' scans run in
    (tests/child_scans.py); here the cache holds the planted files of this file's tests.
    """
    yield
    scanned_file.cache_clear()


@functools.cache
def scanned_file(source_path: Path) -> ScannedFile:
    """Return what a file declares (each file is parsed once while its tests run).

    The cache is emptied after this file's tests (``parsed_files_freed_after_this_file``); a
    scan's child process (tests/child_scans.py) ends with its own.

    Args:
        source_path: A Python file.

    Returns:
        Its classes, module views and view definitions.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'))
    classes: dict[str, ScannedClass] = {}
    definitions: list[ast.stmt] = []
    helper_names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        scanned_class = classes.setdefault(node.name, ScannedClass())
        scanned_class.base_names |= base_class_names(node)
        for statement in node.body:
            assigned = assigned_name_and_value(statement)
            kind = None if assigned is None else view_descriptor_kind(assigned[1])
            if assigned is None or kind is None:
                continue
            scanned_class.view_kinds[assigned[0]] = kind
            definitions.append(statement)
            assert isinstance(assigned[1], ast.Call)
            helper_names.update(
                keyword.value.id
                for keyword in assigned[1].keywords
                if keyword.arg in VIEW_READ_KEYWORDS and isinstance(keyword.value, ast.Name)
            )
    # The helpers passed to a view as its read functions
    definitions.extend(
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in helper_names
    )
    module_view_definitions = marked_module_views(tree=tree, source_path=source_path)
    definitions.extend(module_view_definitions)
    module_views = (
        marked_view_names(mark=module_view_definitions[0], source_path=source_path)
        if module_view_definitions
        else frozenset[str]()
    )
    return ScannedFile(
        module_name=module_name_of_file(source_path=source_path),
        tree=tree,
        classes=classes,
        module_views=module_views,
        definitions=definitions,
    )


def declared_views(*, source_paths: Sequence[Path]) -> dict[str, frozenset[str]]:
    """Return every view the files declare, by owner.

    A class view is a class-body ``NAME = ReadOnlyView[...](...)`` or ``ClassOnlyView`` (owner:
    the class's name). A module view is a name its module lists in ``READ_ONLY_MODULE_VIEWS``,
    answered by its module-level ``__getattr__`` (owner: the module's dotted name); a module
    ``__getattr__`` without the mark (a lazy import, as glitchygames.audio's) is never a view.

    Args:
        source_paths: The Python files.

    Returns:
        Owner -> its view names.

    """
    views: dict[str, set[str]] = {}
    for source_path in source_paths:
        scanned = scanned_file(source_path)
        for class_name, scanned_class in scanned.classes.items():
            if scanned_class.view_kinds:
                views.setdefault(class_name, set()).update(scanned_class.view_kinds)
        if scanned.module_views:
            views.setdefault(scanned.module_name, set()).update(scanned.module_views)
    return {owner: frozenset(names) for owner, names in views.items()}


def merged_classes(*, source_paths: Sequence[Path]) -> dict[str, ScannedClass]:
    """Return the classes the files declare, by name (same-named classes merged).

    Args:
        source_paths: The Python files.

    Returns:
        Class name -> its bases and views.

    """
    classes: dict[str, ScannedClass] = {}
    for source_path in source_paths:
        for class_name, scanned_class in scanned_file(source_path).classes.items():
            merged = classes.setdefault(class_name, ScannedClass())
            merged.base_names |= scanned_class.base_names
            merged.view_kinds |= scanned_class.view_kinds
    return classes


def class_and_ancestors(*, class_name: str, classes: Mapping[str, ScannedClass]) -> set[str]:
    """Return a class's name and its ancestors' names, followed by name through the classes.

    Args:
        class_name: The class.
        classes: Every class the scan knows, by name.

    Returns:
        The names.

    """
    found: set[str] = set()
    waiting = [class_name]
    while waiting:
        name = waiting.pop()
        if name in found:
            continue
        found.add(name)
        if name in classes:
            waiting.extend(classes[name].base_names)
    return found


def names_owned_through(
    *,
    class_name: str,
    classes: Mapping[str, ScannedClass],
    class_owners: Mapping[str, Collection[str]],
) -> set[str]:
    """Return the view names a class or any of its ancestors owns.

    Args:
        class_name: The class.
        classes: Every class the scan knows, by name.
        class_owners: Each owning class's view names.

    Returns:
        The names.

    """
    return {
        name
        for ancestor in class_and_ancestors(class_name=class_name, classes=classes)
        for name in class_owners.get(ancestor, frozenset())
    }


def import_bindings_of(*, tree: ast.Module, module_name: str, is_package: bool) -> dict[str, str]:
    """Map each local name an import binds to the qualified name it refers to.

    Relative imports are resolved from the file's own module.

    Args:
        tree: The parsed module.
        module_name: Its dotted name.
        is_package: Whether it is a package's ``__init__.py``.

    Returns:
        Local name -> qualified name.

    """
    bindings: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is None:
                    top_level_name = alias.name.split('.')[0]
                    bindings[top_level_name] = top_level_name
                else:
                    bindings[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            imported_from = absolute_import_module(
                node=node, module_name=module_name, is_package=is_package
            )
            for alias in node.names:
                bindings[alias.asname or alias.name] = f'{imported_from}.{alias.name}'
    return bindings


def absolute_import_module(*, node: ast.ImportFrom, module_name: str, is_package: bool) -> str:
    """Return the module a ``from ... import`` imports from, relative imports resolved.

    Args:
        node: The import.
        module_name: The importing file's dotted name.
        is_package: Whether the importing file is a package's ``__init__.py``.

    Returns:
        The absolute dotted name.

    """
    if node.level == 0:
        return node.module or ''
    package_parts = module_name.split('.') if is_package else module_name.split('.')[:-1]
    base_parts = package_parts[: len(package_parts) - (node.level - 1)]
    return '.'.join([*base_parts, *([node.module] if node.module else [])])


def nodes_outside(*, tree: ast.AST, excluded: Sequence[ast.stmt]) -> Iterator[ast.AST]:
    """Yield every node of the tree except those inside the excluded statements.

    Args:
        tree: The parsed module.
        excluded: The statements skipped, with everything inside them.

    Yields:
        Each node, parents before children.

    """
    excluded_ids = {id(statement) for statement in excluded}
    waiting: list[ast.AST] = [tree]
    while waiting:
        node = waiting.pop()
        if id(node) in excluded_ids:
            continue
        yield node
        waiting.extend(ast.iter_child_nodes(node))


def enclosing_class_names(*, tree: ast.Module) -> dict[int, str]:
    """Map each node inside a class to the innermost enclosing class's name, by ``id``.

    Args:
        tree: The parsed module.

    Returns:
        ``id(node)`` -> the name of the innermost class whose body holds it.

    """
    enclosing: dict[int, str] = {}
    # ast.walk is breadth first: an outer class is visited before the classes inside it, so an
    # inner class's name replaces the outer one's for the nodes it holds
    for class_definition in ast.walk(tree):
        if isinstance(class_definition, ast.ClassDef):
            for node in ast.walk(class_definition):
                enclosing[id(node)] = class_definition.name
    return enclosing


def names_its_own_class(receiver: ast.expr) -> bool:
    """Return whether a receiver names the class its method is defined in.

    ``cls`` (a classmethod's class), ``type(self)`` and ``self.__class__``.

    Args:
        receiver: The expression an attribute is read from.

    Returns:
        Whether it is one of those.

    """
    if isinstance(receiver, ast.Name):
        return receiver.id == 'cls'
    if isinstance(receiver, ast.Call):
        return (
            isinstance(receiver.func, ast.Name)
            and receiver.func.id == 'type'
            and not receiver.keywords
            and len(receiver.args) == 1
            and isinstance(receiver.args[0], ast.Name)
            and receiver.args[0].id == 'self'
        )
    return (
        isinstance(receiver, ast.Attribute)
        and receiver.attr == '__class__'
        and isinstance(receiver.value, ast.Name)
        and receiver.value.id == 'self'
    )


def engine_view_reads(
    *,
    source_path: Path,
    views: Mapping[str, frozenset[str]],
    classes: Mapping[str, ScannedClass],
) -> list[str]:
    """Return ``'<line>: <read>'`` for each read of a view in a file.

    A read is an attribute load ``<Name>.<view>`` of an owner class or a subclass (resolved by
    name through ``classes``: the engine's, for the engine's own scan); an attribute load
    ``.<view>`` through ``cls``, ``type(self)`` or ``self.__class__`` inside an owner class or a
    subclass (a ``ClassOnlyView`` included); an attribute load ``.<view>`` of a
    ``ReadOnlyView``'s name on any other receiver (``self``, ``manager``, ``self.game``), except
    a bare capitalized name of a class that owns no view of that name; or an import or attribute
    load of a module view. The view definitions (read_only_views.py, the class-body
    assignments, the helpers passed to them, the marked module ``__getattr__`` and its mark)
    are allowed. An unrelated attribute named like a ``ReadOnlyView`` is reported: rename it.

    Args:
        source_path: A Python file.
        views: Owner -> its view names (``declared_views``).
        classes: The classes owners and subclasses are resolved through (``merged_classes`` of
            every scanned file, the file's own among them). Passed in, not merged here, so a
            planted file's test parses no engine file (each parse pins this process's memory:
            tests/child_scans.py).

    Returns:
        The reads, by line.

    """
    if source_path == READ_ONLY_VIEWS_SOURCE:
        return []
    scanned = scanned_file(source_path)
    class_owners = {owner: names for owner, names in views.items() if owner in classes}
    read_only_view_names = {
        name
        for owner, names in class_owners.items()
        for name in names
        if classes[owner].view_kinds.get(name) == READ_ONLY_VIEW_NAME
    }
    module_views = {
        f'{owner}.{name}'
        for owner, names in views.items()
        if owner not in class_owners
        for name in names
    }
    bindings = import_bindings_of(
        tree=scanned.tree,
        module_name=scanned.module_name,
        is_package=source_path.stem == '__init__',
    )
    enclosing = enclosing_class_names(tree=scanned.tree)
    reads: list[tuple[int, str]] = []
    for node in nodes_outside(tree=scanned.tree, excluded=scanned.definitions):
        if isinstance(node, ast.ImportFrom):
            imported_from = absolute_import_module(
                node=node,
                module_name=scanned.module_name,
                is_package=source_path.stem == '__init__',
            )
            reads.extend(
                (node.lineno, f'{imported_from}.{alias.name}')
                for alias in node.names
                if f'{imported_from}.{alias.name}' in module_views
            )
            continue
        if not (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)):
            continue
        if qualified_name(node=node, bindings=bindings, watched_modules=frozenset()) in (
            module_views
        ):
            reads.append((node.lineno, ast.unparse(node)))
            continue
        receiver = node.value
        if isinstance(receiver, ast.Name) and receiver.id[:1].isupper():
            owned_names = names_owned_through(
                class_name=receiver.id, classes=classes, class_owners=class_owners
            )
            is_read = node.attr in owned_names
        elif names_its_own_class(receiver) and id(node) in enclosing:
            owned_names = names_owned_through(
                class_name=enclosing[id(node)], classes=classes, class_owners=class_owners
            )
            is_read = node.attr in owned_names or node.attr in read_only_view_names
        else:
            is_read = node.attr in read_only_view_names
        if is_read:
            reads.append((node.lineno, ast.unparse(node)))
    return [f'{line}: {read}' for line, read in sorted(reads)]


# --- The views' mechanism ---


def test_a_class_read_answers_the_current_value_on_every_access():
    """A view stores nothing: each class read runs read_current again."""
    SHOWN_BOX[0] = 1
    first_read = StandInOwner.SHOWN
    SHOWN_BOX[0] = 2

    assert (first_read, StandInOwner.SHOWN, StandInOwner.kept) == (1, 2, 2)


def test_an_instance_read_answers_the_instances_own_state():
    """An instance reads its own state; without its own kept, a ClassOnlyView answers None."""
    owner = StandInOwner(shown=7)
    no_own_kept = owner.kept
    owner.keep(5)

    assert (owner.SHOWN, no_own_kept, owner.kept) == (7, None, 5)


def test_writing_a_view_raises_and_names_where_to_write(mocker):
    """Set, delete and patch, on the class and an instance, each raise with the view's message."""
    owner = StandInOwner(shown=7)
    message = 'StandInOwner.SHOWN is a read-only view of the current game; write owner.shown'
    for write in (
        lambda: setattr(StandInOwner, 'SHOWN', 3),
        lambda: setattr(owner, 'SHOWN', 3),
        lambda: delattr(StandInOwner, 'SHOWN'),
        lambda: delattr(owner, 'SHOWN'),
        lambda: mocker.patch.object(StandInOwner, 'SHOWN', 3),
    ):
        with pytest.raises(ReadOnlyViewError, match=re.escape(message)):
            write()
    with pytest.raises(ReadOnlyViewError, match=re.escape('write owner.kept')):
        # The write the view must refuse (a ty suppression, the owner's yes for refused writes)
        StandInOwner.kept = 3  # ty: ignore[invalid-assignment]


def test_the_metaclass_lets_every_other_class_attribute_be_written():
    """Only a view's name is refused."""
    StandInOwner.plain = 1
    del StandInOwner.plain

    assert not hasattr(StandInOwner, 'plain')


def test_a_read_that_fails_is_never_mistaken_for_a_missing_attribute():
    """An AttributeError a read raises becomes ViewReadError, which no __getattr__ swallows.

    Python calls an instance's __getattr__ when a descriptor's __get__ raises AttributeError:
    unwrapped, the read's failure would quietly answer the fallback (GameEngine.__getattr__,
    ResourceManager.__getattr__). Any other error propagates unchanged.
    """
    missing_attribute_answer = object()
    original_errors: list[AttributeError] = []

    def failing_read(_read_through: object) -> int:
        original_errors.append(AttributeError('never_set'))
        raise original_errors[-1]

    class Broken(metaclass=ReadOnlyViews):
        SHOWN = ReadOnlyView[int, int](
            read_current=lambda _owner: {}['missing'],
            read_own=failing_read,
            write_instead='nowhere',
        )
        kept = ClassOnlyView[int | None](read_current=failing_read, write_instead='nowhere')

        def __getattr__(self, name: str) -> object:
            """Answer every missing attribute, as GameEngine.__getattr__ answers some."""
            del name
            return missing_attribute_answer

    broken = Broken()
    with pytest.raises(ViewReadError) as instance_read:
        _ = broken.SHOWN
    with pytest.raises(ViewReadError) as class_read:
        _ = Broken.kept
    with pytest.raises(KeyError):
        _ = Broken.SHOWN

    assert broken.anything_missing is missing_attribute_answer
    assert instance_read.value.__cause__ is original_errors[0]
    assert class_read.value.__cause__ is original_errors[1]


def test_an_abc_class_takes_the_abc_views_metaclass():
    """An abc.ABC class gets views through ReadOnlyViewsABC."""

    class AbstractOwner(abc.ABC, metaclass=ReadOnlyViewsABC):
        SHOWN = ReadOnlyView[int | None, int](
            read_current=_current_shown, read_own=lambda _owner: 0, write_instead='nowhere'
        )

    assert AbstractOwner.SHOWN is None
    with pytest.raises(ReadOnlyViewError):
        # The write the view must refuse (a ty suppression, the owner's yes for refused writes)
        AbstractOwner.SHOWN = 1  # ty: ignore[invalid-assignment]


# --- The guards ---


def scanned_paths(*, source_paths: list[str] | None) -> list[Path]:
    """Return the files a guard's scan reads: the ones named, or the engine's.

    Args:
        source_paths: The Python files, as strings (a scan's JSON argument); None for the engine's.

    Returns:
        The files.

    """
    if source_paths is None:
        return engine_source_files()
    return [Path(source_path) for source_path in source_paths]


def view_names_declared(*, source_paths: list[str] | None = None) -> list[str]:
    """Return ``'<owner>.<name>'`` for each view the files declare (``declared_views``).

    A scan run in a child process (tests/child_scans.py), so its syntax trees never pin this
    process's memory: it takes and returns JSON.

    Args:
        source_paths: The Python files, as strings; None for the engine's.

    Returns:
        The views, sorted.

    """
    declared = declared_views(source_paths=scanned_paths(source_paths=source_paths))
    return sorted(f'{owner}.{name}' for owner, names in declared.items() for name in names)


def view_reads_found(*, source_paths: list[str] | None = None) -> dict[str, list[str]]:
    """Return each file's reads of the views the files declare (``engine_view_reads``).

    A scan run in a child process (tests/child_scans.py), so its syntax trees never pin this
    process's memory: it takes and returns JSON.

    Args:
        source_paths: The Python files, as strings; None for the engine's.

    Returns:
        The file (as a string) -> its reads, for each file with any.

    """
    paths = scanned_paths(source_paths=source_paths)
    views = declared_views(source_paths=paths)
    classes = merged_classes(source_paths=paths)
    return {
        str(path): found
        for path in paths
        if (found := engine_view_reads(source_path=path, views=views, classes=classes))
    }


def test_every_view_has_a_check():
    """A view added without a check here fails (each view answers per context)."""
    assert scan_in_child(scan=view_names_declared) == sorted(VIEW_CHECKS)


def test_the_engine_never_reads_a_view():
    """Engine code reads its own state (self.options, slots), never a view (the hot paths)."""
    assert scan_in_child(scan=view_reads_found) == {}


# A module declaring views: an owner class, a marked module view and a class owning none, then
# reads of each (the reads: lines 30-33 and 41; the definitions name views too, which is allowed)
PLANTED_VIEWS = """\
from glitchygames.read_only_views import ClassOnlyView, ReadOnlyView, ReadOnlyViews

READ_ONLY_MODULE_VIEWS = frozenset({'manager'})


def _current_options(owner):
    return owner.OPTIONS


class Owner(metaclass=ReadOnlyViews):
    OPTIONS = ReadOnlyView[dict | None, dict](
        read_current=_current_options, read_own=lambda owner: owner.options, write_instead='x'
    )
    game = ClassOnlyView[object](read_current=lambda owner: Owner.game, write_instead='x')


class Other:
    OPTIONS = {}


def __getattr__(name):
    if name == 'manager':
        return Owner.OPTIONS
    raise AttributeError(name)


def reads(owner, self):
    from lazy import Helper
    return (
        Owner.OPTIONS,
        owner.OPTIONS,
        self.game.OPTIONS,
        Owner.game,
        owner.game,
        Other.OPTIONS,
        Helper,
    )


def imports():
    from planted import manager
    return manager
"""

# A lazy import through a module __getattr__ (PEP 562, as glitchygames.audio's VoiceAssistant):
# no mark, so never a view
PLANTED_LAZY_IMPORT = """\
def __getattr__(name):
    if name == 'Helper':
        from planted import Other
        return Other
    raise AttributeError(name)
"""


def test_the_view_read_scan_finds_class_instance_and_module_reads(tmp_path):
    """Five reads; not the definitions, an instance's own attribute or a class owning none."""
    planted_path = tmp_path / 'planted.py'
    planted_path.write_text(PLANTED_VIEWS, encoding='utf-8')
    lazy_path = tmp_path / 'lazy.py'
    lazy_path.write_text(PLANTED_LAZY_IMPORT, encoding='utf-8')
    views = declared_views(source_paths=[planted_path, lazy_path])
    classes = merged_classes(source_paths=[planted_path, lazy_path])

    assert views == {'Owner': frozenset({'OPTIONS', 'game'}), 'planted': frozenset({'manager'})}
    assert engine_view_reads(source_path=planted_path, views=views, classes=classes) == [
        '30: Owner.OPTIONS',
        '31: owner.OPTIONS',
        '32: self.game.OPTIONS',
        '33: Owner.game',
        '41: planted.manager',
    ]
    assert engine_view_reads(source_path=lazy_path, views=views, classes=classes) == []


# Appended to PLANTED_VIEWS: a subclass of the owner, read through the subclass, and the module
# view read as an attribute of the imported module (line 52)
PLANTED_SUBCLASS_READS = """\

import planted


class Derived(Owner):
    pass


def subclass_reads():
    return Derived.game, planted.manager
"""


def test_the_view_read_scan_follows_subclasses_and_module_attributes(tmp_path):
    """A subclass of an owner reads the owner's views; so does module.view."""
    planted_path = tmp_path / 'planted.py'
    planted_path.write_text(PLANTED_VIEWS + PLANTED_SUBCLASS_READS, encoding='utf-8')
    views = declared_views(source_paths=[planted_path])
    classes = merged_classes(source_paths=[planted_path])

    assert engine_view_reads(source_path=planted_path, views=views, classes=classes)[-2:] == [
        '52: Derived.game',
        '52: planted.manager',
    ]


# Appended to PLANTED_VIEWS: reads through the class a method is defined in (lines 47, 50 and 54:
# the innermost class, so Inner's type(self).game is no read; type(self).OPTIONS is, as a
# ReadOnlyView's name on any receiver), and the same reads in a class owning no view (none
# reported) and outside any class (only the ReadOnlyView's name, line 66)
PLANTED_OWN_CLASS_READS = """\

class Derived(Owner):
    @classmethod
    def class_reads(cls):
        return cls.game, cls.OPTIONS

    def instance_reads(self):
        return type(self).game, self.__class__.game, self.game

    class Inner:
        def inner_reads(self):
            return type(self).game, type(self).OPTIONS


class Unowned:
    game = None

    @classmethod
    def class_reads(cls):
        return cls.game, type(cls).game


def outside_any_class(cls, self):
    return cls.game, type(self).game, cls.OPTIONS
"""


def test_the_view_read_scan_finds_reads_through_the_methods_own_class(tmp_path):
    """cls, type(self) and self.__class__ inside an owner or subclass read its class-only views."""
    planted_path = tmp_path / 'planted.py'
    planted_path.write_text(PLANTED_VIEWS + PLANTED_OWN_CLASS_READS, encoding='utf-8')
    views = declared_views(source_paths=[planted_path])
    classes = merged_classes(source_paths=[planted_path])

    assert engine_view_reads(source_path=planted_path, views=views, classes=classes)[5:] == [
        '47: cls.OPTIONS',
        '47: cls.game',
        '50: self.__class__.game',
        '50: type(self).game',
        '54: type(self).OPTIONS',
        '66: cls.OPTIONS',
    ]


def test_the_scans_find_the_same_views_and_reads_in_a_child_process(tmp_path):
    """No finding is lost in the child: each guard's scan answers there what it answers here."""
    planted_path = tmp_path / 'planted.py'
    planted_path.write_text(
        PLANTED_VIEWS + PLANTED_SUBCLASS_READS + PLANTED_OWN_CLASS_READS, encoding='utf-8'
    )
    lazy_path = tmp_path / 'lazy.py'
    lazy_path.write_text(PLANTED_LAZY_IMPORT, encoding='utf-8')
    arguments = {'source_paths': [str(planted_path), str(lazy_path)]}

    in_this_process = (view_names_declared(**arguments), view_reads_found(**arguments))
    in_a_child = (
        scan_in_child(scan=view_names_declared, arguments=arguments),
        scan_in_child(scan=view_reads_found, arguments=arguments),
    )

    assert in_a_child == in_this_process
    assert in_this_process[0] == ['Owner.OPTIONS', 'Owner.game', 'planted.manager']
    assert list(in_this_process[1]) == [str(planted_path)]


def test_a_marked_name_the_module_getattr_never_answers_is_a_scan_error(tmp_path):
    """A mark must name only what the module __getattr__ answers."""
    planted_path = tmp_path / 'marked.py'
    planted_path.write_text(
        PLANTED_VIEWS.replace("frozenset({'manager'})", "frozenset({'manager', 'missing'})"),
        encoding='utf-8',
    )

    with pytest.raises(ViewScanError, match=re.escape("marks ['missing']")):
        declared_views(source_paths=[planted_path])


def test_a_mark_of_anything_but_string_literals_is_a_scan_error(tmp_path):
    """A mark names its views by string literals only."""
    planted_path = tmp_path / 'marked.py'
    planted_path.write_text(
        PLANTED_VIEWS.replace("frozenset({'manager'})", 'frozenset({MANAGER_NAME})'),
        encoding='utf-8',
    )

    with pytest.raises(ViewScanError, match=re.escape('of string literals')):
        declared_views(source_paths=[planted_path])


def test_a_mark_in_a_module_without_a_getattr_is_a_scan_error(tmp_path):
    """A mark names what the module __getattr__ answers: without one it names nothing."""
    planted_path = tmp_path / 'marked.py'
    planted_path.write_text(
        PLANTED_VIEWS.replace('def __getattr__(name):', 'def answer(name):'), encoding='utf-8'
    )

    with pytest.raises(ViewScanError, match=re.escape('without a module-level __getattr__')):
        declared_views(source_paths=[planted_path])


def test_a_marked_getattr_without_a_name_parameter_is_a_scan_error(tmp_path):
    """A __getattr__(*args) hides which names it answers: refused, never an IndexError."""
    planted_path = tmp_path / 'marked.py'
    planted_path.write_text(
        PLANTED_VIEWS.replace('def __getattr__(name):', 'def __getattr__(*names):'),
        encoding='utf-8',
    )

    with pytest.raises(ViewScanError, match=re.escape('takes no positional name parameter')):
        declared_views(source_paths=[planted_path])


def test_a_stand_in_engine_is_made_and_current_in_its_context(mocker):
    """make_stand_in_engine (the view checks' engine): a real engine, current where it is made."""
    context = EngineContext(name='stand-in')
    with context.active():
        engine = make_stand_in_engine(mocker=mocker, target_fps=STAND_IN_TARGET_FPS)
        answer = current_engine()
        manager = SceneManager()
        reset_sources()

    assert isinstance(engine, GoldenTraceEngine)
    assert answer is engine
    assert engine.fps == STAND_IN_TARGET_FPS
    assert engine.scene_manager is manager
    assert engine.screen.get_size() == STAND_IN_RESOLUTION


# --- Each view answers per context (VIEW_CHECKS) ---


def check_event_handlers_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.EVENT_HANDLERS: each context's engine's own map (audit C10).

    Read on the class, the current context's engine's ``event_handlers`` (``None`` where no
    engine runs); on an engine, its own. Writing it raises, naming ``engine.event_handlers``.
    """
    engines: list[GameEngine] = []
    class_reads_answer_their_engine: list[bool] = []
    instance_reads_answer_their_engine: list[bool] = []
    for context, target_fps in (
        (first, STAND_IN_TARGET_FPS),
        (second, SECOND_STAND_IN_TARGET_FPS),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engines.append(engine)
            class_reads_answer_their_engine.append(
                GameEngine.EVENT_HANDLERS is engine.event_handlers
            )
            instance_reads_answer_their_engine.append(
                engine.EVENT_HANDLERS is engine.event_handlers
            )
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.EVENT_HANDLERS

    assert class_reads_answer_their_engine == [True, True]
    assert instance_reads_answer_their_engine == [True, True]
    assert engines[0].event_handlers is not engines[1].event_handlers
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.event_handlers")
    for write in (
        lambda: setattr(GameEngine, 'EVENT_HANDLERS', {}),
        lambda: setattr(engines[0], 'EVENT_HANDLERS', {}),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.EVENT_HANDLERS'] = check_event_handlers_view


def check_engine_options_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.OPTIONS: each context's engine's own options (audit C8).

    Read on the class, the current context's engine's ``options`` (``None`` where no engine
    runs); on an engine, its own. Writing or patching it raises, naming ``engine.options``.
    """
    engines: list[GameEngine] = []
    class_reads_answer_their_engine: list[bool] = []
    instance_reads_answer_their_engine: list[bool] = []
    for context, target_fps in (
        (first, STAND_IN_TARGET_FPS),
        (second, SECOND_STAND_IN_TARGET_FPS),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engines.append(engine)
            class_reads_answer_their_engine.append(GameEngine.OPTIONS is engine.options)
            instance_reads_answer_their_engine.append(engine.OPTIONS is engine.options)
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.OPTIONS

    assert class_reads_answer_their_engine == [True, True]
    assert instance_reads_answer_their_engine == [True, True]
    assert engines[0].options is not engines[1].options
    assert [engine.options['target_fps'] for engine in engines] == [
        STAND_IN_TARGET_FPS,
        SECOND_STAND_IN_TARGET_FPS,
    ]
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.options")
    for write in (
        lambda: setattr(GameEngine, 'OPTIONS', {}),
        lambda: setattr(engines[0], 'OPTIONS', {}),
        lambda: mocker.patch.object(GameEngine, 'OPTIONS', {}),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.OPTIONS'] = check_engine_options_view


def check_engine_game_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.game: each context's engine's own game (audit C9).

    A class-only view: read on the class, the current context's engine's ``game`` (``None``
    where no engine runs); an engine's ``game`` is its own attribute, its scene class before and
    after the scene is built (the scene is ``running_game.instance``: the owner, 2026-10-29).
    Writing it on the class raises, naming ``engine.game``. The two engines run different scene
    classes, so their games differ; the second installs its game, which leaves ``game`` the class.
    """
    engines: list[GameEngine] = []
    class_reads: list[object] = []
    for context, target_fps, scene_class in (
        (first, STAND_IN_TARGET_FPS, StandInScene),
        (second, SECOND_STAND_IN_TARGET_FPS, OtherStandInScene),
    ):
        with context.active():
            engine = make_stand_in_engine(
                mocker=mocker, target_fps=target_fps, scene_class=scene_class
            )
            if context is second:
                assert isinstance(engine, GoldenTraceEngine)
                engine.install_game(scene_class=OtherStandInScene)
            engines.append(engine)
            class_reads.append(GameEngine.game)
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.game

    assert engines[0].game is StandInScene
    assert engines[1].game is OtherStandInScene
    assert isinstance(engines[1].running_game.instance, OtherStandInScene)
    assert engines[0].running_game.instance is None
    assert class_reads == [engines[0].game, engines[1].game]
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.game")
    for write in (
        lambda: setattr(GameEngine, 'game', StandInScene),
        lambda: mocker.patch.object(GameEngine, 'game', StandInScene),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.game'] = check_engine_game_view


def check_last_event_miss_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.LAST_EVENT_MISS: each context's engine's own last missed handler (audit C11).

    Read on the class, the current context's engine's ``last_event_miss`` (``None`` where no
    engine runs); on an engine, its own. Writing it raises, naming ``engine.last_event_miss``.
    """
    engines: list[GameEngine] = []
    class_reads: list[str | None] = []
    instance_reads: list[str] = []
    for context, target_fps, missed_handler_name in (
        (first, STAND_IN_TARGET_FPS, 'on_first_missed_event'),
        (second, SECOND_STAND_IN_TARGET_FPS, 'on_second_missed_event'),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engines.append(engine)
            # Looking a missing handler up notes its name (GameEngine.__getattr__)
            getattr(engine, missed_handler_name)
            class_reads.append(GameEngine.LAST_EVENT_MISS)
            instance_reads.append(engine.LAST_EVENT_MISS)
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.LAST_EVENT_MISS

    assert [engine.last_event_miss for engine in engines] == [
        'on_first_missed_event',
        'on_second_missed_event',
    ]
    assert class_reads == ['on_first_missed_event', 'on_second_missed_event']
    assert instance_reads == ['on_first_missed_event', 'on_second_missed_event']
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.last_event_miss")
    for write in (
        lambda: setattr(GameEngine, 'LAST_EVENT_MISS', ''),
        lambda: setattr(engines[0], 'LAST_EVENT_MISS', ''),
        lambda: mocker.patch.object(GameEngine, 'LAST_EVENT_MISS', ''),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.LAST_EVENT_MISS'] = check_last_event_miss_view


def check_missing_events_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.MISSING_EVENTS: each context's engine's own missed handlers (audit C11).

    Read on the class, the current context's engine's ``missing_events`` (``None`` where no
    engine runs); on an engine, its own. Writing it raises, naming ``engine.missing_events``.
    """
    engines: list[GameEngine] = []
    class_reads_answer_their_engine: list[bool] = []
    instance_reads_answer_their_engine: list[bool] = []
    for context, target_fps, missed_handler_name in (
        (first, STAND_IN_TARGET_FPS, 'on_first_missed_event'),
        (second, SECOND_STAND_IN_TARGET_FPS, 'on_second_missed_event'),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engines.append(engine)
            getattr(engine, missed_handler_name)()
            class_reads_answer_their_engine.append(
                GameEngine.MISSING_EVENTS is engine.missing_events
            )
            instance_reads_answer_their_engine.append(
                engine.MISSING_EVENTS is engine.missing_events
            )
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.MISSING_EVENTS

    assert class_reads_answer_their_engine == [True, True]
    assert instance_reads_answer_their_engine == [True, True]
    assert [engine.missing_events for engine in engines] == [
        ['on_first_missed_event'],
        ['on_second_missed_event'],
    ]
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.missing_events")
    for write in (
        lambda: setattr(GameEngine, 'MISSING_EVENTS', []),
        lambda: setattr(engines[0], 'MISSING_EVENTS', []),
        lambda: mocker.patch.object(GameEngine, 'MISSING_EVENTS', []),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.MISSING_EVENTS'] = check_missing_events_view


def check_unimplemented_events_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """GameEngine.UNIMPLEMENTED_EVENTS: each context's engine's own unhandled types (audit C11).

    Read on the class, the current context's engine's ``unimplemented_events`` (``None`` where
    no engine runs); on an engine, its own. Writing it raises, naming
    ``engine.unimplemented_events``.
    """
    engines: list[GameEngine] = []
    class_reads_answer_their_engine: list[bool] = []
    instance_reads_answer_their_engine: list[bool] = []
    for context, target_fps, event_type in (
        (first, STAND_IN_TARGET_FPS, FIRST_UNIMPLEMENTED_EVENT_TYPE),
        (second, SECOND_STAND_IN_TARGET_FPS, SECOND_UNIMPLEMENTED_EVENT_TYPE),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engines.append(engine)
            engine.process_unimplemented_event(events.HashableEvent(event_type))
            class_reads_answer_their_engine.append(
                GameEngine.UNIMPLEMENTED_EVENTS is engine.unimplemented_events
            )
            instance_reads_answer_their_engine.append(
                engine.UNIMPLEMENTED_EVENTS is engine.unimplemented_events
            )
            reset_sources()
    with EngineContext(name='fresh').active():
        fresh_read = GameEngine.UNIMPLEMENTED_EVENTS

    assert class_reads_answer_their_engine == [True, True]
    assert instance_reads_answer_their_engine == [True, True]
    assert [engine.unimplemented_events for engine in engines] == [
        [FIRST_UNIMPLEMENTED_EVENT_TYPE],
        [SECOND_UNIMPLEMENTED_EVENT_TYPE],
    ]
    assert fresh_read is None
    where_to_write = re.escape("write the engine's own: engine.unimplemented_events")
    for write in (
        lambda: setattr(GameEngine, 'UNIMPLEMENTED_EVENTS', []),
        lambda: setattr(engines[0], 'UNIMPLEMENTED_EVENTS', []),
        lambda: mocker.patch.object(GameEngine, 'UNIMPLEMENTED_EVENTS', []),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['GameEngine.UNIMPLEMENTED_EVENTS'] = check_unimplemented_events_view


def check_scene_manager_options_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """SceneManager.OPTIONS: each context's manager's own engine options (audit C7).

    Read on the class, the current context's manager's ``engine_options`` (``None`` where no
    manager was made, and the read makes none); on a manager, its own. Writing or patching it
    raises, naming ``manager.engine_options``.
    """
    engines: list[GameEngine] = []
    class_reads_answer_their_manager: list[bool] = []
    instance_reads_answer_their_manager: list[bool] = []
    for context, target_fps in (
        (first, STAND_IN_TARGET_FPS),
        (second, SECOND_STAND_IN_TARGET_FPS),
    ):
        with context.active():
            engine = make_stand_in_engine(mocker=mocker, target_fps=target_fps)
            engine.scene_manager.game_engine = engine
            engines.append(engine)
            class_reads_answer_their_manager.append(SceneManager.OPTIONS is engine.options)
            instance_reads_answer_their_manager.append(
                engine.scene_manager.OPTIONS is engine.options
            )
            reset_sources()
    fresh_context = EngineContext(name='fresh')
    with fresh_context.active():
        fresh_read = SceneManager.OPTIONS

    assert class_reads_answer_their_manager == [True, True]
    assert instance_reads_answer_their_manager == [True, True]
    assert engines[0].scene_manager.engine_options is not engines[1].scene_manager.engine_options
    assert fresh_read is None
    assert fresh_context.value(slot=SCENE_MANAGERS_SLOT) == {}
    where_to_write = re.escape(
        "write the manager's own: manager.engine_options (the game_engine setter sets it)"
    )
    for write in (
        lambda: setattr(SceneManager, 'OPTIONS', {}),
        lambda: setattr(engines[0].scene_manager, 'OPTIONS', {}),
        lambda: mocker.patch.object(SceneManager, 'OPTIONS', {}),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['SceneManager.OPTIONS'] = check_scene_manager_options_view


def check_font_options_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """FontManager.OPTIONS: each context's own font options (audit C13).

    Read on the class or on a manager, the current context's font options, which the context's
    FontManager sets from its game's options (``{}`` in a fresh context). Writing or patching it
    raises, naming where to write instead.
    """
    managers: list[FontManager] = []
    class_reads: list[dict[str, object]] = []
    instance_reads_answer_the_class_read: list[bool] = []
    for context, font_size in ((first, FIRST_FONT_SIZE), (second, SECOND_FONT_SIZE)):
        with context.active():
            manager = FontManager(
                game=types.SimpleNamespace(
                    engine_options={'font_name': 'Vera', 'font_size': font_size}
                )
            )
            managers.append(manager)
            class_reads.append(FontManager.OPTIONS)
            instance_reads_answer_the_class_read.append(manager.OPTIONS is FontManager.OPTIONS)
    with EngineContext(name='fresh').active():
        fresh_read = FontManager.OPTIONS

    assert instance_reads_answer_the_class_read == [True, True]
    assert managers[0] is not managers[1]
    assert class_reads[0] is not class_reads[1]
    assert [options['font_size'] for options in class_reads] == [FIRST_FONT_SIZE, SECOND_FONT_SIZE]
    assert fresh_read == {}
    where_to_write = re.escape(
        "write the current context's font options in place (FontManager.OPTIONS.update(...)) "
        'or FontManager.set_font_system(...)'
    )
    for write in (
        lambda: setattr(FontManager, 'OPTIONS', {}),
        lambda: setattr(managers[0], 'OPTIONS', {}),
        lambda: mocker.patch.object(FontManager, 'OPTIONS', {}),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['FontManager.OPTIONS'] = check_font_options_view


def sprite_counter_view_reads(*, name: str) -> list[object]:
    """Read a Sprite counter view as the view checks do: on the class, then on a fresh sprite.

    Args:
        name: The view's name (``'SPRITE_COUNT'``).

    Returns:
        The class read, then the instance read (the sprite is made first, so both count it).

    """
    sprite = Sprite(x=0, y=0, width=2, height=1)
    return [getattr(Sprite, name), getattr(sprite, name)]


def refuse_sprite_counter_writes(*, name: str, write_instead: str, mocker: MockerFixture) -> None:
    """Writing, deleting or patching a Sprite counter view raises, naming where to write.

    Args:
        name: The view's name.
        write_instead: What the refusal names to write instead.
        mocker: The test's mocker.

    """
    sprite = Sprite(x=0, y=0, width=2, height=1)
    for write in (
        lambda: setattr(Sprite, name, None),
        lambda: setattr(sprite, name, None),
        lambda: delattr(Sprite, name),
        lambda: mocker.patch.object(Sprite, name, None),
    ):
        with pytest.raises(ReadOnlyViewError, match=re.escape(f'write {write_instead}')):
            write()


def check_sprite_count_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """Sprite.SPRITE_COUNT: how many sprites the current context made (audit C18).

    Read on the class or on a sprite, the current context's count (``0`` in a fresh context).
    """
    reads: list[list[object]] = []
    for context, sprites_before in ((first, 2), (second, 0)):
        with context.active():
            for _ in range(sprites_before):
                Sprite(x=0, y=0, width=2, height=1)
            reads.append(sprite_counter_view_reads(name='SPRITE_COUNT'))
    with EngineContext(name='fresh').active():
        fresh_read = Sprite.SPRITE_COUNT

    assert reads == [[3, 3], [1, 1]]
    assert fresh_read == 0
    refuse_sprite_counter_writes(
        name='SPRITE_COUNT',
        write_instead='glitchygames.sprites.sprite.sprite_counters().count',
        mocker=mocker,
    )


VIEW_CHECKS['Sprite.SPRITE_COUNT'] = check_sprite_count_view


def check_sprite_counters_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """Sprite.SPRITE_COUNTERS: each sprite type's counters in the current context (audit C18).

    Read on the class or on a sprite, the current context's counters (empty in a fresh one).
    """
    reads: list[list[object]] = []
    owned: list[object] = []
    for context in (first, second):
        with context.active():
            reads.append(sprite_counter_view_reads(name='SPRITE_COUNTERS'))
            owned.append(sprite_counters().counters)
    with EngineContext(name='fresh').active():
        fresh_read = Sprite.SPRITE_COUNTERS

    assert [[read is owned[index] for read in pair] for index, pair in enumerate(reads)] == [
        [True, True],
        [True, True],
    ]
    assert owned[0] is not owned[1]
    assert reads[0][0] == {str(Sprite): {'count': 1, 'pixels': 2}}
    assert fresh_read == {}
    refuse_sprite_counter_writes(
        name='SPRITE_COUNTERS',
        write_instead='glitchygames.sprites.sprite.sprite_counters().counters',
        mocker=mocker,
    )


VIEW_CHECKS['Sprite.SPRITE_COUNTERS'] = check_sprite_counters_view


def check_sprite_breakpoints_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """Sprite.SPRITE_BREAKPOINTS: the current context's sprite breakpoints (audit C18).

    Read on the class or on a sprite, the current context's breakpoints (``None`` in a fresh
    context: no breakpoints).
    """
    with first.active():
        Sprite.break_when(sprite_type=EngineContext)
        # A sprite of another type than the breakpoint's: made without stopping
        first_reads = [
            Sprite.SPRITE_BREAKPOINTS,
            Sprite(x=0, y=0, width=2, height=1).SPRITE_BREAKPOINTS,
        ]
    with second.active():
        sprite_counters().breakpoints = []
        second_read = Sprite.SPRITE_BREAKPOINTS
    with EngineContext(name='fresh').active():
        fresh_read = Sprite.SPRITE_BREAKPOINTS

    assert first_reads == [[str(EngineContext)], [str(EngineContext)]]
    assert second_read == []
    assert fresh_read is None
    refuse_sprite_counter_writes(
        name='SPRITE_BREAKPOINTS',
        write_instead='a breakpoint with Sprite.break_when(...)',
        mocker=mocker,
    )


VIEW_CHECKS['Sprite.SPRITE_BREAKPOINTS'] = check_sprite_breakpoints_view


def check_performance_manager_view(
    *, first: EngineContext, second: EngineContext, mocker: MockerFixture
) -> None:
    """glitchygames.performance.performance_manager: each context's own manager (audit C14).

    Read (imported) inside a context, the module view answers that context's
    ``AdaptiveClamping()``; a fresh context's is a new one. Writing, deleting or patching it
    raises, naming what to do instead.
    """
    import glitchygames.performance

    managers: list[AdaptiveClamping] = []
    reads_answer_their_manager: list[bool] = []
    for context in (first, second):
        with context.active():
            from glitchygames.performance import performance_manager

            managers.append(AdaptiveClamping())
            reads_answer_their_manager.append(performance_manager is managers[-1])
    with EngineContext(name='fresh').active():
        from glitchygames.performance import performance_manager as fresh_read

    assert reads_answer_their_manager == [True, True]
    assert managers[0] is not managers[1]
    assert fresh_read is not managers[0]
    assert fresh_read is not managers[1]
    assert isinstance(fresh_read, AdaptiveClamping)
    where_to_write = re.escape(
        'glitchygames.performance.performance_manager is a read-only view of the current game; '
        "write nothing: AdaptiveClamping() is the current context's manager; patch its methods"
    )
    for write in (
        lambda: setattr(glitchygames.performance, 'performance_manager', managers[0]),
        lambda: delattr(glitchygames.performance, 'performance_manager'),
        lambda: mocker.patch('glitchygames.performance.performance_manager', managers[0]),
    ):
        with pytest.raises(ReadOnlyViewError, match=where_to_write):
            write()


VIEW_CHECKS['glitchygames.performance.performance_manager'] = check_performance_manager_view


# A name glitchygames.performance never had: its module class lets it be set and deleted
UNRELATED_MODULE_ATTRIBUTE = 'attribute_no_module_declares'


def test_the_performance_module_lists_its_view_and_refuses_only_view_writes():
    """dir() lists the view; any other name is set, deleted and missing as on any module."""
    import glitchygames.performance

    listed = dir(glitchygames.performance)
    setattr(glitchygames.performance, UNRELATED_MODULE_ATTRIBUTE, 1)
    was_set = getattr(glitchygames.performance, UNRELATED_MODULE_ATTRIBUTE)
    delattr(glitchygames.performance, UNRELATED_MODULE_ATTRIBUTE)

    assert 'performance_manager' in listed
    assert 'AdaptiveClamping' in listed
    assert was_set == 1
    assert not hasattr(glitchygames.performance, UNRELATED_MODULE_ATTRIBUTE)
    with pytest.raises(AttributeError, match=re.escape(repr(UNRELATED_MODULE_ATTRIBUTE))):
        getattr(glitchygames.performance, UNRELATED_MODULE_ATTRIBUTE)


@pytest.mark.parametrize('view_name', sorted(VIEW_CHECKS))
def test_each_view_answers_per_context(view_name, mocker):
    """Each view: two contexts each see their own value, and writing it names where to write."""
    VIEW_CHECKS[view_name](
        first=EngineContext(name='first'), second=EngineContext(name='second'), mocker=mocker
    )


# --- The engine context page (docs/architecture/engine_context.md) ---

ENGINE_CONTEXT_PAGE = PROJECT_ROOT / 'docs' / 'architecture' / 'engine_context.md'
VIEWS_SECTION = '## Read-only views'
PERFORMANCE_SECTION = '## Performance'
SLOT_READ_ROW = 'slot read'
# The classes that declare views, by name (each view in VIEW_CHECKS is 'Owner.NAME' or a module's)
VIEW_OWNER_CLASSES: dict[str, type] = {
    owner.__name__: owner for owner in (GameEngine, SceneManager, FontManager, Sprite)
}
# A module view's write_instead, by its module
MODULE_VIEW_WRITE_INSTEAD = {'glitchygames.performance': PERFORMANCE_WRITE_INSTEAD}
# A cost cell's nanoseconds: the first number before 'ns'
NANOSECONDS = re.compile(r'(?P<nanoseconds>\d+(?:\.\d+)?) ns')


def page_section_table_rows(*, heading: str) -> list[list[str]]:
    """Return the cells of each table row in one section of the engine context page.

    Args:
        heading: The section's heading line (``'## Performance'``).

    Returns:
        Each row's cells, stripped, the header row included and the separator left out; no rows
        when the page has no such section.

    """
    lines = ENGINE_CONTEXT_PAGE.read_text(encoding='utf-8').splitlines()
    if heading not in lines:
        return []
    rows: list[list[str]] = []
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith('## '):
            break
        if line.startswith('|') and not set(line) <= set('|-: '):
            rows.append([cell.strip() for cell in line.strip().strip('|').split('|')])
    return rows


def view_write_instead(*, view_name: str) -> str:
    """Return what a view's refusal tells its writer to write instead.

    Args:
        view_name: The view, as ``VIEW_CHECKS`` names it.

    Returns:
        The view's ``write_instead`` text.

    """
    owner_name, _, name = view_name.rpartition('.')
    if owner_name in MODULE_VIEW_WRITE_INSTEAD:
        return MODULE_VIEW_WRITE_INSTEAD[owner_name]
    view = vars(VIEW_OWNER_CLASSES[owner_name])[name]
    assert isinstance(view, ViewBase)
    return view.write_instead


def test_the_engine_context_page_lists_every_view_and_where_to_write():
    """The page's views table has a row per view, naming what its refusal says to write instead."""
    rows = {row[0]: row for row in page_section_table_rows(heading=VIEWS_SECTION)}
    undocumented = sorted(
        view_name
        for view_name in VIEW_CHECKS
        if f'`{view_name}`' not in rows
        or view_write_instead(view_name=view_name) not in rows[f'`{view_name}`'][-1]
    )

    assert undocumented == []


def documented_read_costs() -> dict[str, float]:
    """Return the nanoseconds the page's "Performance" table gives each read, by its row label.

    Returns:
        Each labelled row's cost (its second cell's first number), by the label without
        backticks.

    """
    costs: dict[str, float] = {}
    for row in page_section_table_rows(heading=PERFORMANCE_SECTION):
        match = NANOSECONDS.search(row[1]) if len(row) > 1 else None
        if match is not None:
            costs[row[0].strip('`')] = float(match.group('nanoseconds'))
    return costs


def test_the_documented_read_costs_stay_within_the_gate():
    """Each documented read costs no more slot reads than the gate allows (READ_RATIO_LIMITS)."""
    costs = documented_read_costs()

    assert {SLOT_READ_ROW, *READ_RATIO_LIMITS} <= set(costs)
    over_the_gate = {
        label: costs[label] / costs[SLOT_READ_ROW]
        for label, limit in READ_RATIO_LIMITS.items()
        if costs[label] / costs[SLOT_READ_ROW] > limit
    }
    assert over_the_gate == {}
