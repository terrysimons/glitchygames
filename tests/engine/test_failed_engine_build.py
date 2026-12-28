"""A failed engine build leaves its context as it found it (rule 7 of engine_context.py).

``GameEngine.__init__`` captures every slot the context holds before it writes anything and
puts them all back if it raises (``_clear_a_half_made_engine``). The invariant here fingerprints
every slot the context holds, enumerated from the context itself (``capture_slots``), never from
a hand list: each value's identity and, through its attributes and items, the state below it.
Engines fail at several points of the build, live and replaying, with and without an earlier
engine, with an earlier run's audio engine and instant-replay journal present; every slot must
come out as it went in. A planted build write that is not restored shows the check fails.
"""

from __future__ import annotations

import itertools
import logging
import random
import weakref
from collections import deque
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import numpy as np
import pygame
import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.ai_link import AiLink, LinkState, ServiceLocations
from glitchygames.audio import Instrument
from glitchygames.audio.engine import existing_audio_engine
from glitchygames.checks import required
from glitchygames.engine import NoRunningEngineError, current_engine
from glitchygames.engine import game_engine as game_engine_module
from glitchygames.engine.game_engine import (
    _display_mode_now,
    _DisplayMode,
    _put_the_display_mode_back,
)
from glitchygames.engine_context import (
    capture_dict_items,
    capture_nothing_in_place,
    current_context,
)
from glitchygames.fonts.resolver import pinned_font
from glitchygames.game_frames import GAME_FRAME_CLOCK_SLOT
from glitchygames.input.devices import LiveDeviceRegistry
from glitchygames.input.state import IDLE_INPUT
from glitchygames.instant_replay import InstantReplayJournal
from glitchygames.performance.adaptive_clamping import (
    PERFORMANCE_MANAGERS_SLOT,
    AdaptiveClamping,
)
from glitchygames.randomness import (
    ENGINE_RANDOM_STATE_SLOT,
    engine_random_seed,
    numpy_stream,
    random_stream,
)
from glitchygames.recording import (
    CUSTOM_EVENT_TYPES,
    INTERNAL_POSTS_SLOT,
    GameplayRecorder,
    post_input_event,
    put_back_custom_events,
)
from glitchygames.replay.tools.golden_traces import GoldenTraceEngine, command_line
from glitchygames.scenes import Scene, SceneManager
from glitchygames.sources import SOURCES_REGISTRY_SLOT, NoSourcesLifecycle
from tests import demo_runs

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    from pytest_mock import MockerFixture

    from glitchygames.live_sources import LiveSources

ENGINE_ARGUMENTS = ('--headless', '--resolution', '320x240', '--log-level', 'warning')

# How far below each slot's value the fingerprint looks: past the scene manager a registry
# holds (slot value, registry, manager, its attributes, theirs)
FINGERPRINT_DEPTH = 5

# The build's steps a failure is planted at, in build order: before the replay starts, after it
# started (seed, pins and flags written), after the scene manager's run began and the earlier
# run's audio engine and journal were detached, and the build's last step
FAILURE_POINTS = (
    '_refuse_a_bad_font_downloads_variable',
    '_register_quit_with_pygame',
    'initialize_display',
    '_partition_a_host_now',
)

# Live, or replaying a recording (whose recorded run draws frames)
REPLAYING = (
    pytest.param(False, id='live'),
    pytest.param(True, id='replay', marks=pytest.mark.draws_frames),
)


class PlantedBuildFailureError(RuntimeError):
    """Raised by a build step a test makes fail."""


class QuickGame(Scene):
    """A game that quits on its first frame (for the recording a replay build reads)."""

    NAME = 'Failed Build Quick Game'

    def dt_tick(self, dt: float) -> None:
        """Quit."""
        super().dt_tick(dt)
        self.scene_manager.quit()


@pytest.fixture
def engine_run_environment(mocker: MockerFixture) -> Generator[None]:
    """Let a test build and start real engines, leaving pygame usable for later tests.

    Yields:
        None, while the environment is in place.

    """
    yield from demo_runs.engine_run_environment(mocker)


def fingerprint(
    value: object,
    *,
    depth: int = 0,
    seen: frozenset[int] = frozenset(),
    stand_ins: frozenset[int] = frozenset(),
) -> object:
    """Return a comparable picture of ``value``: its identity and the state below it.

    Plain values compare by value; containers by identity and items; other objects by identity
    and their attributes, to ``FINGERPRINT_DEPTH``. A test tool: the engine itself never reads
    state this way (rule 7 of glitchygames/engine_context.py names each capture's fields).

    State kept in C has no attributes to read, so it is read through each type's own API
    (``c_level_fingerprint``). A stand-in the test planted (``stand_ins``, by id) is compared by
    identity: its own record of calls is the stand-in's, not the context's.

    Returns:
        The fingerprint.

    """
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return value
    if id(value) in stand_ins:
        return ('stand-in', id(value))
    if id(value) in seen or depth >= FINGERPRINT_DEPTH:
        return ('object', type(value).__name__, id(value))
    below = seen | {id(value)}

    def inner(item: object) -> object:
        return fingerprint(item, depth=depth + 1, seen=below, stand_ins=stand_ins)

    c_level = c_level_fingerprint(value, inner=inner)
    if c_level is not None:
        return c_level
    if isinstance(value, (dict, list, tuple, deque, set, frozenset, weakref.WeakSet)):
        return container_fingerprint(value, inner=inner)
    attributes: dict[str, Any] = dict(getattr(value, '__dict__', {}))
    for name in getattr(type(value), '__slots__', ()):
        if hasattr(value, name):
            attributes[name] = getattr(value, name)
    return (
        type(value).__name__,
        id(value),
        tuple(sorted((name, inner(item)) for name, item in attributes.items())),
    )


def c_level_fingerprint(value: object, *, inner: Callable[[object], object]) -> object | None:
    """Fingerprint an object whose state is kept in C, or return None for any other.

    Such an object has no ``__dict__`` or ``__slots__`` to read, so without this it would be
    compared by identity only: its state is read through its own type's API instead. Types a
    survey of the invariant's slots found compared by identity and left so: functions, methods
    and descriptors, classes' mapping proxies (the class's, the process's), ``VidInfo`` (the
    display's), paths and datetimes (immutable), and a log file's writer (the process's).

    Returns:
        The fingerprint, or None.

    """
    stream_or_counter = stream_or_counter_fingerprint(value)
    if stream_or_counter is not None:
        return stream_or_counter
    return pygame_fingerprint(value, inner=inner)


def stream_or_counter_fingerprint(value: object) -> object | None:
    """Fingerprint a random stream or a counter by its state, or return None for any other.

    A ``random.Random`` by ``getstate()`` and a numpy ``Generator`` by its bit generator's
    state, so a draw is seen; an ``itertools.count`` by its repr (the next number: reading it
    draws nothing).

    Returns:
        The fingerprint, or None.

    """
    if isinstance(value, random.Random):
        return ('random stream', id(value), value.getstate())
    if isinstance(value, np.random.Generator):
        return ('numpy stream', id(value), repr(value.bit_generator.state))
    if isinstance(value, itertools.count):
        return ('count', id(value), repr(value))
    return None


