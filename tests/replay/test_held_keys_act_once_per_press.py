"""Every held key acts once per press: its repeats name no action and press nothing.

The invariant of bugs/2026-12-19-a-held-key-repeats-its-action.md. With key repeat on, SDL sends
more key-downs for a held key; ``ActionMap`` named the key's action for each, so a held jump key
jumped again on every landing.

Every scene of the games and demos that builds ActionMaps is found from their code
(``action_map_scenes`` in tests/replay/golden_replay_controls.py: each scene class with an
ActionMap factory, own or inherited), and no game or demo makes a map anywhere else
(``action_maps_made_outside_factories``). Each key binding of each such scene's maps is held
through the engine with SDL's repeats (``RunningGame.hold_key``), the scene started on its own,
and every ActionMap the run uses is watched:

- on the press, the binding's action is named (``get_actions``) or just pressed
  (``handle_event``): the positive precondition, so a case whose key never reached its map fails;
- on every repeat, no map names an action, or newly sets ``just_pressed`` for one, unless that
  map's binding of the key asks for repeats (``bind(key_repeats=True)``), whichever scene is
  active by then (a pause screen, the next scene);
- a repeat reaches some map, but in the cases ``REPEATS_REACH_NO_MAP`` names with their reason
  (a takeover the press opened takes them): a case that holds nothing is listed, not counted.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Any

import pygame
import pytest

from glitchygames.events import KeyEvent
from glitchygames.input.action_map import SETTINGS_KEY, ActionMap
from glitchygames.logical_names import logical_name
from glitchygames.testing.keys import QWERTY_SCANCODES
from tests.replay.golden_replay_controls import (
    ACTION_MAP_FACTORY_NAMES,
    action_map_class_names,
    action_map_scenes,
    action_maps_made_outside_factories,
    scan_action_map_module,
    scan_action_map_sources,
)
from tests.running_game_support import key_repeat_frames, running_game

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

    from glitchygames.events import HashableEvent
    from glitchygames.scenes import Scene

# The press, then 5 of SDL's repeats (from frame 30, every 2 frames), then the release
HELD_FRAMES = 40
# The run's input mode, as the games' goldens run (golden_game's default)
INPUT_MODE = 'joystick'
# Base scenes that cannot start on their own (by logical name), with why: each one's maps are
# held through a subclass that inherits its factory (checked below)
HELD_THROUGH_A_SUBCLASS: dict[str, str] = {
    'games.brave_adventurer_core.scene:BraveAdventurerSceneBase': (
        "the editions' base: it has no level manager (LEVEL_MANAGER_CLASS); the Papyrus "
        'Edition inherits its map'
    ),
    'games.zombies_aint_my_neighbors.roster_scene:RosterScene': (
        "Zombies' base screen: it says no start (NotImplementedError); the title inherits its map"
    ),
}
# The pause screen opens on the press and takes the key's repeats: no game map sees them
PAUSED_ON_THE_PRESS = 'the press opens the pause screen, which takes the repeats'
# Owners of an ActionMap factory or of a map made in the source that are no scene, with why (the
# engine's GamepadChoice builds its own, outside the games' and demos' packages scanned here)
OWNERS_THAT_ARE_NO_SCENE: dict[str, str] = {}
# Cases whose repeats reach no ActionMap, by case id, with the reason
REPEATS_REACH_NO_MAP: dict[str, str] = {
    **{
        f'games.{scene}-pause-p': PAUSED_ON_THE_PRESS
        for scene in (
            'brave_adventurer.game:BraveAdventurerScene',
            'brave_adventurer_papyrus.game:PapyrusBraveAdventurerScene',
            'clockwork_keep.game:ClockworkKeepScene',
            'mr_muncher.game:MrMuncherScene',
            'zombies_aint_my_neighbors.demo_neighborhood:DemoNeighborhoodScene',
            'zombies_aint_my_neighbors.feature_card:FeatureCardScene',
            'zombies_aint_my_neighbors.game_over:GameOverScene',
            'zombies_aint_my_neighbors.neighborhood:NeighborhoodScene',
            'zombies_aint_my_neighbors.title:TitleScene',
        )
    },
    # In the yard, Start pauses (neighborhood.py), on Return or the keypad's Enter
    **{
        f'games.zombies_aint_my_neighbors.{scene}-start-{key}': PAUSED_ON_THE_PRESS
        for scene in ('neighborhood:NeighborhoodScene', 'demo_neighborhood:DemoNeighborhoodScene')
        for key in ('return', 'enter')
    },
}


def _key_of_scancode(scancode: int) -> int:
    """Return the key whose US QWERTY position is ``scancode`` (the lowest key code if several).

    Returns:
        The key code (``key_event`` gives the event this position back).

    """
    return min(key for key, position in QWERTY_SCANCODES.items() if position == scancode)


def _key_binding_cases() -> list[Any]:
    """Return one case per key binding of every ActionMap scene's maps.

    Returns:
        ``pytest.param(scene_class, action, key)`` for each, its id naming the scene (its logical
        name), the action and the key.

    """
    cases: list[Any] = []
    for scene_class, maps_for in action_map_scenes().items():
        if logical_name(scene_class=scene_class) in HELD_THROUGH_A_SUBCLASS:
            continue
        for prefix, action_map in maps_for(INPUT_MODE).items():
            for action, entries in action_map.to_dict().items():
                if action == SETTINGS_KEY:
                    continue
                for entry in entries:
                    if entry['type'] != pygame.event.event_name(pygame.KEYDOWN):
                        continue
                    key = (
                        _key_of_scancode(entry['scancode'])
                        if 'scancode' in entry
                        else entry['code']
                    )
                    case_id = (
                        f'{logical_name(scene_class=scene_class)}-{prefix}{action}-'
                        f'{pygame.key.name(key)}'
                    )
                    cases.append(pytest.param(scene_class, action, key, id=case_id))
    return cases


KEY_BINDING_CASES = _key_binding_cases()


def test_there_are_key_bindings_to_hold():
    """An empty table would leave the invariant below with no case (it would pass on nothing)."""
    assert len(KEY_BINDING_CASES) > 1


def test_every_action_map_comes_from_a_factory():
    """A map made elsewhere would not be found, so its bindings would never be held here."""
    assert action_maps_made_outside_factories() == []


def test_the_scenes_found_are_every_owner_of_a_map_in_the_source():
    """Every class or function the source shows owning a factory or making a map is a scene found.

    The other way from the check above: a scene ``action_map_scenes`` missed (an import that
    failed, a class it skipped) has its factory in the source, so it is an owner here and fails.
    An owner that is no scene is named in ``OWNERS_THAT_ARE_NO_SCENE`` with its reason.
    """
    owners = scan_action_map_sources().owners
    scenes_found = {
        f'{scene_class.__module__}:{scene_class.__qualname__}'
        for scene_class in action_map_scenes()
        if any(name in vars(scene_class) for name in ACTION_MAP_FACTORY_NAMES)
    }
    assert set(OWNERS_THAT_ARE_NO_SCENE) - owners == set()
    assert owners - set(OWNERS_THAT_ARE_NO_SCENE) == scenes_found


def test_the_source_scan_reads_every_spelling_of_action_map():
    """An aliased import, a module's attribute, a relative import and a subclass all count."""
    maps_source = (
        'from glitchygames.input import ActionMap\n'
        'class GameMap(ActionMap): ...\n'
        'class DeeperMap(GameMap): ...\n'
    )
    scene_source = (
        'import glitchygames.input as engine_input\n'
        'import glitchygames.input.action_map\n'
        'from glitchygames import input\n'
        'from glitchygames.input.action_map import ActionMap as Map\n'
        'from .maps import DeeperMap, GameMap\n'
        'class Aliased:\n'
        '    def build(self): return Map()\n'
        'class ModuleAttribute:\n'
        '    def build(self): return engine_input.ActionMap.from_dict({})\n'
        'class PackageAttribute:\n'
        '    def build(self): return input.ActionMap()\n'
        'class DottedImport:\n'
        '    def build(self):\n'
        '        return glitchygames.input.action_map.ActionMap.from_engine_options(options={})\n'
        'class Subclassed:\n'
        '    def build(self): return GameMap()\n'
        'class SubclassedTwice:\n'
        '    def build(self): return DeeperMap()\n'
        'class Factory:\n'
        '    @staticmethod\n'
        '    def _create_action_map(*, options): return Map()\n'
        'class Outer:\n'
        '    class Inner:\n'
        '        def build(self): return Map()\n'
        'def module_function(): return Map()\n'
        'class NoMap:\n'
        '    def build(self): return dict()\n'
    )
    trees = {
        'some_game.maps': ast.parse(maps_source),
        'some_game.scene': ast.parse(scene_source),
    }
    action_map_names = action_map_class_names(trees=trees)
    assert {'some_game.maps.GameMap', 'some_game.maps.DeeperMap'} <= action_map_names

    lines, owners = scan_action_map_module(
        tree=trees['some_game.scene'], module='some_game.scene', action_map_names=action_map_names
    )

    assert owners == {
        f'some_game.scene:{owner}'
        for owner in (
            'Aliased',
            'ModuleAttribute',
            'PackageAttribute',
            'DottedImport',
            'Subclassed',
            'SubclassedTwice',
            'Factory',
            'Outer.Inner',
            'module_function',
        )
    }
    # Every map but the factory's is made outside a factory
    assert len(lines) == len(owners) - 1


