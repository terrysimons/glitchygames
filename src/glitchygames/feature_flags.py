"""Feature flags: which features a run wants and can have.

plans/2026-11-24-feature-flags-and-lucid-circuit-switch.md is the design, extended by
plans/2026-12-19-feature-flags.md (kinds and effects). Rules:

1. A flag is declared once, in ``FEATURE_FLAGS`` (``declare_flags`` refuses a wrong declaration
   as this module is imported). Each is an option of every game, ``--NAME`` / ``--no-NAME``,
   generated from its declaration (``add_flag_arguments``). Every declaration says:

   - its **kind**, how long it lives: ``release`` (a new path held back while it is finished:
     ``created`` and ``expires`` are required, and the suite fails once the UTC date is past
     ``expires``, tests/test_feature_flags.py) or ``kill-switch`` (a permanent switch to refuse
     a feature that reaches outside the run: no ``created``, no ``expires``);
   - its **effect**, what it changes: ``external`` (reaches outside the run, a process or the
     network; what it brings in enters through a recorded door), ``presentation`` (pixels and
     sound only, never a rect, a visibility, an id or a value the game reads) or ``gameplay``
     (what the game does: available everywhere, its parent gameplay too, and
     ``value_when_unrecorded`` required, the value a recording made before it replays with;
     no other effect has one);
   - ``removal``: what deleting it takes.

   A flag is only one of those two kinds: test harness settings, replay determinism, license
   rules, stored formats, player settings, tuning numbers, diagnostics and platform limits are
   not flags (section 3 of the 2026-12-19 plan says what each uses instead).
2. ``flag_state(name=...)`` answers for the current engine context, at each call: read it where
   it is used, never at import (tests/test_feature_flag_source_guard.py). A flag is off, with the
   reason, when it is unavailable here (whatever was asked), else when its parent is off
   (whatever was asked), else as its option was given, else as its default.
3. A flag says whether a feature is wanted and possible, no more. Whether a run may use it now
   stays the feature's own gate, one for all that uses it (Lucid Circuit's,
   ``ai_link.reason_lucid_circuit_is_off``: never in a replay, never with ``--headless``; font
   downloads', ``fonts.downloads.reason_font_downloads_are_off``, the same), asked
   at each use, as Bitmappy's AI asks it. It fails closed: with no engine to ask, or options that
   hold no answer for the flag, nothing is on. Where the AI service is installed is
   ``ai_link.create_link``'s to check.
4. A flag is local to the run: each engine keeps what its own command line asked
   (``take_flag_options``, before it reads a recording), and ``REPLAY_LOCAL_OPTIONS`` holds every
   flag's option, so a recording never sets one. A ``gameplay`` flag will be the exception,
   recorded and served back (Task 2 of the 2026-12-19 plan, not built yet: until it is,
   tests/test_feature_flags.py fails if ``FEATURE_FLAGS`` declares one).
5. What a context was asked is only what was typed: a flag left at its default was not asked.

   - **Before any engine is made in it**, and with options that do not hold the flag (an older
     caller's, a test's), nothing was asked: the declared default answers, still subject to rule
     2's availability and parent. The default is the decision for a run nobody said anything
     about, and rule 3 keeps it from acting by itself.
   - **Before its own engine**, a launcher and a game's ``args()`` run: they see the default, or
     what an earlier engine in the context was asked. Read a flag there and it is not this run's.
   - **After a run** it stays as that run asked, until the next engine made in the context
     replaces it. The engine stops being current before its scenes clean up, and a clean-up must
     not find a feature on that the player turned off.
   - **An engine that fails as it is made** never ran: what was asked before it is put back.
   - **An inner game** (glitchygames/inner_game.py) has a context of its own, and its engine reads
     its own command line, which holds the outer game's arguments, then its host's: so
     ``--no-lucid-circuit`` on the outer game reaches each inner one, and a host's own wins.
   - **A thread** sees the default context unless started with a copied one (rule 5 of
     glitchygames/engine_context.py).

Every ``flags=`` parameter is for tests of declarations there are none of yet: production code
never passes it.

A flag is read through ``flag_state`` with a declared name, and every declared flag is read
somewhere in the engine's or a member's source; none is read by the controls that must hold
(the doors, the recorder, the random streams, the clocks, the replay): both are checked by
tests/test_feature_flag_source_guard.py.

This module imports nothing of the engine but the context, so any module may import it.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Callable, Mapping, MutableMapping
from datetime import date
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self

from pydantic import BaseModel, ConfigDict, model_validator

from glitchygames import browser_platform
from glitchygames.engine_context import ContextSlot, current_context

if TYPE_CHECKING:
    from glitchygames.replay.tools.registry import ArgumentContainer

# None when the feature can be on here, else why it cannot
Availability = Callable[[], str | None]
FlagDeclarations = Mapping[str, 'FeatureFlag']

FEATURE_FLAG_GROUP_TITLE = 'Feature Flags'
KEBAB_CASE_NAME = re.compile(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*')
LUCID_CIRCUIT = 'lucid-circuit'
FONT_DOWNLOADS = 'font-downloads'
# argparse.BooleanOptionalAction's prefix: a flag named with it would be another flag's "off"
OFF_PREFIX = 'no-'
# Why a feature that never runs in a replay, or headless, is off there (one wording for every gate)
REPLAY_OFF_REASON = 'never used in a replay'
HEADLESS_OFF_REASON = 'never used with --headless'


class FlagKind(StrEnum):
    """How long a flag lives (rule 1)."""

    # A new path held back while it is finished: it expires
    RELEASE = 'release'
    # A permanent switch to refuse a feature that reaches outside the run
    KILL_SWITCH = 'kill-switch'


class FlagEffect(StrEnum):
    """What a flag changes, which decides how recordings and replays treat it (rule 1)."""

    # Reaches outside the run: a process, the network
    EXTERNAL = 'external'
    # Pixels and sound only
    PRESENTATION = 'presentation'
    # What the game does
    GAMEPLAY = 'gameplay'


class FeatureFlagDeclarationError(ValueError):
    """A flag's declaration is wrong (rule 1)."""


