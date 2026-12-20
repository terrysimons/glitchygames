"""Every tracked Python file, stub and pyproject.toml is inside what ruff is asked to check.

[tool.ruff] ``include`` lists globs and so replaces ruff's default (``*.py``, ``*.pyi``,
``*.ipynb``, ``pyproject.toml``): a file the list leaves out is never seen by ``ruff check .``,
and no gate checks it. On 2026-12-18 ruff 0.17's RUF201 left 128 findings in the root
pyproject.toml, and 17 files (vulture_whitelist.py, typings/, ansible/) carried 50 more, unseen.
The nox lint and format sessions name their targets too (``noxfile._CODE_DIRS``), so both are held
to the same files here.
"""

from __future__ import annotations

import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import] - runs the interpreter's own ruff, fixed arguments, no shell
import sys
from pathlib import Path

import noxfile

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CHECKED_SUFFIXES = ('.py', '.pyi', '.ipynb')
PROJECT_FILE_NAME = 'pyproject.toml'


def ruff_file_list(*, root: Path) -> set[str]:
    """Return the files `ruff check .` would check under root's settings, relative to root.

    Returns:
        Their paths, in POSIX form.

    """
    completed = subprocess.run(
        [sys.executable, '-m', 'ruff', 'check', '--show-files', '--no-cache', '.'],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return {
        Path(line).resolve().relative_to(root.resolve()).as_posix()
        for line in completed.stdout.splitlines()
        if line.strip()
    }


def files_ruff_would_skip(*, root: Path, tracked: list[str]) -> list[str]:
    """Return the tracked files that ruff is not asked to check.

    Returns:
        The Python files, stubs, notebooks and pyproject.toml files among `tracked` that
        `ruff check .` leaves out, sorted.

    """
    wanted = [
        path
        for path in tracked
        if path.endswith(CHECKED_SUFFIXES) or Path(path).name == PROJECT_FILE_NAME
    ]
    covered = ruff_file_list(root=root)
    return sorted(path for path in wanted if path not in covered)


def test_no_tracked_file_is_outside_ruffs_include():
    """The repository's own settings leave out no tracked .py, .pyi or pyproject.toml."""
    git = shutil.which('git')
    assert git is not None
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed git call
        [git, 'ls-files', '-z'],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    tracked = completed.stdout.split('\0')

    assert (
        files_ruff_would_skip(root=REPOSITORY_ROOT, tracked=[path for path in tracked if path])
        == []
    )


def test_a_file_outside_the_include_list_is_reported(tmp_path):
    """Planted case: an include of only *.py globs leaves out a stub and the settings file."""
    (tmp_path / PROJECT_FILE_NAME).write_text('[tool.ruff]\ninclude = ["*.py"]\n', encoding='utf-8')
    (tmp_path / 'typings').mkdir()
    (tmp_path / 'typings' / 'stub.pyi').write_text('x: int\n', encoding='utf-8')
    (tmp_path / 'code.py').write_text('x = 1\n', encoding='utf-8')

    skipped = files_ruff_would_skip(
        root=tmp_path, tracked=['code.py', 'typings/stub.pyi', PROJECT_FILE_NAME]
    )

    assert skipped == [PROJECT_FILE_NAME, 'typings/stub.pyi']


def test_the_nox_targets_name_the_files_the_include_list_added():
    """The lint and format sessions' targets include each kind of file the include list gained."""
    for target in ('pyproject.toml', 'conftest.py', 'vulture_whitelist.py', 'typings', 'ansible'):
        assert target in noxfile._CODE_DIRS, target
