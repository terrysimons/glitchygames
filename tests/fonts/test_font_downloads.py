"""Tests for glitchygames/fonts/downloads.py: the one gate every font download asks."""

import re
import sys
import types
from typing import TYPE_CHECKING, Any, cast

import pytest

from glitchygames.browser_platform import BROWSER_PLATFORM
from glitchygames.engine.game_engine import CURRENT_ENGINE_SLOT
from glitchygames.engine_context import EngineContext, current_context
from glitchygames.feature_flags import (
    FEATURE_FLAGS,
    FONT_DOWNLOADS,
    HEADLESS_OFF_REASON,
    REPLAY_OFF_REASON,
    FlagEffect,
    FlagKind,
    flag_state,
    take_flag_options,
)
from glitchygames.fonts.downloads import (
    FONT_DOWNLOADS_VARIABLE,
    FontDownloadsDisabledError,
    FontDownloadsVariableError,
    reason_font_downloads_are_off,
    reason_the_variable_forbids_font_downloads,
)
from glitchygames.sources import NoSourcesLifecycle, pop_scoped_sources, push_scoped_sources

if TYPE_CHECKING:
    from collections.abc import Mapping

    from glitchygames.engine.game_engine import GameEngine
    from glitchygames.sources import EngineSources

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

BROWSER = BROWSER_PLATFORM


def run_engine_with(*, options: Mapping[str, Any], replaying: bool = False) -> None:
    """Make the current engine context's engine a stand-in with these options.

    Only ``options`` and ``replay_sources`` are read by the gate.
    """
    stand_in_engine = cast(
        'GameEngine',
        types.SimpleNamespace(options=options, replay_sources=object() if replaying else None),
    )
    current_context().value(slot=CURRENT_ENGINE_SLOT).engine = stand_in_engine


