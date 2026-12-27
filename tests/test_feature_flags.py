"""Feature flags: declared once, a parent wins, read where used, local to the run.

plans/2026-11-24-feature-flags-and-lucid-circuit-switch.md (Task 1), and the kinds, effects and
expiry of plans/2026-12-19-feature-flags.md (Tasks 1 and 4). Parents, cycles, availability, kinds
and effects are tested with throwaway declarations (``declare_flags``), passed as ``flags``.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
from datetime import date, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from glitchygames import clock, feature_flags
from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.engine import ExitCode, GameEngine, game_engine
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.feature_flags import (
    FEATURE_FLAG_CATALOG,
    FEATURE_FLAG_GROUP_TITLE,
    FEATURE_FLAGS,
    RETIRED_GAMEPLAY_FLAGS,
    FeatureFlag,
    FeatureFlagDeclarationError,
    FlagCatalog,
    FlagDeclarations,
    FlagEffect,
    FlagKind,
    FlagOptionError,
    FlagReason,
    FlagState,
    UndeclaredFeatureFlagError,
    add_flag_arguments,
    declare_catalog,
    declare_flags,
    flag_state,
    flag_state_lines,
    option_name,
    required_value_when_unrecorded,
    run_local_option_names,
    serve_recorded_gameplay_flags,
    take_flag_options,
)
from glitchygames.replay import driver
from glitchygames.replay.driver import (
    REPLAY_LOCAL_OPTIONS,
    ReplayRefusedError,
    apply_recorded_options,
    start_replay,
)
from glitchygames.replay.tools import command
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine, command_line
from glitchygames.replay.tools.registry import add_game_flags
from glitchygames.scenes import Scene
from glitchygames.tracing import TraceFormatError
from tests import demo_runs, harness
from tests.replay.replay_helpers import replay_through_engine, rewrite_recording

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

LUCID_CIRCUIT = 'lucid-circuit'
FONT_DOWNLOADS = 'font-downloads'
BROWSER = BROWSER_PLATFORM
ENGINE_ARGUMENTS = ('--headless', '--resolution', '320x240', '--log-level', 'warning')
MISSING_PART = 'the part is missing here'
REMOVAL = 'delete the declaration and its read'
# The fields every declaration must give, as a kill switch reaching outside the run
REQUIRED_FIELDS: dict[str, Any] = {
    'kind': FlagKind.KILL_SWITCH,
    'effect': FlagEffect.EXTERNAL,
    'removal': REMOVAL,
}
CREATED = date(2026, 12, 19)
EXPIRES = date(2027, 1, 15)


def flag(name: str, *, unavailable: str | None = None, **fields: Any) -> FeatureFlag:
    """A throwaway declaration: a kill switch reaching outside the run, on by default.

    Args:
        name: The flag's name.
        unavailable: The reason it cannot be on, or None for available.
        fields: Any other field of the declaration, over the defaults.

    Returns:
        The flag. A gameplay flag that is available is given ``available_everywhere`` itself,
        as its rule asks.

    """
    available = (
        feature_flags.available_everywhere
        if fields.get('effect') is FlagEffect.GAMEPLAY and unavailable is None
        else lambda: unavailable
    )
    declared: dict[str, Any] = {
        'name': name,
        'summary': f'the {name} feature',
        'default': True,
        'availability': available,
        **REQUIRED_FIELDS,
        **fields,
    }
    return FeatureFlag(**declared)


def release(name: str, **fields: Any) -> FeatureFlag:
    """A throwaway release flag, made and expiring on the plan's example dates.

    Returns:
        The flag.

    """
    dates: dict[str, Any] = {'created': CREATED, 'expires': EXPIRES}
    return flag(name, kind=FlagKind.RELEASE, **{**dates, **fields})


def gameplay(name: str, **fields: Any) -> FeatureFlag:
    """A throwaway gameplay flag: a release flag, off in recordings made before it.

    Returns:
        The flag.

    """
    gameplay_fields: dict[str, Any] = {
        'effect': FlagEffect.GAMEPLAY,
        'value_when_unrecorded': False,
    }
    return release(name, **{**gameplay_fields, **fields})


def on_by_default(name: str) -> FlagState:
    """The state of a flag left at a default of on.

    Returns:
        The state.

    """
    return FlagState(
        flag_name=name, value=True, reason=FlagReason.DEFAULT, reason_text='on by default'
    )


def disabled(name: str, reason_text: str) -> FlagState:
    """The state of a flag off whatever was asked.

    Returns:
        The state.

    """
    return FlagState(
        flag_name=name, value=False, reason=FlagReason.DISABLED, reason_text=reason_text
    )


def parsed(*arguments, flags):
    """Parse a command line holding only these flags' options.

    Returns:
        The options.

    """
    parser = argparse.ArgumentParser(prog='game')
    add_flag_arguments(parser=parser, flags=flags)
    return vars(parser.parse_args(arguments))


def state(name, *arguments, flags):
    """The state of a flag in a fresh context that was given a command line.

    Returns:
        The state.

    """
    with EngineContext(name='flags').active():
        take_flag_options(options=parsed(*arguments, flags=flags), flags=flags)
        return flag_state(name=name, flags=flags)


# --- What is declared ---


def test_lucid_circuit_is_declared_on_by_default_with_no_parent():
    """As the owner decided it."""
    declared = FEATURE_FLAGS[LUCID_CIRCUIT]

    assert (declared.default, declared.parent) == (True, None)


@pytest.mark.parametrize('name', [LUCID_CIRCUIT, FONT_DOWNLOADS])
def test_todays_flags_are_permanent_switches_for_features_reaching_outside_the_run(name):
    """Both are kill switches with an external effect: no dates, no unrecorded value."""
    declared = FEATURE_FLAGS[name]

    assert (declared.kind, declared.effect) == (FlagKind.KILL_SWITCH, FlagEffect.EXTERNAL)
    assert (declared.created, declared.expires, declared.value_when_unrecorded) == (
        None,
        None,
        None,
    )
    assert declared.removal.strip()


def test_the_declared_flags_are_read_only():
    """Neither the mapping nor a declaration in it can be changed: both are declared so."""
    assert isinstance(FEATURE_FLAGS, MappingProxyType)
    assert FeatureFlag.model_config.get('frozen') is True


def test_lucid_circuit_is_unavailable_in_the_browser_whatever_was_asked(monkeypatch):
    """The check runs at each read: the platform is never kept from import time."""
    assert state(LUCID_CIRCUIT, flags=FEATURE_FLAGS) == on_by_default(LUCID_CIRCUIT)

    monkeypatch.setattr(sys, 'platform', BROWSER)

    for arguments in ((), ('--lucid-circuit',), ('--no-lucid-circuit',)):
        answer = state(LUCID_CIRCUIT, *arguments, flags=FEATURE_FLAGS)
        assert not answer.value
        assert 'browser' in answer.reason_text


@pytest.mark.parametrize(
    ('declarations', 'said'),
    [
        ((flag('child', parent='nobody'),), "'child' has an undeclared parent, 'nobody'"),
        ((flag('alone', parent='alone'),), 'is its own parent: alone -> alone'),
        (
            (flag('a', parent='b'), flag('b', parent='c'), flag('c', parent='a')),
            'is its own parent: a -> b -> c -> a',
        ),
        # The cycle is reached from a flag outside it
        (
            (flag('a', parent='b'), flag('b', parent='c'), flag('c', parent='b')),
            'is its own parent: b -> c -> b',
        ),
        # Flags outside the cycle make the walk go round it more than once
        (
            (flag('a', parent='b'), flag('b', parent='a'), flag('c'), flag('d'), flag('e')),
            'is its own parent: b -> a -> b',
        ),
        ((flag('twice'), flag('twice', default=False)), "'twice' is declared twice"),
        ((flag('kept', removal=' '),), "'kept' says nothing of what removing it takes"),
        ((flag('kept', summary=''),), "'kept' has no summary for its option's help"),
        ((flag('kept', summary=' \n'),), "'kept' has no summary for its option's help"),
        # A kill switch is permanent
        (
            (flag('kept', expires=EXPIRES),),
            "'kept' is a kill switch, which is permanent: it has no expires",
        ),
        (
            (flag('kept', created=CREATED, expires=EXPIRES),),
            "'kept' is a kill switch, which is permanent: it has no created or expires",
        ),
        ((flag('kept', created=CREATED),), 'it has no created'),
        # A release flag says when it was made and when it must be gone
        ((release('new', expires=None),), "'new' is a release flag without expires"),
        ((release('new', created=None),), "'new' is a release flag without created"),
        (
            (release('new', created=None, expires=None),),
            "'new' is a release flag without created or expires",
        ),
        (
            (release('new', created=EXPIRES, expires=CREATED),),
            "'new' expires (2026-12-19) before it was created (2027-01-15)",
        ),
        # A gameplay flag
        (
            (release('rule', effect=FlagEffect.GAMEPLAY),),
            "'rule' changes gameplay without a value_when_unrecorded",
        ),
        (
            (gameplay('rule', unavailable=MISSING_PART),),
            "'rule' changes gameplay, so it must be available everywhere",
        ),
        *(
            (
                (gameplay('rule', parent='parent'), flag('parent', effect=effect)),
                f"'rule' changes gameplay, but its parent 'parent' is {effect}",
            )
            for effect in (FlagEffect.EXTERNAL, FlagEffect.PRESENTATION)
        ),
        *(
            (
                (flag('look', effect=effect, value_when_unrecorded=value),),
                (
                    f"'look' has a value_when_unrecorded, which only a gameplay flag has: its "
                    f'effect is {effect}'
                ),
            )
            for effect in (FlagEffect.EXTERNAL, FlagEffect.PRESENTATION)
            for value in (True, False)
        ),
        *(
            ((flag(name),), 'is not kebab case')
            for name in ('', 'Lucid', 'lucid_circuit', '-lucid', 'lucid-', 'a--b', '1st', 'a b')
        ),
        ((flag('lucid\n'),), 'is not kebab case'),
        ((flag('no-sound'),), "'no-sound' starts with no-"),
    ],
)
def test_a_wrong_declaration_is_refused(declarations, said):
    """Each with an error naming the flag and what is wrong."""
    with pytest.raises(FeatureFlagDeclarationError) as refusal:
        declare_flags(*declarations)

    assert said in str(refusal.value)


@pytest.mark.parametrize(
    'declarations',
    [
        (release('new', created=CREATED, expires=CREATED),),
        (release('new', effect=FlagEffect.PRESENTATION),),
        (gameplay('rule'), gameplay('child', parent='rule', value_when_unrecorded=True)),
        # A flag of another effect may sit under a gameplay one: it is only off with it
        (gameplay('rule'), flag('look', parent='rule', effect=FlagEffect.PRESENTATION)),
    ],
)
def test_a_right_declaration_of_each_kind_and_effect_is_accepted(declarations):
    """A release flag may expire the day it is made; a gameplay child of a gameplay parent."""
    assert list(declare_flags(*declarations)) == [declared.name for declared in declarations]


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        ('kind', 'ops'),
        ('kind', 'release'),
        ('effect', 'delivery'),
        ('effect', 'gameplay'),
        ('created', '2026-12-19'),
        ('expires', 20270115),
    ],
)
def test_a_kind_effect_or_date_is_its_own_type(field, value):
    """Strict: a plain string is no kind or effect, and text or a number no date."""
    declared = {'name': 'a', 'summary': 'a', 'default': True, **REQUIRED_FIELDS}

    with pytest.raises(ValidationError, match=field):
        FeatureFlag.model_validate({**declared, field: value})


@pytest.mark.parametrize('missing', ['kind', 'effect', 'removal'])
def test_kind_effect_and_removal_are_required(missing):
    """Every declaration says how long it lives, what it changes and what removing it takes."""
    declared = {'name': 'a', 'summary': 'a', 'default': True, **REQUIRED_FIELDS}
    del declared[missing]

    with pytest.raises(ValidationError, match=missing):
        FeatureFlag.model_validate(declared)


def test_the_kind_and_effect_names_are_the_plans():
    """Full words: release and kill-switch; external, presentation and gameplay."""
    assert [kind.value for kind in FlagKind] == ['release', 'kill-switch']
    assert [effect.value for effect in FlagEffect] == ['external', 'presentation', 'gameplay']


def test_a_grandchild_and_names_with_digits_and_hyphens_are_accepted():
    """Parents may be declared after their children."""
    flags = declare_flags(flag('c', parent='b'), flag('b', parent='a2-x'), flag('a2-x'))

    assert list(flags) == ['c', 'b', 'a2-x']


@pytest.mark.parametrize(('field', 'value'), [('prent', 'b'), ('recorded', True)])
def test_an_unknown_field_is_refused(field, value):
    """A misspelled field is an error, never ignored; ``recorded`` is gone (effect replaced it)."""
    with pytest.raises(ValidationError, match=field):
        FeatureFlag.model_validate({
            'name': 'a',
            'summary': 'a',
            'default': True,
            **REQUIRED_FIELDS,
            field: value,
        })


# --- The state ---


@pytest.mark.parametrize('default', [True, False])
def test_the_default_answers_when_nothing_is_asked(default):
    """An empty command line leaves a flag at its declared default."""
    flags = declare_flags(flag('a', default=default))

    assert state('a', flags=flags).value is default


@pytest.mark.parametrize('default', [True, False])
def test_the_command_line_turns_a_flag_on_and_off(default):
    """Either way, whatever its default."""
    flags = declare_flags(flag('a', default=default))

    assert state('a', '--a', flags=flags) == FlagState(
        flag_name='a', value=True, reason=FlagReason.STATIC, reason_text='turned on by --a'
    )
    assert not state('a', '--no-a', flags=flags).value


def test_off_on_the_command_line_says_which_option_did_it():
    """The reason names the option as typed."""
    flags = declare_flags(flag('a-b'))

    assert state('a-b', '--no-a-b', flags=flags).reason_text == 'turned off by --no-a-b'


def test_off_by_default_says_how_to_turn_it_on():
    """The reason names the option that would turn it on."""
    flags = declare_flags(flag('a-b', default=False))

    assert state('a-b', flags=flags).reason_text == 'off by default; --a-b turns it on'


def test_a_default_off_flag_turned_off_on_the_command_line_says_so():
    """Only what was typed is an answer: the same value by default has another reason."""
    flags = declare_flags(flag('a-b', default=False))

    assert state('a-b', '--no-a-b', flags=flags).reason_text == 'turned off by --no-a-b'


def test_a_child_is_off_with_its_parent_whatever_was_asked_of_it():
    """The parent is named, with its own reason."""
    flags = declare_flags(flag('child', parent='parent'), flag('parent'))

    for asked in ((), ('--child',), ('--no-child',)):
        answer = state('child', '--no-parent', *asked, flags=flags)
        assert answer == disabled('child', 'parent is off: turned off by --no-parent')
    assert state('child', flags=flags) == on_by_default('child')
    assert state('parent', '--no-child', flags=flags) == on_by_default('parent')
    assert state('child', '--no-child', flags=flags).reason_text == 'turned off by --no-child'


def test_a_grandchild_is_off_with_its_grandparent():
    """Parents win all the way up, each named."""
    flags = declare_flags(
        flag('child', parent='middle'), flag('middle', parent='top'), flag('top', default=False)
    )

    answer = state('child', flags=flags)

    assert not answer.value
    assert answer.reason is FlagReason.DISABLED
    assert answer.reason_text.startswith('middle is off: top is off: off by default')


@pytest.mark.parametrize('arguments', [(), ('--a',), ('--no-a',), ('--no-parent',)])
def test_an_unavailable_flag_is_off_in_its_own_words_whatever_was_asked(arguments):
    """Availability comes before the parent and the option."""
    flags = declare_flags(flag('a', parent='parent', unavailable=MISSING_PART), flag('parent'))

    assert state('a', *arguments, flags=flags) == disabled('a', MISSING_PART)


def test_a_child_of_an_unavailable_parent_is_off():
    """The parent's own words are in the child's reason."""
    flags = declare_flags(flag('child', parent='parent'), flag('parent', unavailable=MISSING_PART))

    assert state('child', '--child', '--parent', flags=flags).reason_text == (
        f'parent is off: {MISSING_PART}'
    )


def test_a_flag_is_available_everywhere_unless_its_declaration_says_otherwise():
    """A declaration without an availability is never unavailable."""
    flags = declare_flags(FeatureFlag(name='a', summary='a', default=True, **REQUIRED_FIELDS))

    assert state('a', flags=flags) == on_by_default('a')


def test_availability_is_asked_at_each_read():
    """A flag that stops being available is off at the next read."""
    answers = [None, MISSING_PART]
    flags = declare_flags(
        FeatureFlag(
            name='a',
            summary='a',
            default=True,
            availability=lambda: answers.pop(0),
            **REQUIRED_FIELDS,
        )
    )

    with EngineContext(name='flags').active():
        assert flag_state(name='a', flags=flags).value
        assert not flag_state(name='a', flags=flags).value


def test_an_undeclared_name_raises():
    """A misspelled name is an error, never off."""
    with pytest.raises(UndeclaredFeatureFlagError, match='lucid-circus'):
        flag_state(name='lucid-circus')


@pytest.mark.parametrize('reason', list(FlagReason))
@pytest.mark.parametrize('value', [True, False])
@pytest.mark.parametrize('reason_text', ['', '  '])
def test_a_state_says_its_reason_in_words(reason, value, reason_text):
    """Whatever the reason and the value, a state without the words cannot be made."""
    with pytest.raises(ValidationError, match='needs the reason in words'):
        FlagState(flag_name='a', value=value, reason=reason, reason_text=reason_text)


def test_a_disabled_state_is_off():
    """Unavailable or under a parent that is off: never on."""
    with pytest.raises(ValidationError, match="'a' is disabled, so it cannot be on"):
        FlagState(flag_name='a', value=True, reason=FlagReason.DISABLED, reason_text='gone')


@pytest.mark.parametrize('reason', [FlagReason.DEFAULT, FlagReason.STATIC, FlagReason.RECORDED])
@pytest.mark.parametrize('value', [True, False])
def test_any_other_reason_holds_either_value(reason, value):
    """Default, typed and recorded answers are on or off."""
    answer = FlagState(flag_name='a', value=value, reason=reason, reason_text='why')

    assert (answer.value, answer.reason) == (value, reason)


@pytest.mark.parametrize('value', [1, 0, 'yes', 'false'])
def test_a_states_value_is_a_bool_and_nothing_read_as_one(value):
    """Strict: no number or text becomes a state's value, whatever its reason."""
    for reason in FlagReason:
        with pytest.raises(ValidationError, match='valid boolean'):
            FlagState(flag_name='a', value=value, reason=reason, reason_text='a reason')


