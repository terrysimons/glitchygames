"""Every tracked Python file, stub and pyproject.toml is inside what ruff is asked to check.

[tool.ruff] ``include`` lists globs and so replaces ruff's default (``*.py``, ``*.pyi``,
``*.ipynb``, ``pyproject.toml``): a file the list leaves out is never seen by ``ruff check .``,
and no gate checks it. On 2026-12-18 ruff 0.17's RUF201 left 128 findings in the root
pyproject.toml, and 17 files (vulture_whitelist.py, typings/, ansible/) carried 50 more, unseen.
The nox lint and format sessions name their targets too (``noxfile._CODE_DIRS``), so both are held
to the same files here.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import noxfile
import pytest

from glitchygames.process import OutputCapture, run_command

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CHECKED_SUFFIXES = ('.py', '.pyi', '.ipynb')
PROJECT_FILE_NAME = 'pyproject.toml'


def ruff_file_list(*, root: Path, targets: list[str] | None = None) -> set[str]:
    """Return the files `ruff check TARGETS` would check under root's settings, relative to root.

    Args:
        root: The folder holding the settings.
        targets: What ruff is given (None: `.`).

    Returns:
        Their paths, in POSIX form.

    """
    completed = run_command(
        command=[
            sys.executable,
            '-m',
            'ruff',
            'check',
            '--show-files',
            '--no-cache',
            *(targets or ['.']),
        ],
        environment=dict(os.environ),
        timeout_seconds=120,
        capture_output=OutputCapture.APART,
        working_directory=root,
    )
    assert completed.returncode == 0, completed.stderr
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
    if not (REPOSITORY_ROOT / '.git').exists():
        pytest.skip('not a git checkout (a source archive): there is no list of tracked files')
    git = shutil.which('git')
    assert git is not None
    completed = run_command(
        command=[git, 'ls-files', '-z'],
        # Without the hook's GIT_DIR and the like, which would point git at another repository
        environment={
            name: value for name, value in os.environ.items() if not name.startswith('GIT_')
        },
        timeout_seconds=60,
        capture_output=OutputCapture.APART,
        working_directory=REPOSITORY_ROOT,
    )
    assert completed.returncode == 0, completed.stderr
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


def test_ruff_leaves_the_pygame_ce_submodule_alone(tmp_path):
    """The project's ruff settings check no file under third_party/, checked out or not.

    The pygame-ce submodule is its own project. Where it was checked out (the main checkout),
    ruff's include list reached its 192 stub files, which no nox target names, and `ruff format .`
    would have rewritten them (bugs/2026-12-22-ruff-reached-into-the-pygame-ce-submodule.md). CI
    checks out no submodule, so this plants one: the project's settings, a stub where the
    submodule's are under its own settings, and a file of the engine's as the control.
    """
    (tmp_path / PROJECT_FILE_NAME).write_text(
        (REPOSITORY_ROOT / PROJECT_FILE_NAME).read_text(encoding='utf-8'), encoding='utf-8'
    )
    # The submodule is a project of its own, with its own settings: under them ruff's default
    # include (stubs too) applies to its folder
    submodule = tmp_path / 'third_party' / 'pygame-ce'
    stub = submodule / 'buildconfig' / 'stubs' / 'pygame'
    stub.mkdir(parents=True)
    (submodule / PROJECT_FILE_NAME).write_text('[tool.ruff]\nline-length = 100\n', encoding='utf-8')
    (stub / '__init__.pyi').write_text('x: int\n', encoding='utf-8')
    engine = tmp_path / 'src' / 'glitchygames'
    engine.mkdir(parents=True)
    (engine / 'engine_file.py').write_text('x = 1\n', encoding='utf-8')

    checked = ruff_file_list(root=tmp_path)

    assert 'src/glitchygames/engine_file.py' in checked
    assert sorted(path for path in checked if path.startswith('third_party/')) == []


def test_the_nox_targets_cover_the_same_files_as_the_include_list():
    """The lint and format sessions' targets and [tool.ruff] include name the same files.

    Compared in full: a file the include list gained that no target names (or the reverse) shows
    here, whichever kind of file it is.
    """
    # The AI service is its own project with its own gate (nox -s lint-ai-service)
    by_include = {
        path
        for path in ruff_file_list(root=REPOSITORY_ROOT)
        if not path.startswith('services/ai-service/')
    }
    by_targets = ruff_file_list(root=REPOSITORY_ROOT, targets=noxfile._CODE_DIRS)

    assert sorted(by_include - by_targets) == []
    assert sorted(by_targets - by_include) == []
