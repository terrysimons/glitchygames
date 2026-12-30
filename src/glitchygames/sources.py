"""The engine's doors: every input the engine takes from the outside world.

The engine reads events, frame time, polled input, devices, saves, the clocks and the random seed
only through the active ``EngineSources``. Live play uses ``LiveSources``
(glitchygames/live_sources.py); ``--record-trace`` wraps them in ``RecordingSources``
(glitchygames/recording.py); ``--replay-trace`` installs ``ReplaySources``
(glitchygames/replay/driver.py). Everything downstream of the doors runs unchanged, so a replay
goes through the real engine.

The registry belongs to the current engine context (glitchygames.engine_context), like
glitchygames.randomness's streams, so engine code, games and widgets reach the active sources
without an engine reference, and each context has its own doors, frame clock, held events and
observers. ``install_sources`` may only be called before the context's first frame (a run never
mixes live and recorded input); in-game playback pushes
scoped sources on top instead (``push_scoped_sources``; glitchygames/replay/playback.py), which
are active until popped (``pop_scoped_sources``). ``GameEngine.__init__`` calls
``reset_sources()`` so each run starts with fresh doors.

This module is a leaf (see the layering rule in plans/2026-10-19-gameplay-replay-core.md, Task
2): any module may import it, and it imports no package module at module level except
glitchygames.randomness and glitchygames.engine_context (both leaves).
"""

from __future__ import annotations

import dataclasses
import weakref
from typing import TYPE_CHECKING, Any, Protocol

from glitchygames.engine_context import (
    ContextSlot,
    SlotRestore,
    capture_list_items,
    current_context,
)
from glitchygames.randomness import engine_random_seed

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    import pygame

    from glitchygames.audio.accounting import AudioFrameAccount

    # Type only: glitchygames.input's package __init__ imports input.rumble, which comes to
    # import this module, so a runtime import here would be a cycle (this module is a leaf)
    from glitchygames.input.devices import (
        DeviceDescriptor,
        DeviceRegistry,
        EnumerationAnswer,
        MidiPortDescriptor,
    )
    from glitchygames.input.state import InputSnapshot
    from glitchygames.scenes import Scene

    # Type only: glitchygames.state's package __init__ imports state.sandbox, which imports
    # this module, so a runtime import here would be a cycle (this module is a leaf);
    # state.manager also imports glitchygames.clock, which imports this module
    from glitchygames.state.manager import SaveManager
    from glitchygames.supervision import ControlEvent


# An event held for the live game, with its origin ('internal' or 'external'; recording.py)
type RedeliveredEvent = tuple[pygame.event.Event, str]


class SourcesAlreadyRunningError(RuntimeError):
    """install_sources() was called after the first frame started."""


class SourcesAlreadyInstalledError(RuntimeError):
    """install_sources() or push_scoped_sources() was given sources already in use.

    Installed, or pushed as scoped sources: using them again would tell them ``lifecycle.installed``
    twice without a ``lifecycle.uninstalled`` between (and ``reset_sources`` would uninstall them
    twice).
    """


class NoScopedSourcesError(RuntimeError):
    """pop_scoped_sources() was called with no scoped sources pushed."""


class SourcesLifecycle(Protocol):
    """What the engine tells sources as they become, stop being and come back as the run's doors.

    One object per sources (``EngineSources.lifecycle``), kept apart from the doors themselves
    so a door's public surface is the doors.
    """

    def installed(self) -> None:
        """Called by install_sources() or push_scoped_sources() when the sources become doors."""
        ...

    def uninstalled(self) -> None:
        """Called by reset_sources() when the sources stop being the run's doors."""
        ...

    def retired_after_a_build(self) -> None:
        """Called once a new run's engine build stands, for the doors that build detached.

        Their ``uninstalled`` told late: drop only what is the sources' own (their claim on
        the post tracker, the music they follow), and touch nothing the process shares (SDL's
        blocked event types, the mixer, a paused music): the new run's build has set those, and
        a late reset would undo its choices.
        """
        ...

    def returned_after_a_failed_build(self) -> None:
        """Called when a build that detached these doors failed and the restore put them back.

        Apply again to the process what the build reset under them (SDL's blocked event types):
        their own state came back with the restore.
        """
        ...


