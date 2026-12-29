"""Engine code calls an engine method on a sprite only through ``glitchygames.sprite_calls``.

A scene's group may hold pygame's own sprites, which have none of the engine's handlers and
hooks, so every engine path asks a sprite for the method before it calls it (the owner,
2026-12-19: bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md, the
class of bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md). The one way to ask is
``sprite_calls.call_sprite_handler`` (or ``sprite_method``, for a caller that must know first, or
``SpriteHandlerPlans.handler_for_sprite``, the same ask decided once per class, for a pass over
a whole group every frame, or ``SpriteHandlerPlans.call_on_each_present``, that pass itself, whose
``handler_name=`` keyword is read like a positional name).

So this scans the engine's source (``src/glitchygames``) and fails, naming the file and line, on:

- a call of an engine sprite method (``ENGINE_SPRITE_METHODS``: every ``on_*_event`` handler the
  engine's sprite classes have and pygame's ``DirtySprite`` lacks, and the hooks a scene or the
  debug overlay calls on each sprite) on a local name (``sprite.on_key_up_event(event)``) or on an
  item (``self._sprite_given_key_press[key].on_key_up_event(event)``: key capture keeps its
  sprites in a dict), unless it was asked by type. Asked by type means the receiver is a local name
  inside an ``if isinstance(<that name>, ...)`` that is the whole test or a term of a top-level
  ``and`` (never under ``not`` or ``or``, and never in the ``else``). Asking a name's type says
  nothing of its parts: an item taken from it, and a name a loop over its parts binds, are read
  (a ``MenuItem`` keeps the scene's whole group as ``all_sprites``). A part known to hold only
  engine sprites (a menu item's ``menu_items``) is listed below, with the reason;
- a ``getattr(...)`` whose result is called at once (``getattr(sprite, name)(event)``): an ask
  of its own, beside the shared one;
- a ``getattr`` or ``hasattr`` on a local name with an engine sprite method's name written in it
  (``hasattr(sprite, 'on_focus_lost')``), outside ``sprite_calls.py``;
- a name written in a call of ``call_sprite_handler`` or ``sprite_method`` (by its bare name or
  through its module), by position or by keyword, that is no engine sprite method (a misspelled
  one would be a call that never happens, silently). A name passed in a variable
  (``press_handler``) is not read.

A call kept for its reason is listed in ``ALLOWED_CALLS`` with its exact count: one more fails, and
so does one fewer, so the list only shrinks.

Where the rule stops (a static scan's limit): a call on an attribute chain
(``self.dialog.on_key_down_event``) is not read: those are objects the caller made or keeps (a
widget's own parts, the scene manager's active scene), not sprites of a group. Not read either: a
call on a call's result (``self.sprite_at(position).on_...``), a method bound to a name first
(``handler = sprite.on_...``), ``operator.methodcaller``, and a class asked by ``isinstance``
that has none of the methods (``isinstance(sprite, pygame.sprite.Sprite)``). The running checks of
the same rule are ``test_plain_pygame_sprites_in_a_running_scene_survive_every_kind_of_input``
(tests/scenes/test_scene_events.py) and, for the menus,
``TestAPlainSpriteUnderAMenuItem`` (tests/ui/test_menubar_events.py).

Members (games, demos, apps) are scanned for one form of the rule, their loops
(``unasked_loop_calls``, bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md):
any ``for`` or comprehension, whatever it loops over (a name says nothing of what a collection
holds), may not call an engine sprite method on the name it binds unasked. A loop over a
collection the member fills only with its own engine sprites is listed in
``ALLOWED_MEMBER_CALLS`` with the reason and its exact count, and the list only shrinks. Not
read: a call on a collection's sprite outside a loop (an item, ``next(...)``), a ``while`` loop,
``map``, and the forms the engine scan misses. Each game that ticks its group runs a ghost and a
plain pygame sprite in its scene (its ``TestSpritesWithoutEngineHooks``), and Bitmappy's editor
sprites with only some mouse handlers (``TestSpritesWithOnlySomeMouseHandlers``).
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
# The shared way of asking (glitchygames.sprite_calls), whose second argument is the method's name
SHARED_WAY = frozenset({
    'call_sprite_handler',
    'call_on_each_present',
    'handler_for_sprite',
    'sprite_method',
})
# The shared way's parameters that take the method's name, when it is passed by keyword
METHOD_NAME_PARAMETERS = frozenset({'handler_name', 'method_name'})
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
    # The joystick manager's own per-device proxies (JoystickEventProxy), kept by instance id
    ('events/joystick.py', 'self.joysticks[...].on_joy_axis_motion_event'): 1,
    ('events/joystick.py', 'self.joysticks[...].on_joy_ball_motion_event'): 1,
    ('events/joystick.py', 'self.joysticks[...].on_joy_button_down_event'): 1,
    ('events/joystick.py', 'self.joysticks[...].on_joy_button_up_event'): 1,
    ('events/joystick.py', 'self.joysticks[...].on_joy_hat_motion_event'): 1,
    # A MenuItem's own sub-items: menu_items is typed dict[str | None, MenuItem] and written only by
    # MenuBar.add_menu and MenuItem.add_menu, which take a MenuItem (each call is inside an
    # isinstance(..., MenuItem) of the item that owns the dict)
    ('ui/menus.py', 'collided_sprite.menu_items[...].on_mouse_enter_event'): 1,
    ('ui/menus.py', 'collided_sprite.menu_items[...].on_mouse_exit_event'): 1,
    ('ui/menus.py', 'sprite.menu_items[...].on_left_mouse_button_down_event'): 1,
    ('ui/menus.py', 'sprite.menu_items[...].on_left_mouse_button_up_event'): 1,
    # The same sub-items, taken in a loop over menu_items.values() (the same dict, same writers)
    ('ui/menus.py', 'submenu.on_mouse_enter_event'): 1,
    ('ui/menus.py', 'submenu.on_mouse_exit_event'): 1,
    ('ui/menus.py', 'submenu.on_mouse_motion_event'): 1,
    # An example's own object, made beside the call
    ('performance/example_usage.py', 'obj.dt_tick'): 1,
    # The active scene's logic step: a Scene, which has it
    ('scenes/scene.py', 'active_scene.dt_tick'): 1,
}


def _isinstance_names(test: ast.expr) -> set[str]:
    """Return the names an ``if`` test asks the type of with ``isinstance``, so its body may call.

    Only an ``isinstance`` that is the whole test, or one of the terms of a top-level ``and``,
    holds in the body: under ``not`` or ``or`` it says nothing of the name there.

    Returns:
        The names: ``sprite`` for ``isinstance(sprite, MenuItem)`` or
        ``isinstance(sprite, MenuItem) and sprite.name in items``.

    """
    # The class asked about is not checked: isinstance(sprite, pygame.sprite.Sprite) narrows too,
    # though that class has none of the engine's methods (a limit the module docstring names)
    terms = test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) else [test]
    return {
        term.args[0].id
        for term in terms
        if isinstance(term, ast.Call)
        and isinstance(term.func, ast.Name)
        and term.func.id == 'isinstance'
        and term.args
        and isinstance(term.args[0], ast.Name)
    }


def _receiver(*, receiver: ast.expr, narrowed: frozenset[str]) -> str | None:
    """Return how a call's receiver is reported, or None when it is not of unknown kind.

    A local name (not ``self`` or ``cls``, and not asked by type) and every item (``noted[key]``,
    ``self.joysticks[id]``: key capture keeps its sprites in a dict) are read; an attribute chain is
    the caller's own part. Asking a name's type says nothing of its parts: an item taken from it, or
    a name a loop over its parts binds, is read (a menu item keeps the scene's whole group too).

    Returns:
        ``sprite`` or ``self.joysticks[...]``, or None.

    """
    if isinstance(receiver, ast.Name):
        unknown = receiver.id not in OWN_NAMES and receiver.id not in narrowed
        return receiver.id if unknown else None
    if isinstance(receiver, ast.Subscript):
        return f'{ast.unparse(receiver.value)}[...]'
    return None


def unasked_calls(*, source: str) -> list[tuple[int, str]]:
    """Find every engine sprite method called, or asked for, without the shared way of asking.

    Args:
        source: A module's source.

    Returns:
        (line, what) for each: ``receiver.method`` for a call, ``getattr(...)(...)`` for a fetched
        method called at once, ``hasattr`` or ``getattr`` with the method's name for an ask.

    """
    return _unasked_calls_in(tree=ast.parse(source))


def _unasked_calls_in(*, tree: ast.AST) -> list[tuple[int, str]]:
    """Find every engine sprite method called, or asked for, unasked, under one node.

    Returns:
        (line, what) for each, as ``unasked_calls`` reports them.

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

    visit(tree, frozenset())
    return found


def _unasked(*, call: ast.Call, narrowed: frozenset[str]) -> list[tuple[int, str]]:
    """Return what one call does without the shared way of asking, if anything.

    Returns:
        (line, what), or nothing.

    """
    function = call.func
    if isinstance(function, ast.Attribute) and function.attr in ENGINE_SPRITE_METHODS:
        receiver = _receiver(receiver=function.value, narrowed=narrowed)
        return [] if receiver is None else [(call.lineno, f'{receiver}.{function.attr}')]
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
        (
            (
                "handler = plans.handler_for_sprite(sprite, 'update_nested_sprites')\n"
                'if handler is not None:\n'
                '    handler()\n'
                'sprite.update_nested_sprites()'
            ),
            [(4, 'sprite.update_nested_sprites')],
        ),
        ("hasattr(sprite, 'on_focus_lost')", [(1, "hasattr(sprite, 'on_focus_lost')")]),
        ("getattr(sprite, 'debug_draw', None)", [(1, "getattr(sprite, 'debug_draw')")]),
    ],
    ids=[
        'a handler',
        'a hook in a loop',
        'a fetched method',
        'a direct call beside the plans',
        'hasattr',
        'getattr',
    ],
)
def test_the_scan_finds_an_unasked_call(source, expected):
    """Each form the rule names is found, on the line it is on."""
    assert unasked_calls(source=source) == expected


