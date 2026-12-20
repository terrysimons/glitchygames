"""No feature switch is a constant, no flag is read at import, and every flag read is a real one.

A feature is switched by a declared flag (glitchygames/feature_flags.py, whose docstring is the
contract; plans/2026-11-24-feature-flags-and-lucid-circuit-switch.md, "The guard"), read where it
is used: a constant, or a flag read at import, is set before any command line is, and is every
game's in the process. The scan reads the engine's and every workspace member's source
(tests/workspace_sources.py), so it is a test of this repository.

plans/2026-12-19-feature-flags.md's guards 1 and 5 are here too: every name passed to
``flag_state`` is declared and every declared flag is read somewhere, and no flag is read by the
controls that must hold (the doors, the recorder, the random streams, the clocks, the replay).
"""

from __future__ import annotations

import ast
import operator
from types import MappingProxyType
from typing import TYPE_CHECKING, Self, override

import pytest

from glitchygames.feature_flags import FEATURE_FLAGS
from tests.ast_scanning import PROJECT_ROOT
from tests.engine_source import ENGINE_DIRECTORY
from tests.workspace_sources import scanned_source_files, write_project_with_member_module

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The one module that may name a constant so: it declares FEATURE_FLAGS
DECLARING_MODULE = 'feature_flags.py'
# Each reads the flags, or a feature's gate on one, of the engine context current at the call
FLAG_READERS = frozenset({
    'ai_off_reason',
    'flag_state',
    'flag_state_lines',
    'reason_font_downloads_are_off',
    'reason_lucid_circuit_is_off',
})

# Far fewer than there are, and far more than one package holds: a scan below it lost its files
MINIMUM_ENGINE_FILES = 150
MINIMUM_MEMBER_FILES = 100


def looks_like_a_feature_switch(*, name: str) -> bool:
    """Return whether a constant is named as a feature switch is (a private one too)."""
    bare_name = name.lstrip('_')
    return bare_name.endswith('_ENABLED') or bare_name.startswith(('ENABLE_', 'FEATURE_'))


def flag_reader_names(*, tree: ast.Module) -> frozenset[str]:
    """Return the names a module calls a flag reader by, as far as the scan follows them.

    Their own names, one it is imported as (``from glitchygames.feature_flags import flag_state as
    read``, or relatively), and one it is assigned to (``read = feature_flags.flag_state``), at
    any level, through a chain of them in any order.
    """
    names = set(FLAG_READERS)
    renames: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(
                alias.asname
                for alias in node.names
                if alias.name in FLAG_READERS and alias.asname is not None
            )
        elif isinstance(node, ast.Assign):
            renames.extend(
                (target.id, node.value) for target in node.targets if isinstance(target, ast.Name)
            )
        elif (
            isinstance(node, (ast.AnnAssign, ast.NamedExpr))
            and node.value is not None
            and isinstance(node.target, ast.Name)
        ):
            renames.append((node.target.id, node.value))
    found_another = True
    while found_another:
        found = {name for name, value in renames if _refers_to(value, names)} - names
        names |= found
        found_another = bool(found)
    return frozenset(names)


def _refers_to(node: ast.expr, names: set[str] | frozenset[str]) -> bool:
    # An attribute is a reader by its own name, whatever module or alias it is taken from
    if isinstance(node, ast.Attribute):
        return node.attr in FLAG_READERS
    return isinstance(node, ast.Name) and node.id in names


