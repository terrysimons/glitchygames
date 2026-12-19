"""Engine code calls an engine method on a sprite only through ``glitchygames.sprite_calls``.

A scene's group may hold pygame's own sprites, which have none of the engine's handlers and
hooks, so every engine path asks a sprite for the method before it calls it (the owner,
2026-12-19: bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md, the
class of bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md). The one way to ask is
``sprite_calls.call_sprite_handler`` (or ``sprite_method``, for a caller that must know first).

So this scans the engine's source (``src/glitchygames``) and fails, naming the file and line, on:

- a call of an engine sprite method (``ENGINE_SPRITE_METHODS``: every ``on_*_event`` handler the
  engine's sprite classes have and pygame's ``DirtySprite`` lacks, and the hooks a scene or the
  debug overlay calls on each sprite) on a local name (``sprite.on_key_up_event(event)``), unless
  the call is inside an ``if isinstance(<that name>, ...)``, which asked by type;
- a ``getattr(...)`` whose result is called at once (``getattr(sprite, name)(event)``): an ask
  of its own, beside the shared one;
- a ``getattr`` or ``hasattr`` on a local name with an engine sprite method's name written in it
  (``hasattr(sprite, 'on_focus_lost')``), outside ``sprite_calls.py``.

A call kept for its reason is listed in ``ALLOWED_CALLS`` with its exact count: one more fails, and
so does one fewer, so the list only shrinks.

Where the rule stops (a static scan's limit): it reads calls on a local name only, so a call on an
attribute or an item (``self.dialog.on_key_down_event``, ``self.joysticks[id].on_...``) is not
read: those are objects the caller made or keeps (a widget's own parts, the event managers'
proxies), not sprites of a group. A name bound to the method first (``handler = sprite.on_...``)
is not read either. Members (games, demos, apps) choose their own sprites and are not scanned:
their loops over their own groups are listed in the bug record. The running check of the same
rule is ``test_plain_pygame_sprites_in_a_running_scene_survive_every_kind_of_input``
(tests/scenes/test_scene_events.py).
"""

from __future__ import annotations

import ast
from collections import Counter

import pygame
import pytest

from glitchygames.sprites import AnimatedSprite, Sprite
from glitchygames.sprites.root_sprite import RootSprite
from tests.ast_scanning import PROJECT_ROOT

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

ENGINE_SOURCE = PROJECT_ROOT / 'src' / 'glitchygames'
# The shared way of asking itself
RULE_MODULE = 'sprite_calls.py'
# The hooks the engine calls on each sprite of a group that are not event handlers
ENGINE_SPRITE_HOOKS = frozenset({
    'debug_draw',
    'dt_tick',
    'on_focus_lost',
    'update_nested_sprites',
})
# Every engine sprite method a plain pygame sprite lacks: the handlers, then the hooks
ENGINE_SPRITE_METHODS = (
    frozenset(
        name
        for sprite_class in (RootSprite, Sprite, AnimatedSprite)
        for name in dir(sprite_class)
        if name.startswith('on_') and name.endswith('_event')
    )
    - frozenset(dir(pygame.sprite.DirtySprite))
) | ENGINE_SPRITE_HOOKS
# A getattr or hasattr asking for a name: the object, then the name
ASK_ARGUMENT_COUNT = 2
# Names a method's owner is called by that are never a sprite of unknown kind
OWN_NAMES = frozenset({'self', 'cls'})

# (file under src/glitchygames, 'receiver.method') -> calls kept, each for the reason given
ALLOWED_CALLS: dict[tuple[str, str], int] = {
    # The game event manager's own proxies (GameEventProxy), not sprites
    ('events/game.py', 'proxy.on_active_event'): 1,
    ('events/game.py', 'proxy.on_sys_wm_event'): 1,
    ('events/game.py', 'proxy.on_user_event'): 1,
    ('events/game.py', 'proxy.on_video_expose_event'): 1,
    ('events/game.py', 'proxy.on_video_resize_event'): 1,
    # An example's own object, made beside the call
    ('performance/example_usage.py', 'obj.dt_tick'): 1,
    # The active scene's logic step: a Scene, which has it
    ('scenes/scene.py', 'active_scene.dt_tick'): 1,
}


