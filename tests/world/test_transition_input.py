"""Input during a scene transition: presses are discarded, releases and system events delivered.

Stick, trigger and hat motion is neither: the latest value of each axis and hat is held, and
delivered as the ride ends (bugs/2026-12-15-a-trigger-let-go-during-a-transition-stays-held.md).
The invariant over every kind of input, and rides into and out of the pause screen, are
``TestEveryRideEndsInTheDevicesRealState`` in tests/scenes/builtin_scenes/test_pause_screen.py.

Runs real games and scenes headless through the golden-trace harness
(``glitchygames/replay/tools/golden_traces.py``), which steps frames exactly as
``SceneManager.start()`` does, without pacing.
"""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

import pygame
import pytest

from glitchygames.input import ActionMap
from glitchygames.input.devices import JOYSTICK_KIND, DeviceDescriptor
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import (
    FRAME_SECONDS,
    RANDOM_SEED,
    SCREEN_RESOLUTION,
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
    deterministic_environment,
    discard_environment_events,
    press,
    release,
)
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.scenes.scene import (
    TRANSITION_DISCARDED_EVENT_TYPES,
    is_discarded_during_transition,
)
from glitchygames.transitions import FadeTransition
from glitchygames.transitions.elevator import ElevatorTransition
from tests.input.stand_in_devices import install_stand_in_devices
from tests.stand_in_harness_games import ELEVATOR_RIDE_EASING, ELEVATOR_RIDE_SECONDS, Climber

if TYPE_CHECKING:
    from collections.abc import Generator

# Frames to wait for a requested transition to start, and for a ride to finish
TRANSITION_START_FRAME_LIMIT = 10
TRANSITION_END_FRAME_LIMIT = 600

# Frames to settle at spawn, and on the elevator before pressing interact, as the test ran them
# with Clockwork Keep before the elevator stand-in replaced it
SPAWN_SETTLE_FRAMES = 30
ELEVATOR_SETTLE_FRAMES = 20
# Frames watched after the elevator arrives
ARRIVAL_WATCH_FRAMES = 30
# How far a jump lifts the elevator stand-in's rider (pixels)
JUMP_RISE_PIXELS = 20

TEST_FADE_SECONDS = 0.25

# The stick pushes the tests use, against 'move_right' bound at STICK_ACTION_THRESHOLD
STICK_ACTION_THRESHOLD = 0.3
STICK_FULL_RIGHT = 1.0
STICK_CENTRED = 0.05  # Inside DEFAULT_DEADZONE (0.15): a stick at rest
# The right trigger, bound as one at its half-way point. On the joystick layer it rests at -1.0,
# and 0.0 is half pressed (BUGS.md #248)
TRIGGER_AXIS = pygame.CONTROLLER_AXIS_TRIGGERRIGHT
TRIGGER_ACTION_THRESHOLD = 0.5
TRIGGER_AT_REST = -1.0
TRIGGER_HALF_PRESSED = 0.0
TRIGGER_FULLY_PRESSED = 1.0
TEST_JOYSTICK_INSTANCE_ID = 3
# The stand-in joystick the stick and hat tests connect (unmapped: its joystick events dispatch)
TEST_JOYSTICK = DeviceDescriptor(
    kind=JOYSTICK_KIND,
    device_index=0,
    instance_id=TEST_JOYSTICK_INSTANCE_ID,
    name='Transition Test Stick',
    guid=None,
    axis_count=6,
    button_count=2,
    hat_count=1,
    ball_count=0,
)


def new_shared_actions() -> ActionMap:
    """Build the game-level ActionMap both scenes of the generic transition tests share.

    Returns:
        An ActionMap with 'move_right' bound to the right arrow key and the left stick, 'jump'
        to the up arrow and 'fire' to the right trigger.

    """
    actions = ActionMap(input_mode='joystick')
    actions.bind(
        'move_right',
        keyboard=pygame.K_RIGHT,
        controller_axis=(pygame.CONTROLLER_AXIS_LEFTX, STICK_ACTION_THRESHOLD),
    )
    actions.bind('jump', keyboard=pygame.K_UP)
    actions.bind('fire', controller_axis=(TRIGGER_AXIS, TRIGGER_ACTION_THRESHOLD), trigger=True)
    return actions