class ImportTimeScan(ast.NodeVisitor):
    """Visits what a module runs as it is imported, and keeps what the guard refuses.

    That is its module and class bodies, with what a function's definition runs (its decorators
    and default arguments), not the function's own body.

    Attributes:
        names: ``(line, column, name)`` for each name that looks like a feature switch.
        calls: ``(line, column, what)`` for each call of a flag reader.

    """

    def __init__(self: Self, *, readers: frozenset[str]) -> None:
        """Keep the names the module calls a flag reader by."""
        self.readers = readers
        self.names: list[tuple[int, int, str]] = []
        self.calls: list[tuple[int, int, str]] = []

    def check_name(
        self: Self,
        node: ast.stmt | ast.expr | ast.alias | ast.pattern | ast.ExceptHandler,
        name: str | None,
    ) -> None:
        """Keep a bound name that looks like a feature switch."""
        if name is not None and looks_like_a_feature_switch(name=name):
            self.names.append((node.lineno, node.col_offset, name))

    @override
    def visit_Name(self: Self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self.check_name(node, node.id)

    @override
    def visit_Attribute(self: Self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Store):
            self.check_name(node, node.attr)
        self.generic_visit(node)

    @override
    def visit_ExceptHandler(self: Self, node: ast.ExceptHandler) -> None:
        self.check_name(node, node.name)
        self.generic_visit(node)

    @override
    def visit_MatchAs(self: Self, node: ast.MatchAs) -> None:
        self.check_name(node, node.name)
        self.generic_visit(node)

    @override
    def visit_MatchStar(self: Self, node: ast.MatchStar) -> None:
        self.check_name(node, node.name)

    @override
    def visit_MatchMapping(self: Self, node: ast.MatchMapping) -> None:
        self.check_name(node, node.rest)
        self.generic_visit(node)

    @override
    def visit_alias(self: Self, node: ast.alias) -> None:
        # Imported under its own name, it is refused where it is declared
        self.check_name(node, node.asname)

    @override
    def visit_comprehension(self: Self, node: ast.comprehension) -> None:
        # Its target is the comprehension's own name, not the module's or the class's
        for expression in (node.iter, *node.ifs):
            self.visit(expression)

    @override
    def visit_Call(self: Self, node: ast.Call) -> None:
        if _refers_to(node.func, self.readers):
            self.calls.append((
                node.lineno,
                node.col_offset,
                f'{ast.unparse(node.func)}() at import',
            ))
        if isinstance(node.func, ast.Lambda):
            # Called where it is written, so its body runs too
            self.visit(node.func.body)
        self.generic_visit(node)

    @override
    def visit_Lambda(self: Self, node: ast.Lambda) -> None:
        self.visit_defaults(node.args)

    @override
    def visit_FunctionDef(self: Self, node: ast.FunctionDef) -> None:
        self.visit_definition(node)

    @override
    def visit_AsyncFunctionDef(self: Self, node: ast.AsyncFunctionDef) -> None:
        self.visit_definition(node)

    @override
    def visit_ClassDef(self: Self, node: ast.ClassDef) -> None:
        self.check_name(node, node.name)
        self.generic_visit(node)

    def visit_definition(self: Self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """Visit what defining a function runs."""
        self.check_name(node, node.name)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit_defaults(node.args)

    def visit_defaults(self: Self, arguments: ast.arguments) -> None:
        """Visit a function's default arguments."""
        for default in (*arguments.defaults, *arguments.kw_defaults):
            if default is not None:
                self.visit(default)


def feature_switches(source_path: Path, *, key: str) -> list[str]:
    """List each feature switch that is a constant, and each flag read at import, in a module.

    A name is refused where the module or a class binds it by an assignment (a tuple's, an
    annotated one, an augmented one, a walrus), a loop, a ``match`` capture, ``except ... as``, an
    import's ``as``, a function's or class's definition, or an attribute set (``settings.X``), and
    where a function declares it ``global``. A call that runs at import is refused under the names
    ``flag_reader_names`` finds, and as an attribute so named.

    Not detected:

    - Names: one set through ``setattr`` or ``globals()``, or on a class by its method
      (``cls.X_ENABLED = ...``); a functional enum's (``Enum('Mode', 'X_ENABLED')``).
    - Calls: a reader passed to something that calls it (``map``, ``functools.partial``); an alias
      made by a conditional (``read = flag_state if ... else ...``) or a tuple (``read, other =
      flag_state, ...``); a lambda called through a name; and any other function that reads a
      flag, called as the module is imported, but for the ``FLAG_READERS``.

    Args:
        source_path: The Python file to scan.
        key: How ``scanned_source_files`` and ``DECLARING_MODULE`` spell the file.

    Returns:
        ``<path>:<line> <what>`` for each, in source order.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    scan = ImportTimeScan(readers=flag_reader_names(tree=tree))
    scan.visit(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            for name in node.names:
                scan.check_name(node, name)
    refused_names = [] if key == DECLARING_MODULE else scan.names
    return [
        f'{source_path}:{line} {what}'
        for line, _column, what in sorted([*refused_names, *scan.calls])
    ]


def scan_source(tmp_path: Path, source: str, *, key: str = 'planted.py') -> list[str]:
    """Scan a planted module.

    Returns:
        ``<line> <what>`` for each offender.

    """
    source_path = tmp_path / 'planted.py'
    source_path.write_text(source, encoding='utf-8')
    return [
        offender.removeprefix(f'{source_path}:')
        for offender in feature_switches(source_path, key=key)
    ]


def test_no_feature_switch_is_a_constant_and_no_flag_is_read_at_import():
    """The engine's and every member's source: declare a flag, and read it where it is used.

    It counts the files it read, so a scan that read none, or lost a package, does not pass.
    """
    offenders: list[str] = []
    keys: list[str] = []
    for key, source_path in scanned_source_files(project_root=PROJECT_ROOT):
        offenders.extend(feature_switches(source_path, key=key))
        keys.append(key)

    member_keys = [key for key in keys if key.startswith('src/')]
    assert offenders == []
    assert len(keys) - len(member_keys) >= MINIMUM_ENGINE_FILES
    assert len(member_keys) >= MINIMUM_MEMBER_FILES
    assert {DECLARING_MODULE, 'ai_link.py'} <= set(keys)
    assert 'src/apps/bitmappy/src/bitmappy/ai_manager.py' in keys


def test_the_scan_finds_a_real_files_names():
    """The flags' own module, read as any other is: its FEATURE_FLAGS is found."""
    paths = dict(scanned_source_files(project_root=PROJECT_ROOT))

    offenders = feature_switches(paths[DECLARING_MODULE], key='another_module.py')

    assert any(offender.endswith(' FEATURE_FLAGS') for offender in offenders)


def test_a_switch_in_a_member_is_reported_under_its_repository_path(tmp_path):
    """The walk reads a member's file."""
    member_key = write_project_with_member_module(
        project_root=tmp_path, source='import sys\n\nAI_ENABLED = sys.platform != "emscripten"\n'
    )

    offenders = {
        key: found
        for key, source_path in scanned_source_files(project_root=tmp_path)
        if (found := feature_switches(source_path, key=key))
    }

    assert list(offenders) == [member_key]
    assert offenders[member_key][0].endswith(':3 AI_ENABLED')


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('AI_ENABLED = True', ['1 AI_ENABLED']),
        ('ENABLE_AI = True', ['1 ENABLE_AI']),
        ('FEATURE_AI = True', ['1 FEATURE_AI']),
        ('_AI_ENABLED = True', ['1 _AI_ENABLED']),
        ('_ENABLE_AI = _FEATURE_AI = True', ['1 _ENABLE_AI', '1 _FEATURE_AI']),
        ('AI_ENABLED: bool = True', ['1 AI_ENABLED']),
        ('AI_ENABLED: bool', ['1 AI_ENABLED']),
        ('AI_ENABLED = 1\nAI_ENABLED += 1', ['1 AI_ENABLED', '2 AI_ENABLED']),
        ('A = AI_ENABLED = True', ['1 AI_ENABLED']),
        ('A, (ENABLE_B, *FEATURE_C) = 1, (2, 3)', ['1 ENABLE_B', '1 FEATURE_C']),
        ('print(AI_ENABLED := True)', ['1 AI_ENABLED']),
        ('if True:\n    AI_ENABLED = True', ['2 AI_ENABLED']),
        ('try:\n    AI_ENABLED = True\nfinally:\n    pass', ['2 AI_ENABLED']),
        ('for AI_ENABLED in (1,):\n    pass', ['1 AI_ENABLED']),
        ('class A:\n    class B:\n        AI_ENABLED = True', ['3 AI_ENABLED']),
        ('match 1:\n    case AI_ENABLED:\n        pass', ['2 AI_ENABLED']),
        ('match 1:\n    case [*AI_ENABLED]:\n        pass', ['2 AI_ENABLED']),
        ('match 1:\n    case {**AI_ENABLED}:\n        pass', ['2 AI_ENABLED']),
        ('try:\n    pass\nexcept ValueError as AI_ENABLED:\n    pass', ['3 AI_ENABLED']),
        # Reported in the source's order, though a function's global is found after the rest
        (
            'def f():\n    global B_ENABLED\nA_ENABLED = flag_state(name="a")',
            ['2 B_ENABLED', '3 A_ENABLED', '3 flag_state() at import'],
        ),
        ('from settings import AI as AI_ENABLED', ['1 AI_ENABLED']),
        ('import settings.ai as FEATURE_AI', ['1 FEATURE_AI']),
        ('import settings\nsettings.AI_ENABLED = True', ['2 AI_ENABLED']),
        ('def ENABLE_AI():\n    pass', ['1 ENABLE_AI']),
        ('class FEATURE_AI:\n    pass', ['1 FEATURE_AI']),
        ('def turn_on():\n    global AI_ENABLED\n    AI_ENABLED = True', ['2 AI_ENABLED']),
    ],
)
def test_a_feature_switch_that_is_a_constant_is_found(tmp_path, source, expected):
    """Each way ``feature_switches`` says it finds one."""
    assert scan_source(tmp_path, f'{source}\n') == expected


