"""SDL's key repeat and text input while a widget has the focus: what it changes it puts back.

Both are one setting per process, and a game may set its own (``set_key_repeat``,
``set_text_input``). A widget that takes the focus (a text box, an input box) needs its own while
it has it, and on losing it the game must have exactly what it had before: key repeat and text
input as the game left them, not SDL's start and not the widget's
(bugs/2026-12-13-input-box-leaves-key-repeat-on.md). The rule for every widget:

    A widget restores what it changes.

A widget calls ``gain_input_focus(holder=self, ...)`` when it takes the focus and
``release_input_focus(holder=self)`` when it loses it, on every path that loses it (a click
outside, Escape, a submit, ``deactivate()``, and a scene's cleanup when it hands back). Losing the
focus without having it changes nothing; gaining it twice records once. Several widgets may hold
the focus at once (a click that moves it from one box to another reaches the two in either
order): the game's settings are recorded when the first gains and restored when the last
releases, and while some still hold it SDL has the settings of the one that gained last (what is
left after the others release). A game that sets its own through ``set_key_repeat`` or
``set_text_input`` while a widget holds the focus changes what is restored, not what the widget
has. Modeled on ``EventTypeBlock`` in glitchygames/replay/input_blocking.py.

Text input starts ON in SDL2 (measured on pygame-ce 2.5.8 with SDL 2.32.10, on the dummy and the
cocoa drivers: ``SDL_IsTextInputActive`` is 1 after ``set_mode``). pygame-ce 2.5.8 has no getter,
so the state is tracked here: the engine calls ``set_text_input(active=True)`` when it sets up the
display (SDL's own start, so the tracking is true by construction), and every start or stop goes
through ``set_text_input``. A game that calls ``pygame.key.start_text_input`` itself is invisible
to this tracking: it calls ``set_text_input`` instead (tests/test_key_repeat_source_guard.py fails
a direct call in ``src/``). Key repeat is read from SDL (``pygame.key.get_repeat()``).

A widget collected while it holds the focus never released it: the game gets its settings back at
the next call here, not at once (a ``weakref.finalize`` would call pygame from the garbage
collector, in any context, which is worse).

An inner context (an Arcade tile: glitchygames/render_target.py) neither reads SDL's keyboard nor
owns its settings, which belong to the outer game: every call here does nothing there, as
``set_event_types_allowed`` does for SDL's blocked event types.
"""

from __future__ import annotations

import dataclasses
import weakref

import pygame

from glitchygames.engine_context import (
    ContextSlot,
    SlotRestore,
    capture_dict_items,
    current_context,
)
from glitchygames.render_target import is_inner_context


@dataclasses.dataclass
class FocusHolder:
    """A widget holding the focus, and the settings it asked for.

    Attributes:
        reference: A weak reference to the widget.
        delay: Its key repeat delay in milliseconds.
        interval: Its key repeat interval in milliseconds.
        text_input: True or False for the text input it needs; None leaves the game's.
        number: Which hold of the focus this is, counted from 1; gaining again without a release
            in between keeps it.

    """

    reference: weakref.ref[object]
    delay: int
    interval: int
    text_input: bool | None
    number: int


@dataclasses.dataclass
class InputSettingsLedger:
    """What the game had when the first widget took the focus, and who holds the focus.

    Attributes:
        text_input_is_on: Whether SDL's text input is on, as the last start or stop left it. On
            at the start: SDL2 starts it, and the engine records it as it sets up the display.
        holders: Each widget holding the focus by ``id()``, the one that gained last at the end.
        game_key_repeat: The game's key repeat when the first holder gained; None with no holder.
        game_text_input_is_on: The game's text input then.
        holds_begun: How many times a widget without the focus has gained it.

    """

    text_input_is_on: bool = True
    holders: dict[int, FocusHolder] = dataclasses.field(default_factory=dict)
    game_key_repeat: tuple[int, int] | None = None
    game_text_input_is_on: bool = True
    holds_begun: int = 0