class ArrivalScene(Scene):
    """The scene a transition goes to; it feeds the shared ActionMap."""

    NAME = 'Arrival'
    VERSION = '1.0'

    # Replaced by running_game, so every test starts with nothing held
    shared_actions: ClassVar[ActionMap] = new_shared_actions()
    hat_values: ClassVar[dict[int, tuple[int, int]]] = {}
    dropped_files: ClassVar[list[tuple[str, str]]] = []
    # Each stick, trigger and hat motion and MIDI message delivered, in order: its axis (or
    # 'hat', or 'midi') and its value
    motions: ClassVar[list[tuple[int | str, object]]] = []

    @override
    def on_key_down_event(self: Self, event: Any) -> None:
        """Feed key presses to the shared ActionMap, then to the base Scene."""
        ArrivalScene.shared_actions.handle_event(event)
        super().on_key_down_event(event)

    @override
    def on_key_up_event(self: Self, event: Any) -> None:
        """Feed key releases to the shared ActionMap, then to the base Scene (quit keys)."""
        ArrivalScene.shared_actions.handle_event(event)
        super().on_key_up_event(event)

    @override
    def on_joy_axis_motion_event(self: Self, event: Any) -> None:
        """Feed stick and trigger motion to the shared ActionMap."""
        ArrivalScene.motions.append((event.axis, event.value))
        ArrivalScene.shared_actions.handle_event(event)

    @override
    def on_drop_file_event(self: Self, event: Any) -> None:
        """Remember which scene received each dropped file."""
        ArrivalScene.dropped_files.append((type(self).__name__, event.file))

    @override
    def on_joy_hat_motion_event(self: Self, event: Any) -> None:
        """Remember each hat's position (the game-level controller state)."""
        ArrivalScene.motions.append(('hat', tuple(event.value)))
        ArrivalScene.hat_values[event.hat] = tuple(event.value)

    @override
    def on_midi_in_event(self: Self, event: Any) -> None:
        """Remember each MIDI message's value."""
        ArrivalScene.motions.append(('midi', event.data2))


class DepartureScene(ArrivalScene):
    """The scene a transition leaves; ``depart()`` starts a fade to an ArrivalScene."""

    NAME = 'Departure'

    def depart(self: Self) -> None:
        """Request a fade to a new ArrivalScene."""
        self.transition_to(
            ArrivalScene(options=self.options), FadeTransition(duration=TEST_FADE_SECONDS)
        )


class EscapePausingScene(DepartureScene):
    """A game that pauses on the ESC key-down, so the ESC release reaches the pause scene."""

    NAME = 'Escape Pausing'

    @override
    def on_key_down_event(self: Self, event: Any) -> None:
        """Pause on ESC; every other key goes to the ArrivalScene handling."""
        if event.key == pygame.K_ESCAPE:
            self.pause()
            return
        super().on_key_down_event(event)


class ElevatorArrivalScene(ArrivalScene):
    """The floor an elevator ride arrives at: its rider jumps on the shared 'jump' action.

    A jump is taken both ways a game takes one: from the press event (as Clockwork Keep jumps)
    and from ``just_pressed`` in dt_tick, which also records whether a jump was ever pressed.
    """

    NAME = 'Elevator Arrival'

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Add the rider."""
        super().__init__(options=options, groups=groups)
        self.rider = Climber()
        self.all_sprites.add(self.rider)
        self.jump_was_just_pressed = False

    def jump(self: Self) -> None:
        """Lift the rider."""
        self.rider.rect.y -= JUMP_RISE_PIXELS
        self.rider.dirty = 1

    @override
    def dt_tick(self: Self, dt: float) -> None:
        """Jump on a 'jump' press seen since the last frame, then start the next frame's."""
        super().dt_tick(dt)
        if ArrivalScene.shared_actions.just_pressed('jump'):
            self.jump_was_just_pressed = True
            self.jump()
        ArrivalScene.shared_actions.begin_frame()

    @override
    def on_key_down_event(self: Self, event: Any) -> None:
        """Jump on the 'jump' press, after the shared ActionMap has seen it."""
        super().on_key_down_event(event)
        if ArrivalScene.shared_actions.get_action(event) == 'jump':
            self.jump()