def pygame_fingerprint(value: object, *, inner: Callable[[object], object]) -> object | None:
    """Fingerprint a pygame object by what pygame lets be read, or return None for any other.

    Input (``pygame_input_fingerprint``) or drawing (``pygame_drawing_fingerprint``).

    Returns:
        The fingerprint, or None.

    """
    input_fingerprint = pygame_input_fingerprint(value, inner=inner)
    if input_fingerprint is not None:
        return input_fingerprint
    return pygame_drawing_fingerprint(value)


def pygame_input_fingerprint(value: object, *, inner: Callable[[object], object]) -> object | None:
    """Fingerprint pygame key states or an event, or return None for any other.

    Key states (a ``ScancodeWrapper``: an ``InputSnapshot``'s cached ``pressed_keys``) by identity:
    the tuple refuses iteration, and it is immutable and derived from its snapshot's own fields,
    so identity is all a build can change
    (bugs/2026-12-21-the-invariant-could-not-read-key-states.md). An ``Event`` by its type and
    attributes (its dict).

    Returns:
        The fingerprint, or None.

    """
    if isinstance(value, pygame.key.ScancodeWrapper):
        return ('key states', id(value))
    if isinstance(value, pygame.event.Event):
        return ('event', id(value), value.type, inner(value.dict))
    return None


def pygame_drawing_fingerprint(value: object) -> object | None:
    """Fingerprint a pygame rect, font or surface, or return None for any other.

    A ``Rect`` or ``FRect`` by its position and size. A ``Font`` by its size and style, all pygame
    lets be read or changed after it opens (its file and glyph cache are not readable). A
    ``Surface`` by identity and size only: its pixels are the display's (outside the context), and
    a build paints the display; the display surface itself by identity and size, never its pixels
    (a failed build, a nested tool's engine included, puts the earlier size back).

    Returns:
        The fingerprint, or None.

    """
    if isinstance(value, (pygame.Rect, pygame.FRect)):
        return ('rect', id(value), tuple(value))
    if isinstance(value, pygame.font.Font):
        return (
            'font',
            id(value),
            value.point_size,
            value.bold,
            value.italic,
            value.underline,
            value.strikethrough,
        )
    if isinstance(value, pygame.Surface):
        if value is pygame.display.get_surface():
            # The display is the process's: the surface is one object whose size a build's
            # engine changes, so the earlier run's screen and scene images change with it
            return ('display surface', id(value), value.get_size())
        return ('surface', id(value), value.get_size())
    return None


def container_fingerprint(value: object, *, inner: Callable[[object], object]) -> object:
    """Fingerprint a container: its identity and its items (each through ``inner``).

    Returns:
        The fingerprint.

    """
    if isinstance(value, dict):
        return (
            'dict',
            id(value),
            tuple(sorted((repr(key), inner(item)) for key, item in value.items())),
        )
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, id(value), tuple(inner(item) for item in value))
    if isinstance(value, deque):
        # Like a list, with its bound: a capture puts items back into the same deque
        return ('deque', id(value), value.maxlen, tuple(inner(item) for item in value))
    if isinstance(value, weakref.WeakSet):
        # By the objects it holds: each read of a WeakSet makes new weak references
        return ('weak set', id(value), tuple(sorted(id(item) for item in value)))
    members = cast('set[object] | frozenset[object]', value)
    return ('set', id(value), tuple(sorted(repr(item) for item in members)))


def slot_fingerprints(*, stand_ins: tuple[object, ...] = ()) -> dict[str, object]:
    """Fingerprint every slot the current context holds, enumerated from the context.

    Args:
        stand_ins: Objects the test planted, compared by identity.

    Returns:
        Each held slot's fingerprint, by slot name.

    """
    held = current_context().capture_slots().held
    stand_in_ids = frozenset(id(stand_in) for stand_in in stand_ins)
    return {
        slot.name: fingerprint(value, stand_ins=stand_in_ids)
        for slot, (value, _restore) in held.items()
    }


def changed_slots(*, before: dict[str, object], after: dict[str, object]) -> list[str]:
    """Return the slots whose fingerprints differ, or that only one side holds.

    Returns:
        Their names, sorted.

    """
    return sorted(
        name for name in before.keys() | after.keys() if before.get(name) != after.get(name)
    )


def _is_named_items(fingerprinted: tuple[object, ...]) -> bool:
    """Tell whether a fingerprint part is (name, fingerprint) pairs: attributes or dict items.

    Returns:
        True for a non-empty tuple of such pairs.

    """
    return bool(fingerprinted) and all(
        isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str)
        for item in fingerprinted
    )


def differences(*, before: object, after: object, path: str) -> list[str]:
    """Return where two fingerprints differ, as readable paths (for a failure's message).

    Returns:
        One line per difference found, its path first.

    """
    if before == after:
        return []
    if (
        isinstance(before, tuple)
        and isinstance(after, tuple)
        and _is_named_items(before)
        and _is_named_items(after)
    ):
        named_before = dict(before)
        named_after = dict(after)
        found = []
        for name in sorted(named_before.keys() | named_after.keys(), key=repr):
            found.extend(
                differences(
                    before=named_before.get(name, '<absent>'),
                    after=named_after.get(name, '<absent>'),
                    path=f'{path}.{name}',
                )
            )
        return found
    if (
        isinstance(before, tuple)
        and isinstance(after, tuple)
        and len(before) == len(after)
        and before[:1] == after[:1]
    ):
        found: list[str] = []
        for index, (item_before, item_after) in enumerate(zip(before, after, strict=True)):
            found.extend(differences(before=item_before, after=item_after, path=f'{path}[{index}]'))
        return found
    return [f'{path}: {before!r:.300} -> {after!r:.300}']


def unchanged_or_explained(*, before: dict[str, object], after: dict[str, object]) -> str:
    """Return each changed slot with where it changed, or an empty string when none did.

    Returns:
        The explanation.

    """
    lines = []
    for name in changed_slots(before=before, after=after):
        lines.append(name)
        lines.extend(
            f'    {line}'
            for line in differences(before=before.get(name), after=after.get(name), path='')[:6]
        )
    return '\n'.join(lines)


def record_a_run(*, tmp_path: Path) -> Path:
    """Record a one-frame run of QuickGame.

    Returns:
        The recording.

    """
    recording = tmp_path / 'run.jsonl.gz'
    with command_line([*ENGINE_ARGUMENTS, '--record-trace', str(recording)]):
        GoldenTraceEngine(game=QuickGame).start()
    return recording