def _capture_input_settings(ledger: InputSettingsLedger) -> SlotRestore:
    """Capture the context's ledger of SDL's input settings.

    Rule 7 of glitchygames/engine_context.py.

    Args:
        ledger: The context's ledger.

    Returns:
        Puts it back in place.

    """
    text_input_is_on = ledger.text_input_is_on
    game_key_repeat = ledger.game_key_repeat
    game_text_input_is_on = ledger.game_text_input_is_on
    holds_begun = ledger.holds_begun
    restore_holders = capture_dict_items(ledger.holders)

    def restore() -> None:
        ledger.text_input_is_on = text_input_is_on
        ledger.game_key_repeat = game_key_repeat
        ledger.game_text_input_is_on = game_text_input_is_on
        ledger.holds_begun = holds_begun
        restore_holders()

    return restore


# Each engine context's ledger (glitchygames.engine_context): SDL's settings belong to the
# context that owns the window, as an inner context does nothing here
INPUT_SETTINGS_SLOT: ContextSlot[InputSettingsLedger] = ContextSlot(
    name='glitchygames.ui.input_settings.ledger',
    factory=InputSettingsLedger,
    capture=_capture_input_settings,
)


def _apply_text_input(*, ledger: InputSettingsLedger, active: bool) -> None:
    """Start or stop SDL's text input and record which.

    Args:
        ledger: The ledger.
        active: True to start, False to stop.

    """
    if active:
        pygame.key.start_text_input()
    else:
        pygame.key.stop_text_input()
    ledger.text_input_is_on = active


def _apply_holder(*, ledger: InputSettingsLedger, holder: FocusHolder) -> None:
    """Give SDL the settings a holder asked for (the game's text input if it asked for none).

    Args:
        ledger: The ledger.
        holder: The widget whose settings SDL takes.

    """
    pygame.key.set_repeat(holder.delay, holder.interval)
    wanted = ledger.game_text_input_is_on if holder.text_input is None else holder.text_input
    if wanted != ledger.text_input_is_on:
        _apply_text_input(ledger=ledger, active=wanted)


def _give_the_game_its_settings_back(*, ledger: InputSettingsLedger) -> None:
    """Restore what was recorded when the first holder gained (nothing recorded: nothing).

    Args:
        ledger: The ledger.

    """
    game_key_repeat = ledger.game_key_repeat
    if game_key_repeat is None:
        return
    pygame.key.set_repeat(*game_key_repeat)
    if ledger.text_input_is_on != ledger.game_text_input_is_on:
        _apply_text_input(ledger=ledger, active=ledger.game_text_input_is_on)
    ledger.game_key_repeat = None


def _settle(*, ledger: InputSettingsLedger) -> None:
    """After holders left: the game's settings if none holds the focus, else the last one's.

    Args:
        ledger: The ledger.

    """
    if ledger.holders:
        _apply_holder(ledger=ledger, holder=next(reversed(ledger.holders.values())))
    else:
        _give_the_game_its_settings_back(ledger=ledger)


def _drop_collected_holders(*, ledger: InputSettingsLedger) -> None:
    """Forget holders that were collected, and settle if any were.

    A widget collected while it held the focus never released it: its settings would be taken
    for the game's by the next widget to gain the focus.

    Args:
        ledger: The ledger.

    """
    collected = [key for key, holder in ledger.holders.items() if holder.reference() is None]
    for holder_id in collected:
        del ledger.holders[holder_id]
    if collected:
        _settle(ledger=ledger)


def text_input_is_on() -> bool:
    """Tell whether SDL's text input is on, as the last start or stop left it.

    Returns:
        True when it is on (the start state).

    """
    return current_context().value(slot=INPUT_SETTINGS_SLOT).text_input_is_on


def set_text_input(*, active: bool) -> None:
    """Turn SDL's text input on or off for the game (nothing in an inner context).

    While a widget holds the focus this changes what the game gets back, not what SDL has.

    Args:
        active: True to start text input, False to stop it.

    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    _drop_collected_holders(ledger=ledger)
    if ledger.holders:
        ledger.game_text_input_is_on = active
        return
    _apply_text_input(ledger=ledger, active=active)


def set_key_repeat(*, delay: int, interval: int | None = None) -> None:
    """Set SDL's key repeat for the game (nothing in an inner context).

    While a widget holds the focus this changes what the game gets back, not what SDL has.

    Args:
        delay: Milliseconds before a held key repeats; 0 turns repeat off.
        interval: Milliseconds between repeats; the delay when None.

    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    _drop_collected_holders(ledger=ledger)
    settings = (delay, delay if interval is None else interval)
    if ledger.holders:
        ledger.game_key_repeat = settings
        return
    pygame.key.set_repeat(*settings)


