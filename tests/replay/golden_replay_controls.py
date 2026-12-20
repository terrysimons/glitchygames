"""The golden replays' control tables: every control each game binds, read from its own code.

The controls rule of the golden replays (tests/replay/test_golden_replays.py) needs each game's
bindings: its gameplay scene and ActionMaps (``GAMEPLAY_ACTION_MAPS``, built by the game's own
``_create_action_map(s)``), the controls the engine's scenes and the games' handlers hard-code
(``ENGINE_SCENE_CONTROLS``; Drawing Fire's from its players module, ``DRAWING_FIRE_CONTROLS``),
and the controls a golden replay never exercises, each with its reason
(``UNEXERCISED_CONTROLS``). These are per-game harness data, so this module imports the eight
games' scene classes and ``drawing_fire.players``: it is the one root test module allowed to
(the Stage C borrow table's exemption; plans/2026-10-26-workspace-packages-3-demos.md). The
tests that use the tables stay in tests/replay/test_golden_replays.py, which imports no game.

It also finds every scene of the games and demos that builds ActionMaps (``action_map_scenes``,
derived from their code, not a table) and every ActionMap made anywhere else in them
(``action_maps_made_outside_factories``), and every class or function that owns a factory or
makes a map however ActionMap is spelled (``scan_action_map_sources``, so the scenes found can be
checked to be all of them), for the held-key invariant
(tests/replay/test_held_keys_act_once_per_press.py), which imports no game either.
"""

from __future__ import annotations

import ast
import enum
import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pygame
from pydantic import BaseModel, ConfigDict

import paddleslap
from brave_adventurer.game import BraveAdventurerScene
from brave_adventurer_papyrus.game import PapyrusBraveAdventurerScene
from clockwork_keep.game import ClockworkKeepScene
from drawing_fire import players as drawing_fire_players
from drawing_fire.game import DrawingFireScene
from glitchygames.input.action_map import SETTINGS_KEY, ActionMap
from glitchygames.logical_names import MEMBER_LAYERS
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scenes.gamepad_choice import GamepadChoice, GamepadChoiceButtons
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from mr_muncher.game import MrMuncherScene
from zombies_aint_my_neighbors.neighborhood import (
    NeighborhoodScene as ZombiesAintMyNeighborsNeighborhoodScene,
)
from zombies_aint_my_neighbors.title import TitleScene as ZombiesAintMyNeighborsTitleScene

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class InputKind(enum.StrEnum):
    """The kind of device a control is on."""

    KEYBOARD = 'keyboard'
    MOUSE = 'mouse'
    GAMEPAD = 'gamepad'