def test_each_base_held_through_a_subclass_has_one():
    """A base scene left out is held through a subclass that inherits its maps' factory."""
    scenes = {
        logical_name(scene_class=scene_class): scene_class for scene_class in action_map_scenes()
    }
    for base_name in HELD_THROUGH_A_SUBCLASS:
        base = scenes[base_name]
        factory_name = next(name for name in ACTION_MAP_FACTORY_NAMES if hasattr(base, name))
        assert any(
            scene_class is not base
            and issubclass(scene_class, base)
            and name not in HELD_THROUGH_A_SUBCLASS
            and getattr(scene_class, factory_name) is getattr(base, factory_name)
            for name, scene_class in scenes.items()
        ), f'no subclass of {base_name} holds its maps'


def test_the_cases_that_reach_no_map_are_cases():
    """Every case named in ``REPEATS_REACH_NO_MAP`` is one of the cases (no stale entry)."""
    case_ids = {case.id for case in KEY_BINDING_CASES}
    assert set(REPEATS_REACH_NO_MAP) - case_ids == set()


def _asks_for_repeats(action_map: ActionMap, *, action: str, event: HashableEvent) -> bool:
    """Report whether the map binds the event's key to the action with ``key_repeats=True``.

    Returns:
        True if one of the action's key bindings matching the event asks for repeats.

    """
    return any(
        entry.get('key_repeats') is True
        and (
            entry.get('code') == event.dict.get('key')
            or entry.get('scancode') == event.dict.get('scancode')
        )
        for entry in action_map.to_dict().get(action, [])
    )