def test_the_reason_names_are_openfeatures_and_ours():
    """Decision 1: DEFAULT, STATIC and DISABLED as OpenFeature names them, plus RECORDED."""
    assert [reason.value for reason in FlagReason] == ['DEFAULT', 'STATIC', 'DISABLED', 'RECORDED']


@pytest.mark.parametrize(
    ('arguments', 'off_reason'),
    [((), None), (('--a',), None), (('--no-a',), 'turned off by --no-a')],
)
def test_the_off_reason_is_the_text_only_when_off(arguments, off_reason):
    """A gate gives one reason or None: the state's text, only when it is off."""
    flags = declare_flags(flag('a'))

    assert state('a', *arguments, flags=flags).off_reason == off_reason


@pytest.mark.parametrize(
    ('field', 'value'),
    [('default', 1), ('default', 'off'), ('value_when_unrecorded', 0), ('name', b'a')],
)
def test_a_declarations_values_are_their_own_types(field, value):
    """Strict: a value of another type is refused, never converted."""
    declared: dict[str, Any] = {'name': 'a', 'summary': 'a', 'default': True, **REQUIRED_FIELDS}

    with pytest.raises(ValidationError, match=field):
        FeatureFlag.model_validate({**declared, field: value})


def test_a_state_is_frozen():
    """A state read is never changed: the model is declared frozen."""
    assert FlagState.model_config.get('frozen') is True