def _isinstance_names(test: ast.expr) -> set[str]:
    """Return the names an ``if`` test asks the type of with ``isinstance``.

    Returns:
        The names: ``sprite`` for ``isinstance(sprite, MenuItem)``, alone or in a boolean.

    """
    return {
        node.args[0].id
        for node in ast.walk(test)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'isinstance'
        and node.args
        and isinstance(node.args[0], ast.Name)
    }


def unasked_calls(*, source: str) -> list[tuple[int, str]]:
    """Find every engine sprite method called, or asked for, without the shared way of asking.

    Args:
        source: A module's source.

    Returns:
        (line, what) for each: ``receiver.method`` for a call, ``getattr(...)(...)`` for a fetched
        method called at once, ``hasattr`` or ``getattr`` with the method's name for an ask.

    """
    found: list[tuple[int, str]] = []

    def visit(node: ast.AST, narrowed: frozenset[str]) -> None:
        for child in ast.iter_child_nodes(node):
            child_narrowed = narrowed
            if isinstance(node, ast.If) and child in node.body:
                child_narrowed = narrowed | _isinstance_names(node.test)
            if isinstance(child, ast.Call):
                found.extend(_unasked(call=child, narrowed=child_narrowed))
            visit(child, child_narrowed)

    visit(ast.parse(source), frozenset())
    return found


def _unasked(*, call: ast.Call, narrowed: frozenset[str]) -> list[tuple[int, str]]:
    """Return what one call does without the shared way of asking, if anything.

    Returns:
        (line, what), or nothing.

    """
    function = call.func
    if (
        isinstance(function, ast.Attribute)
        and function.attr in ENGINE_SPRITE_METHODS
        and isinstance(function.value, ast.Name)
        and function.value.id not in OWN_NAMES
        and function.value.id not in narrowed
    ):
        return [(call.lineno, f'{function.value.id}.{function.attr}')]
    if (
        isinstance(function, ast.Call)
        and isinstance(function.func, ast.Name)
        and function.func.id == 'getattr'
    ):
        return [(call.lineno, 'getattr(...)(...)')]
    if not (isinstance(function, ast.Name) and function.id in {'getattr', 'hasattr'}):
        return []
    asked = _asked_method(arguments=call.args)
    return [] if asked is None else [(call.lineno, f'{function.id}({asked[0]}, {asked[1]!r})')]


def _asked_method(*, arguments: list[ast.expr]) -> tuple[str, str] | None:
    """Return the local name and engine sprite method a getattr or hasattr asks about.

    Returns:
        (the name, the method), or None when it asks something else or of its own.

    """
    if len(arguments) < ASK_ARGUMENT_COUNT:
        return None
    owner, name = arguments[0], arguments[1]
    if not isinstance(owner, ast.Name) or owner.id in OWN_NAMES:
        return None
    if (
        isinstance(name, ast.Constant)
        and isinstance(name.value, str)
        and name.value in ENGINE_SPRITE_METHODS
    ):
        return (owner.id, name.value)
    return None


def engine_unasked_calls() -> dict[tuple[str, str], list[int]]:
    """Return every unasked call in the engine's source, the shared way's own module aside.

    Returns:
        (file under src/glitchygames, what) -> the lines it is on.

    """
    calls: dict[tuple[str, str], list[int]] = {}
    for path in sorted(ENGINE_SOURCE.rglob('*.py')):
        relative = path.relative_to(ENGINE_SOURCE).as_posix()
        if relative == RULE_MODULE:
            continue
        for line, what in unasked_calls(source=path.read_text(encoding='utf-8')):
            calls.setdefault((relative, what), []).append(line)
    return calls