class NoSourcesLifecycle:
    """A lifecycle with nothing to do: live play has no state of its own to start or stop."""

    def installed(self) -> None:
        """Nothing to start."""

    def uninstalled(self) -> None:
        """Nothing to stop."""

    def retired_after_a_build(self) -> None:
        """Nothing of its own to drop."""

    def returned_after_a_failed_build(self) -> None:
        """Nothing to apply again."""


class EngineSources(Protocol):
    """The doors (see the module docstring)."""

    random_seed: int

    @property
    def opened_save_namespaces(self) -> Mapping[str, SaveManager]:
        """Every save store these doors opened so far, by namespace (a recording's header)."""
        ...

    @property
    def captures_scene_starts(self) -> bool:
        """True when scenes constructed now capture their starts (glitchygames/scene_start.py).

        Only while a start can be used: a run recorded with ``--record-trace`` from its start
        (so the first scene's start is in frame 0) and while recording, a ``--rebaseline``
        replay (its new recording holds them) and in-game playback. Live play and a plain replay
        capture nothing.
        """
        ...

    @property
    def stop_requested(self) -> bool:
        """True when the sources want the run to end (a replay reached its end)."""
        ...

    @property
    def lifecycle(self) -> SourcesLifecycle:
        """What happens to these sources as the run's doors come and go (``SourcesLifecycle``)."""
        ...

    def pump_events(self) -> list[pygame.event.Event]:
        """Return the next batch of events (the only read of the event queue)."""
        ...

    def frame_seconds(self, *, measured: float) -> float:
        """Return the frame time logic receives, given the measured start-to-start time."""
        ...

    def performance_frame_seconds(self, *, measured: float, frame_seconds: float) -> float:
        """Return the frame time FPS events and the performance statistics use.

        ``frame_seconds`` is what ``frame_seconds()`` returned for the same measurement: live
        play and a ``--replay-fps recorded`` replay use it, a ``--replay-fps real`` replay uses
        ``measured`` (glitchygames/replay/driver.py).
        """
        ...

    def paced_frame_seconds(self) -> float | None:
        """Return how long the frame starting now is paced to, asked once per frame.

        ``None`` paces to the target FPS as always (live play); ``0.0`` does not pace at all (a
        headless replay: its frame times come from the recording, so waiting would only take
        real time; a watched replay, which paces itself by holding the loop in ``hold_frame``);
        a positive number of seconds paces to that period instead of the target's
        (SceneManager._handle_frame_pacing).
        """
        ...

    def hold_frame(self) -> bool:
        """Return True to run no frame now, asked before each frame starts.

        Live play never holds. A watched replay is driven by its viewer's outer tick
        (glitchygames/replay/viewer.py): a call with no tick open sleeps until the next one (so
        the loop never spins) and reads the viewer's keys; the open tick then answers False for
        each recorded frame its accumulator pays for and True when it closes (also at the start
        screen, while paused but for a step, and at the end or a divergence).
        ``SceneManager.start`` presents the latest frame then instead of running one.
        """
        ...

    @property
    def presents_frames(self) -> bool:
        """False when the frames the loop runs are not presented as they run.

        A watched replay runs its recorded frames in full but presents only the latest, once
        per outer tick of its viewer (glitchygames/replay/viewer.py), as a held frame.
        """
        ...

    @property
    def draws_overlay(self) -> bool:
        """True when ``draw_overlay`` draws anything (a watched replay's status bar).

        ``SceneManager._present_frame`` then presents a copy of each frame with it drawn on,
        as for the debug overlay; when False it never calls ``draw_overlay``.
        """
        ...

    def draw_under_overlays(self, *, surface: pygame.Surface) -> None:
        """Draw what sits under the debug overlay on the presented frame (the onion skin's OLD).

        Called before the debug overlay, only when ``draws_overlay`` is True, so the debug
        overlay's text and boxes stay readable over it. Never on a screenshot or a traced frame
        (SceneManager._present_frame).
        """
        ...

    def draw_overlay(self, *, surface: pygame.Surface) -> None:
        """Draw these doors' own overlay on the presented frame, after the debug overlay.

        Never on a screenshot or a traced frame (SceneManager._present_frame).
        """
        ...

    def input_snapshot(self) -> InputSnapshot:
        """Return this frame's polled input, asked once per frame right after the first pump."""
        ...

    def devices(self) -> DeviceRegistry:
        """Return the device registry (every joystick/controller enumeration and opening)."""
        ...

    def saves(self, *, namespace: str) -> SaveManager:
        """Return the save store for ``namespace`` (a game's app name; glitchygames/state)."""
        ...

    def wall_clock_time(self) -> datetime:
        """Return the current wall-clock time (timezone-aware UTC); glitchygames/clock.py."""
        ...

    def control_events_for_frame(self, *, frame_number: int) -> list[ControlEvent]:
        """Return the control events to apply at frame ``frame_number``'s supervisor slot.

        Live play has none; a replay returns the ones its recording holds for that frame
        (glitchygames/supervision.py).
        """
        ...

    def end_frame(  # ruff: ignore[too-many-arguments] - the EngineSources door's signature
        self,
        *,
        frame_number: int,
        dt: float,
        scene: Scene | None,
        control_events: list[ControlEvent],
        processing_seconds: float | None = None,
        audio_frame: AudioFrameAccount | None = None,
    ) -> None:
        """Called once after each frame (recording writes it, replay compares it).

        ``control_events`` are the control events recorded in the frame, in order.
        ``processing_seconds`` is the frame's processing time (its work, without presenting,
        without this call and without pacing; ``clock.measured_seconds``): a diagnostic a
        recording writes and a replay may compare (glitchygames/replay/processing.py), never
        served to the game; None when not measured. ``audio_frame`` is the frame's audio work
        (glitchygames/audio/accounting.py; None when the game has no audio engine): a
        measurement only the recording doors write, as ``audio_seconds`` and ``audio_work``,
        never compared or served.
        """
        ...


