"""No comment breaks a ``bugs/`` or ``plans/`` path across two lines.

A comment that cites a bug record or a plan is found again by searching for its path: ``git grep
2026-12-16-a-refused-dropped-sprite-file-carries-on`` missed two comments that wrapped the path at
a hyphen (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md, review Minor 2). So a
comment line whose last word is a ``bugs/`` or ``plans/`` path cut at a hyphen fails: break the
line before the path instead. The path may end its line, or be followed by words or by ``)``,
but ruff's commented-out-code rule (ERA001) reads a line holding only the path and a lone ``)``
as code, so end the sentence on the path's line (``... .md records``) or keep the parenthetical
whole.

Scanned: every Python file under ``src``, ``scripts``, ``tests``, ``browser`` and ``services``,
and ``noxfile.py``; comments only (docstrings and other strings are not). Not seen: a path cut
somewhere other than at a hyphen, and one cut in a string.
"""

from __future__ import annotations

import io
import re
import tokenize

import pytest

from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

SCANNED_DIRECTORIES = ('src', 'scripts', 'tests', 'browser', 'services')
SCANNED_ROOT_FILES = ('noxfile.py',)
# Directories under those that hold no code of ours
SKIPPED_DIRECTORY_NAMES = frozenset({'__pycache__', 'node_modules', '.venv', 'build', 'dist'})
# A comment's last word that is a bug record's or a plan's path cut at a hyphen
CUT_REFERENCE_PATH = re.compile(r'(?:^|[\s(`\'"])(?:bugs|plans)/\S*-$')


def scanned_files() -> list[str]:
    """Return every scanned Python file, relative to the repository, sorted.

    Returns:
        The files' POSIX paths.

    """
    in_directories = (
        path.relative_to(PROJECT_ROOT).as_posix()
        for directory in SCANNED_DIRECTORIES
        for path in (PROJECT_ROOT / directory).rglob('*.py')
        if not SKIPPED_DIRECTORY_NAMES.intersection(path.relative_to(PROJECT_ROOT).parts)
    )
    return sorted([*in_directories, *SCANNED_ROOT_FILES])


def cut_reference_paths(*, source: str) -> list[int]:
    """Return the lines of the comments whose last word is a ``bugs/`` or ``plans/`` path cut short.

    Args:
        source: A Python module's text.

    Returns:
        The line numbers, in order.

    """
    return [
        token.start[0]
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and CUT_REFERENCE_PATH.search(token.string.rstrip())
    ]


@pytest.mark.parametrize(
    ('comment', 'cut'),
    [
        ('# as bugs/2026-12-16-a-refused-dropped-sprite-file-', True),
        ('# (plans/2026-10-24-workspace-', True),
        ('# see `bugs/2026-11-21-sprite-', True),
        ('# bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md records', False),
        ('# (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md)', False),
        ('# bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md', False),
        ('# a word cut at its end-', False),
        ('# subbugs/not-a-path-', False),
    ],
)
def test_a_cut_path_is_told_from_a_whole_one(comment, cut):
    """Only a ``bugs/`` or ``plans/`` path that ends its comment at a hyphen is cut."""
    assert cut_reference_paths(source=f'value = 1  {comment}\n') == ([1] if cut else [])


def test_a_path_in_a_string_is_not_a_comment():
    """Strings are not scanned: a docstring may wrap where it likes."""
    assert cut_reference_paths(source='"""See bugs/2026-12-16-a-\nrefused."""\n') == []


def test_no_comment_cuts_a_bug_or_plan_path():
    """Every comment citing a bug record or a plan keeps the path whole, so a search finds it."""
    found = [
        f'{name}:{line}'
        for name in scanned_files()
        for line in cut_reference_paths(source=(PROJECT_ROOT / name).read_text(encoding='utf-8'))
    ]

    assert not found, (
        'Comments cut a bugs/ or plans/ path at a hyphen; break the line before the path '
        f'instead: {found}'
    )