@pytest.fixture
def downloads_allowed(monkeypatch: pytest.MonkeyPatch):
    """Run in a fresh engine context whose engine asks for nothing special, variable unset."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE, raising=False)
    with EngineContext(name='font downloads').active():
        run_engine_with(options={'headless': False})
        yield


def test_the_variable_is_named_as_decided():
    """The name is part of the product surface (documented, set by the harness)."""
    assert FONT_DOWNLOADS_VARIABLE == 'GLITCHYGAMES_FONT_DOWNLOADS'


def test_the_flag_is_declared_on_by_default_and_local_to_the_run():
    """``--font-downloads`` / ``--no-font-downloads``, as the owner decided.

    Local to the run: its effect is external (a kill switch for a feature reaching the network),
    and only a gameplay flag's value is ever taken from a recording.
    """
    declared = FEATURE_FLAGS[FONT_DOWNLOADS]

    assert (declared.default, declared.parent) == (True, None)
    assert (declared.kind, declared.effect) == (FlagKind.KILL_SWITCH, FlagEffect.EXTERNAL)


def test_the_flag_is_available_in_the_browser_and_follows_what_was_asked(
    monkeypatch, downloads_allowed
):
    """Task 17: the browser downloads its fonts too, so the flag is what the run asked there."""
    monkeypatch.setattr(sys, 'platform', BROWSER)

    take_flag_options(options={'font_downloads': True})
    assert flag_state(name=FONT_DOWNLOADS).value
    take_flag_options(options={'font_downloads': False})
    assert not flag_state(name=FONT_DOWNLOADS).value
    assert 'browser' not in flag_state(name=FONT_DOWNLOADS).reason_text


def test_the_browser_leaves_the_download_gate_open_in_a_running_engine(
    monkeypatch, downloads_allowed
):
    """The gate itself, not only the flag: a browser run may download (decision 11)."""
    monkeypatch.setattr(sys, 'platform', BROWSER)

    assert reason_font_downloads_are_off() is None


def test_with_no_reason_downloads_are_on(downloads_allowed):
    """Nothing says no: None."""
    assert reason_font_downloads_are_off() is None


def test_the_variable_never_turns_downloads_off_whatever_was_asked(monkeypatch, downloads_allowed):
    """``never`` wins over a flag that is on."""
    monkeypatch.setenv(FONT_DOWNLOADS_VARIABLE, 'never')
    take_flag_options(options={'font_downloads': True})

    reason = reason_font_downloads_are_off()

    assert reason is not None
    assert FONT_DOWNLOADS_VARIABLE in reason
    assert reason == reason_the_variable_forbids_font_downloads()


def test_a_replay_turns_downloads_off(downloads_allowed):
    """Never in a replay."""
    run_engine_with(options={'headless': False}, replaying=True)

    assert reason_font_downloads_are_off() == REPLAY_OFF_REASON


def test_playback_inside_a_live_run_counts_as_a_replay(downloads_allowed):
    """Scoped sources mean a playback scope serves the frame."""
    scoped = types.SimpleNamespace(lifecycle=NoSourcesLifecycle())
    push_scoped_sources(sources=cast('EngineSources', scoped))
    try:
        assert reason_font_downloads_are_off() == REPLAY_OFF_REASON
    finally:
        pop_scoped_sources()


def test_headless_turns_downloads_off(downloads_allowed):
    """Never with ``--headless``."""
    run_engine_with(options={'headless': True})

    assert reason_font_downloads_are_off() == HEADLESS_OFF_REASON


def test_the_flag_turns_downloads_off_with_its_reason(downloads_allowed):
    """``--no-font-downloads``."""
    take_flag_options(options={'font_downloads': False})

    assert reason_font_downloads_are_off() == 'turned off by --no-font-downloads'


def test_each_reason_comes_in_its_order(monkeypatch, downloads_allowed):
    """Variable, then replay, then headless, then the flag: one answer per run."""
    monkeypatch.setenv(FONT_DOWNLOADS_VARIABLE, 'never')
    take_flag_options(options={'font_downloads': False})
    run_engine_with(options={'headless': True}, replaying=True)
    variable_reason = reason_the_variable_forbids_font_downloads()
    reasons = [reason_font_downloads_are_off()]
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE)
    reasons.append(reason_font_downloads_are_off())
    run_engine_with(options={'headless': True})
    reasons.append(reason_font_downloads_are_off())
    run_engine_with(options={'headless': False})
    reasons.append(reason_font_downloads_are_off())

    assert reasons == [
        variable_reason,
        REPLAY_OFF_REASON,
        HEADLESS_OFF_REASON,
        'turned off by --no-font-downloads',
    ]


def test_with_no_engine_there_is_no_run_to_ask_so_downloads_are_off(monkeypatch):
    """Fails closed (rule 3 of feature_flags.py)."""
    monkeypatch.delenv(FONT_DOWNLOADS_VARIABLE, raising=False)
    with EngineContext(name='no engine').active():
        assert reason_font_downloads_are_off() == 'no game engine is running'


@pytest.mark.parametrize('value', ['', 'Never', 'always', '0', 'no', ' never'])
def test_any_other_value_is_refused_at_read_time(monkeypatch, downloads_allowed, value):
    """A typo must not leave downloads on by accident."""
    monkeypatch.setenv(FONT_DOWNLOADS_VARIABLE, value)

    with pytest.raises(FontDownloadsVariableError, match=FONT_DOWNLOADS_VARIABLE):
        reason_font_downloads_are_off()
    with pytest.raises(FontDownloadsVariableError, match=re.escape(repr(value))):
        reason_the_variable_forbids_font_downloads()


def test_the_variable_is_read_at_call_time(monkeypatch, downloads_allowed):
    """Set after import, it still answers."""
    assert reason_the_variable_forbids_font_downloads() is None
    monkeypatch.setenv(FONT_DOWNLOADS_VARIABLE, 'never')
    assert reason_the_variable_forbids_font_downloads() is not None


def test_the_disabled_error_is_a_runtime_error_a_caller_can_name():
    """Task 5's client raises it when the variable is ``never``."""
    assert issubclass(FontDownloadsDisabledError, RuntimeError)
