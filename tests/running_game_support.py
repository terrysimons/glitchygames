"""A running game in the engine's frame harness, driven by posted input the engine must deliver.

The shared core of every test that drives a real game, scene or widget as a player does: each
event goes through ``recording.post_input_event`` and the engine's own frame delivers it
(``GameEngine.process_events``, through ``HeldPresses``), never ``pygame.event.post`` and never
a handler called by hand (.claude/rules/testing.md, "Input goes through the engine's proxy").
``RunningGame.run_frame`` fails a frame whose posted input the engine did not deliver
(``UndeliveredInputError``), so a test whose input never arrives fails, even one that only
asserts that nothing happened.

Bitmappy's ``RunningEditor`` (src/apps/bitmappy/tests/running_editor_support.py) and the UI
tests' ``RunningWidgets`` (tests/ui/running_widgets_support.py) build on it; a game's or a
demo's own tests run its scene with ``running_game``.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pygame
from pydantic import BaseModel, ConfigDict, Field

from glitchygames.checks import required
from glitchygames.events.mouse import MOUSE_WHEEL_BUTTONS
from glitchygames.input.devices import CONTROLLER_KIND, DeviceDescriptor
from glitchygames.input.input_devices import DeviceLayer, InputMode, dispatched_layer
from glitchygames.recording import post_input_event
from glitchygames.replay.ghosts import GhostSample, GhostSprite, GhostTrack
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.replay.tools.scripted_sessions import PostedPolledInput, polled_input_follows
from glitchygames.testing.keys import qwerty_scancode
from tests.input.stand_in_devices import STAND_IN_PAD

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from pytest_mock import MockerFixture

    from glitchygames.scenes import Scene

# Idle frames that leave a running game with nothing marked to redraw
IDLE_FRAMES = 5
# The side of the ghost and plain sprite add_sprites_without_engine_hooks adds, and their offset
FOREIGN_SPRITE_SIZE = 12
# The game seconds after it is added at which that ghost's track moves on to its second sample
GHOST_SECOND_SAMPLE_SECONDS = 2 / 60
# The world X of that second sample (the first is at FOREIGN_SPRITE_SIZE)
GHOST_SECOND_SAMPLE_WORLD_X = 2.0 * FOREIGN_SPRITE_SIZE


class ExpectedDiscards(BaseModel):
    """Posted events a frame's rules are expected to discard, and why (``RunningGame.run_frame``).

    Attributes:
        events: The events, matched as a delivery is (type and every field posted).
        reason: Why the engine discards them.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    events: tuple[pygame.event.Event, ...]
    reason: str = Field(min_length=1)