class SaveStoreOpenedObserver(Protocol):
    """Told each time a game opens a save store (``open_saves``), before it can write to it."""

    def on_save_store_opened(self, *, namespace: str, store: SaveManager) -> None:
        """Look at ``store`` as opened (a scene start in capture snapshots it; scene_start.py).

        Args:
            namespace: The store's namespace (the game's app name).
            store: The store the doors returned.

        """
        ...


class DeviceAnswerObserver(Protocol):
    """Told each answer the devices door gives (glitchygames/input/devices.py), as it is given."""

    def on_device_answer(
        self, *, answer: EnumerationAnswer, opened: DeviceDescriptor | MidiPortDescriptor | None
    ) -> None:
        """Look at one enumeration or open answer (an instant-replay journal keeps it).

        Args:
            answer: The answer given (a failure's carries its ``error``).
            opened: The descriptor of the device or MIDI port an open opened, or of the MIDI
                port it handed back (a port is opened once), else None.

        """
        ...


@dataclasses.dataclass
class _SourcesRegistry:
    installed: EngineSources | None = None
    scoped: list[EngineSources] = dataclasses.field(default_factory=list)
    frames_started: bool = False
    frame_clock_seconds: float = 0.0
    # Events to deliver before the next pump's batch (redeliver_events)
    redelivered_events: list[RedeliveredEvent] = dataclasses.field(default_factory=list)
    # A playback scope's posts still queued as it ended: dropped from the next pump's batch
    # (discard_scope_posts), each as (type, attributes) like the internal-post tracker's
    discarded_scope_posts: list[tuple[int, dict[str, Any]]] = dataclasses.field(
        default_factory=list
    )
    # Weak: an observer nobody else keeps (a scene built and dropped before its setup) goes away
    save_store_observers: weakref.WeakSet[SaveStoreOpenedObserver] = dataclasses.field(
        default_factory=weakref.WeakSet
    )
    device_answer_observers: weakref.WeakSet[DeviceAnswerObserver] = dataclasses.field(
        default_factory=weakref.WeakSet
    )


