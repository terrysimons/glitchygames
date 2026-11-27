"""Rewrite tests that build typed events through HashableEvent to build the typed class.

plans/2026-11-26-ty-checks-the-tests.md, step 1. ``HashableEvent(pygame.KEYDOWN, ...)`` returns a
``KeyEvent`` at run time (the constructor picks the class ``EVENT_CLASSES`` gives the event type,
``glitchygames/events/base.py``), but a type checker sees a ``HashableEvent`` and refuses it where
a handler declares ``KeyEvent``. This rewrites each construction that names its event type to that
type's class, read from ``EVENT_CLASSES`` itself so it never disagrees with the engine:

- ``HashableEvent(pygame.KEYDOWN, ...)`` becomes ``KeyEvent(pygame.KEYDOWN, ...)``, and the file
  gains ``from glitchygames.events import KeyEvent`` after its module-level imports (unless it
  already imports the name; ``ruff check --fix`` then sorts the imports and drops an unused
  ``HashableEvent``);
- ``HashableEvent(type=pygame.KEYUP, ...)`` becomes ``KeyEvent(type=pygame.KEYUP, ...)``;
- ``events.HashableEvent(pygame.KEYUP, ...)`` becomes ``events.KeyEvent(...)``: the module
  already exports every typed class;
- a type with no class of its own (``pygame.USEREVENT``, a game's event) is left alone, as is a
  construction whose type is in a variable.

Usage, from the repository root::

    uv run python -m scripts.rewrite_typed_test_events            # rewrite every test file
    uv run python -m scripts.rewrite_typed_test_events --check    # list what is left; exit 1
    uv run python -m scripts.rewrite_typed_test_events tests/events/test_key_events.py
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

import pygame

from glitchygames.events.base import EVENT_CLASSES
from scripts.git_checkout import run_git

# A construction that names its event type: an optional module prefix, HashableEvent, the
# opening parenthesis, any space or new line, and pygame.<TYPE> (or type=pygame.<TYPE>)
CONSTRUCTION = re.compile(
    r'(?P<prefix>\b[A-Za-z_]\w*\.)?\bHashableEvent\((?P<space>\s*)(?P<keyword>type=)?'
    r'pygame\.(?P<type>[A-Z_][A-Z0-9_]*)\b'
)
# The command line's description: the module docstring's first line
DESCRIPTION = (
    'Rewrite tests that build typed events through HashableEvent to build the typed class.'
)
# Every test file the repository tracks, the default when no path is given
TEST_FILE_PATTERNS = ('tests/*.py', 'src/*/tests/*.py')


def typed_class_name(*, type_name: str) -> str | None:
    """Return the name of the class the engine gives a pygame event type, or None.

    Returns:
        str | None: The class name, or None for a type with no class of its own.

    """
    event_type = getattr(pygame, type_name, None)
    if not isinstance(event_type, int):
        return None
    event_class = EVENT_CLASSES.get(event_type)
    return None if event_class is None else event_class.__name__


def _imported_names(*, tree: ast.Module) -> set[str]:
    """Return every name the module imports at any level.

    Returns:
        set[str]: The names.

    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(alias.asname or alias.name.split('.')[0] for alias in node.names)
    return names


def _line_after_module_imports(*, tree: ast.Module) -> int:
    """Return the line (1-based) after the module's last top-level import.

    Returns:
        int: The line to insert before.

    """
    last = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last = node.end_lineno or node.lineno
    return last + 1


def rewritten_source(*, text: str) -> str:
    """Return a test file's text with every typed construction rewritten (see the module doc).

    Returns:
        str: The new text (the same text when nothing changes).

    """
    needed: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        class_name = typed_class_name(type_name=match['type'])
        if class_name is None:
            return match[0]
        prefix = match['prefix'] or ''
        if not prefix:
            needed.add(class_name)
        keyword = match['keyword'] or ''
        return f'{prefix}{class_name}({match["space"]}{keyword}pygame.{match["type"]}'

    rewritten = CONSTRUCTION.sub(replace, text)
    missing = sorted(needed - _imported_names(tree=ast.parse(text)))
    if not missing:
        return rewritten
    lines = rewritten.splitlines(keepends=True)
    insert_at = _line_after_module_imports(tree=ast.parse(rewritten)) - 1
    lines.insert(insert_at, f'from glitchygames.events import {", ".join(missing)}\n')
    return ''.join(lines)


def untyped_constructions(*, text: str) -> list[str]:
    """Return each construction a rewrite would change, as 'LINE: OLD -> CLASS'.

    Returns:
        list[str]: The constructions, in file order (empty when none is left).

    """
    found: list[str] = []
    for match in CONSTRUCTION.finditer(text):
        class_name = typed_class_name(type_name=match['type'])
        if class_name is None:
            continue
        line = text.count('\n', 0, match.start()) + 1
        old = f'{match["prefix"] or ""}HashableEvent({match["keyword"] or ""}pygame.{match["type"]}'
        found.append(f'{line}: {old} -> {class_name}')
    return found


def _test_files() -> list[Path]:
    """Return every tracked test file (run from the repository root).

    Returns:
        list[Path]: The files.

    Raises:
        RuntimeError: When git cannot list them.

    """
    exit_code, output = run_git(arguments=['ls-files', *TEST_FILE_PATTERNS], directory=Path.cwd())
    if exit_code != 0:
        message = f'git ls-files failed: {output.strip()}'
        raise RuntimeError(message)
    return [Path(path) for path in output.split()]


def run(*, arguments: list[str]) -> int:
    """Rewrite (or, with --check, list) the files' typed constructions.

    Returns:
        int: 0, or 1 when --check found a construction left.

    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument('paths', nargs='*', type=Path, help='files (default: every test file)')
    parser.add_argument('--check', action='store_true', help='list what is left; change nothing')
    options = parser.parse_args(arguments)
    left = 0
    for path in options.paths or _test_files():
        text = path.read_text(encoding='utf-8')
        if options.check:
            for construction in untyped_constructions(text=text):
                sys.stdout.write(f'{path}:{construction}\n')
                left += 1
            continue
        rewritten = rewritten_source(text=text)
        if rewritten != text:
            path.write_text(rewritten, encoding='utf-8')
            sys.stdout.write(f'rewrote {path}\n')
    return 1 if left else 0


def main() -> None:
    """Run from the command line."""
    sys.exit(run(arguments=sys.argv[1:]))


if __name__ == '__main__':
    main()
