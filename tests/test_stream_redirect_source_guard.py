"""No test file or conftest redirects the standard streams with ``contextlib``.

``redirect_stdout`` and ``redirect_stderr`` swap ``sys.stdout`` and ``sys.stderr`` for a block.
The repository runs pytest with live logging (``--log-cli-level=DEBUG``), whose handler suspends
and resumes global capture on each log line it prints (``_pytest/logging.py`` into
``_pytest/capture.py``); resuming puts pytest's own file back on ``sys.stderr``, over the redirect,
so whatever the code under test printed after its first log line is lost and the test sees an
empty string. Such a test passes under ``-s`` and fails in CI.

So this scans every test file and conftest of the repository (the engine's ``tests/`` and every
member's ``tests/`` under ``src/``) for either name, as a call, a ``with`` item or an import, and
fails naming the file and line. Use pytest's ``capsys`` or ``capfd`` instead.

``scripts/`` is not tests: a script's own redirect runs outside pytest's capture and is not
scanned.
"""

from __future__ import annotations

import ast

import pytest

from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

REDIRECT_NAMES = frozenset({'redirect_stdout', 'redirect_stderr'})
MESSAGE = "use pytest's capsys or capfd: live logging overwrites a redirect_stdout/redirect_stderr"
# Folders that hold installed packages or tool caches, not the repository's tests
SKIPPED_FOLDERS = frozenset({'.venv', '.nox', '.git', 'node_modules', '.tox'})


def _is_test_file(*, path) -> bool:
    """Return whether a path is a test module or a conftest."""
    return (
        path.name == 'conftest.py'
        or path.name.startswith('test_')
        or path.name.endswith('_test.py')
    )


def repository_test_files() -> list:
    """Return every test file and conftest of the engine's tests and of each member's tests."""
    roots = [PROJECT_ROOT / 'tests']
    roots.extend(
        folder
        for folder in (PROJECT_ROOT / 'src').rglob('tests')
        if folder.is_dir() and not SKIPPED_FOLDERS.intersection(folder.parts)
    )
    return sorted({
        path for root in roots for path in root.rglob('*.py') if _is_test_file(path=path)
    })


def redirect_lines(*, source: str) -> list[int]:
    """Return the line of each use of redirect_stdout or redirect_stderr in some source.

    Returns:
        The lines, sorted: an import of either name, an attribute (``contextlib.redirect_stdout``)
        or a bare name.

    """
    lines = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            lines.update(node.lineno for alias in node.names if alias.name in REDIRECT_NAMES)
        elif (isinstance(node, ast.Attribute) and node.attr in REDIRECT_NAMES) or (
            isinstance(node, ast.Name) and node.id in REDIRECT_NAMES
        ):
            lines.add(node.lineno)
    return sorted(lines)


def test_the_tests_of_the_engine_and_every_member_are_scanned():
    """An empty scan would pass for any code: the engine's tests and a member's are there."""
    relative = {path.relative_to(PROJECT_ROOT).as_posix() for path in repository_test_files()}

    assert 'tests/test_stream_redirect_source_guard.py' in relative
    assert 'src/demos/mascot-demo-art/tests/conftest.py' in relative
    assert not any(SKIPPED_FOLDERS.intersection(name.split('/')) for name in relative)


@pytest.mark.parametrize(
    'path',
    repository_test_files(),
    ids=lambda path: path.relative_to(PROJECT_ROOT).as_posix(),
)
def test_no_test_redirects_the_standard_streams(path):
    """A test collects output with capsys or capfd, never with a contextlib redirect."""
    found = [
        f'{path.relative_to(PROJECT_ROOT).as_posix()}:{line}'
        for line in redirect_lines(source=path.read_text(encoding='utf-8'))
    ]

    assert found == [], f'{MESSAGE}: {found}'


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('import contextlib\nwith contextlib.redirect_stdout(x):\n    pass\n', [2]),
        ('import contextlib\nwith contextlib.redirect_stderr(x):\n    pass\n', [2]),
        ('from contextlib import redirect_stdout\n', [1]),
        ('from contextlib import redirect_stderr as r\n', [1]),
        ('def f(x):\n    with redirect_stdout(x), redirect_stderr(x):\n        pass\n', [2, 2]),
        ('def test(capsys):\n    capsys.readouterr()\n', []),
        ('import contextlib\nwith contextlib.suppress(OSError):\n    pass\n', []),
    ],
    ids=[
        'attribute-stdout',
        'attribute-stderr',
        'import-stdout',
        'import-stderr-aliased',
        'bare-names',
        'capsys',
        'other-contextlib',
    ],
)
def test_the_scan_finds_every_redirect(source, expected):
    """The guard can fail: each way to redirect a stream is found, capsys is not."""
    assert sorted(set(redirect_lines(source=source))) == sorted(set(expected))