@pytest.mark.parametrize(
    'source',
    [
        "call_sprite_handler(sprite, 'on_key_up_event', event)",
        "handler = plans.handler_for_sprite(sprite, 'update_nested_sprites')\nhandler()",
        'self.on_key_up_event(event)',
        'super().on_key_up_event(event)',
        'self.dialog.on_key_down_event(event)',
        'if isinstance(sprite, MenuItem):\n    sprite.on_left_mouse_button_down_event(event)',
        (
            'if isinstance(sprite, MenuItem) and sprite.name in items:\n'
            '    sprite.on_mouse_exit_event(event)'
        ),
        "hasattr(sprite, 'is_active')",
        'sprite.update()',
    ],
    ids=[
        'the shared way',
        'the plans, then the handler it returned',
        'its own',
        'its base',
        'an attribute',
        'asked by type',
        'asked by type, and more',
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


@pytest.mark.parametrize(
    ('test', 'line'),
    [
        ('not isinstance(sprite, MenuItem)', 2),
        ('isinstance(sprite, MenuItem) or sprite.always', 2),
        ('isinstance(sprite, MenuItem) is False', 2),
        ('ready and (isinstance(sprite, MenuItem) or sprite.always)', 2),
    ],
    ids=['not', 'or', 'compared', 'or inside and'],
)
def test_an_isinstance_that_does_not_hold_in_the_body_is_not_asked_by_type(test, line):
    """Only a whole-test isinstance, or a term of a top-level and, narrows: these do not."""
    source = f'if {test}:\n    sprite.on_mouse_wheel_event(event)'

    assert unasked_calls(source=source) == [(line, 'sprite.on_mouse_wheel_event')]


def test_a_call_on_an_item_is_read():
    """Key capture keeps its sprites in a dict: a direct call on one of them is found."""
    source = 'self._sprite_given_key_press[event.key].on_key_up_event(event)'

    assert unasked_calls(source=source) == [
        (1, 'self._sprite_given_key_press[...].on_key_up_event')
    ]


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        (
            (
                'if isinstance(item, MenuItem):\n'
                '    for other in item.all_sprites:\n'
                '        other.on_mouse_motion_event(event)'
            ),
            [(3, 'other.on_mouse_motion_event')],
        ),
        (
            (
                'if isinstance(item, MenuItem):\n'
                '    item.groups()[0].sprites()[0].on_mouse_wheel_event(event)'
            ),
            [(2, 'item.groups()[0].sprites()[...].on_mouse_wheel_event')],
        ),
        (
            'if isinstance(item, MenuItem):\n    item.menu_items[name].on_mouse_exit_event(event)',
            [(2, 'item.menu_items[...].on_mouse_exit_event')],
        ),
        (
            (
                'if isinstance(item, MenuItem):\n'
                '    for part in item.menu_items.values():\n'
                '        part.on_mouse_exit_event(event)'
            ),
            [(3, 'part.on_mouse_exit_event')],
        ),
    ],
    ids=[
        'a loop over its group',
        'an item of its group',
        'an item of its parts',
        'a loop over its parts',
    ],
)
def test_asking_a_sprites_type_says_nothing_of_its_parts(source, expected):
    """A menu item keeps the scene's whole group: its parts are read, whatever it was asked."""
    assert unasked_calls(source=source) == expected


