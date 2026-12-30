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
   it is used, never at import (tests/test_feature_flag_source_guard.py). The answer is shaped
   as OpenFeature's evaluation details (decision 1 of the 2026-12-19 plan: the flag's name, its
   value, the reason and the reason's text). A flag is off when it is unavailable here, else when
   its parent is off, whatever was asked (``DISABLED``); else a replayed gameplay flag is as the
   recording says (``RECORDED``, rule 4); else as its option was typed (``STATIC``); else as its
   default (``DEFAULT``).
3. A flag says whether a feature is wanted and possible, no more. Whether a run may use it now
   stays the feature's own gate, one for all that uses it (Lucid Circuit's,
   ``ai_link.reason_lucid_circuit_is_off``: never in a replay, never with ``--headless``; font
   downloads', ``fonts.downloads.reason_font_downloads_are_off``, the same), asked
   at each use, as Bitmappy's AI asks it. It fails closed: with no engine to ask, or options that
   hold no answer for the flag, nothing is on. Where the AI service is installed is
   ``ai_link.create_link``'s to check.
4. A flag is local to the run: each engine keeps what its own command line asked
   (``take_flag_options``, before it reads a recording), and ``REPLAY_LOCAL_OPTIONS`` holds every
   option of a flag that is not ``gameplay``, so a recording never sets one. A ``gameplay`` flag
   is the exception (decision 2 of the 2026-12-19 plan): what the game does must replay exactly,
   so its value is recorded (the run's options hold it, as they hold every flag's) and served
   back. As a replay starts (``replay.driver.start_replay``, after the recorded options are in
   place, before any scene is built), ``serve_recorded_gameplay_flags`` replaces each gameplay
   flag's answer in the replay's context, once, by the recording's: the value it holds, or the
   flag's ``value_when_unrecorded`` when it holds none (a recording made before the flag). The
   answer's reason is then ``RECORDED``; a value typed on the replay's command line is overridden
   (the replay logs it at WARNING). A restarted replay (the viewer stepped back) is a replay of
   its own, in its own process, and an Arcade tile playing a recording is one in its own engine
   context, so each is served the same way. A playback scope inside a live run (an in-game
   demo, ``replay.playback``, rule 9 there; the owner's decision, 2026-12-19) is served the
   same values for its length, and the live run's answers are put back as it ends (an error
   included); an instant replay keeps the run's own. When a gameplay flag is removed,
   ``RETIRED_GAMEPLAY_FLAGS`` keeps its name and the value whose behavior was kept
   (``declare_catalog`` checks both tables together): a recording that holds the other value is
   refused with the flag named (``retired_gameplay_flag_refusal``), never replayed into a
   divergence. A recording that holds an option this build does not have (a gameplay flag
   declared by a newer build among them) replays with one WARNING naming them; an option the
   game's parser has but that stores no value (``--help``, a game's ``--version``) is known.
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
   - **An engine that fails as it is made** never ran: the context's whole answers before it
     (``FlagAnswers``: what was asked and what an earlier replay served) are put back, with
     every other slot of the context (rule 7 of glitchygames/engine_context.py).
   - **An inner game** (glitchygames/inner_game.py) has a context of its own, and its engine reads
     its own command line, which holds the outer game's arguments, then its host's: so
     ``--no-lucid-circuit`` on the outer game reaches each inner one, and a host's own wins.
   - **A thread** sees the default context unless started with a copied one (rule 5 of
     glitchygames/engine_context.py).

