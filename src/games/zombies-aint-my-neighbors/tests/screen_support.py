"""Helpers the game's screen tests share: stepping frames, pixels, presses and stand-in pads.

The member directory's name holds dashes, so tests load this module by its path from the
repository root (docs/architecture/game_packages.md, "Create the member"):
``importlib.import_module('src.games.zombies-aint-my-neighbors.tests.screen_support')``.
"""

from __future__ import annotations

import contextlib
import dataclasses
from typing import TYPE_CHECKING, Protocol

import pygame

from glitchygames.checks import required
from glitchygames.events import (
    ControllerDeviceAddedEvent,
    ControllerDeviceEvent,
    JoyDeviceAddedEvent,
    JoyDeviceRemovedEvent,
)
from glitchygames.input.input_devices import InputMode
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
)
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK, install_stand_in_devices
from tests.running_game_support import (
    RunningGame,
    pad_button,
    pad_button_handlers,
)
from tests.running_game_support import key_event as posted_key_event
from tests.running_game_support import (
    running_game as running_engine_game,
)
from zombies_aint_my_neighbors.feature_card import FeatureCardScene
from zombies_aint_my_neighbors.roster import DeviceIdentity, DeviceKind

if TYPE_CHECKING:
    from collections.abc import Generator

    from glitchygames.input.devices import DeviceDescriptor
    from glitchygames.scenes import Scene
    from zombies_aint_my_neighbors.roster import JoinRoster

SCREEN_SIZE = (800, 480)
FRAME_SECONDS = 1.0 / 60.0
KEYBOARD = DeviceIdentity(kind=DeviceKind.KEYBOARD, instance_id=None)


class HasRoster(Protocol):
    """A screen that keeps the join roster."""

    roster: JoinRoster


def gamepad(instance_id: int) -> DeviceIdentity:
    """Return a pad's identity.

    Returns:
        The identity.

    """
    return DeviceIdentity(kind=DeviceKind.GAMEPAD, instance_id=instance_id)


def tick_to(scene: Scene, *, seconds: float) -> None:
    """Run a scene's logic frame by frame, as the scene manager does, until ``seconds``."""
    while scene.game_time + FRAME_SECONDS / 2 < seconds:
        scene.advance_game_time(seconds=FRAME_SECONDS)
        scene.dt_tick(FRAME_SECONDS)


def rendered(scene: Scene) -> pygame.Surface:
    """Draw a scene and return the screen.

    Returns:
        The screen surface.

    """
    assert scene.screen is not None
    scene.render(scene.screen)
    return scene.screen


def exact_colour_count(
    surface: pygame.Surface, area: pygame.Rect, colour: tuple[int, int, int]
) -> int:
    """Count the pixels in an area that are exactly a colour (antialiased edges are not).

    Returns:
        The count.

    """
    area = area.clip(surface.get_rect())
    return sum(
        1
        for x in range(area.left, area.right)
        for y in range(area.top, area.bottom)
        if tuple(surface.get_at((x, y)))[:3] == colour
    )


def joined_devices(scene: HasRoster) -> list[DeviceIdentity | None]:
    """Return the device in each slot (None: free).

    Returns:
        One entry per slot.

    """
    return [None if player is None else player.device for player in scene.roster.slots]


# An unmapped pad (no controller layer: its buttons arrive on the joystick layer in every input
# mode) with a pad's buttons, so its START (the controller layer's number, as the engine numbers
# an unmapped pad's buttons) is a button it has. The flight stick stand-in with the pad's buttons
JOYSTICK_PAD = dataclasses.replace(STAND_IN_STICK, button_count=STAND_IN_PAD.button_count)
# The pads every running screen has plugged in from the start: a mapped one and an unmapped one
SCREEN_PADS = (STAND_IN_PAD, JOYSTICK_PAD)


def running_screen[SceneT: Scene](
    *, scene_class: type[SceneT], input_mode: InputMode = InputMode.AUTO
) -> contextlib.AbstractContextManager[tuple[RunningGame, SceneT]]:
    """Run a screen in the engine's frame harness (1/60 frames), both stand-in pads plugged in.

    Every press reaches the screen as a player's does: posted, and delivered by the engine's own
    frame (tests/running_game_support.py).

    Args:
        scene_class: The screen to start on.
        input_mode: The run's ``--input-mode`` (the game's default, auto).

    Returns:
        The running game and its screen, for the context's length (``running_game``).

    """
    return running_engine_game(
        scene_class=scene_class,
        input_mode=input_mode,
        stand_in_devices=SCREEN_PADS,
        frame_seconds=FRAME_SECONDS,
    )