# --- What a context was asked ---


def test_before_any_engine_the_default_answers():
    """Nothing was asked in a context no engine was made in."""
    with EngineContext(name='no engine yet').active():
        assert flag_state(name=LUCID_CIRCUIT) == on_by_default(LUCID_CIRCUIT)


def test_options_without_the_flag_are_the_default_not_what_an_earlier_run_asked():
    """An old caller's options (or a test's) ask nothing."""
    with EngineContext(name='flags').active():
        take_flag_options(options={'lucid_circuit': False})
        assert not flag_state(name=LUCID_CIRCUIT).value

        take_flag_options(options={'log_level': 'warning'})

        assert flag_state(name=LUCID_CIRCUIT).value


def test_what_was_asked_is_kept_apart_from_the_options():
    """Local to the run: a replay writing its recorded options afterwards changes no flag."""
    options = {'lucid_circuit': False}
    with EngineContext(name='flags').active():
        take_flag_options(options=options)
        options['lucid_circuit'] = True

        assert not flag_state(name=LUCID_CIRCUIT).value


def test_only_what_was_typed_is_asked_and_every_option_ends_a_plain_bool():
    """The options are what a run logs and records: never None."""
    flags = declare_flags(flag('a'), flag('b', default=False), flag('c'), flag('d', default=False))
    options = parsed('--no-c', '--no-d', flags=flags)
    with EngineContext(name='flags').active() as context:
        take_flag_options(options=options, flags=flags)

        assert context.value(slot=feature_flags.FLAG_OPTIONS_SLOT).asked == {'c': False, 'd': False}
    assert options == {'a': True, 'b': False, 'c': False, 'd': False}


def test_options_that_hold_no_flag_are_given_none():
    """An old caller's options stay without an answer, so a feature's gate can fail closed."""
    options = {'log_level': 'warning'}
    with EngineContext(name='flags').active():
        take_flag_options(options=options)

    assert options == {'log_level': 'warning'}


@pytest.mark.parametrize('answer', ['off', 0, 1, '', [False]])
def test_an_answer_that_is_not_a_bool_is_refused_and_changes_nothing(answer):
    """Not read as on or off, and what was asked before it stays."""
    flags = declare_flags(flag('a'), flag('b'))
    options = {'a': None, 'b': answer}
    with EngineContext(name='flags').active():
        take_flag_options(options={'a': False}, flags=flags)

        with pytest.raises(FlagOptionError, match=r'--b: expected True, False or None, not '):
            take_flag_options(options=options, flags=flags)

        assert not flag_state(name='a', flags=flags).value
    assert options == {'a': None, 'b': answer}


def test_a_recording_never_sets_a_flag_that_is_not_gameplay():
    """Every other flag's option is local (REPLAY_LOCAL_OPTIONS); a gameplay flag's is not."""
    assert run_local_option_names() <= REPLAY_LOCAL_OPTIONS
    assert {
        option_name(flag_name=name)
        for name, declared in FEATURE_FLAGS.items()
        if declared.effect is not FlagEffect.GAMEPLAY
    } == run_local_option_names()
    flags = declare_flags(
        flag('reach'), release('look', effect=FlagEffect.PRESENTATION), gameplay('rule-x')
    )
    assert run_local_option_names(flags=flags) == {'reach', 'look'}

    for own, recorded in ((True, False), (False, True)):
        options = {'lucid_circuit': own}
        apply_recorded_options(options=options, recorded={'lucid_circuit': recorded})
        assert options == {'lucid_circuit': own}