def _capture_sources_registry(registry: _SourcesRegistry) -> SlotRestore:
    """Capture the context's doors, frame clock, held events and observers.

    Rule 7 of glitchygames/engine_context.py.

    The doors themselves are kept by identity: a build installs new ones, never changes the
    installed ones.

    Args:
        registry: The context's registry.

    Returns:
        Puts it back in place.

    """
    installed = registry.installed
    frames_started = registry.frames_started
    frame_clock_seconds = registry.frame_clock_seconds
    restore_scoped = capture_list_items(registry.scoped)
    restore_redelivered = capture_list_items(registry.redelivered_events)
    restore_discarded = capture_list_items(registry.discarded_scope_posts)
    save_store_observers = list(registry.save_store_observers)
    device_answer_observers = list(registry.device_answer_observers)

    def restore() -> None:
        registry.installed = installed
        registry.frames_started = frames_started
        registry.frame_clock_seconds = frame_clock_seconds
        restore_scoped()
        restore_redelivered()
        restore_discarded()
        registry.save_store_observers.clear()
        registry.save_store_observers.update(save_store_observers)
        registry.device_answer_observers.clear()
        registry.device_answer_observers.update(device_answer_observers)

    return restore


# Each engine context's doors, frame clock, held events and observers, kept in its slot
# of glitchygames.engine_context
SOURCES_REGISTRY_SLOT: ContextSlot[_SourcesRegistry] = ContextSlot(
    name='glitchygames.sources.registry',
    factory=_SourcesRegistry,
    capture=_capture_sources_registry,
)


def _registry() -> _SourcesRegistry:
    """Return the current engine context's registry.

    Returns:
        The registry (made empty on first read).

    """
    return current_context().value(slot=SOURCES_REGISTRY_SLOT)


def active_sources() -> EngineSources:
    """Return the doors in use: scoped sources, else installed ones, else fresh live ones.

    The fresh live sources take the run's master seed from
    ``glitchygames.randomness.engine_random_seed()``, which draws (and sets) one if nothing has
    seeded the engine random streams yet.

    Returns:
        The active sources.

    """
    registry = _registry()
    if registry.scoped:
        return registry.scoped[-1]
    if registry.installed is None:
        # The one function-level import of the door modules, deferred on purpose: this module
        # is a leaf, and live_sources is not. Today live_sources imports only pygame, but later
        # tasks give it the input, devices and saves modules, which import this module, so a
        # top-level import here would become a cycle. It runs only when nothing was installed
        # (unit tests, tools).
        from glitchygames.live_sources import LiveSources

        registry.installed = LiveSources(random_seed=engine_random_seed())
    return registry.installed


def install_sources(*, sources: EngineSources) -> None:
    """Make ``sources`` the run's doors; allowed only before the first frame.

    Sources installed earlier are told they are replaced (``lifecycle.uninstalled``) before the
    new ones are told they are installed (``lifecycle.installed``). Installing the sources that
    are already installed is refused rather than ignored, so ``lifecycle.installed`` never
    runs twice without a ``lifecycle.uninstalled`` between.

    Args:
        sources: The doors to read from.

    Raises:
        SourcesAlreadyRunningError: If a frame has already started.
        SourcesAlreadyInstalledError: If ``sources`` are already the installed sources.

    """
    registry = _registry()
    if registry.frames_started:
        message = 'install_sources() is allowed only before the first frame'
        raise SourcesAlreadyRunningError(message)
    if registry.installed is sources:
        message = 'install_sources() was given the sources that are already installed'
        raise SourcesAlreadyInstalledError(message)
    if registry.installed is not None:
        registry.installed.lifecycle.uninstalled()
    registry.installed = sources
    sources.lifecycle.installed()


def push_scoped_sources(*, sources: EngineSources) -> None:
    """Make ``sources`` the active doors on top of the installed ones (in-game playback).

    Allowed at any time, frames started or not: a playback scope (glitchygames/replay/
    playback.py) serves a recording to a rebuilt scene while the run's doors stay installed
    underneath, and ``pop_scoped_sources`` ends it. ``sources`` are told they are installed
    (``lifecycle.installed``) before they become active.

    Args:
        sources: The scoped doors.

    Raises:
        SourcesAlreadyInstalledError: If ``sources`` are the installed sources or already
            pushed.

    """
    registry = _registry()
    if sources is registry.installed or any(
        scoped_sources is sources for scoped_sources in registry.scoped
    ):
        message = 'push_scoped_sources() was given sources that are already in use'
        raise SourcesAlreadyInstalledError(message)
    sources.lifecycle.installed()
    registry.scoped.append(sources)