class ElevatorDepartureScene(DepartureScene):
    """A floor whose interact key (K_w, as Clockwork Keep's) rides the engine's elevator."""

    NAME = 'Elevator Departure'

    @override
    def on_key_down_event(self: Self, event: Any) -> None:
        """Ride the elevator to an ElevatorArrivalScene on K_w."""
        if event.key == pygame.K_w:
            self.transition_to(
                ElevatorArrivalScene(options=self.options),
                ElevatorTransition(duration=ELEVATOR_RIDE_SECONDS, easing=ELEVATOR_RIDE_EASING),
            )
            return
        super().on_key_down_event(event)


def start_game(scene_class: type[Scene], *, with_joystick: bool) -> None:
    """Start a run of a game on the installed scene manager.

    Args:
        scene_class: The game's scene class.
        with_joystick: Connect TEST_JOYSTICK at start.

    """
    with command_line([
        '--windowed',
        '--resolution',
        SCREEN_RESOLUTION,
        '--log-level',
        'warning',
        '--input-mode',
        'joystick',
        '--random-seed',
        str(RANDOM_SEED),
    ]):
        engine = GoldenTraceEngine(game=scene_class)
    if with_joystick:
        install_stand_in_devices(descriptors=[TEST_JOYSTICK])
    engine.install_game(scene_class=scene_class)


@contextlib.contextmanager
def running_game(
    scene_class: type[Scene], *, with_joystick: bool = False
) -> Generator[GoldenTraceSceneManager]:
    """Start a game headless in the harness's deterministic environment.

    Args:
        scene_class: The game's scene class.
        with_joystick: Connect TEST_JOYSTICK (a stand-in, through the devices door) at start,
            so its events reach the active scene.

    Yields:
        The scene manager with the game scene active.

    """
    ArrivalScene.shared_actions = new_shared_actions()
    ArrivalScene.hat_values = {}
    ArrivalScene.dropped_files = []
    ArrivalScene.motions = []
    with (
        tempfile.TemporaryDirectory(prefix='transition-input-saves-') as save_directory,
        deterministic_environment(save_root=Path(save_directory)),
    ):
        manager = GoldenTraceSceneManager.install()
        try:
            start_game(scene_class, with_joystick=with_joystick)
            yield manager
        finally:
            pygame.event.clear()
            GoldenTraceSceneManager.uninstall()


def step(manager: GoldenTraceSceneManager, *events: pygame.event.Event) -> None:
    """Post events, then run one frame.

    Args:
        manager: The running scene manager.
        *events: Events posted before the frame.

    """
    manager.dt = FRAME_SECONDS
    discard_environment_events()
    for event in events:
        post_input_event(event)
    manager.run_frame()


def step_until_transition_starts(manager: GoldenTraceSceneManager) -> None:
    """Run frames until a transition is active."""
    for _ in range(TRANSITION_START_FRAME_LIMIT):
        if manager._active_transition is not None:
            return
        step(manager)
    pytest.fail('The transition never started')


def step_until_transition_ends(manager: GoldenTraceSceneManager) -> None:
    """Run frames until no transition is active."""
    for _ in range(TRANSITION_END_FRAME_LIMIT):
        if manager._active_transition is None:
            return
        step(manager)
    pytest.fail('The transition never ended')


