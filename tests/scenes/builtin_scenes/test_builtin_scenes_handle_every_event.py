"""The invariant: every built-in engine scene handles, or deliberately ignores, every event type.

Every ``Scene`` subclass in the engine (found by walking the installed package, never listed by
hand) is opened over a running stand-in game with ``--no-unhandled-events`` on, and is given one
real event of each type the engine dispatches (``GameEngine.event_handlers``), through the real
frame loop. None may raise ``UnhandledEventError``: a built-in scene is the engine's own, so a
game cannot add the handler it lacks (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-
use.md). A scene ignores an event on purpose by standing on
``glitchygames.scenes.builtin_scene.BuiltInScene``; there is no allowlist here.

A new built-in scene joins on its own and fails ``test_every_built_in_scene_has_an_opener`` until
it gets an opener below; a new event family joins through the engine's own handler map.
"""

import importlib
import pkgutil
from typing import TYPE_CHECKING

import pygame
import pytest

import glitchygames
from glitchygames import events
from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scene import BuiltInScene
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.ui.dialogs import (
    ConfirmationChoice,
    ConfirmationDialogScene,
    DeleteAnimationDialogScene,
    DeleteFrameDialogScene,
    InputConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
)
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.scenes.builtin_scenes.test_pause_screen import (
    UNHANDLED_EVENTS_RAISE_ARGUMENTS,
    DeviceTolerantGame,
    _removal_of,
    _start_held_input_game,
)
from tests.world.test_frame_integration import step

if TYPE_CHECKING:
    from collections.abc import Callable


def _engine_scene_classes() -> dict[str, type[Scene]]:
    """Find every Scene subclass the installed engine defines, by importing all its modules.

    Every module of the ``glitchygames`` package is imported (``pkgutil.walk_packages``); then
    every subclass of Scene defined in the package is taken, however deep, whatever its name.

    Returns:
        The classes, by module and qualified name.

    """
    for module_info in pkgutil.walk_packages(glitchygames.__path__, prefix='glitchygames.'):
        importlib.import_module(module_info.name)
    found: dict[str, type[Scene]] = {}
    pending = list(Scene.__subclasses__())
    while pending:
        scene_class = pending.pop()
        pending.extend(scene_class.__subclasses__())
        if scene_class.__module__.startswith('glitchygames.'):
            found[f'{scene_class.__module__}.{scene_class.__qualname__}'] = scene_class
    return found


def _takeover(build: Callable[[DeviceTolerantGame], Scene]) -> Callable[[DeviceTolerantGame], None]:
    """Return an opener asking for a takeover scene through the game's ``next_scene``.

    Returns:
        The opener: the scene arrives at the end of the next frame.

    """

    def open_scene(game: DeviceTolerantGame) -> None:
        game.next_scene = build(game)

    return open_scene


def _switch(build: Callable[[DeviceTolerantGame], Scene]) -> Callable[[DeviceTolerantGame], None]:
    """Return an opener switching to a scene that replaces the game (``switch_to_scene``).

    Returns:
        The opener.

    """

    def open_scene(game: DeviceTolerantGame) -> None:
        game.scene_manager.switch_to_scene(build(game))

    return open_scene


def _confirmation(game: DeviceTolerantGame) -> Scene:
    return ConfirmationDialogScene(
        game,
        title='Leave?',
        message='',
        choices=[ConfirmationChoice(label='Go on', on_choose=lambda: None)],
        cancel_choice=0,
        options=game.options,
    )


# How each built-in scene is opened over the game, as the engine or a game opens it
_DIALOGS = 'glitchygames.ui.dialogs.'
OPENERS: dict[str, Callable[[DeviceTolerantGame], None]] = {
    'glitchygames.scenes.builtin_scene.BuiltInScene': _switch(
        lambda game: BuiltInScene(options=game.options)
    ),
    'glitchygames.scenes.builtin_scenes.pause_scene.PauseScene': lambda game: game.pause(),
    'glitchygames.scenes.builtin_scenes.game_over_scene.GameOverScene': _switch(
        lambda game: GameOverScene(options=game.options)
    ),
    f'{_DIALOGS}InputConfirmationDialogScene': _takeover(
        lambda game: InputConfirmationDialogScene(game, options=game.options)
    ),
    f'{_DIALOGS}NewCanvasDialogScene': _takeover(
        lambda game: NewCanvasDialogScene(game, options=game.options)
    ),
    f'{_DIALOGS}LoadDialogScene': _takeover(
        lambda game: LoadDialogScene(game, options=game.options)
    ),
    f'{_DIALOGS}SaveDialogScene': _takeover(
        lambda game: SaveDialogScene(game, options=game.options)
    ),
    f'{_DIALOGS}DeleteAnimationDialogScene': _takeover(
        lambda game: DeleteAnimationDialogScene(game, 'walk', lambda: None, options=game.options)
    ),
    f'{_DIALOGS}DeleteFrameDialogScene': _takeover(
        lambda game: DeleteFrameDialogScene(game, 'walk', 0, lambda: None, options=game.options)
    ),
    f'{_DIALOGS}ConfirmationDialogScene': _takeover(_confirmation),
}