class UndeclaredFeatureFlagError(LookupError):
    """A flag nobody declared was asked for."""


class FlagOptionError(TypeError):
    """A run's options hold an answer for a flag that is not True, False or None."""


def available_everywhere() -> str | None:
    """Say that a feature can be on wherever the engine runs.

    Returns:
        None.

    """
    return None


class FeatureFlag(BaseModel):
    """One flag's declaration (read-only).

    Attributes:
        name: Unique, in kebab case: its option is ``--NAME`` / ``--no-NAME``.
        summary: The option's help text.
        default: Whether it is on when nothing is asked.
        parent: The flag that must be on for this one to be, or None.
        availability: Asked at each read: None, or the reason it cannot be on here.
        kind: How long it lives (rule 1).
        effect: What it changes (rule 1).
        removal: What deleting it takes.
        created: The day a release flag was declared; None for a kill switch.
        expires: The last day (a UTC date) a release flag may stay declared; None for a kill
            switch.
        value_when_unrecorded: A gameplay flag's value for a recording that holds none (made
            before the flag existed): the behavior before it. None for any other effect.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    name: str
    summary: str
    default: bool
    kind: FlagKind
    effect: FlagEffect
    removal: str
    parent: str | None = None
    availability: Availability = available_everywhere
    created: date | None = None
    expires: date | None = None
    value_when_unrecorded: bool | None = None


class FlagState(BaseModel):
    """Whether a flag is on (read-only).

    Attributes:
        on: True when the feature is wanted and possible.
        reason: Why it is off; None when it is on.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    on: bool
    reason: str | None = None

    @model_validator(mode='after')
    def check_the_reason_is_given_exactly_when_off(self: Self) -> Self:
        """Refuse a flag off without a reason, or on with one.

        Returns:
            The state.

        Raises:
            ValueError: If it is either.

        """
        if self.on and self.reason is not None:
            message = f'a flag that is on has no reason to be off ({self.reason!r})'
            raise ValueError(message)
        if not self.on and not self.reason:
            message = 'a flag that is off needs the reason'
            raise ValueError(message)
        return self