def stick_x(value: float) -> pygame.event.Event:
    """Build a left-stick x motion from the test joystick.

    Args:
        value: The normalized stick position.

    Returns:
        The JOYAXISMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYAXISMOTION,
        instance_id=TEST_JOYSTICK_INSTANCE_ID,
        axis=pygame.CONTROLLER_AXIS_LEFTX,
        value=value,
    )


def trigger(value: float) -> pygame.event.Event:
    """Build a right-trigger motion from the test joystick.

    Args:
        value: The raw joystick-layer position (-1.0 at rest, 1.0 fully pressed).

    Returns:
        The JOYAXISMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYAXISMOTION, instance_id=TEST_JOYSTICK_INSTANCE_ID, axis=TRIGGER_AXIS, value=value
    )


def hat(value: tuple[int, int]) -> pygame.event.Event:
    """Build a hat 0 motion from the test joystick.

    Args:
        value: The hat position.

    Returns:
        The JOYHATMOTION event.

    """
    return pygame.event.Event(
        pygame.JOYHATMOTION, instance_id=TEST_JOYSTICK_INSTANCE_ID, hat=0, value=value
    )


def start_departure(manager: GoldenTraceSceneManager) -> None:
    """Start the fade from the DepartureScene and run until it is active."""
    departure = manager.active_scene
    assert isinstance(departure, DepartureScene)
    departure.depart()
    step_until_transition_starts(manager)


def test_discarded_event_types_are_presses_only():
    """The discard set holds every press and motion type, and no release."""
    assert {
        pygame.KEYDOWN,
        pygame.TEXTINPUT,
        pygame.MOUSEBUTTONDOWN,
        pygame.MOUSEMOTION,
        pygame.MOUSEWHEEL,
        pygame.JOYBUTTONDOWN,
        pygame.JOYAXISMOTION,
        pygame.JOYHATMOTION,
        pygame.JOYBALLMOTION,
        pygame.CONTROLLERBUTTONDOWN,
        pygame.CONTROLLERAXISMOTION,
        pygame.FINGERDOWN,
        pygame.FINGERMOTION,
        pygame.TEXTEDITING,
        pygame.CONTROLLERTOUCHPADDOWN,
        pygame.CONTROLLERTOUCHPADMOTION,
        pygame.MULTIGESTURE,
    } == TRANSITION_DISCARDED_EVENT_TYPES
    released_types = {
        pygame.KEYUP,
        pygame.MOUSEBUTTONUP,
        pygame.JOYBUTTONUP,
        pygame.CONTROLLERBUTTONUP,
        pygame.FINGERUP,
        pygame.CONTROLLERTOUCHPADUP,
    }
    # A drop should land in the arriving scene
    delivered_types = {pygame.DROPFILE, pygame.DROPTEXT}
    assert not released_types & TRANSITION_DISCARDED_EVENT_TYPES
    assert not delivered_types & TRANSITION_DISCARDED_EVENT_TYPES


@pytest.mark.draws_frames
def test_jump_pressed_during_elevator_ride_does_not_jump_on_arrival():
    """A jump key pressed and released mid-ride is not delivered when the ride ends."""
    with running_game(ElevatorDepartureScene) as manager:
        for _ in range(SPAWN_SETTLE_FRAMES):
            step(manager)
        for _ in range(ELEVATOR_SETTLE_FRAMES):
            step(manager)
        step(manager, press(pygame.K_w))
        step(manager, release(pygame.K_w))
        step_until_transition_starts(manager)
        assert isinstance(manager._active_transition, ElevatorTransition)

        step(manager, press(pygame.K_UP))
        step(manager, release(pygame.K_UP))
        step_until_transition_ends(manager)

        arrival_floor = manager.active_scene
        assert isinstance(arrival_floor, ElevatorArrivalScene)
        arrival_y = arrival_floor.rider.rect.y
        highest_y = arrival_y
        for _ in range(ARRIVAL_WATCH_FRAMES):
            step(manager)
            highest_y = min(highest_y, arrival_floor.rider.rect.y)

        # A jump moves the rider up (smaller y); nothing else moves it
        assert not arrival_floor.jump_was_just_pressed
        assert highest_y >= arrival_y