# The event families the engine gives a handler (GameEngine.initialize_event_handlers);
# test_the_event_types_are_the_engines_handler_map holds them to the engine's own map
EVENT_TYPES = sorted({
    event_type
    for family in (
        events.AUDIO_EVENTS,
        events.APP_EVENTS,
        events.MIDI_EVENTS,
        events.WINDOW_EVENTS,
        events.GAME_EVENTS,
        events.CONTROLLER_EVENTS,
        events.DROP_EVENTS,
        events.TOUCH_EVENTS,
        events.JOYSTICK_EVENTS,
        events.KEYBOARD_EVENTS,
        events.MOUSE_EVENTS,
        events.TEXT_EVENTS,
    )
    for event_type in family
})

# The GAMEEVENT subtype the game registers: an unregistered one is the game's own error, logged by
# SceneManager.on_game_event before any scene sees it
GAME_EVENT_SUBTYPE = 7

# Every field any event type's handlers read, with a value a player could send: the key is a
# letter (no built-in scene acts on it), the pointer is in the window's corner
_FIELDS: dict[str, object] = {
    'which': 1,
    'iscapture': 0,
    'button': 1,
    'buttons': (0, 0, 0),
    'axis': 0,
    'value': 0,
    'hat': 0,
    'ball': 0,
    'rel': (0, 0),
    'pos': (5, 5),
    'x': 0,
    'y': 0,
    'flipped': False,
    'precise_x': 0.0,
    'precise_y': 0.0,
    'touch': False,
    'key': pygame.K_a,
    'scancode': pygame.KSCAN_A,
    'mod': pygame.KMOD_NONE,
    'unicode': 'a',
    'text': 'a',
    'start': 0,
    'length': 0,
    'window': None,
    'file': '/nonexistent/dropped.toml',
    'touch_id': 0,
    'finger_id': 0,
    'dx': 0.0,
    'dy': 0.0,
    'pressure': 0.0,
    'device_id': 1,
    'status': 144,
    'data1': 60,
    'data2': 1,
    'touchpad': 0,
    'finger': 0,
    'sensor': 0,
    'data': (0.0, 0.0, 0.0),
    'gain': 0,
    'state': 0,
    'display_index': 0,
    'w': 640,
    'h': 480,
    'size': (640, 480),
    'code': 0,
    'fps': 60.0,
    'subtype': GAME_EVENT_SUBTYPE,
    'rotated': 0.0,
    'pinched': 0.0,
    'num_fingers': 2,
}


def _event_name(event_type: int) -> str:
    engine_names = {
        events.FPSEVENT: 'FPSEVENT',
        events.GAMEEVENT: 'GAMEEVENT',
        events.MENUEVENT: 'MENUEVENT',
        events.JOYBATTERYUPDATED: 'JOYBATTERYUPDATED',
    }
    return engine_names.get(event_type, pygame.event.event_name(event_type))


def _event(event_type: int, **overrides: object) -> pygame.event.Event:
    """Return an event of the type, from the stand-in stick (joystick events) or pad (the rest)."""
    fields = dict(_FIELDS)
    is_joystick_event = event_type in events.JOYSTICK_EVENTS
    fields['instance_id'] = (
        STAND_IN_STICK.instance_id if is_joystick_event else STAND_IN_PAD.instance_id
    )
    if event_type == pygame.JOYHATMOTION:
        fields['value'] = (1, 0)
    if event_type in {pygame.JOYDEVICEADDED, pygame.CONTROLLERDEVICEADDED}:
        descriptor = STAND_IN_STICK if is_joystick_event else STAND_IN_PAD
        fields['device_index'] = descriptor.device_index
        fields['guid'] = descriptor.guid
    fields.update(overrides)
    return pygame.event.Event(event_type, fields)


def _before(event_type: int) -> list[pygame.event.Event]:
    """Return what must happen before the event: a device unplugged before it is plugged in."""
    if event_type == pygame.JOYDEVICEADDED:
        return _removal_of(descriptor=STAND_IN_STICK)
    if event_type == pygame.CONTROLLERDEVICEADDED:
        return _removal_of(descriptor=STAND_IN_PAD)
    return []