Every ``flags=`` parameter (and ``replay.driver.start_replay``'s ``flag_catalog=``) is for tests
of declarations there are none of yet: production code never passes it.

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
from glitchygames.engine_context import ContextSlot, SlotRestore, current_context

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


class FlagReason(StrEnum):
    """Why a flag has its value (rule 2): OpenFeature's reason names, and ours."""

    # Nothing was asked: the declared default
    DEFAULT = 'DEFAULT'
    # Typed on the run's command line
    STATIC = 'STATIC'
    # Off whatever was asked: unavailable here, or its parent is off
    DISABLED = 'DISABLED'
    # A replayed gameplay flag: as the recording says (rule 4); not one of OpenFeature's
    RECORDED = 'RECORDED'


class FlagState(BaseModel):
    """A flag's answer (read-only): shaped as OpenFeature's evaluation details (rule 2).

    Attributes:
        flag_name: The flag's name.
        value: True when the feature is wanted and possible.
        reason: Why it has this value.
        reason_text: The reason in words (``turned off by --no-lucid-circuit``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    flag_name: str
    value: bool
    reason: FlagReason
    reason_text: str

    @model_validator(mode='after')
    def check_the_reason_fits_the_value(self: Self) -> Self:
        """Refuse a state without the reason's text, or one disabled but on.

        Returns:
            The state.

        Raises:
            ValueError: If it is either.

        """
        if not self.reason_text.strip():
            message = f'the state of {self.flag_name!r} needs the reason in words'
            raise ValueError(message)
        if self.reason is FlagReason.DISABLED and self.value:
            message = f'{self.flag_name!r} is disabled, so it cannot be on'
            raise ValueError(message)
        return self

    @property
    def off_reason(self: Self) -> str | None:
        """Why the feature is off, for a gate that gives one reason or None.

        Returns:
            The reason's text when the flag is off, else None.

        """
        return None if self.value else self.reason_text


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
FEATURE_FLAGS: MappingProxyType[str, FeatureFlag] = MappingProxyType(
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
            # page's fetch and after its player says yes (fonts/font_loader.py)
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


# Each removed gameplay flag's name, and the value whose behavior was kept (rule 4): a recording
# holding the other value is refused. Read-only; none is removed yet
RETIRED_GAMEPLAY_FLAGS: MappingProxyType[str, bool] = MappingProxyType({})


class FlagCatalog(BaseModel):
    """The declared flags and the retired gameplay ones, which a replay reads together (rule 4).

    Both are read-only mappings, kept as given (not copied). The model checks only their types:
    make one with ``declare_catalog``, or check the tables with ``check_catalog`` first, as
    ``FEATURE_FLAG_CATALOG`` is.

    Attributes:
        declared: The declared flags.
        retired: Each removed gameplay flag's name, with the value whose behavior was kept.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    declared: MappingProxyType[str, FeatureFlag]
    retired: MappingProxyType[str, bool]


def check_catalog(
    *, declared: Mapping[str, FeatureFlag], retired: Mapping[str, object]
) -> dict[str, bool]:
    """Check the declared and the retired flags together.

    Args:
        declared: The declared flags, by name (as ``declare_flags`` returns them).
        retired: Each removed gameplay flag's name, with the value whose behavior was kept (any
            value is checked, as a table written by hand may hold a number).

    Returns:
        The retired table, checked.

    Raises:
        FeatureFlagDeclarationError: If a declared flag is filed under another name, a retired
            name is not kebab case or starts with ``no-``, a kept value is not True or False, or
            a name is both declared and retired.

    """
    for name, flag in declared.items():
        if flag.name != name:
            message = f'Feature flag {flag.name!r} is declared under another name, {name!r}'
            raise FeatureFlagDeclarationError(message)
    kept_values: dict[str, bool] = {}
    for name, kept in retired.items():
        if KEBAB_CASE_NAME.fullmatch(name) is None or name.startswith(OFF_PREFIX):
            message = f'Retired gameplay flag {name!r} is not a flag name'
            raise FeatureFlagDeclarationError(message)
        if not isinstance(kept, bool):
            message = f'Retired gameplay flag {name!r} keeps {kept!r}, not True or False'
            raise FeatureFlagDeclarationError(message)
        kept_values[name] = kept
    both = sorted(set(kept_values) & set(declared))
    if both:
        message = f'Feature flag {both[0]!r} is declared and retired at once'
        raise FeatureFlagDeclarationError(message)
    return kept_values


def declare_catalog(
    *, declared: MappingProxyType[str, FeatureFlag], retired: Mapping[str, object]
) -> FlagCatalog:
    """Check the declared and the retired flags together (``check_catalog``), as one catalog.

    Args:
        declared: The declared flags, by name, read-only.
        retired: Each removed gameplay flag's name, with the value whose behavior was kept.

    Returns:
        The catalog: ``declared`` as given, ``retired`` a read-only copy of the checked table.

    """
    kept_values = check_catalog(declared=declared, retired=retired)
    return FlagCatalog(declared=declared, retired=MappingProxyType(kept_values))


# Every flag a replay knows of (rule 4): checked as this module is imported
check_catalog(declared=FEATURE_FLAGS, retired=RETIRED_GAMEPLAY_FLAGS)
FEATURE_FLAG_CATALOG = FlagCatalog(declared=FEATURE_FLAGS, retired=RETIRED_GAMEPLAY_FLAGS)


class RecordedFlagValue(BaseModel):
    """A gameplay flag's value a replay serves back (rule 4), read-only.

    Attributes:
        value: The value.
        held: True when the recording holds it; False when it holds none, so the value is the
            flag's ``value_when_unrecorded``.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    value: bool
    held: bool


class FlagAnswers(BaseModel):
    """Everything a context's flags answer from besides their declarations (read-only).

    One value, replaced whole: an engine that fails as it is made puts back the value it found
    (rule 5), so every field the answers depend on belongs here, never beside it.

    Attributes:
        asked: The options typed, by option name; empty before any engine.
        recorded: A replay's gameplay flags as its recording gives them, by option name (rule
            4); empty in a live run.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    asked: Mapping[str, bool]
    recorded: Mapping[str, RecordedFlagValue]