@pytest.mark.draws_frames
def test_key_held_before_transition_and_released_during_it_is_not_held_after():
    """A release mid-transition reaches the ActionMap before the arrival scene's first tick."""
    with running_game(DepartureScene) as manager:
        step(manager, press(pygame.K_RIGHT))
        # Non-transition frames deliver presses as before
        assert ArrivalScene.shared_actions.is_held('move_right')

        start_departure(manager)
        step(manager, release(pygame.K_RIGHT))
        step_until_transition_ends(manager)

        # The arrival scene's first dt_tick runs before that frame's events: nothing may be held
        assert isinstance(manager.active_scene, ArrivalScene)
        assert not ArrivalScene.shared_actions.is_held('move_right')


@pytest.mark.draws_frames
def test_key_pressed_during_transition_is_never_delivered():
    """A press mid-transition is discarded, not queued for the arrival scene."""
    with running_game(DepartureScene) as manager:
        start_departure(manager)
        step(manager, press(pygame.K_RIGHT))
        step_until_transition_ends(manager)
        step(manager)

        assert not ArrivalScene.shared_actions.is_held('move_right')


@pytest.mark.draws_frames
def test_quit_during_transition_quits():
    """A quit event during a transition is processed in that frame."""
    with running_game(DepartureScene) as manager:
        start_departure(manager)
        step(manager, pygame.event.Event(pygame.QUIT))

        assert manager.quit_requested is True


@pytest.mark.draws_frames
def test_controller_disconnect_during_transition_is_processed(mocker):
    """A joystick removal during a transition reaches the engine's joystick manager."""
    with running_game(DepartureScene) as manager:
        assert manager.game_engine is not None
        removed_handler = mocker.patch.object(
            manager.game_engine.joystick_manager, 'on_joy_device_removed_event'
        )
        start_departure(manager)
        removal = pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=7)
        # Post after the environment-event filter (which drops device events)
        manager.dt = FRAME_SECONDS
        discard_environment_events()
        post_input_event(removal)
        manager.run_frame()

        assert manager._active_transition is not None
        removed_handler.assert_called_once()
        assert removed_handler.call_args.args[0].instance_id == 7


@pytest.mark.draws_frames
def test_stick_pushed_before_transition_and_centred_during_it_is_not_held_after():
    """A stick back inside the deadzone mid-transition is a release: it is delivered."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        step(manager, stick_x(STICK_FULL_RIGHT))
        assert ArrivalScene.shared_actions.is_held('move_right')

        start_departure(manager)
        step(manager, stick_x(STICK_CENTRED))
        step_until_transition_ends(manager)

        assert not ArrivalScene.shared_actions.is_held('move_right')


@pytest.mark.draws_frames
def test_stick_pushed_during_transition_acts_on_arrival():
    """A stick still pushed as the fade ends is held in the new scene, and not before.

    The owner's rule (2026-12-15): a stick or trigger still held as a fade ends acts there.
    """
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        step(manager, stick_x(STICK_FULL_RIGHT))
        assert not ArrivalScene.shared_actions.is_held('move_right')

        step_until_transition_ends(manager)
        assert ArrivalScene.shared_actions.is_held('move_right')


@pytest.mark.draws_frames
def test_hat_moved_during_transition_ends_where_it_was_left():
    """A hat centered and then pushed mid-transition is pushed once the ride is over."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        step(manager, hat((1, 0)))
        assert ArrivalScene.hat_values == {0: (1, 0)}

        start_departure(manager)
        step(manager, hat((0, 0)))
        step(manager, hat((0, 1)))
        step_until_transition_ends(manager)
        assert ArrivalScene.hat_values == {0: (0, 1)}


@pytest.mark.draws_frames
def test_trigger_pulled_and_let_go_during_transition_never_fires():
    """A trigger pulled and let go mid-transition is neither held nor pressed on arrival.

    Its samples near 0.0, a stick's rest, are a trigger's half-way point.
    """
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        for value in (-0.5, TRIGGER_HALF_PRESSED, 0.5, TRIGGER_FULLY_PRESSED, 0.5):
            step(manager, trigger(value))
        for value in (TRIGGER_HALF_PRESSED, -0.5, TRIGGER_AT_REST):
            step(manager, trigger(value))
        step_until_transition_ends(manager)

        assert not ArrivalScene.shared_actions.is_held('fire')
        assert not ArrivalScene.shared_actions.just_pressed('fire')
        assert ArrivalScene.shared_actions.axis_value('fire') == pytest.approx(0.0)