class EarlierRun(BaseModel):
    """An earlier engine whose run has gone on: what a failed build must leave as it was."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    engine: GoldenTraceEngine
    journal: InstantReplayJournal
    stand_ins: tuple[object, ...]


def build_an_earlier_engine_with_audio_and_a_journal(*, mocker: MockerFixture) -> EarlierRun:
    """Build an engine whose run has an audio engine, a journal and run state everywhere.

    Every field the next build resets (``begin_run``, ``reset_sources``, the internal-post
    tracker, the game-frame clock) is given a value other than the one it resets to
    (``put_the_run_where_a_build_resets_it``), so a restore that misses one is seen.

    Returns:
        The engine, its journal and the stand-ins planted in its state.

    """
    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)
    engine.install_game(scene_class=QuickGame)
    manager = engine.scene_manager
    # The scene manager makes the context's audio engine on first use
    _ = manager.audio
    scene = manager.active_scene
    assert scene is not None
    journal = InstantReplayJournal(scene=scene, game=None)
    manager._instant_replay_journal = journal
    # Streams the run drew from, so a draw during a build changes a state the fingerprint reads
    random_stream('earlier run').random()
    numpy_stream('earlier run').random()
    stand_ins = put_the_run_where_a_build_resets_it(engine=engine, mocker=mocker)
    return EarlierRun(engine=engine, journal=journal, stand_ins=stand_ins)


def put_the_run_where_a_build_resets_it(
    *, engine: GoldenTraceEngine, mocker: MockerFixture
) -> tuple[object, ...]:
    """Set every field a build resets to a value it does not reset to, and check each is.

    Stand-ins (``mocker`` mocks) take the place of objects too costly to make for real (a
    transition, a playback request, a supervisor, a scope's doors).

    Returns:
        The stand-ins, for the fingerprint to compare by identity.

    """
    stand_ins = {
        name: mocker.Mock(name=name)
        for name in (
            'active transition',
            'pending transition',
            'requested playback',
            'playback requesting scene',
            'last playback result',
            'last playback outcome',
            'supervisor',
            'scope supervisor',
            'control event handler',
            'scope control event handler',
            'control event',
            'running shake',
            'scoped sources',
            'redelivered event',
            'observer',
        )
    }
    manager = engine.scene_manager
    manager.frame_number = 7
    manager.quit_requested = True
    manager._timer_prev_deadline_ns = 12_345
    manager._display_is_stale = True
    manager._awaiting_first_logic_frame = False
    manager._active_transition = stand_ins['active transition']
    manager._pending_transition = stand_ins['pending transition']
    manager._requested_playback = stand_ins['requested playback']
    manager._playback_requesting_scene = stand_ins['playback requesting scene']
    manager._last_playback_result = stand_ins['last playback result']
    manager._last_playback_outcome = stand_ins['last playback outcome']
    manager._motion_held_during_transition = [(pygame.event.Event(pygame.MOUSEMOTION), 'held')]
    manager._overlay_keys_pressed = {pygame.K_F3}
    manager._supervisors.append(stand_ins['supervisor'])
    manager._scope_supervisors.append(stand_ins['scope supervisor'])
    manager._control_event_handlers['planted'] = [stand_ins['control event handler']]
    manager._scope_control_event_handlers.append((
        'planted',
        stand_ins['scope control event handler'],
    ))
    manager._frame_control_events = [stand_ins['control event']]
    manager.screen_shake._active.append(stand_ins['running shake'])
    registry = current_context().value(slot=SOURCES_REGISTRY_SLOT)
    registry.scoped.append(stand_ins['scoped sources'])
    registry.frames_started = True
    registry.frame_clock_seconds = 2.5
    registry.redelivered_events.append(stand_ins['redelivered event'])
    registry.discarded_scope_posts.append((pygame.USEREVENT, {'discarded': True}))
    registry.save_store_observers.add(stand_ins['observer'])
    registry.device_answer_observers.add(stand_ins['observer'])
    posts = current_context().value(slot=INTERNAL_POSTS_SLOT)
    posts.pending.append((pygame.USEREVENT, {'pending': True}))
    posts.live_game_posts.append((pygame.USEREVENT, {'live game': True}))
    posts.input_posts.append((pygame.USEREVENT, {'input': True}))
    posts.live_game_code_running = True
    frame_clock = current_context().value(slot=GAME_FRAME_CLOCK_SLOT)
    frame_clock.game_frames_begun = 4
    frame_clock.shown_game_frame = 3
    frame_clock.is_game_frame = True

    # The positive precondition: nothing here holds what a build resets it to
    reset_values = {
        'frame number': (manager.frame_number, 0),
        'quit requested': (manager.quit_requested, False),
        'pacing deadline': (manager._timer_prev_deadline_ns, None),
        'stale display': (manager._display_is_stale, False),
        'awaiting the first logic frame': (manager._awaiting_first_logic_frame, True),
        'active transition': (manager._active_transition, None),
        'pending transition': (manager._pending_transition, None),
        'requested playback': (manager._requested_playback, None),
        'playback requesting scene': (manager._playback_requesting_scene, None),
        'last playback result': (manager._last_playback_result, None),
        'last playback outcome': (manager._last_playback_outcome, None),
        'motion held during a transition': (manager._motion_held_during_transition, []),
        'overlay keys pressed': (manager._overlay_keys_pressed, set()),
        'supervisors': (manager._supervisors, []),
        'scope supervisors': (manager._scope_supervisors, []),
        'control event handlers': (manager._control_event_handlers, {}),
        'scope control event handlers': (manager._scope_control_event_handlers, []),
        'frame control events': (manager._frame_control_events, []),
        'running shakes': (manager.screen_shake.is_active, False),
        'journal': (manager._instant_replay_journal, None),
        'scoped sources': (registry.scoped, []),
        'frames started': (registry.frames_started, False),
        'frame clock': (registry.frame_clock_seconds, 0.0),
        'redelivered events': (registry.redelivered_events, []),
        'discarded scope posts': (registry.discarded_scope_posts, []),
        'save store observers': (len(registry.save_store_observers), 0),
        'device answer observers': (len(registry.device_answer_observers), 0),
        'pending internal posts': (posts.pending, []),
        'live game posts': (posts.live_game_posts, []),
        'input posts': (posts.input_posts, []),
        'live game code running': (posts.live_game_code_running, False),
        'game frames begun': (frame_clock.game_frames_begun, 0),
        'shown game frame': (frame_clock.shown_game_frame, None),
        'is a game frame': (frame_clock.is_game_frame, False),
    }
    assert [name for name, (held, reset) in reset_values.items() if held == reset] == []
    return tuple(stand_ins.values())


def watch_the_earlier_doors(*, mocker: MockerFixture) -> dict[str, Any]:
    """Spy on every door the context holds now (installed and scoped), by what a build may call.

    A build must never call ``lifecycle.uninstalled`` (it is not undone by a failed build); it
    retires the doors it detached (``lifecycle.retired_after_a_build``) only once it stands.

    Args:
        mocker: Makes the spies.

    Returns:
        Each spy, named ``<where the door is held> <method>``; empty when no doors are held.

    """
    registry = current_context().value(slot=SOURCES_REGISTRY_SLOT)
    doors = {f'scoped {index}': door for index, door in enumerate(registry.scoped)}
    if registry.installed is not None:
        doors['installed'] = registry.installed
    return {
        f'{where} {method}': mocker.spy(door.lifecycle, method)
        for where, door in doors.items()
        for method in ('uninstalled', 'retired_after_a_build')
    }


def called(spies: dict[str, Any]) -> list[str]:
    """Return the names of the spies that were called."""
    return [name for name, spy in spies.items() if spy.called]


def fail_a_build(
    *,
    mocker: MockerFixture,
    failure_point: str,
    replay: Path | None,
    resolution: str = '320x240',
) -> pytest.ExceptionInfo[PlantedBuildFailureError]:
    """Build an engine that raises at ``failure_point``; replaying ``replay`` when given.

    Args:
        mocker: Plants the failure.
        failure_point: The build step that raises.
        replay: A recording to replay, or None for a live build.
        resolution: The window size the failing build asks for (``WIDTHxHEIGHT``).

    Returns:
        The failure, raised out of the build.

    """
    planted = mocker.patch.object(
        GoldenTraceEngine, failure_point, side_effect=PlantedBuildFailureError
    )
    base_arguments = ['--headless', '--resolution', resolution, '--log-level', 'warning']
    arguments = (
        base_arguments if replay is None else [*base_arguments, '--replay-trace', str(replay)]
    )
    with command_line(arguments), pytest.raises(PlantedBuildFailureError) as failure:
        GoldenTraceEngine(game=QuickGame)
    mocker.stop(planted)
    return failure


CUSTOM_EVENT_MARKER = 'queued by the earlier run'

# What the failing build asks the window to be, other than the earlier engine's 320x240
FAILING_BUILD_RESOLUTION = '400x300'


def queued_custom_events() -> list[dict[str, Any]]:
    """Return the custom-type events in SDL's queue, in order, leaving them queued.

    Read by taking them out and queueing them again (``put_back_custom_events``, which tracks
    nothing), as ``discard_custom_events_queued_before_the_run`` takes them.

    Returns:
        Each queued custom event's fields.

    """
    events = pygame.event.get(eventtype=CUSTOM_EVENT_TYPES, pump=False)
    put_back_custom_events(events=events)
    return [{'type': event.type, **event.dict} for event in events]


def process_state_outside_the_slots() -> dict[str, object]:
    """Return what a build changes in the process that no slot holds: queue and display size.

    The class beside the slots' fingerprint, recorded in
    bugs/2026-12-28-failed-build-left-the-rest-of-the-earlier-run-changed.md: custom events
    queued in SDL, and the display's size.

    Returns:
        The custom events queued and the display surface's size.

    """
    surface = pygame.display.get_surface()
    return {
        'queued custom events': queued_custom_events(),
        'display size': None if surface is None else surface.get_size(),
    }


class LiveDoorsMade(NamedTuple):
    """The live doors and AI links the builds of one test made, for a check that none stays open.

    A named tuple, not a pydantic model: the lists must stay the ones the build appends to.
    """

    links: list[AiLink]
    live_sources: list[LiveSources]
    midi_closes: Any


def watch_the_live_doors_a_build_makes(*, mocker: MockerFixture, tmp_path: Path) -> LiveDoorsMade:
    """Give every live build an AI link (not started) and spy on the doors it makes.

    Returns:
        The links made, the live sources made and the spy on closing a registry's MIDI ports.

    """
    links: list[AiLink] = []

    def make_a_link(*, options: object) -> AiLink:
        link = AiLink(locations=ServiceLocations.in_one_folder(root=tmp_path / 'ai-service'))
        links.append(link)
        return link

    mocker.patch('glitchygames.engine.game_engine.create_link', side_effect=make_a_link)
    midi_closes = mocker.spy(LiveDeviceRegistry, 'close_midi_ports')
    build_spy = mocker.spy(GoldenTraceEngine, 'build_live_sources')
    return LiveDoorsMade(
        links=links, live_sources=build_spy.spy_return_list, midi_closes=midi_closes
    )


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('failure_point', FAILURE_POINTS)
@pytest.mark.parametrize('replaying', REPLAYING)
@pytest.mark.parametrize('earlier', [False, True], ids=['first-engine', 'earlier-engine'])
def test_a_failed_build_leaves_every_slot_as_it_found_it(
    mocker, tmp_path, failure_point, replaying, earlier
):
    """The invariant: every slot the context holds, unchanged, whatever the build reached.

    And what lives outside the slots: the custom events the earlier run left queued, the
    display's size, and no door of the failed build left open (its AI link stopped, its device
    registry's MIDI ports closed).
    """
    replay = record_a_run(tmp_path=tmp_path) if replaying else None
    stand_ins: tuple[object, ...] = ()
    if earlier:
        stand_ins = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).stand_ins
    # The earlier run's own posts, still queued when the next build starts
    post_input_event(event=pygame.event.Event(pygame.USEREVENT, marker=CUSTOM_EVENT_MARKER))
    # The class beside the fingerprint: a call the build made on the earlier run's doors (or
    # any other object it holds) that no restore can undo. The doors' ``lifecycle.uninstalled``
    # is the one such call the build used to make (M4 of plans/future-work.md). Spied before the
    # fingerprint, which would otherwise read the spies as a change
    uninstall_calls = watch_the_earlier_doors(mocker=mocker)
    live_doors = watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)
    before = slot_fingerprints(stand_ins=stand_ins)
    outside_before = process_state_outside_the_slots()
    assert outside_before['queued custom events'] != []

    fail_a_build(
        mocker=mocker,
        failure_point=failure_point,
        replay=replay,
        resolution=FAILING_BUILD_RESOLUTION,
    )

    explanation = unchanged_or_explained(
        before=before, after=slot_fingerprints(stand_ins=stand_ins)
    )
    assert not explanation, explanation
    assert called(uninstall_calls) == []
    assert process_state_outside_the_slots() == outside_before
    assert [link.state for link in live_doors.links] == [LinkState.STOPPED] * len(live_doors.links)
    assert live_doors.midi_closes.call_count == len(live_doors.live_sources)


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_live_build_past_its_doors_closes_them(mocker, tmp_path):
    """The positive precondition of the invariant: a live build past its doors made them.

    Without it the invariant's door check could pass by never meeting a door.
    """
    live_doors = watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert len(live_doors.links) == 1
    assert len(live_doors.live_sources) == 1
    assert live_doors.links[0].state is LinkState.STOPPED
    assert live_doors.midi_closes.call_count == 1


@pytest.mark.expected_log('ERROR', 'game.engine', 'Undoing the failed build (queued custom events)')
@pytest.mark.usefixtures('engine_run_environment')
def test_an_undo_step_that_raises_is_logged_and_the_others_still_run(mocker, tmp_path, caplog):
    """The build's own failure goes on; a step failing does not leave the doors open."""
    live_doors = watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)
    mocker.patch(
        'glitchygames.engine.game_engine.put_back_custom_events', side_effect=OSError('planted')
    )

    with caplog.at_level(logging.ERROR, logger='game.engine'):
        fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert 'Undoing the failed build (queued custom events) failed' in caplog.text
    assert live_doors.links[0].state is LinkState.STOPPED
    assert live_doors.midi_closes.call_count == 1