class FlagOptions:
    """What a context's latest engine was asked (rule 5), and what its replay served (rule 4).

    A plain class, not a frozen model: its ``answers`` is replaced, never changed in place.

    Attributes:
        answers: The context's answers, one immutable value.

    """

    def __init__(self: Self) -> None:
        """Start with nothing asked and nothing served."""
        self.answers = FlagAnswers(asked={}, recorded={})

    @property
    def asked(self: Self) -> Mapping[str, bool]:
        """The options typed, by option name.

        Returns:
            The answers' ``asked``.

        """
        return self.answers.asked

    @property
    def recorded(self: Self) -> Mapping[str, RecordedFlagValue]:
        """A replay's served gameplay values, by option name.

        Returns:
            The answers' ``recorded``.

        """
        return self.answers.recorded


def capture_flag_options(flag_options: FlagOptions) -> SlotRestore:
    """Capture the context's flag answers: what was asked and what a replay served.

    Rule 7 of glitchygames/engine_context.py; the answers are one immutable value, replaced,
    never changed in place (rule 5 of this module).

    Args:
        flag_options: The context's value.

    Returns:
        Puts it back in place.

    """
    answers = flag_options.answers

    def restore() -> None:
        flag_options.answers = answers

    return restore


FLAG_OPTIONS_SLOT: ContextSlot[FlagOptions] = ContextSlot(
    name='glitchygames.feature_flags.options',
    factory=FlagOptions,
    capture=capture_flag_options,
)


def option_name(*, flag_name: str) -> str:
    """Return the name a flag's option has in a run's options (``lucid_circuit``).

    Args:
        flag_name: The flag's name.

    Returns:
        The option's name: argparse's, from ``--NAME``.

    """
    return flag_name.replace('-', '_')


def run_local_option_names(*, flags: FlagDeclarations = FEATURE_FLAGS) -> frozenset[str]:
    """Return the options of every flag that is not gameplay: a recording never sets one (rule 4).

    Args:
        flags: The declared flags.

    Returns:
        Their option names (``lucid_circuit``).

    """
    return frozenset(
        option_name(flag_name=name)
        for name, declared in flags.items()
        if declared.effect is not FlagEffect.GAMEPLAY
    )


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
    engine's whole, a replay's served gameplay values too (rule 4): a flag they do not hold, or
    hold as None (not typed), was not asked. Each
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
    current_context().value(slot=FLAG_OPTIONS_SLOT).answers = FlagAnswers(asked=asked, recorded={})