@pytest.mark.parametrize(
    'source',
    [
        'def use():\n    AI_ENABLED = True\n    return AI_ENABLED',
        'class A:\n    def use(self):\n        self.AI_ENABLED = True',
        'ai_enabled = True',
        'ENABLED = True',
        'DISABLED_FEATURE = FEATURES = THE_FEATURE_NAME = AI_ENABLED_REASON = True',
        'A = [AI_ENABLED for AI_ENABLED in (1, 2)]',
        'import settings\nprint(settings.AI_ENABLED)',
        'from settings import AI_ENABLED',
    ],
)
def test_another_name_passes(tmp_path, source):
    """A function's own, one that only resembles a switch, and one only read or imported."""
    assert scan_source(tmp_path, f'{source}\n') == []


def test_only_the_flags_own_module_names_its_constants_so(tmp_path):
    """Its calls are not exempt, and neither is a member's module of the same file name."""
    source = 'FEATURE_FLAGS = {}\nSTATE = flag_state(name="a")\n'

    assert scan_source(tmp_path, source, key=DECLARING_MODULE) == ['2 flag_state() at import']
    assert scan_source(tmp_path, source, key='src/apps/bitmappy/src/bitmappy/feature_flags.py') == [
        '1 FEATURE_FLAGS',
        '2 flag_state() at import',
    ]