@pytest.mark.parametrize('recorded', [True, False])
def test_the_removed_switch_of_an_old_recording_is_not_put_in_a_runs_options(recorded):
    """14 committed recordings hold ``ai``, which no option is now."""
    options = {'lucid_circuit': True}

    apply_recorded_options(options=options, recorded={'ai': recorded})

    assert options == {'lucid_circuit': True}


# --- The command line ---


def engine_options(*arguments):
    """The engine's options as a real game's command line gives them.

    Returns:
        The options.

    """
    with command_line(list(arguments)):
        return GameEngine.initialize_arguments(FlaggedGame)


class FlaggedGame(Scene):
    """A game with no arguments of its own."""

    NAME = 'Flagged Game'
    VERSION = '1.0'


class ClashingGame(FlaggedGame):
    """A game whose own argument is a feature flag's."""

    NAME = 'Clashing Game'

    @classmethod
    def args(cls, parser):
        """Take the flag's option."""
        parser.add_argument('--no-lucid-circuit', action='store_true')


@pytest.mark.parametrize(
    ('arguments', 'expected'),
    [((), None), (('--lucid-circuit',), True), (('--no-lucid-circuit',), False)],
)
def test_the_engine_has_an_option_for_each_flag(arguments, expected):
    """As a game's command line is parsed: None until its engine takes it, when none was typed."""
    assert engine_options(*arguments)['lucid_circuit'] is expected


@pytest.mark.parametrize('name', [LUCID_CIRCUIT, FONT_DOWNLOADS])
def test_each_flags_option_pair_is_on_every_games_command_line(name):
    """``--NAME`` and ``--no-NAME`` parse as a real game's command line is parsed."""
    option = option_name(flag_name=name)

    assert engine_options(f'--{name}')[option] is True
    assert engine_options(f'--no-{name}')[option] is False
    assert engine_options()[option] is None


@pytest.mark.parametrize('removed', ['--ai', '--no-ai', '--ai=1'])
@pytest.mark.parametrize('others', [(), ('--verify',), ('--replay-trace', 'run.jsonl.gz')])
def test_the_removed_switch_is_an_unknown_argument(capsys, removed, others):
    """Of a plain run, a tool's and a replay's: no alias, and no prefix of another option."""
    # The last keeps the run from starting, were the first to be known again
    refused = [removed, '--no-such-flag']
    with command_line([*others, *refused]), pytest.raises(SystemExit) as exit_information:
        GoldenTraceEngine(game=FlaggedGame)

    assert exit_information.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert f'unrecognized arguments: {" ".join(refused)}' in capsys.readouterr().err


@pytest.mark.parametrize('removed', ['--ai', '--no-ai'])
def test_the_removed_switch_is_unknown_to_the_tools_command(capsys, removed):
    """``glitchygames verify --ai``."""
    with pytest.raises(SystemExit) as exit_information:
        command.main(['verify', removed])

    assert exit_information.value.code == ExitCode.ARGUMENT_PARSER_ERROR
    assert f'unrecognized arguments: {removed}' in capsys.readouterr().err


def test_the_help_lists_each_flag_in_its_group_with_its_summary_and_default():
    """Generated from the declaration."""
    parser = GameEngine.args(argparse.ArgumentParser(prog='game'))
    (group,) = [group for group in parser._action_groups if group.title == FEATURE_FLAG_GROUP_TITLE]
    actions = {action.option_strings[0]: action for action in group._group_actions}

    assert sorted(actions) == ['--font-downloads', '--lucid-circuit']
    for name in (LUCID_CIRCUIT, FONT_DOWNLOADS):
        action = actions[f'--{name}']
        assert action.option_strings == [f'--{name}', f'--no-{name}']
        assert action.help == f'{FEATURE_FLAGS[name].summary} (default: on)'


def test_a_summary_with_a_percent_sign_prints_as_written():
    """Argparse formats help with ``%``; the parent is named too."""
    flags = declare_flags(
        FeatureFlag(
            name='a',
            summary='50% of the frames',
            default=False,
            parent='b',
            **REQUIRED_FIELDS,
        ),
        flag('b'),
    )
    parser = argparse.ArgumentParser(prog='game')
    add_flag_arguments(parser=parser, flags=flags)

    printed = ' '.join(parser.format_help().split())

    assert '50% of the frames (default: off; off with --no-b)' in printed


def test_a_flag_named_as_a_tool_is_refused():
    """The engine's parser refuses it as the engine builds its parser."""
    flags = declare_flags(flag('verify'))
    parser = argparse.ArgumentParser(prog='game')
    add_game_flags(parser=parser)

    with pytest.raises(argparse.ArgumentError, match='conflicting option string: --verify'):
        add_flag_arguments(parser=parser, flags=flags)


def test_a_games_argument_that_clashes_with_a_flag_is_refused(capsys):
    """As any of the engine's options is (``reserved_flag_refusal``)."""
    with command_line([]), pytest.raises(SystemExit) as exit_information:
        GameEngine.initialize_arguments(ClashingGame)

    assert exit_information.value.code == ExitCode.OPTIONS_REFUSED
    assert '--no-lucid-circuit is reserved by the engine (an option of every game' in (
        capsys.readouterr().err
    )


# --- A run ---


@pytest.fixture
def engine_run_environment(mocker):
    """Let the test construct and start a real engine, leaving pygame usable for later tests.

    Yields:
        None, while the environment is in place.

    """
    yield from demo_runs.engine_run_environment(mocker)


@pytest.fixture
def quick_game():
    """A game that quits on its first frame.

    Returns:
        Its scene class.

    """

    class QuickGame(FlaggedGame):
        NAME = 'Quick Game'

        def dt_tick(self, dt):
            super().dt_tick(dt)
            self.scene_manager.quit()

    return QuickGame


@pytest.mark.usefixtures('engine_run_environment')
def test_a_games_flags_are_its_command_lines():
    """Set as the engine is built, before any scene: kept until the next engine replaces them."""
    with command_line([*ENGINE_ARGUMENTS, '--no-lucid-circuit']):
        GoldenTraceEngine(game=FlaggedGame)
    assert flag_state(name=LUCID_CIRCUIT).reason_text == 'turned off by --no-lucid-circuit'

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=FlaggedGame)
    assert flag_state(name=LUCID_CIRCUIT).value


@pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize(('earlier', 'failed'), [('--no-', '--'), ('--', '--no-')])
def test_an_engine_that_fails_to_build_leaves_the_earlier_flags(tmp_path, earlier, failed):
    """As it leaves no half-made engine current: no run of its own ever asked anything."""
    with command_line([*ENGINE_ARGUMENTS, f'{earlier}lucid-circuit']):
        GoldenTraceEngine(game=FlaggedGame)
    before = flag_state(name=LUCID_CIRCUIT)

    missing = tmp_path / 'missing.jsonl.gz'
    with (
        command_line([
            *ENGINE_ARGUMENTS,
            f'{failed}lucid-circuit',
            '--replay-trace',
            str(missing),
        ]),
        pytest.raises(SystemExit),
    ):
        GoldenTraceEngine(game=FlaggedGame)

    assert flag_state(name=LUCID_CIRCUIT) == before
    assert before.value is (earlier == '--')


@pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
@pytest.mark.usefixtures('engine_run_environment')
def test_a_first_engine_that_fails_to_build_leaves_nothing_asked(tmp_path):
    """The context answers the default again."""
    with (
        command_line([
            *ENGINE_ARGUMENTS,
            '--no-lucid-circuit',
            '--replay-trace',
            str(tmp_path / 'missing.jsonl.gz'),
        ]),
        pytest.raises(SystemExit),
    ):
        GoldenTraceEngine(game=FlaggedGame)

    assert flag_state(name=LUCID_CIRCUIT).value


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('option', ['ai', 'lucid_circuit'])
@pytest.mark.parametrize('recorded', [True, False])
def test_a_replay_keeps_its_own_switch_whatever_the_recording_holds(
    mocker, tmp_path, quick_game, option, recorded
):
    """On or off as its own command line asked, and the recording matches either way."""
    recording = tmp_path / 'run.jsonl.gz'
    with command_line([*ENGINE_ARGUMENTS, '--record-trace', str(recording)]):
        GoldenTraceEngine(game=quick_game).start()
    rewrite_recording(
        recording_path=recording,
        change=lambda trace: trace['options'].update({option: recorded}),
    )
    started = mocker.spy(GoldenTraceEngine, 'start')

    for arguments, on in (((), True), (('--no-lucid-circuit',), False)):
        replay = replay_through_engine(
            mocker=mocker, scene_class=quick_game, path=recording, extra_arguments=arguments
        )

        engine = started.call_args.args[0]
        assert replay.exit_status == ExitCode.SUCCESS
        assert flag_state(name=LUCID_CIRCUIT).value is on
        assert engine.options['lucid_circuit'] is on
        assert 'ai' not in engine.options
        assert engine.ai_link is None


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_flag_stays_as_asked_after_the_run(quick_game):
    """A scene's clean-up, after the engine stopped being current, still sees the flag off."""
    with command_line([*ENGINE_ARGUMENTS, '--no-lucid-circuit']):
        GoldenTraceEngine(game=quick_game).start()

    assert not flag_state(name=LUCID_CIRCUIT).value


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize(
    ('arguments', 'line'),
    [
        ((), 'lucid-circuit (kill-switch, external) = on'),
        (
            ('--no-lucid-circuit',),
            'lucid-circuit (kill-switch, external) = off: turned off by --no-lucid-circuit',
        ),
    ],
)
def test_a_start_logs_each_flag_once_with_the_options_block(quick_game, caplog, arguments, line):
    """One record: the options, then each state with its kind and effect, and why."""
    with command_line([*ENGINE_ARGUMENTS, *arguments]):
        engine = GoldenTraceEngine(game=quick_game)
    # What its build said (ai_link's INFO line) shows at whatever level the process was left
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        engine.start()

    mentioning = [record for record in caplog.records if LUCID_CIRCUIT in record.getMessage()]
    (record,) = mentioning
    lines = [text.strip() for text in record.getMessage().splitlines()]
    assert record.levelno == logging.CRITICAL
    assert lines[0] == 'Options for Quick Game (secrets redacted):'
    assert lines[-3:] == ['Feature flags:', 'font-downloads (kill-switch, external) = on', line]
    (option_line,) = [text for text in lines if text.startswith('lucid_circuit ')]
    assert option_line.endswith(f'= {not arguments}')


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_start_logs_its_own_engines_flags_not_a_later_ones(quick_game, caplog):
    """Two engines made in one context, the first started after the second was made."""
    with command_line([*ENGINE_ARGUMENTS, '--no-lucid-circuit']):
        first = GoldenTraceEngine(game=quick_game)
    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=FlaggedGame)
    caplog.clear()
    with caplog.at_level(logging.CRITICAL):
        first.start()

    (block,) = [text for text in caplog.messages if text.startswith('Options for')]
    assert block.splitlines()[-1].strip() == (
        'lucid-circuit (kill-switch, external) = off: turned off by --no-lucid-circuit'
    )


def test_the_state_lines_are_sorted_and_say_kind_effect_and_why():
    """On, off as asked and unavailable each read differently, each with its kind and effect."""
    flags = declare_flags(
        release('b', default=False, effect=FlagEffect.PRESENTATION),
        flag('a'),
        flag('c', unavailable=MISSING_PART),
        gameplay('d'),
    )

    assert flag_state_lines(flags=flags) == [
        'a (kill-switch, external) = on',
        'b (release, presentation) = off: off by default; --b turns it on',
        f'c (kill-switch, external) = off: {MISSING_PART}',
        'd (release, gameplay) = on',
    ]


# --- Expiry (guard 1 of plans/2026-12-19-feature-flags.md) ---


def expired_release_flags(*, flags: FlagDeclarations, today: date) -> list[str]:
    """Return each release flag still declared after the day it expires.

    Returns:
        ``NAME expired on DAY`` for each, by name.

    """
    return [
        f'{name} expired on {declared.expires}'
        for name, declared in sorted(flags.items())
        if declared.kind is FlagKind.RELEASE
        and declared.expires is not None
        and today > declared.expires
    ]


def test_no_release_flag_is_declared_after_it_expires():
    """The suite fails once the UTC date is past a release flag's expires (decision 6): remove it.

    Today is read as every date is (``clock.wall_clock_time``), which is UTC: ``expires`` is
    compared with the UTC date, the same on every machine and in CI, so the suite turns red when
    the UTC day after it begins (16:00 the same day in California). Extending ``expires`` is the
    other way out, as a reviewed change.
    """
    today = clock.wall_clock_time().date()

    assert expired_release_flags(flags=FEATURE_FLAGS, today=today) == []


@pytest.mark.parametrize(
    ('today', 'expired'),
    [
        (EXPIRES - timedelta(days=1), []),
        # Still declared on its last day
        (EXPIRES, []),
        (EXPIRES + timedelta(days=1), ['old expired on 2027-01-15']),
    ],
)
def test_a_planted_release_flag_fails_the_day_after_it_expires(today, expired):
    """The check reports a release flag from the day after it expires, and no kill switch."""
    flags = declare_flags(release('old'), flag('switch'))

    assert expired_release_flags(flags=flags, today=today) == expired


def test_no_flag_is_asked_in_a_context_left_alone():
    """The harness starts each test with nothing asked, as a fresh process would."""
    current_context().value(
        slot=feature_flags.FLAG_OPTIONS_SLOT
    ).answers = feature_flags.FlagAnswers(asked={'lucid_circuit': False}, recorded={})
    assert not flag_state(name=LUCID_CIRCUIT).value

    harness._reset_all_singleton_instances()

    assert dict(current_context().value(slot=feature_flags.FLAG_OPTIONS_SLOT).asked) == {}


# --- Gameplay flags in replays (Task 2 and guard 4 of plans/2026-12-19-feature-flags.md) ---

RULE = 'new-rule'
RULE_OPTION = 'new_rule'
LOOK = 'new-look'
LOOK_OPTION = 'new_look'
GONE = 'gone-rule'
GONE_OPTION = 'gone_rule'
# What a recording of each kind holds of a flag: True, False, or no value (made before it)
UNRECORDED = None


def catalog(*declarations: FeatureFlag, retired: dict[str, bool] | None = None) -> FlagCatalog:
    """A throwaway catalog of these declarations and retired gameplay flags.

    Returns:
        The catalog.

    """
    return declare_catalog(
        declared=MappingProxyType(declare_flags(*declarations)),
        retired=MappingProxyType(retired or {}),
    )


# A gameplay flag on by default, replayed off when a recording holds none, and a presentation flag
RULE_AND_LOOK = catalog(gameplay(RULE, default=True), release(LOOK, effect=FlagEffect.PRESENTATION))


@pytest.fixture
def plain_recording(engine_run_environment, tmp_path, quick_game):
    """A real recording of the quick game, holding no test flag.

    Returns:
        Its path.

    """
    del engine_run_environment
    recording = tmp_path / 'plain.jsonl.gz'
    with command_line([*ENGINE_ARGUMENTS, '--record-trace', str(recording)]):
        GoldenTraceEngine(game=quick_game).start()
    return recording


def recording_holding(plain: Path, values: dict[str, Any], name: str = 'held') -> Path:
    """A copy of a recording whose options hold these values (None: the option is not there).

    Returns:
        The copy's path.

    """
    copy = plain.with_name(f'{name}.jsonl.gz')
    shutil.copyfile(plain, copy)

    def hold(trace: dict[str, Any]) -> None:
        for option, value in values.items():
            trace['options'].pop(option, None)
            if value is not UNRECORDED:
                trace['options'][option] = value

    rewrite_recording(recording_path=copy, change=hold)
    return copy


