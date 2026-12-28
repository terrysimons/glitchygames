"""Engine code marks a sprite for a redraw only through ``mark_dirty_for_redraw``.

``sprite.dirty = 1`` unpins a sprite pinned at dirty 2 (redrawn every frame): after one draw it is
clean, and its next move by ``rect`` leaves its old pixels on screen
(bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md). The shared rule,
``glitchygames.dirty_marks.mark_dirty_for_redraw``, raises 0 to 1 and never lowers 2.

So this scans the engine's source (``src/glitchygames``): every assignment to a ``dirty``
attribute (alone, or inside a tuple or list target) whose value is not a mode chosen on purpose
(clean or pinned: the literal 0 or 2, or ``DIRTY_CLEAN`` or ``DIRTY_ALWAYS_REDRAW`` by name) is a
redraw mark, and must be listed below with the reason it writes directly. A tuple target unpacked
from something other than a matching tuple counts each of its dirty targets as a mark, and so does
an augmented assignment. A new direct mark fails: call ``mark_dirty_for_redraw`` instead, or list
it here with its reason. A listed one that is gone fails too, so the list stays exact. Members
(games, demos, apps) choose their own sprites' modes and are not scanned. What an AST scan cannot
see: a mark written through ``setattr`` or another name than ``dirty``, and a mode constant bound
to another name.
"""

from __future__ import annotations

import ast
from collections import Counter

import pytest

from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

ENGINE_SOURCE = PROJECT_ROOT / 'src' / 'glitchygames'
# The shared rule itself
RULE_MODULE = 'dirty_marks.py'
# Values a write may give dirty without being a redraw mark: a mode chosen on purpose
CHOSEN_MODES = frozenset({0, 2})
# The same modes by name (glitchygames.dirty_marks), bare or through the module
CHOSEN_MODE_NAMES = frozenset({'DIRTY_CLEAN', 'DIRTY_ALWAYS_REDRAW'})

# (file under src/glitchygames, enclosing function's qualified name) -> direct marks, each kept
# for the reason given
DIRECT_MARKS_ALLOWED: dict[tuple[str, str], int] = {
    # A sprite's first mode, set in its __init__: there is no earlier mode to keep
    ('camera.py', 'ParallaxLayer.__init__'): 1,
    ('game_objects/paddle.py', 'BasePaddle.__init__'): 1,
    ('scenes/builtin_scenes/pause_scene.py', 'PauseOverlay.__init__'): 1,
    ('sprites/animated.py', 'AnimatedSprite._set_up_without_a_file'): 1,
    # A transition capture gives the player back the mode it recorded before hiding it
    ('scenes/scene.py', 'SceneManager._capture_outgoing_scene'): 1,
    ('scenes/scene.py', 'SceneManager._capture_arriving_scene'): 1,
    # The scene's own redraw request (Scene.dirty), not a sprite's mark
    ('scenes/scene.py', 'SceneManager._force_scene_redraw'): 1,
    ('scenes/scene.py', 'Scene.__init__'): 2,
    # A widget unpinning itself on purpose: it pins itself while it changes every frame
    # (TextSprite while active, MenuItem while pressed) and drops to one redraw after
    ('ui/menus.py', 'MenuItem.on_mouse_exit_event'): 1,
    ('ui/text_widgets.py', 'TextSprite.update'): 1,
    # Redraws once after a tab switch: a pin redrew the tabs every frame (BUGS.md #155 item 2)
    ('ui/sliders.py', 'TabControlSprite.on_left_mouse_button_down_event'): 1,
    # Repins itself on every update, so its marks between updates never unpin it
    ('ui/text_widgets.py', 'MultiLineTextBox.on_key_down_event'): 1,
    ('ui/text_widgets.py', 'MultiLineTextBox.on_mouse_motion_event'): 2,
    # A widget copying its own mode to the sprites it is made of
    ('ui/buttons.py', 'ButtonSprite.update_nested_sprites'): 1,
    ('ui/inputs.py', 'InputDialog.update_nested_sprites'): 2,
    ('ui/text_widgets.py', 'TextBoxSprite.update_nested_sprites'): 1,
}


def is_chosen_mode(value: ast.expr) -> bool:
    """Tell whether a value written to dirty is a mode chosen on purpose (clean or pinned).

    Returns:
        True for the literal 0 or 2, and for ``DIRTY_CLEAN`` or ``DIRTY_ALWAYS_REDRAW`` by name
        or as a module's attribute.

    """
    if isinstance(value, ast.Constant):
        return type(value.value) is int and value.value in CHOSEN_MODES
    if isinstance(value, ast.Name):
        return value.id in CHOSEN_MODE_NAMES
    return isinstance(value, ast.Attribute) and value.attr in CHOSEN_MODE_NAMES


def marks_in_target(*, target: ast.expr, value: ast.expr | None) -> int:
    """Count the redraw marks one assignment target writes to dirty attributes.

    Args:
        target: The target: an attribute, a name, or a tuple or list of targets.
        value: What it is given, or None when that cannot be read (unpacked from a name, an
            augmented assignment): each dirty attribute it writes then counts as a mark.

    Returns:
        How many dirty attributes it gives a value other than a chosen mode.

    """
    if isinstance(target, ast.Tuple | ast.List):
        values: list[ast.expr | None]
        if isinstance(value, ast.Tuple | ast.List) and len(value.elts) == len(target.elts):
            values = list(value.elts)
        else:
            values = [None] * len(target.elts)
        return sum(
            marks_in_target(target=element, value=element_value)
            for element, element_value in zip(target.elts, values, strict=True)
        )
    is_dirty = isinstance(target, ast.Attribute) and target.attr == 'dirty'
    return int(is_dirty and (value is None or not is_chosen_mode(value)))