@pytest.mark.draws_frames
@pytest.mark.parametrize(
    'samples',
    [
        pytest.param((0.5, TRIGGER_HALF_PRESSED, -0.5, TRIGGER_AT_REST), id='through-half-way'),
        pytest.param((0.4, -0.4, TRIGGER_AT_REST), id='past-half-way-between-samples'),
    ],
)
def test_trigger_held_before_transition_and_let_go_during_it_is_not_held_after(samples):
    """A trigger let go mid-transition is released, whichever samples the pad sent."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        step(manager, trigger(TRIGGER_FULLY_PRESSED))
        assert ArrivalScene.shared_actions.is_held('fire')

        start_departure(manager)
        for value in samples:
            step(manager, trigger(value))
        step_until_transition_ends(manager)

        assert not ArrivalScene.shared_actions.is_held('fire')


@pytest.mark.draws_frames
def test_trigger_still_pulled_as_the_transition_ends_is_fully_pressed():
    """A trigger pulled mid-transition and kept pulled fires on arrival, at its real value."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        for value in (-0.5, TRIGGER_HALF_PRESSED, TRIGGER_FULLY_PRESSED):
            step(manager, trigger(value))
        step_until_transition_ends(manager)

        assert ArrivalScene.shared_actions.is_held('fire')
        assert ArrivalScene.shared_actions.axis_value('fire') == pytest.approx(1.0)


@pytest.mark.draws_frames
def test_each_control_moved_during_transition_arrives_once_with_its_latest_value():
    """Every sample of a ride becomes one motion per axis and hat, in the order last moved."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        step(manager, hat((1, 0)), stick_x(0.5), trigger(TRIGGER_HALF_PRESSED))
        step(manager, trigger(0.5), stick_x(0.25), hat((0, 1)))
        assert ArrivalScene.motions == []

        step_until_transition_ends(manager)
        arrived = [(TRIGGER_AXIS, 0.5), (pygame.CONTROLLER_AXIS_LEFTX, 0.25), ('hat', (0, 1))]
        assert ArrivalScene.motions == arrived

        step(manager)
        assert ArrivalScene.motions == arrived


@pytest.mark.draws_frames
def test_midi_controls_are_delivered_during_a_transition():
    """Only sticks, triggers and hats wait for the ride's end: a MIDI wheel arrives at once."""
    modulation_wheel = {'status': 0xB0, 'data1': 1, 'data3': 0, 'timestamp': 7, 'vice_id': 0}
    with running_game(DepartureScene) as manager:
        start_departure(manager)
        step(manager, pygame.event.Event(pygame.MIDIIN, data2=30, **modulation_wheel))
        assert manager._active_transition is not None
        assert ArrivalScene.motions == [('midi', 30)]

        step(manager, pygame.event.Event(pygame.MIDIIN, data2=40, **modulation_wheel))
        step_until_transition_ends(manager)
        assert ArrivalScene.motions == [('midi', 30), ('midi', 40)]