def test_a_loop_over_an_unasked_sprites_parts_is_not_narrowed():
    """A for over the parts of a name no isinstance asked about passes no narrowing."""
    source = 'for part in item.menu_items.values():\n    part.on_mouse_exit_event(event)'

    assert unasked_calls(source=source) == [(2, 'part.on_mouse_exit_event')]


def misnamed_asks(*, source: str) -> list[tuple[int, str]]:
    """Find every name written in a call of the shared way that is no engine sprite method.

    Args:
        source: A module's source.

    Returns:
        (line, name) for each.

    """
    misnamed: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or _called_name(function=node.func) not in SHARED_WAY:
            continue
        name = _written_method_name(call=node)
        if name is not None and name not in ENGINE_SPRITE_METHODS:
            misnamed.append((node.lineno, name))
    return misnamed


def _called_name(*, function: ast.expr) -> str | None:
    """Return the name a call is made by: ``f`` for ``f(...)`` and ``module.f(...)``.

    Returns:
        The name, or None for a call of anything else.

    """
    if isinstance(function, ast.Name):
        return function.id
    if isinstance(function, ast.Attribute):
        return function.attr
    return None


def _written_method_name(*, call: ast.Call) -> str | None:
    """Return the method name written in a call of the shared way, by position or by keyword.

    Returns:
        The name, or None when it is not written there (a variable).

    """
    written = [keyword.value for keyword in call.keywords if keyword.arg in METHOD_NAME_PARAMETERS]
    if len(call.args) >= ASK_ARGUMENT_COUNT:
        written.append(call.args[1])
    for value in written:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return value.value
    return None


