"""Only ``SceneManager.quit_game`` posts a QUIT: every quit asked for goes through it.

``scene_manager.quit()`` (``quit_game``) posts no QUIT while SDL's repeat of a held key is being
delivered, so a key held with key repeat on asks to quit once, for its press
(bugs/2026-12-19-holding-esc-on-the-pause-screen-asks-to-quit-on-every-repeat.md). A QUIT event
built anywhere else in the engine or a workspace member would skip that. The scan finds every
``Event(...)`` call (``pygame.event.Event``, an ``Event`` imported by name, any attribute named
``Event``) whose type is ``QUIT`` (``pygame.QUIT``, ``pygame.locals.QUIT``, a ``QUIT`` imported by
name), given as the first argument, as ``type=``, or as a ``'type'`` key of a dict literal unpacked
into it (``**{'type': QUIT}``), by the function it is in. Its limit: a type it cannot resolve by
name (the number 256, a stored constant, a dict built elsewhere) is not seen.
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

# The functions allowed to build a QUIT, by (the key scanned_source_files gives, the function's
# name), each with its reason
ALLOWED_FUNCTIONS = {
    ('scenes/scene.py', 'quit_game'): 'the one place a quit is asked for: it skips key repeats',
    ('engine/game_engine.py', '_hand_back_power_on'): (
        "the player's own window close during the CRT power-on sequence, posted again as the "
        "player's input (post_input_event, recorded), not a quit the game asks for: quit() would "
        "post it as the engine's own event"
    ),
}
EVENT_NAME = 'Event'
QUIT_NAME = 'QUIT'


def _is_quit_type(node: ast.AST) -> bool:
    """Report whether a node names the QUIT event type: ``QUIT`` or any ``....QUIT``.

    Returns:
        True for either spelling.

    """
    if isinstance(node, ast.Name):
        return node.id == QUIT_NAME
    return isinstance(node, ast.Attribute) and node.attr == QUIT_NAME


def _is_event_constructor(node: ast.AST) -> bool:
    """Report whether a call's function is ``Event`` or any ``....Event``.

    Returns:
        True for either spelling.

    """
    if isinstance(node, ast.Name):
        return node.id == EVENT_NAME
    return isinstance(node, ast.Attribute) and node.attr == EVENT_NAME


def _gives_quit_type(call: ast.Call) -> bool:
    """Report whether an ``Event(...)`` call's type is QUIT, however the type is given.

    Returns:
        True for the first argument, ``type=``, or ``**{'type': ...}`` naming QUIT.

    """
    if call.args and _is_quit_type(call.args[0]):
        return True
    for keyword in call.keywords:
        if keyword.arg == 'type' and _is_quit_type(keyword.value):
            return True
        if keyword.arg is None and isinstance(keyword.value, ast.Dict):
            for key, value in zip(keyword.value.keys, keyword.value.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == 'type' and _is_quit_type(value):
                    return True
    return False


def quit_events_built(*, source_path: Path) -> list[tuple[str, int]]:
    """List each QUIT event a file builds, with the function it is built in.

    Returns:
        ``(function name, line)`` per QUIT built; ``<module>`` outside any function.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'), filename=str(source_path))
    built: list[tuple[str, int]] = []

    def visit(node: ast.AST, function_name: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child.name)
                continue
            if (
                isinstance(child, ast.Call)
                and _is_event_constructor(child.func)
                and _gives_quit_type(child)
            ):
                built.append((function_name, child.lineno))
            visit(child, function_name)

    visit(tree, '<module>')
    return built


def test_only_quit_game_posts_a_quit():
    """No engine or member function but the allowed ones builds a QUIT event."""
    offenders = [
        f'{allowlist_key}:{line} {function_name}'
        for allowlist_key, source_path in scanned_source_files(project_root=PROJECT_ROOT)
        for function_name, line in quit_events_built(source_path=source_path)
        if (allowlist_key, function_name) not in ALLOWED_FUNCTIONS
    ]

    assert offenders == []


def test_every_allowed_function_still_builds_one():
    """The allowlist cannot go stale: each named function still builds a QUIT."""
    keyed_paths = dict(scanned_source_files(project_root=PROJECT_ROOT))

    for allowed_file, allowed_function in ALLOWED_FUNCTIONS:
        functions = {
            function_name
            for function_name, _line in quit_events_built(source_path=keyed_paths[allowed_file])
        }
        assert allowed_function in functions, (allowed_file, allowed_function)


def test_the_scan_catches_a_planted_quit_in_each_spelling(tmp_path):
    """``pygame.event.Event``, ``Event`` and ``QUIT`` by name, ``type=``, ``**{'type': ...}``."""
    source_path = tmp_path / 'planted.py'
    source_path.write_text(
        'import pygame\n'
        'from pygame.event import Event\n'
        'from pygame.locals import QUIT\n'
        '\n'
        'def direct():\n'
        '    pygame.event.post(pygame.event.Event(pygame.QUIT))\n'
        '\n'
        'class Scene:\n'
        '    def by_name(self):\n'
        '        post_event(Event(QUIT, {}))\n'
        '\n'
        '        def inner():\n'
        '            return pygame.event.Event(pygame.locals.QUIT)\n'
        '\n'
        'AT_IMPORT = Event(pygame.QUIT)\n'
        '\n'
        'def by_keyword():\n'
        '    post_event(pygame.event.Event(type=pygame.QUIT))\n'
        '\n'
        'def by_unpacked_dict():\n'
        "    post_event(Event(**{'type': QUIT, 'reason': 'planted'}))\n",
        encoding='utf-8',
    )

    assert quit_events_built(source_path=source_path) == [
        ('direct', 6),
        ('by_name', 10),
        ('inner', 13),
        ('<module>', 15),
        ('by_keyword', 18),
        ('by_unpacked_dict', 21),
    ]


def test_the_scan_leaves_other_events_and_quit_comparisons_alone(tmp_path):
    """Another event type, and code that only reads QUIT, are not a QUIT posted."""
    source_path = tmp_path / 'clean.py'
    source_path.write_text(
        'import pygame\n'
        '\n'
        'def handle(event):\n'
        '    if event.type == pygame.QUIT:\n'
        '        return pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q)\n'
        '    if event.type == pygame.KEYUP:\n'
        '        return pygame.event.Event(type=pygame.KEYDOWN, key=pygame.K_q)\n'
        "    return pygame.event.Event(**{'type': pygame.KEYUP}, reason=pygame.QUIT)\n",
        encoding='utf-8',
    )

    assert quit_events_built(source_path=source_path) == []