def test_there_is_no_display_mode_to_put_back_without_a_display_surface(mocker):
    """A display started with no mode set has no size to read or reopen."""
    mocker.patch.object(pygame.display, 'get_surface', return_value=None)

    assert _display_mode_now() is None
    # Nothing to put back, whatever the build did
    _put_the_display_mode_back(mode=None)


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_closes_the_live_doors_when_the_ai_link_cannot_be_made(mocker, tmp_path):
    """The live doors exist before the link: a link that raises still leaves their ports closed."""
    live_doors = watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)
    mocker.patch(
        'glitchygames.engine.game_engine.create_link', side_effect=PlantedBuildFailureError
    )

    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(PlantedBuildFailureError):
        GoldenTraceEngine(game=QuickGame)

    assert len(live_doors.live_sources) == 1
    assert live_doors.midi_closes.call_count == 1


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_stands_keeps_nothing_to_undo(mocker, tmp_path):
    """The undo steps hold the dropped events and the doors: none outlives a built engine."""
    watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)
    post_input_event(event=pygame.event.Event(pygame.USEREVENT, number=1))
    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)

    assert engine.undo_if_the_build_fails == []


@pytest.mark.usefixtures('engine_run_environment')
def test_a_window_mode_changed_at_the_same_size_is_put_back(mocker):
    """A mode set at the same size (not only another size) is the earlier run's to keep.

    The dummy driver reports no window flags (``get_flags`` is the same for every mode it is
    given: measured 2026-12-28), so the display's reading is the stand-in here, as the real
    drivers' answers differ.
    """
    earlier_mode = _DisplayMode(size=(320, 240), flags=pygame.RESIZABLE)
    changed_mode = _DisplayMode(size=(320, 240), flags=0)
    mocker.patch.object(game_engine_module, '_display_mode_now', return_value=changed_mode)
    set_mode = mocker.patch.object(
        game_engine_module,
        'set_display_mode',
        return_value=required(pygame.display.get_surface(), what='the display'),
    )

    _put_the_display_mode_back(mode=earlier_mode)

    set_mode.assert_called_once_with(size=(320, 240), flags=pygame.RESIZABLE)


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize(
    ('failure_point', 'build_opens_the_display'),
    [('_register_quit_with_pygame', 0), ('_partition_a_host_now', 1)],
)
def test_a_failed_build_that_left_the_display_as_it_was_does_not_reopen_it(
    mocker, failure_point, build_opens_the_display
):
    """Only a changed display is reopened: the build's own opening is the only one made."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    set_mode = mocker.spy(game_engine_module, 'set_display_mode')

    fail_a_build(mocker=mocker, failure_point=failure_point, replay=None)

    assert set_mode.call_count == build_opens_the_display


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_leaves_its_doors_to_its_run(mocker, tmp_path):
    """Only a failed build closes its doors: a built engine's stay open until its teardown."""
    live_doors = watch_the_live_doors_a_build_makes(mocker=mocker, tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)

    assert engine.ai_link is live_doors.links[0]
    assert live_doors.links[0].state is not LinkState.STOPPED
    assert live_doors.midi_closes.call_count == 0


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_puts_the_earlier_engines_display_size_back(mocker):
    """A build that opens the display at its own size, then fails, leaves the earlier size."""
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    screen = required(pygame.display.get_surface(), what='the earlier engine display')
    assert screen.get_size() == (320, 240)

    fail_a_build(
        mocker=mocker,
        failure_point='_partition_a_host_now',
        replay=None,
        resolution=FAILING_BUILD_RESOLUTION,
    )

    assert pygame.display.get_surface() is screen
    assert screen.get_size() == (320, 240)
    assert earlier_run.engine.scene_manager.screen is screen


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_keeps_the_display_size_it_asked_for(mocker):
    """The size is put back only on a failure: a built engine's window is its own size."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    with command_line(['--headless', '--resolution', FAILING_BUILD_RESOLUTION]):
        GoldenTraceEngine(game=QuickGame)

    assert required(pygame.display.get_surface(), what='the display').get_size() == (400, 300)


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('failure_point', ['initialize_display', '_partition_a_host_now'])
def test_a_failed_build_puts_the_earlier_runs_queued_custom_events_back(mocker, failure_point):
    """The build drops them (BUGS.md #276), so a failed one gives them back, in order."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    for number in range(3):
        post_input_event(event=pygame.event.Event(pygame.USEREVENT, number=number))

    fail_a_build(mocker=mocker, failure_point=failure_point, replay=None)

    assert [event['number'] for event in queued_custom_events()] == [0, 1, 2]


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_still_drops_the_queued_custom_events(mocker):
    """BUGS.md #276 stands: only a failed build gives the events back."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    post_input_event(event=pygame.event.Event(pygame.USEREVENT, number=1))

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert queued_custom_events() == []


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_write_left_unrestored_is_found(mocker, tmp_path):
    """The plant: the streams' capture puts nothing back, so the failed build's seed stays."""
    replay = record_a_run(tmp_path=tmp_path)
    stand_ins = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).stand_ins
    mocker.patch.object(ENGINE_RANDOM_STATE_SLOT, 'capture', capture_nothing_in_place)
    before = slot_fingerprints(stand_ins=stand_ins)

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=replay)

    assert changed_slots(before=before, after=slot_fingerprints(stand_ins=stand_ins)) == [
        ENGINE_RANDOM_STATE_SLOT.name
    ]


@pytest.mark.usefixtures('engine_run_environment')
def test_a_snapshot_whose_key_states_were_read_is_fingerprinted():
    """The process's idle snapshot, its key states once read, is fingerprinted, not refused.

    ``InputSnapshot.pressed_keys`` is cached on first read, and pygame-ce's ``ScancodeWrapper``
    refuses iteration. Any earlier test on the worker that asked ``IDLE_INPUT`` for a key left
    one in its ``__dict__``, and the invariant then raised ``TypeError`` in every case: Bundle 4's
    shuffled gate, seed 387137117 (bugs/2026-12-21-the-invariant-could-not-read-key-states.md).
    """
    pygame.init()
    assert IDLE_INPUT.key_pressed(pygame.K_a) is False  # as an earlier test may have
    assert 'pressed_keys' in vars(IDLE_INPUT)

    assert fingerprint(IDLE_INPUT) == fingerprint(IDLE_INPUT)


def test_a_deque_write_left_unrestored_during_the_build_is_found(mocker):
    """The fingerprint reads a deque's items and bound: a write no capture puts back is seen.

    The performance managers' capture is planted back to their items only (as before
    ``AdaptiveClamping.capture_state``), and the planted step adds an FPS sample to the earlier
    run's history, a deque, then fails.
    """
    stand_ins = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).stand_ins
    fps_history = AdaptiveClamping()._fps_history
    mocker.patch.object(PERFORMANCE_MANAGERS_SLOT, 'capture', capture_dict_items)
    before = slot_fingerprints(stand_ins=stand_ins)

    def add_a_sample_then_fail(*_arguments: object, **_keywords: object) -> None:
        fps_history.append(60.0)
        raise PlantedBuildFailureError

    mocker.patch.object(GoldenTraceEngine, '_partition_a_host_now', add_a_sample_then_fail)
    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(PlantedBuildFailureError):
        GoldenTraceEngine(game=QuickGame)

    # Other slots reach the same manager (the engine and the scene manager hold it), so they
    # change too; the managers' own slot is the one whose capture was planted
    assert PERFORMANCE_MANAGERS_SLOT.name in changed_slots(
        before=before, after=slot_fingerprints(stand_ins=stand_ins)
    )


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('stream_kind', ['random', 'numpy'])
def test_a_draw_from_a_stream_during_the_build_is_found(mocker, stream_kind):
    """The fingerprint reads a stream's state: a draw the build makes, restore or not, is seen.

    A stream's state is in C (no attributes): read by ``getstate()`` and a numpy generator's
    ``bit_generator.state``. The planted step draws from one of the earlier run's streams, then
    fails; the streams' restore puts the same objects back, not their state, so the draw shows.
    """
    stand_ins = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).stand_ins
    # The earlier run's own streams: by the planted step the build has reseeded the context's
    earlier_stream = random_stream('earlier run')
    earlier_numpy_stream = numpy_stream('earlier run')
    before = slot_fingerprints(stand_ins=stand_ins)

    def draw_then_fail(*_arguments: object, **_keywords: object) -> None:
        if stream_kind == 'random':
            earlier_stream.random()
        else:
            earlier_numpy_stream.random()
        raise PlantedBuildFailureError

    mocker.patch.object(GoldenTraceEngine, '_partition_a_host_now', draw_then_fail)
    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(PlantedBuildFailureError):
        GoldenTraceEngine(game=QuickGame)

    assert changed_slots(before=before, after=slot_fingerprints(stand_ins=stand_ins)) == [
        ENGINE_RANDOM_STATE_SLOT.name
    ]


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_replay_build_leaves_no_font_pin_and_the_earlier_seed(mocker, tmp_path):
    """The replay's pins and seed (start_replay's writes) go with the failed build."""
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--random-seed', '7']):
        GoldenTraceEngine(game=QuickGame)

    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=replay)

    assert pinned_font(font_id='vera') is None
    assert engine_random_seed() == 7


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_replay_build_gives_its_internal_post_owner_back(mocker, tmp_path):
    """The replay's tracking owner is given back: tracking can stop again after the failure.

    A replay build adds an owner on top of the run's (its sources' tracking), so before the fix
    each failed replay build left one more owner. Recorded in
    bugs/2026-12-21-failed-engine-build-left-its-writes-in-the-context.md. A live build resets
    the count before taking its owner, so only a replay showed the leak.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)
    owners_before = current_context().value(slot=INTERNAL_POSTS_SLOT).owner_count

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=replay)

    assert current_context().value(slot=INTERNAL_POSTS_SLOT).owner_count == owners_before