def gain_input_focus(
    *, holder: object, delay: int, interval: int | None = None, text_input: bool | None = None
) -> None:
    """Take the focus: record the game's settings if no one holds it, then apply the widget's.

    Args:
        holder: The widget (weak-referenceable; held by identity until it releases).
        delay: The widget's key repeat delay in milliseconds.
        interval: Its key repeat interval; the delay when None.
        text_input: True or False to start or stop text input for the widget; None leaves the
            game's.

    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    _drop_collected_holders(ledger=ledger)
    if not ledger.holders:
        ledger.game_key_repeat = pygame.key.get_repeat()
        ledger.game_text_input_is_on = ledger.text_input_is_on
    # Last in the order: its settings are what SDL has now, and what is left if others release
    earlier = ledger.holders.pop(id(holder), None)
    if earlier is None:
        ledger.holds_begun += 1
    entry = FocusHolder(
        reference=weakref.ref(holder),
        delay=delay,
        interval=delay if interval is None else interval,
        text_input=text_input,
        number=ledger.holds_begun if earlier is None else earlier.number,
    )
    ledger.holders[id(holder)] = entry
    _apply_holder(ledger=ledger, holder=entry)


def release_input_focus(*, holder: object) -> None:
    """Lose the focus: the last holder to release gives the game its settings back.

    A widget that does not hold the focus changes nothing.

    Args:
        holder: The widget that gained it.

    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    if id(holder) not in ledger.holders:
        return
    del ledger.holders[id(holder)]
    _drop_collected_holders(ledger=ledger)
    _settle(ledger=ledger)


def holds_input_focus(*, holder: object) -> bool:
    """Tell whether a widget holds the focus (as ``gain_input_focus`` left it).

    Args:
        holder: The widget.

    Returns:
        True between its gain and its release.

    """
    holders = current_context().value(slot=INPUT_SETTINGS_SLOT).holders
    return id(holder) in holders and holders[id(holder)].reference() is holder


def input_focus_holds_begun() -> int:
    """Count how many times a widget without the focus has gained it.

    The scene manager notes it as a scene's cleanup ends, so that a widget's hold can be told to
    have begun before or after (``input_focus_taken_since``).

    Returns:
        The count so far.

    """
    return current_context().value(slot=INPUT_SETTINGS_SLOT).holds_begun


def input_focus_taken_since(*, holder: object, holds_begun: int) -> bool:
    """Tell whether a widget's hold of the focus began after a count was taken.

    Args:
        holder: The widget.
        holds_begun: What ``input_focus_holds_begun`` returned then.

    Returns:
        True when it holds the focus and took it since; False for one that held it all along.

    """
    entry = current_context().value(slot=INPUT_SETTINGS_SLOT).holders.get(id(holder))
    return entry is not None and entry.reference() is holder and entry.number > holds_begun


def held_input_focus_widgets() -> list[object]:
    """Return the widgets holding the focus, the one that gained last at the end.

    Returns:
        One entry per live holder.

    """
    holders = current_context().value(slot=INPUT_SETTINGS_SLOT).holders.values()
    return [widget for holder in holders if (widget := holder.reference()) is not None]


def held_input_focus_names() -> list[str]:
    """Name the widgets holding the focus, by type and ``name`` attribute (for a failure message).

    Returns:
        One entry per live holder, such as ``MultiLineTextBox 'test_textbox'``.

    """
    return [input_focus_name(widget=widget) for widget in held_input_focus_widgets()]


def input_focus_name(*, widget: object) -> str:
    """Name a widget by its type and ``name`` attribute (for a failure message).

    Args:
        widget: The widget.

    Returns:
        Such as ``MultiLineTextBox 'test_textbox'``.

    """
    return f'{type(widget).__name__} {getattr(widget, "name", "")!r}'


def release_every_input_focus() -> None:
    """Give the game its settings back, whoever still holds the focus (an end of run, a test).

    For a scene that ends without handing back (a run that stops, a test that leaves a box
    focused): a widget that loses the focus on its way out calls ``release_input_focus`` instead.
    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    ledger.holders.clear()
    _give_the_game_its_settings_back(ledger=ledger)
