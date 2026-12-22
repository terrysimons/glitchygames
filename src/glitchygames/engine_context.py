"""The engine context: the state one running game owns, so several can run in one process.

plans/2026-10-25-engine-context.md is the design (the audit of every piece of process-wide
state, the shared resources, the sub-plans). Rules:

1. Per-context state is declared where it is used, as a ``ContextSlot`` (a unique dotted name,
   a factory and a capture: rule 7), once, at module level::

       ENGINE_RANDOM_STATE_SLOT = ContextSlot(
           name='glitchygames.randomness.streams',
           factory=EngineRandomState,
           capture=capture_engine_random_state,
       )

   A second slot of the same name is refused (``DuplicateContextSlotError``).
2. Code reads a slot when it needs it, ``current_context().value(slot=...)``, never as its
   module is imported (at module level, in a class body or in a default argument): a value read
   then would be the default context's for every context. tests/test_engine_context.py scans
   the engine and every workspace member for such reads, but only literal ones: a call of
   ``current_context()`` or ``.value(slot=...)`` itself, not a module-level call of a helper
   that reads a slot, nor a reader under another name (BUGS.md #228 item 1).
3. A context makes each slot's value with the slot's factory the first time it is read there,
   so a new context starts as a fresh process would. ``reset_value`` makes a fresh one.
4. ``current_context()`` is the context switched to last in this thread or asyncio task, else
   the default context. Ordinary games and every test run in the default context and never
   switch.
5. ``with context.active():`` makes the context current and puts back the one that was current
   when the block began, when it ends normally or by an exception (which propagates). Switches
   nest. The current context is a ``contextvars.ContextVar``: an asyncio task made inside a
   switch keeps that context (asyncio copies the context into a task as it makes it), and a
   switch held across an ``await`` is never seen by another task. A ``threading.Thread`` sees
   the context current where it is started only when started with
   ``context=contextvars.copy_context()`` (or on an interpreter whose
   ``sys.flags.thread_inherit_context`` is set); otherwise it sees the default context.
6. A context owns only what its slots hold. Objects are not bound to a context (a stream, a set
   of doors, a scene keeps its own state wherever it is used); only the module-level lookups
   follow the current context. The display, the mixer, SDL's event queue and the joystick
   subsystem are one per process, arbitrated by the master plan's later sub-plans, never
   switched.
7. Every slot declares how its value is captured and put back: ``capture(value)`` reads the
   value's state now and returns the function that puts that state back in place, into the same
   object, so code holding the object keeps it. ``capture_slots()`` captures every slot the
   context holds (which object each holds, and each object's state); ``restore_slots`` puts it
   all back: a slot the context held gets its object again, then that object's state, and a
   slot it did not hold yet is emptied again (its factory makes a fresh value on the next
   read). Every restore runs even when one raises (``run_each_in_turn``): the last error
   propagates, each earlier one its ``__context__``. A failed engine build uses this to leave
   the context as it found it (``GameEngine.__init__``, glitchygames/engine/game_engine.py). A
   capture names its value's fields: no reflection and no deep copy. A value nothing changes in
   place after it is made declares ``capture_nothing_in_place``; plain containers declare
   ``capture_dict_items``, ``capture_list_items`` or ``capture_set_items`` (their items, not the
   items' own state).
   tests/engine/test_failed_engine_build.py proves every slot a context holds is put back after
   a build that fails at several points.

This module is a leaf: it imports only the standard library, so any module may import it.
"""

from __future__ import annotations

import contextlib
import contextvars
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self, cast, override

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

# Puts a captured value's state back in place (rule 7): what a slot's capture returns
type SlotRestore = Callable[[], None]

# The name of the context every game runs in unless it switches (rule 4)
DEFAULT_CONTEXT_NAME = 'default'


class DuplicateContextSlotError(ValueError):
    """A ContextSlot was declared with the name of a slot declared before (rule 1)."""


# Every slot declared so far, by name: written once per slot, as its module is imported
_DECLARED_SLOTS: dict[str, ContextSlot[Any]] = {}