class WatchedFrame(BaseModel):
    """What one frame did with the events the engine took (``RunningGame._run_watched_frame``).

    Attributes:
        delivered: The events delivered to the scene.
        discarded: The events the frame's rules discarded (``should_discard``).
        dropped: The events the engine took for delivery but its device dispatch dropped
            (``InputDevices.dispatches``): a layer or device the game does not see.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    delivered: tuple[pygame.event.Event, ...]
    discarded: tuple[pygame.event.Event, ...]
    dropped: tuple[pygame.event.Event, ...]


class UndeliveredInputError(AssertionError):
    """A frame ended with input it was posted that the engine neither delivered nor discarded.

    A test whose input never arrives would pass on any assertion that something did not happen,
    so ``RunningGame.run_frame`` fails it here instead (posted equals delivered, plus what the
    engine's own frame discarded by its rules).
    """


def undelivered_events(
    *, posted: Sequence[pygame.event.Event], delivered: Sequence[pygame.event.Event]
) -> list[pygame.event.Event]:
    """The posted events the engine did not deliver, matched in order.

    A posted event is delivered by the first delivered event after the last match with its type
    and every field it was posted with (pygame may add fields of its own on the way). Other
    delivered events (the engine's own posts) match nothing.

    Returns:
        list[pygame.event.Event]: The posted events with no delivery, in posting order.

    """
    undelivered: list[pygame.event.Event] = []
    # Where the search for the next posted event's delivery starts: after the last one matched
    search_start = 0
    for event in posted:
        match = next(
            (
                index
                for index in range(search_start, len(delivered))
                if delivered[index].type == event.type
                and all(
                    delivered[index].dict.get(name) == value for name, value in event.dict.items()
                )
            ),
            None,
        )
        if match is None:
            undelivered.append(event)
        else:
            search_start = match + 1
    return undelivered


def key_event(
    *, event_type: int, key: int, modifiers: int = 0, unicode: str | None = None
) -> pygame.event.Event:
    """Return a key event for a key, with these modifiers held (none by default).

    The scancode is the key's US QWERTY position (``qwerty_scancode``), so the frame's
    snapshot can follow the key held (``PostedPolledInput``).

    Args:
        event_type: ``KEYDOWN`` or ``KEYUP``.
        key: The key.
        modifiers: The modifiers held (``KMOD_*``).
        unicode: The text the key types, or None for the key's name (pygame's).

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(
        event_type,
        key=key,
        mod=modifiers,
        unicode=pygame.key.name(key) if unicode is None else unicode,
        scancode=qwerty_scancode(key=key),
    )


def controller_button(*, instance_id: int, button: int, pressed: bool) -> pygame.event.Event:
    """Return a controller-layer button press or release, as SDL reports one.

    Returns:
        The CONTROLLERBUTTONDOWN (pressed) or CONTROLLERBUTTONUP event.

    """
    return pygame.event.Event(
        pygame.CONTROLLERBUTTONDOWN if pressed else pygame.CONTROLLERBUTTONUP,
        instance_id=instance_id,
        button=button,
    )


def joystick_button(*, instance_id: int, button: int, pressed: bool) -> pygame.event.Event:
    """Return a joystick-layer button press or release, as SDL reports one.

    Returns:
        The JOYBUTTONDOWN (pressed) or JOYBUTTONUP event.

    """
    return pygame.event.Event(
        pygame.JOYBUTTONDOWN if pressed else pygame.JOYBUTTONUP,
        instance_id=instance_id,
        joy=instance_id,
        button=button,
    )


def pad_button(
    *,
    input_mode: InputMode,
    button: int,
    pressed: bool,
    pad: DeviceDescriptor = STAND_IN_PAD,
) -> pygame.event.Event:
    """Return a pad's button press or release on the layer an input mode dispatches.

    Args:
        input_mode: The run's ``--input-mode``.
        button: The button (a ``CONTROLLER_BUTTON_*`` on the controller layer, the raw number on
            the joystick layer).
        pressed: True for the press, False for the release.
        pad: The pad (the usual mapped stand-in pad by default).

    Returns:
        The event on the layer the engine's own rule dispatches for the pad in this mode
        (``input_devices.dispatched_layer``, rules 1 and 2): in auto mode the controller layer
        for a mapped pad and the joystick layer for an unmapped one, in joystick mode the
        joystick layer, in controller mode the controller layer. A stand-in pad is mapped when
        its descriptor is a ``CONTROLLER_KIND`` one, as the stand-in devices door answers.

    Raises:
        ValueError: The mode hides the pad (an unmapped one in controller mode), so the engine
            would dispatch none of its input.

    """
    layer = dispatched_layer(input_mode=input_mode, mapped=pad.kind == CONTROLLER_KIND)
    if layer is None:
        message = f'--input-mode {input_mode} hides {pad.name}: no layer of it is dispatched'
        raise ValueError(message)
    layer_button = controller_button if layer is DeviceLayer.CONTROLLER else joystick_button
    return layer_button(instance_id=pad.instance_id, button=button, pressed=pressed)


def pad_button_handlers(
    *, input_mode: InputMode, pad: DeviceDescriptor = STAND_IN_PAD
) -> tuple[str, str]:
    """Name a scene's press and release handlers for the layer ``pad_button`` posts a pad on.

    For a test that spies on the scene to show a pad's button arrived: the layer is the one
    ``pad_button`` picks, so the two never disagree.

    Args:
        input_mode: The run's ``--input-mode``.
        pad: The pad (the usual mapped stand-in pad by default).

    Returns:
        The press handler's name, then the release handler's.

    """
    press = pad_button(input_mode=input_mode, button=0, pressed=True, pad=pad)
    if press.type == pygame.CONTROLLERBUTTONDOWN:
        return 'on_controller_button_down_event', 'on_controller_button_up_event'
    return 'on_joy_button_down_event', 'on_joy_button_up_event'


class RunningGame:
    """A running game: its frame manager and active scene, and posting input to a frame."""

    def __init__(self, manager, *, posted_input: PostedPolledInput | None = None) -> None:
        """Hold the frame manager, its active scene and what the snapshots follow.

        Args:
            manager: The frame manager.
            posted_input: The posted input the frame's snapshots show
                (``polled_input_follows``), or None when the snapshots are the live doors' own.

        """
        self.manager = manager
        self.scene = manager.active_scene
        self.posted_input = posted_input
        # Where the frame's snapshot shows the pointer (a motion's ``rel`` is from it). Only a
        # motion moves it, as only a motion moves SDL's polled position and the posted input's
        # (``PostedPolledInput.follow``); a button's ``pos`` does not. ``run_frame`` keeps it from
        # every posted motion, whoever built it
        self.mouse_position: tuple[int, int] = (0, 0)
        # The wheel buttons (4, 5) whose press this game posted and whose release it has not
        self._pressed_wheel_buttons: set[int] = set()

    def run_frame(
        self,
        *frame_events: pygame.event.Event,
        expected_discards: ExpectedDiscards | None = None,
    ) -> None:
        """Post the events as a player's input, then run one frame of the game.

        Each event goes through ``recording.post_input_event``, as any code driving a game from
        outside its logic posts, and the engine's own frame delivers it (``process_events``,
        through ``HeldPresses``): never ``pygame.event.post``, and never a handler called by hand.

        Every posted event must be delivered to the scene in this frame. The engine keeps no
        record of what it delivered (an instant-replay journal and a recording keep the pumped
        batch, before any discard), so the frame watches its public entries, calling straight
        through to them: ``GameEngine.process_events``'s ``should_discard`` answers,
        ``GameEngine.deliver_pygame_event`` and, during each delivery, the device dispatch's
        ``InputDevices.dispatches`` answers. No handler is touched.

        An event the engine takes for delivery is delivered only if the device dispatch lets it
        through: the input event of a layer its device does not dispatch, or of a device the game
        does not see, is dropped there as handled (``GameEngine.process_joystick_event`` and
        ``process_controller_event``; glitchygames/input/input_devices.py, rules 1 and 2), never
        reaching the scene, so it fails the frame as undelivered (a pad event posted on the wrong
        layer for the run's input mode).

        A posted event the frame's rules discarded fails the frame too, but for two:

        - The release of a wheel notch (button 4 or 5) whose press this game posted: the engine
          drops it when no scene owned the notch (``SceneManager._drops_outside_transition``).
        - The events a caller declares, with its reason, in ``expected_discards`` (a discard by
          the frame's rules or a drop by the device dispatch). A declared event that is
          delivered instead fails the frame.

        Args:
            frame_events: The events to post, in order.
            expected_discards: Events this frame's rules are expected to discard, and why.

        Raises:
            AssertionError: The game's ``mouse_position`` is not where the posted input puts
                the frame's pointer (they are one position, kept in two places).

        A posted event not delivered, its discard neither the wheel-notch release nor declared,
        or a declared discard delivered, raises ``UndeliveredInputError`` (``_check_delivery``).

        """
        for event in frame_events:
            if self.posted_input is not None:
                self.posted_input.follow(event)
            post_input_event(event)
            if event.type == pygame.MOUSEMOTION:
                self.mouse_position = (int(event.pos[0]), int(event.pos[1]))
        snapshot_pointer = None if self.posted_input is None else self.posted_input.mouse_position
        if snapshot_pointer is not None and tuple(snapshot_pointer) != self.mouse_position:
            message = (
                f'the game puts the mouse at {self.mouse_position}, '
                f'but the frame will show it at {snapshot_pointer}'
            )
            raise AssertionError(message)
        watched = self._run_watched_frame()
        self._check_delivery(
            posted=frame_events,
            watched=watched,
            expected_discards=expected_discards,
        )

    def _run_watched_frame(self) -> WatchedFrame:
        """Run one frame, noting what the engine delivered, discarded and dropped of its events.

        The watchers are set on the engine instance for the frame only (the device dispatch's
        on the engine's ``input_devices`` for each outermost delivery only), and taken off in a
        ``finally``, so the class's methods (and any patch or spy of them) are what the engine
        has again after the frame, whether it ended or raised.

        Returns:
            What the frame did with the events it took, each list in the engine's order.

        """
        engine = required(self.manager.game_engine, what="the running game's engine")
        process_events = engine.process_events
        deliver = engine.deliver_pygame_event
        delivered: list[pygame.event.Event] = []
        discarded: list[pygame.event.Event] = []
        dropped: list[pygame.event.Event] = []
        # The device dispatch's answers for each delivery in progress, innermost last (the
        # scene manager may deliver held motion during a delivery)
        dispatch_answers: list[list[bool]] = []

        def watched_processing(
            *, should_discard: Callable[[pygame.event.Event], bool] | None = None
        ) -> bool:
            def watched_discard(event: pygame.event.Event) -> bool:
                is_discarded = should_discard is not None and should_discard(event)
                if is_discarded:
                    discarded.append(event)
                return is_discarded

            return process_events(should_discard=watched_discard)

        def watched_delivery(*, pygame_event: pygame.event.Event) -> bool:
            # Noted before it runs, so a delivery made during it comes after it, as it happened
            position = len(delivered)
            delivered.append(pygame_event)
            outermost = not dispatch_answers
            devices = engine.input_devices
            dispatches = devices.dispatches

            def watched_dispatches(*, event_type: int, instance_id: int | None) -> bool:
                answer = dispatches(event_type=event_type, instance_id=instance_id)
                dispatch_answers[-1].append(answer)
                return answer

            if outermost:
                devices.dispatches = watched_dispatches
            dispatch_answers.append([])
            try:
                return deliver(pygame_event=pygame_event)
            finally:
                answers = dispatch_answers.pop()
                if outermost:
                    del devices.dispatches
                if False in answers:
                    del delivered[position]
                    dropped.append(pygame_event)

        engine.process_events = watched_processing
        engine.deliver_pygame_event = watched_delivery
        try:
            self.manager.run_frame()
        finally:
            del engine.process_events
            del engine.deliver_pygame_event
        return WatchedFrame(
            delivered=tuple(delivered), discarded=tuple(discarded), dropped=tuple(dropped)
        )

    def _check_delivery(
        self,
        *,
        posted: Sequence[pygame.event.Event],
        watched: WatchedFrame,
        expected_discards: ExpectedDiscards | None,
    ) -> None:
        """Fail a frame whose posted input was not delivered, but for the accepted discards.

        Raises:
            UndeliveredInputError: A posted event was not delivered, and its discard or drop was
                neither the wheel-notch release nor declared; or a declared discard was
                delivered.

        """
        delivered = watched.delivered
        declared = () if expected_discards is None else expected_discards.events
        declared_but_delivered = [
            event
            for event in declared
            if not undelivered_events(posted=[event], delivered=delivered)
        ]
        if declared_but_delivered:
            message = f'declared as discarded, but delivered: {declared_but_delivered}'
            raise UndeliveredInputError(message)
        unaccepted: list[str] = []
        for event in undelivered_events(posted=posted, delivered=delivered):
            was_discarded = not undelivered_events(posted=[event], delivered=watched.discarded)
            was_dropped = not undelivered_events(posted=[event], delivered=watched.dropped)
            is_declared = not undelivered_events(posted=[event], delivered=declared)
            if was_dropped:
                if not is_declared:
                    unaccepted.append(
                        f'{event} (dropped by the device dispatch: a layer or device the game '
                        'does not see, and no discard was declared)'
                    )
            elif not was_discarded:
                unaccepted.append(f'{event} (neither delivered nor discarded)')
            elif not (self._is_released_wheel_notch(event) or is_declared):
                unaccepted.append(f'{event} (discarded, and no discard was declared)')
        for event in posted:
            self._note_wheel_notch(event)
        if unaccepted:
            message = f'posted, but not delivered this frame: {", ".join(unaccepted)}'
            raise UndeliveredInputError(message)

    def _is_released_wheel_notch(self, event: pygame.event.Event) -> bool:
        """Say whether an event is the release of a wheel notch this game posted the press of.

        Returns:
            True for such a release.

        """
        return (
            event.type == pygame.MOUSEBUTTONUP
            and event.dict.get('button') in MOUSE_WHEEL_BUTTONS
            and event.button in self._pressed_wheel_buttons
        )

    def _note_wheel_notch(self, event: pygame.event.Event) -> None:
        """Note a posted press or release of a wheel button (4 or 5)."""
        if event.dict.get('button') not in MOUSE_WHEEL_BUTTONS:
            return
        if event.type == pygame.MOUSEBUTTONDOWN:
            self._pressed_wheel_buttons.add(event.button)
        elif event.type == pygame.MOUSEBUTTONUP:
            self._pressed_wheel_buttons.discard(event.button)

    def motion_to(
        self, position: tuple[int, int], *, buttons: tuple[int, int, int] = (0, 0, 0)
    ) -> pygame.event.Event:
        """A mouse motion from where the mouse is to a screen position, which it then is at.

        Returns:
            pygame.event.Event: The motion.

        """
        motion = pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=position,
            rel=(position[0] - self.mouse_position[0], position[1] - self.mouse_position[1]),
            buttons=buttons,
        )
        self.mouse_position = position
        return motion

    def controller_press(self, *, instance_id: int, button: int) -> None:
        """Press and release a controller-layer button in one frame."""
        self.run_frame(
            controller_button(instance_id=instance_id, button=button, pressed=True),
            controller_button(instance_id=instance_id, button=button, pressed=False),
        )

    def key_down_with(self, key: int, *, modifiers: int) -> None:
        """Press a key with modifiers held (held until ``key_up_with``), then run a frame."""
        self.run_frame(key_event(event_type=pygame.KEYDOWN, key=key, modifiers=modifiers))

    def key_up_with(self, key: int, *, modifiers: int) -> None:
        """Release a key pressed with modifiers, then run a frame."""
        self.run_frame(key_event(event_type=pygame.KEYUP, key=key, modifiers=modifiers))

    def key_down(self, key: int, *, unicode: str | None = None) -> None:
        """Press a key (held until ``key_up``), then run a frame.

        Args:
            key: The key.
            unicode: The text the key types, or None for the key's name (pygame's).
        """
        self.run_frame(key_event(event_type=pygame.KEYDOWN, key=key, unicode=unicode))

    def key_up(self, key: int, *, unicode: str | None = None) -> None:
        """Release a key, then run a frame.

        Args:
            key: The key.
            unicode: The text the key typed, or None for the key's name (pygame's).
        """
        self.run_frame(key_event(event_type=pygame.KEYUP, key=key, unicode=unicode))

    def press_key(self, key: int, *, modifiers: int = 0, unicode: str | None = None) -> None:
        """Press and release a key in one frame (typing ``unicode``; None types the key's name)."""
        self.run_frame(
            key_event(event_type=pygame.KEYDOWN, key=key, modifiers=modifiers, unicode=unicode),
            key_event(event_type=pygame.KEYUP, key=key, modifiers=modifiers, unicode=unicode),
        )

    def quits_asked_for_by(self, key: int) -> tuple[int, int]:
        """Press a key, let it go in the next frame, and count the QUITs each half asked for.

        The QUIT events waiting before the press are dropped, and each frame's are taken from
        pygame's queue once it ends, before the next frame runs: the run never ends on them, and
        each is counted once, in the frame whose input posted it.

        Args:
            key: The key.

        Returns:
            The QUIT events the press's frame posted, then the release's.

        """
        pygame.event.clear(eventtype=pygame.QUIT)
        self.key_down(key)
        quits_on_the_press = len(pygame.event.get(eventtype=pygame.QUIT))
        self.key_up(key)
        quits_on_the_release = len(pygame.event.get(eventtype=pygame.QUIT))
        return quits_on_the_press, quits_on_the_release

    def run_frame_taking(self, seconds: float, *frame_events: pygame.event.Event) -> None:
        """Run one frame (``run_frame``) whose dt is ``seconds``, then go back to the run's own.

        The frame time is the harness's setting (``running_game``'s ``frame_seconds``, the
        manager's ``dt``), never the game's: a test of frame-rate independence gives one frame
        a long or short dt here, rather than writing the manager's ``dt`` itself.

        Args:
            seconds: The frame's dt.
            frame_events: The events to post, in order.
        """
        run_seconds = self.manager.dt
        self.manager.dt = seconds
        try:
            self.run_frame(*frame_events)
        finally:
            self.manager.dt = run_seconds

    def settle(self, frames: int = IDLE_FRAMES) -> None:
        """Run idle frames, so whatever was marked to redraw has drawn and been cleared."""
        for _ in range(frames):
            self.run_frame()

    def hold_key(
        self,
        key: int,
        *,
        frames: int,
        with_repeats: bool = True,
        after_each_frame: Callable[[int], None] | None = None,
    ) -> None:
        """Hold a key for ``frames`` frames, as a player does with SDL's key repeat on.

        The key's press is posted in the first frame and its release in the last. With
        ``with_repeats``, SDL's repeats come between, as more presses of the key with no release
        (the engine tells them from a press, ``HeldPresses``): the first ``KEY_REPEAT_DELAY_FRAMES``
        after the press, then one every ``KEY_REPEAT_INTERVAL_FRAMES``. Without, the key is just
        held: the press, then nothing until the release.

        Args:
            key: The key (its scancode is its US QWERTY position, ``key_event``).
            frames: How many frames the hold lasts, the press's and the release's included (2
                or more).
            with_repeats: Post SDL's repeats while the key is held.
            after_each_frame: Called with each frame's index (0 for the press's) after it ran.

        """
        repeat_frames = set(key_repeat_frames(frames=frames)) if with_repeats else set()
        for frame in range(frames):
            frame_events: list[pygame.event.Event] = []
            if frame == 0 or frame in repeat_frames:
                frame_events.append(key_event(event_type=pygame.KEYDOWN, key=key))
            if frame == frames - 1:
                frame_events.append(key_event(event_type=pygame.KEYUP, key=key))
            self.run_frame(*frame_events)
            if after_each_frame is not None:
                after_each_frame(frame)