def test_every_name_handed_to_the_shared_way_is_an_engine_sprite_method():
    """A misspelled handler name would be a call that never happens: none is in the engine."""
    misnamed = [
        f'src/glitchygames/{path.relative_to(ENGINE_SOURCE).as_posix()}:{line}: {name!r}'
        for path in sorted(ENGINE_SOURCE.rglob('*.py'))
        for line, name in misnamed_asks(source=path.read_text(encoding='utf-8'))
    ]

    assert misnamed == []


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        ("call_sprite_handler(sprite, 'on_mouse_wheel_evnt', event)", [(1, 'on_mouse_wheel_evnt')]),
        ("sprite_method(sprite, 'update_nested_sprite')", [(1, 'update_nested_sprite')]),
        (
            "plans.handler_for_sprite(sprite, 'update_nested_sprite')",
            [(1, 'update_nested_sprite')],
        ),
        ("self.plans.handler_for_sprite(sprite, 'update_nested_sprites')", []),
        ("call_sprite_handler(sprite, 'on_mouse_wheel_event', event)", []),
        ('call_sprite_handler(sprite, press_handler, event)', []),
        (
            "call_sprite_handler(sprite, handler_name='on_mouse_wheel_evnt')",
            [(1, 'on_mouse_wheel_evnt')],
        ),
        (
            "plans.call_on_each_present(sprites=s, present=group, handler_name='dt_tik')",
            [(1, 'dt_tik')],
        ),
        (
            "plans.call_on_each_present(sprites=s, present=g, handler_name='dt_tick')",
            [],
        ),
        ('plans.call_on_each_present(sprites=s, present=g, handler_name=tick_name)', []),
        (
            "sprite_calls.call_sprite_handler(sprite, 'on_mouse_wheel_evnt', event)",
            [(1, 'on_mouse_wheel_evnt')],
        ),
    ],
    ids=[
        'a misspelled handler',
        'a misspelled hook',
        'a misspelled hook through the plans',
        'a real hook through the plans',
        'a real one',
        'a variable',
        'by keyword',
        'a misspelled name through the per-frame pass',
        'a real name through the per-frame pass',
        'a variable through the per-frame pass',
        'through the module',
    ],
)
def test_the_name_check_finds_a_misspelled_name(source, expected):
    """A name no engine sprite has is found; a real one, and one in a variable, are not."""
    assert misnamed_asks(source=source) == expected


def test_the_allowed_calls_are_counted_exactly():
    """The list keeps each call's count: a Counter of the scan matches it, key for key."""
    calls = engine_unasked_calls()

    assert Counter({key: len(calls.get(key, [])) for key in ALLOWED_CALLS}) == Counter(
        ALLOWED_CALLS
    )