def pop_scoped_sources() -> EngineSources:
    """Remove the scoped sources pushed last; they are told they are uninstalled.

    Returns:
        The sources removed.

    Raises:
        NoScopedSourcesError: If no scoped sources are pushed.

    """
    registry = _registry()
    if not registry.scoped:
        message = 'pop_scoped_sources() was called with no scoped sources pushed'
        raise NoScopedSourcesError(message)
    sources = registry.scoped.pop()
    sources.lifecycle.uninstalled()
    return sources


def has_scoped_sources() -> bool:
    """Return True while scoped sources are pushed (a playback scope serves the frame).

    Returns:
        Whether ``active_sources()`` returns scoped sources rather than the installed ones.

    """
    return bool(_registry().scoped)


def is_replaying(*, replay_sources: object | None) -> bool:
    """Return whether a run is playing a recording: its replay sources, or a playback scope.

    In-game playback (a recording played inside a live run) counts as a replay: its scene is
    rebuilt, and a feature that never runs in a replay must stay off.

    Args:
        replay_sources: The run's engine's ``replay_sources`` (None for a live run).

    Returns:
        True for a replay.

    """
    return replay_sources is not None or has_scoped_sources()


def redeliver_events(*, events: list[RedeliveredEvent]) -> None:
    """Deliver ``events`` before the next pump's batch (``take_redelivered_events``).

    A playback scope holds the live game's events that must not be lost (its own posts, the
    player's releases, device events and window, app, clipboard, locale and keyboard layout
    changes) while it plays, then hands them back here as
    it ends (glitchygames/replay/playback.py). They are not read from any door this frame: a
    recording writes them into the frame they are delivered in (its ``redelivered_events``
    field, ``pending_redelivered_events``), and a replay of the session holds and redelivers
    them the same way.

    Args:
        events: Each event with its origin (``'internal'`` or ``'external'``), in the order
            they were pumped.

    """
    _registry().redelivered_events.extend(events)


def pending_redelivered_events() -> list[RedeliveredEvent]:
    """Return the events waiting to be delivered before the next pump's batch (a copy).

    Returns:
        Each event with its origin, in order.

    """
    return list(_registry().redelivered_events)


def take_redelivered_events() -> list[RedeliveredEvent]:
    """Return the events to deliver before the next pump's batch, and forget them.

    ``GameEngine._pump_events`` takes them right after the doors' pump and puts them first in
    the batch it dispatches; a playback scope that begins takes them first, to hold them again
    for the live game.

    Returns:
        Each event with its origin, in order (usually none).

    """
    registry = _registry()
    events = list(registry.redelivered_events)
    registry.redelivered_events.clear()
    return events


def discard_scope_posts(*, posts: list[tuple[int, dict[str, Any]]]) -> None:
    """Drop these posts from the next read of SDL's queue (``without_discarded_scope_posts``).

    A playback scope's scene can post after its frame's last pump (in ``update()``, an event
    handler, a supervisor, its cleanup), so its last posts may still be queued when the scope
    ends (glitchygames/replay/playback.py, rule 4). They are the playback's, never the live
    game's: the live doors' next read of the queue loses them, once each, before anything sees
    the batch (a recording, the instant-replay journal, the game). The scene manager forgets
    them as pending posts too, so they count as nothing posted. A replay of the session drops
    them the same way, as its replayed playback scene posts them again.

    Args:
        posts: Each post as (type, attributes), as the internal-post tracker holds it.

    """
    _registry().discarded_scope_posts.extend(posts)


def without_discarded_scope_posts(*, events: list[pygame.event.Event]) -> list[pygame.event.Event]:
    """Return a batch read from SDL's queue without the discarded scope posts, and forget them.

    The live doors' pump (glitchygames/live_sources.py, the one reader of SDL's queue) calls it
    on every batch: each discarded post drops the first event of the batch with its type and
    attributes, once, and is forgotten either way (one that is not in the batch, its type
    blocked, is never delivered anyway).

    Args:
        events: The batch, in queue order.

    Returns:
        The batch without them (the same list when none are discarded).

    """
    registry = _registry()
    if not registry.discarded_scope_posts:
        return events
    discarded_posts = list(registry.discarded_scope_posts)
    registry.discarded_scope_posts.clear()
    kept_events: list[pygame.event.Event] = []
    for event in events:
        matching_post = (event.type, event.dict)
        if matching_post in discarded_posts:
            discarded_posts.remove(matching_post)
            continue
        kept_events.append(event)
    return kept_events


