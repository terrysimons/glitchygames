"""The repository has one sprite writer and no repair rules outside the loader (a source scan).

Sprite clean-up Task 5b step 3 (plans/2026-11-25-sprite-cleanup.md): every sprite text is written
by the engine's one writer, ``glitchygames.sprites.sprite_toml.write_sprite_toml`` (which
``AnimatedSprite.to_text`` uses), and read by its one loader, which repairs and reports. A module
that builds sprite text by hand starts it with ``sprite_header_text()``, so a call to it anywhere
but the writer's own module is a hand writer; a module-level name ending in ``_CORRECTIONS`` is a
table of pixel-row repairs of its own (the AI path's ``PIXEL_ROWS_CORRECTIONS``, removed in that
step). The scan reads every Python file under ``src/`` but the members' tests, with ``ast``.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The one module that may write a sprite header: the writer itself
WRITER_MODULE = PROJECT_ROOT / 'src' / 'glitchygames' / 'sprites' / 'sprite_toml.py'
HEADER_FUNCTION = 'sprite_header_text'
CORRECTIONS_SUFFIX = '_CORRECTIONS'


def source_files() -> list[Path]:
    """Return every Python source file under ``src/``, the members' tests left out.

    Returns:
        list[Path]: The files, sorted.

    """
    return sorted(
        path for path in (PROJECT_ROOT / 'src').rglob('*.py') if 'tests' not in path.parts
    )


def one_writer_problems(*, files: list[Path]) -> list[str]:
    """Return one line per hand-built sprite text or repair table found in the files.

    Returns:
        list[str]: ``path:line: what``, empty when there is none.

    """
    problems: list[str] = []
    for path in files:
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and path != WRITER_MODULE:
                function = node.func
                name = (
                    function.attr
                    if isinstance(function, ast.Attribute)
                    else getattr(function, 'id', '')
                )
                if name == HEADER_FUNCTION:
                    problems.append(
                        f'{path}:{node.lineno}: builds sprite text by hand ({HEADER_FUNCTION}()); '
                        'write it with write_sprite_toml or AnimatedSprite.to_text'
                    )
        problems.extend(
            f'{path}:{node.lineno}: {target.id} is a repair table of its own; quote the '
            "loader's repairs (sprite_text.pixel_row_repairs_of_text)"
            for node in tree.body
            if isinstance(node, (ast.Assign, ast.AnnAssign))
            # An annotated table (NAME: type = ...) is one too, so both forms are read
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            if isinstance(target, ast.Name) and target.id.endswith(CORRECTIONS_SUFFIX)
        )
    return problems


def test_sprite_text_has_one_writer_and_the_loader_has_the_only_repairs():
    """No source file but the writer builds sprite text, and none keeps its own repair table."""
    assert one_writer_problems(files=source_files()) == []


def test_the_scan_finds_a_hand_writer_and_a_repair_table(tmp_path):
    """Planted violations are found, each naming its file and line."""
    planted = tmp_path / 'planted.py'
    planted.write_text(
        'from glitchygames.sprites import sprite_toml\n'
        'PIXEL_ROWS_CORRECTIONS = ()\n'
        'text = sprite_toml.sprite_header_text()\n'
        'ROW_CORRECTIONS: tuple[str, ...] = ()\n',
        encoding='utf-8',
    )

    problems = one_writer_problems(files=[planted])

    assert [problem.split(': ', 1)[0] for problem in problems] == [
        f'{planted}:3',
        f'{planted}:2',
        f'{planted}:4',
    ]


def test_the_scan_reads_files_from_every_member():
    """The scan covers the engine and the members (an empty list would pass anything)."""
    files = source_files()

    assert WRITER_MODULE in files
    assert any('bitmappy' in path.parts for path in files)
    assert not any('tests' in path.parts for path in files)