def _drag_then_drop(button: int) -> tuple[pygame.event.Event, ...]:
    """Return a button pressed, the mouse moved with it held (a drag), then let go (a drop).

    Returns:
        The three events, in one frame.

    """
    held = tuple(int(index + 1 == button) for index in range(3))
    return (
        _event(pygame.MOUSEBUTTONDOWN, button=button),
        _event(pygame.MOUSEMOTION, buttons=held, rel=(3, 0), pos=(8, 5)),
        _event(pygame.MOUSEBUTTONUP, button=button, pos=(8, 5)),
    )


# One event of each type the engine dispatches; each mouse button (the wheel's buttons 4 and 5
# reach their own handlers); and the field values that take other paths: a drag and its drop
# with each button, and a hat let back to the center (the plain case pushes it)
EVENT_CASES = [
    *(
        pytest.param((_event(event_type),), id=_event_name(event_type))
        for event_type in EVENT_TYPES
    ),
    *(
        pytest.param(
            (_event(event_type, button=button),),
            id=f'{_event_name(event_type)}-button-{button}',
        )
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP)
        for button in (2, 3, 4, 5)
    ),
    *(
        pytest.param(_drag_then_drop(button), id=f'drag-and-drop-button-{button}')
        for button in (1, 2, 3)
    ),
    pytest.param((_event(pygame.JOYHATMOTION, value=(0, 0)),), id='JoyHatMotion-centered'),
]

ENGINE_SCENE_CLASSES = _engine_scene_classes()


def test_every_built_in_scene_has_an_opener():
    """The scenes found and the scenes the invariant opens are the same (none is skipped)."""
    if 'glitchygames.scenes.builtin_scenes.pause_scene.PauseScene' not in ENGINE_SCENE_CLASSES:
        pytest.fail(f'The walk found no PauseScene, so it finds nothing: {ENGINE_SCENE_CLASSES}')
    assert set(ENGINE_SCENE_CLASSES) == set(OPENERS)


@pytest.mark.draws_frames
def test_the_event_types_are_the_engines_handler_map(isolated_scene_manager):
    """The types given to each scene are exactly those the engine dispatches to a handler."""
    game = _start_held_input_game(
        isolated_scene_manager,
        game_class=DeviceTolerantGame,
        engine_arguments=UNHANDLED_EVENTS_RAISE_ARGUMENTS,
    )

    engine = game.scene_manager.game_engine
    assert engine is not None
    assert set(EVENT_TYPES) == set(engine.event_handlers)


@pytest.mark.draws_frames
@pytest.mark.parametrize('scene_name', sorted(OPENERS))
@pytest.mark.parametrize('posted', EVENT_CASES)
def test_a_built_in_scene_raises_on_no_event(isolated_scene_manager, scene_name, posted):
    """The scene, active over a game with --no-unhandled-events on, takes the event."""
    game = _start_held_input_game(
        isolated_scene_manager,
        game_class=DeviceTolerantGame,
        engine_arguments=UNHANDLED_EVENTS_RAISE_ARGUMENTS,
    )
    assert isinstance(game, DeviceTolerantGame)
    game.scene_manager.register_game_event(event_type=GAME_EVENT_SUBTYPE, callback=lambda _: None)
    step(isolated_scene_manager, *_before(posted[0].type))
    OPENERS[scene_name](game)
    step(isolated_scene_manager)
    scene = isolated_scene_manager.active_scene
    scene_class = type(scene)
    if (
        f'{scene_class.__module__}.{scene_class.__qualname__}' != scene_name
        or scene.options.get('no_unhandled_events') is not True
    ):
        pytest.fail(f'{scene_name} never came up with the flag on, but {scene}')

    try:
        step(isolated_scene_manager, *posted)
    except events.UnhandledEventError as error:
        names = ', '.join(_event_name(event.type) for event in posted)
        pytest.fail(f'{scene_name} raises on {names}: {error}')
    finally:
        # Back to the game, so the scene's widgets let go of what they took (the input focus)
        if isolated_scene_manager.active_scene is not game:
            isolated_scene_manager.switch_to_scene(game)


@pytest.fixture
def isolated_scene_manager(mocker, tmp_path):
    """Give each test a fresh harness SceneManager and its own save directory.

    Yields:
        GoldenTraceSceneManager: The fresh scene manager.

    """
    mocker.patch(
        'glitchygames.state.manager.get_save_directory',
        side_effect=lambda app_name: tmp_path / app_name,
    )
    yield GoldenTraceSceneManager.install()
    GoldenTraceSceneManager.uninstall()
    pygame.event.clear()