def start_a_replay(
    *, recording: Path, game: type[Scene], arguments: tuple[str, ...], flag_catalog: FlagCatalog
) -> dict[str, Any]:
    """Start a replay in the current context as an engine does: its command line, then the replay.

    Returns:
        The replay's options.

    """
    # Every option the game has, as its engine parses them, then the throwaway flags' own
    with command_line([]):
        options = GameEngine.initialize_arguments(game)
    options.update(parsed(*arguments, flags=flag_catalog.declared))
    take_flag_options(options=options, flags=flag_catalog.declared)
    start_replay(path=recording, game_class=game, options=options, flag_catalog=flag_catalog)
    return options


def flag_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The replay's warnings about a typed gameplay flag.

    Returns:
        Their messages.

    """
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING and 'is overridden' in record.getMessage()
    ]


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', 'is overridden', count=None)
@pytest.mark.parametrize('recorded', [True, False])
@pytest.mark.parametrize('typed', [(), ('--new-rule',), ('--no-new-rule',)])
def test_a_replay_answers_the_recorded_gameplay_value_whatever_was_typed(
    plain_recording, quick_game, caplog, recorded, typed
):
    """RECORDED, in the options too; a typed opposite value is overridden with one WARNING."""
    recording = recording_holding(plain_recording, {RULE_OPTION: recorded})
    with EngineContext(name='replay').active(), caplog.at_level(logging.WARNING):
        options = start_a_replay(
            recording=recording, game=quick_game, arguments=typed, flag_catalog=RULE_AND_LOOK
        )
        answer = flag_state(name=RULE, flags=RULE_AND_LOOK.declared)

    assert answer == FlagState(
        flag_name=RULE,
        value=recorded,
        reason=FlagReason.RECORDED,
        reason_text='as the recording holds it',
    )
    assert options[RULE_OPTION] is recorded
    typed_value = None if not typed else typed[0] == '--new-rule'
    if typed_value is None or typed_value is recorded:
        assert flag_warnings(caplog) == []
    else:
        served = 'on' if recorded else 'off'
        assert flag_warnings(caplog) == [
            f'{typed[0]} is overridden: the gameplay flag replays {served}, as the recording says'
        ]


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', 'is overridden', count=None)
@pytest.mark.parametrize('value_when_unrecorded', [True, False])
@pytest.mark.parametrize('typed', [(), ('--new-rule',), ('--no-new-rule',)])
def test_a_recording_made_before_a_gameplay_flag_replays_its_value_when_unrecorded(
    plain_recording, quick_game, value_when_unrecorded, typed
):
    """Not the default, not the command line: the behavior before the flag existed."""
    flags = catalog(
        gameplay(
            RULE, default=not value_when_unrecorded, value_when_unrecorded=value_when_unrecorded
        )
    )
    with EngineContext(name='replay').active():
        options = start_a_replay(
            recording=plain_recording, game=quick_game, arguments=typed, flag_catalog=flags
        )
        answer = flag_state(name=RULE, flags=flags.declared)

    assert answer == FlagState(
        flag_name=RULE,
        value=value_when_unrecorded,
        reason=FlagReason.RECORDED,
        reason_text='the recording holds none: its value_when_unrecorded',
    )
    assert options[RULE_OPTION] is value_when_unrecorded


@pytest.mark.draws_frames
@pytest.mark.parametrize('recorded', [True, False])
def test_a_replay_keeps_its_own_flags_of_another_effect(plain_recording, quick_game, recorded):
    """A presentation flag is the viewer's: typed or default, whatever the recording holds."""
    recording = recording_holding(plain_recording, {LOOK_OPTION: recorded, RULE_OPTION: True})
    for typed, value, reason in (
        ((), True, FlagReason.DEFAULT),
        (('--no-new-look',), False, FlagReason.STATIC),
    ):
        with EngineContext(name='replay').active():
            start_a_replay(
                recording=recording, game=quick_game, arguments=typed, flag_catalog=RULE_AND_LOOK
            )
            answer = flag_state(name=LOOK, flags=RULE_AND_LOOK.declared)
        assert (answer.value, answer.reason) == (value, reason)


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', '--new-rule is overridden', count=2)
def test_a_restarted_replay_answers_the_recorded_value_again(plain_recording, quick_game):
    """A restart (the viewer stepped back) is a new engine with the same command line."""
    recording = recording_holding(plain_recording, {RULE_OPTION: False})
    with EngineContext(name='replay').active():
        for _ in range(2):
            start_a_replay(
                recording=recording,
                game=quick_game,
                arguments=('--new-rule',),
                flag_catalog=RULE_AND_LOOK,
            )
            answer = flag_state(name=RULE, flags=RULE_AND_LOOK.declared)
            assert (answer.value, answer.reason) == (False, FlagReason.RECORDED)


@pytest.mark.draws_frames
def test_a_live_engine_made_after_a_replay_answers_its_own_command_line(
    plain_recording, quick_game
):
    """Rule 5: the next engine in a context replaces the replay's served values whole."""
    recording = recording_holding(plain_recording, {RULE_OPTION: False})
    with EngineContext(name='replay').active():
        start_a_replay(
            recording=recording, game=quick_game, arguments=(), flag_catalog=RULE_AND_LOOK
        )
        take_flag_options(
            options=parsed(flags=RULE_AND_LOOK.declared), flags=RULE_AND_LOOK.declared
        )
        answer = flag_state(name=RULE, flags=RULE_AND_LOOK.declared)

    assert answer == on_by_default(RULE)


@pytest.mark.draws_frames
def test_a_gameplay_child_follows_its_recorded_parent(plain_recording, quick_game):
    """The parent's recorded off disables the child, whatever the child's recorded value."""
    flags = catalog(gameplay('parent-rule'), gameplay('child-rule', parent='parent-rule'))
    recording = recording_holding(plain_recording, {'parent_rule': False, 'child_rule': True})
    with EngineContext(name='replay').active():
        start_a_replay(recording=recording, game=quick_game, arguments=(), flag_catalog=flags)
        answer = flag_state(name='child-rule', flags=flags.declared)

    assert answer == disabled('child-rule', 'parent-rule is off: as the recording holds it')


@pytest.mark.draws_frames
@pytest.mark.parametrize('held', ['off', 0, 1, None, [True]])
def test_a_recorded_gameplay_value_that_is_not_a_bool_is_a_malformed_recording(
    plain_recording, quick_game, held
):
    """Refused as a malformed header (the engine exits UNUSABLE_INPUT), naming the flag."""
    recording = recording_holding(plain_recording, {RULE_OPTION: 'placeholder'})
    rewrite_recording(
        recording_path=recording, change=lambda trace: trace['options'].update({RULE_OPTION: held})
    )
    with EngineContext(name='replay').active(), pytest.raises(TraceFormatError) as refusal:
        start_a_replay(
            recording=recording, game=quick_game, arguments=(), flag_catalog=RULE_AND_LOOK
        )

    assert str(refusal.value) == (f'--{RULE}: the recording holds {held!r}, not True or False')


def test_a_malformed_value_changes_nothing_in_the_context():
    """Checked before any flag is served, so the answers stay as the command line asked."""
    flags = declare_flags(gameplay('a-rule'), gameplay('b-rule'))
    with EngineContext(name='replay').active():
        take_flag_options(options={'a_rule': False, 'b_rule': False}, flags=flags)
        options: dict[str, Any] = {}
        with pytest.raises(FlagOptionError):
            serve_recorded_gameplay_flags(
                options=options, recorded={'a_rule': True, 'b_rule': 'yes'}, flags=flags
            )
        answer = flag_state(name='a-rule', flags=flags)

    assert (answer.value, answer.reason) == (False, FlagReason.STATIC)
    assert options == {}


