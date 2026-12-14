"""Every scene's ``unpause`` override in the repository calls ``super().unpause()``.

``Scene.unpause`` gives the scene what was kept for it while the pause screen was up (releases,
the latest stick and hat values, device changes: ``Scene.receive_input_kept_while_away``), then
switches back to it. An override that skips ``super().unpause()`` skips that delivery
(bugs/2026-12-13-input-changed-during-the-pause-screen-is-lost.md; the owner, 2026-12-13).

A test of the repository itself, so it reads the source and imports no member: every class under
``src/`` and ``scripts/`` that stands on ``Scene`` (through any chain of the repository's own
classes, told by their base names) and defines ``unpause``. ``unpause`` also names other things
(pygame's ``Channel.unpause``), so classes that do not reach ``Scene`` are left out.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCANNED_FOLDERS = ('src', 'scripts')
# The base class: its own unpause is the one every override must call
BASE_SCENE_NAME = 'Scene'
UNPAUSE_NAME = 'unpause'
# Overrides known to exist, so the scan is shown to find them (a scan finding none passes vacuously)
KNOWN_OVERRIDES = frozenset({'RosterScene'})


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
                        unpause_by_class[f'{path.relative_to(project_root)}:{node.name}'] = (
                            _calls_super_unpause(statement)
                        )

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


# Scanned once, at collection
SCENE_UNPAUSE_OVERRIDES = scene_unpause_overrides(project_root=PROJECT_ROOT)


def test_the_scan_finds_the_known_overrides():
    """The scan sees the overrides there are, so a pass below is not a scan that found nothing."""
    found_classes = {
        qualified_name.rpartition(':')[2] for qualified_name, _calls in SCENE_UNPAUSE_OVERRIDES
    }

    assert found_classes >= KNOWN_OVERRIDES


@pytest.mark.parametrize(
    ('qualified_name', 'calls_super'),
    SCENE_UNPAUSE_OVERRIDES,
    ids=[qualified_name for qualified_name, _calls in SCENE_UNPAUSE_OVERRIDES],
)
def test_every_unpause_override_calls_super(qualified_name, calls_super):
    """Skipping ``super().unpause()`` would skip what the scene must learn on its hand-back."""
    assert calls_super, f'{qualified_name} overrides unpause() without super().unpause()'