class ContextSlot[T]:
    """One piece of per-context state: its name and the factory a context makes it with.

    Compared by identity (it is a dictionary key in every context), never by name.
    """

    __slots__ = ('capture', 'factory', 'name')

    def __init__(
        self: Self, *, name: str, factory: Callable[[], T], capture: Callable[[T], SlotRestore]
    ) -> None:
        """Declare the slot (rule 1).

        Args:
            name: Unique: the declaring module's dotted name and what it holds
                (``'glitchygames.randomness.streams'``).
            factory: Makes the slot's value for a context, the first time it is read there.
            capture: Reads a value's state and returns the function that puts it back in place
                (rule 7).

        Raises:
            DuplicateContextSlotError: If a slot of this name was declared before.

        """
        if name in _DECLARED_SLOTS:
            message = f'A context slot named {name!r} is already declared'
            raise DuplicateContextSlotError(message)
        self.name = name
        self.factory = factory
        self.capture = capture
        _DECLARED_SLOTS[name] = self

    @override
    def __repr__(self: Self) -> str:
        """Return ``ContextSlot(name='...')``.

        Returns:
            The repr.

        """
        return f'ContextSlot(name={self.name!r})'


class EngineContext:
    """The state one running game owns: a value for each slot, made on first read (rule 3)."""

    def __init__(self: Self, *, name: str) -> None:
        """Make a context holding no values yet.

        Args:
            name: What logs and failures call it (``'default'``, ``'demo player 3'``).

        """
        self.name = name
        self._values: dict[ContextSlot[Any], object] = {}

    @override
    def __repr__(self: Self) -> str:
        """Return ``EngineContext(name='...')``.

        Returns:
            The repr.

        """
        return f'EngineContext(name={self.name!r})'

    def value[T](self: Self, *, slot: ContextSlot[T]) -> T:
        """Return this context's value of ``slot``, made by the slot's factory on first read.

        Args:
            slot: The slot.

        Returns:
            The value: the same object on every read until ``reset_value``.

        """
        values = self._values
        if slot in values:
            return cast('T', values[slot])
        made_value = slot.factory()
        values[slot] = made_value
        return made_value

    def reset_value[T](self: Self, *, slot: ContextSlot[T]) -> T:
        """Replace this context's value of ``slot`` with a fresh one from the factory.

        Args:
            slot: The slot.

        Returns:
            The fresh value.

        """
        made_value = slot.factory()
        self._values[slot] = made_value
        return made_value

    def capture_slots(self: Self) -> CapturedSlots:
        """Capture every slot this context holds: which object, and its state (rule 7).

        Returns:
            The capture, for ``restore_slots``.

        """
        return CapturedSlots(
            context=self,
            held={slot: (value, slot.capture(value)) for slot, value in self._values.items()},
        )

    def restore_slots(self: Self, *, captured: CapturedSlots) -> None:
        """Put back what ``capture_slots`` captured (rule 7).

        A slot held then holds the same object again, in the state captured; a slot first read
        since is emptied, so its factory makes a fresh value on the next read. Every slot is put
        back even if a restore raises: each slot gets its object first, then every restore runs,
        in the order captured, whatever an earlier one raised. The last error propagates with
        each earlier one chained as its ``__context__`` (and, on a failed build, the build's own
        error at the chain's start), so none is lost.

        Args:
            captured: What this context's ``capture_slots`` returned.

        Raises:
            ValueError: If ``captured`` is another context's.

        """
        if captured.context is not self:
            message = (
                f'{self!r} cannot restore slots captured in {captured.context!r}: a capture '
                'belongs to its own context'
            )
            raise ValueError(message)
        held = captured.held
        values = self._values
        for slot in [slot for slot in values if slot not in held]:
            del values[slot]
        values.update((slot, value) for slot, (value, _restore) in held.items())
        run_each_in_turn(calls=[restore for _value, restore in held.values()])

    @contextlib.contextmanager
    def active(self: Self) -> Generator[Self]:
        """Make this the current context until the block ends (rule 5).

        Yields:
            This context.

        """
        token = _CURRENT_CONTEXT.set(self)
        try:
            yield self
        finally:
            _CURRENT_CONTEXT.reset(token)