@pytest.mark.usefixtures('engine_run_environment')
def test_the_earlier_engine_is_current_again_after_a_failed_build(mocker):
    """Not cleared to none: the engine that was current before the build is put back."""
    with command_line([*ENGINE_ARGUMENTS]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)

    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=None)

    assert current_engine() is earlier_engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_first_engine_that_fails_leaves_no_engine_current(mocker):
    """With no engine before the build, none is current after it."""
    fail_a_build(mocker=mocker, failure_point='initialize_display', replay=None)

    with pytest.raises(NoRunningEngineError):
        current_engine()


@pytest.mark.usefixtures('engine_run_environment')
def test_a_change_the_active_scene_asked_for_is_put_back_after_a_failed_build(mocker):
    """begin_run forgets the earlier run's asked changes; a failed build asks them again."""
    engine = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).engine
    scene = engine.scene_manager.active_scene
    assert scene is not None
    takeover = (None, None)
    departure = (None, None)
    scene.takeover_asked_for = takeover
    scene.change_after_takeover = departure

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert scene.takeover_asked_for is takeover
    assert scene.change_after_takeover is departure


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_puts_the_earlier_runs_audio_engine_and_journal_back_open(mocker):
    """Detached by the build, but closed only once it cannot fail: so never, here."""
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    engine, journal = earlier_run.engine, earlier_run.journal
    audio_engine = existing_audio_engine()

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert audio_engine is not None
    assert existing_audio_engine() is audio_engine
    assert not audio_engine._closed
    # Read directly: the public property answers None until the scene's first logic frame
    assert SceneManager()._instant_replay_journal is journal
    assert not journal._is_closed
    assert current_engine() is engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_leaves_the_earlier_runs_sound_going_on_unheard(mocker):
    """The one write a failed build keeps: the earlier run's voices faded out of the mixer.

    The build fades them as it begins (a host's partition needs the mixer quiet, BUGS.md #145),
    which no restore can undo: the engine is back open and its voices go on by frame time, as
    the game sees them, but nothing under way is heard again; its next plays are heard.
    """
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    assert audio_engine is not None
    scene = earlier_run.engine.scene_manager.active_scene
    handle = audio_engine.play(Instrument(wave='sine'), pitch='A4', length=4.0)
    audio_engine.update(dt=0.0, active_scene=scene, previous_scene=None, active_transitions=())
    assert handle is not None
    assert pygame.mixer.get_busy()

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert existing_audio_engine() is audio_engine
    assert not audio_engine._closed
    assert handle.is_playing
    # The fade is 50 ms of the mixer's own time: waited for, at most a second
    for _poll in range(100):
        if not pygame.mixer.get_busy():
            break
        clock.raw_sleep(0.01)
    assert not pygame.mixer.get_busy()
    # Its next play is heard
    next_handle = audio_engine.play(Instrument(wave='sine'), pitch='A4', length=4.0)
    audio_engine.update(dt=0.0, active_scene=scene, previous_scene=None, active_transitions=())
    assert next_handle is not None
    assert next_handle.is_playing
    assert pygame.mixer.get_busy()


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_closes_the_earlier_runs_audio_engine_and_journal(mocker):
    """The success path: the next run starts without them, and both are closed."""
    journal = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker).journal
    audio_engine = existing_audio_engine()

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert audio_engine is not None
    assert audio_engine._closed
    assert existing_audio_engine() is not audio_engine
    assert journal._is_closed
    assert SceneManager()._instant_replay_journal is None


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_around_an_inner_build_that_succeeded_puts_both_back_open(mocker):
    """A game flag tool builds its own engine inside the outer build, then exits (SystemExit).

    The inner build succeeds, but it is not the outermost: the earlier run's audio engine and
    journal, which it detached, wait for the outer build, whose failure puts them back open
    (before the fix the inner build closed them, and the outer restore handed them back closed).
    """
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    inner_engines: list[GoldenTraceEngine] = []

    def build_an_engine_then_exit(*_arguments: object, **_keywords: object) -> None:
        inner_build = mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool')
        with command_line([*ENGINE_ARGUMENTS]):
            inner_engines.append(GoldenTraceEngine(game=QuickGame))
        mocker.stop(inner_build)
        raise SystemExit(0)

    mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool', build_an_engine_then_exit)
    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(SystemExit):
        GoldenTraceEngine(game=QuickGame)

    assert len(inner_engines) == 1
    assert audio_engine is not None
    assert existing_audio_engine() is audio_engine
    assert not audio_engine._closed
    assert SceneManager()._instant_replay_journal is earlier_run.journal
    assert not earlier_run.journal._is_closed
    assert current_engine() is earlier_run.engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_around_an_inner_build_closes_the_earlier_run_once_it_succeeds(mocker):
    """Both builds succeed: the outermost closes what both detached, each once, at its end."""
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    closed_when_the_inner_build_returned: list[bool] = []

    def build_an_engine(*_arguments: object, **_keywords: object) -> None:
        inner_build = mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool')
        with command_line([*ENGINE_ARGUMENTS]):
            GoldenTraceEngine(game=QuickGame)
        mocker.stop(inner_build)
        assert audio_engine is not None
        closed_when_the_inner_build_returned.append(audio_engine._closed)
        closed_when_the_inner_build_returned.append(earlier_run.journal._is_closed)

    mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool', build_an_engine)
    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert closed_when_the_inner_build_returned == [False, False]
    assert audio_engine is not None
    assert audio_engine._closed
    assert earlier_run.journal._is_closed


