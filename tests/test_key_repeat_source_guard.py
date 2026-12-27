"""Only the input settings module changes SDL's key repeat or text input.

A widget that takes the focus and a game that sets its own key repeat or text input both go
through ``glitchygames/ui/input_settings.py``, which records what the game had, restores it when
the last widget lets go, tracks the text input state (pygame-ce 2.5.8 has no getter) and does
nothing in an inner context. A direct ``pygame.key.set_repeat``, ``start_text_input`` or
``stop_text_input`` anywhere else in the engine or a workspace member leaves the tracking stale
and brings back bugs/2026-12-13-input-box-leaves-key-repeat-on.md. Same scan as
tests/test_event_blocking_source_guard.py, and the same limit: a call it cannot resolve by name
(``getattr(pygame.key, name)``, a stored function) is not seen.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest

from tests.ast_scanning import PROJECT_ROOT
from tests.workspace_sources import scanned_source_files

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# The files allowed to call them, by the key scanned_source_files gives (relative to the engine),
# each with its reason
ALLOWED_FILES = {
    'ui/input_settings.py': 'the one place: records the game, restores it, tracks text input',
}
KEY_ATTRIBUTES = frozenset({'set_repeat', 'start_text_input', 'stop_text_input'})
# getattr(object, name): fewer arguments cannot name a module
GETATTR_MINIMUM_ARGUMENTS = 2


def _is_pygame_key_module(node: ast.AST) -> bool:
    """Report whether a node is ``pygame.key`` or ``getattr(pygame, 'key')``.

    Returns:
        True for either spelling.

    """
    if isinstance(node, ast.Attribute):
        return node.attr == 'key' and isinstance(node.value, ast.Name) and node.value.id == 'pygame'
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'getattr'
        and len(node.args) >= GETATTR_MINIMUM_ARGUMENTS
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == 'pygame'
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == 'key'
    )


def _key_module_aliases(tree: ast.AST) -> set[str]:
    """Return the names a file binds to ``pygame.key`` (an assignment, ``from pygame import key``).

    Returns:
        Every such name.

    """
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _is_pygame_key_module(node.value):
            aliases.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.ImportFrom) and node.module == 'pygame':
            aliases.update(
                alias.asname or alias.name for alias in node.names if alias.name == 'key'
            )
        elif isinstance(node, ast.Import):
            aliases.update(
                alias.asname for alias in node.names if alias.name == 'pygame.key' and alias.asname
            )
    return aliases


def key_setting_calls(*, source_path: Path) -> list[str]:
    """List each ``set_repeat``/``start_text_input``/``stop_text_input`` call on ``pygame.key``.

    Returns:
        One ``line call`` entry per call, a function imported by name from ``pygame.key`` too.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    aliases = _key_module_aliases(tree)
    imported_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == 'pygame.key'
        for alias in node.names
        if alias.name in KEY_ATTRIBUTES
    }
    calls: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if isinstance(function, ast.Attribute) and function.attr in KEY_ATTRIBUTES:
            module = function.value
            if _is_pygame_key_module(module) or (
                isinstance(module, ast.Name) and module.id in aliases
            ):
                calls.append(f'{node.lineno} {ast.unparse(function)}')
        elif isinstance(function, ast.Name) and function.id in imported_names:
            calls.append(f'{node.lineno} {function.id}')
    return calls


def test_only_the_input_settings_module_changes_key_repeat_or_text_input():
    """No engine or member file but the allowed one calls pygame.key's three setters."""
    offenders = [
        f'{allowlist_key}:{call}'
        for allowlist_key, source_path in scanned_source_files(project_root=PROJECT_ROOT)
        if allowlist_key not in ALLOWED_FILES
        for call in key_setting_calls(source_path=source_path)
    ]

    assert offenders == []


def test_every_allowed_file_still_makes_such_a_call():
    """The allowlist cannot go stale: each named file still calls one."""
    keyed_paths = dict(scanned_source_files(project_root=PROJECT_ROOT))

    for allowed_file in ALLOWED_FILES:
        assert key_setting_calls(source_path=keyed_paths[allowed_file]), allowed_file


def test_the_scan_catches_a_planted_call_in_each_spelling(tmp_path):
    """Direct, through an alias, ``from pygame import key`` and a name imported from it."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(
        'import pygame\n'
        'from pygame import key\n'
        'from pygame.key import start_text_input\n'
        '\n'
        'def direct():\n'
        '    pygame.key.set_repeat(350)\n'
        '\n'
        'def through_an_alias():\n'
        "    keys = getattr(pygame, 'key')\n"
        '    keys.stop_text_input()\n'
        '\n'
        'def through_from_import():\n'
        '    key.set_repeat()\n'
        '    start_text_input()\n'
        '\n'
        'def unrelated():\n'
        '    pygame.key.get_repeat()\n'
        '    other.set_repeat(1)\n',
        encoding='utf-8',
    )

    assert key_setting_calls(source_path=source_path) == [
        '6 pygame.key.set_repeat',
        '10 keys.stop_text_input',
        '13 key.set_repeat',
        '14 start_text_input',
    ]