def declare_flags(*declarations: FeatureFlag) -> dict[str, FeatureFlag]:
    """Check the declarations together, and return them by name.

    Args:
        declarations: The flags.

    Returns:
        The flags by name, in the order given.

    Raises:
        FeatureFlagDeclarationError: If a name is not kebab case, starts with ``no-`` or is
            declared twice, a parent is undeclared, a flag is its own ancestor, a summary or a
            removal is blank, a kind's dates are wrong (``_kind_refusal``), or a gameplay flag
            is wrong (``_gameplay_refusal``, ``_refuse_a_gameplay_flag_under_another_effect``).

    """
    flags: dict[str, FeatureFlag] = {}
    for flag in declarations:
        message = _declaration_refusal(flag=flag)
        if message is None and flag.name in flags:
            message = f'Feature flag {flag.name!r} is declared twice'
        if message is not None:
            raise FeatureFlagDeclarationError(message)
        flags[flag.name] = flag
    for flag in flags.values():
        _refuse_wrong_ancestors(flag=flag, flags=flags)
    for flag in flags.values():
        _refuse_a_gameplay_flag_under_another_effect(flag=flag, flags=flags)
    return flags


def _declaration_refusal(*, flag: FeatureFlag) -> str | None:
    """Return what is wrong with one declaration by itself, or None.

    Returns:
        The message, or None.

    """
    if KEBAB_CASE_NAME.fullmatch(flag.name) is None:
        return f'Feature flag {flag.name!r} is not kebab case'
    if flag.name.startswith(OFF_PREFIX):
        return (
            f'Feature flag {flag.name!r} starts with {OFF_PREFIX}, as the option that turns a '
            'flag off does'
        )
    if not flag.summary.strip():
        return f"Feature flag {flag.name!r} has no summary for its option's help"
    if not flag.removal.strip():
        return f'Feature flag {flag.name!r} says nothing of what removing it takes'
    return _kind_refusal(flag=flag) or _gameplay_refusal(flag=flag)


def _kind_refusal(*, flag: FeatureFlag) -> str | None:
    """Return what is wrong with a flag's dates for its kind, or None.

    A release flag has both dates, and does not expire before it was made; a kill switch is
    permanent, so it has neither.

    Returns:
        The message, or None.

    """
    dates = {'created': flag.created, 'expires': flag.expires}
    if flag.kind is FlagKind.KILL_SWITCH:
        given = [field for field, day in dates.items() if day is not None]
        if given:
            return (
                f'Feature flag {flag.name!r} is a kill switch, which is permanent: it has no '
                f'{" or ".join(given)}'
            )
        return None
    missing = [field for field, day in dates.items() if day is None]
    if missing:
        return (
            f'Feature flag {flag.name!r} is a release flag without {" or ".join(missing)}: a '
            'release flag says when it was made and when it must be gone'
        )
    if flag.expires is not None and flag.created is not None and flag.expires < flag.created:
        return (
            f'Feature flag {flag.name!r} expires ({flag.expires}) before it was created '
            f'({flag.created})'
        )
    return None


def _gameplay_refusal(*, flag: FeatureFlag) -> str | None:
    """Return what is wrong with a flag's gameplay fields by itself, or None.

    Returns:
        The message, or None.

    """
    if flag.effect is not FlagEffect.GAMEPLAY:
        if flag.value_when_unrecorded is not None:
            return (
                f'Feature flag {flag.name!r} has a value_when_unrecorded, which only a gameplay '
                f'flag has: its effect is {flag.effect}'
            )
        return None
    if flag.value_when_unrecorded is None:
        return (
            f'Feature flag {flag.name!r} changes gameplay without a value_when_unrecorded: the '
            'value a recording made before it replays with'
        )
    if flag.availability is not available_everywhere:
        return (
            f'Feature flag {flag.name!r} changes gameplay, so it must be available everywhere: '
            'a gameplay value that depends on the machine replays differently elsewhere'
        )
    return None


def _refuse_a_gameplay_flag_under_another_effect(
    *, flag: FeatureFlag, flags: FlagDeclarations
) -> None:
    """Refuse a gameplay flag whose parent is not gameplay: it would follow a run-local value.

    Raises:
        FeatureFlagDeclarationError: If it is so.

    """
    if flag.effect is not FlagEffect.GAMEPLAY or flag.parent is None:
        return
    parent = flags[flag.parent]
    if parent.effect is not FlagEffect.GAMEPLAY:
        message = (
            f'Feature flag {flag.name!r} changes gameplay, but its parent {parent.name!r} is '
            f'{parent.effect}: its value would follow one local to the run'
        )
        raise FeatureFlagDeclarationError(message)