# SDL's key repeat as a game turns it on (``pygame.key.set_repeat(500, 30)``), in 60 FPS frames:
# the first repeat 30 frames after the press, then one every 2 frames (``RunningGame.hold_key``)
KEY_REPEAT_DELAY_FRAMES = 30
KEY_REPEAT_INTERVAL_FRAMES = 2


def key_repeat_frames(*, frames: int) -> list[int]:
    """Return the frames of a ``RunningGame.hold_key`` of ``frames`` frames that post a repeat.

    Returns:
        The frame indexes, in order.

    """
    return [
        frame
        for frame in range(KEY_REPEAT_DELAY_FRAMES, frames - 1)
        if (frame - KEY_REPEAT_DELAY_FRAMES) % KEY_REPEAT_INTERVAL_FRAMES == 0
    ]


def look_after_each_logic(*, scene: Scene, mocker: MockerFixture, look: Callable[[], None]) -> None:
    """Call ``look`` after each frame's logic (the scene's dt_tick), before its input and render.

    A frame runs the scene's logic, then delivers the input, then renders: a test of what the
    logic left (what collision used) looks here, as a test's frame never stops in between. The
    scene's own dt_tick runs unchanged; the patch ends with the test.

    Args:
        scene: The running scene.
        mocker: The test's mocker.
        look: What to call after each logic step.

    """
    logic = scene.dt_tick

    def logic_then_look(dt: float) -> None:
        logic(dt)
        look()

    mocker.patch.object(scene, 'dt_tick', side_effect=logic_then_look)


