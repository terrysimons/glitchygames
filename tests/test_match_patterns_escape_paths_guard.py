r"""A ``match=`` pattern that holds a file path is escaped with ``re.escape``.

``pytest.raises(..., match=...)`` and ``pytest.warns(..., match=...)`` take a regular expression
searched in the message. A path makes a poor pattern on Windows: its backslashes are regex
escapes (``C:\Users\runner`` is "bad escape \U"), so the test errors on the Windows runner
and passes on every other machine. Windows CI found one such test in the performance-row
migration's tests (``match=str(refused)``, job 9117, 2026-12-28), and the sweep found more.

So this scans every test file and conftest of the repository (``repository_test_files``, and
``infra/tests``) for a ``match=`` argument that builds its pattern from a path, outside any
``re.escape(...)`` call. A path here is one of:

- a call of ``str(...)``, ``repr(...)``, ``os.fspath(...)`` or ``.as_posix()``: whatever it
  turns into text may be a path, so it is escaped even when it is a number;
- a ``/`` join (``tmp_path / 'x'``) or a ``Path(...)``/``PurePath(...)``/``PureWindowsPath(...)``
  call;
- a name or attribute (not an ALL-CAPS constant) with ``path``, ``directory``, ``folder``,
  ``file``, ``checkout``, ``worktree``, ``clone``, ``root`` or ``location`` as one of its
  ``_``-separated words (``tmp_path``, ``refused_directory``), alone or as a placeholder of an
  f-string.

What it cannot see: a pattern held in another name (``match=message`` where ``message`` was
built from a path elsewhere), a path under a name without those words, and a pattern built by a
helper. Those stay with the reader; a pattern that is a path says so in its name.

Class B of the same Windows run (a fixture written in text mode, then compared as bytes) is not
guarded: the write and the comparison sit in different statements, often in different helpers,
so no scan of the syntax tells a text fixture that is read back as text from one compared as
bytes without many false alarms or misses.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.ast_scanning import PROJECT_ROOT, repository_test_files

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# What turns a value into text that may be a path
TEXT_CALLS = frozenset({'str', 'repr', 'fspath', 'as_posix'})
PATH_CONSTRUCTORS = frozenset({'Path', 'PurePath', 'PurePosixPath', 'PureWindowsPath'})
# Words of a name that mark it as holding a path
PATH_WORDS = frozenset({
    'path',
    'paths',
    'directory',
    'folder',
    'file',
    'checkout',
    'worktree',
    'clone',
    'root',
    'location',
})
MESSAGE = (
    'a match= pattern is a regular expression, and a Windows path in it breaks on its '
    'backslashes: wrap the path in re.escape(...)'
)


def _called_name(*, call: ast.Call) -> str:
    """Return the last name a call is made through (``os.fspath`` gives ``fspath``)."""
    function = call.func
    if isinstance(function, ast.Attribute):
        return function.attr
    if isinstance(function, ast.Name):
        return function.id
    return ''


def _is_re_escape(*, node: ast.AST) -> bool:
    """Tell whether a node is a call of ``re.escape`` (or a bare ``escape``)."""
    return isinstance(node, ast.Call) and _called_name(call=node) == 'escape'


def _names_a_path(*, name: str) -> bool:
    """Tell whether a name holds a path: a word of it says so, and it is no constant.

    An ALL-CAPS name is a module constant, such as an environment variable's name
    (``FONT_CACHE_ROOT_VARIABLE``): text without a path.

    Returns:
        True when it does.

    """
    return not name.isupper() and bool(PATH_WORDS.intersection(name.lower().split('_')))


def _holds_a_path(*, node: ast.AST) -> bool:
    """Tell whether a node, taken alone, is a path or the text of one."""
    if isinstance(node, ast.Call):
        name = _called_name(call=node)
        return name in TEXT_CALLS or name in PATH_CONSTRUCTORS
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Div)
    if isinstance(node, ast.Name):
        return _names_a_path(name=node.id)
    if isinstance(node, ast.Attribute):
        return _names_a_path(name=node.attr)
    return False


def _unescaped_path(*, node: ast.AST) -> bool:
    """Tell whether a pattern expression holds a path outside every ``re.escape`` call."""
    if _is_re_escape(node=node):
        return False
    if _holds_a_path(node=node):
        return True
    if isinstance(node, ast.JoinedStr):
        return any(
            _unescaped_path(node=part.value)
            for part in node.values
            if isinstance(part, ast.FormattedValue)
        )
    if isinstance(node, ast.BinOp):
        return _unescaped_path(node=node.left) or _unescaped_path(node=node.right)
    if isinstance(node, (ast.Tuple, ast.List)):
        return any(_unescaped_path(node=element) for element in node.elts)
    return False


def unescaped_path_patterns(*, source: str) -> list[int]:
    """Return the line of every ``match=`` argument that holds a path outside ``re.escape``.

    Returns:
        The line numbers, in order.

    """
    return sorted(
        keyword.value.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == 'match' and _unescaped_path(node=keyword.value)
    )


def _scanned_files() -> list[Path]:
    """Return the repository's test files and the website project's."""
    return sorted({
        *repository_test_files(project_root=PROJECT_ROOT),
        *(PROJECT_ROOT / 'infra' / 'tests').rglob('*.py'),
    })


@pytest.mark.parametrize(
    'path',
    _scanned_files(),
    ids=lambda path: path.relative_to(PROJECT_ROOT).as_posix(),
)
def test_no_match_pattern_holds_an_unescaped_path(path):
    """Every test file wraps a path in its match= pattern in re.escape."""
    found = [
        f'{path.relative_to(PROJECT_ROOT).as_posix()}:{line}'
        for line in unescaped_path_patterns(source=path.read_text(encoding='utf-8'))
    ]

    assert found == [], f'{MESSAGE}: {found}'


@pytest.mark.parametrize(
    'pattern',
    [
        'str(refused)',
        'str(level)',
        'repr(value)',
        'os.fspath(target)',
        'refused.as_posix()',
        'tmp_path / "missing"',
        'Path("a") / "b"',
        'PureWindowsPath("C:/x")',
        'tmp_path',
        'self.checkout_directory',
        'f"{tmp_path}: not a checkout"',
        'f"line {str(number)}"',
        'f"{directory}.*refused"',
        'f"not {re.escape(name)} in {folder}"',
        'rf"^{str(source)}$"',
    ],
)
def test_a_planted_unescaped_path_is_found(pattern):
    """Each way of putting a path into a pattern without re.escape is flagged."""
    source = (
        f'def test_one():\n    with pytest.raises(ValueError, match={pattern}):\n        run()\n'
    )

    assert unescaped_path_patterns(source=source) == [2]


@pytest.mark.parametrize(
    'pattern',
    [
        're.escape(str(refused))',
        'escape(str(refused))',
        'f"{re.escape(str(source))}: refused"',
        'rf"^{re.escape(str(tmp_path / \'x\'))}$"',
        'r"landed\\.json"',
        '"line 2"',
        'message',
        'f"line {count}"',
        'f"{variable}.*output"',
        're.escape(tmp_path.as_posix()) + "$"',
    ],
)
def test_an_escaped_or_pathless_pattern_passes(pattern):
    """A path inside re.escape, and a pattern with no path, are left alone."""
    source = (
        f'def test_one():\n    with pytest.raises(ValueError, match={pattern}):\n        run()\n'
    )

    assert unescaped_path_patterns(source=source) == []


def test_a_warns_and_a_second_call_are_scanned_too():
    """pytest.warns and any call taking match= are covered, and each bad line is reported."""
    source = (
        'def test_one():\n'
        '    with pytest.warns(UserWarning, match=str(a)):\n'
        '        run()\n'
        '    with pytest.raises(ValueError, match=re.escape(str(b))):\n'
        '        run()\n'
        '    with pytest.raises(ValueError, match=str(c)):\n'
        '        run()\n'
    )

    assert unescaped_path_patterns(source=source) == [2, 6]