def test_a_binding_that_asks_for_repeats_is_allowed_them():
    """The invariant lets a repeat act only through a binding of its key with key_repeats=True."""
    action_map = ActionMap()
    action_map.bind('next', scancode=pygame.KSCAN_DOWN, key_repeats=True)
    action_map.bind('jump', keyboard=pygame.K_UP)
    down = KeyEvent(type=pygame.KEYDOWN, key=pygame.K_DOWN, scancode=pygame.KSCAN_DOWN, mod=0)
    up = KeyEvent(type=pygame.KEYDOWN, key=pygame.K_UP, scancode=pygame.KSCAN_UP, mod=0)
    assert _asks_for_repeats(action_map, action='next', event=down)
    assert not _asks_for_repeats(action_map, action='jump', event=up)
    assert not _asks_for_repeats(action_map, action='next', event=up)


class ActionWatch:
    """What every ActionMap did with each key press of a hold, by the frame it came in."""

    def __init__(self) -> None:
        """Start at the press's frame, with nothing seen."""
        self.frame = 0
        self.repeat_frames: set[int] = set()
        # (frame, action) for each action a map named for a key press, or just pressed on one
        self.named: list[tuple[int, str]] = []
        self.just_pressed: list[tuple[int, str]] = []
        # Those of a repeat that no binding asked for
        self.acted_on_repeats: list[tuple[int, str]] = []
        # How many times a map was handed a repeat
        self.repeats_seen = 0

    def _note(self, *, kind: list[tuple[int, str]], action_map: ActionMap, event: Any, action: str):
        kind.append((self.frame, action))
        if self.frame in self.repeat_frames and not _asks_for_repeats(
            action_map, action=action, event=event
        ):
            self.acted_on_repeats.append((self.frame, action))

    def watch(self, *, mocker: MockerFixture) -> None:
        """Wrap every map's ``get_actions`` and ``handle_event`` to note what they do."""
        get_actions = ActionMap.get_actions
        handle_event = ActionMap.handle_event

        def noting_get_actions(action_map: ActionMap, event: HashableEvent) -> list[str]:
            actions = get_actions(action_map, event)
            if event.type == pygame.KEYDOWN:
                self._count_repeat()
                for action in actions:
                    self._note(kind=self.named, action_map=action_map, event=event, action=action)
            return actions

        def noting_handle_event(action_map: ActionMap, event: HashableEvent) -> None:
            actions = [name for name in action_map.to_dict() if name != SETTINGS_KEY]
            before = {name for name in actions if action_map.just_pressed(name)}
            handle_event(action_map, event)
            if event.type == pygame.KEYDOWN:
                self._count_repeat()
                for action in actions:
                    if action not in before and action_map.just_pressed(action):
                        self._note(
                            kind=self.just_pressed,
                            action_map=action_map,
                            event=event,
                            action=action,
                        )

        mocker.patch.object(ActionMap, 'get_actions', autospec=True, side_effect=noting_get_actions)
        mocker.patch.object(
            ActionMap, 'handle_event', autospec=True, side_effect=noting_handle_event
        )

    def _count_repeat(self) -> None:
        if self.frame in self.repeat_frames:
            self.repeats_seen += 1

    def next_frame(self, frame: int) -> None:
        """Count the frame just run (``RunningGame.hold_key``'s ``after_each_frame``)."""
        self.frame = frame + 1


