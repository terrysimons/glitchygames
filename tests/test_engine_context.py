"""The engine context (glitchygames.engine_context): the state one running game owns.

Every test runs in the default context and switches only inside ``with context.active():``;
the harness fails a test that leaves another context current (tests/harness.py).
"""

from __future__ import annotations

import ast
import asyncio
import collections
import contextvars
import hashlib
import importlib.util
import random
import re
import sys
import tempfile
import threading
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast, override

import numpy as np
import pygame
import pygame.freetype
import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames.audio.engine import (
    AudioEngine,
    default_channel_partition,
    discard_audio_engine,
    existing_audio_engine,
    install_audio_engine,
)
from glitchygames.audio.live import live_streams_holding_chunks
from glitchygames.audio.route import AUDIO_ROUTE_SLOT, is_audible, set_audible
from glitchygames.audio.voices import (
    INNER_CHANNELS_SLOT,
    ChannelPartition,
    heard_set_start,
    inner_context_partition,
    release_inner_context_channels,
    reserve_inner_game_channels,
    take_heard_set,
)
from glitchygames.audio.waves import Wave, current_wave_registry
from glitchygames.backgrounds import (
    DEFAULT_BACKGROUND_PATTERN,
    BackgroundPattern,
    active_default_background_pattern,
    set_active_default_background_pattern,
)
from glitchygames.checks import required
from glitchygames.engine.game_engine import (
    CURRENT_ENGINE_SLOT,
    NoRunningEngineError,
    current_engine,
)
from glitchygames.engine_context import (
    DEFAULT_CONTEXT_NAME,
    ContextSlot,
    DuplicateContextSlotError,
    EngineContext,
    capture_dict_items,
    capture_list_items,
    capture_nothing_in_place,
    capture_set_items,
    current_context,
    declared_context_slots,
    default_context,
)
from glitchygames.events import (
    KeyEvent,
    MouseMotionEvent,
    ResourceManager,
    unhandled_event,
)
from glitchygames.events.base import UNHANDLED_EVENT_TYPES_SLOT
from glitchygames.feature_flags import (
    FEATURE_FLAGS,
    FLAG_OPTIONS_SLOT,
    FeatureFlag,
    FlagEffect,
    FlagKind,
    FlagReason,
    declare_flags,
    flag_state,
    serve_recorded_gameplay_flags,
    take_flag_options,
)
from glitchygames.fonts import FontManager, GameFont, resolver
from glitchygames.fonts.catalog import FontEntry, FontFile, FontsourceSource, engine_catalog
from glitchygames.fonts.fallback import FALLBACK_ANSWERS_SLOT, fallback_path
from glitchygames.fonts.font_manager import (
    FONT_OPTIONS_SLOT,
    INK_EXTENTS_SLOT,
    RESOLVED_FONT_PATHS_SLOT,
    SYSTEM_FONT_FALLBACKS_SLOT,
    bundled_font_path,
    ink_extent_key,
    ink_extent_with_shaped_lines,
)
from glitchygames.fonts.resolver import (
    PINNED_FONTS_SLOT,
    UNREADABLE_GAME_CATALOGS_SLOT,
    FontRecord,
    catalog_faces,
    pin_fonts,
    resolve_font_file,
)
from glitchygames.fonts.shaping import SHAPED_FONTS_SLOT, shaped_font
from glitchygames.game_frames import game_frame_clock
from glitchygames.hit_test_rects import HIT_TEST_RECTS_SLOT, hits, note_rect_replaced
from glitchygames.input.devices import JOYSTICK_COUNT_CALL, EnumerationAnswer
from glitchygames.input.state import IDLE_INPUT, current_input, set_current_input
from glitchygames.lighting.ambient import ambient_declarations, set_ambient
from glitchygames.lighting.lights import AmbientLight
from glitchygames.lighting.materials import glow_declarations, set_emissive
from glitchygames.live_sources import LiveSources
from glitchygames.performance import AdaptiveClamping
from glitchygames.pixel_snap import (
    PixelSnapMode,
    active_default_snap_mode,
    set_active_default_snap_mode,
)
from glitchygames.randomness import (
    NUMPY_STREAM_KIND,
    RANDOM_STREAM_KIND,
    engine_random_seed,
    numpy_stream,
    random_stream,
    reset_streams,
    seed_engine_random,
    stream_seed,
)
from glitchygames.recording import (
    PRIVATE_EVENT_QUEUE_SLOT,
    live_game_code_running,
    private_event_queue,
    reset_internal_post_tracking,
    set_live_game_code_running,
    start_tracking_internal_posts,
)
from glitchygames.render_target import (
    RENDER_TARGET_SLOT,
    hosted_start_requested,
    render_target,
    request_hosted_start,
    set_render_target,
)
from glitchygames.scenes import SceneManager
from glitchygames.sources import (
    SourcesAlreadyRunningError,
    active_sources,
    advance_frame_clock,
    discard_scope_posts,
    frame_clock_seconds,
    has_scoped_sources,
    install_sources,
    mark_frames_started,
    notify_device_answer,
    notify_save_store_opened,
    observe_device_answers,
    observe_save_store_openings,
    pending_redelivered_events,
    pop_scoped_sources,
    push_scoped_sources,
    redeliver_events,
    reset_sources,
    stop_observing_device_answers,
    stop_observing_save_store_openings,
    without_discarded_scope_posts,
)
from glitchygames.sprites import AnimatedSprite, Singleton, Sprite
from glitchygames.sprites.bitmappy_sprite import SINGLETONS_SLOT
from glitchygames.sprites.disk_cache import (
    SPRITE_CACHE_ROOT_VARIABLE,
    SPRITE_DISK_LAYERS_SLOT,
    SPRITE_WRITE_OBSERVERS_SLOT,
    current_layers,
    observe_sprite_writes,
)
from glitchygames.sprites.sprite import SPRITE_COUNTERS_SLOT, SpriteCounters
from glitchygames.state import MemorySaveManager, SaveManager, open_saves
from glitchygames.ui.input_settings import (
    INPUT_SETTINGS_SLOT,
    gain_input_focus,
    holds_input_focus,
    release_every_input_focus,
    set_text_input,
    text_input_is_on,
)
from tests import harness
from tests.ast_scanning import PROJECT_ROOT
from tests.engine_source import ENGINE_DIRECTORY
from tests.input.test_input_state import snapshot_with
from tests.sprites.running_engine_double import run_engine_double

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from glitchygames.engine import GameEngine
    from glitchygames.input.devices import DeviceDescriptor, MidiPortDescriptor

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# A slot of this test module's own (declared once, as the module is imported, like every slot)
COUNTER_SLOT_NAME = 'tests.engine_context.counter'
COUNTER_SLOT: ContextSlot[list[int]] = ContextSlot(
    name=COUNTER_SLOT_NAME, factory=list, capture=capture_list_items
)
# Two more, for a restore that raises between others (restore_slots)
SECOND_COUNTER_SLOT: ContextSlot[list[int]] = ContextSlot(
    name='tests.engine_context.second_counter', factory=list, capture=capture_list_items
)
THIRD_COUNTER_SLOT: ContextSlot[list[int]] = ContextSlot(
    name='tests.engine_context.third_counter', factory=list, capture=capture_list_items
)

# The functions that read an engine context (rule 2 of glitchygames.engine_context)
CONTEXT_READERS = frozenset({'current_context', 'default_context'})
# The EngineContext methods that read a slot's value (called with slot=...)
SLOT_READERS = frozenset({'value', 'reset_value'})

# A module that reads a context as it is imported: at module level (line 3), in a default
# argument (line 5) and in a class body (line 9); the read in the function body (line 6) is fine
PLANTED_IMPORT_TIME_READS = """\
from glitchygames.engine_context import current_context

STATE = current_context()

def later(default=current_context()):
    return current_context()

class Holder:
    held = current_context()
"""

# The harness's leak check (tests/harness.py) and the autouse fixtures that need not be torn
# down after it, each with its reason: every other autouse fixture resets or restores engine
# state, so the leak check requests it and pytest tears the leak check down first
LEAK_CHECK_FIXTURE_NAME = 'every_test_ends_in_the_default_engine_context'
PROCESS_STATE_AUTOUSE_FIXTURES = {
    'restore_signal_handlers': 'signal handlers are one per process, never per context',
    'restore_gil_switch_interval': 'the GIL switch interval is one per process',
    'ensure_pygame_graceful_quit': 'pygame, the display and the mixer are one per process',
    'inner_runs_keep_their_order': (
        'PYTEST_ADDOPTS is the process environment, read by inner runs, and pytester '
        'is a library class, not a context'
    ),
    'faulthandler_stays_on': 'faulthandler is one per process',
    'front_end_probe_is_warm': 'the font front-end probe is one answer per process (R9)',
    'no_child_process_left_running': 'child processes belong to the process, never a context',
}


class SwitchedAwayError(RuntimeError):
    """Raised inside a switch, to see the switch unwind."""


@pytest.fixture(autouse=True)
def fresh_default_counter():
    """Start and end each test with an empty counter in the default context."""
    default_context().reset_value(slot=COUNTER_SLOT)
    yield
    default_context().reset_value(slot=COUNTER_SLOT)


def switch_and_raise(*, context: EngineContext) -> None:
    """Switch to ``context`` and raise inside the switch.

    Args:
        context: The context switched to.

    Raises:
        SwitchedAwayError: Always, from inside the switch.

    """
    with context.active():
        raise SwitchedAwayError


