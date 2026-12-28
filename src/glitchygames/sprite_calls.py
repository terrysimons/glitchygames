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
those methods on a sprite of unknown kind itself. A pass over a whole group every frame asks
through ``SpriteHandlerPlans`` (below), which decides once per class what a class's sprites need.
A game, demo or app that ticks or calls each sprite of a group asks here too, and the same
file scans the members' loops (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).
"""

from __future__ import annotations

from enum import Enum
from operator import methodcaller
from typing import TYPE_CHECKING, Any, TypeIs, cast

import pygame

if TYPE_CHECKING:
    from collections.abc import Callable, Container, Iterable, Iterator, Mapping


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


def membership_check(
    group: Container[Any],
) -> Callable[[Any], bool]:
    """Return the fastest "is this sprite still in the group" question the group can answer.

    ``sprite in group`` runs ``Group.has()`` and ``has_internal()`` in Python for every question,
    which made a dispatch walk with ``skipping_removed`` cost 3-4 times a plain loop (the owner's
    audit, 2026-12-28). A pygame group keeps its members in the ``spritedict`` mapping, whose own
    ``__contains__`` is the same answer without the Python calls (about half the overhead). A
    group that is not a pygame group (a list, a set, any container) is asked with ``in``.

    The mapping is the group's own, so a sprite added or removed later is seen: the check is a
    view, not a snapshot.

    Args:
        group: The scene's group, or any container.

    Returns:
        A function taking a sprite and returning whether the group still holds it.

    """
    if isinstance(group, pygame.sprite.AbstractGroup):
        pygame_group = cast('pygame.sprite.AbstractGroup[Any]', group)
        return pygame_group.spritedict.__contains__
    return group.__contains__


class _Reach(Enum):
    """How a handler is reached on the sprites of one class."""

    # The class defines it: take the sprite's (an instance's own replaces it by normal lookup)
    DEFINED = 'defined'
    # The class has none, or only the engine's empty default: nothing to call unless the instance
    # was given one of its own (read from the instance's __dict__ each time)
    NONE_UNLESS_INSTANCE_HAS_ONE = 'none unless the instance has one'
    # The class answers attribute lookups itself (__getattr__): ask by name, as ``sprite_method``
    ASK_BY_NAME = 'ask by name'


class SpriteHandlerPlans:
    """What a loop over a group asks of each sprite's class, decided once per class.

    A loop that calls a handler or hook on every sprite every frame (``Scene.update``'s nested
    sprites, ``Scene.dt_tick``'s tick) would otherwise ask each sprite by name each frame
    (``call_sprite_handler``: ``getattr``, ``callable``) and test its type, though both answers
    depend only on its class (the owner's inter-frame tick audit, 2026-12-28, item 6;
    bugs/2026-12-28-scene-update-asked-every-sprite-every-frame.md). This is the same ask-first
    rule (a sprite without the handler is passed over), with the decision kept per class.

    The caller keeps one instance (a scene keeps its own), never module state: so several games
    in one process share nothing, and a new scene decides again (a test patching a class before
    making its scene is seen). A class is decided when first met, so classes made at run time
    work. Not seen: a method assigned to a class, or a class registered with an ABC, after a
    sprite of it was met by the same instance; an instance's own method is.
    """

    def __init__(
        self, *, empty_defaults: Mapping[str, Callable[..., object]] | None = None
    ) -> None:
        """Make an empty set of decisions.

        Args:
            empty_defaults: Per handler name, the engine's do-nothing default
                (``SpriteInterface.update_nested_sprites``): a class whose handler is that very
                function is passed over, as one with no handler.

        """
        self._empty_defaults = dict(empty_defaults or {})
        self._reach_by_handler: dict[str, dict[type, _Reach]] = {}
        self._kind_by_class: dict[type, dict[type, bool]] = {}

    def handler_for_sprite(self, sprite: object, handler_name: str) -> Callable[..., object] | None:
        """Return the sprite's handler to call now, or None when there is nothing to call.

        The per-class equivalent of ``sprite_method`` (and what ``call_sprite_handler`` asks).

        Args:
            sprite: The sprite, of any kind.
            handler_name: The handler or hook (``update_nested_sprites``, ...).

        Returns:
            The bound method, or None.

        """
        sprite_class = type(sprite)
        reach_by_class = self._reach_by_handler.setdefault(handler_name, {})
        reach = reach_by_class.get(sprite_class)
        if reach is None:
            reach = reach_by_class[sprite_class] = self._decide(
                sprite_class=sprite_class, handler_name=handler_name
            )
        if reach is _Reach.DEFINED:
            return getattr(sprite, handler_name)
        if reach is _Reach.NONE_UNLESS_INSTANCE_HAS_ONE:
            own_attributes: dict[str, Any] = getattr(sprite, '__dict__', {})
            return sprite_method(sprite, handler_name) if handler_name in own_attributes else None
        return sprite_method(sprite, handler_name)

    def call_on_each_present(
        self,
        *,
        sprites: Iterable[object],
        present: Container[Any],
        handler_name: str,
        arguments: tuple[object, ...] = (),
    ) -> None:
        """Call a handler on each sprite that has it and is still present when its turn comes.

        The whole of a per-frame pass (``Scene.tick_sprites``) in one place, so that a sprite of a
        class that defines the handler is called with no per-sprite call into this object: the
        pass is as ask-first as ``handler_for_sprite`` but a function call cheaper per sprite
        (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md). A sprite removed by an
        earlier call is passed over; one removed and added back is called.

        Args:
            sprites: What to walk (the caller's snapshot of its group).
            present: Whether a sprite is still present, asked with ``in`` as each is reached
                (``membership_check``, or a pygame group's ``spritedict``).
            handler_name: The handler or hook (``dt_tick``).
            arguments: What it takes.

        """
        reach_by_class = self._reach_by_handler.setdefault(handler_name, {})
        # One C-level call per sprite: look the handler up on it and call it with the arguments
        call_handler = methodcaller(handler_name, *arguments)
        defined = _Reach.DEFINED
        for sprite in sprites:
            if sprite not in present:
                continue
            if reach_by_class.get(type(sprite)) is defined:
                call_handler(sprite)
                continue
            handler = self.handler_for_sprite(sprite, handler_name)
            if handler is not None:
                handler(*arguments)

    def is_kind_of[Kind](self, sprite: object, kind: type[Kind]) -> TypeIs[Kind]:
        """Return whether the sprite is of the kind (``isinstance``), decided once per class.

        Args:
            sprite: The sprite, of any kind.
            kind: The class asked about (an ABC's ``isinstance`` is the costly part).

        Returns:
            True when the sprite's class is a subclass of the kind.

        """
        sprite_class = type(sprite)
        answers = self._kind_by_class.setdefault(sprite_class, {})
        answer = answers.get(kind)
        if answer is None:
            answer = answers[kind] = issubclass(sprite_class, kind)
        return answer

    def _decide(self, *, sprite_class: type, handler_name: str) -> _Reach:
        """Decide how a class's sprites reach a handler.

        Returns:
            How, for every sprite of the class.

        """
        answers_itself = (
            getattr(sprite_class, '__getattr__', None) is not None
            or sprite_class.__getattribute__ is not object.__getattribute__
        )
        method = getattr(sprite_class, handler_name, None)
        if answers_itself or (method is not None and not callable(method)):
            return _Reach.ASK_BY_NAME
        if method is None or method is self._empty_defaults.get(handler_name):
            return _Reach.NONE_UNLESS_INSTANCE_HAS_ONE
        return _Reach.DEFINED


def skipping_removed[Item](
    items: Iterable[Item], *, still_present: Callable[[Item], bool]
) -> Iterator[Item]:
    """Walk a snapshot of items, skipping each one a callback removed since the walk began.

    The rule for every dispatch that calls handlers while walking a copy of a list (the owner,
    2026-12-28, "removed means skipped", as for collisions): an item that was present when the
    walk began and no longer is, is not reached; one removed and added back is present when
    reached, so it is; one added during the walk is not in the snapshot, so it waits for the
    next event. An item that was not present at the start (a sprite handed an event without
    being in the scene's group) is reached, as it was before.

    Presence is asked as each item is reached, so a callback's removal of a later item is seen.

    Args:
        items: What to walk: a snapshot is taken when the walk starts (its first item).
        still_present: Whether an item is still where it was (``sprite in group``).

    Yields:
        Each item of the snapshot not removed since the walk began.

    """
    snapshot = list(items)
    present_at_start = {id(item) for item in snapshot if still_present(item)}
    for item in snapshot:
        if id(item) in present_at_start and not still_present(item):
            continue
        yield item