@pytest.mark.draws_frames
@pytest.mark.parametrize(('scene_class', 'action', 'key'), KEY_BINDING_CASES)
def test_a_held_key_acts_once_per_press(
    request: pytest.FixtureRequest,
    scene_class: type[Scene],
    action: str,
    key: int,
    mocker: MockerFixture,
):
    """The key held with SDL's repeats: its action on the press, nothing asked for on a repeat."""
    case_id = request.node.callspec.id
    with running_game(scene_class=scene_class, frame_seconds=1 / 60) as (game, _scene):
        game.settle(frames=1)
        watch = ActionWatch()
        watch.repeat_frames = set(key_repeat_frames(frames=HELD_FRAMES))
        assert watch.repeat_frames
        watch.watch(mocker=mocker)

        game.hold_key(key, frames=HELD_FRAMES, after_each_frame=watch.next_frame)
        # Whatever the release brought up (PaddleSlap pauses on Space's release) draws
        game.settle()

        assert (0, action) in {*watch.named, *watch.just_pressed}
        assert watch.acted_on_repeats == []
        if case_id in REPEATS_REACH_NO_MAP:
            assert watch.repeats_seen == 0, f'listed as reaching no map, but {case_id} does'
        else:
            assert watch.repeats_seen > 0, f'no repeat reached a map: list {case_id} with a reason'