@pytest.mark.draws_frames
def test_a_second_transition_does_not_repeat_the_first_ones_motion():
    """What one ride held is gone once delivered: the next ride delivers nothing of it."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        step(manager, stick_x(0.5))
        step_until_transition_ends(manager)
        assert ArrivalScene.motions == [(pygame.CONTROLLER_AXIS_LEFTX, 0.5)]

        arrival_scene = manager.active_scene
        assert isinstance(arrival_scene, ArrivalScene)
        arrival_scene.transition_to(
            ArrivalScene(options=arrival_scene.options), FadeTransition(duration=TEST_FADE_SECONDS)
        )
        step_until_transition_starts(manager)
        step_until_transition_ends(manager)

        assert ArrivalScene.motions == [(pygame.CONTROLLER_AXIS_LEFTX, 0.5)]


class HatLeavingArrivalScene(ArrivalScene):
    """An arriving scene that leaves at the first hat motion, and looks which scene is active."""

    NAME = 'Hat Leaving Arrival'

    def __init__(self: Self, options: dict[str, Any] | None = None, groups: Any = None) -> None:
        """Make the scene it leaves for."""
        super().__init__(options=options, groups=groups)
        self.next_level = ArrivalScene(options=options)
        self.active_scene_after_asking: object = None

    @override
    def on_joy_hat_motion_event(self: Self, event: Any) -> None:
        """Ask for the next scene, then note the active one."""
        super().on_joy_hat_motion_event(event)
        assert self.scene_manager is not None
        self.scene_manager.switch_to_scene(self.next_level)
        self.active_scene_after_asking = self.scene_manager.active_scene


@pytest.mark.draws_frames
def test_a_switch_asked_for_by_a_held_motion_waits_for_that_motions_end():
    """Held motion is an event like any other: scenes change after it, never during it."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        departure = manager.active_scene
        assert isinstance(departure, DepartureScene)
        arrival = HatLeavingArrivalScene(options=departure.options)
        departure.transition_to(arrival, FadeTransition(duration=TEST_FADE_SECONDS))
        step_until_transition_starts(manager)
        step(manager, hat((0, 1)))
        step_until_transition_ends(manager)

        assert arrival.active_scene_after_asking is arrival
        assert manager.active_scene is arrival.next_level


class RunEndingArrivalScene(ArrivalScene):
    """An arriving scene that ends the run at the first hat motion it gets."""

    NAME = 'Run Ending Arrival'

    @override
    def on_joy_hat_motion_event(self: Self, event: Any) -> None:
        """Keep the hat's position, then end the run."""
        super().on_joy_hat_motion_event(event)
        assert self.scene_manager is not None
        self.scene_manager.switch_to_scene(None)


@pytest.mark.draws_frames
def test_a_run_ended_by_a_held_motion_delivers_the_rest_of_its_frame():
    """The run ends after the frame, so the stick, held after the hat, still arrives."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        departure = manager.active_scene
        assert isinstance(departure, DepartureScene)
        departure.transition_to(
            RunEndingArrivalScene(options=departure.options),
            FadeTransition(duration=TEST_FADE_SECONDS),
        )
        step_until_transition_starts(manager)
        step(manager, hat((0, 1)), stick_x(0.5))
        for _ in range(TRANSITION_END_FRAME_LIMIT):
            if not manager.should_run_frames():
                break
            step(manager)

        assert manager.should_run_frames() is False
        assert isinstance(manager.active_scene, RunEndingArrivalScene)
        assert ArrivalScene.motions == [('hat', (0, 1)), (pygame.CONTROLLER_AXIS_LEFTX, 0.5)]

        manager.end_frames()
        assert manager.active_scene is None
        assert len(ArrivalScene.motions) == 2


@pytest.mark.draws_frames
def test_a_run_ended_during_a_transition_leaves_no_motion_for_the_next_run():
    """A stick held as one run ended in mid-fade is not delivered by the next run's first fade."""
    with running_game(DepartureScene, with_joystick=True) as manager:
        start_departure(manager)
        step(manager, stick_x(STICK_FULL_RIGHT))
        manager.stop()
        manager.end_frames()
        assert ArrivalScene.motions == []

        start_game(DepartureScene, with_joystick=True)
        start_departure(manager)
        step_until_transition_ends(manager)

        assert type(manager.active_scene) is ArrivalScene
        assert ArrivalScene.motions == []


