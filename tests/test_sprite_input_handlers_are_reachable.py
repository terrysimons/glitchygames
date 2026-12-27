"""Every input handler on an engine sprite is reached by the engine's dispatch, or listed with why.

A handler that no dispatch path calls looks fully tested when a test calls it by hand, and the
behavior it holds exists only for an owner that knows to call it: a bare ``InputBox`` once took no
click and no key release that way
(bugs/2026-12-18-a-bare-input-box-takes-no-click-and-no-key-release.md).

So this collects every ``on_*_event`` defined on an engine class standing on ``RootSprite`` (an AST
scan of ``src/glitchygames``, then the class itself), and drives a probe sprite on the running
widget stage with a player's input, posted through the engine: the pointer over it and away,
each button's click and drag, the wheel, and a key pressed and let go while it has the focus. The
names the dispatch called on the probe are the reached ones; ``on_mouse_wheel_event`` counts as
reached only for a class that takes the wheel (``TAKES_MOUSE_WHEEL``), since only such a sprite is
handed a turn. Joystick, controller and system events go to the scene only
(docs/architecture/event_system.md), so the probe is not driven with them: a sprite handler of
theirs is never reached.

Each handler the probe does not reach is listed in ``UNREACHED_HANDLERS`` with its reason. A new
unreached handler fails here, and so does a listed one that is reached now or no longer defined,
so the list only shrinks.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

import pygame
import pytest

from glitchygames.sprites import Sprite
from glitchygames.sprites.root_sprite import RootSprite
from tests.ast_scanning import PROJECT_ROOT
from tests.ui.running_widgets_support import WidgetStage, running_widgets

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from glitchygames.events import MouseWheelEvent

ENGINE_SOURCE = PROJECT_ROOT / 'src' / 'glitchygames'
WHEEL_HANDLER = 'on_mouse_wheel_event'

# The reasons a handler may go unreached
DEAD_TO_DECIDE = 'dead: to decide'
INTERFACE_STUB = (
    'interface: required by the MouseEvents or KeyboardEvents interface RootSprite implements; '
    'the scene takes the event itself and never hands it to a sprite (the wheel: only to a '
    'sprite that takes it, TAKES_MOUSE_WHEEL, which RootSprite does not)'
)
OWNER_FORWARDS = 'owner-forwarded: only an owner that forwards the input calls it'
CALLBACK = 'a callback another widget is given, not an input handler the dispatch looks up'

# Each unreached handler, by (module, class, handler), and why. Only shrinks
UNREACHED_HANDLERS: Final = MappingProxyType({
    # Sprite: enter and exit (no dispatcher since #87), mouse chords (no such event), and the
    # joystick and system events (the scene's only)
    ('glitchygames.sprites.sprite', 'Sprite', 'on_mouse_enter_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_mouse_exit_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_mouse_chord_down_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_mouse_chord_up_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_joy_axis_motion_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_joy_button_down_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_joy_button_up_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_joy_hat_motion_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_joy_ball_motion_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_active_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_video_resize_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_video_expose_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_sys_wm_event'): DEAD_TO_DECIDE,
    ('glitchygames.sprites.sprite', 'Sprite', 'on_user_event'): DEAD_TO_DECIDE,
    # BitmappySprite: mouse chords, and the wheel of a sprite that does not take it
    (
        'glitchygames.sprites.bitmappy_sprite',
        'BitmappySprite',
        'on_mouse_chord_down_event',
    ): DEAD_TO_DECIDE,
    ('glitchygames.sprites.bitmappy_sprite', 'BitmappySprite', 'on_mouse_chord_up_event'): (
        DEAD_TO_DECIDE
    ),
    ('glitchygames.sprites.bitmappy_sprite', 'BitmappySprite', 'on_mouse_wheel_event'): (
        DEAD_TO_DECIDE
    ),
    # Menus: the enter and exit chain (its only effect, has_focus, draws nothing new) and the
    # wheel (neither takes it)
    ('glitchygames.ui.menus', 'MenuBar', 'on_mouse_enter_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.menus', 'MenuBar', 'on_mouse_exit_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.menus', 'MenuBar', 'on_mouse_wheel_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.menus', 'MenuItem', 'on_mouse_enter_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.menus', 'MenuItem', 'on_mouse_exit_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.menus', 'MenuItem', 'on_mouse_wheel_event'): DEAD_TO_DECIDE,
    # InputDialog: its box's on_cancel is on_cancel_event, and no owner submits its box
    ('glitchygames.ui.inputs', 'InputDialog', 'on_input_box_cancel_event'): DEAD_TO_DECIDE,
    ('glitchygames.ui.inputs', 'InputDialog', 'on_input_box_submit_event'): DEAD_TO_DECIDE,
    # RootSprite's stubs the interfaces require
    ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_key_chord_down_event'): (INTERFACE_STUB),
    ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_key_chord_up_event'): INTERFACE_STUB,
    ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_mouse_scroll_down_event'): (
        INTERFACE_STUB
    ),
    ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_mouse_scroll_up_event'): (
        INTERFACE_STUB
    ),
    ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_mouse_wheel_event'): INTERFACE_STUB,
    # Owners: Bitmappy's editor (its AI box), the text-input demo (Return submits), and an owner
    # that forwards a release to an InputBox (the box takes its own click too)
    ('glitchygames.ui.text_widgets', 'MultiLineTextBox', 'on_mouse_up_event'): OWNER_FORWARDS,
    ('glitchygames.ui.inputs', 'InputBox', 'on_mouse_up_event'): OWNER_FORWARDS,
    ('glitchygames.ui.inputs', 'InputBox', 'on_input_box_submit_event'): OWNER_FORWARDS,
    # The InputBox's on_confirm and on_cancel in an InputDialog
    ('glitchygames.ui.inputs', 'InputDialog', 'on_confirm_event'): CALLBACK,
    ('glitchygames.ui.inputs', 'InputDialog', 'on_cancel_event'): CALLBACK,
})

type HandlerKey = tuple[str, str, str]


class WheelIgnoringStage(WidgetStage):
    """The widget stage, ignoring a wheel turn no sprite takes, as a game with widgets declares."""

    def on_mouse_wheel_event(self, event: MouseWheelEvent) -> None:
        """Ignore it: the probe that does not take the wheel leaves the turn to the scene."""


def _is_handler_name(name: str) -> bool:
    return name.startswith('on_') and name.endswith('_event')


def engine_classes_with_handlers() -> dict[tuple[str, str], list[str]]:
    """Return each engine class body that defines handlers, by (module, class), with their names.

    An AST scan, so a class is found wherever in the engine it lives; nested classes included.

    Returns:
        The classes and the handler names their own bodies define.

    """
    found: dict[tuple[str, str], list[str]] = {}
    for path in sorted(ENGINE_SOURCE.rglob('*.py')):
        module = '.'.join(path.relative_to(ENGINE_SOURCE.parent).with_suffix('').parts)
        module = module.removesuffix('.__init__')
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            names = [
                item.name
                for item in node.body
                if isinstance(item, ast.FunctionDef) and _is_handler_name(item.name)
            ]
            if names:
                found[module, node.name] = names
    return found


def sprite_handlers() -> dict[HandlerKey, type]:
    """Return every handler defined on an engine class standing on RootSprite, with its class.

    Returns:
        The handlers, by (module, class, handler).

    """
    handlers: dict[HandlerKey, type] = {}
    for (module_name, class_name), names in engine_classes_with_handlers().items():
        candidate = getattr(importlib.import_module(module_name), class_name, None)
        if not (inspect.isclass(candidate) and issubclass(candidate, RootSprite)):
            continue
        for name in names:
            handlers[module_name, class_name, name] = candidate
    return handlers


def drive_a_probe(*, names: Iterable[str], takes_the_wheel: bool) -> set[str]:
    """Drive a probe sprite on the running stage as a player would; return the names called.

    Args:
        names: The handler names the probe records.
        takes_the_wheel: The probe's ``TAKES_MOUSE_WHEEL``.

    Returns:
        The handler names the engine's dispatch called on the probe.

    """
    called: set[str] = set()

    def recorder(name: str) -> Callable[..., None]:
        def record(_self: object, *_arguments: object, **_keywords: object) -> None:
            called.add(name)

        return record

    probe_class = type(
        'HandlerProbe',
        (Sprite,),
        {'TAKES_MOUSE_WHEEL': takes_the_wheel} | {name: recorder(name) for name in names},
    )
    with running_widgets(scene_class=WheelIgnoringStage) as stage:
        probe = stage.place(probe_class(100, 100, 100, 100, name='probe', groups=stage.groups))
        middle = (150, 150)
        stage.move_mouse(middle)
        stage.move_mouse((160, 160))
        for button in (1, 2, 3):
            stage.click(middle, button=button)
            stage.drag(middle, (170, 170), button=button)
        stage.turn_wheel(notches=1, at=middle)
        stage.turn_wheel(notches=-1, at=middle)
        probe.is_active = True
        stage.type_key(pygame.K_a, unicode='a')
        probe.is_active = False
        stage.move_mouse((5, 5))
    return called


def unreached_and_stale(
    *,
    handlers: Mapping[HandlerKey, type],
    reached_by_any: set[str],
    reached_by_wheel_takers: set[str],
    listed: Mapping[HandlerKey, str],
) -> tuple[set[HandlerKey], set[HandlerKey]]:
    """Compare the handlers the dispatch reaches with the list of unreached ones.

    Args:
        handlers: Every handler, with its class.
        reached_by_any: The names the dispatch calls on any sprite.
        reached_by_wheel_takers: The names it calls on a sprite that takes the wheel.
        listed: The handlers listed as unreached.

    Returns:
        The unreached handlers not listed, and the listed ones that are reached or gone.

    """
    unreached = {
        key
        for key, owner in handlers.items()
        if key[2] not in reached_by_any
        and not (getattr(owner, 'TAKES_MOUSE_WHEEL', False) and key[2] in reached_by_wheel_takers)
    }
    return unreached - set(listed), set(listed) - unreached


@pytest.mark.draws_frames
def test_every_sprite_input_handler_is_reached_or_listed():
    """An unreached handler not listed fails, and so does a listed one that is reached or gone."""
    handlers = sprite_handlers()
    names = {key[2] for key in handlers}
    reached_by_any = drive_a_probe(names=names, takes_the_wheel=False)
    reached_by_wheel_takers = drive_a_probe(names=names, takes_the_wheel=True)
    # The probe's input arrived: the dispatch's own paths each called something
    assert {'on_mouse_motion_event', 'on_left_mouse_button_up_event', 'on_key_up_event'} <= (
        reached_by_any
    )
    assert WHEEL_HANDLER in reached_by_wheel_takers
    assert WHEEL_HANDLER not in reached_by_any

    unlisted, stale = unreached_and_stale(
        handlers=handlers,
        reached_by_any=reached_by_any,
        reached_by_wheel_takers=reached_by_wheel_takers,
        listed=UNREACHED_HANDLERS,
    )

    assert unlisted == set(), (
        'no dispatch path reaches these handlers: wire them, or list each in '
        f'UNREACHED_HANDLERS with its reason: {sorted(unlisted)}'
    )
    assert stale == set(), (
        f'these are reached now or no longer defined: remove them from UNREACHED_HANDLERS: '
        f'{sorted(stale)}'
    )


def test_the_scan_finds_the_engine_sprite_handlers():
    """The scan sees nested and subclassed widgets, and leaves out scenes and managers."""
    handlers = sprite_handlers()

    assert ('glitchygames.ui.inputs', 'InputBox', 'on_key_up_event') in handlers
    assert ('glitchygames.sprites.root_sprite', 'RootSprite', 'on_mouse_wheel_event') in handlers
    assert not any(class_name == 'Scene' for _module, class_name, _name in handlers)


def test_a_planted_unreached_handler_fails_and_a_reached_listed_one_is_stale():
    """A new handler nothing reaches is reported, and so is a listed one the dispatch reaches."""
    button = ('glitchygames.ui.buttons', 'ButtonSprite', 'on_mouse_hover_event')
    clicked = ('glitchygames.ui.buttons', 'ButtonSprite', 'on_left_mouse_button_up_event')

    unlisted, stale = unreached_and_stale(
        handlers={button: object, clicked: object},
        reached_by_any={'on_left_mouse_button_up_event'},
        reached_by_wheel_takers=set(),
        listed={clicked: DEAD_TO_DECIDE},
    )

    assert unlisted == {button}
    assert stale == {clicked}


def test_the_wheel_counts_only_for_a_sprite_that_takes_it():
    """The wheel handler of a sprite that takes the wheel is reached; another's is not."""

    class TakesTheWheel:
        TAKES_MOUSE_WHEEL = True

    class IgnoresTheWheel:
        TAKES_MOUSE_WHEEL = False

    taker = ('module', 'Taker', WHEEL_HANDLER)
    ignorer = ('module', 'Ignorer', WHEEL_HANDLER)

    unlisted, stale = unreached_and_stale(
        handlers={taker: TakesTheWheel, ignorer: IgnoresTheWheel},
        reached_by_any=set(),
        reached_by_wheel_takers={WHEEL_HANDLER},
        listed={},
    )

    assert unlisted == {ignorer}
    assert stale == set()