def _refuse_wrong_ancestors(*, flag: FeatureFlag, flags: FlagDeclarations) -> None:
    """Follow a flag's parents to the top.

    Raises:
        FeatureFlagDeclarationError: If one is undeclared, or is met twice.

    """
    lineage = [flag.name]
    # Bounded by the number of flags: whoever has that many ancestors has met one twice
    for _ in flags:
        descendant = flags[lineage[-1]]
        if descendant.parent is None:
            return
        if descendant.parent not in flags:
            message = (
                f'Feature flag {descendant.name!r} has an undeclared parent, {descendant.parent!r}'
            )
            raise FeatureFlagDeclarationError(message)
        lineage.append(descendant.parent)
    met_twice = lineage[-1]
    upward = lineage[-2::-1]
    cycle = [*reversed(upward[: upward.index(met_twice) + 1]), met_twice]
    message = f'Feature flag {met_twice!r} is its own parent: {" -> ".join(cycle)}'
    raise FeatureFlagDeclarationError(message)


def reason_a_replay_forbids(*, in_replay: bool) -> str | None:
    """Say why a feature that never runs in a replay is off, for the gates that share the rule.

    Args:
        in_replay: Whether the run is playing a recording.

    Returns:
        ``REPLAY_OFF_REASON`` in a replay, else None.

    """
    return REPLAY_OFF_REASON if in_replay else None


def reason_headless_forbids(*, options: Mapping[str, Any]) -> str | None:
    """Say why a feature that never runs with ``--headless`` is off, for the gates that share it.

    Args:
        options: The run's options.

    Returns:
        ``HEADLESS_OFF_REASON`` for a headless run, else None.

    """
    return HEADLESS_OFF_REASON if options.get('headless') else None


def lucid_circuit_availability() -> str | None:
    """Say whether Lucid Circuit can be on here: it runs in processes of its own.

    Returns:
        None, or that a browser page cannot start processes.

    """
    if browser_platform.in_browser():
        return 'unavailable in the browser, which cannot start processes'
    return None


# Every flag (rule 1): read-only
FEATURE_FLAGS: FlagDeclarations = MappingProxyType(
    declare_flags(
        FeatureFlag(
            name=LUCID_CIRCUIT,
            summary=(
                'Lucid Circuit, the local AI: it needs the AI service installed, and is never '
                'used with --headless or in a replay'
            ),
            default=True,
            availability=lucid_circuit_availability,
            kind=FlagKind.KILL_SWITCH,
            effect=FlagEffect.EXTERNAL,
            removal=(
                'Delete this declaration and its reads (ai_link.reason_lucid_circuit_is_off, '
                "Bitmappy's AI manager through it); keep lucid_circuit in REPLAY_LOCAL_OPTIONS, "
                'as the removed ai switch is kept, so recordings that hold it still replay'
            ),
        ),
        FeatureFlag(
            name=FONT_DOWNLOADS,
            summary=(
                'Downloading fonts a game needs that are not cached yet: never used with '
                '--headless or in a replay, and GLITCHYGAMES_FONT_DOWNLOADS=never forbids it'
            ),
            # Available everywhere: the browser downloads its fonts too (decision 11 of
            # plans/2026-12-06-font-library-3-fetcher-and-cache-tools.md, Task 17), through the
            # page's fetch and after its player says yes (fonts/loader.py)
            default=True,
            kind=FlagKind.KILL_SWITCH,
            effect=FlagEffect.EXTERNAL,
            removal=(
                'Delete this declaration and its read (fonts.downloads.'
                'reason_font_downloads_are_off); keep font_downloads in REPLAY_LOCAL_OPTIONS, so '
                'recordings that hold it still replay'
            ),
        ),
    )
)


class FlagOptions:
    """What a context's latest engine was asked (rule 5), by option name.

    A plain class, not a frozen model: it is changed in place.

    Attributes:
        asked: The options typed; empty before any engine. Replaced, never changed in place.

    """

    def __init__(self: Self) -> None:
        """Start with nothing asked."""
        self.asked: Mapping[str, bool] = {}


FLAG_OPTIONS_SLOT: ContextSlot[FlagOptions] = ContextSlot(
    name='glitchygames.feature_flags.options', factory=FlagOptions
)