# The members' source folders (games, demos, apps), each member's own src/ (its tests aside)
MEMBER_LAYERS = ('games', 'demos', 'apps')
# (member source file from the repository root, 'receiver.method') -> calls kept, each for the
# reason given. The list only shrinks: a fixed call fails it as stale.
ALLOWED_MEMBER_CALLS: dict[tuple[str, str], int] = {
    # Zombies' neighborhood ticks its own typed collections, never a scene group, each written
    # only with engine sprites it made: kids (dict[int, Kid], written only in add_missing_kids,
    # from its sprite kit's take_kid), neighbors and tvs (lists its setup fills from the kit's
    # take_neighbor and take_tv), and zombies and zaps (list[Zombie], list[Zap], appended only
    # from its own zombie_pool and zap_pool)
    (
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/neighborhood.py',
        'kid.dt_tick',
    ): 2,
    (
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/neighborhood.py',
        'neighbor.dt_tick',
    ): 1,
    (
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/neighborhood.py',
        'tv.dt_tick',
    ): 1,
    (
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/neighborhood.py',
        'zombie.dt_tick',
    ): 1,
    (
        'src/games/zombies-aint-my-neighbors/src/zombies_aint_my_neighbors/neighborhood.py',
        'zap.dt_tick',
    ): 1,
    # Bitmappy's editor lets go of its own four color sliders, a tuple it writes out by name
    # (self.red_slider, ...), each an engine SliderSprite its slider manager made
    ('src/apps/bitmappy/src/bitmappy/editor.py', 'slider.on_left_mouse_button_up_event'): 1,
}


def unasked_loop_calls(*, source: str) -> list[tuple[int, str]]:
    """Find every engine sprite method called unasked on the name a loop binds.

    Any ``for`` (or comprehension) binding a name, whatever it loops over (a group, a list, a
    dict's values, a tuple written out: its name says nothing of what it holds), in whose body an
    engine sprite method is called on that name without the shared way of asking
    (``glitchygames.sprite_calls``) or an ``isinstance`` holding there.

    Args:
        source: A module's source.

    Returns:
        (line, ``name.method``) for each.

    """
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.For | ast.AsyncFor):
            loops = [(node.target, node.body)]
        elif isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            element = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            loops = [(generator.target, element) for generator in node.generators]
        else:
            continue
        for target, body in loops:
            if not isinstance(target, ast.Name):
                continue
            prefix = f'{target.id}.'
            # A comprehension's element is an expression: wrapped as a statement, so the scan
            # reads the element's own call too (it reads a node's children, not the node)
            statements = [
                part if isinstance(part, ast.stmt) else ast.Expr(value=part) for part in body
            ]
            found.extend(
                (line, what)
                for line, what in _unasked_calls_in(
                    tree=ast.Module(body=statements, type_ignores=[])
                )
                if what.startswith(prefix)
            )
    return sorted(set(found))


def member_unasked_loop_calls() -> dict[tuple[str, str], list[int]]:
    """Return every unasked call on a loop's name in the members' own source.

    Returns:
        (file from the repository root, what) -> the lines it is on.

    """
    calls: dict[tuple[str, str], list[int]] = {}
    for layer in MEMBER_LAYERS:
        for path in sorted((PROJECT_ROOT / 'src' / layer).glob('*/src/**/*.py')):
            relative = path.relative_to(PROJECT_ROOT).as_posix()
            for line, what in unasked_loop_calls(source=path.read_text(encoding='utf-8')):
                calls.setdefault((relative, what), []).append(line)
    return calls


def test_members_call_sprite_methods_on_a_loops_sprites_only_after_asking():
    """A game, demo or app asks each sprite it loops over before calling an engine method on it.

    A scene's group may hold a replay's ghost or a plain pygame sprite, neither with the engine's
    hooks (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).
    """
    calls = member_unasked_loop_calls()
    unlisted = [
        f'{relative}:{line}: {what}'
        for (relative, what), lines in calls.items()
        if (relative, what) not in ALLOWED_MEMBER_CALLS
        for line in lines
    ]
    assert unlisted == [], (
        'call these through glitchygames.sprite_calls.call_sprite_handler (or sprite_method), '
        f'or list them in ALLOWED_MEMBER_CALLS with the reason: {unlisted}'
    )
    stale = {
        key: (allowed, len(calls.get(key, [])))
        for key, allowed in ALLOWED_MEMBER_CALLS.items()
        if len(calls.get(key, [])) != allowed
    }
    assert stale == {}, f'ALLOWED_MEMBER_CALLS is out of date, (listed, found): {stale}'