DIRECT_IMPORT = 'from glitchygames.feature_flags import flag_state\n'


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        (f'{DIRECT_IMPORT}AI = flag_state(name="a")', '2 flag_state'),
        (f'{DIRECT_IMPORT}AI = flag_state(name="a").on', '2 flag_state'),
        (f'{DIRECT_IMPORT}if flag_state(name="a").on:\n    import os', '2 flag_state'),
        (f'{DIRECT_IMPORT}class A:\n    on = flag_state(name="a")', '3 flag_state'),
        (f'{DIRECT_IMPORT}class A(base(flag_state(name="a"))):\n    pass', '2 flag_state'),
        (f'{DIRECT_IMPORT}@only_if(flag_state(name="a"))\ndef f():\n    pass', '2 flag_state'),
        (f'{DIRECT_IMPORT}@only_if(flag_state(name="a"))\nclass A:\n    pass', '2 flag_state'),
        (
            (
                f'{DIRECT_IMPORT}class A:\n    @only_if(flag_state(name="a"))\n'
                '    def f(self):\n        pass'
            ),
            '3 flag_state',
        ),
        (f'{DIRECT_IMPORT}def f(on=flag_state(name="a")):\n    pass', '2 flag_state'),
        (f'{DIRECT_IMPORT}def f(*, on=flag_state(name="a")):\n    pass', '2 flag_state'),
        (f'{DIRECT_IMPORT}async def f(on=flag_state(name="a")):\n    pass', '2 flag_state'),
        (f'{DIRECT_IMPORT}f = lambda on=flag_state(name="a"): on', '2 flag_state'),
        (f'{DIRECT_IMPORT}AI = (lambda: flag_state(name="a"))()', '2 flag_state'),
        (f'{DIRECT_IMPORT}AI = [flag_state(name=name) for name in NAMES]', '2 flag_state'),
        (f'{DIRECT_IMPORT}AI = [on for on in flag_state(name="a")]', '2 flag_state'),
        (f'{DIRECT_IMPORT}AI = [on for on in NAMES if flag_state(name=on)]', '2 flag_state'),
        (f'{DIRECT_IMPORT}read = flag_state\nAI = read(name="a")', '3 read'),
        # The alias is followed whatever order the assignments are written in
        (
            (
                f'{DIRECT_IMPORT}def f():\n    global two\n    two = one\none = flag_state\n'
                'f()\nAI = two(name="a")'
            ),
            '7 two',
        ),
        (
            (
                'from glitchygames.ai_link import reason_lucid_circuit_is_off\n'
                'AI = reason_lucid_circuit_is_off(options={}, in_replay=False)'
            ),
            '2 reason_lucid_circuit_is_off',
        ),
        (
            'from bitmappy import ai_manager\nAI = ai_manager.ai_off_reason()',
            '2 ai_manager.ai_off_reason',
        ),
        (f'{DIRECT_IMPORT}one = flag_state\ntwo = one\nAI = two(name="a")', '4 two'),
        (f'{DIRECT_IMPORT}read: object = flag_state\nAI = read(name="a")', '3 read'),
        (f'{DIRECT_IMPORT}AI = (read := flag_state) and read(name="a")', '2 read'),
        (
            'from glitchygames.feature_flags import flag_state as read\nAI = read(name="a")',
            '2 read',
        ),
        ('from .feature_flags import flag_state as read\nAI = read(name="a")', '2 read'),
        ('from glitchygames.feature_flags import *\nAI = flag_state(name="a")', '2 flag_state'),
        (
            'from glitchygames.feature_flags import flag_state_lines\nAI = flag_state_lines()',
            '2 flag_state_lines',
        ),
        (
            'from glitchygames import feature_flags\nAI = feature_flags.flag_state(name="a")',
            '2 feature_flags.flag_state',
        ),
        (
            'from . import feature_flags as flags\nAI = flags.flag_state(name="a")',
            '2 flags.flag_state',
        ),
        (
            (
                'import glitchygames.feature_flags\n'
                'AI = glitchygames.feature_flags.flag_state(name="a")'
            ),
            '2 glitchygames.feature_flags.flag_state',
        ),
        (
            'import glitchygames.feature_flags as flags\nAI = flags.flag_state(name="a")',
            '2 flags.flag_state',
        ),
        (
            (
                'import glitchygames.feature_flags as flags\nread = flags.flag_state\n'
                'AI = read(name="a")'
            ),
            '3 read',
        ),
    ],
)
def test_a_flag_read_at_import_is_found(tmp_path, source, expected):
    """At module or class level, in a decorator or a default, under any name."""
    assert scan_source(tmp_path, f'{source}\n') == [f'{expected}() at import']


