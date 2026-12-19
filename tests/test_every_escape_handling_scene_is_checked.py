"""Every game's scene that handles keys itself has one Esc counted through the engine.

One Esc, pressed then let go, asks to quit at most once. The pause and game-over screens asked
twice: they quit on Esc's press, and the base scene's quit on its release asked again
(bugs/2026-12-19-escape-on-the-pause-or-game-over-screen-asks-to-quit-twice.md). The engine's
half of the check is tests/scenes/builtin_scenes/test_pause_screen.py
(``TestOneEscapeAsksToQuitAtMostOnce``, every built-in scene). This is the members' half: a scene
that overrides ``on_key_down_event`` or ``on_key_up_event`` can change what Esc does, so each
such scene class of a game, demo or app must be named in one of its member's test files that
counts Esc's quits with ``RunningGame.quits_asked_for_by`` (a subclass named there counts for its
base). A root test may not import a member (tests/test_suite_collection.py), so the scan reads the
source.

What it cannot see: that the file's count is of that scene (a file that names two scenes and counts
one passes for both), and a scene whose key handlers come from a mixin outside the member. A class
is a scene when one of its bases, or a base of theirs within the member, is named ``...Scene``.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

import pytest
from scripts.workspace_packages import workspace_members

from tests.ast_scanning import PROJECT_ROOT
from tests.workspace_sources import write_project_with_member_module

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.workspace_packages import WorkspaceMember

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

KEY_HANDLERS = frozenset({'on_key_down_event', 'on_key_up_event'})
COUNTING_CALL = 'quits_asked_for_by'


def _base_names(node: ast.ClassDef) -> set[str]:
    """Name each of a class's bases by its last part (``scene.Scene`` is ``Scene``)."""
    return {
        base.id if isinstance(base, ast.Name) else ast.unparse(base).rsplit('.', maxsplit=1)[-1]
        for base in node.bases
    }


def _member_classes(*, member: WorkspaceMember) -> dict[str, tuple[set[str], bool, str]]:
    """Read every class of a member's packages.

    Returns:
        Class name -> (its base names, whether it defines a key handler, ``<file>:<line>``).

    """
    classes: dict[str, tuple[set[str], bool, str]] = {}
    for package in member.package_relative_paths:
        for source in sorted((member.directory / package).rglob('*.py')):
            tree = ast.parse(source.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    defines_key_handler = any(
                        isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef)
                        and statement.name in KEY_HANDLERS
                        for statement in node.body
                    )
                    where = f'{source.relative_to(member.directory).as_posix()}:{node.lineno}'
                    classes[node.name] = (_base_names(node), defines_key_handler, where)
    return classes


def _is_scene(*, name: str, classes: dict[str, tuple[set[str], bool, str]]) -> bool:
    """Report whether a class derives, through the member's own classes, from a ``...Scene``."""
    waiting = [name]
    seen: set[str] = set()
    while waiting:
        current = waiting.pop()
        if current in seen:
            continue
        seen.add(current)
        bases = classes[current][0] if current in classes else set()
        if any(base.endswith('Scene') for base in bases):
            return True
        waiting.extend(base for base in bases if base in classes)
    return False


def _names_in_counting_test_files(*, member: WorkspaceMember) -> set[str]:
    """Every name the member's test files that call ``quits_asked_for_by`` use.

    Returns:
        The names: plain names and attributes' last parts (``dt_demo.Game`` gives ``Game``).

    """
    names: set[str] = set()
    tests_directory = member.directory / 'tests'
    for test_file in sorted(tests_directory.rglob('*.py')) if tests_directory.is_dir() else []:
        tree = ast.parse(test_file.read_text(encoding='utf-8'))
        file_names = {
            node.id if isinstance(node, ast.Name) else node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Name | ast.Attribute)
        }
        if COUNTING_CALL in file_names:
            names |= file_names
    return names