@pytest.mark.draws_frames
@pytest.mark.parametrize('kept', [True, False])
def test_a_recording_of_a_removed_gameplay_path_is_refused_naming_the_flag(
    plain_recording, quick_game, kept
):
    """Decision 3: the other value than the one kept would diverge, unexplained."""
    flags = catalog(retired={GONE: kept})
    recording = recording_holding(plain_recording, {GONE_OPTION: not kept})
    with EngineContext(name='replay').active(), pytest.raises(ReplayRefusedError) as refusal:
        start_a_replay(recording=recording, game=quick_game, arguments=(), flag_catalog=flags)

    assert str(refusal.value) == (
        f'it was recorded with the gameplay flag {GONE} {"off" if kept else "on"}, but that '
        f'flag was removed keeping its {"on" if kept else "off"} behavior, so it would diverge; '
        'refusing to replay it'
    )


@pytest.mark.draws_frames
@pytest.mark.parametrize('kept', [True, False])
@pytest.mark.parametrize('holds_it', [True, False])
def test_a_recording_of_a_removed_gameplay_flags_kept_value_replays(
    plain_recording, quick_game, kept, holds_it
):
    """The kept behavior is that value; the removed flag is no option of the replay."""
    flags = catalog(retired={GONE: kept})
    recording = recording_holding(plain_recording, {GONE_OPTION: kept if holds_it else None})
    with EngineContext(name='replay').active():
        options = start_a_replay(
            recording=recording, game=quick_game, arguments=(), flag_catalog=flags
        )

    assert GONE_OPTION not in options


@pytest.mark.draws_frames
@pytest.mark.parametrize('value', [True, False])
@pytest.mark.expected_log('WARNING', 'game.replay', 'options this game does not have (gone_rule)')
def test_the_real_table_retires_nothing_so_a_recording_holding_the_name_replays(
    mocker, plain_recording, quick_game, value
):
    """No flag is retired yet: the real table refuses nothing, and a real replay still matches.

    The name is then an option this build does not have, which the replay warns of once.
    """
    assert dict(RETIRED_GAMEPLAY_FLAGS) == {}
    recording = recording_holding(plain_recording, {GONE_OPTION: value})

    replay = replay_through_engine(mocker=mocker, scene_class=quick_game, path=recording)

    assert replay.exit_status == ExitCode.SUCCESS


def test_a_flag_both_declared_and_retired_is_refused():
    """It is one or the other: the real catalog was checked as the module was imported."""
    with pytest.raises(FeatureFlagDeclarationError, match="'a' is declared and retired at once"):
        catalog(flag('a'), retired={'a': True})
    assert FEATURE_FLAG_CATALOG.declared is FEATURE_FLAGS
    assert FEATURE_FLAG_CATALOG.retired is RETIRED_GAMEPLAY_FLAGS


def test_a_gameplay_flag_no_declaration_check_saw_has_no_value_to_serve():
    """A declaration made without ``declare_flags`` is still refused rather than served as None."""
    unchecked = FeatureFlag(
        name='rule',
        summary='the rule',
        default=True,
        kind=FlagKind.RELEASE,
        effect=FlagEffect.GAMEPLAY,
        removal=REMOVAL,
        created=CREATED,
        expires=EXPIRES,
    )

    with pytest.raises(FeatureFlagDeclarationError, match='without a value_when_unrecorded'):
        required_value_when_unrecorded(flag=unchecked)
    assert required_value_when_unrecorded(flag=gameplay('rule', value_when_unrecorded=True))


def test_the_state_lines_say_a_recorded_value_either_way():
    """A replayed gameplay flag's line says why it is on, as an off one always does."""
    flags = declare_flags(gameplay('on-rule'), gameplay('off-rule'), flag('a'))
    with EngineContext(name='replay').active():
        take_flag_options(options={}, flags=flags)
        serve_recorded_gameplay_flags(options={}, recorded={'on_rule': True}, flags=flags)
        lines = flag_state_lines(flags=flags)

    assert lines == [
        'a (kill-switch, external) = on',
        'off-rule (release, gameplay) = off: the recording holds none: its value_when_unrecorded',
        'on-rule (release, gameplay) = on: as the recording holds it',
    ]


# Guard 4: every gameplay flag is served back. A property over every declared gameplay flag (a
# new one is covered by declaring it), with throwaway ones so it never runs over nothing
GUARD_FLAGS = (
    gameplay('guard-on', default=True, value_when_unrecorded=False),
    gameplay('guard-off', default=False, value_when_unrecorded=True),
)


def gameplay_flags_to_guard(*, flags: FlagDeclarations) -> list[FeatureFlag]:
    """Every gameplay flag of these declarations, then the throwaway ones.

    Returns:
        The flags.

    """
    declared = [declared for declared in flags.values() if declared.effect is FlagEffect.GAMEPLAY]
    return [*declared, *GUARD_FLAGS]


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', 'is overridden', count=None)
def test_every_gameplay_flag_is_served_back_whatever_the_command_line_says(
    plain_recording, quick_game
):
    """Guard 4: each value recorded replays as recorded, and none replays value_when_unrecorded."""
    guarded = gameplay_flags_to_guard(flags=FEATURE_FLAGS)
    flags = declare_catalog(
        declared=MappingProxyType({
            **FEATURE_FLAGS,
            **declare_flags(*(flag for flag in guarded if flag.name not in FEATURE_FLAGS)),
        }),
        retired=RETIRED_GAMEPLAY_FLAGS,
    )
    wrong: list[str] = []
    for guarded_flag in guarded:
        option = option_name(flag_name=guarded_flag.name)
        for recorded in (True, False, UNRECORDED):
            recording = recording_holding(
                plain_recording, {option: recorded}, name=f'{option}-{recorded}'
            )
            expected = guarded_flag.value_when_unrecorded if recorded is None else recorded
            for typed in ((), (f'--{guarded_flag.name}',), (f'--no-{guarded_flag.name}',)):
                with EngineContext(name='guard').active():
                    start_a_replay(
                        recording=recording, game=quick_game, arguments=typed, flag_catalog=flags
                    )
                    answer = flag_state(name=guarded_flag.name, flags=flags.declared)
                if (answer.value, answer.reason) != (expected, FlagReason.RECORDED):
                    wrong.append(f'{guarded_flag.name} recorded {recorded} typed {typed}: {answer}')

    assert wrong == []


@pytest.mark.draws_frames
def test_a_replays_start_logs_its_flags_as_served_back(mocker, plain_recording, quick_game):
    """The engine reads the state lines again once the replay served its gameplay flags."""
    calls: list[str] = []
    real_start_replay = game_engine.start_replay
    real_state_lines = game_engine.flag_state_lines

    def started(**arguments: Any) -> Any:
        calls.append('start_replay')
        return real_start_replay(**arguments)

    def read() -> list[str]:
        calls.append('flag_state_lines')
        return real_state_lines()

    mocker.patch.object(game_engine, 'start_replay', side_effect=started)
    mocker.patch.object(game_engine, 'flag_state_lines', side_effect=read)

    replay = replay_through_engine(mocker=mocker, scene_class=quick_game, path=plain_recording)

    assert replay.exit_status == ExitCode.SUCCESS
    assert calls == ['flag_state_lines', 'start_replay', 'flag_state_lines']


@pytest.mark.parametrize(('kept', 'held'), [(True, 1), (False, 0), (True, 'true'), (False, None)])
def test_a_removed_flags_value_that_is_not_its_kept_bool_is_refused(kept, held):
    """A number or text is not the kept true or false, though Python may compare them equal."""
    refusal = feature_flags.retired_gameplay_flag_refusal(
        recorded={GONE_OPTION: held}, retired={GONE: kept}
    )

    assert refusal is not None
    assert GONE in refusal


# --- A failed engine leaves the context's whole flag state (rule 5; review I1) ---

SERVED_EARLIER = declare_flags(gameplay(RULE, default=True))


def serve_an_earlier_replays_values() -> list[str]:
    """Stand for an earlier replay engine in the context: it served RULE off.

    Returns:
        The context's state lines then, the throwaway flag's and every declared flag's.

    """
    take_flag_options(options={'lucid_circuit': False}, flags=FEATURE_FLAGS)
    serve_recorded_gameplay_flags(options={}, recorded={RULE_OPTION: False}, flags=SERVED_EARLIER)
    return every_state_line()