class Control(BaseModel):
    """One way to trigger one of a scene's actions: an input event with one attribute value.

    Attributes:
        scene: The class name of the scene the control belongs to (the scene that receives it).
        action: The action (an ActionMap action, prefixed for a game with several maps).
        kind: Keyboard or gamepad.
        event_name: The pygame event name that triggers it (``KeyDown``, ``KeyUp``, ...; an
            ActionMap axis binding is ``AxisMotion``).
        attribute: The event attribute it is bound to (``scancode``, ``key``, ``button``,
            ``axis``, or None for any event of the type).
        value: That attribute's bound value.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    scene: str
    action: str
    kind: InputKind
    event_name: str
    attribute: str | None = None
    value: int | None = None

    def describe(self) -> str:
        """Return the control as a line of a failure message.

        Returns:
            ``scene action: event attribute=value (kind)``.

        """
        binding = '' if self.attribute is None else f' {self.attribute}={self.value}'
        return f'{self.scene} {self.action}: {self.event_name}{binding} ({self.kind})'

    def is_triggered_by(self, *, scene: str, record: dict[str, Any]) -> bool:
        """Return whether a recorded external event exercises this control.

        Only keyboard and mouse controls can be exercised: no golden session has a gamepad
        (UNEXERCISED_CONTROLS says why).

        Args:
            scene: The class name of the scene that received the event.
            record: The recorded event (``name`` and ``attributes``).

        Returns:
            True when the event is this control's, sent to its scene.

        """
        return (
            self.kind in {InputKind.KEYBOARD, InputKind.MOUSE}
            and scene == self.scene
            and record['name'] == self.event_name
            and record['attributes'].get(self.attribute) == self.value
        )


def _key_control(*, scene: type, action: str, event_type: int, key: int) -> Control:
    """Build a keyboard control a scene hard-codes by key code (not through an ActionMap).

    Returns:
        The control.

    """
    return Control(
        scene=scene.__name__,
        action=action,
        kind=InputKind.KEYBOARD,
        event_name=pygame.event.event_name(event_type),
        attribute='key',
        value=key,
    )


def _scancode_control(*, scene: type, action: str, scancode: int) -> Control:
    """Build a keyboard control a scene reads as a held key from the polled input.

    The key's press (its KEYDOWN, at the key's scancode) is what makes the snapshot hold it.

    Returns:
        The control.

    """
    return Control(
        scene=scene.__name__,
        action=action,
        kind=InputKind.KEYBOARD,
        event_name=pygame.event.event_name(pygame.KEYDOWN),
        attribute='scancode',
        value=scancode,
    )


def _drawing_fire_snapshot_control(
    *,
    action: str,
    kind: InputKind,
    event_type: int,
    attribute: str | None = None,
    value: int | None = None,
) -> Control:
    """Build a mouse or gamepad control Drawing Fire's scene reads from the polled input.

    Args:
        action: The action.
        kind: Mouse or gamepad.
        event_type: The event that changes what the snapshot holds (MOUSEMOTION,
            MOUSEBUTTONDOWN, CONTROLLERAXISMOTION, CONTROLLERBUTTONDOWN).
        attribute: The event attribute that names the control (``button``, ``axis``), or None
            for any event of the type.
        value: That attribute's value.

    Returns:
        The control.

    """
    return Control(
        scene=DrawingFireScene.__name__,
        action=action,
        kind=kind,
        event_name=pygame.event.event_name(event_type),
        attribute=attribute,
        value=value,
    )


def _controls_from_action_maps(*, scene: type, action_maps: dict[str, ActionMap]) -> list[Control]:
    """Read a scene's controls from its ActionMaps (``ActionMap.to_dict``: every binding).

    Args:
        scene: The scene class the maps belong to.
        action_maps: Prefix -> action map (the prefix tells several maps' actions apart).

    Returns:
        One control per binding.

    """
    controls: list[Control] = []
    for prefix, action_map in action_maps.items():
        for action, entries in action_map.to_dict().items():
            # The map's settings (input mode, deadzone) ride along under SETTINGS_KEY: no binding
            if action == SETTINGS_KEY:
                continue
            for entry in entries:
                is_key = entry['type'] == pygame.event.event_name(pygame.KEYDOWN)
                attribute = next(name for name in ('scancode', 'code', 'axis') if name in entry)
                controls.append(
                    Control(
                        scene=scene.__name__,
                        action=f'{prefix}{action}',
                        kind=InputKind.KEYBOARD if is_key else InputKind.GAMEPAD,
                        event_name=entry['type'],
                        # A key code binding matches the event's key; a button's, its button
                        attribute={'code': 'key' if is_key else 'button'}.get(attribute, attribute),
                        value=entry[attribute],
                    )
                )
    return controls


def _paddleslap_action_maps(input_mode: str) -> dict[str, ActionMap]:
    player1_actions, player2_actions, pause_actions = paddleslap.Game._create_action_maps(
        options={'input_mode': input_mode}
    )
    return {'player1 ': player1_actions, 'player2 ': player2_actions, '': pause_actions}


# Game (its golden's game key) -> (its gameplay scene, its ActionMaps by prefix for an input
# mode), built by the game's own binding code
GAMEPLAY_ACTION_MAPS: dict[str, tuple[type, Callable[[str], dict[str, ActionMap]]]] = {
    'brave_adventurer': (
        BraveAdventurerScene,
        lambda input_mode: {
            '': BraveAdventurerScene._create_action_map(options={'input_mode': input_mode})
        },
    ),
    'brave_adventurer_papyrus': (
        PapyrusBraveAdventurerScene,
        lambda input_mode: {
            '': PapyrusBraveAdventurerScene._create_action_map(options={'input_mode': input_mode})
        },
    ),
    'clockwork_keep': (
        ClockworkKeepScene,
        lambda input_mode: {
            '': ClockworkKeepScene._create_action_map(options={'input_mode': input_mode})
        },
    ),
    # Drawing Fire binds no ActionMap: DRAWING_FIRE_CONTROLS lists what it reads from the snapshot
    'drawing_fire': (DrawingFireScene, lambda _input_mode: {}),
    'mr_muncher': (
        MrMuncherScene,
        lambda input_mode: {
            '': MrMuncherScene._create_action_map(options={'input_mode': input_mode})
        },
    ),
    'paddleslap': (paddleslap.Game, _paddleslap_action_maps),
    'zombies_aint_my_neighbors': (
        ZombiesAintMyNeighborsTitleScene,
        lambda input_mode: {
            '': ZombiesAintMyNeighborsTitleScene._create_action_map(
                options={'input_mode': input_mode}
            )
        },
    ),
    'zombies_aint_my_neighbors_neighborhood': (
        ZombiesAintMyNeighborsNeighborhoodScene,
        lambda input_mode: {
            '': ZombiesAintMyNeighborsNeighborhoodScene._create_action_map(
                options={'input_mode': input_mode}
            )
        },
    ),
}

# The pause screen every game uses (glitchygames/scenes/builtin_scenes/pause_scene.py): SPACE
# resumes on its release, ESC quits on its press, and Q quits on its release (the base Scene);
# a gamepad's Start or A continues and B or Back quits (gamepad_choice.py)
PAUSE_SCENE_CONTROLS: tuple[Control, ...] = (
    _key_control(scene=PauseScene, action='resume', event_type=pygame.KEYUP, key=pygame.K_SPACE),
    _key_control(scene=PauseScene, action='quit', event_type=pygame.KEYDOWN, key=pygame.K_ESCAPE),
    _key_control(scene=PauseScene, action='quit', event_type=pygame.KEYUP, key=pygame.K_q),
    *_controls_from_action_maps(
        scene=PauseScene, action_maps={'': GamepadChoiceButtons().action_map}
    ),
)

# Drawing Fire's controls (src/games/drawing-fire/src/drawing_fire/players.py), read from the
# frame's snapshot, not an ActionMap: the keyboard's START, BACK, LEFT and RIGHT keys (each key
# of the players module's own scancode lists), the mouse's aim and left button, and the
# controller's sticks, trigger and buttons; and Q, which quits on its release (the base Scene:
# Drawing Fire ignores only Escape's release, its BACK)
DRAWING_FIRE_CONTROLS: tuple[Control, ...] = (
    *(
        _scancode_control(scene=DrawingFireScene, action=action, scancode=scancode)
        for action, scancodes in (
            ('start', drawing_fire_players.START_SCANCODES),
            ('back', drawing_fire_players.BACK_SCANCODES),
            ('left', drawing_fire_players.LEFT_SCANCODES),
            ('right', drawing_fire_players.RIGHT_SCANCODES),
        )
        for scancode in scancodes
    ),
    _drawing_fire_snapshot_control(
        action='aim', kind=InputKind.MOUSE, event_type=pygame.MOUSEMOTION
    ),
    _drawing_fire_snapshot_control(
        action='fire',
        kind=InputKind.MOUSE,
        event_type=pygame.MOUSEBUTTONDOWN,
        attribute='button',
        # pygame numbers the mouse buttons from 1; the snapshot's index from 0
        value=drawing_fire_players.LEFT_MOUSE_BUTTON_INDEX + 1,
    ),
    *(
        _drawing_fire_snapshot_control(
            action=action,
            kind=InputKind.GAMEPAD,
            event_type=pygame.CONTROLLERAXISMOTION,
            attribute='axis',
            value=axis,
        )
        for action, axis in (
            ('move', pygame.CONTROLLER_AXIS_LEFTX),
            ('aim', pygame.CONTROLLER_AXIS_RIGHTX),
            ('aim', pygame.CONTROLLER_AXIS_RIGHTY),
            ('fire', pygame.CONTROLLER_AXIS_TRIGGERRIGHT),
        )
    ),
    *(
        _drawing_fire_snapshot_control(
            action=action,
            kind=InputKind.GAMEPAD,
            event_type=pygame.CONTROLLERBUTTONDOWN,
            attribute='button',
            value=button,
        )
        for action, button in (
            ('fire', pygame.CONTROLLER_BUTTON_RIGHTSHOULDER),
            ('start', pygame.CONTROLLER_BUTTON_START),
            ('back', pygame.CONTROLLER_BUTTON_BACK),
            ('left', pygame.CONTROLLER_BUTTON_DPAD_LEFT),
            ('right', pygame.CONTROLLER_BUTTON_DPAD_RIGHT),
        )
    ),
    _key_control(scene=DrawingFireScene, action='quit', event_type=pygame.KEYUP, key=pygame.K_q),
)

# Game -> the controls its scenes hard-code in handlers (no ActionMap): the pause
# screen's, PaddleSlap's quit (the base Scene quits on the release of Q or ESC: PaddleSlap binds
# no quit of its own), Mr. Muncher's joystick hat (on_joy_hat_motion_event) and every one of
# Drawing Fire's (it has no pause screen)
ENGINE_SCENE_CONTROLS: dict[str, tuple[Control, ...]] = {
    'brave_adventurer': PAUSE_SCENE_CONTROLS,
    'brave_adventurer_papyrus': PAUSE_SCENE_CONTROLS,
    'clockwork_keep': PAUSE_SCENE_CONTROLS,
    'drawing_fire': DRAWING_FIRE_CONTROLS,
    'mr_muncher': (
        *PAUSE_SCENE_CONTROLS,
        Control(
            scene=MrMuncherScene.__name__,
            action='steer',
            kind=InputKind.GAMEPAD,
            event_name=pygame.event.event_name(pygame.JOYHATMOTION),
        ),
    ),
    'paddleslap': (
        *PAUSE_SCENE_CONTROLS,
        _key_control(scene=paddleslap.Game, action='quit', event_type=pygame.KEYUP, key=pygame.K_q),
        _key_control(
            scene=paddleslap.Game, action='quit', event_type=pygame.KEYUP, key=pygame.K_ESCAPE
        ),
    ),
    # The title binds no quit of its own: the base Scene quits on the release of Q or ESC
    'zombies_aint_my_neighbors': (
        *PAUSE_SCENE_CONTROLS,
        _key_control(
            scene=ZombiesAintMyNeighborsTitleScene,
            action='quit',
            event_type=pygame.KEYUP,
            key=pygame.K_q,
        ),
        _key_control(
            scene=ZombiesAintMyNeighborsTitleScene,
            action='quit',
            event_type=pygame.KEYUP,
            key=pygame.K_ESCAPE,
        ),
    ),
    # The neighborhood reads walking from the frame's snapshot (polled input, no ActionMap): the
    # keyboard's WASD and arrows by scancode, and a pad's left stick and d-pad; it binds no quit
    # of its own (the base Scene quits on the release of Q or ESC)
    'zombies_aint_my_neighbors_neighborhood': (
        *PAUSE_SCENE_CONTROLS,
        _key_control(
            scene=ZombiesAintMyNeighborsNeighborhoodScene,
            action='quit',
            event_type=pygame.KEYUP,
            key=pygame.K_q,
        ),
        _key_control(
            scene=ZombiesAintMyNeighborsNeighborhoodScene,
            action='quit',
            event_type=pygame.KEYUP,
            key=pygame.K_ESCAPE,
        ),
        *(
            _scancode_control(
                scene=ZombiesAintMyNeighborsNeighborhoodScene, action='walk', scancode=scancode
            )
            for scancode in (
                pygame.KSCAN_W,
                pygame.KSCAN_A,
                pygame.KSCAN_S,
                pygame.KSCAN_D,
                pygame.KSCAN_UP,
                pygame.KSCAN_LEFT,
                pygame.KSCAN_DOWN,
                pygame.KSCAN_RIGHT,
            )
        ),
        *(
            Control(
                scene=ZombiesAintMyNeighborsNeighborhoodScene.__name__,
                action='walk',
                kind=InputKind.GAMEPAD,
                event_name=pygame.event.event_name(pygame.CONTROLLERAXISMOTION),
                attribute='axis',
                value=axis,
            )
            for axis in (pygame.CONTROLLER_AXIS_LEFTX, pygame.CONTROLLER_AXIS_LEFTY)
        ),
        *(
            Control(
                scene=ZombiesAintMyNeighborsNeighborhoodScene.__name__,
                action='walk',
                kind=InputKind.GAMEPAD,
                event_name=pygame.event.event_name(pygame.CONTROLLERBUTTONDOWN),
                attribute='button',
                value=button,
            )
            for button in (
                pygame.CONTROLLER_BUTTON_DPAD_UP,
                pygame.CONTROLLER_BUTTON_DPAD_DOWN,
                pygame.CONTROLLER_BUTTON_DPAD_LEFT,
                pygame.CONTROLLER_BUTTON_DPAD_RIGHT,
            )
        ),
    ),
}

NO_GAMEPAD_IN_THE_SESSION = (
    'no golden session has a gamepad: the scripted session runs on the dummy driver, which has '
    'no joystick, and the engine drops the input events of devices it has not opened '
    '(InputDevices.dispatches), so a supervisor cannot post them (a stand-in device recorded '
    'through the devices door would be needed: plans/future-features.md #44)'
)
# Game -> why it never pauses (so its golden replay cannot pause and resume)
GAMES_WITHOUT_A_PAUSE: dict[str, str] = {
    'drawing_fire': (
        'Drawing Fire has no pause in its MVP: players drop into and out of a battle that runs '
        'on (the next one starts on its own), and Escape is Back on the keyboard, held to '
        'leave a seat (plans/2026-10-25-drawing-fire-design.md, sections 4.1 and 4.4)'
    ),
}
# The games whose golden replays go through the engine's pause screen
PAUSING_GAMES = sorted(set(GAMEPLAY_ACTION_MAPS) - set(GAMES_WITHOUT_A_PAUSE))
QUITS_ONCE = (
    "a session quits once, and it quits from the game's scene with the game's own quit "
    'control; the pause screen quits through the same QUIT event (tests/scenes cover it)'
)

# (game, scene, action, kind) -> why its golden replay never exercises that action's controls
# of that kind
UNEXERCISED_CONTROLS: dict[tuple[str, str, str, InputKind], str] = {
    **{
        (game, scene.__name__, action, InputKind.GAMEPAD): NO_GAMEPAD_IN_THE_SESSION
        for game, scene, actions in (
            ('brave_adventurer', BraveAdventurerScene, ('move_right', 'move_left', 'jump')),
            ('brave_adventurer', BraveAdventurerScene, ('mic_toggle',)),
            (
                'brave_adventurer_papyrus',
                PapyrusBraveAdventurerScene,
                ('move_right', 'move_left', 'jump'),
            ),
            (
                'clockwork_keep',
                ClockworkKeepScene,
                ('move_right', 'move_left', 'jump', 'interact', 'run'),
            ),
            (
                'drawing_fire',
                DrawingFireScene,
                ('move', 'aim', 'fire', 'start', 'back', 'left', 'right'),
            ),
            (
                'mr_muncher',
                MrMuncherScene,
                ('move_up', 'move_left', 'move_down', 'move_right', 'pause', 'steer'),
            ),
            (
                'paddleslap',
                paddleslap.Game,
                ('player1 up', 'player1 down', 'player2 up', 'player2 down'),
            ),
            ('zombies_aint_my_neighbors', ZombiesAintMyNeighborsTitleScene, ('start',)),
            (
                'zombies_aint_my_neighbors_neighborhood',
                ZombiesAintMyNeighborsNeighborhoodScene,
                ('start', 'walk', 'switch_weapon'),
            ),
        )
        for action in actions
    },
    **{
        (game, PauseScene.__name__, 'quit', InputKind.KEYBOARD): QUITS_ONCE
        for game in PAUSING_GAMES
    },
    **{
        (game, PauseScene.__name__, choice, InputKind.GAMEPAD): NO_GAMEPAD_IN_THE_SESSION
        for game in PAUSING_GAMES
        for choice in GamepadChoice
    },
}


# The static methods a game's or demo's scene builds its ActionMaps in (the workspace's
# convention: ``_create_action_map(options=...)`` returns one map, ``_create_action_maps`` a tuple)
ACTION_MAP_FACTORY_NAMES: tuple[str, ...] = ('_create_action_map', '_create_action_maps')
# The layers whose packages the held-key invariant covers (Bitmappy, the apps layer, builds none)
ACTION_MAP_LAYERS: frozenset[str] = frozenset({'games', 'demos'})
# The ways to make an ActionMap: the constructor and its class methods
ACTION_MAP_MAKERS: frozenset[str] = frozenset({'from_engine_options', 'from_dict'})
# Where games import ActionMap from: the engine's package and its module
ACTION_MAP_CLASS_NAMES: frozenset[str] = frozenset({
    'glitchygames.input.ActionMap',
    'glitchygames.input.action_map.ActionMap',
})


def _action_map_packages() -> list[Any]:
    """Return the games' and demos' import packages, imported (``MEMBER_LAYERS``: the workspace's).

    Returns:
        The package modules, in ``MEMBER_LAYERS`` order.

    """
    return [
        importlib.import_module(package)
        for package, layer in MEMBER_LAYERS.items()
        if layer in ACTION_MAP_LAYERS
    ]


def _modules_of(package: Any) -> Iterator[Any]:
    """Yield a package and every module below it, imported.

    Yields:
        Each module.

    """
    yield package
    for module_info in pkgutil.walk_packages(package.__path__, prefix=f'{package.__name__}.'):
        yield importlib.import_module(module_info.name)


def action_map_scenes() -> dict[type[Scene], Callable[[str], dict[str, ActionMap]]]:
    """Find every scene of the games and demos that builds ActionMaps, from their own code.

    A scene class defined in a game's or demo's package that has an ActionMap factory
    (``ACTION_MAP_FACTORY_NAMES``), its own or inherited (Zombies' title inherits its roster
    scene's), with the factory that builds its maps.

    Returns:
        Each scene class -> a function from an input mode to the scene's maps, by a prefix
        (``''`` for a scene's one map; ``'0 '``, ``'1 '``, ... for a tuple of maps).

    """
    scenes: dict[type[Scene], Callable[[str], dict[str, ActionMap]]] = {}
    for package in _action_map_packages():
        for module in _modules_of(package):
            for _name, scene_class in inspect.getmembers(module, inspect.isclass):
                if scene_class.__module__ != module.__name__ or not issubclass(scene_class, Scene):
                    continue
                factory_name = next(
                    (name for name in ACTION_MAP_FACTORY_NAMES if hasattr(scene_class, name)), None
                )
                if factory_name is not None:
                    scenes[scene_class] = _maps_built_by(getattr(scene_class, factory_name))
    return scenes


def _maps_built_by(factory: Callable[..., Any]) -> Callable[[str], dict[str, ActionMap]]:
    """Return a function building a factory's maps for an input mode, by prefix.

    Returns:
        The function.

    """

    def maps_for(input_mode: str) -> dict[str, ActionMap]:
        built = factory(options={'input_mode': input_mode})
        if isinstance(built, ActionMap):
            return {'': built}
        return {f'{index} ': action_map for index, action_map in enumerate(built)}

    return maps_for


class ActionMapSources(BaseModel):
    """What the games' and demos' source says about their ActionMaps (``scan_action_map_sources``).

    Attributes:
        made_outside_factories: ``<file>:<line>`` of each ActionMap made in no function named in
            ``ACTION_MAP_FACTORY_NAMES``, sorted.
        owners: ``<module>:<qualified name>`` of each class that defines an ActionMap factory or
            makes an ActionMap, and of each module-level function that does (``<module>:<module>``
            for a module's own top-level code).

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    made_outside_factories: tuple[str, ...]
    owners: frozenset[str]


def scan_action_map_sources() -> ActionMapSources:
    """Read every game's and demo's source (``ast``) for where its ActionMaps are made and owned.

    An ActionMap is made by a call of the class or of one of its makers (``ACTION_MAP_MAKERS``),
    however it is spelled: imported under another name, reached as a module's attribute
    (``input.ActionMap``, ``glitchygames.input.action_map.ActionMap``), or a subclass of it
    defined in any of these packages (its own subclasses too).

    Returns:
        The places made outside a factory, and every owner, for ``action_map_scenes`` to be
        compared with.

    """
    sources = [
        (path, _module_name_of(package=package, directory=Path(directory), path=path))
        for package in _action_map_packages()
        for directory in package.__path__
        for path in sorted(Path(directory).rglob('*.py'))
    ]
    trees = {module: ast.parse(path.read_text(encoding='utf-8')) for path, module in sources}
    action_map_names = action_map_class_names(trees=trees)
    made_outside: list[str] = []
    owners: set[str] = set()
    for path, module in sources:
        lines, module_owners = scan_action_map_module(
            tree=trees[module], module=module, action_map_names=action_map_names
        )
        made_outside.extend(f'{path}:{line}' for line in lines)
        owners |= module_owners
    return ActionMapSources(
        made_outside_factories=tuple(sorted(made_outside)), owners=frozenset(owners)
    )


def action_maps_made_outside_factories() -> list[str]:
    """Return every place a game or demo makes an ActionMap outside an ActionMap factory.

    Every map must come from a factory, or ``action_map_scenes`` would not see it.

    Returns:
        ``<file>:<line>`` for each, sorted (empty when every map comes from a factory).

    """
    return list(scan_action_map_sources().made_outside_factories)


def _module_name_of(*, package: Any, directory: Path, path: Path) -> str:
    """Return the import name of a module file of a package.

    Returns:
        The dotted name (``zombies_aint_my_neighbors.feature_card``; a package's own name for its
        ``__init__.py``).

    """
    parts = list(path.relative_to(directory).with_suffix('').parts)
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join([package.__name__, *parts])


def action_map_class_names(*, trees: dict[str, ast.Module]) -> frozenset[str]:
    """Return the full names of ActionMap and of every subclass of it the modules define.

    Returns:
        Dotted names (``glitchygames.input.ActionMap``, ``some_game.maps.GameMap``).

    """
    names = set(ACTION_MAP_CLASS_NAMES)
    found_more = True
    while found_more:
        found_more = False
        for module, tree in trees.items():
            local_names = _local_names(tree=tree, module=module)
            for node in tree.body:
                if (
                    isinstance(node, ast.ClassDef)
                    and f'{module}.{node.name}' not in names
                    and any(
                        _full_name(base, local_names=local_names) in names for base in node.bases
                    )
                ):
                    names.add(f'{module}.{node.name}')
                    found_more = True
    return frozenset(names)


def scan_action_map_module(
    *, tree: ast.Module, module: str, action_map_names: frozenset[str]
) -> tuple[list[int], set[str]]:
    """Return a module's ActionMaps made outside a factory, and the module's ActionMap owners.

    Args:
        tree: The module's parsed source.
        module: Its import name (resolves its relative imports and names its owners).
        action_map_names: Full names of ActionMap and its subclasses
            (``action_map_class_names``).

    Returns:
        The line of each ActionMap made outside a factory, and ``ActionMapSources.owners``' entries
        for this module.

    """
    local_names = _local_names(tree=tree, module=module)
    lines: list[int] = []
    owners: set[str] = set()

    def owner_of(scopes: list[tuple[str, bool]]) -> str:
        classes = [index for index, (_name, is_class) in enumerate(scopes) if is_class]
        end = classes[-1] + 1 if classes else min(len(scopes), 1)
        return f'{module}:{".".join(name for name, _is_class in scopes[:end]) or module}'

    def visit(node: ast.AST, *, scopes: list[tuple[str, bool]], in_factory: bool) -> None:
        if isinstance(node, ast.ClassDef):
            scopes = [*scopes, (node.name, True)]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            in_factory = node.name in ACTION_MAP_FACTORY_NAMES
            if in_factory:
                owners.add(owner_of(scopes) if scopes else f'{module}:{node.name}')
            scopes = [*scopes, (node.name, False)]
        elif isinstance(node, ast.Call) and _makes_an_action_map(
            node.func, local_names=local_names, action_map_names=action_map_names
        ):
            owners.add(owner_of(scopes))
            if not in_factory:
                lines.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, scopes=scopes, in_factory=in_factory)

    visit(tree, scopes=[], in_factory=False)
    return lines, owners


def _local_names(*, tree: ast.Module, module: str) -> dict[str, str]:
    """Return what each name a module imports or defines at any depth stands for, in full.

    Returns:
        Local name -> dotted full name (``import a.b`` binds ``a`` to ``a``; ``import a.b as c``
        binds ``c`` to ``a.b``; ``from a import b as c`` binds ``c`` to ``a.b``; a top-level
        class ``C`` is ``<module>.C``).

    """
    names: dict[str, str] = {
        node.name: f'{module}.{node.name}' for node in tree.body if isinstance(node, ast.ClassDef)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is None:
                    first = alias.name.partition('.')[0]
                    names[first] = first
                else:
                    names[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            source = _imported_from(node=node, module=module)
            for alias in node.names:
                names[alias.asname or alias.name] = f'{source}.{alias.name}'
    return names


def _imported_from(*, node: ast.ImportFrom, module: str) -> str:
    """Return the full name of the module a ``from ... import`` reads, its relative dots resolved.

    Returns:
        The dotted module name.

    """
    if node.level == 0:
        return node.module or ''
    # A module's package is its name without its last part; a package's __init__ is resolved as
    # if it were a module in itself, which the workspace's packages never import relatively from
    base = module.split('.')[: -node.level]
    return '.'.join([*base, *([node.module] if node.module else [])])


def _full_name(expression: ast.expr, *, local_names: dict[str, str]) -> str | None:
    """Return a name or attribute chain's full dotted name, its first name resolved.

    Returns:
        The dotted name, or None for anything else (a call, a subscript).

    """
    if isinstance(expression, ast.Name):
        return local_names.get(expression.id, expression.id)
    if isinstance(expression, ast.Attribute):
        owner = _full_name(expression.value, local_names=local_names)
        return None if owner is None else f'{owner}.{expression.attr}'
    return None


def _makes_an_action_map(
    function: ast.expr, *, local_names: dict[str, str], action_map_names: frozenset[str]
) -> bool:
    """Report whether a call's function is ActionMap (or a subclass) or one of its makers.

    Returns:
        True for the class itself and for ``ACTION_MAP_MAKERS`` called on it.

    """
    if _full_name(function, local_names=local_names) in action_map_names:
        return True
    return (
        isinstance(function, ast.Attribute)
        and function.attr in ACTION_MAP_MAKERS
        and _full_name(function.value, local_names=local_names) in action_map_names
    )