@pytest.mark.expected_log(
    'ERROR', 'game.engine', "Closing the earlier run's instant-replay journal failed"
)
@pytest.mark.usefixtures('engine_run_environment')
def test_a_close_that_raises_still_closes_the_other_and_keeps_the_new_engine(mocker):
    """Past the commit point: the journal's close raising is logged; the audio engine closes."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    journal_close = mocker.patch.object(
        InstantReplayJournal, 'close', side_effect=OSError('planted')
    )

    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)

    assert audio_engine is not None
    assert audio_engine._closed
    assert current_engine() is engine
    journal_close.assert_called_once_with()


@pytest.mark.usefixtures('engine_run_environment')
def test_an_interrupted_close_still_closes_the_other_and_leaves_no_engine_current(mocker):
    """Ctrl-C in a close: the rest still close, then the new engine stops being current."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    mocker.patch.object(InstantReplayJournal, 'close', side_effect=KeyboardInterrupt)

    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(KeyboardInterrupt):
        GoldenTraceEngine(game=QuickGame)

    assert audio_engine is not None
    assert audio_engine._closed
    with pytest.raises(NoRunningEngineError):
        current_engine()


# The game flag tools that build their own engine inside the outer build, then end it (SystemExit)
NESTING_TOOLS = [
    pytest.param('--record-golden-trace', id='golden-trace', marks=pytest.mark.draws_frames),
    pytest.param('--record-session', id='record-session', marks=pytest.mark.draws_frames),
]