@pytest.mark.parametrize(
    'body',
    [
        'def f():\n    return flag_state(name="a")',
        'async def f():\n    return flag_state(name="a")',
        'class A:\n    def f(self):\n        return flag_state(name="a").on',
        'f = lambda: flag_state(name="a")',
        'def f():\n    def g(on=flag_state(name="a")):\n        return on\n    return g()',
        'class A:\n    read = staticmethod(flag_state)',
        'read = flag_state\ndef f():\n    return read(name="a")',
    ],
)
def test_a_flag_read_where_it_is_used_passes(tmp_path, body):
    """Inside a function, however deep; naming the reader without calling it is no read."""
    assert scan_source(tmp_path, f'{DIRECT_IMPORT}{body}\n') == []


# --- Every read names a declared flag, and every declared flag is read (guard 1) ---
# plans/2026-12-19-feature-flags.md, section 7: a flag nobody reads is debt, and a name nobody
# declared fails only when its read runs (UndeclaredFeatureFlagError), which a test may never reach

# The reader that takes a flag's name; the others are a feature's gate or every flag's lines
NAMED_FLAG_READER = 'flag_state'
FLAGS_MODULE = 'glitchygames.feature_flags'
DECLARING_MODULE_PATH = PROJECT_ROOT / ENGINE_DIRECTORY / DECLARING_MODULE


