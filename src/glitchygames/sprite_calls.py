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
from typing import TYPE_CHECKING, Any, TypeIs, cast, override

import pygame

from glitchygames.dirty_area_group import DirtyAreaGroup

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


class RemovalNotingGroup(DirtyAreaGroup):
    """The engine's sprite group: a ``DirtyAreaGroup`` that notes who left (and joined) in a walk.

    Every pygame removal (``Sprite.kill()``, ``Group.remove()``, ``Group.empty()``) goes through
    ``remove_internal``, and every addition through ``add_internal``. While a walk over a snapshot
    of the group is open (``begin_walk``), each is noted in the walk's log, so a walk in which
    nothing left and nothing joined (nearly every frame) asks no membership question per sprite;
    one in which something did asks as it always did (the owner, 2026-12-28; the numbers and the
    reason are in bugs/2026-12-28-removal-hook-marks-who-left-during-a-walk.md).

    It is the one engine group: being a ``DirtyAreaGroup`` it also covers a busy frame with one
    rect (glitchygames/dirty_area_group.py), so a scene's group has both.

    A group that is not this class (a plain pygame group, or any container a game hands a scene)
    has no log: the walks fall back to asking ``membership_check`` for every sprite.
    """

    def __init__(self, *sprites: Any, **kwargs: Any) -> None:
        """Make the group; ``LayeredDirty``'s arguments.

        Args:
            *sprites: The sprites to start with.
            **kwargs: ``LayeredDirty``'s keyword options.

        """
        # Before the base class adds the starting sprites (it calls add_internal)
        self._walk_logs: list[list[tuple[Any, bool]]] = []
        super().__init__(*sprites, **kwargs)

    def begin_walk(self) -> list[tuple[Any, bool]]:
        """Open a walk's log: every removal and addition from now is noted in it.

        Returns:
            The log, empty until something leaves or joins: ``(sprite, left)`` in order, ``left``
            True for a removal. Hand it back to ``end_walk`` (in a ``finally``).

        """
        log: list[tuple[Any, bool]] = []
        self._walk_logs.append(log)
        return log

    def end_walk(self, log: list[tuple[Any, bool]]) -> None:
        """Close a walk's log (walks may be nested: each closes its own).

        Args:
            log: What ``begin_walk`` returned.

        """
        walk_logs = self._walk_logs
        # The usual close is of the innermost walk, the last opened: no search
        if walk_logs and walk_logs[-1] is log:
            walk_logs.pop()
            return
        for index in range(len(walk_logs) - 1, -1, -1):
            if walk_logs[index] is log:
                del walk_logs[index]
                return

    @override
    def remove_internal(self, sprite: Any) -> None:
        """Note the removal in each open walk, then remove (the one door of every removal)."""
        for log in self._walk_logs:
            log.append((sprite, True))
        super().remove_internal(sprite)

    @override
    def add_internal(self, sprite: Any, layer: Any = None) -> None:
        """Note the addition in each open walk, then add (the one door of every addition)."""
        for log in self._walk_logs:
            log.append((sprite, False))
        super().add_internal(sprite, layer)


def engine_groups_that_hear_every_removal_of(sprite: object) -> list[RemovalNotingGroup] | None:
    """Return the sprite's groups when every one of them notes its removals, else None.

    Such a sprite cannot leave its last group without one of these groups noting it in an open
    walk (``RemovalNotingGroup.begin_walk``), so a pass that opened a walk on each asks it
    ``alive()`` only after hearing it left a group. A sprite in any other pygame group, or in
    none, or that is not a pygame sprite, is not heard from.

    Args:
        sprite: Any object.

    Returns:
        The groups (at least one, all ``RemovalNotingGroup``), or None.

    """
    if not isinstance(sprite, pygame.sprite.Sprite):
        return None
    groups = sprite.groups()
    engine_groups = [group for group in groups if isinstance(group, RemovalNotingGroup)]
    if not groups or len(engine_groups) != len(groups):
        return None
    return engine_groups