@pytest.mark.usefixtures('engine_run_environment')
@pytest.mark.parametrize('tool', NESTING_TOOLS)
def test_a_real_game_flag_tool_inside_a_failed_build_leaves_every_slot_as_it_found_it(
    mocker, tmp_path, tool
):
    """The real tool builds its own engine inside the outer one, which then ends (SystemExit).

    The inner build succeeds and the tool's harness installs and uninstalls its own scene
    manager (``GoldenTraceSceneManager``), which resets the earlier one's ``_initialized``: the
    outer restore puts every slot back, so the next ``SceneManager()`` answers the earlier
    manager with its run state and journal, the journal still open.
    """
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    before = slot_fingerprints(stand_ins=earlier_run.stand_ins)
    arguments = [
        *ENGINE_ARGUMENTS,
        tool,
        str(tmp_path / 'tool.jsonl.gz'),
        '--input-script',
        'glitchygames.replay.tools.golden_traces:InputScript',
        '--frame-count',
        '1',
    ]

    with command_line(arguments), pytest.raises(SystemExit):
        GoldenTraceEngine(game=QuickGame)

    explanation = unchanged_or_explained(
        before=before, after=slot_fingerprints(stand_ins=earlier_run.stand_ins)
    )
    assert not explanation, explanation
    assert SceneManager() is earlier_run.engine.scene_manager
    assert SceneManager()._instant_replay_journal is earlier_run.journal
    assert not earlier_run.journal._is_closed
    assert current_engine() is earlier_run.engine


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_never_tells_the_earlier_runs_doors_they_are_uninstalled(mocker):
    """Told only once the build cannot fail: so never, here (installed and scoped doors)."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    uninstall_calls = watch_the_earlier_doors(mocker=mocker)
    assert {name.split()[0] for name in uninstall_calls} == {'installed', 'scoped'}

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    assert called(uninstall_calls) == []


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_that_succeeds_tells_each_earlier_door_it_is_uninstalled_once(mocker):
    """The success path: every earlier door is retired exactly once, never uninstalled."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    uninstall_calls = watch_the_earlier_doors(mocker=mocker)

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert {name: spy.call_count for name, spy in uninstall_calls.items()} == {
        'installed uninstalled': 0,
        'installed retired_after_a_build': 1,
        'scoped 0 uninstalled': 0,
        'scoped 0 retired_after_a_build': 1,
    }


@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_around_an_inner_build_uninstalls_the_earlier_doors_when_the_outermost_succeeds(
    mocker,
):
    """Nested builds: the doors hear it once, after the outermost build, not the inner one."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    uninstall_calls = watch_the_earlier_doors(mocker=mocker)
    calls_when_the_inner_build_returned: list[int] = []

    def build_an_engine(*_arguments: object, **_keywords: object) -> None:
        inner_build = mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool')
        with command_line([*ENGINE_ARGUMENTS]):
            GoldenTraceEngine(game=QuickGame)
        mocker.stop(inner_build)
        calls_when_the_inner_build_returned.extend(
            spy.call_count for spy in uninstall_calls.values()
        )

    mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool', build_an_engine)
    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert calls_when_the_inner_build_returned == [0, 0, 0, 0]
    assert [spy.call_count for spy in uninstall_calls.values()] == [0, 1, 0, 1]


@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_around_an_inner_build_that_succeeded_uninstalls_no_earlier_door(mocker):
    """A game flag tool's engine builds inside a build that then fails: no door is told."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    uninstall_calls = watch_the_earlier_doors(mocker=mocker)

    def build_an_engine_then_exit(*_arguments: object, **_keywords: object) -> None:
        inner_build = mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool')
        with command_line([*ENGINE_ARGUMENTS]):
            GoldenTraceEngine(game=QuickGame)
        mocker.stop(inner_build)
        raise SystemExit(0)

    mocker.patch.object(GoldenTraceEngine, '_run_game_flag_tool', build_an_engine_then_exit)
    with command_line([*ENGINE_ARGUMENTS]), pytest.raises(SystemExit):
        GoldenTraceEngine(game=QuickGame)

    assert called(uninstall_calls) == []


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_failed_build_leaves_an_earlier_replays_real_input_block_on(mocker, tmp_path):
    """The real door's effect: a replay's block of real input is lifted only if the build stands.

    ``ReplayLifecycle.uninstalled`` restores the blocked state of real input; a failed build
    that had called it left the replay still running with real input let through.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)
    assert earlier_engine.replay_sources is not None
    earlier_engine.replay_sources.lifecycle.real_input_block.block()
    assert earlier_engine.replay_sources.lifecycle.real_input_block.is_active

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    # SDL's blocked flags are the process's and the build reset them: the failed build's
    # restore told the replay, which blocks real input at SDL again
    assert earlier_engine.replay_sources.lifecycle.real_input_block.is_active
    assert pygame.event.get_blocked(pygame.KEYDOWN)

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert not earlier_engine.replay_sources.lifecycle.real_input_block.is_active


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_over_an_earlier_replay_keeps_the_new_runs_post_tracking(mocker, tmp_path):
    """Telling the earlier replay it is uninstalled gives up an owner the build's reset forgot.

    The replay's ``lifecycle.uninstalled`` gives up its internal-post claim. Told late, after the
    new run took its own, it must not switch the new run's tracking off or clear its posts.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]):
        GoldenTraceEngine(game=QuickGame)

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    posts = current_context().value(slot=INTERNAL_POSTS_SLOT)
    assert posts.owner_count == 1
    assert [type(owner) for owner in posts.owners] == [GoldenTraceEngine]


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_telling_an_earlier_replay_it_is_uninstalled_leaves_the_new_runs_blocked_types(
    mocker, tmp_path
):
    """The late restore of the earlier replay's block must not re-allow what the new run blocks.

    The earlier run's game asked for SYSWMEVENT, so its block recorded it as allowed; the new
    run blocks it (``allow_every_event_type``) unless its game asks for it.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)
    assert earlier_engine.replay_sources is not None
    block = earlier_engine.replay_sources.lifecycle.real_input_block
    # The earlier run's game asked for the window system's messages (NATIVE_WINDOW_MESSAGES)
    pygame.event.set_allowed(pygame.SYSWMEVENT)
    block.block()

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    assert pygame.event.get_blocked(pygame.SYSWMEVENT)


@pytest.mark.expected_log(
    'ERROR', 'game.engine', "Closing the earlier run's doors failed; the new run goes on"
)
@pytest.mark.usefixtures('engine_run_environment')
def test_an_earlier_door_whose_uninstall_raises_is_logged_and_the_rest_still_run(mocker):
    """Past the commit point: ``_close_or_log`` logs the failure at ERROR (``LOG.exception``).

    The other earlier door still hears it, and the audio engine and journal still close.
    """
    earlier_run = build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    audio_engine = existing_audio_engine()
    registry = current_context().value(slot=SOURCES_REGISTRY_SLOT)
    scoped_door = registry.scoped[-1]
    scoped_failure = mocker.patch.object(
        scoped_door.lifecycle, 'retired_after_a_build', side_effect=OSError('planted')
    )
    installed_uninstall = mocker.spy(
        required(registry.installed, what='installed doors').lifecycle, 'retired_after_a_build'
    )

    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)

    scoped_failure.assert_called_once_with()
    installed_uninstall.assert_called_once_with()
    assert audio_engine is not None
    assert audio_engine._closed
    assert earlier_run.journal._is_closed
    assert current_engine() is engine


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_a_build_over_an_earlier_replay_leaves_sdls_blocked_types_to_the_new_run(mocker, tmp_path):
    """The late retire of the earlier block calls nothing of SDL's: the new run's choices stand.

    E1 as the reviewer asked: the block recorded SYSWMEVENT as allowed (the earlier game asked
    for it), and the new run blocks it. Every other type the block blocked stays as the new
    run's build left it (allowed by ``allow_every_event_type``).
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)
    assert earlier_engine.replay_sources is not None
    block = earlier_engine.replay_sources.lifecycle.real_input_block
    pygame.event.set_allowed(pygame.SYSWMEVENT)
    block.block()
    set_event_types_allowed = mocker.spy(pygame.event, 'set_allowed')
    retire = mocker.spy(block, 'retire')

    with command_line([*ENGINE_ARGUMENTS]):
        GoldenTraceEngine(game=QuickGame)

    retire.assert_called_once_with()
    assert not block.is_active
    assert pygame.event.get_blocked(pygame.SYSWMEVENT)
    assert not pygame.event.get_blocked(pygame.KEYDOWN)
    # Nothing the retire did reached SDL: the engine's own calls came before it, none after
    assert set_event_types_allowed.call_count >= 1