def calls_run_at_import(node: ast.AST) -> Iterator[ast.Call]:
    """Yield every call evaluated as a module is imported (not in a function or lambda body).

    Module and class bodies run at import; so do decorators and default arguments.

    Args:
        node: The node to search (a whole module, at the top).

    Yields:
        Each call, in source order.

    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        evaluated_at_definition: list[ast.expr] = [
            *node.args.defaults,
            *(default for default in node.args.kw_defaults if default is not None),
        ]
        if not isinstance(node, ast.Lambda):
            evaluated_at_definition.extend(node.decorator_list)
        for expression in evaluated_at_definition:
            yield from calls_run_at_import(expression)
        return
    if isinstance(node, ast.Call):
        yield node
    for child in ast.iter_child_nodes(node):
        yield from calls_run_at_import(child)


def called_name(call: ast.Call) -> str | None:
    """Return the name a call calls (``f()`` -> ``f``, ``a.b.f()`` -> ``f``), else None.

    Args:
        call: The call.

    Returns:
        The name, or None for a call of anything else (a subscript, a call's result).

    """
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def import_time_context_reads(*, source_path: Path) -> list[str]:
    """Return ``'<line>: <name>'`` for each engine-context read run as the file is imported.

    Literal reads only: a call of a context reader by its own name. A module-level call of a
    helper that reads a slot, or a reader imported under another name, is not seen.

    Args:
        source_path: A Python file.

    Returns:
        The reads, by line.

    """
    tree = ast.parse(source_path.read_text(encoding='utf-8'))
    reads: list[tuple[int, str]] = []
    for call in calls_run_at_import(tree):
        name = called_name(call)
        reads_a_slot = name in SLOT_READERS and any(
            keyword.arg == 'slot' for keyword in call.keywords
        )
        if name is not None and (name in CONTEXT_READERS or reads_a_slot):
            reads.append((call.lineno, name))
    return [f'{line}: {name}' for line, name in sorted(reads)]


def is_autouse_fixture(function: ast.FunctionDef) -> bool:
    """Return whether a function is decorated ``@pytest.fixture(autouse=True)``.

    Args:
        function: The function.

    Returns:
        True for an autouse fixture.

    """
    return any(
        isinstance(decorator, ast.Call)
        and called_name(decorator) == 'fixture'
        and any(
            keyword.arg == 'autouse'
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in decorator.keywords
        )
        for decorator in function.decorator_list
    )


def test_the_harness_leak_check_is_torn_down_before_every_engine_state_reset():
    """The leak check requests each engine-state reset, so it is caught before they reset.

    pytest orders a plugin's autouse fixtures of one scope by name, not by definition, so only a
    request puts the leak check's teardown first. A new autouse fixture must be requested by it
    or listed in PROCESS_STATE_AUTOUSE_FIXTURES with its reason.
    """
    tree = ast.parse((PROJECT_ROOT / 'tests' / 'harness.py').read_text(encoding='utf-8'))
    fixtures = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and any(
            called_name(decorator) == 'fixture'
            if isinstance(decorator, ast.Call)
            else isinstance(decorator, ast.Attribute) and decorator.attr == 'fixture'
            for decorator in node.decorator_list
        )
    }
    autouse_fixtures = {name for name, node in fixtures.items() if is_autouse_fixture(node)}
    # Everything the leak check requests, directly or through the fixtures it requests
    requested: set[str] = set()
    pending = [LEAK_CHECK_FIXTURE_NAME]
    while pending:
        for argument in fixtures[pending.pop()].args.args:
            if argument.arg in fixtures and argument.arg not in requested:
                requested.add(argument.arg)
                pending.append(argument.arg)

    engine_state_fixtures = (
        autouse_fixtures - {LEAK_CHECK_FIXTURE_NAME} - set(PROCESS_STATE_AUTOUSE_FIXTURES)
    )

    assert set(PROCESS_STATE_AUTOUSE_FIXTURES) <= autouse_fixtures
    assert engine_state_fixtures
    assert requested & autouse_fixtures == engine_state_fixtures


# The fixtures that only group the engine-state resets for the leak check (tests/harness.py)
GROUPING_FIXTURE_NAMES = (
    'per_context_state_resets',
    'per_context_object_resets',
    'engine_service_resets',
)


def _repository_plugin_paths() -> list[Path]:
    """Return the file of each pytest plugin the root conftest loads from this repository.

    Returns:
        The paths (pytester and other installed plugins are left out).

    """
    tree = ast.parse((PROJECT_ROOT / 'conftest.py').read_text(encoding='utf-8'))
    plugin_names = [
        element.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == 'pytest_plugins'
            for target in node.targets
        )
        and isinstance(node.value, ast.List)
        for element in node.value.elts
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    ]
    paths: list[Path] = []
    for plugin_name in plugin_names:
        spec = importlib.util.find_spec(plugin_name)
        if spec is None or spec.origin is None:
            continue
        origin = Path(spec.origin).resolve()
        if origin.is_relative_to(PROJECT_ROOT.resolve()):
            paths.append(origin)
    return paths


def test_only_the_harness_defines_autouse_fixtures():
    """No plugin but tests/harness.py defines an autouse fixture (BUGS.md #228 item 4).

    The leak-check guard reads tests/harness.py alone, so it would not see one elsewhere.
    """
    plugin_paths = _repository_plugin_paths()
    other_autouse_fixtures = {
        f'{path.relative_to(PROJECT_ROOT.resolve())}:{node.name}'
        for path in plugin_paths
        if path.name != 'harness.py'
        for node in ast.parse(path.read_text(encoding='utf-8')).body
        if isinstance(node, ast.FunctionDef) and is_autouse_fixture(node)
    }

    assert any(path.name == 'harness.py' for path in plugin_paths)
    assert other_autouse_fixtures == set()


def test_the_grouping_fixtures_only_group():
    """The grouping fixtures hold only their docstrings (BUGS.md #228 item 5).

    Any reset they did would run outside the order the leak check sets.
    """
    tree = ast.parse((PROJECT_ROOT / 'tests' / 'harness.py').read_text(encoding='utf-8'))
    grouping_bodies = {
        node.name: node.body
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in GROUPING_FIXTURE_NAMES
    }

    assert set(grouping_bodies) == set(GROUPING_FIXTURE_NAMES)
    for name, body in grouping_bodies.items():
        assert len(body) == 1, f'{name} does more than group its fixtures'
        assert isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant), name


def test_the_default_context_is_current_outside_every_switch():
    """Ordinary games and every test run in the default context (rule 4)."""
    assert current_context() is default_context()
    assert default_context().name == DEFAULT_CONTEXT_NAME


def test_a_context_is_current_inside_its_switch_and_the_previous_one_after():
    """``with context.active():`` makes it current and puts the previous one back (rule 5)."""
    second = EngineContext(name='second')

    with second.active() as switched_to:
        assert switched_to is second
        assert current_context() is second

    assert current_context() is default_context()


def test_switches_nest_and_unwind_in_order():
    """Each block restores what was current when it began, the same context nested included."""
    first = EngineContext(name='first')
    second = EngineContext(name='second')

    with first.active():
        with second.active():
            with first.active():
                assert current_context() is first
            assert current_context() is second
        assert current_context() is first

    assert current_context() is default_context()


def test_an_exception_inside_a_switch_propagates_and_the_previous_context_is_back():
    """An exception leaves the block with the previous context current (rule 5)."""
    first = EngineContext(name='first')
    second = EngineContext(name='second')

    with first.active():
        with pytest.raises(SwitchedAwayError):
            switch_and_raise(context=second)
        assert current_context() is first

    assert current_context() is default_context()


def test_a_slot_value_is_made_by_its_factory_on_first_read_and_kept():
    """A context makes a slot's value once (rule 3) and returns the same object after."""
    second = EngineContext(name='second')

    second_counter = second.value(slot=COUNTER_SLOT)
    second_counter.append(1)

    assert second.value(slot=COUNTER_SLOT) is second_counter
    assert second.value(slot=COUNTER_SLOT) == [1]


def test_each_context_has_its_own_value_of_a_slot():
    """A value written in one context is never seen in another."""
    second = EngineContext(name='second')

    default_context().value(slot=COUNTER_SLOT).append(1)
    with second.active():
        current_context().value(slot=COUNTER_SLOT).append(2)

    assert default_context().value(slot=COUNTER_SLOT) == [1]
    assert second.value(slot=COUNTER_SLOT) == [2]


def test_reset_value_gives_a_context_a_fresh_value():
    """reset_value replaces the context's value with a new one from the factory."""
    second = EngineContext(name='second')
    old_counter = second.value(slot=COUNTER_SLOT)
    old_counter.append(3)

    fresh_counter = second.reset_value(slot=COUNTER_SLOT)

    assert fresh_counter == []
    assert fresh_counter is not old_counter
    assert second.value(slot=COUNTER_SLOT) is fresh_counter


def test_a_second_slot_of_a_declared_name_is_refused():
    """Slot names are unique (rule 1)."""
    with pytest.raises(DuplicateContextSlotError, match=re.escape(COUNTER_SLOT_NAME)):
        ContextSlot(name=COUNTER_SLOT_NAME, factory=list, capture=capture_list_items)


def test_every_declared_slot_is_listed_once():
    """declared_context_slots() lists each slot made, once."""
    names = [slot.name for slot in declared_context_slots()]

    assert COUNTER_SLOT in declared_context_slots()
    assert len(names) == len(set(names))


def test_restored_slots_hold_the_same_objects_in_the_captured_state():
    """Rule 7: a held slot gets its object back, in place, and its captured items."""
    context = EngineContext(name='captured')
    counter = context.value(slot=COUNTER_SLOT)
    counter.append(1)
    captured = context.capture_slots()

    counter.append(2)
    context.reset_value(slot=COUNTER_SLOT).append(3)
    context.restore_slots(captured=captured)

    assert context.value(slot=COUNTER_SLOT) is counter
    assert counter == [1]


def test_every_declared_slot_puts_its_fresh_value_back_as_it_was():
    """Rule 7, for every slot declared: its capture and restore run, and hold the same object.

    Each value is made fresh in a new context, captured, and restored at once: what the
    engine's failed-build invariant (tests/engine/test_failed_engine_build.py) checks for the
    values a build changes, here for every slot whatever a test before it made.
    """
    context = EngineContext(name='every slot')
    slots = declared_context_slots()
    values = [context.value(slot=slot) for slot in slots]
    captured = context.capture_slots()

    context.restore_slots(captured=captured)

    assert list(captured.held) == list(slots)
    assert all(context.value(slot=slot) is value for slot, value in zip(slots, values, strict=True))


def test_declarations_and_the_backdrop_changed_after_the_capture_are_put_back():
    """Rule 7: glow, ambient and the transparency backdrop, each changed then restored."""

    class Lit(AnimatedSprite):
        """The sprite class the declarations are for."""

    from glitchygames.ui.checkerboard import (
        show_transparency_as_magenta,
        transparency_shows_as_magenta,
    )

    context = EngineContext(name='declarations restored')
    with context.active():
        # Held before the capture, so each is changed in place and put back in place
        assert glow_declarations() == ()
        assert ambient_declarations() == ()
        assert transparency_shows_as_magenta() is False
        captured = context.capture_slots()
        set_emissive(sprite_class=Lit, source_name='lit.toml', colors=[(250, 210, 40)])
        set_ambient(sprite_class=Lit, source_name='lit.toml', ambient=AmbientLight(intensity=0.5))
        show_transparency_as_magenta(magenta=True)
        context.restore_slots(captured=captured)

        assert glow_declarations() == ()
        assert ambient_declarations() == ()
        assert transparency_shows_as_magenta() is False


def test_sprite_counters_breakpoints_and_a_followed_calls_sounds_are_put_back_in_place():
    """Rule 7: the lists and dicts a value holds, when it holds them, get their items back."""
    context = EngineContext(name='held containers restored')
    sprite_counters = context.value(slot=SPRITE_COUNTERS_SLOT)
    sprite_counters.breakpoints = ['Ball']
    breakpoints = sprite_counters.breakpoints
    ball_counters: dict[str, int | float] = {'count': 1}
    sprite_counters.counters['Ball'] = ball_counters
    channels = context.value(slot=INNER_CHANNELS_SLOT)
    channels.sounds_at_call_start = {0: None}
    sounds_at_call_start = channels.sounds_at_call_start
    captured = context.capture_slots()

    breakpoints.append('Paddle')
    ball_counters['count'] = 2
    sounds_at_call_start[1] = None
    sprite_counters.breakpoints = None
    channels.sounds_at_call_start = None
    context.restore_slots(captured=captured)

    assert sprite_counters.breakpoints is breakpoints
    assert breakpoints == ['Ball']
    assert sprite_counters.counters['Ball'] is ball_counters
    assert ball_counters == {'count': 1}
    assert channels.sounds_at_call_start is sounds_at_call_start
    assert sounds_at_call_start == {0: None}


def test_a_slot_first_read_after_the_capture_is_emptied_by_the_restore():
    """Rule 7: its factory makes a fresh value on the next read."""
    context = EngineContext(name='captured empty')
    captured = context.capture_slots()
    made_since = context.value(slot=COUNTER_SLOT)
    made_since.append(1)

    context.restore_slots(captured=captured)

    assert context.value(slot=COUNTER_SLOT) == []
    assert context.value(slot=COUNTER_SLOT) is not made_since


def test_a_capture_names_its_context_and_every_slot_it_held():
    """What capture_slots took is read-only and its own context's."""
    context = EngineContext(name='named capture')
    counter = context.value(slot=COUNTER_SLOT)
    captured = context.capture_slots()

    assert captured.context is context
    assert list(captured.held) == [COUNTER_SLOT]
    assert captured.held[COUNTER_SLOT][0] is counter
    assert isinstance(captured.held, MappingProxyType)


def test_another_contexts_capture_is_refused():
    """A capture restores only the context it was taken in."""
    first = EngineContext(name='first')
    second = EngineContext(name='second')

    with pytest.raises(ValueError, match=re.escape("captured in EngineContext(name='first')")):
        second.restore_slots(captured=first.capture_slots())


class FirstRestoreError(Exception):
    """Raised by the first slot's planted restore."""


class ThirdRestoreError(Exception):
    """Raised by the third slot's planted restore."""


def test_a_restore_that_raises_leaves_no_other_slot_unrestored(mocker):
    """Every slot is put back, whatever a restore raises; no error is lost.

    The first and third slots' restores raise (each after putting its items back): the second
    is still restored, the last error propagates and the first is chained as its context.
    """
    context = EngineContext(name='restores that raise')
    slots = (COUNTER_SLOT, SECOND_COUNTER_SLOT, THIRD_COUNTER_SLOT)
    values = [context.value(slot=slot) for slot in slots]
    for value in values:
        value.append(1)

    def raising_capture(error_type: type[Exception]) -> Callable[[list[int]], Callable[[], None]]:
        def capture(items: list[int]) -> Callable[[], None]:
            restore_items = capture_list_items(items)

            def restore() -> None:
                restore_items()
                raise error_type

            return restore

        return capture

    mocker.patch.object(COUNTER_SLOT, 'capture', raising_capture(FirstRestoreError))
    mocker.patch.object(THIRD_COUNTER_SLOT, 'capture', raising_capture(ThirdRestoreError))
    captured = context.capture_slots()
    for slot in slots:
        context.value(slot=slot).append(2)
    # A slot replaced wholesale gets its captured object back too
    context.reset_value(slot=SECOND_COUNTER_SLOT)

    with pytest.raises(ThirdRestoreError) as raised:
        context.restore_slots(captured=captured)

    assert isinstance(raised.value.__context__, FirstRestoreError)
    assert [context.value(slot=slot) for slot in slots] == [[1], [1], [1]]
    assert all(context.value(slot=slot) is value for slot, value in zip(slots, values, strict=True))


def test_the_container_captures_put_the_items_back_into_the_same_container():
    """capture_dict_items, capture_list_items and capture_set_items: items, in place."""
    table = {'a': 1}
    items = [1, 2]
    members = {1, 2}
    restores = [capture_dict_items(table), capture_list_items(items), capture_set_items(members)]
    table['b'] = 2
    del table['a']
    items.reverse()
    items.append(3)
    members.discard(1)
    members.add(3)

    for restore in restores:
        restore()

    assert table == {'a': 1}
    assert items == [1, 2]
    assert members == {1, 2}


def test_a_value_never_changed_in_place_restores_nothing():
    """capture_nothing_in_place: only which object the slot holds is put back."""
    value = ['kept']
    restore = capture_nothing_in_place(value)
    value.append('changed')

    restore()

    assert value == ['kept', 'changed']


def test_contexts_and_slots_name_themselves():
    """Their reprs name them (logs and failures)."""
    assert repr(EngineContext(name='second')) == "EngineContext(name='second')"
    assert repr(COUNTER_SLOT) == f'ContextSlot(name={COUNTER_SLOT_NAME!r})'


def test_a_thread_sees_the_context_current_where_it_starts_only_when_given_it():
    """A thread gets the switch only through a copied context (or the interpreter's flag)."""
    second = EngineContext(name='second')
    seen: dict[str, EngineContext] = {}

    def read_into(key: str) -> None:
        seen[key] = current_context()

    with second.active():
        plain_thread = threading.Thread(target=read_into, kwargs={'key': 'plain'})
        given_thread = threading.Thread(
            target=read_into, kwargs={'key': 'given'}, context=contextvars.copy_context()
        )
        for thread in (plain_thread, given_thread):
            thread.start()
            thread.join()

    assert seen['given'] is second
    expected_plain = second if sys.flags.thread_inherit_context else default_context()
    assert seen['plain'] is expected_plain


def test_an_asyncio_task_made_inside_a_switch_keeps_its_context():
    """An asyncio task gets a copy of the current context as it is made."""
    second = EngineContext(name='second')

    async def read_context() -> EngineContext:
        # Read after yielding: the switch in run() has ended by then, the task's copy has not
        await asyncio.sleep(0)
        return current_context()

    async def run() -> EngineContext:
        with second.active():
            task = asyncio.create_task(read_context())
        return await task

    assert asyncio.run(run()) is second
    assert current_context() is default_context()


def test_a_switch_held_across_an_await_is_not_seen_by_another_task():
    """The browser's case: one thread, the game's ticks awaited (glitchygames.host)."""
    second = EngineContext(name='second')
    seen: list[EngineContext] = []

    async def read_context() -> None:
        # Read before yielding: this runs while run() holds its switch across the await
        seen.append(current_context())
        await asyncio.sleep(0)

    async def run() -> None:
        other_task = asyncio.create_task(read_context())
        with second.active():
            # The other task runs here, while this task is switched
            await asyncio.sleep(0)
        await other_task

    asyncio.run(run())

    assert seen == [default_context()]


def test_the_import_time_scan_finds_module_class_and_default_argument_reads(tmp_path):
    """The scan reports reads run at import and leaves function bodies alone."""
    planted_path = tmp_path / 'planted.py'
    planted_path.write_text(PLANTED_IMPORT_TIME_READS, encoding='utf-8')

    assert import_time_context_reads(source_path=planted_path) == [
        '3: current_context',
        '5: current_context',
        '9: current_context',
    ]


def test_the_engine_context_module_imports_only_the_standard_library():
    """A leaf: every module, sources.py and randomness.py included, may import it."""
    source_path = PROJECT_ROOT / ENGINE_DIRECTORY / 'engine_context.py'
    tree = ast.parse(source_path.read_text(encoding='utf-8'))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split('.')[0])

    assert imported
    assert imported <= sys.stdlib_module_names


# The two stand-in games' master seeds, and what each holds
FIRST_SEED = 1
SECOND_SEED = 2
DRAWS_STREAM = 'tests.engine_context.draws'
STAND_IN_GAME = 'stand-in-game'
SAVE_SLOT = 'progress'
FIRST_NAMESPACE = 'stand-in-game-first'
SECOND_NAMESPACE = 'stand-in-game-second'
# Draws per stream in the random-streams check, and the numpy draws' exclusive upper bound
DRAW_ROUNDS = 3
NUMPY_DRAW_LIMIT = 1000
# The two-games test: frames each game runs, its frame time and first frame number per seed
STAND_IN_FRAME_COUNT = 4
FRAME_SECONDS_PER_SEED = 0.25
FRAME_NUMBER_START_PER_SEED = 100
# SDL scancodes of Space and Return
SPACE_SCANCODE = 44
RETURN_SCANCODE = 40
# Engine slot names start with the engine's package name (this file's own slot does not)
ENGINE_SLOT_PREFIX = 'glitchygames.'


class MemorySavesSources(LiveSources):
    """Live doors whose saves stay in memory, so no test touches the player's save files."""

    def __init__(self, *, random_seed: int) -> None:
        """Make the doors with no stores open.

        Args:
            random_seed: The master seed they report.

        """
        super().__init__(random_seed=random_seed)
        self.memory_stores: dict[str, MemorySaveManager] = {}

    @override
    def saves(self, *, namespace: str) -> SaveManager:
        """Return the in-memory store for ``namespace``, made empty on first use.

        Args:
            namespace: The game's save namespace.

        Returns:
            The store.

        """
        store = self.memory_stores.get(namespace)
        if store is None:
            store = MemorySaveManager(app_name=namespace, snapshot={})
            self.memory_stores[namespace] = store
        return store


class StandInGame(BaseModel):
    """One stand-in game's settings: what it sets up in its context and holds each frame."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    seed: int
    snap_mode: PixelSnapMode
    pattern: BackgroundPattern
    scancode: int


class StandInFrameReadings(BaseModel):
    """What one frame of a stand-in game read from its context (compared run against run)."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    doors_seed: int
    engine_seed: int
    snap_mode: PixelSnapMode
    pattern: BackgroundPattern
    held_scancodes_before: frozenset[int]
    frame_number: int
    random_draw: float
    numpy_draw: int
    frame_clock_seconds: float
    saved_frames: list[int]


class HeardObserver:
    """An observer of save-store openings and device answers that keeps what it was told."""

    def __init__(self) -> None:
        """Start having heard nothing."""
        self.heard_namespaces: list[str] = []
        self.heard_answers: list[EnumerationAnswer] = []

    def on_save_store_opened(self, *, namespace: str, store: SaveManager) -> None:
        """Keep the namespace of a store opened.

        Args:
            namespace: The store's namespace.
            store: The store (unused).

        """
        del store
        self.heard_namespaces.append(namespace)

    def on_device_answer(
        self, *, answer: EnumerationAnswer, opened: DeviceDescriptor | MidiPortDescriptor | None
    ) -> None:
        """Keep an answer given.

        Args:
            answer: The answer.
            opened: The opened device's descriptor (unused).

        """
        del opened
        self.heard_answers.append(answer)


def joystick_count_answer(*, count: int) -> EnumerationAnswer:
    """Return the devices door's answer to a joystick count.

    Args:
        count: The count answered.

    Returns:
        The answer.

    """
    return EnumerationAnswer(call=JOYSTICK_COUNT_CALL, device_index=None, value=count)


def check_default_snap_mode(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own default snap mode, and the default context its own."""
    default_mode = active_default_snap_mode()
    with first.active():
        set_active_default_snap_mode(mode=PixelSnapMode.FLOOR)
    with second.active():
        assert active_default_snap_mode() is PixelSnapMode.NEAREST_HALF_UP
        set_active_default_snap_mode(mode=PixelSnapMode.CEIL)
    with first.active():
        assert active_default_snap_mode() is PixelSnapMode.FLOOR
    with second.active():
        assert active_default_snap_mode() is PixelSnapMode.CEIL
    assert active_default_snap_mode() is default_mode


def check_default_background(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own default background, and the default context its own."""
    default_pattern = active_default_background_pattern()
    with first.active():
        set_active_default_background_pattern(pattern=BackgroundPattern.CHANNEL_THREE)
    with second.active():
        assert active_default_background_pattern() is DEFAULT_BACKGROUND_PATTERN
    with first.active():
        assert active_default_background_pattern() is BackgroundPattern.CHANNEL_THREE
    assert active_default_background_pattern() is default_pattern


def check_wave_registry(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own registered waves, and the default context its own."""
    default_registry = current_wave_registry()
    with first.active():
        current_wave_registry().register('isolation_probe', Wave('sine'))
    with second.active():
        assert 'isolation_probe' not in current_wave_registry()
    with first.active():
        assert 'isolation_probe' in current_wave_registry()
    assert 'isolation_probe' not in default_registry
    assert current_wave_registry() is default_registry


def check_audio_engine(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own audio engine, and the default context its own."""
    default_engine = existing_audio_engine()
    no_channels = ChannelPartition(live=(), library=(), legacy_count=0)
    with first.active():
        first_engine = install_audio_engine(engine=AudioEngine(partition=no_channels))
        # Its waves are its own context's
        assert first_engine.waves is current_wave_registry()
    with second.active():
        assert existing_audio_engine() is None
    with first.active():
        assert existing_audio_engine() is first_engine
        discard_audio_engine(wait_seconds=0.0)
        assert existing_audio_engine() is None
    assert existing_audio_engine() is default_engine


def check_game_frame_clock(*, first: EngineContext, second: EngineContext) -> None:
    """Each context counts its own game frames, and the default context its own."""
    default_clock = game_frame_clock()
    with first.active():
        game_frame_clock().begin_frame(logic_scene=None)
        game_frame_clock().begin_frame(logic_scene=None)
    with second.active():
        assert game_frame_clock().shown_game_frame is None
        game_frame_clock().begin_frame(logic_scene=None)
    with first.active():
        assert game_frame_clock().shown_game_frame == 1
    with second.active():
        assert game_frame_clock().shown_game_frame == 0
    assert game_frame_clock() is default_clock


def check_current_input(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own polled input, and the default context its own."""
    default_snapshot = current_input()
    with first.active():
        set_current_input(snapshot=snapshot_with(pressed_scancodes=frozenset({SPACE_SCANCODE})))
    with second.active():
        assert current_input() is IDLE_INPUT
        set_current_input(snapshot=snapshot_with(pressed_scancodes=frozenset({RETURN_SCANCODE})))
    with first.active():
        assert current_input().pressed_scancodes == frozenset({SPACE_SCANCODE})
    with second.active():
        assert current_input().pressed_scancodes == frozenset({RETURN_SCANCODE})
    assert current_input() is default_snapshot


def check_random_streams(*, first: EngineContext, second: EngineContext) -> None:
    """Each context draws its own numbers, as it would alone, and the default keeps its seed."""
    default_seed = engine_random_seed()
    random_draws: dict[int, list[float]] = {FIRST_SEED: [], SECOND_SEED: []}
    numpy_draws: dict[int, list[int]] = {FIRST_SEED: [], SECOND_SEED: []}
    for context, seed in ((first, FIRST_SEED), (second, SECOND_SEED)):
        with context.active():
            reset_streams(seed=seed)
    # Alternate the contexts draw by draw
    for _round in range(DRAW_ROUNDS):
        for context, seed in ((first, FIRST_SEED), (second, SECOND_SEED)):
            with context.active():
                assert engine_random_seed() == seed
                random_draws[seed].append(random_stream(name=DRAWS_STREAM).random())
                numpy_draws[seed].append(
                    int(numpy_stream(name=DRAWS_STREAM).integers(low=0, high=NUMPY_DRAW_LIMIT))
                )

    for seed in (FIRST_SEED, SECOND_SEED):
        random_reference = random.Random(
            stream_seed(kind=RANDOM_STREAM_KIND, master_seed=seed, name=DRAWS_STREAM)
        )
        numpy_reference = np.random.default_rng(
            stream_seed(kind=NUMPY_STREAM_KIND, master_seed=seed, name=DRAWS_STREAM)
        )
        assert random_draws[seed] == [random_reference.random() for _round in range(DRAW_ROUNDS)]
        assert numpy_draws[seed] == [
            int(numpy_reference.integers(low=0, high=NUMPY_DRAW_LIMIT))
            for _round in range(DRAW_ROUNDS)
        ]
    assert engine_random_seed() == default_seed


def check_doors_and_frame_clock(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own doors, frames started, frame clock and held events."""
    default_doors = active_sources()
    default_clock = frame_clock_seconds()
    with first.active():
        first_doors = MemorySavesSources(random_seed=FIRST_SEED)
        install_sources(sources=first_doors)
        advance_frame_clock(seconds=0.5)
        mark_frames_started()
        redeliver_events(
            events=[(pygame.event.Event(pygame.USEREVENT, code=FIRST_SEED), 'internal')]
        )
    with second.active():
        assert frame_clock_seconds() == 0.0
        assert pending_redelivered_events() == []
        second_doors = MemorySavesSources(random_seed=SECOND_SEED)
        install_sources(sources=second_doors)
        advance_frame_clock(seconds=2.0)
    with first.active():
        assert active_sources() is first_doors
        assert frame_clock_seconds() == 0.5
        assert [event.code for event, _origin in pending_redelivered_events()] == [FIRST_SEED]
        with pytest.raises(SourcesAlreadyRunningError):
            install_sources(sources=MemorySavesSources(random_seed=FIRST_SEED))
        reset_sources()
    with second.active():
        assert active_sources() is second_doors
        assert frame_clock_seconds() == 2.0
        reset_sources()
    assert active_sources() is default_doors
    assert frame_clock_seconds() == default_clock


def check_scoped_sources(*, first: EngineContext, second: EngineContext) -> None:
    """Doors pushed in one context are never the other's, and popping restores its own."""
    first_doors = MemorySavesSources(random_seed=FIRST_SEED)
    first_scoped_doors = MemorySavesSources(random_seed=FIRST_SEED)
    second_doors = MemorySavesSources(random_seed=SECOND_SEED)
    second_scoped_doors = MemorySavesSources(random_seed=SECOND_SEED)
    with first.active():
        install_sources(sources=first_doors)
        push_scoped_sources(sources=first_scoped_doors)
    with second.active():
        assert not has_scoped_sources()
        install_sources(sources=second_doors)
        assert active_sources() is second_doors
        push_scoped_sources(sources=second_scoped_doors)
    with first.active():
        assert active_sources() is first_scoped_doors
        assert pop_scoped_sources() is first_scoped_doors
        assert active_sources() is first_doors
        assert not has_scoped_sources()
    with second.active():
        assert has_scoped_sources()
        assert active_sources() is second_scoped_doors
        assert pop_scoped_sources() is second_scoped_doors
        assert active_sources() is second_doors
    assert not has_scoped_sources()
    for context in (first, second):
        with context.active():
            reset_sources()


def check_observers(*, first: EngineContext, second: EngineContext) -> None:
    """An observer hears its own context's save openings and device answers only."""
    first_observer = HeardObserver()
    second_observer = HeardObserver()
    default_observer = HeardObserver()
    observe_save_store_openings(observer=default_observer)
    observe_device_answers(observer=default_observer)
    for context, observer in ((first, first_observer), (second, second_observer)):
        with context.active():
            observe_save_store_openings(observer=observer)
            observe_device_answers(observer=observer)
    with second.active():
        notify_save_store_opened(
            namespace=SECOND_NAMESPACE,
            store=MemorySaveManager(app_name=SECOND_NAMESPACE, snapshot={}),
        )
        notify_device_answer(answer=joystick_count_answer(count=SECOND_SEED), opened=None)
        stop_observing_save_store_openings(observer=second_observer)
        stop_observing_device_answers(observer=second_observer)
    with first.active():
        assert first_observer.heard_namespaces == []
        assert first_observer.heard_answers == []
        # Stopping in the second context left the first's observing
        notify_save_store_opened(
            namespace=FIRST_NAMESPACE,
            store=MemorySaveManager(app_name=FIRST_NAMESPACE, snapshot={}),
        )
        notify_device_answer(answer=joystick_count_answer(count=FIRST_SEED), opened=None)
        stop_observing_save_store_openings(observer=first_observer)
        stop_observing_device_answers(observer=first_observer)
    with second.active():
        # Stopped: the second's observer no longer hears its own context
        notify_save_store_opened(
            namespace=SECOND_NAMESPACE,
            store=MemorySaveManager(app_name=SECOND_NAMESPACE, snapshot={}),
        )
        notify_device_answer(answer=joystick_count_answer(count=SECOND_SEED), opened=None)

    assert first_observer.heard_namespaces == [FIRST_NAMESPACE]
    assert first_observer.heard_answers == [joystick_count_answer(count=FIRST_SEED)]
    assert second_observer.heard_namespaces == [SECOND_NAMESPACE]
    assert second_observer.heard_answers == [joystick_count_answer(count=SECOND_SEED)]
    assert default_observer.heard_namespaces == []
    assert default_observer.heard_answers == []
    stop_observing_save_store_openings(observer=default_observer)
    stop_observing_device_answers(observer=default_observer)
    for context in (first, second):
        with context.active():
            reset_sources()


def check_discarded_scope_posts(*, first: EngineContext, second: EngineContext) -> None:
    """A scope's posts discarded in one context are dropped from that context's batch only."""

    def first_seed_batch() -> list[pygame.event.Event]:
        """Return a new batch holding the discarded post's event."""
        return [pygame.event.Event(pygame.USEREVENT, code=FIRST_SEED)]

    with first.active():
        discard_scope_posts(posts=[(pygame.USEREVENT, {'code': FIRST_SEED})])
    with second.active():
        assert [
            event.code for event in without_discarded_scope_posts(events=first_seed_batch())
        ] == [FIRST_SEED]
    assert [event.code for event in without_discarded_scope_posts(events=first_seed_batch())] == [
        FIRST_SEED
    ]
    with first.active():
        assert without_discarded_scope_posts(events=first_seed_batch()) == []
    for context in (first, second):
        with context.active():
            reset_sources()


def check_sources_registry(*, first: EngineContext, second: EngineContext) -> None:
    """Every member of the sources registry stays in its own context."""
    check_doors_and_frame_clock(first=first, second=second)
    check_scoped_sources(first=first, second=second)
    check_observers(first=first, second=second)
    check_discarded_scope_posts(first=first, second=second)


def check_scene_managers(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own scene manager, and the default context its own."""
    default_manager = SceneManager()
    with first.active():
        first_manager = SceneManager()
        first_manager.frame_number = FIRST_SEED
    with second.active():
        second_manager = SceneManager()
        assert second_manager is not first_manager
        assert second_manager.engine_options is not first_manager.engine_options
        assert second_manager.frame_number == 0
    with first.active():
        assert SceneManager() is first_manager
        assert first_manager.frame_number == FIRST_SEED
    assert SceneManager() is default_manager
    assert default_manager is not first_manager
    assert default_manager is not second_manager
    assert default_manager.engine_options is not first_manager.engine_options


def current_engine_or_none() -> GameEngine | None:
    """Return the current context's engine, or None when no engine runs in it.

    Returns:
        The engine, or None.

    """
    try:
        return current_engine()
    except NoRunningEngineError:
        return None


def check_current_engine(*, first: EngineContext, second: EngineContext) -> None:
    """Each context answers with its own engine, and the default context with its own."""
    default_answer = current_engine_or_none()
    stand_in_engine = cast('GameEngine', object())
    first.value(slot=CURRENT_ENGINE_SLOT).engine = stand_in_engine
    with first.active():
        assert current_engine() is stand_in_engine
    with second.active(), pytest.raises(NoRunningEngineError):
        current_engine()
    assert current_engine_or_none() is default_answer


def check_internal_post_tracker(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own internal-post tracker, and the default context its own."""
    default_running = live_game_code_running()
    with first.active():
        start_tracking_internal_posts(owner=first)
        set_live_game_code_running(running=True)
    with second.active():
        assert live_game_code_running() is False
        reset_internal_post_tracking()
    with first.active():
        assert live_game_code_running() is True
        reset_internal_post_tracking()
    assert live_game_code_running() is default_running


# A target FPS the first context's performance manager is given (the default is 0.0: unlimited)
FIRST_TARGET_FPS = 30.0


def check_performance_managers(*, first: EngineContext, second: EngineContext) -> None:
    """Each context has its own performance manager, and the default context its own (C14).

    ``_target_fps`` is read through the manager: it has no public reader and no observable
    effect outside the shutdown reports (decision 1).
    """
    default_manager = AdaptiveClamping()
    default_target_fps = default_manager._target_fps
    with first.active():
        first_manager = AdaptiveClamping()
        first_manager.set_target_fps(FIRST_TARGET_FPS)
    with second.active():
        second_manager = AdaptiveClamping()
        assert second_manager is not first_manager
        assert second_manager._target_fps == 0.0
    with first.active():
        assert AdaptiveClamping() is first_manager
        assert first_manager._target_fps == FIRST_TARGET_FPS
    assert AdaptiveClamping() is default_manager
    assert default_manager is not first_manager
    assert default_manager is not second_manager
    assert default_manager._target_fps == default_target_fps


class SharedInstanceStandIn(ResourceManager):
    """A shared ResourceManager of the isolation check's own (no game, no proxies)."""


def check_shared_instances(*, first: EngineContext, second: EngineContext) -> None:
    """Each context answers with its own shared manager, and the default context its own (C12)."""
    default_instance = SharedInstanceStandIn(game=None)
    with first.active():
        first_instance = SharedInstanceStandIn(game=None)
    with first.active():
        assert SharedInstanceStandIn(game=None) is first_instance
    with second.active():
        second_instance = SharedInstanceStandIn(game=None)
        assert second_instance is not first_instance
        ResourceManager.release_shared_instances()
    with first.active():
        assert SharedInstanceStandIn(game=None) is first_instance
    assert SharedInstanceStandIn(game=None) is default_instance
    assert default_instance is not first_instance
    assert default_instance is not second_instance


def check_font_options(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own font options, and the default context its own (C13)."""
    default_options = dict(default_context().value(slot=FONT_OPTIONS_SLOT))
    with first.active():
        FontManager.set_font_system(font_system='freetype')
    with second.active():
        FontManager.set_font_system(font_system='pygame')
    with first.active():
        first_system = FontManager.get_font_system()

    assert first_system == 'freetype'
    assert first.value(slot=FONT_OPTIONS_SLOT) == {'font_system': 'freetype'}
    assert second.value(slot=FONT_OPTIONS_SLOT) == {'font_system': 'pygame'}
    assert default_context().value(slot=FONT_OPTIONS_SLOT) == default_options


def check_resolved_font_paths(*, first: EngineContext, second: EngineContext) -> None:
    """Each context memoizes its own resolved font paths, and the default context its own."""
    default_entries = dict(default_context().value(slot=RESOLVED_FONT_PATHS_SLOT))
    with first.active():
        bundled_font_path(font_name='Vera')
    with second.active():
        bundled_font_path(font_name='no-such-font')

    assert set(first.value(slot=RESOLVED_FONT_PATHS_SLOT)) == {('vera', None)}
    assert set(second.value(slot=RESOLVED_FONT_PATHS_SLOT)) == {('no-such-font', None)}
    assert default_context().value(slot=RESOLVED_FONT_PATHS_SLOT) == default_entries


def no_system_font(*_arguments: object, **_keywords: object) -> pygame.font.Font:
    """Stand in for pygame.font.SysFont where it fails (a PyInstaller build).

    Raises:
        FileNotFoundError: Always, as SysFont does there.
    """
    message = 'no system font'
    raise FileNotFoundError(message)


def check_system_font_fallbacks(*, first: EngineContext, second: EngineContext) -> None:
    """Each context remembers its own failed system fonts, and the default context its own."""
    default_entries = set(default_context().value(slot=SYSTEM_FONT_FALLBACKS_SLOT))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pygame.font, 'SysFont', no_system_font)
        with first.active():
            FontManager.pygame_font({'font_name': 'NoSuchFace', 'font_size': 13})

    assert len(first.value(slot=SYSTEM_FONT_FALLBACKS_SLOT)) == 1
    assert next(iter(first.value(slot=SYSTEM_FONT_FALLBACKS_SLOT))).startswith(
        'pygame_NoSuchFace_13_'
    )
    assert second.value(slot=SYSTEM_FONT_FALLBACKS_SLOT) == set()
    assert default_context().value(slot=SYSTEM_FONT_FALLBACKS_SLOT) == default_entries


def check_shaped_fonts(*, first: EngineContext, second: EngineContext) -> None:
    """Each context opens its own shaped font for the same file, size and text (the default too)."""
    default_entries = dict(default_context().value(slot=SHAPED_FONTS_SLOT))
    key = (None, 12, None, pygame.DIRECTION_LTR)
    with first.active():
        first_font = shaped_font(font_file=None, point_size=12, script=None, direction=key[3])
    with second.active():
        second_font = shaped_font(font_file=None, point_size=12, script=None, direction=key[3])

    assert first_font is not second_font
    assert set(first.value(slot=SHAPED_FONTS_SLOT)) == {key}
    assert set(second.value(slot=SHAPED_FONTS_SLOT)) == {key}
    assert default_context().value(slot=SHAPED_FONTS_SLOT) == default_entries


def check_ink_extents(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own measured ink extents for the same font (the default too)."""
    default_entries = dict(default_context().value(slot=INK_EXTENTS_SLOT))
    vera = required(bundled_font_path(font_name='Vera'), what='Vera')
    with first.active():
        first_font = pygame.freetype.Font(vera, 13)
        first_extent = ink_extent_with_shaped_lines(font=cast('GameFont', first_font))
        key = ink_extent_key(font=cast('GameFont', first_font))
    assert key is not None
    assert list(first.value(slot=INK_EXTENTS_SLOT).items()) == [(key, first_extent)]
    assert second.value(slot=INK_EXTENTS_SLOT) == {}
    with second.active():
        ink_extent_with_shaped_lines(font=cast('GameFont', pygame.freetype.Font(vera, 13)))

    assert list(second.value(slot=INK_EXTENTS_SLOT)) == [key]
    assert default_context().value(slot=INK_EXTENTS_SLOT) == default_entries


def check_rendered_overlay_text(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own rendered overlay text for the same font (the default too)."""
    from glitchygames.debug.panels import RENDERED_TEXT_SLOT, _rendered_text
    from glitchygames.fonts.font_manager import bundled_font

    default_entries = dict(default_context().value(slot=RENDERED_TEXT_SLOT))
    font = bundled_font(bold=False, size=12)
    with first.active():
        first_line = _rendered_text(font=font, text='isolated', color=(255, 255, 255))
    assert [line for _font, line in first.value(slot=RENDERED_TEXT_SLOT).values()] == [first_line]
    assert second.value(slot=RENDERED_TEXT_SLOT) == {}
    with second.active():
        second_line = _rendered_text(font=font, text='isolated', color=(255, 255, 255))

    assert second_line is not first_line
    assert default_context().value(slot=RENDERED_TEXT_SLOT) == default_entries


# A face the fallback chain answers for: Vera's license, a downloadable file never on disk
UNAVAILABLE_FACE_ID = 'standin-unavailable'


def unavailable_face() -> FontEntry:
    """Return a readable Latin face whose only file is downloadable and never stored."""
    vera = required(engine_catalog().entry(font_id='vera'), what='Vera')
    remote_file = FontFile(
        format='ttf',
        sha256=hashlib.sha256(UNAVAILABLE_FACE_ID.encode()).hexdigest(),
        bytes=len(UNAVAILABLE_FACE_ID),
        sources=(
            FontsourceSource(
                kind='fontsource',
                font_id=UNAVAILABLE_FACE_ID,
                version='1.0.0',
                subset='latin',
                weight=400,
                style='normal',
            ),
        ),
    )
    return vera.model_copy(update={'id': UNAVAILABLE_FACE_ID, 'files': (remote_file,)})


def check_fallback_answers(*, first: EngineContext, second: EngineContext) -> None:
    """Each context remembers its own fallback answers, and the default context its own."""
    default_entries = dict(default_context().value(slot=FALLBACK_ANSWERS_SLOT))
    face = unavailable_face()
    with first.active():
        fallback_path(entry=face, game_package=None, reason='not on disk')
    assert second.value(slot=FALLBACK_ANSWERS_SLOT) == {}
    with second.active():
        fallback_path(entry=face, game_package='standin_other_game', reason='not on disk')

    assert set(first.value(slot=FALLBACK_ANSWERS_SLOT)) == {(UNAVAILABLE_FACE_ID, None)}
    assert set(second.value(slot=FALLBACK_ANSWERS_SLOT)) == {
        (UNAVAILABLE_FACE_ID, 'standin_other_game')
    }
    assert default_context().value(slot=FALLBACK_ANSWERS_SLOT) == default_entries


# A stand-in game package whose font catalog cannot be read (the check patches the read)
UNREADABLE_CATALOG_PACKAGE = 'standin_unreadable_catalog'


def unreadable_game_catalog(*, game_package: str | None) -> None:
    """Stand in for ``resolver.game_catalog`` with a catalog that is not valid.

    Raises:
        ValueError: Always, as an invalid catalog does.
    """
    message = f'{game_package}: not a catalog'
    raise ValueError(message)


def check_unreadable_game_catalogs(*, first: EngineContext, second: EngineContext) -> None:
    """Each context warns once about an unreadable game catalog, and the default context its own."""
    default_entries = set(default_context().value(slot=UNREADABLE_GAME_CATALOGS_SLOT))
    catalog_name = f'{UNREADABLE_CATALOG_PACKAGE}/{resolver.GAME_FONT_CATALOG}'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(resolver, 'game_catalog', unreadable_game_catalog)
        with first.active():
            catalog_faces(game_package=UNREADABLE_CATALOG_PACKAGE)
            catalog_faces(game_package=UNREADABLE_CATALOG_PACKAGE)
        assert second.value(slot=UNREADABLE_GAME_CATALOGS_SLOT) == set()
        with second.active():
            catalog_faces(game_package=UNREADABLE_CATALOG_PACKAGE)

    assert first.value(slot=UNREADABLE_GAME_CATALOGS_SLOT) == {catalog_name}
    assert second.value(slot=UNREADABLE_GAME_CATALOGS_SLOT) == {catalog_name}
    assert default_context().value(slot=UNREADABLE_GAME_CATALOGS_SLOT) == default_entries


def check_pinned_fonts(*, first: EngineContext, second: EngineContext) -> None:
    """A replay's pins answer in its own context only, and the default context keeps its own."""
    default_pins = dict(default_context().value(slot=PINNED_FONTS_SLOT))
    vera_file = resolve_font_file(font_name='vera', game_package=None)
    with first.active():
        pin_fonts(records=[FontRecord(font_id='verabd', sha256=None, fallback_id='vera')])
        assert resolve_font_file(font_name='verabd', game_package=None) == vera_file
    assert second.value(slot=PINNED_FONTS_SLOT) == {}
    with second.active():
        # The other game draws its own face: the first one's pin never answers here
        assert resolve_font_file(font_name='verabd', game_package=None) != vera_file

    assert set(first.value(slot=PINNED_FONTS_SLOT)) == {'verabd'}
    assert default_context().value(slot=PINNED_FONTS_SLOT) == default_pins


def check_singletons(*, first: EngineContext, second: EngineContext) -> None:
    """Each context answers with its own singleton, and the default context its own (C15)."""
    default_instance = Singleton()
    with first.active():
        first_instance = Singleton()
    with second.active():
        second_instance = Singleton()
    with first.active():
        assert Singleton() is first_instance

    assert first_instance is not default_instance
    assert second_instance is not default_instance
    assert second_instance is not first_instance
    assert Singleton() is default_instance
    assert first.value(slot=SINGLETONS_SLOT) == {Singleton: first_instance}
    assert second.value(slot=SINGLETONS_SLOT) == {Singleton: second_instance}


class StandInDebugEventsGame:
    """A game's options as unhandled_event reads them, with --debug-events given.

    A plain class, not a frozen model: unhandled_event's GameOptionsProvider declares a
    writable options attribute.
    """

    def __init__(self) -> None:
        """Hold the options of a game started with --debug-events."""
        self.options: dict[str, Any] = {'debug_events': True, 'no_unhandled_events': False}


def check_unhandled_event_types(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own logged unhandled event types, the default context none (C17)."""
    game = StandInDebugEventsGame()
    with first.active():
        unhandled_event(game, KeyEvent(pygame.KEYDOWN, key=pygame.K_SPACE))
    with second.active():
        unhandled_event(game, MouseMotionEvent(pygame.MOUSEMOTION, pos=(0, 0)))

    assert first.value(slot=UNHANDLED_EVENT_TYPES_SLOT) == {pygame.KEYDOWN}
    assert second.value(slot=UNHANDLED_EVENT_TYPES_SLOT) == {pygame.MOUSEMOTION}
    assert default_context().value(slot=UNHANDLED_EVENT_TYPES_SLOT) == set()


def check_sprite_counters(*, first: EngineContext, second: EngineContext) -> None:
    """Each context counts its own sprites and keeps its own breakpoints, the default none (C18)."""

    class CountedInFirst(Sprite):
        """The sprite type the first context makes."""

    class CountedInSecond(Sprite):
        """The sprite type the second context makes."""

    with first.active():
        CountedInFirst(x=0, y=0, width=2, height=1)
        CountedInFirst(x=0, y=0, width=2, height=1)
        Sprite.break_when(sprite_type=CountedInFirst)
    with second.active():
        CountedInSecond(x=0, y=0, width=3, height=1)

    assert first.value(slot=SPRITE_COUNTERS_SLOT) == SpriteCounters(
        counters=collections.OrderedDict({str(CountedInFirst): {'count': 2, 'pixels': 4}}),
        breakpoints=[str(CountedInFirst)],
        count=2,
    )
    assert second.value(slot=SPRITE_COUNTERS_SLOT) == SpriteCounters(
        counters=collections.OrderedDict({str(CountedInSecond): {'count': 1, 'pixels': 3}}),
        count=1,
    )
    assert default_context().value(slot=SPRITE_COUNTERS_SLOT) == SpriteCounters()


class InputFocusHolder:
    """A stand-in widget that holds the input focus (a weak reference is taken of it)."""


def check_input_settings(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own text input state and focus holders; the default context too."""
    holder = InputFocusHolder()
    with first.active():
        set_text_input(active=False)
        gain_input_focus(holder=holder, delay=200)
    try:
        with second.active():
            assert text_input_is_on() is True
            assert holds_input_focus(holder=holder) is False
        with first.active():
            assert text_input_is_on() is False
            assert holds_input_focus(holder=holder) is True
        assert text_input_is_on() is True
        assert default_context().value(slot=INPUT_SETTINGS_SLOT).holders == {}
    finally:
        with first.active():
            release_every_input_focus()
            set_text_input(active=True)


def check_render_target(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own render target and hosted start, the default context none."""
    first_target = pygame.Surface((4, 3))
    second_target = pygame.Surface((5, 2))
    with first.active():
        set_render_target(surface=first_target)
    with second.active():
        set_render_target(surface=second_target)
        set_render_target(surface=None)
        request_hosted_start()
    with first.active():
        first_reading = (render_target(), hosted_start_requested())
    with second.active():
        second_reading = (render_target(), hosted_start_requested())

    assert first_reading == (first_target, True)
    assert second_reading == (None, True)
    assert first.value(slot=RENDER_TARGET_SLOT).hosted_start_requested is False
    assert render_target() is None
    assert not hosted_start_requested()
    assert default_context().value(slot=RENDER_TARGET_SLOT).started_engine is None


def check_private_event_queue(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own private event queue, off in the default context."""
    first_event = pygame.event.Event(pygame.USEREVENT, value=1)
    with first.active():
        private_event_queue().enabled = True
        private_event_queue().events.append(first_event)
    with second.active():
        second_reading = (private_event_queue().enabled, list(private_event_queue().events))

    assert second_reading == (False, [])
    assert first.value(slot=PRIVATE_EVENT_QUEUE_SLOT).events == [first_event]
    assert not private_event_queue().enabled
    assert private_event_queue().events == []


def check_audio_route(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own audio route, the default context audible."""
    with first.active():
        set_audible(audible=False)
    with second.active():
        second_reading = is_audible()

    assert second_reading is True
    assert first.value(slot=AUDIO_ROUTE_SLOT).audible is False
    assert is_audible()


def check_inner_channels(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own inner channels, none in the default context; released apart."""
    # The outer partition first, as a host's engine makes it: a declaration lies above it
    default_channel_partition()
    reserve_inner_game_channels(games=2, heard_set_channels=2, live_channels_per_game=1)
    with first.active():
        first_partition = inner_context_partition(live_pool=1, library_channels=2)
        take_heard_set()
    with second.active():
        second_before_its_own = second.value(slot=INNER_CHANNELS_SLOT).partition
        second_partition = inner_context_partition(live_pool=1, library_channels=2)
        second_heard_set = heard_set_start()
        release_inner_context_channels()

    assert second_before_its_own is None
    assert first_partition.live != second_partition.live
    assert second_heard_set is None
    assert second.value(slot=INNER_CHANNELS_SLOT).partition is None
    assert first.value(slot=INNER_CHANNELS_SLOT).partition == first_partition
    assert first.value(slot=INNER_CHANNELS_SLOT).heard_set_index == 0
    assert current_context().value(slot=INNER_CHANNELS_SLOT).partition is None
    with first.active():
        release_inner_context_channels()


def check_glow_declarations(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps the glow its game declared, the default context none."""

    class Glowing(AnimatedSprite):
        """The sprite class both contexts declare glow for."""

    with first.active():
        set_emissive(sprite_class=Glowing, source_name='glowing.toml', colors=[(250, 210, 40)])
    with second.active():
        set_emissive(sprite_class=Glowing, source_name='glowing.toml', colors=[(30, 90, 250)])
    with first.active():
        first_colors = [declaration.colors for declaration in glow_declarations()]
    with second.active():
        second_colors = [declaration.colors for declaration in glow_declarations()]

    assert first_colors == [((250, 210, 40),)]
    assert second_colors == [((30, 90, 250),)]
    assert glow_declarations() == ()


def check_ambient_declarations(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps the ambient its game declared, the default context none."""

    class Painted(AnimatedSprite):
        """The sprite class both contexts declare an ambient for."""

    with first.active():
        set_ambient(
            sprite_class=Painted, source_name='painted.toml', ambient=AmbientLight(intensity=1.0)
        )
    with second.active():
        set_ambient(
            sprite_class=Painted, source_name='painted.toml', ambient=AmbientLight(intensity=0.5)
        )
    with first.active():
        first_intensities = [
            declaration.ambient.intensity for declaration in ambient_declarations()
        ]
    with second.active():
        second_intensities = [
            declaration.ambient.intensity for declaration in ambient_declarations()
        ]

    assert first_intensities == [1.0]
    assert second_intensities == [0.5]
    assert ambient_declarations() == ()


def check_flag_options(*, first: EngineContext, second: EngineContext) -> None:
    """Each context answers as its own engine was asked; the default context was asked nothing.

    A gameplay flag too: an Arcade tile replaying a recording (``second``) answers the recorded
    value while the outer game (``first``) answers what its own command line typed, so two games
    in one process hold different values of one flag (section 5 of
    plans/2026-12-19-feature-flags.md). The gameplay flag is a throwaway declaration.
    """
    rule = FeatureFlag(
        name='rule',
        summary='the rule',
        default=True,
        kind=FlagKind.RELEASE,
        effect=FlagEffect.GAMEPLAY,
        removal='delete it',
        created=date(2026, 12, 19),
        expires=date(2027, 1, 15),
        value_when_unrecorded=False,
    )
    flags = MappingProxyType({**FEATURE_FLAGS, **declare_flags(rule)})
    with first.active():
        take_flag_options(options={'lucid_circuit': False, 'rule': True}, flags=flags)
    with second.active():
        take_flag_options(options={'lucid_circuit': True, 'rule': True}, flags=flags)
        serve_recorded_gameplay_flags(options={}, recorded={'rule': False}, flags=flags)

    with first.active():
        assert not flag_state(name='lucid-circuit').value
        outer_rule = flag_state(name='rule', flags=flags)
        assert (outer_rule.value, outer_rule.reason) == (True, FlagReason.STATIC)
    with second.active():
        assert flag_state(name='lucid-circuit').value
        tile_rule = flag_state(name='rule', flags=flags)
        assert (tile_rule.value, tile_rule.reason) == (False, FlagReason.RECORDED)
    assert default_context().value(slot=FLAG_OPTIONS_SLOT).asked == {}
    assert default_context().value(slot=FLAG_OPTIONS_SLOT).recorded == {}


def check_live_streams(*, first: EngineContext, second: EngineContext) -> None:
    """Each context's registry names only the live streams made in it, the default none."""
    import pygame

    from glitchygames.audio.instrument import Instrument
    from glitchygames.audio.live_instrument import InstrumentVoice
    from tests.audio.voice_support import start_reserved_mixer

    start_reserved_mixer()
    with first.active():
        voice = InstrumentVoice(
            channel=pygame.mixer.Channel(0),
            owner='first game',
            instrument=Instrument(wave='sine', live=True),
            frequency=220.0,
            volume=0.5,
            sample_rate=44100,
        )
        voice.stream.start()
        first_holding = live_streams_holding_chunks()
    with second.active():
        second_holding = live_streams_holding_chunks()

    assert first_holding == (voice.stream,)
    assert second_holding == ()
    assert live_streams_holding_chunks() == ()
    voice.stream.stop_now()


# Every engine slot, with the check that proves its values never leak between contexts. Each
# check takes keyword-only first= and second= contexts, which Callable[..., None] cannot spell
def check_transparency_backdrop(*, first: EngineContext, second: EngineContext) -> None:
    """Each context keeps its own transparency backdrop (held M); the default context its own."""
    from glitchygames.ui.checkerboard import (
        show_transparency_as_magenta,
        transparency_shows_as_magenta,
    )

    default_magenta = transparency_shows_as_magenta()
    with first.active():
        show_transparency_as_magenta(magenta=True)
    with second.active():
        assert transparency_shows_as_magenta() is False
    with first.active():
        assert transparency_shows_as_magenta() is True
    assert transparency_shows_as_magenta() is default_magenta


def check_hit_test_rects(*, first: EngineContext, second: EngineContext) -> None:
    """Each context counts its own rect replacements, and keeps its own rect lists."""
    default_count = current_context().value(slot=HIT_TEST_RECTS_SLOT).replacement_count
    with first.active():
        note_rect_replaced()
        note_rect_replaced()
        replacement_count = current_context().value(slot=HIT_TEST_RECTS_SLOT).replacement_count
        assert replacement_count == len(('first', 'second'))
    with second.active():
        assert current_context().value(slot=HIT_TEST_RECTS_SLOT).replacement_count == 0
    assert current_context().value(slot=HIT_TEST_RECTS_SLOT).replacement_count == default_count


def _group_of_sprites() -> pygame.sprite.LayeredDirty:
    """Return a group of three sprites (making each replaces its rect, so it counts)."""
    group = pygame.sprite.LayeredDirty()
    for index in range(3):
        Sprite(x=index * 8, y=0, width=16, height=16, groups=group)
    return group


def _group_with_read_rect_list() -> pygame.sprite.LayeredDirty:
    """Return a group of sprites whose rect list the hit test has read into the slot."""
    group = _group_of_sprites()
    hits(group=group, pointer_rect=pygame.Rect(0, 0, 1, 1))
    return group


def test_hit_test_capture_restore_puts_back_the_exact_count_and_lists() -> None:
    """A build that replaces no rect: the count and the lists come out as they went in (rule 7)."""
    group = _group_with_read_rect_list()
    hit_test_rects = current_context().value(slot=HIT_TEST_RECTS_SLOT)
    other_group = _group_of_sprites()
    count_before = hit_test_rects.replacement_count
    lists_before = hit_test_rects.by_group[group]

    captured = current_context().capture_slots()
    hits(group=other_group, pointer_rect=pygame.Rect(0, 0, 1, 1))  # a list the build read
    captured.held[HIT_TEST_RECTS_SLOT][1]()

    assert hit_test_rects.replacement_count == count_before
    assert hit_test_rects.by_group.get(group) is lists_before
    assert other_group not in hit_test_rects.by_group  # gone: it was not there before


def test_hit_test_capture_restore_drops_lists_when_a_rect_was_replaced_during_the_build() -> None:
    """A rect replaced in the build: the count rolls back, the lists go, the next hit re-reads."""
    group = _group_with_read_rect_list()
    hit_test_rects = current_context().value(slot=HIT_TEST_RECTS_SLOT)
    count_before = hit_test_rects.replacement_count
    sprites = group.sprites()

    captured = current_context().capture_slots()
    sprites[0].rect = pygame.Rect(100, 0, 16, 16)  # the build moves a sprite's rect object
    captured.held[HIT_TEST_RECTS_SLOT][1]()

    assert hit_test_rects.replacement_count == count_before
    assert group not in hit_test_rects.by_group
    # The next hit test re-reads the rects, so it sees the replaced rect, not a stale list
    assert hits(group=group, pointer_rect=pygame.Rect(100, 0, 1, 1)) == [sprites[0]]
    assert hits(group=group, pointer_rect=pygame.Rect(0, 0, 1, 1)) == []


def check_sprite_disk_layers(*, first: EngineContext, second: EngineContext) -> None:
    """Each context holds the layers of its own game's folder, and the default context its own."""
    default_layers = dict(default_context().value(slot=SPRITE_DISK_LAYERS_SLOT))
    with tempfile.TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patch:
        patch.setenv(SPRITE_CACHE_ROOT_VARIABLE, folder)
        root = Path(folder)
        for context, package in ((first, 'first_game'), (second, 'second_game')):
            run_engine_double(context=context, package=package)
            with context.active():
                layers = current_layers()
            assert layers is not None
            assert layers.game.directory.parent.parent == root / package

    assert {game for _root, game in first.value(slot=SPRITE_DISK_LAYERS_SLOT)} == {'first_game'}
    assert {game for _root, game in second.value(slot=SPRITE_DISK_LAYERS_SLOT)} == {'second_game'}
    assert dict(default_context().value(slot=SPRITE_DISK_LAYERS_SLOT)) == default_layers


def check_sprite_write_observers(*, first: EngineContext, second: EngineContext) -> None:
    """Each context holds its own sprite write observers: one told of a context's writes only."""
    default_observers = list(default_context().value(slot=SPRITE_WRITE_OBSERVERS_SLOT))
    heard: list[Path] = []
    with first.active():
        observe_sprite_writes(observer=heard.append)

    assert list(first.value(slot=SPRITE_WRITE_OBSERVERS_SLOT)) == [heard.append]
    assert list(second.value(slot=SPRITE_WRITE_OBSERVERS_SLOT)) == []
    assert list(default_context().value(slot=SPRITE_WRITE_OBSERVERS_SLOT)) == default_observers


ISOLATION_CHECKS: dict[str, Callable[..., None]] = {
    'glitchygames.hit_test_rects.lists': check_hit_test_rects,
    'glitchygames.pixel_snap.default_mode': check_default_snap_mode,
    'glitchygames.backgrounds.default_pattern': check_default_background,
    'glitchygames.game_frames.clock': check_game_frame_clock,
    'glitchygames.audio.waves.registry': check_wave_registry,
    'glitchygames.audio.engine.audio_engine': check_audio_engine,
    'glitchygames.input.state.current_input': check_current_input,
    'glitchygames.randomness.streams': check_random_streams,
    'glitchygames.sources.registry': check_sources_registry,
    'glitchygames.ui.input_settings.ledger': check_input_settings,
    'glitchygames.scenes.scene.scene_managers': check_scene_managers,
    'glitchygames.engine.game_engine.current_engine': check_current_engine,
    'glitchygames.recording.internal_posts': check_internal_post_tracker,
    'glitchygames.performance.adaptive_clamping.managers': check_performance_managers,
    'glitchygames.events.base.shared_instances': check_shared_instances,
    'glitchygames.fonts.font_manager.options': check_font_options,
    'glitchygames.fonts.font_manager.resolved_paths': check_resolved_font_paths,
    'glitchygames.fonts.font_manager.system_font_fallbacks': check_system_font_fallbacks,
    'glitchygames.fonts.shaping.fonts': check_shaped_fonts,
    'glitchygames.fonts.font_manager.ink_extents': check_ink_extents,
    'glitchygames.debug.panels.rendered_text': check_rendered_overlay_text,
    'glitchygames.fonts.fallback.answers': check_fallback_answers,
    'glitchygames.fonts.resolver.unreadable_game_catalogs': check_unreadable_game_catalogs,
    'glitchygames.fonts.resolver.pinned_fonts': check_pinned_fonts,
    'glitchygames.sprites.bitmappy_sprite.singletons': check_singletons,
    'glitchygames.events.base.unhandled_event_types': check_unhandled_event_types,
    'glitchygames.sprites.sprite.counters': check_sprite_counters,
    'glitchygames.render_target.target': check_render_target,
    'glitchygames.recording.private_event_queue': check_private_event_queue,
    'glitchygames.audio.route.audio_route': check_audio_route,
    'glitchygames.audio.voices.inner_channels': check_inner_channels,
    'glitchygames.lighting.materials.glow_declarations': check_glow_declarations,
    'glitchygames.lighting.ambient.ambient_declarations': check_ambient_declarations,
    'glitchygames.feature_flags.options': check_flag_options,
    'glitchygames.audio.live.live_streams': check_live_streams,
    'glitchygames.ui.checkerboard.transparency_backdrop': check_transparency_backdrop,
    'glitchygames.sprites.disk_cache.layers': check_sprite_disk_layers,
    'glitchygames.sprites.disk_cache.write_observers': check_sprite_write_observers,
}


# The warnings a slot's check logs on purpose
ISOLATION_CHECK_WARNINGS: dict[str, pytest.MarkDecorator] = {
    # Its check posts a key and a mouse motion no scene handles, to see where each is counted
    'glitchygames.events.base.unhandled_event_types': pytest.mark.expected_log(
        'WARNING', 'game.events', 'Unhandled Event', count=2
    ),
    # Its check asks for a face that is not on disk in each context: one substitution in each
    'glitchygames.fonts.fallback.answers': pytest.mark.expected_log(
        'WARNING', 'game.fonts', f'{UNAVAILABLE_FACE_ID!r} is unavailable', count=2
    ),
    # Its check reads one unreadable game catalog three times, twice in the first context: one
    # line in each context
    'glitchygames.fonts.resolver.unreadable_game_catalogs': pytest.mark.expected_log(
        'WARNING', 'game.fonts', f'Font catalog {UNREADABLE_CATALOG_PACKAGE}/', count=2
    ),
}


@pytest.mark.parametrize(
    'slot_name',
    [
        pytest.param(slot_name, marks=ISOLATION_CHECK_WARNINGS.get(slot_name, ()))
        for slot_name in sorted(ISOLATION_CHECKS)
    ],
)
def test_no_slot_value_leaks_between_two_contexts(slot_name):
    """Two contexts beside the default one: each keeps its own value of the slot."""
    ISOLATION_CHECKS[slot_name](
        first=EngineContext(name='first'), second=EngineContext(name='second')
    )


def set_up_stand_in_game(*, game: StandInGame) -> None:
    """Set up a stand-in game in the current context, as a game's start would.

    Args:
        game: The game.

    """
    seed_engine_random(seed=game.seed)
    install_sources(sources=MemorySavesSources(random_seed=game.seed))
    set_active_default_snap_mode(mode=game.snap_mode)
    set_active_default_background_pattern(pattern=game.pattern)
    SceneManager().frame_number = game.seed * FRAME_NUMBER_START_PER_SEED


def play_stand_in_frame(*, game: StandInGame, frame_index: int) -> StandInFrameReadings:
    """Run one frame of a stand-in game in the current context, touching every slot.

    Args:
        game: The game.
        frame_index: The frame's index (0 first).

    Returns:
        What the frame read.

    """
    held_scancodes_before = current_input().pressed_scancodes
    set_current_input(
        snapshot=snapshot_with(pressed_scancodes=frozenset({game.scancode, frame_index}))
    )
    scene_manager = SceneManager()
    scene_manager.frame_number += 1
    saves = open_saves(app_name=STAND_IN_GAME)
    # The first frame finds no save yet; each later one adds its index to the saved list
    previous_frames = saves.load(slot_name=SAVE_SLOT)['frames'] if frame_index > 0 else []
    saved_frames = [*previous_frames, frame_index]
    saves.save(slot_name=SAVE_SLOT, data={'frames': saved_frames})
    advance_frame_clock(seconds=game.seed * FRAME_SECONDS_PER_SEED)
    return StandInFrameReadings(
        doors_seed=active_sources().random_seed,
        engine_seed=engine_random_seed(),
        snap_mode=active_default_snap_mode(),
        pattern=active_default_background_pattern(),
        held_scancodes_before=held_scancodes_before,
        frame_number=scene_manager.frame_number,
        random_draw=random_stream(name=DRAWS_STREAM).random(),
        numpy_draw=int(numpy_stream(name=DRAWS_STREAM).integers(low=0, high=NUMPY_DRAW_LIMIT)),
        frame_clock_seconds=frame_clock_seconds(),
        saved_frames=saves.load(slot_name=SAVE_SLOT)['frames'],
    )


def test_two_contexts_hold_two_games_worth_of_state_without_leaking():
    """Two stand-in games run frame by frame in turn read exactly what each reads alone."""
    games = [
        StandInGame(
            seed=FIRST_SEED,
            snap_mode=PixelSnapMode.FLOOR,
            pattern=BackgroundPattern.CHANNEL_THREE,
            scancode=SPACE_SCANCODE,
        ),
        StandInGame(
            seed=SECOND_SEED,
            snap_mode=PixelSnapMode.CEIL,
            pattern=BackgroundPattern.TEST_PATTERN,
            scancode=RETURN_SCANCODE,
        ),
    ]
    default_manager = SceneManager()
    default_clock = frame_clock_seconds()
    default_seed = engine_random_seed()

    # Each game alone in a context of its own
    alone_readings: list[list[StandInFrameReadings]] = []
    for game in games:
        with EngineContext(name=f'game {game.seed} alone').active():
            set_up_stand_in_game(game=game)
            alone_readings.append([
                play_stand_in_frame(game=game, frame_index=frame_index)
                for frame_index in range(STAND_IN_FRAME_COUNT)
            ])
            reset_sources()
    # Both games in contexts side by side, one frame of each in turn
    contexts = [EngineContext(name=f'game {game.seed}') for game in games]
    side_by_side_readings: list[list[StandInFrameReadings]] = [[] for _game in games]
    for game, context in zip(games, contexts, strict=True):
        with context.active():
            set_up_stand_in_game(game=game)
    for frame_index in range(STAND_IN_FRAME_COUNT):
        for game, context, readings in zip(games, contexts, side_by_side_readings, strict=True):
            with context.active():
                readings.append(play_stand_in_frame(game=game, frame_index=frame_index))
    for context in contexts:
        with context.active():
            reset_sources()

    assert side_by_side_readings == alone_readings
    assert alone_readings[0] != alone_readings[1]
    assert SceneManager() is default_manager
    assert frame_clock_seconds() == default_clock
    assert engine_random_seed() == default_seed
    assert current_input() is IDLE_INPUT


def test_the_game_frames_one_test_counts_are_not_counted_in_the_next_test():
    """The harness starts each test before any game frame (glitchygames.game_frames)."""
    game_frame_clock().begin_frame(logic_scene=None)
    assert game_frame_clock().game_frames_begun == 1

    harness._reset_all_singleton_instances()

    assert game_frame_clock().game_frames_begun == 0
    assert game_frame_clock().shown_game_frame is None