class SpritesWithoutEngineHooks(BaseModel):
    """A replay's ghost and a plain pygame sprite, added to a running scene's group.

    Attributes:
        ghost: The engine's ``GhostSprite``, following the scene (glitchygames/replay/ghosts.py,
            rule 5), with none of a ``RootSprite``'s hooks (no ``dt_tick``).
        plain: A ``pygame.sprite.DirtySprite`` with an image: none of the engine's methods.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    ghost: GhostSprite
    plain: pygame.sprite.DirtySprite


def add_sprites_without_engine_hooks(*, scene: Scene) -> SpritesWithoutEngineHooks:
    """Add a ghost and a plain pygame sprite to a scene's ``all_sprites``, as a game may.

    The ghost is added as its docstring tells a game to (``ghost.scene`` set, then added to
    ``all_sprites``). Its track has two visible samples: at the scene's current game time, at
    world (``FOREIGN_SPRITE_SIZE``, ``FOREIGN_SPRITE_SIZE``), and ``GHOST_SECOND_SAMPLE_SECONDS``
    of game time later, at world X ``GHOST_SECOND_SAMPLE_WORLD_X``, so a test can see it follow the
    scene's game time. A scene's group may hold any pygame sprite too
    (glitchygames/sprite_calls.py). A game that ticks its group's sprites must ask each one first
    (bugs/2026-12-19-games-tick-every-sprite-of-their-scene-unasked.md).

    Args:
        scene: The running scene.

    Returns:
        The two sprites added.

    """
    first_sample = GhostSample(
        game_seconds=scene.game_time,
        world_x=float(FOREIGN_SPRITE_SIZE),
        world_y=float(FOREIGN_SPRITE_SIZE),
        appearance={},
        visible=True,
    )
    second_sample = first_sample.model_copy(
        update={
            'game_seconds': scene.game_time + GHOST_SECOND_SAMPLE_SECONDS,
            'world_x': GHOST_SECOND_SAMPLE_WORLD_X,
        }
    )
    ghost = GhostSprite(
        track=GhostTrack(samples=(first_sample, second_sample)),
        image_for=lambda _sample: pygame.Surface((FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE)),
    )
    ghost.scene = scene
    plain = pygame.sprite.DirtySprite()
    plain_image = pygame.Surface((FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE))
    plain.image = plain_image
    plain.rect = plain_image.get_rect(topleft=(FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE))
    scene.all_sprites.add(ghost, plain)
    return SpritesWithoutEngineHooks(ghost=ghost, plain=plain)


class TickingSprite(pygame.sprite.DirtySprite):
    """A plain sprite that counts its ticks and may remove another sprite as it is ticked."""

    def __init__(self) -> None:
        """Make the sprite; ``victim`` is set by the test."""
        super().__init__()
        self.ticks = 0
        self.last_dt = 0.0
        self.victim: pygame.sprite.Sprite | None = None
        image = pygame.Surface((FOREIGN_SPRITE_SIZE, FOREIGN_SPRITE_SIZE))
        self.image = image
        self.rect = image.get_rect()

    def dt_tick(self, dt: float) -> None:
        """Count the tick, note its dt, then remove the victim."""
        self.ticks += 1
        self.last_dt = dt
        if self.victim is not None:
            self.victim.kill()


class RemoverAndVictim(BaseModel):
    """Two ticking sprites in a scene's group: the first's tick removes the second.

    Attributes:
        remover: Ticked first (the lowest layer); its tick removes the victim.
        victim: Ticked second, unless the remover's tick removed it first.

    """

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    remover: TickingSprite
    victim: TickingSprite


def add_a_remover_and_its_victim(*, scene: Scene) -> RemoverAndVictim:
    """Add two ticking sprites to a scene's group, the first removing the second as it is ticked.

    The owner's rule (2026-12-28, "removed means skipped"): a sprite removed by an earlier
    sprite's tick in the same frame gets no tick that frame, as a brick the ball broke.

    Args:
        scene: The running scene.

    Returns:
        The two sprites, the remover first in the group's walk order.

    Raises:
        AssertionError: When the group would walk the victim first (the test would mean nothing).

    """
    remover = TickingSprite()
    victim = TickingSprite()
    remover.victim = victim
    scene.all_sprites.add(remover, layer=-1000)
    scene.all_sprites.add(victim, layer=-999)
    walk = list(scene.all_sprites)
    if walk.index(remover) > walk.index(victim):
        message = 'The remover must be walked before its victim for the test to mean anything'
        raise AssertionError(message)
    return RemoverAndVictim(remover=remover, victim=victim)


class GameStart(BaseModel):
    """How a running game starts: the command line ``running_game_from`` gives the game.

    Attributes:
        random_seed: The run's master seed (``--random-seed``).
        input_mode: The run's ``--input-mode`` (the golden harness's default, joystick).
        stand_in_devices: Devices plugged in from the run's start (tests/input/
            stand_in_devices.py names the usual ones), whose input the test may post.
        extra_arguments: More command-line arguments, as a player gives them
            (``--resolution 1728x972``, the game's own options), after the harness's own, so a
            later one wins (the harness's own ``--resolution 800x480``).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    random_seed: int = 1
    input_mode: InputMode = InputMode.JOYSTICK
    stand_in_devices: tuple[DeviceDescriptor, ...] = ()
    extra_arguments: tuple[str, ...] = ()


@contextlib.contextmanager
def running_game[SceneT: Scene](
    *,
    scene_class: type[SceneT],
    random_seed: int = 1,
    input_mode: InputMode = InputMode.JOYSTICK,
    stand_in_devices: Sequence[DeviceDescriptor] = (),
    frame_seconds: float = 0.0,
) -> Generator[tuple[RunningGame, SceneT]]:
    """Run a game's scene in the engine's frame harness (``running_game_from``).

    Args:
        scene_class: The game's scene class.
        random_seed: The run's master seed (``--random-seed``).
        input_mode: The run's ``--input-mode`` (the golden harness's default, joystick).
        stand_in_devices: Devices plugged in from the run's start (tests/input/
            stand_in_devices.py names the usual ones), whose input the test may post.
        frame_seconds: Each frame's dt (the harness keeps the one it is given; 0 runs frames
            in which no game time passes).

    Yields:
        The running game and its scene, an instance of ``scene_class``.

    """
    start = GameStart(
        random_seed=random_seed, input_mode=input_mode, stand_in_devices=tuple(stand_in_devices)
    )
    with running_game_from(
        scene_class=scene_class, start=start, frame_seconds=frame_seconds
    ) as running:
        yield running


@contextlib.contextmanager
def running_game_from[SceneT: Scene](
    *,
    scene_class: type[SceneT],
    start: GameStart,
    frame_seconds: float = 0.0,
) -> Generator[tuple[RunningGame, SceneT]]:
    """Run a game's scene in the engine's frame harness, its snapshots following the posted input.

    The game starts as ``golden_game`` starts it (temporary saves, the seed, the input mode, the
    stand-in devices plugged in from the start, and any more arguments ``start`` gives), and
    each frame's snapshot shows the posted input (``polled_input_follows``), so a key posted
    down is held, as a player's is.

    Args:
        scene_class: The game's scene class.
        start: How the game starts (its command line).
        frame_seconds: Each frame's dt (the harness keeps the one it is given; 0 runs frames
            in which no game time passes).

    Yields:
        The running game and its scene, an instance of ``scene_class``.

    Raises:
        TypeError: The active scene the game started on is not a ``scene_class``.

    """
    posted_input = PostedPolledInput(descriptors=start.stand_in_devices)
    with (
        golden_game(
            scene_class=scene_class,
            random_seed=start.random_seed,
            input_mode=start.input_mode,
            stand_in_devices=start.stand_in_devices or None,
            extra_arguments=list(start.extra_arguments),
        ) as manager,
        polled_input_follows(posted_input),
    ):
        manager.dt = frame_seconds
        game = RunningGame(manager, posted_input=posted_input)
        if not isinstance(game.scene, scene_class):
            message = f'the game started on {game.scene!r}, not a {scene_class.__name__}'
            raise TypeError(message)
        yield game, game.scene