def left_since_the_walk_began(log: list[tuple[Any, bool]], *, item: object) -> bool:
    """Return whether an item absent now was in the group when the walk began.

    The log's first note of the item says it: a removal means it was in the group at the start
    (only a member can be removed); an addition means it was not (it joined during the walk, as
    an item handed an event without being in the group); no note means it never was in it.

    Args:
        log: The walk's log (``RemovalNotingGroup.begin_walk``).
        item: An item the group no longer holds.

    Returns:
        True when the item was in the group at the start (so it was removed during the walk).

    """
    for noted, left in log:
        if noted is item:
            return left
    return False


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
    # The same, and its sprites have no instance __dict__ (__slots__): nothing, ever
    NONE = 'none'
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
        self._answers_by_kind: dict[type, dict[type, bool]] = {}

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
        if reach is _Reach.NONE:
            return None
        if reach is _Reach.NONE_UNLESS_INSTANCE_HAS_ONE:
            own_attributes: dict[str, Any] = getattr(sprite, '__dict__', {})
            return sprite_method(sprite, handler_name) if handler_name in own_attributes else None
        return sprite_method(sprite, handler_name)

    def call_on_each_present(
        self,
        *,
        present: Container[Any],
        handler_name: str,
        sprites: Iterable[object] | None = None,
        arguments: tuple[object, ...] = (),
    ) -> None:
        """Call a handler on each sprite that has it and is still present when its turn comes.

        The whole of a per-frame pass (``Scene.tick_sprites``) in one place, so that a sprite of a
        class that defines the handler is called with no per-sprite call into this object: the
        pass is as ask-first as ``handler_for_sprite`` but a function call cheaper per sprite
        (bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md). A sprite removed by an
        earlier call is passed over; one removed and added back is called.

        Args:
            present: Whether a sprite is still present, asked with ``in`` as each is reached: a
                container, or a pygame group (asked through its ``spritedict``). The engine's
                ``RemovalNotingGroup`` asks nothing while no sprite has left it during the walk,
                and then the walk is of the group's own snapshot, taken here.
            handler_name: The handler or hook (``dt_tick``).
            sprites: What to walk (the caller's snapshot); a pygame group's own snapshot when
                not given. Refused with a ``RemovalNotingGroup``: its walk trusts that every sprite
                walked is in the group, which only the group's own snapshot guarantees.
            arguments: What it takes.

        Raises:
            ValueError: ``sprites`` is given with a ``RemovalNotingGroup``, or is missing with
                a container that is not a pygame group.

        """
        if isinstance(present, RemovalNotingGroup):
            if sprites is not None:
                message = (
                    "call_on_each_present walks a RemovalNotingGroup's own snapshot: "
                    'give no sprites'
                )
                raise ValueError(message)
            self._call_each_noting(group=present, handler_name=handler_name, arguments=arguments)
            return
        if isinstance(present, pygame.sprite.AbstractGroup):
            group = cast('pygame.sprite.AbstractGroup[Any]', present)
            # Any other pygame group: its table answers without ``has()`` and ``has_internal()``
            present = group.spritedict
            if sprites is None:
                sprites = group.sprites()
        elif sprites is None:
            message = 'call_on_each_present needs the sprites to walk, unless present is a group'
            raise ValueError(message)
        self._call_each_asking(
            sprites=sprites, present=present, handler_name=handler_name, arguments=arguments
        )

    # The two walks below repeat the loop on purpose: one check fewer per sprite on the
    # asking path (a shared loop made it 6-7% slower than the base), and a call per sprite
    # into a shared body costs more than the loop (see
    # bugs/2026-12-28-tick-pass-asked-every-sprite-every-frame.md).
    # tests/test_sprite_calls.py holds both to the same results.

    def _call_each_asking(
        self,
        *,
        sprites: Iterable[object],
        present: Container[Any],
        handler_name: str,
        arguments: tuple[object, ...],
    ) -> None:
        """Walk the sprites, calling the handler on each that has it and is present.

        Args:
            sprites: What to walk.
            present: What to ask whether a sprite is present, for every sprite.
            handler_name: The handler or hook.
            arguments: What it takes.

        """
        reach_by_class = self._reach_by_handler.setdefault(handler_name, {})
        # One C-level call per sprite: look the handler up on it and call it with the arguments
        call_handler = methodcaller(handler_name, *arguments)
        defined = _Reach.DEFINED
        none = _Reach.NONE
        none_unless_own = _Reach.NONE_UNLESS_INSTANCE_HAS_ONE
        for sprite in sprites:
            if sprite not in present:
                continue
            reach = reach_by_class.get(type(sprite))
            if reach is defined:
                call_handler(sprite)
            elif reach is none or (
                reach is none_unless_own and handler_name not in sprite.__dict__
            ):
                continue
            else:
                handler = self.handler_for_sprite(sprite, handler_name)
                if handler is not None:
                    handler(*arguments)

    def _call_each_noting(
        self,
        *,
        group: RemovalNotingGroup,
        handler_name: str,
        arguments: tuple[object, ...],
    ) -> None:
        """Walk the engine group's own snapshot, asking about a sprite only once something left.

        The walk opens the group's log only at the first sprite that runs code: nothing can leave
        before code runs, so a log opened then misses no removal, and a pass in which no sprite
        has the handler (most frames' nested-sprites pass) opens none, as it asks nothing. That
        fixed cost is paid by every pass of every frame, so a small scene feels it
        (bugs/2026-12-28-small-scenes-paid-for-the-speed-round.md).

        Args:
            group: The engine's group, walked as it is when called.
            handler_name: The handler or hook.
            arguments: What it takes.

        """
        reach_by_class = self._reach_by_handler.setdefault(handler_name, {})
        # One C-level call per sprite: look the handler up on it and call it with the arguments
        call_handler = methodcaller(handler_name, *arguments)
        defined = _Reach.DEFINED
        none = _Reach.NONE
        none_unless_own = _Reach.NONE_UNLESS_INSTANCE_HAS_ONE
        table = group.spritedict
        # Named as objects: the group's sprites are Any, and type(sprite) would read as unknown
        walked_sprites: list[object] = group.sprites()
        left: list[tuple[Any, bool]] | None = None
        try:
            for sprite in walked_sprites:
                reach = reach_by_class.get(type(sprite))
                if reach is none or (
                    reach is none_unless_own and handler_name not in sprite.__dict__
                ):
                    continue
                if left is None:
                    left = group.begin_walk()
                if left and sprite not in table:
                    continue
                if reach is defined:
                    call_handler(sprite)
                else:
                    handler = self.handler_for_sprite(sprite, handler_name)
                    if handler is not None:
                        handler(*arguments)
        finally:
            if left is not None:
                group.end_walk(left)

    def is_kind_of[Kind](self, sprite: object, kind: type[Kind]) -> TypeIs[Kind]:
        """Return whether the sprite is of the kind (``isinstance``), decided once per class.

        Args:
            sprite: The sprite, of any kind.
            kind: The class asked about (an ABC's ``isinstance`` is the costly part).

        Returns:
            True when the sprite's class is a subclass of the kind.

        """
        sprite_class = type(sprite)
        answers = self.kind_answers(kind)
        answer = answers.get(sprite_class)
        if answer is None:
            answer = answers[sprite_class] = issubclass(sprite_class, kind)
        return answer

    def kind_answers(self, kind: type) -> dict[type, bool]:
        """Return the per-class answers ``is_kind_of`` keeps for one kind, to read in a hot loop.

        A pass over a whole group reads it inline (``answers.get(type(sprite))``, a miss asks
        ``is_kind_of``, which fills it), a call per sprite cheaper than calling ``is_kind_of``.

        Args:
            kind: The class asked about.

        Returns:
            A live view: class to whether it is a subclass of the kind, for the classes met.

        """
        return self._answers_by_kind.setdefault(kind, {})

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
            # A class whose sprites have no __dict__ (__slots__) can never be given a handler
            return (
                _Reach.NONE_UNLESS_INSTANCE_HAS_ONE if sprite_class.__dictoffset__ else _Reach.NONE
            )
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