class CapturedSlots:
    """What ``EngineContext.capture_slots`` captured: each held slot's object and its restore.

    A plain read-only class, not a pydantic model: this module imports only the standard library
    (it is a leaf).
    """

    __slots__ = ('_context', '_held')

    def __init__(
        self: Self,
        *,
        context: EngineContext,
        held: dict[ContextSlot[Any], tuple[object, SlotRestore]],
    ) -> None:
        """Keep the capture.

        Args:
            context: The context captured.
            held: Each slot the context held, with its object and the function putting back
                the object's captured state.

        """
        self._context = context
        self._held = held

    @property
    def context(self: Self) -> EngineContext:
        """The context captured."""
        return self._context

    @property
    def held(self: Self) -> Mapping[ContextSlot[Any], tuple[object, SlotRestore]]:
        """Each slot the context held, with its object and its restore."""
        return MappingProxyType(self._held)


def _restore_nothing() -> None:
    """Put back nothing: the value's state is never changed in place (rule 7)."""


def run_each_in_turn(*, calls: Sequence[Callable[[], None]]) -> None:
    """Run each call in turn; one that raises never keeps the rest from running.

    Each later call runs in a ``finally``, so an error it raises carries the earlier one as its
    ``__context__``: the last error propagates, every one reachable from it. ``restore_slots``
    runs its restores this way; the engine its closes of an earlier run's resources.

    Args:
        calls: The calls, in order.

    """
    if not calls:
        return
    try:
        calls[0]()
    finally:
        run_each_in_turn(calls=calls[1:])


def capture_nothing_in_place(_value: object) -> SlotRestore:
    """Capture a value nothing changes in place after it is made (rule 7).

    Its slot may be given another value (``reset_value``), which ``restore_slots`` undoes; the
    value itself is never changed.

    Args:
        _value: The value.

    Returns:
        A restore that does nothing.

    """
    return _restore_nothing


def capture_dict_items[K, V](value: dict[K, V]) -> SlotRestore:
    """Capture a dict's items (rule 7): the same keys and values, not the values' own state.

    Args:
        value: The dict.

    Returns:
        Puts the items back into the same dict.

    """
    items = dict(value)

    def restore() -> None:
        value.clear()
        value.update(items)

    return restore


def capture_list_items[V](value: list[V]) -> SlotRestore:
    """Capture a list's items (rule 7): the same items in order, not their own state.

    Args:
        value: The list.

    Returns:
        Puts the items back into the same list.

    """
    items = list(value)

    def restore() -> None:
        value[:] = items

    return restore


def capture_set_items[V](value: set[V]) -> SlotRestore:
    """Capture a set's items (rule 7).

    Args:
        value: The set.

    Returns:
        Puts the items back into the same set.

    """
    items = set(value)

    def restore() -> None:
        value.clear()
        value.update(items)

    return restore


# The context switched to last in this thread or asyncio task; None means the default (rule 4)
_CURRENT_CONTEXT: contextvars.ContextVar[EngineContext | None] = contextvars.ContextVar(
    'glitchygames_engine_context', default=None
)

_DEFAULT_CONTEXT = EngineContext(name=DEFAULT_CONTEXT_NAME)


def current_context() -> EngineContext:
    """Return the context switched to last in this thread or task, else the default one.

    Returns:
        The current context.

    """
    switched_to = _CURRENT_CONTEXT.get()
    return _DEFAULT_CONTEXT if switched_to is None else switched_to


def default_context() -> EngineContext:
    """Return the default context (every game's, unless it switches).

    Returns:
        The default context.

    """
    return _DEFAULT_CONTEXT


def declared_context_slots() -> tuple[ContextSlot[Any], ...]:
    """Return every slot declared so far, in the order declared.

    Returns:
        The slots.

    """
    return tuple(_DECLARED_SLOTS.values())
