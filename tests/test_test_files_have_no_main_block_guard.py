"""No test file or conftest has an ``if __name__ == '__main__':`` block.

pytest collects a test module; nobody runs it as a script. A block at its end that calls
``pytest.main`` or ``unittest.main`` (or its own tests) is a dead entry point: it runs the same
tests twice over when someone does run the file, and a block that runs real code (a demo, a
measurement) hides a script that no test ever runs. Real code belongs in a collected test (a
``benchmark`` or ``heavy`` mark if it is slow) or in ``scripts/``; the multi-ball scripts were
converted that way (tests/benchmarks/test_multi_ball_benchmarks.py).

So this scans every test file and conftest of the repository (the engine's ``tests/`` and every
member's ``tests/`` under ``src/``) for a ``__name__ == '__main__'`` test (either way round) in
the module's own statements, at any depth (inside a ``try`` or a function too), and fails naming
the file and line. A block inside a string (a child process's source a test writes out) is not
code of the file and is not found. Helpers that are not test files (``tests/child_scans.py``,
the probes) are commands of their own and keep theirs.
"""

from __future__ import annotations

import ast

import pytest

from tests.ast_scanning import PROJECT_ROOT, SKIPPED_FOLDERS, repository_test_files

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

MESSAGE = (
    'a test file is collected, never run as a script: delete the block, or turn what it runs '
    'into a collected test'
)


def _is_main_comparison(*, test: ast.expr) -> bool:
    """Tell whether an expression compares ``__name__`` with ``'__main__'``.

    Returns:
        True for ``__name__ == '__main__'``, either way round.

    """
    if not isinstance(test, ast.Compare) or len(test.comparators) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq):
        return False
    sides = [test.left, test.comparators[0]]
    names = [side.id for side in sides if isinstance(side, ast.Name)]
    constants = [side.value for side in sides if isinstance(side, ast.Constant)]
    return names == ['__name__'] and constants == ['__main__']


def main_block_lines(*, source: str) -> list[int]:
    """Return the line of each ``if __name__ == '__main__':`` in some source.

    Returns:
        The lines, sorted.

    """
    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.If) and _is_main_comparison(test=node.test)
    )


def test_the_tests_of_the_engine_and_every_member_are_scanned():
    """An empty scan would pass for any code: the engine's tests and a member's are there."""
    relative = {
        path.relative_to(PROJECT_ROOT).as_posix()
        for path in repository_test_files(project_root=PROJECT_ROOT)
    }
    assert 'tests/test_test_files_have_no_main_block_guard.py' in relative
    assert 'src/demos/mascot-demo-art/tests/conftest.py' in relative
    assert any(name.startswith('src/apps/bitmappy/tests/test_') for name in relative)
    assert not any(SKIPPED_FOLDERS.intersection(name.split('/')) for name in relative)


@pytest.mark.parametrize(
    'path',
    repository_test_files(project_root=PROJECT_ROOT),
    ids=lambda path: path.relative_to(PROJECT_ROOT).as_posix(),
)
def test_no_test_file_has_a_main_block(path):
    """A test file ends with its tests, not with an entry point."""
    found = [
        f'{path.relative_to(PROJECT_ROOT).as_posix()}:{line}'
        for line in main_block_lines(source=path.read_text(encoding='utf-8'))
    ]
    assert found == [], f'{MESSAGE}: {found}'


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ("import pytest\n\nif __name__ == '__main__':\n    pytest.main([__file__])\n", [3]),
        ('if __name__ == "__main__":\n    unittest.main()\n', [1]),
        ("if '__main__' == __name__:\n    run()\n", [1]),
        ("def test_a():\n    pass\n\n\nif __name__ == '__main__':\n    test_a()\n\n\nX = 1\n", [5]),
        ("try:\n    pass\nfinally:\n    if __name__ == '__main__':\n        run()\n", [4]),
        ('SOURCE = """\nif __name__ == \'__main__\':\n    run()\n"""\n', []),
        ("if __name__ != '__main__':\n    pass\n", []),
        ("if __name__ == 'other':\n    pass\n", []),
        ('def test_a():\n    assert __name__\n', []),
    ],
    ids=[
        'pytest-main',
        'double-quotes',
        'reversed',
        'mid-file',
        'nested',
        'inside-a-string',
        'not-equal',
        'another-name',
        'no-block',
    ],
)
def test_the_scan_finds_every_main_block(source, expected):
    """The guard can fail: each spelling of the block is found, a string holding one is not."""
    assert main_block_lines(source=source) == expected