def every_state_line() -> list[str]:
    """The context's state lines: every declared flag's, then the throwaway gameplay flag's.

    Returns:
        The lines.

    """
    return [*flag_state_lines(), *flag_state_lines(flags=SERVED_EARLIER)]


@pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot replay')
@pytest.mark.usefixtures('engine_run_environment')
def test_an_engine_that_fails_to_build_leaves_an_earlier_replays_served_values(tmp_path):
    """Every flag answers as before the failed engine, a served gameplay value included."""
    before = serve_an_earlier_replays_values()
    assert flag_state(name=RULE, flags=SERVED_EARLIER).reason is FlagReason.RECORDED

    with (
        command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(tmp_path / 'missing.jsonl.gz')]),
        pytest.raises(SystemExit),
    ):
        GoldenTraceEngine(game=FlaggedGame)

    assert every_state_line() == before


@pytest.mark.draws_frames
@pytest.mark.expected_log('ERROR', 'game.engine', 'Cannot write --replay-digest')
def test_a_replay_that_fails_after_its_start_leaves_the_earlier_values(
    plain_recording, quick_game, tmp_path
):
    """A replay that served its values, then refused, leaves none of them behind."""
    before = serve_an_earlier_replays_values()

    with (
        command_line([
            *ENGINE_ARGUMENTS,
            '--replay-trace',
            str(plain_recording),
            # A directory: refused after start_replay put the recording's values in place
            '--replay-digest',
            str(tmp_path),
        ]),
        pytest.raises(SystemExit) as exit_information,
    ):
        GoldenTraceEngine(game=quick_game)

    assert exit_information.value.code == ExitCode.CANNOT_WRITE_OUTPUT
    assert every_state_line() == before


@pytest.mark.parametrize(
    ('declared', 'retired', 'said'),
    [
        ({'b': flag('a')}, {}, "'a' is declared under another name, 'b'"),
        ({}, {'Gone': True}, "Retired gameplay flag 'Gone' is not a flag name"),
        ({}, {'no-rule': True}, "Retired gameplay flag 'no-rule' is not a flag name"),
        ({}, {'gone': 1}, "Retired gameplay flag 'gone' keeps 1, not True or False"),
    ],
)
def test_a_wrong_catalog_is_refused_in_its_own_words(declared, retired, said):
    """As ``declare_flags`` refuses a declaration: the declaration error itself, never wrapped."""
    with pytest.raises(FeatureFlagDeclarationError) as refusal:
        declare_catalog(declared=MappingProxyType(declared), retired=MappingProxyType(retired))

    assert said in str(refusal.value)


@pytest.mark.parametrize(
    ('held', 'said'), [('false', "as 'false'"), (0, 'as 0'), (None, 'as None')]
)
def test_a_removed_flags_value_that_is_not_a_bool_is_named_as_held(held, said):
    """Only a bool reads as on or off: ``'false'`` is not reported as on."""
    refusal = feature_flags.retired_gameplay_flag_refusal(
        recorded={GONE_OPTION: held}, retired={GONE: True}
    )

    assert refusal is not None
    assert refusal.startswith(f'it was recorded with the gameplay flag {GONE} {said}, but')


@pytest.mark.draws_frames
def test_a_malformed_gameplay_value_is_refused_before_anything_changes(
    plain_recording, quick_game, mocker
):
    """Neither the options, the flags nor the fonts are touched: refused with the retired check."""
    recording = recording_holding(plain_recording, {RULE_OPTION: 'yes'})
    pinned = mocker.spy(driver, 'pin_recorded_fonts')
    with command_line([]):
        options = GameEngine.initialize_arguments(quick_game)
    with EngineContext(name='replay').active():
        take_flag_options(options=options, flags=RULE_AND_LOOK.declared)
        answers = current_context().value(slot=feature_flags.FLAG_OPTIONS_SLOT).answers
        before = dict(options)
        with pytest.raises(TraceFormatError, match="--new-rule: the recording holds 'yes'"):
            start_replay(
                path=recording, game_class=quick_game, options=options, flag_catalog=RULE_AND_LOOK
            )
        assert current_context().value(slot=feature_flags.FLAG_OPTIONS_SLOT).answers is answers

    assert options == before
    pinned.assert_not_called()


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', 'options this game does not have (newer_rule)')
def test_an_option_from_another_build_is_warned_of_once(plain_recording, quick_game):
    """A gameplay flag declared by a newer build is no option here: one WARNING names it."""
    recording = recording_holding(plain_recording, {'newer_rule': True})
    with EngineContext(name='replay').active():
        options = start_a_replay(
            recording=recording, game=quick_game, arguments=(), flag_catalog=RULE_AND_LOOK
        )

    assert options['newer_rule'] is True


class VersionedQuickGame(FlaggedGame):
    """A game that quits on its first frame, with a ``-v/--version`` as our games have."""

    NAME = 'Versioned Quick Game'

    @classmethod
    def args(cls, parser):
        """Print the version and exit, storing no value (argparse's version action)."""
        parser.add_argument('-v', '--version', action='version', version=f'{cls.NAME} 1.0')

    def dt_tick(self, dt):
        """Quit on the first frame."""
        super().dt_tick(dt)
        self.scene_manager.quit()


@pytest.fixture
def versioned_quick_game():
    """The versioned quick game.

    Returns:
        Its scene class.

    """
    return VersionedQuickGame


@pytest.fixture
def versioned_recording(engine_run_environment, tmp_path, versioned_quick_game):
    """A real recording of the versioned quick game, as an older build wrote it.

    That build's ``--version`` stored a value nothing read (BUGS.md #178, item 25, fixed by making
    it argparse's version action), so its options hold ``'version': False``; argparse's ``--help``
    is held too, as one more option that stores no value.

    Returns:
        Its path.

    """
    del engine_run_environment
    recording = tmp_path / 'versioned.jsonl.gz'
    with command_line([*ENGINE_ARGUMENTS, '--record-trace', str(recording)]):
        GoldenTraceEngine(game=versioned_quick_game).start()
    return recording_holding(recording, {'version': False, 'help': False}, name='older-build')


@pytest.mark.draws_frames
def test_a_recorded_option_this_game_has_but_stores_no_value_is_not_warned_of(
    versioned_recording, versioned_quick_game
):
    """``--version`` and ``--help`` are this game's options: they store nothing, so replay nothing.

    Paddle Slap's and Brave Adventurer's goldens and Paddle Slap's demo hold ``'version': False``
    (recorded before ``--version`` became argparse's version action), and the run's parsed options
    never hold it: the option is known by the game's parser, not by a parsed value.
    """
    with EngineContext(name='replay').active():
        start_a_replay(
            recording=versioned_recording,
            game=versioned_quick_game,
            arguments=(),
            flag_catalog=RULE_AND_LOOK,
        )


@pytest.mark.draws_frames
@pytest.mark.expected_log('WARNING', 'game.replay', 'options this game does not have (newer_rule)')
def test_only_an_option_the_game_does_not_have_is_warned_of(
    versioned_recording, versioned_quick_game
):
    """Beside options that store no value, an unknown gameplay option is still named, alone."""
    recording = recording_holding(versioned_recording, {'newer_rule': True}, name='newer')
    with EngineContext(name='replay').active():
        start_a_replay(
            recording=recording, game=versioned_quick_game, arguments=(), flag_catalog=RULE_AND_LOOK
        )


@pytest.mark.draws_frames
def test_a_recording_of_this_build_warns_of_no_option(plain_recording, quick_game):
    """Every option a recording of this game holds is one it has, or the run's own."""
    with EngineContext(name='replay').active():
        start_a_replay(
            recording=plain_recording, game=quick_game, arguments=(), flag_catalog=RULE_AND_LOOK
        )