def option_name(*, flag_name: str) -> str:
    """Return the name a flag's option has in a run's options (``lucid_circuit``).

    Args:
        flag_name: The flag's name.

    Returns:
        The option's name: argparse's, from ``--NAME``.

    """
    return flag_name.replace('-', '_')


def add_flag_arguments(
    *, parser: ArgumentContainer, flags: FlagDeclarations = FEATURE_FLAGS
) -> None:
    """Add ``--NAME`` / ``--no-NAME`` for every flag.

    Args:
        parser: The parser or group to add them to.
        flags: The declared flags.

    """
    for flag in flags.values():
        notes = f'default: {"on" if flag.default else "off"}'
        if flag.parent is not None:
            notes = f'{notes}; off with --{OFF_PREFIX}{flag.parent}'
        parser.add_argument(
            f'--{flag.name}',
            # argparse formats help with %
            help=f'{flag.summary} ({notes})'.replace('%', '%%'),
            action=argparse.BooleanOptionalAction,
            # None: not typed. take_flag_options notes that, then puts the flag's default here
            default=None,
        )


def take_flag_options(
    *, options: MutableMapping[str, Any], flags: FlagDeclarations = FEATURE_FLAGS
) -> None:
    """Make these options the current context's answer to what was asked (rule 5).

    Called by each engine as it is made, with its own command line. They replace an earlier
    engine's whole: a flag they do not hold, or hold as None (not typed), was not asked. Each
    they hold as None then becomes its default, so a run logs and records a plain true or false;
    one they do not hold stays missing (rule 3 fails closed on it).

    Args:
        options: The run's options, changed in place.
        flags: The declared flags.

    Raises:
        FlagOptionError: If an answer is neither a bool nor None; nothing is then changed.

    """
    for flag in flags.values():
        answer = options.get(option_name(flag_name=flag.name))
        if answer is not None and not isinstance(answer, bool):
            message = f'--{flag.name}: expected True, False or None, not {answer!r}'
            raise FlagOptionError(message)
    asked: dict[str, bool] = {}
    for flag in flags.values():
        name = option_name(flag_name=flag.name)
        if name not in options:
            continue
        if options[name] is None:
            options[name] = flag.default
        else:
            asked[name] = options[name]
    current_context().value(slot=FLAG_OPTIONS_SLOT).asked = asked


def flag_state(*, name: str, flags: FlagDeclarations = FEATURE_FLAGS) -> FlagState:
    """Return whether a flag is on in the current engine context (rule 2).

    Args:
        name: The flag's name (``'lucid-circuit'``).
        flags: The declared flags.

    Returns:
        The state, with the reason when it is off.

    Raises:
        UndeclaredFeatureFlagError: If no flag has this name.

    """
    if name not in flags:
        message = f'No feature flag named {name!r} is declared'
        raise UndeclaredFeatureFlagError(message)
    flag = flags[name]
    unavailable = flag.availability()
    if unavailable is not None:
        return FlagState(on=False, reason=unavailable)
    if flag.parent is not None:
        parent_state = flag_state(name=flag.parent, flags=flags)
        if not parent_state.on:
            return FlagState(on=False, reason=f'{flag.parent} is off: {parent_state.reason}')
    asked = current_context().value(slot=FLAG_OPTIONS_SLOT).asked
    typed = asked.get(option_name(flag_name=name))
    if typed is True or (typed is None and flag.default):
        return FlagState(on=True)
    if typed is not None:
        return FlagState(on=False, reason=f'turned off by --{OFF_PREFIX}{name}')
    return FlagState(on=False, reason=f'off by default; --{name} turns it on')


def flag_state_lines(*, flags: FlagDeclarations = FEATURE_FLAGS) -> list[str]:
    """Return each flag's state in the current context, for the log of a run's start.

    Args:
        flags: The declared flags.

    Returns:
        ``NAME (KIND, EFFECT) = on`` or ``NAME (KIND, EFFECT) = off: REASON``, sorted by name.

    """
    lines: list[str] = []
    for name in sorted(flags):
        flag = flags[name]
        state = flag_state(name=name, flags=flags)
        lines.append(
            f'{name} ({flag.kind}, {flag.effect}) = {"on" if state.on else f"off: {state.reason}"}'
        )
    return lines
