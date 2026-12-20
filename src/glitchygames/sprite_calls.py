"""The engine's one way to call a method on a sprite it did not make: ask first, then call.

A scene's group may hold any sprite pygame's groups take: the engine's own (every one a
``RootSprite``, with all of the engine's handlers and hooks), a replay's ghost
(glitchygames/replay/ghosts.py) and pygame's own sprites, which have none of them. So every
engine path that calls an engine method on a sprite of a group, on the sprites under the pointer
or on a sprite that captured a press asks the sprite for the method here, and a sprite without
it is passed over (the owner, 2026-12-19:
bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame.md, and the mouse's
bugs/2026-12-16-a-mouse-release-over-a-replays-ghost-crashes.md).

``tests/test_sprite_calls_ask_first.py`` holds the engine to it: no engine module calls one of
those methods on a sprite of unknown kind itself. A game, demo or app that ticks or calls each
sprite of a group asks here too, and the same file scans the members' loops over a group
(bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def sprite_method(sprite: object, method_name: str) -> Callable[..., object] | None:
    """Return a sprite's method of that name, or None when it has none.

    For a caller that must know before it calls (key capture notes the sprite first); one that
    only calls uses ``call_sprite_handler``.

    Args:
        sprite: The sprite, of any kind.
        method_name: The method (``update_nested_sprites``, ``on_key_up_event``, ...).

    Returns:
        The bound method, or None when the sprite has nothing callable of that name.

    """
    method = getattr(sprite, method_name, None)
    return method if callable(method) else None


def call_sprite_handler(sprite: object, handler_name: str, *arguments: object) -> bool:
    """Call a sprite's handler or hook, if it has one.

    Every ``RootSprite`` has all of the engine's (silent by default). A sprite with none, as
    pygame's own, is passed over; one with only some of them gets no call it lacks.

    Args:
        sprite: The sprite, of any kind.
        handler_name: The handler or hook (``on_mouse_focus_event``, ``update_nested_sprites``,
            ...).
        *arguments: What it takes.

    Returns:
        True when the sprite had it and it was called.

    """
    handler = sprite_method(sprite, handler_name)
    if handler is None:
        return False
    handler(*arguments)
    return True