def test_engine_calls_sprite_methods_only_after_asking():
    """Every engine sprite method call on a sprite goes through glitchygames.sprite_calls."""
    calls = engine_unasked_calls()
    unlisted = [
        f'src/glitchygames/{relative}:{line}: {what}'
        for (relative, what), lines in calls.items()
        if (relative, what) not in ALLOWED_CALLS
        for line in lines
    ]
    assert unlisted == [], (
        'call these through glitchygames.sprite_calls.call_sprite_handler (or sprite_method), '
        f'or list them in ALLOWED_CALLS with the reason: {unlisted}'
    )
    counts = {key: len(lines) for key, lines in calls.items() if key in ALLOWED_CALLS}
    stale = {
        key: (allowed, counts.get(key, 0))
        for key, allowed in ALLOWED_CALLS.items()
        if counts.get(key, 0) != allowed
    }
    assert stale == {}, f'ALLOWED_CALLS is out of date, (listed, found): {stale}'


def test_the_methods_watched_are_the_ones_a_plain_sprite_lacks():
    """The scan watches what the engine calls on each sprite, and none pygame's sprites have."""
    plain_sprite = pygame.sprite.DirtySprite()

    assert {'on_key_up_event', 'on_mouse_wheel_event', 'update_nested_sprites'} <= (
        ENGINE_SPRITE_METHODS
    )
    assert not [name for name in ENGINE_SPRITE_METHODS if hasattr(plain_sprite, name)]


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ('sprite.on_key_up_event(event)', [(1, 'sprite.on_key_up_event')]),
        (
            'for sprite in group:\n    sprite.update_nested_sprites()',
            [(2, 'sprite.update_nested_sprites')],
        ),
        ('getattr(sprite, name)(event)', [(1, 'getattr(...)(...)')]),
        ("hasattr(sprite, 'on_focus_lost')", [(1, "hasattr(sprite, 'on_focus_lost')")]),
        ("getattr(sprite, 'debug_draw', None)", [(1, "getattr(sprite, 'debug_draw')")]),
    ],
    ids=['a handler', 'a hook in a loop', 'a fetched method', 'hasattr', 'getattr'],
)
def test_the_scan_finds_an_unasked_call(source, expected):
    """Each form the rule names is found, on the line it is on."""
    assert unasked_calls(source=source) == expected


@pytest.mark.parametrize(
    'source',
    [
        "call_sprite_handler(sprite, 'on_key_up_event', event)",
        'self.on_key_up_event(event)',
        'super().on_key_up_event(event)',
        'self.dialog.on_key_down_event(event)',
        'if isinstance(sprite, MenuItem):\n    sprite.on_left_mouse_button_down_event(event)',
        "hasattr(sprite, 'is_active')",
        'sprite.update()',
    ],
    ids=[
        'the shared way',
        'its own',
        'its base',
        'an attribute',
        'asked by type',
        'not an engine method',
        "pygame's own",
    ],
)
def test_the_scan_passes_an_asked_or_known_call(source):
    """The shared way, a call on itself or its parts, and a call asked by type are not found."""
    assert unasked_calls(source=source) == []


def test_an_else_branch_is_not_asked_by_type():
    """A call in the ``else`` of an ``isinstance`` test asked nothing: it is found."""
    source = 'if isinstance(sprite, MenuItem):\n    pass\nelse:\n    sprite.on_key_up_event(event)'

    assert unasked_calls(source=source) == [(4, 'sprite.on_key_up_event')]


def test_the_allowed_calls_are_counted_exactly():
    """The list keeps each call's count: a Counter of the scan matches it, key for key."""
    calls = engine_unasked_calls()

    assert Counter({key: len(calls.get(key, [])) for key in ALLOWED_CALLS}) == Counter(
        ALLOWED_CALLS
    )