def unchecked_escape_handling_scenes(*, project_root: Path) -> list[str]:
    """List every member scene class with a key handler that no Esc-counting test file names.

    Args:
        project_root: The repository.

    Returns:
        ``<member directory>/<file>:<line>: <class>`` for each, sorted.

    """
    findings: list[str] = []
    for member in workspace_members(project_root=project_root):
        classes = _member_classes(member=member)
        named = _names_in_counting_test_files(member=member)
        for name, (_bases, defines_key_handler, where) in classes.items():
            if not defines_key_handler or not _is_scene(name=name, classes=classes):
                continue
            # A subclass named in a counting file runs the base's handlers too
            covering = {name} | {
                other
                for other in classes
                if other != name and name in _ancestors(name=other, classes=classes)
            }
            if not covering & named:
                directory = member.directory.relative_to(project_root).as_posix()
                findings.append(f'{directory}/{where}: {name}')
    return sorted(findings)


def _ancestors(*, name: str, classes: dict[str, tuple[set[str], bool, str]]) -> set[str]:
    """Every class of the member that a class derives from, at any depth."""
    found: set[str] = set()
    waiting = list(classes[name][0])
    while waiting:
        current = waiting.pop()
        if current in found or current not in classes:
            continue
        found.add(current)
        waiting.extend(classes[current][0])
    return found


def test_every_members_key_handling_scene_has_one_escape_counted():
    """Each game's, demo's and app's scene with its own key handlers counts one Esc's quits."""
    assert unchecked_escape_handling_scenes(project_root=PROJECT_ROOT) == []


def test_the_scan_finds_the_members_key_handling_scenes():
    """Not a vacuous pass: the scan sees the scenes the sweep was written for, all named."""
    found: dict[str, set[str]] = {}
    for member in workspace_members(project_root=PROJECT_ROOT):
        classes = _member_classes(member=member)
        found[member.distribution] = {
            name
            for name, (_bases, defines_key_handler, _where) in classes.items()
            if defines_key_handler and _is_scene(name=name, classes=classes)
        }

    assert {'MrMuncherScene'} <= found['mr-muncher']
    assert {'DrawingFireScene'} <= found['drawing-fire']
    assert {'Game', 'PaddleSlapGameOverScene'} <= found['paddleslap']
    assert {'BraveAdventurerSceneBase', 'TitleScene'} <= found['brave-adventurer']
    assert {'BitmapEditorScene'} <= found['bitmappy']


SCENE_WITH_KEYS = """
from glitchygames.scenes import Scene


class SpaceScene(Scene):
    def on_key_up_event(self, event):
        pass


class SpaceLevel(SpaceScene):
    pass


class Ship:
    def on_key_up_event(self, event):
        pass
"""


def _write_member_test(*, project_root: Path, source: str) -> None:
    tests_directory = project_root / 'src' / 'games' / 'space-game' / 'tests'
    tests_directory.mkdir(parents=True, exist_ok=True)
    (tests_directory / 'test_space_game.py').write_text(source, encoding='utf-8')


def test_a_key_handling_scene_with_no_counting_test_is_found(tmp_path):
    """A scene with its own key handler, and no test file counting Esc that names it."""
    module_key = write_project_with_member_module(project_root=tmp_path, source=SCENE_WITH_KEYS)
    _write_member_test(
        project_root=tmp_path,
        source='from space_game.game import SpaceScene\n\n\ndef test_it():\n    SpaceScene()\n',
    )

    findings = unchecked_escape_handling_scenes(project_root=tmp_path)

    # The sprite with a key handler is no scene: only the scene is found
    assert len(findings) == 1
    assert findings[0].startswith('src/games/space-game/')
    assert findings[0].endswith(': SpaceScene')
    assert module_key.rsplit('/', maxsplit=1)[-1] in findings[0]


@pytest.mark.parametrize('named', ['SpaceScene', 'SpaceLevel'])
def test_a_counting_test_file_naming_the_scene_or_a_subclass_covers_it(tmp_path, named):
    """Named in a file that calls ``quits_asked_for_by``: the scene, or a subclass running it."""
    write_project_with_member_module(project_root=tmp_path, source=SCENE_WITH_KEYS)
    _write_member_test(
        project_root=tmp_path,
        source=(
            f'from space_game.game import {named}\n\n\n'
            f'def test_it(game):\n    game.run({named})\n    game.quits_asked_for_by(27)\n'
        ),
    )

    assert unchecked_escape_handling_scenes(project_root=tmp_path) == []