def mark_frames_started() -> None:
    """Record that the frame loop has started (install_sources is refused from now on)."""
    _registry().frames_started = True


def advance_frame_clock(*, seconds: float) -> None:
    """Add one closed frame's dt to the frame clock (SceneManager._finish_frame)."""
    _registry().frame_clock_seconds += seconds


def observe_save_store_openings(*, observer: SaveStoreOpenedObserver) -> None:
    """Tell ``observer`` of every save store opened from now on (held weakly).

    Args:
        observer: The observer.

    """
    _registry().save_store_observers.add(observer)


def stop_observing_save_store_openings(*, observer: SaveStoreOpenedObserver) -> None:
    """Stop telling ``observer`` of save stores opened (nothing if it was not observing).

    Args:
        observer: The observer.

    """
    _registry().save_store_observers.discard(observer)


def notify_save_store_opened(*, namespace: str, store: SaveManager) -> None:
    """Tell every observer a save store was opened (glitchygames.state.open_saves calls it).

    Args:
        namespace: The store's namespace.
        store: The store the doors returned.

    """
    # A copy: an observer may stop observing while it is told
    for observer in list(_registry().save_store_observers):
        observer.on_save_store_opened(namespace=namespace, store=store)


def observe_device_answers(*, observer: DeviceAnswerObserver) -> None:
    """Tell ``observer`` of every answer the devices door gives from now on (held weakly).

    Args:
        observer: The observer.

    """
    _registry().device_answer_observers.add(observer)


def stop_observing_device_answers(*, observer: DeviceAnswerObserver) -> None:
    """Stop telling ``observer`` of device answers (nothing if it was not observing).

    Args:
        observer: The observer.

    """
    _registry().device_answer_observers.discard(observer)


def notify_device_answer(
    *, answer: EnumerationAnswer, opened: DeviceDescriptor | MidiPortDescriptor | None
) -> None:
    """Tell every observer an answer was given (the device registries call it).

    Args:
        answer: The answer given.
        opened: The descriptor of the device or MIDI port an open opened or handed back, else
            None.

    """
    # A copy: an observer may stop observing while it is told
    for observer in list(_registry().device_answer_observers):
        observer.on_device_answer(answer=answer, opened=opened)


def set_frame_clock_seconds(*, seconds: float) -> None:
    """Set the frame clock (a scene rebuilt from its start; glitchygames/scene_start.py).

    Args:
        seconds: The frame clock's new reading.

    """
    _registry().frame_clock_seconds = seconds


def frame_clock_seconds() -> float:
    """Return the sum of every closed frame's dt this run.

    It replays exactly (dt comes through the frame-time door) and never pauses. Read it through
    glitchygames/clock.py, which re-exports it.

    Returns:
        Seconds.

    """
    return _registry().frame_clock_seconds


def reset_sources(*, leave_uninstalling_to: Callable[[EngineSources], None] | None = None) -> None:
    """Forget the current engine context's sources, frame clock and observers (a new run, a test).

    The installed and scoped sources are uninstalled, and the frame clock, the held events and
    the observers are cleared. Other engine contexts keep all of theirs.

    The frame's polled input is not reset here (this leaf may not import glitchygames.input):
    callers also call glitchygames.input.state.reset_current_input(), which likewise resets the
    current engine context's input only.

    Args:
        leave_uninstalling_to: Called with each of the sources, scoped ones first, in place of
            their ``lifecycle.uninstalled``, which its caller then owns: an engine build leaves it
            until the build has succeeded, because a failed build puts the same sources back
            and ``installed`` is not the inverse of ``uninstalled``
            (``GameEngine.__init__``). None (a new run outside a build, a test): they are told
            now.
    """
    registry = _registry()
    for sources in [*registry.scoped, registry.installed]:
        if sources is None:
            continue
        if leave_uninstalling_to is None:
            sources.lifecycle.uninstalled()
        else:
            leave_uninstalling_to(sources)
    registry.installed = None
    registry.scoped.clear()
    registry.frames_started = False
    registry.frame_clock_seconds = 0.0
    registry.redelivered_events.clear()
    registry.discarded_scope_posts.clear()
    registry.save_store_observers.clear()
    registry.device_answer_observers.clear()