class GameplayFlagOverride(BaseModel):
    """A gameplay flag typed on a replay's command line that the recording's value replaced.

    Attributes:
        flag_name: The flag's name.
        typed: The value typed.
        served: The value the replay serves back.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', strict=True)

    flag_name: str
    typed: bool
    served: bool


def recorded_gameplay_values(
    *, recorded: Mapping[str, Any], flags: FlagDeclarations = FEATURE_FLAGS
) -> dict[str, RecordedFlagValue]:
    """Return each gameplay flag's value a recording gives it (rule 4), by option name.

    Args:
        recorded: The recording's options (its header's).
        flags: The declared flags.

    Returns:
        The value it holds, or the flag's ``value_when_unrecorded`` when it holds none.

    Raises:
        FlagOptionError: If it holds a gameplay flag's value that is not a bool.

    """
    values: dict[str, RecordedFlagValue] = {}
    for flag in flags.values():
        if flag.effect is not FlagEffect.GAMEPLAY:
            continue
        name = option_name(flag_name=flag.name)
        if name not in recorded:
            values[name] = RecordedFlagValue(
                value=required_value_when_unrecorded(flag=flag), held=False
            )
            continue
        value = recorded[name]
        if not isinstance(value, bool):
            raise FlagOptionError(_malformed_value_message(flag_name=flag.name, value=value))
        values[name] = RecordedFlagValue(value=value, held=True)
    return values


def current_flag_answers() -> FlagAnswers:
    """Return the current context's flag answers, to put back later (``replace_flag_answers``).

    Returns:
        The answers: one immutable value.

    """
    return current_context().value(slot=FLAG_OPTIONS_SLOT).answers


def replace_flag_answers(*, answers: FlagAnswers) -> None:
    """Make these the current context's flag answers (a playback scope's, or the saved ones).

    Args:
        answers: The answers.

    """
    current_context().value(slot=FLAG_OPTIONS_SLOT).answers = answers


def serve_recorded_gameplay_flags(
    *,
    options: MutableMapping[str, Any],
    recorded: Mapping[str, Any],
    flags: FlagDeclarations = FEATURE_FLAGS,
) -> list[GameplayFlagOverride]:
    """Make a recording's gameplay flags the current context's answers, as a replay starts (rule 4).

    Called once by ``replay.driver.start_replay``, after ``take_flag_options`` took the replay's
    command line and the recorded options are in place. Each gameplay flag gets the value the
    recording holds, or its ``value_when_unrecorded`` when it holds none; the run's options get
    the same value, so the replay logs and a rebaseline records what it plays.

    Args:
        options: The replay's options, changed in place.
        recorded: The recording's options (its header's).
        flags: The declared flags.

    Returns:
        Each gameplay flag whose value typed on the replay's command line was replaced, by name.
        A recorded value that is not a bool raises ``FlagOptionError``
        (``recorded_gameplay_values``) before anything changes.

    """
    served = recorded_gameplay_values(recorded=recorded, flags=flags)
    flag_options = current_context().value(slot=FLAG_OPTIONS_SLOT)
    overrides: list[GameplayFlagOverride] = []
    for flag in flags.values():
        name = option_name(flag_name=flag.name)
        if name not in served:
            continue
        typed = flag_options.asked.get(name)
        if typed is not None and typed != served[name].value:
            overrides.append(
                GameplayFlagOverride(flag_name=flag.name, typed=typed, served=served[name].value)
            )
        options[name] = served[name].value
    flag_options.answers = FlagAnswers(asked=flag_options.asked, recorded=served)
    return overrides


def required_value_when_unrecorded(*, flag: FeatureFlag) -> bool:
    """Return a gameplay flag's ``value_when_unrecorded``, which no checked declaration lacks.

    Args:
        flag: A gameplay flag.

    Returns:
        The value.

    Raises:
        FeatureFlagDeclarationError: If it has none (a declaration ``declare_flags`` never checked).

    """
    if flag.value_when_unrecorded is None:
        message = _gameplay_refusal(flag=flag) or f'Feature flag {flag.name!r} has no value'
        raise FeatureFlagDeclarationError(message)
    return flag.value_when_unrecorded


def retired_gameplay_flag_refusal(
    *, recorded: Mapping[str, Any], retired: Mapping[str, bool] = RETIRED_GAMEPLAY_FLAGS
) -> str | None:
    """Say why a recording cannot be replayed: it holds a removed gameplay path (rule 4).

    Args:
        recorded: The recording's options (its header's).
        retired: The retired gameplay flags, each with its kept value.

    Returns:
        The refusal naming the first such flag (by name), or None when it holds none: a
        retired flag recorded as its kept bool itself is replayed, as the kept behavior is that
        value (a number or text is not, though Python compares ``1`` equal to ``True``).

    """
    for flag_name in sorted(retired):
        name = option_name(flag_name=flag_name)
        if name in recorded and recorded[name] is not retired[flag_name]:
            held = recorded[name]
            # Only a bool says on or off: anything else is named as it is held
            said = ('on' if held else 'off') if isinstance(held, bool) else f'as {held!r}'
            return (
                f'it was recorded with the gameplay flag {flag_name} {said}, but that flag was '
                f'removed keeping its {"on" if retired[flag_name] else "off"} behavior, so it '
                'would diverge; refusing to replay it'
            )
    return None


def malformed_gameplay_value(
    *, recorded: Mapping[str, Any], flags: FlagDeclarations = FEATURE_FLAGS
) -> str | None:
    """Say why a recording's gameplay flag value cannot be served: it is not True or False.

    Asked as a replay starts, before anything changes; ``serve_recorded_gameplay_flags`` refuses
    the same values again for any other caller.

    Args:
        recorded: The recording's options (its header's).
        flags: The declared flags.

    Returns:
        The message naming the first such flag (in declaration order), or None.

    """
    for flag in flags.values():
        name = option_name(flag_name=flag.name)
        if flag.effect is FlagEffect.GAMEPLAY and name in recorded:
            value = recorded[name]
            if not isinstance(value, bool):
                return _malformed_value_message(flag_name=flag.name, value=value)
    return None


def _malformed_value_message(*, flag_name: str, value: object) -> str:
    """Say that a recording holds a gameplay flag's value that is not True or False.

    Returns:
        The message, naming the flag and the value.

    """
    return f'--{flag_name}: the recording holds {value!r}, not True or False'


def flag_state(*, name: str, flags: FlagDeclarations = FEATURE_FLAGS) -> FlagState:
    """Return whether a flag is on in the current engine context (rule 2).

    Args:
        name: The flag's name (``'lucid-circuit'``).
        flags: The declared flags.

    Returns:
        The state: its value, and the reason with its text.

    Raises:
        UndeclaredFeatureFlagError: If no flag has this name.

    """
    if name not in flags:
        message = f'No feature flag named {name!r} is declared'
        raise UndeclaredFeatureFlagError(message)
    flag = flags[name]
    unavailable = flag.availability()
    if unavailable is not None:
        return FlagState(
            flag_name=name, value=False, reason=FlagReason.DISABLED, reason_text=unavailable
        )
    if flag.parent is not None:
        parent_state = flag_state(name=flag.parent, flags=flags)
        if not parent_state.value:
            return FlagState(
                flag_name=name,
                value=False,
                reason=FlagReason.DISABLED,
                reason_text=f'{flag.parent} is off: {parent_state.reason_text}',
            )
    flag_options = current_context().value(slot=FLAG_OPTIONS_SLOT)
    option = option_name(flag_name=name)
    # Only a gameplay flag is ever served (serve_recorded_gameplay_flags)
    served = flag_options.recorded.get(option)
    if served is not None:
        return FlagState(
            flag_name=name,
            value=served.value,
            reason=FlagReason.RECORDED,
            reason_text=(
                'as the recording holds it'
                if served.held
                else 'the recording holds none: its value_when_unrecorded'
            ),
        )
    typed = flag_options.asked.get(option)
    if typed is not None:
        return FlagState(
            flag_name=name,
            value=typed,
            reason=FlagReason.STATIC,
            reason_text=(
                f'turned on by --{name}' if typed else f'turned off by --{OFF_PREFIX}{name}'
            ),
        )
    return FlagState(
        flag_name=name,
        value=flag.default,
        reason=FlagReason.DEFAULT,
        reason_text='on by default' if flag.default else f'off by default; --{name} turns it on',
    )


def flag_state_lines(*, flags: FlagDeclarations = FEATURE_FLAGS) -> list[str]:
    """Return each flag's state in the current context, for the log of a run's start.

    Args:
        flags: The declared flags.

    Returns:
        ``NAME (KIND, EFFECT) = on``, or ``= off: REASON``, sorted by name; a replayed gameplay
        flag's says why either way (``= on: as the recording holds it``).

    """
    lines: list[str] = []
    for name in sorted(flags):
        flag = flags[name]
        state = flag_state(name=name, flags=flags)
        value = 'on' if state.value else 'off'
        shows_reason = not state.value or state.reason is FlagReason.RECORDED
        said = f'{value}: {state.reason_text}' if shows_reason else value
        lines.append(f'{name} ({flag.kind}, {flag.effect}) = {said}')
    return lines