def run_to(game: RunningGame, scene: Scene, *, seconds: float) -> None:
    """Run whole frames until a screen's game time reaches ``seconds``, or it is left."""
    while scene.game_time + FRAME_SECONDS / 2 < seconds and game.manager.active_scene is scene:
        game.run_frame()


def hand_over_to[SceneT: Scene](game: RunningGame, scene: SceneT) -> SceneT:
    """Hand the running screen over to another, as the game's own screens do.

    The active screen's ``next_scene`` is set, and the engine switches to it at the frame's end,
    setting it up, as when one screen builds the next (the neighborhood its game over).

    Returns:
        The screen, now the active one.

    Raises:
        AssertionError: The engine did not switch to it.

    """
    required(game.manager.active_scene, what='the running screen').next_scene = scene
    game.run_frame()
    if game.manager.active_scene is not scene:
        message = f'the game is on {game.manager.active_scene!r}, not {scene!r}'
        raise AssertionError(message)
    return scene


def screen_pad_button(
    *, pad: DeviceDescriptor, button: int, pressed: bool = True
) -> pygame.event.Event:
    """Return a screen pad's button pressed (or released), on the layer the engine dispatches.

    The screens run in the game's default input mode (auto), so the mapped pad's button arrives on
    the controller layer and the unmapped pad's on the joystick layer (``pad_button``).

    Returns:
        The event.

    """
    return pad_button(input_mode=InputMode.AUTO, button=button, pressed=pressed, pad=pad)


def screen_pad_handlers(*, pad: DeviceDescriptor) -> tuple[str, str]:
    """Name the screen's press and release handlers for the layer a screen pad's buttons arrive on.

    Returns:
        The press handler's name, then the release handler's (``pad_button_handlers``).

    """
    return pad_button_handlers(input_mode=InputMode.AUTO, pad=pad)


def pad_start(*, pressed: bool = True) -> pygame.event.Event:
    """Return START pressed (or released) on the mapped pad (the controller layer).

    Returns:
        The event.

    """
    return screen_pad_button(
        pad=STAND_IN_PAD, button=pygame.CONTROLLER_BUTTON_START, pressed=pressed
    )


def joystick_start(*, pressed: bool = True) -> pygame.event.Event:
    """Return START pressed (or released) on the unmapped pad (the joystick layer).

    Returns:
        The event.

    """
    return screen_pad_button(
        pad=JOYSTICK_PAD, button=pygame.CONTROLLER_BUTTON_START, pressed=pressed
    )


# A start, pressed then released, from each device a player may join with: Enter on the keyboard,
# START on the mapped pad (the controller layer) and on the unmapped one (the joystick layer)
type StartTap = tuple[pygame.event.Event, pygame.event.Event]
KEYBOARD_START: StartTap = (
    posted_key_event(event_type=pygame.KEYDOWN, key=pygame.K_RETURN),
    posted_key_event(event_type=pygame.KEYUP, key=pygame.K_RETURN),
)
PAD_START: StartTap = (pad_start(), pad_start(pressed=False))
JOYSTICK_START: StartTap = (joystick_start(), joystick_start(pressed=False))


def tap(game: RunningGame, start: StartTap) -> None:
    """Press a start in one frame and release it in the next."""
    press, release = start
    game.run_frame(press)
    game.run_frame(release)


def begin_the_feature(game: RunningGame, *starts: StartTap) -> FeatureCardScene:
    """On the running title, join each device by its start, then begin with the first's start.

    The ride a player makes from the title to the feature card.

    Returns:
        The feature card, now the active screen, its first frame drawn.

    Raises:
        TypeError: The title handed over to another screen.

    """
    for start in starts:
        tap(game, start)
    tap(game, starts[0])
    card = game.manager.active_scene
    if not isinstance(card, FeatureCardScene):
        message = f'the title handed over to {card!r}, not the feature card'
        raise TypeError(message)
    return card


def the_pad_unplugged() -> tuple[pygame.event.Event, pygame.event.Event]:
    """Return what SDL posts as the mapped pad leaves: its removal on both layers.

    Returns:
        The joystick layer's removal, then the controller layer's.

    """
    instance_id = STAND_IN_PAD.instance_id
    return (
        pygame.event.Event(pygame.JOYDEVICEREMOVED, instance_id=instance_id),
        pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id),
    )