@pytest.mark.expected_log(
    'ERROR', 'game.engine', "Re-applying the earlier run's doors after a failed build failed"
)
@pytest.mark.usefixtures('engine_run_environment')
def test_a_door_that_raises_when_told_it_is_back_is_logged_and_the_rest_are_told(mocker):
    """After the restore, a door's re-apply raising is logged; the build's failure goes on."""
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    registry = current_context().value(slot=SOURCES_REGISTRY_SLOT)
    installed = required(registry.installed, what='installed doors')
    scoped_door = registry.scoped[-1]
    installed_return = mocker.spy(installed.lifecycle, 'returned_after_a_failed_build')
    scoped_failure = mocker.patch.object(
        scoped_door.lifecycle, 'returned_after_a_failed_build', side_effect=OSError('planted')
    )

    fail_a_build(mocker=mocker, failure_point='_partition_a_host_now', replay=None)

    scoped_failure.assert_called_once_with()
    installed_return.assert_called_once_with()


@pytest.mark.usefixtures('engine_run_environment')
def test_an_inner_build_that_fails_tells_only_the_doors_it_detached_they_are_back(mocker):
    """A failed inner build re-applies its own detached doors, not the outer build's earlier ones.

    The outer build detached the earlier run's doors; its inner build (a game flag tool's
    engine) then detached the outer's new doors and failed. Only those are told they are back:
    the earlier run's are still detached by the outer build, which stands.
    """
    build_an_earlier_engine_with_audio_and_a_journal(mocker=mocker)
    registry = current_context().value(slot=SOURCES_REGISTRY_SLOT)
    earlier_installed = required(registry.installed, what='installed doors')
    earlier_scoped = registry.scoped[-1]
    earlier_installed_return = mocker.spy(
        earlier_installed.lifecycle, 'returned_after_a_failed_build'
    )
    earlier_scoped_return = mocker.spy(earlier_scoped.lifecycle, 'returned_after_a_failed_build')
    lifecycle_return = mocker.spy(NoSourcesLifecycle, 'returned_after_a_failed_build')
    steps_run: list[object] = []

    def build_an_inner_engine_that_fails(engine: object) -> None:
        steps_run.append(engine)
        if len(steps_run) > 1:
            raise PlantedBuildFailureError
        with command_line([*ENGINE_ARGUMENTS]), pytest.raises(PlantedBuildFailureError):
            GoldenTraceEngine(game=QuickGame)

    mocker.patch.object(
        GoldenTraceEngine, '_partition_a_host_now', build_an_inner_engine_that_fails
    )
    with command_line([*ENGINE_ARGUMENTS]):
        engine = GoldenTraceEngine(game=QuickGame)

    assert current_engine() is engine
    earlier_installed_return.assert_not_called()
    earlier_scoped_return.assert_not_called()
    # The inner build detached the outer build's own live doors, and only those come back
    assert lifecycle_return.call_count == 1
    assert lifecycle_return.call_args.args[0] is not earlier_installed.lifecycle


@pytest.mark.draws_frames
@pytest.mark.usefixtures('engine_run_environment')
def test_an_earlier_replays_late_release_leaves_an_open_recorders_claim_in_place(mocker, tmp_path):
    """The release by a non-owner at engine level: a recorder's claim and the new run's stay.

    The earlier replay's claim is its own to give up; an open recorder (another owner) holds
    its claim through the build, and the new run's claim is untouched.
    """
    replay = record_a_run(tmp_path=tmp_path)
    with command_line([*ENGINE_ARGUMENTS, '--replay-trace', str(replay)]):
        earlier_engine = GoldenTraceEngine(game=QuickGame)
    recorder = GameplayRecorder(path=tmp_path / 'open.jsonl.gz', header={})
    posts = current_context().value(slot=INTERNAL_POSTS_SLOT)
    assert any(owner is recorder for owner in posts.owners)
    assert any(owner is earlier_engine.replay_sources for owner in posts.owners)

    with command_line([*ENGINE_ARGUMENTS]):
        new_engine = GoldenTraceEngine(game=QuickGame)

    assert [type(owner) for owner in posts.owners if owner is not recorder] == [GoldenTraceEngine]
    assert any(owner is new_engine for owner in posts.owners)
    assert any(owner is recorder for owner in posts.owners)
    assert not any(owner is earlier_engine.replay_sources for owner in posts.owners)
    recorder.close()
    assert list(posts.owners) == [new_engine]