def direct_marks(*, source: str) -> Counter[str]:
    """Count the redraw marks written straight to ``dirty``, by enclosing function.

    Args:
        source: A module's source.

    Returns:
        The enclosing function's qualified name (``Class.method``; ``<module>`` at the top
        level) -> how many direct marks it writes.

    """
    marks: Counter[str] = Counter()

    def visit(node: ast.AST, names: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            child_names = names
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                child_names = (*names, child.name)
            count = 0
            if isinstance(child, ast.Assign):
                count = sum(
                    marks_in_target(target=target, value=child.value) for target in child.targets
                )
            elif isinstance(child, ast.AnnAssign) and child.value is not None:
                count = marks_in_target(target=child.target, value=child.value)
            elif isinstance(child, ast.AugAssign):
                # Computed from the old mode, so it cannot be read as a chosen one
                count = marks_in_target(target=child.target, value=None)
            if count:
                marks['.'.join(names) or '<module>'] += count
            visit(child, child_names)

    visit(ast.parse(source), ())
    return marks


def engine_direct_marks() -> dict[tuple[str, str], int]:
    """Return every direct redraw mark in the engine's source, the shared rule's module aside.

    Returns:
        (file under src/glitchygames, enclosing function) -> how many direct marks it writes.

    """
    found: dict[tuple[str, str], int] = {}
    for path in sorted(ENGINE_SOURCE.rglob('*.py')):
        relative = path.relative_to(ENGINE_SOURCE).as_posix()
        if relative == RULE_MODULE:
            continue
        for function, count in direct_marks(source=path.read_text(encoding='utf-8')).items():
            found[relative, function] = count
    return found


def test_the_engine_marks_sprites_only_through_the_shared_rule():
    """Every direct write of a redraw mark to dirty is one listed, with its reason."""
    found = engine_direct_marks()

    unlisted = {
        key: count for key, count in found.items() if DIRECT_MARKS_ALLOWED.get(key) != count
    }
    stale = {key: count for key, count in DIRECT_MARKS_ALLOWED.items() if found.get(key) != count}
    assert not unlisted, (
        f'Direct writes to dirty (use glitchygames.dirty_marks.mark_dirty_for_redraw, which '
        f'keeps a sprite pinned at 2, or list them with their reason): {unlisted}'
    )
    assert not stale, f'Listed direct writes that are no longer there: {stale}'


def test_the_scan_finds_each_kind_of_direct_mark():
    """A mark of 1, a computed mark and an annotated mark are found; 0, 2 and other names are not.

    Proves the guard can fail: each planted mark is counted under its enclosing function.
    """
    source = (
        'class Sprite:\n'
        '    def move(self):\n'
        '        self.dirty = 1\n'
        '        self.dirty = max(self.dirty, 1)\n'
        '    def pin(self):\n'
        '        self.dirty = 2\n'
        '        self.dirty = 0\n'
        '        self.dirty_count = 1\n'
        '    def nested(self):\n'
        '        def inner():\n'
        '            other.dirty: int = 1\n'
        '        self.dirty += 1\n'
        'sprite.dirty = True\n'
    )

    assert direct_marks(source=source) == {
        'Sprite.move': 2,
        'Sprite.nested.inner': 1,
        'Sprite.nested': 1,
        '<module>': 1,
    }


def test_every_listed_file_exists():
    """The list names real engine files, so a moved file cannot leave a dead entry behind."""
    for relative, _function in DIRECT_MARKS_ALLOWED:
        assert (ENGINE_SOURCE / relative).is_file(), relative


def test_the_scan_finds_marks_in_tuple_assignments():
    """Each dirty target of a tuple assignment is judged by its own value, nested ones too.

    A value that is not a matching tuple (unpacked from a name) cannot be read, so each dirty
    target it writes counts as a mark.
    """
    source = (
        'def marks(first, second, pair):\n'
        '    first.dirty, second.dirty = 1, 1\n'
        '    first.dirty, (second.dirty, count) = 2, (1, 5)\n'
        '    first.dirty, second.dirty = pair\n'
        '    [first.dirty, second.dirty] = [0, 2]\n'
        '    first.rect, second.dirty = None, 0\n'
    )

    assert direct_marks(source=source) == {'marks': 5}


def test_the_mode_constants_are_chosen_modes():
    """DIRTY_CLEAN and DIRTY_ALWAYS_REDRAW, by name or through the module, choose a mode."""
    source = (
        'from glitchygames import dirty_marks\n'
        'from glitchygames.dirty_marks import DIRTY_ALWAYS_REDRAW, DIRTY_CLEAN\n'
        'def pin(sprite):\n'
        '    sprite.dirty = DIRTY_ALWAYS_REDRAW\n'
        '    sprite.dirty = DIRTY_CLEAN\n'
        '    sprite.dirty = dirty_marks.DIRTY_ALWAYS_REDRAW\n'
        '    sprite.dirty, sprite.other.dirty = DIRTY_CLEAN, dirty_marks.DIRTY_CLEAN\n'
        'def mark(sprite):\n'
        '    sprite.dirty = DIRTY_REDRAW_ONCE\n'
        '    sprite.dirty = dirty_marks.DIRTY_REDRAW_ONCE\n'
    )

    assert direct_marks(source=source) == {'mark': 2}
