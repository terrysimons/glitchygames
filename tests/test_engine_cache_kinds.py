"""The engine's list of persisted caches is whole (src/glitchygames/engine_cache_kinds.py).

The browser page keeps every persisted cache in IndexedDB by iterating ``ENGINE_CACHE_KINDS``, so
a cache missing from that list is silently never persisted (the sprite root once was only by
accident, when a sound or font write flushed after it). The defect class: a cache kind whose
mount or write-back is wired by hand, so a new kind can be missed. The invariant, in two parts:

- every ``GLITCHYGAMES_<KIND>_CACHE_ROOT`` variable the engine's source names is
  some listed kind's root variable, and each listed kind's variable is named in the source
  (here, by a source scan: the variables are string constants, found whatever module holds them);
- the page's wiring touches every listed kind (tests/test_browser_storage.py: a kind added to the
  list is mounted and flushed with no other edit).
"""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING

from glitchygames.engine_cache_kinds import ENGINE_CACHE_KINDS
from tests.ast_scanning import PROJECT_ROOT
from tests.engine_source import ENGINE_DIRECTORY

if TYPE_CHECKING:
    from pathlib import Path

CACHE_ROOT_VARIABLE_PATTERN = re.compile(r'GLITCHYGAMES_[A-Z]+_CACHE_ROOT')


def cache_root_variables_named_in(*, source_path: Path) -> set[str]:
    """Find each string constant in a file that is exactly a cache root variable's name.

    Docstrings and messages that mention a variable among other words are not exactly one, so
    only a variable named as a value (its declaration, a ``setenv`` call) counts.

    Args:
        source_path: A Python source file.

    Returns:
        The variable names found.
    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and CACHE_ROOT_VARIABLE_PATTERN.fullmatch(node.value)
    }


def test_every_cache_root_variable_in_the_source_is_a_listed_kinds():
    """No ``GLITCHYGAMES_*_CACHE_ROOT`` variable exists that the browser page does not persist.

    The engine's source only: an engine test never reaches the workspace (scripts/), and a member
    reads these variables through the engine, naming none of its own.
    """
    named: set[str] = set()
    for path in sorted((PROJECT_ROOT / ENGINE_DIRECTORY).rglob('*.py')):
        named |= cache_root_variables_named_in(source_path=path)

    listed = {kind.root_variable for kind in ENGINE_CACHE_KINDS}

    assert named == listed


def test_the_scan_finds_a_variable_a_file_declares_and_ignores_prose(tmp_path: Path):
    """The scan reads a constant that is exactly a variable's name, not a docstring's mention."""
    source = tmp_path / 'cache.py'
    source.write_text(
        '"""Reads GLITCHYGAMES_SOUND_CACHE_ROOT among other words."""\n'
        "OTHER_CACHE_ROOT_VARIABLE = 'GLITCHYGAMES_OTHER_CACHE_ROOT'\n"
        "NOT_ONE = 'GLITCHYGAMES_FONT_CACHE_READ_ONLY_ROOT'\n",
        encoding='utf-8',
    )

    assert cache_root_variables_named_in(source_path=source) == {'GLITCHYGAMES_OTHER_CACHE_ROOT'}


def test_each_kind_has_its_own_name_and_variable():
    """Two kinds never share a name or a root variable, so one cannot hide another."""
    names = [kind.name for kind in ENGINE_CACHE_KINDS]
    variables = [kind.root_variable for kind in ENGINE_CACHE_KINDS]

    assert len(set(names)) == len(names)
    assert len(set(variables)) == len(variables)
    assert names == ['sound', 'font', 'sprite']
