"""Every scene's ``unpause`` override in the repository calls ``super().unpause()``.

``Scene.unpause`` gives the scene what was kept for it while the pause screen was up (releases,
the latest stick and hat values, device changes: ``Scene.receive_input_kept_while_away``), then
switches back to it. An override that skips ``super().unpause()`` skips that delivery
(bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md; the owner, 2026-12-13).

A test of the repository itself, so it reads the source and imports no member: every class under
``src/`` and ``scripts/`` that stands on ``Scene`` (through any chain of the repository's own
classes, told by their base names) and defines ``unpause``. ``unpause`` also names other things
(pygame's ``Channel.unpause``), so classes that do not reach ``Scene`` are left out.

The repository has no override today (Zombies' ``RosterScene.unpause``, the last, was removed on
2026-12-14), so the scan is shown to work on a stand-in source tree: an override that calls
``super().unpause()`` and one that does not, each found and told apart.
"""

from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCANNED_FOLDERS = ('src', 'scripts')
# The base class: its own unpause is the one every override must call
BASE_SCENE_NAME = 'Scene'
UNPAUSE_NAME = 'unpause'
# A stand-in source tree for the scan: overrides through a chain of the tree's own classes, one
# calling super().unpause() and one not, and an unpause on a class that is no scene
STAND_IN_SOURCE = """
from glitchygames.scenes import Scene
from glitchygames import scenes


class Level(Scene):
    pass


class CallsSuper(Level):
    def unpause(self):
        super().unpause()
        self.catch_up()


class SkipsSuper(scenes.Scene):
    def unpause(self):
        self.catch_up()


class Channel:
    def unpause(self):
        pass
"""


def _base_names(class_definition: ast.ClassDef) -> set[str]:
    """Return the names of a class's bases (for ``scenes.Scene``, the last part: ``Scene``).

    Returns:
        The names.

    """
    names: set[str] = set()
    for base in class_definition.bases:
        if isinstance(base, ast.Name):
            names.add(base.id)
        elif isinstance(base, ast.Attribute):
            names.add(base.attr)
    return names


def _calls_super_unpause(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Report whether a method's body calls ``super().unpause()``.

    Returns:
        True when it does, anywhere in its body.

    """
    for node in ast.walk(function):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        called_on = node.func.value
        if (
            node.func.attr == UNPAUSE_NAME
            and isinstance(called_on, ast.Call)
            and isinstance(called_on.func, ast.Name)
            and called_on.func.id == 'super'
        ):
            return True
    return False


def scene_unpause_overrides(*, project_root: Path) -> tuple[tuple[str, bool], ...]:
    """Find every ``unpause`` defined by a class that stands on ``Scene``.

    Args:
        project_root: The repository's root.

    Returns:
        Each override as ``FILE:CLASS``, with whether it calls ``super().unpause()``.

    """
    bases_by_class: dict[str, set[str]] = {}
    unpause_by_class: dict[str, bool] = {}
    for folder in SCANNED_FOLDERS:
        for path in sorted((project_root / folder).rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                bases_by_class.setdefault(node.name, set()).update(_base_names(node))
                for statement in node.body:
                    if (
                        isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef)
                        and statement.name == UNPAUSE_NAME
                    ):
                        unpause_by_class[
                            f'{path.relative_to(project_root).as_posix()}:{node.name}'
                        ] = _calls_super_unpause(statement)

    def stands_on_scene(class_name: str, seen: frozenset[str]) -> bool:
        if class_name == BASE_SCENE_NAME:
            return True
        if class_name in seen:
            return False
        return any(
            stands_on_scene(base, seen | {class_name})
            for base in bases_by_class.get(class_name, set())
        )

    return tuple(
        (qualified_name, calls_super)
        for qualified_name, calls_super in sorted(unpause_by_class.items())
        if (class_name := qualified_name.rpartition(':')[2]) != BASE_SCENE_NAME
        and stands_on_scene(class_name, frozenset())
    )


def test_the_scan_tells_an_override_without_super_apart(tmp_path):
    """On a stand-in tree, the scan finds both scene overrides and which one skips super."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'stand_in_game.py').write_text(STAND_IN_SOURCE, encoding='utf-8')

    overrides = scene_unpause_overrides(project_root=tmp_path)

    assert overrides == (
        ('src/stand_in_game.py:CallsSuper', True),
        ('src/stand_in_game.py:SkipsSuper', False),
    )


def test_every_unpause_override_in_the_repository_calls_super():
    """Skipping ``super().unpause()`` would skip what the scene must learn on its hand-back."""
    overrides = scene_unpause_overrides(project_root=PROJECT_ROOT)

    assert [name for name, calls_super in overrides if not calls_super] == []