def test_the_member_scan_reads_every_members_source():
    """The scan reaches every game, demo and app: a folder it misses would pass unread."""
    scanned = {
        path.relative_to(PROJECT_ROOT / 'src').parts[:2]
        for layer in MEMBER_LAYERS
        for path in (PROJECT_ROOT / 'src' / layer).glob('*/src/**/*.py')
    }
    members = {
        (layer, member.name)
        for layer in MEMBER_LAYERS
        for member in (PROJECT_ROOT / 'src' / layer).iterdir()
        if (member / 'src').is_dir()
    }

    assert members
    assert scanned == members


@pytest.mark.parametrize(
    ('source', 'expected'),
    [
        (
            'for sprite in self.all_sprites:\n    sprite.dt_tick(dt)',
            [(2, 'sprite.dt_tick')],
        ),
        (
            'for enemy in list(self.enemy_sprites):\n    enemy.dt_tick(dt)',
            [(2, 'enemy.dt_tick')],
        ),
        (
            (
                'for strip in self.film_strip_sprites.values():\n'
                '    strip.on_mouse_motion_event(event)'
            ),
            [(2, 'strip.on_mouse_motion_event')],
        ),
        (
            (
                'for sprite in self.sprites_at_position(pos=position):\n'
                '    if sprite.visible:\n'
                '        sprite.on_mouse_drag_event(event, trigger)'
            ),
            [(3, 'sprite.on_mouse_drag_event')],
        ),
        ('[sprite.dt_tick(dt) for sprite in scene.all_sprites]', [(1, 'sprite.dt_tick')]),
        # The round-1 scan read a group by "sprites" in its name, and missed these
        ('for ball in self.balls:\n    ball.dt_tick(dt)', [(2, 'ball.dt_tick')]),
        ('for kid in self.kids.values():\n    kid.dt_tick(dt)', [(2, 'kid.dt_tick')]),
        (
            (
                'for slider in (self.red_slider, self.blue_slider):\n'
                '    slider.on_left_mouse_button_up_event(event)'
            ),
            [(2, 'slider.on_left_mouse_button_up_event')],
        ),
    ],
    ids=[
        "the scene's group",
        'a copy of a group',
        'the values of a dict of sprites',
        'the sprites under the pointer',
        'a comprehension',
        'a group named otherwise',
        "a dict's values named otherwise",
        'a tuple written out',
    ],
)
def test_the_member_scan_finds_a_loop_calling_an_engine_method_unasked(source, expected):
    """Each loop calling an engine method on its name unasked is found, whatever it loops over."""
    assert unasked_loop_calls(source=source) == expected


@pytest.mark.parametrize(
    'source',
    [
        "for sprite in self.all_sprites:\n    call_sprite_handler(sprite, 'dt_tick', dt)",
        (
            'for sprite in self.all_sprites:\n'
            '    if isinstance(sprite, Enemy):\n'
            '        sprite.dt_tick(dt)'
        ),
        'for sprite in self.all_sprites:\n    sprite.dirty = 1\n    self.player.dt_tick(dt)',
        'for sprite in self.all_sprites:\n    sprite.update()',
        'for index, sprite in enumerate(self.all_sprites):\n    sprite.update()',
    ],
    ids=[
        'the shared way',
        'asked by type',
        'a call on something else',
        "pygame's own",
        "pygame's own, unpacked",
    ],
)
def test_the_member_scan_passes_an_asked_or_unrelated_loop(source):
    """Asked, narrowed, or not an engine method on the loop's sprite: nothing is found."""
    assert unasked_loop_calls(source=source) == []


def test_the_member_scan_fails_a_planted_offender(mocker):
    """A member tick loop that calls dt_tick unasked, planted in a game, fails the member check."""
    planted = PROJECT_ROOT / 'src/games/paddleslap/src/paddleslap/__init__.py'
    real_read_text = type(planted).read_text

    def read_with_the_old_loop(self, *arguments, **keyword_arguments):
        text = real_read_text(self, *arguments, **keyword_arguments)
        if self == planted:
            return text.replace(
                'self.tick_sprites(dt=dt)',
                'for sprite in self.all_sprites:\n            sprite.dt_tick(dt)',
            )
        return text

    mocker.patch.object(type(planted), 'read_text', read_with_the_old_loop)

    with pytest.raises(AssertionError, match=r'paddleslap/__init__\.py:\d+: sprite\.dt_tick'):
        test_members_call_sprite_methods_on_a_loops_sprites_only_after_asking()