@pytest.mark.parametrize(
    ('event', 'is_discarded'),
    [
        # Near rest or pushed, a motion waits: only the game knows what its value means
        (pygame.event.Event(pygame.CONTROLLERAXISMOTION, axis=0, value=4000), True),
        (pygame.event.Event(pygame.CONTROLLERAXISMOTION, axis=0, value=-32767), True),
        (pygame.event.Event(pygame.JOYAXISMOTION, axis=0, value=-0.1), True),
        (pygame.event.Event(pygame.JOYAXISMOTION, axis=0, value=0.5), True),
        (pygame.event.Event(pygame.JOYHATMOTION, hat=0, value=(0, 0)), True),
        (pygame.event.Event(pygame.JOYHATMOTION, hat=0, value=(-1, 0)), True),
        (pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a), True),
        (pygame.event.Event(pygame.KEYUP, key=pygame.K_a), False),
    ],
)
def test_motion_of_any_value_and_presses_are_not_delivered_at_once(event, is_discarded):
    """The event's type decides, never an axis's or hat's value; a key's release is delivered."""
    assert is_discarded_during_transition(event) is is_discarded


@pytest.mark.draws_frames
def test_quit_key_pressed_and_released_during_transition_does_not_quit():
    """Q pressed mid-transition is discarded, so its release must not quit."""
    with running_game(DepartureScene) as manager:
        start_departure(manager)
        step(manager, press(pygame.K_q))
        step(manager, release(pygame.K_q))
        step_until_transition_ends(manager)
        step(manager)
        step(manager)

        assert manager.quit_requested is False


@pytest.mark.draws_frames
def test_quit_key_pressed_before_transition_and_released_during_it_does_not_quit():
    """The arriving scene never saw the Q press, so the release reaching it does not quit.

    The departing scene saw the press but was cleaned up before the release; quitting from a
    scene that only sees half a key stroke would act on input meant for a scene that is gone.
    """
    with running_game(DepartureScene) as manager:
        step(manager, press(pygame.K_q))
        start_departure(manager)
        step(manager, release(pygame.K_q))
        step_until_transition_ends(manager)
        step(manager)
        step(manager)

        assert manager.quit_requested is False


@pytest.mark.draws_frames
def test_quit_key_pressed_and_released_in_a_scene_quits():
    """Outside transitions, Q pressed and released in the same scene quits as before."""
    with running_game(DepartureScene) as manager:
        step(manager, press(pygame.K_q))
        step(manager, release(pygame.K_q))
        step(manager)

        assert manager.quit_requested is True


@pytest.mark.draws_frames
def test_file_dropped_during_transition_lands_in_the_arriving_scene():
    """A drop is not a press: it is delivered, to the scene that will be active."""
    with running_game(DepartureScene) as manager:
        start_departure(manager)
        step(manager, pygame.event.Event(pygame.DROPFILE, file='sprite.toml', window_id=0))

        assert manager._active_transition is not None
        assert ArrivalScene.dropped_files == [('ArrivalScene', 'sprite.toml')]


@pytest.mark.draws_frames
def test_escape_that_paused_a_scene_cannot_quit_it_after_resume():
    """The press that paused a scene is forgotten when the scene becomes active again.

    ESC pauses; its release goes to the pause scene, so the paused scene never saw it released.
    After resuming (and later returning to the scene through a transition), an ESC pressed
    during a transition is discarded; its release must not pair with the stale press and quit.
    """
    with running_game(EscapePausingScene) as manager:
        pausing_scene = manager.active_scene
        assert isinstance(pausing_scene, EscapePausingScene)
        step(manager, press(pygame.K_ESCAPE))
        assert isinstance(manager.active_scene, PauseScene)
        step(manager, release(pygame.K_ESCAPE))
        step(manager, press(pygame.K_SPACE))
        step(manager, release(pygame.K_SPACE))
        assert manager.active_scene is pausing_scene

        start_departure(manager)
        step_until_transition_ends(manager)
        arrival_scene = manager.active_scene
        assert isinstance(arrival_scene, ArrivalScene)
        arrival_scene.transition_to(pausing_scene, FadeTransition(duration=TEST_FADE_SECONDS))
        step_until_transition_starts(manager)
        step(manager, press(pygame.K_ESCAPE))
        step(manager, release(pygame.K_ESCAPE))
        step_until_transition_ends(manager)
        step(manager)
        step(manager)

        assert manager.active_scene is pausing_scene
        assert manager.quit_requested is False
