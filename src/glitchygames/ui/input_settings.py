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
releases. Modeled on ``EventTypeBlock`` in glitchygames/replay/input_blocking.py.

Text input: pygame 2.5.8 has no getter and pygame-ce exposes no ``SDL_IsTextInputActive``, so the
state is tracked here: every start or stop goes through ``set_text_input``, and the state is the
last one made (off at the start: the engine never turns it on by itself). A game that calls
``pygame.key.start_text_input`` itself is invisible to this tracking: it calls ``set_text_input``
instead. Key repeat is read from SDL (``pygame.key.get_repeat()``).

An inner context (an Arcade tile: glitchygames/render_target.py) neither reads SDL's keyboard nor
owns its settings, which belong to the outer game: every call here does nothing there, as
``set_event_types_allowed`` does for SDL's blocked event types.
"""

from __future__ import annotations

import dataclasses
import weakref

import pygame

from glitchygames.engine_context import ContextSlot, current_context
from glitchygames.render_target import is_inner_context

# SDL's start: key repeat off
KEY_REPEAT_OFF = (0, 0)


@dataclasses.dataclass
class InputSettingsLedger:
    """What the game had when the first widget took the focus, and who holds the focus.

    Attributes:
        text_input_is_on: Whether text input is on, as the last ``set_text_input`` left it.
        holders: Each widget holding the focus, by ``id()``, as a weak reference: a widget
            collected while holding it (a test or scene that dropped it) is dropped from here.
        game_key_repeat: The game's key repeat when the first holder gained; None with no holder.
        game_text_input_is_on: The game's text input then.

    """

    text_input_is_on: bool = False
    holders: dict[int, weakref.ref[object]] = dataclasses.field(default_factory=dict)
    game_key_repeat: tuple[int, int] | None = None
    game_text_input_is_on: bool = False


# Each engine context's ledger (glitchygames.engine_context): SDL's settings belong to the
# context that owns the window, as an inner context does nothing here
INPUT_SETTINGS_SLOT: ContextSlot[InputSettingsLedger] = ContextSlot(
    name='glitchygames.ui.input_settings.ledger', factory=InputSettingsLedger
)


def _drop_collected_holders(*, ledger: InputSettingsLedger) -> None:
    """Forget holders that were collected, and give the game its settings back if none is left.

    A widget collected while it held the focus never released it: its settings would be taken
    for the game's by the next widget to gain the focus.

    Args:
        ledger: The ledger.

    """
    for holder_id in [key for key, ref in ledger.holders.items() if ref() is None]:
        del ledger.holders[holder_id]
    if not ledger.holders:
        _give_the_game_its_settings_back(ledger=ledger)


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
        set_text_input(active=ledger.game_text_input_is_on)
    ledger.game_key_repeat = None


def text_input_is_on() -> bool:
    """Tell whether text input is on, as ``set_text_input`` last left it.

    Returns:
        True when it is on.

    """
    return current_context().value(slot=INPUT_SETTINGS_SLOT).text_input_is_on


def set_text_input(*, active: bool) -> None:
    """Turn SDL's text input on or off, and remember which (nothing in an inner context).

    Args:
        active: True to start text input, False to stop it.

    """
    if is_inner_context():
        return
    if active:
        pygame.key.start_text_input()
    else:
        pygame.key.stop_text_input()
    current_context().value(slot=INPUT_SETTINGS_SLOT).text_input_is_on = active


def set_key_repeat(*, delay: int, interval: int | None = None) -> None:
    """Set SDL's key repeat (nothing in an inner context).

    Args:
        delay: Milliseconds before a held key repeats; 0 turns repeat off.
        interval: Milliseconds between repeats; the delay when None.

    """
    if is_inner_context():
        return
    pygame.key.set_repeat(delay, delay if interval is None else interval)


def gain_input_focus(
    *, holder: object, delay: int, interval: int | None = None, text_input: bool | None = None
) -> None:
    """Take the focus: record the game's settings if no one holds it, then apply the widget's.

    Args:
        holder: The widget (any object; held by identity until it releases).
        delay: The widget's key repeat delay in milliseconds.
        interval: Its key repeat interval; the delay when None.
        text_input: True or False to start or stop text input for the widget; None leaves it.

    """
    if is_inner_context():
        return
    ledger = current_context().value(slot=INPUT_SETTINGS_SLOT)
    _drop_collected_holders(ledger=ledger)
    if not ledger.holders:
        ledger.game_key_repeat = pygame.key.get_repeat()
        ledger.game_text_input_is_on = ledger.text_input_is_on
    ledger.holders[id(holder)] = weakref.ref(holder)
    set_key_repeat(delay=delay, interval=interval)
    if text_input is not None:
        set_text_input(active=text_input)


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


def holds_input_focus(*, holder: object) -> bool:
    """Tell whether a widget holds the focus (as ``gain_input_focus`` left it).

    Args:
        holder: The widget.

    Returns:
        True between its gain and its release.

    """
    holders = current_context().value(slot=INPUT_SETTINGS_SLOT).holders
    return id(holder) in holders and holders[id(holder)]() is holder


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