def the_pad_plugged_in() -> tuple[pygame.event.Event, pygame.event.Event]:
    """Return what SDL posts as the mapped pad arrives: on the joystick layer, then the other.

    Returns:
        The joystick layer's arrival, then the controller layer's.

    """
    device_index = STAND_IN_PAD.device_index
    return (
        pygame.event.Event(
            pygame.JOYDEVICEADDED, device_index=device_index, guid=STAND_IN_PAD.guid
        ),
        pygame.event.Event(
            pygame.CONTROLLERDEVICEADDED, device_index=device_index, guid=STAND_IN_PAD.guid
        ),
    )


def _click(button: int) -> list[pygame.event.Event]:
    """Return a mouse button pressed and released in the middle of the window.

    Returns:
        The two events.

    """
    return [
        pygame.event.Event(event_type, pos=(400, 240), button=button)
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP)
    ]


# What a player's mouse sends. The wheel comes as MOUSEWHEEL and also as button 4 (up) or 5 (down)
MOUSE_INPUTS = {
    'motion': [
        pygame.event.Event(pygame.MOUSEMOTION, pos=(400, 240), rel=(1, 1), buttons=(0, 0, 0))
    ],
    'left-click': _click(1),
    'right-click': _click(3),
    'wheel': [pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False)],
    'wheel-as-button-4': _click(4),
    'wheel-as-button-5': _click(5),
}


@contextlib.contextmanager
def running_game(
    *,
    scene_class: type[Scene],
    input_mode: str = 'auto',
    plugged_in_at_start: bool = True,
) -> Generator[tuple[GoldenTraceEngine, Scene]]:
    """Start a screen on the real engine (without its frame loop) with a stand-in pad.

    Modelled on the joystick demo's ``running_demo``
    (src/demos/joystick-demo/tests/test_joystick_demo.py). Unhandled events always raise
    (``--no-unhandled-events``), through the engine's own PauseScene too: it handles or ignores
    every event type (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).

    Yields:
        The engine and the running scene.

    """
    blocked_before = [
        pygame.event.get_blocked(event_type) for event_type in range(pygame.NUMEVENTS)
    ]
    manager = GoldenTraceSceneManager.install()
    try:
        with command_line([
            '--windowed',
            '--resolution',
            f'{SCREEN_SIZE[0]}x{SCREEN_SIZE[1]}',
            '--log-level',
            'warning',
            '--input-mode',
            input_mode,
            # Unhandled events raise (events/base.py unhandled_event), as every test should
            '--no-unhandled-events',
        ]):
            engine = GoldenTraceEngine(game=scene_class)
        install_stand_in_devices(
            descriptors=(STAND_IN_PAD,), plugged_in_at_start=plugged_in_at_start
        )
        engine.install_game(scene_class=scene_class)
        scene = manager.active_scene
        assert isinstance(scene, scene_class)
        # The first frame, as the engine's frame loop would draw it
        rendered(scene)
        yield engine, scene
    finally:
        pygame.event.clear()
        GoldenTraceSceneManager.uninstall()
        for event_type, was_blocked in enumerate(blocked_before):
            if was_blocked:
                pygame.event.set_blocked(event_type)
            else:
                pygame.event.set_allowed(event_type)


def plug_in_the_pad(engine: GoldenTraceEngine) -> None:
    """Plug the stand-in pad in, on both layers, as SDL announces a mapped pad."""
    device_index = STAND_IN_PAD.device_index
    engine.process_joystick_event(
        JoyDeviceAddedEvent(pygame.JOYDEVICEADDED, device_index=device_index, guid='g')
    )
    engine.process_controller_event(
        ControllerDeviceAddedEvent(
            pygame.CONTROLLERDEVICEADDED, device_index=device_index, guid='g'
        )
    )
    assert engine.input_devices.get(instance_id=STAND_IN_PAD.instance_id) is not None


def unplug_the_pad(engine: GoldenTraceEngine) -> None:
    """Unplug the stand-in pad, on both layers, as SDL announces a mapped pad leaving."""
    instance_id = STAND_IN_PAD.instance_id
    engine.process_joystick_event(
        JoyDeviceRemovedEvent(pygame.JOYDEVICEREMOVED, instance_id=instance_id)
    )
    engine.process_controller_event(
        ControllerDeviceEvent(pygame.CONTROLLERDEVICEREMOVED, instance_id=instance_id)
    )
    assert engine.input_devices.get(instance_id=instance_id) is None