def skipping_removed_from_group[Item](
    items: Iterable[Item], *, group: Container[Any]
) -> Iterator[Item]:
    """Return a walk of a snapshot of items, skipping each one the group lost since the walk began.

    ``skipping_removed`` with the group asked in the fastest way it can answer: the engine's
    ``RemovalNotingGroup`` notes who left and joined, so a walk in which nothing did asks nothing
    per item (an item not in the group at the start is reached, as in ``skipping_removed``); any
    other group or container is asked as ``skipping_removed`` does with ``membership_check``. The
    rule is the same either way: removed means skipped, removed and added back is reached, added
    during the walk waits.

    Args:
        items: What to walk: a snapshot is taken when the walk starts (its first item).
        group: The scene's group, or any container.

    Returns:
        An iterator of each item of the snapshot not removed since the walk began.

    """
    if not isinstance(group, RemovalNotingGroup):
        return skipping_removed(items, still_present=membership_check(group))
    return _skipping_removed_from_noting_group(items, group=group)


def _skipping_removed_from_noting_group[Item](
    items: Iterable[Item], *, group: RemovalNotingGroup
) -> Iterator[Item]:
    """Walk a snapshot of items, asking the engine's group about one only once something left.

    Yields:
        Each item of the snapshot not removed since the walk began.

    """
    snapshot = list(items)
    present_table = group.spritedict
    log = group.begin_walk()
    try:
        for item in snapshot:
            if log and item not in present_table and left_since_the_walk_began(log, item=item):
                continue
            yield item
    finally:
        group.end_walk(log)