def declared_name_constants(*, declaring_module: Path) -> dict[str, str]:
    """Return the flags' module's module-level string constants (``LUCID_CIRCUIT``), by name.

    Read from its source, so a reader naming a flag by its constant is resolved without running
    anything.

    Returns:
        ``{constant: value}``.

    """
    tree = ast.parse(declaring_module.read_text(encoding='utf-8'), filename=str(declaring_module))
    constants: dict[str, str] = {}
    for statement in tree.body:
        if (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            constants[statement.targets[0].id] = statement.value.value
    return constants


class FlagsModuleNames:
    """The names a module reaches the flags' module's constants by.

    Attributes:
        constants: Each local name bound to a constant imported from it (``from
            glitchygames.feature_flags import LUCID_CIRCUIT as LUCID``: ``LUCID`` to
            ``LUCID_CIRCUIT``).
        modules: Each spelling of the module itself (``feature_flags``, an alias,
            ``glitchygames.feature_flags`` after ``import glitchygames.feature_flags``).

    """

    def __init__(self: Self, *, tree: ast.Module) -> None:
        """Read the module's imports of the flags' module, less any name it binds itself."""
        self.constants: dict[str, str] = {}
        self.modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                self._read_import_from(node)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == FLAGS_MODULE:
                        self.modules.add(alias.asname or FLAGS_MODULE)
        # A name the module binds itself (its own constant of the same name) is not the import's
        assigned = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        }
        for name in assigned:
            self.constants.pop(name, None)
        self.modules -= assigned

    def _read_import_from(self: Self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            local_name = alias.asname or alias.name
            if node.module == FLAGS_MODULE:
                self.constants[local_name] = alias.name
            elif f'{node.module}.{alias.name}' == FLAGS_MODULE:
                self.modules.add(local_name)


def named_flag_reads(
    source_path: Path, *, constants: Mapping[str, str]
) -> list[tuple[int, str | None]]:
    """Return each ``flag_state`` call's line and the flag name it passes, where it can be read.

    The name is read from a string literal, or from a constant of the flags' module reached
    through an import of it: imported by name (``from glitchygames.feature_flags import
    LUCID_CIRCUIT``, or under another name), or read off the module (``feature_flags.LUCID_CIRCUIT``
    after ``from glitchygames import feature_flags``, an alias of it, or
    ``glitchygames.feature_flags.LUCID_CIRCUIT``). Another object's attribute of that name, or a
    module's own constant of that name, is not resolved. The call is found under its own name,
    as an attribute so named, and as imported under another (``from glitchygames.feature_flags
    import flag_state as read``).

    Not detected: a call through an alias made by an assignment (``read = flag_state``). A
    relative import of the flags' module is not followed, so its names count as unreadable.

    Returns:
        ``(line, name)`` for each call, the name None when it cannot be read so.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    imported = FlagsModuleNames(tree=tree)
    reader_names = {NAMED_FLAG_READER}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            reader_names.update(
                alias.asname
                for alias in node.names
                if alias.name == NAMED_FLAG_READER and alias.asname is not None
            )
    reads: list[tuple[int, str | None]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        if not (
            (isinstance(called, ast.Name) and called.id in reader_names)
            or (isinstance(called, ast.Attribute) and called.attr == NAMED_FLAG_READER)
        ):
            continue
        name_arguments = [keyword.value for keyword in node.keywords if keyword.arg == 'name']
        reads.append((
            node.lineno,
            _flag_name(name_arguments, imported=imported, constants=constants),
        ))
    return sorted(reads, key=operator.itemgetter(0))


def _flag_name(
    name_arguments: list[ast.expr], *, imported: FlagsModuleNames, constants: Mapping[str, str]
) -> str | None:
    if len(name_arguments) != 1:
        return None
    (argument,) = name_arguments
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return argument.value
    if isinstance(argument, ast.Name) and argument.id in imported.constants:
        return constants.get(imported.constants[argument.id])
    if isinstance(argument, ast.Attribute) and ast.unparse(argument.value) in imported.modules:
        return constants.get(argument.attr)
    return None


def flag_read_problems(
    *, sources: list[tuple[str, Path]], declared: Iterable[str], constants: Mapping[str, str]
) -> list[str]:
    """Return each read of an undeclared or unreadable name, and each declared flag never read.

    The flags' own module reads names it is given (a parent's, a caller's): its reads are not
    checked, and do not count as a flag's read.

    Returns:
        ``<key>:<line> ...`` for each bad read, then ``<flag> is declared but never read``.

    """
    declared_names = set(declared)
    read_names: set[str] = set()
    problems: list[str] = []
    for key, source_path in sources:
        if key == DECLARING_MODULE:
            continue
        for line, name in named_flag_reads(source_path, constants=constants):
            if name is None:
                problems.append(
                    f'{key}:{line} flag_state() with a name that is neither a literal nor a '
                    'constant of feature_flags.py'
                )
            elif name not in declared_names:
                problems.append(f'{key}:{line} flag_state() of undeclared {name!r}')
            else:
                read_names.add(name)
    problems.extend(
        f'{name} is declared but never read' for name in sorted(declared_names - read_names)
    )
    return problems


def test_every_flag_read_is_declared_and_every_declared_flag_is_read():
    """The engine's and every member's source, outside tests: no dead flag, no misspelled read."""
    sources = scanned_source_files(project_root=PROJECT_ROOT)
    constants = declared_name_constants(declaring_module=DECLARING_MODULE_PATH)

    problems = flag_read_problems(sources=sources, declared=FEATURE_FLAGS, constants=constants)

    assert problems == []
    # The scan found the reads it counts on, so an empty answer is not an empty scan
    assert {'LUCID_CIRCUIT', 'FONT_DOWNLOADS'} <= set(constants)
    reads = [
        name
        for key, source_path in sources
        if key != DECLARING_MODULE
        for _line, name in named_flag_reads(source_path, constants=constants)
    ]
    assert set(FEATURE_FLAGS) <= set(reads)


def planted_sources(tmp_path: Path, *modules: str) -> list[tuple[str, Path]]:
    """Write planted modules, each its own file.

    Returns:
        ``(key, path)`` for each, keyed ``planted_<n>.py``.

    """
    sources: list[tuple[str, Path]] = []
    for index, source in enumerate(modules):
        key = f'planted_{index}.py'
        source_path = tmp_path / key
        source_path.write_text(source, encoding='utf-8')
        sources.append((key, source_path))
    return sources


PLANTED_CONSTANTS = {'KEPT': 'kept', 'OTHER': 'other'}
CONSTANTS_IMPORT = 'from glitchygames.feature_flags import KEPT, OTHER, flag_state\n'
UNREADABLE = 'flag_state() with a name that is neither a literal nor a constant of feature_flags.py'


@pytest.mark.parametrize(
    ('source', 'problems'),
    [
        # Every way a declared name is read: nothing to report
        (f'{DIRECT_IMPORT}flag_state(name="kept")\nflag_state(name="other")', []),
        (f'{CONSTANTS_IMPORT}flag_state(name=KEPT)\nflag_state(name=OTHER)', []),
        (
            (
                'from glitchygames.feature_flags import KEPT as K, OTHER as O, flag_state\n'
                'flag_state(name=K)\nflag_state(name=O)'
            ),
            [],
        ),
        (
            (
                'from glitchygames import feature_flags as flags\n'
                'flags.flag_state(name=flags.KEPT)\nflags.flag_state(name=flags.OTHER)'
            ),
            [],
        ),
        (
            (
                'import glitchygames.feature_flags\n'
                'glitchygames.feature_flags.flag_state(name=glitchygames.feature_flags.KEPT)\n'
                'glitchygames.feature_flags.flag_state(name="other")'
            ),
            [],
        ),
        (
            (
                'from glitchygames import feature_flags\n'
                'feature_flags.flag_state(name=feature_flags.KEPT)\n'
                'feature_flags.flag_state(name="other")'
            ),
            [],
        ),
        (
            (
                'from glitchygames.feature_flags import OTHER, flag_state as read\n'
                'read(name="kept")\nread(name=OTHER)'
            ),
            [],
        ),
        # A read of a name nobody declared
        (
            (
                f'{DIRECT_IMPORT}flag_state(name="kept")\nflag_state(name="other")\n'
                'flag_state(name="lucid-circus")'
            ),
            ["planted_0.py:4 flag_state() of undeclared 'lucid-circus'"],
        ),
        (
            (
                'from glitchygames.feature_flags import flag_state as read\nread(name="kept")\n'
                'read(name="other")\nread(name="gone")'
            ),
            ["planted_0.py:4 flag_state() of undeclared 'gone'"],
        ),
        # A name the scan cannot read
        (
            (
                f'{DIRECT_IMPORT}flag_state(name="kept")\nflag_state(name="other")\n'
                'flag_state(name=chosen)'
            ),
            [
                (
                    'planted_0.py:4 flag_state() with a name that is neither a literal nor a '
                    'constant of feature_flags.py'
                )
            ],
        ),
        (
            (
                f'{DIRECT_IMPORT}flag_state(name="kept")\nflag_state(name="other")\n'
                'flag_state(name=MY_OWN)'
            ),
            [
                (
                    'planted_0.py:4 flag_state() with a name that is neither a literal nor a '
                    'constant of feature_flags.py'
                )
            ],
        ),
        # A constant of the same name that is not the flags' module's (M2 of the review)
        *(
            (
                f'{CONSTANTS_IMPORT}flag_state(name="kept")\nflag_state(name="other")\n{read}',
                [f'planted_0.py:{line} {UNREADABLE}'],
            )
            for read, line in (
                # Another object's attribute
                ('flag_state(name=settings.KEPT)', 4),
                ('import glitchygames\nflag_state(name=glitchygames.KEPT)', 5),
                # The module's own constant, never imported
                ('MINE = "kept"\nflag_state(name=MINE)', 5),
                # Its own constant shadowing the imported one
                ('KEPT = "lucid-circus"\nflag_state(name=KEPT)', 5),
                # A name it imported from elsewhere
                ('from settings import KEPT as LOCAL\nflag_state(name=LOCAL)', 5),
                # A relative import is not followed
                ('from .feature_flags import KEPT as RELATIVE\nflag_state(name=RELATIVE)', 5),
            )
        ),
        # A declared flag nobody reads
        (f'{DIRECT_IMPORT}flag_state(name="kept")', ['other is declared but never read']),
        ('', ['kept is declared but never read', 'other is declared but never read']),
    ],
)
def test_a_planted_bad_read_or_unread_flag_is_found(tmp_path, source, problems):
    """Each read is checked against the declarations, and each declaration against the reads."""
    sources = planted_sources(tmp_path, f'{source}\n')

    assert (
        flag_read_problems(sources=sources, declared=('kept', 'other'), constants=PLANTED_CONSTANTS)
        == problems
    )


def test_the_flags_own_module_neither_counts_nor_is_checked(tmp_path):
    """It reads the names it is given (a parent's): no read of its own counts for a flag."""
    (declaring,) = planted_sources(tmp_path, f'{DIRECT_IMPORT}flag_state(name=parent)\n')
    sources = [(DECLARING_MODULE, declaring[1])]

    assert flag_read_problems(sources=sources, declared=('kept',), constants={}) == [
        'kept is declared but never read'
    ]


def test_reads_in_two_modules_together_read_every_flag(tmp_path):
    """A flag read in any one scanned module is read."""
    sources = planted_sources(
        tmp_path,
        f'{DIRECT_IMPORT}flag_state(name="kept")\n',
        f'{CONSTANTS_IMPORT}flag_state(name=OTHER)\n',
    )

    assert (
        flag_read_problems(sources=sources, declared=('kept', 'other'), constants=PLANTED_CONSTANTS)
        == []
    )


def test_the_declared_constants_are_read_from_the_flags_module_source(tmp_path):
    """Only module-level string constants: not a function's, not a number, not a pair."""
    module = tmp_path / 'feature_flags.py'
    module.write_text(
        'KEPT = "kept"\nCOUNT = 2\nA = B = "two"\nX, Y = "x", "y"\ndef f():\n    INNER = "inner"\n',
        encoding='utf-8',
    )

    assert declared_name_constants(declaring_module=module) == {'KEPT': 'kept'}


def test_the_real_flags_module_names_each_declared_flag_by_a_constant():
    """So a reader elsewhere can name it by the constant, and the scan resolves it."""
    constants = declared_name_constants(declaring_module=DECLARING_MODULE_PATH)

    assert {constants['LUCID_CIRCUIT'], constants['FONT_DOWNLOADS']} == set(FEATURE_FLAGS)


# --- No flag is read by the controls that must hold (guard 5) ---
# plans/2026-12-19-feature-flags.md, section 3: the doors, the recorder, the random streams, the
# clocks and the replay are never switchable, or recordings stop replaying

# Engine files (keyed as scanned_source_files keys them) no flag may be read in
CONTROLS_THAT_MUST_HOLD = frozenset({
    'sources.py',
    'live_sources.py',
    'recording.py',
    'randomness.py',
    'clock.py',
})
CONTROLS_DIRECTORY_THAT_MUST_HOLD = 'replay/'
# The flags' own replay handling, file by file, each with its reason. Empty: none is built yet
# (Task 2 of the plan serves gameplay flags back in a replay, and adds its files here)
FLAG_READS_ALLOWED_IN_CONTROLS: Mapping[str, str] = MappingProxyType({})


def is_a_control_that_must_hold(*, key: str) -> bool:
    """Return whether a scanned file is one no flag may be read in."""
    return key in CONTROLS_THAT_MUST_HOLD or key.startswith(CONTROLS_DIRECTORY_THAT_MUST_HOLD)


def flag_reads_anywhere(source_path: Path, *, key: str) -> list[str]:
    """List each call of a flag reader in a module, at import or in a function.

    The readers are found as ``flag_reader_names`` finds them (aliases included).

    Returns:
        ``<key>:<line> <what>()`` for each, in source order.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    readers = flag_reader_names(tree=tree)
    calls = sorted(
        (node.lineno, ast.unparse(node.func))
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _refers_to(node.func, readers)
    )
    return [f'{key}:{line} {what}()' for line, what in calls]


def flag_reads_in_controls(*, sources: list[tuple[str, Path]]) -> list[str]:
    """Return each flag read in a control that must hold, but for the allowed ones.

    Returns:
        ``<key>:<line> <what>()`` for each.

    """
    return [
        offender
        for key, source_path in sources
        if is_a_control_that_must_hold(key=key) and key not in FLAG_READS_ALLOWED_IN_CONTROLS
        for offender in flag_reads_anywhere(source_path, key=key)
    ]


def test_no_flag_is_read_by_the_controls_that_must_hold():
    """The doors, the recorder, the random streams, the clocks and the replay read no flag."""
    sources = scanned_source_files(project_root=PROJECT_ROOT)

    assert flag_reads_in_controls(sources=sources) == []
    # Each control was scanned, so a pass is not a scan that lost them
    keys = {key for key, _path in sources}
    assert keys >= CONTROLS_THAT_MUST_HOLD
    assert any(key.startswith(CONTROLS_DIRECTORY_THAT_MUST_HOLD) for key in keys)
    assert set(FLAG_READS_ALLOWED_IN_CONTROLS) <= keys


def test_the_controls_are_the_plans_five_files_and_the_replay():
    """Pinned to section 7's guard 5 by name, so a file dropped from the list fails here.

    The other tests read the list itself, so they would pass with one missing.
    """
    assert (
        frozenset({
            'sources.py',
            'live_sources.py',
            'recording.py',
            'randomness.py',
            'clock.py',
        })
        == CONTROLS_THAT_MUST_HOLD
    )
    assert CONTROLS_DIRECTORY_THAT_MUST_HOLD == 'replay/'


@pytest.mark.parametrize('key', [*sorted(CONTROLS_THAT_MUST_HOLD), 'replay/driver.py'])
@pytest.mark.parametrize(
    ('source', 'what'),
    [
        (f'{DIRECT_IMPORT}def f():\n    return flag_state(name="a")', '3 flag_state()'),
        (f'{DIRECT_IMPORT}A = flag_state(name="a")', '2 flag_state()'),
        (
            (
                'from glitchygames import feature_flags\n'
                'def f():\n    return feature_flags.flag_state_lines()'
            ),
            '3 feature_flags.flag_state_lines()',
        ),
        (
            (
                'from glitchygames.ai_link import reason_lucid_circuit_is_off as gate\n'
                'def f():\n    return gate(options={}, in_replay=True)'
            ),
            '3 gate()',
        ),
        (f'{DIRECT_IMPORT}read = flag_state\ndef f():\n    return read(name="a")', '4 read()'),
    ],
)
def test_a_planted_flag_read_in_a_control_is_found(tmp_path, key, source, what):
    """In a function too: a control reads no flag at any time."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(f'{source}\n', encoding='utf-8')

    assert flag_reads_in_controls(sources=[(key, source_path)]) == [f'{key}:{what}']


@pytest.mark.parametrize('key', ['game_engine.py', 'ai_link.py', 'replay_helpers.py', 'replayx.py'])
def test_a_flag_read_elsewhere_passes(tmp_path, key):
    """Only the controls are held to it: the engine and the features read their flags."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(
        f'{DIRECT_IMPORT}def f():\n    return flag_state(name="a")\n', encoding='utf-8'
    )

    assert flag_reads_in_controls(sources=[(key, source_path)]) == []
