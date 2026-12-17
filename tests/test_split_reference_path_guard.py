"""No comment or string breaks a ``bugs/``, ``plans/`` or ``docs/`` path across two lines.

A comment or docstring that cites a bug record, a plan or a doc is found again by searching for
its path: ``git grep 2026-12-16-a-refused-dropped-sprite-file-carries-on`` missed two comments that
wrapped the path at a hyphen (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md, review
Minor 2), and the re-review found about 20 docstrings cut the same way or right after a slash. So a
line fails when its last word is such a path cut short:

- at a hyphen (``bugs/2026-12-16-a-refused-`` then ``dropped-sprite-file-carries-on.md``), or
- right after a slash, when the next line goes on with a file's name (``plans/`` then
  ``future-work.md``): a folder named at a line's end, with words after it, is not a cut.

Break the line before the path instead. In a comment the path may end its line or be followed by
words or by ``)``, but ruff's commented-out-code rule (ERA001) reads a line holding only the path
and a lone ``)`` as code, so end the sentence on the path's line (``... .md records``) or keep the
parenthetical whole.

Read: every comment and every string (docstrings, f-strings and strings joined across lines
included) of each Python file under ``src``, ``scripts``, ``tests``, ``browser``, ``services``,
``ansible`` and ``infra``, and ``noxfile.py``. Not seen: a path cut somewhere other than at a
hyphen or a slash, and Markdown (whose paths wrap nowhere today).
"""

from __future__ import annotations

import io
import re
import tokenize

import pytest

from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

SCANNED_DIRECTORIES = ('src', 'scripts', 'tests', 'browser', 'services', 'ansible', 'infra')
SCANNED_ROOT_FILES = ('noxfile.py',)
# Directories under those that hold no code of ours
SKIPPED_DIRECTORY_NAMES = frozenset({
    '__pycache__',
    'node_modules',
    '.venv',
    'build',
    'dist',
    'cdk.out',
})
# The folders whose files are cited by path
CITED_FOLDERS = '(?:bugs|plans|docs)'
# A line's last word that is a cited path cut at a hyphen
CUT_AT_A_HYPHEN = re.compile(rf'(?:^|[\s(`\'"\[]){CITED_FOLDERS}/\S*-$')
# A line's last word that is a cited path ending in a slash (a cut, when the next line goes on
# with a file's name)
ENDS_AT_A_SLASH = re.compile(rf'(?:^|[\s(`\'"\[]){CITED_FOLDERS}/(?:\S*/)?$')
# A next line's first word that is a file's name: the rest of a path cut after its slash
FILE_NAME_GOING_ON = re.compile(r'^[`(\'"]?[\w.-]+\.(?:md|py|toml|yml|yaml|json|txt)\b')
# A string token's prefix and opening quotes
STRING_OPENING = re.compile(r'^[A-Za-z]*("""|\'\'\'|"|\')')
# The tokens that hold a string's text (an f-string's and a t-string's are split around their
# fields)
STRING_PIECE_TYPES = frozenset({tokenize.FSTRING_MIDDLE, tokenize.TSTRING_MIDDLE})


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


def _text_lines(*, source: str) -> list[tuple[int, str]]:
    """Return each line of text in a module's comments and strings, with its line number.

    Args:
        source: A Python module's text.

    Returns:
        (line number, text) pairs in file order: a comment's text after its ``#``, each line of
        a string's text without its quotes.

    """
    lines: list[tuple[int, str]] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            lines.append((token.start[0], token.string.lstrip('#').strip()))
            continue
        if token.type == tokenize.STRING:
            opening = STRING_OPENING.match(token.string)
            quotes = opening.group(1) if opening else ''
            text = token.string[len(opening.group(0)) if opening else 0 :]
            text = text.removesuffix(quotes)
        elif token.type in STRING_PIECE_TYPES:
            text = token.string
        else:
            continue
        lines.extend(
            (token.start[0] + offset, line.strip()) for offset, line in enumerate(text.split('\n'))
        )
    return lines


def cut_reference_paths(*, source: str) -> list[int]:
    """Return the lines of comments and strings whose last word is a cited path cut short.

    Args:
        source: A Python module's text.

    Returns:
        The line numbers, in order.

    """
    lines = _text_lines(source=source)
    cut: list[int] = []
    for index, (number, text) in enumerate(lines):
        if CUT_AT_A_HYPHEN.search(text):
            cut.append(number)
            continue
        if not ENDS_AT_A_SLASH.search(text) or index + 1 == len(lines):
            continue
        next_number, next_text = lines[index + 1]
        if next_number == number + 1 and FILE_NAME_GOING_ON.match(next_text):
            cut.append(number)
    return cut


@pytest.mark.parametrize(
    ('source', 'cut_lines'),
    [
        ('value = 1  # as bugs/2026-12-16-a-refused-dropped-sprite-file-\n', [1]),
        ('value = 1  # (plans/2026-10-24-workspace-\n', [1]),
        ('value = 1  # see `docs/quality/driver-\n', [1]),
        ('# the list in plans/\n# future-work.md\n', [1]),
        ('"""See bugs/2026-12-16-a-\nrefused.md."""\n', [1]),
        ('"""See the\nplans/\nfuture-work.md row."""\n', [2]),
        ("message = (\n    'see bugs/2026-11-'\n    'x.md'\n)\n", [2]),
        ("message = f'see {name} in bugs/2026-11-\\n'\n", []),
        ('value = 1  # bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md records\n', []),
        ('value = 1  # (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md)\n', []),
        ('# the docs/\n# folder holds them\n', []),
        ('"""Files under plans/\nand bugs/ are read."""\n', []),
        ('value = 1  # a word cut at its end-\n', []),
        ('value = 1  # subbugs/not-a-path-\n', []),
    ],
)
def test_a_cut_path_is_told_from_a_whole_one(source, cut_lines):
    """A path cut at a hyphen, or after a slash before a file's name, in a comment or a string."""
    assert cut_reference_paths(source=source) == cut_lines


def test_an_f_string_s_text_is_read():
    """An f-string's text between its fields is read as a string's."""
    whole = "message = f'{name}: see bugs/2026-11-21-whole.md'\n"
    cut = 'message = f"""{name}: see bugs/2026-11-\n21-cut.md"""\n'

    assert cut_reference_paths(source=whole) == []
    assert cut_reference_paths(source=cut) == [1]


def test_no_comment_or_string_cuts_a_cited_path():
    """Every comment and string citing a bug record, plan or doc keeps the path whole."""
    found = [
        f'{name}:{line}'
        for name in scanned_files()
        for line in cut_reference_paths(source=(PROJECT_ROOT / name).read_text(encoding='utf-8'))
    ]

    assert not found, (
        'Comments or strings cut a bugs/, plans/ or docs/ path; break the line before the path '
        f'instead: {found}'
    )
