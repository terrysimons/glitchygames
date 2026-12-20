"""Every game's held key acts once per press: its repeats name no action and press nothing.

The invariant of bugs/2026-12-19-a-held-key-repeats-its-action.md. With key repeat on, SDL sends
more key-downs for a held key; ``ActionMap`` named the key's action for each, so a held jump key
jumped again on every landing. Here each key binding of every game's gameplay ActionMaps
(``GAMEPLAY_ACTION_MAPS``, built by the games' own code) is held through the engine with SDL's
repeats (``RunningGame.hold_key``), and every ActionMap the run uses is watched:

- on the press, the binding's action is named (``get_actions``) or just pressed
  (``handle_event``): the positive precondition, so a case whose key never reached its map fails;
- on every repeat, no map names an action or newly sets ``just_pressed`` for one, whichever scene
  is active by then (a pause screen, the next scene).

No binding of these maps asks for repeats (``bind(key_repeats=True)``); one that did would fail
here and be listed as an exception with its reason.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pygame
import pytest

from glitchygames.input.action_map import SETTINGS_KEY, ActionMap
from glitchygames.testing.keys import QWERTY_SCANCODES
from tests.replay.golden_replay_controls import GAMEPLAY_ACTION_MAPS
from tests.running_game_support import key_repeat_frames, running_game

if TYPE_CHECKING:
    from collections.abc import Callable

    from pytest_mock import MockerFixture

    from glitchygames.events import HashableEvent
    from glitchygames.scenes import Scene

# The press, then 5 of SDL's repeats (from frame 30, every 2 frames), then the release
HELD_FRAMES = 40
# The run's input mode, as the games' goldens run (golden_game's default)
INPUT_MODE = 'joystick'


def _key_of_scancode(scancode: int) -> int:
    """Return the key whose US QWERTY position is ``scancode`` (the lowest key code if several).

    Returns:
        The key code (``key_event`` gives the event this position back).

    """
    return min(key for key, position in QWERTY_SCANCODES.items() if position == scancode)


def _key_binding_cases() -> list[Any]:
    """Return one case per key binding of every game's gameplay ActionMaps.

    Returns:
        ``pytest.param(scene_class, action, key)`` for each, its id naming game, action and key.

    """
    cases: list[Any] = []
    for game, (scene_class, action_maps) in GAMEPLAY_ACTION_MAPS.items():
        for prefix, action_map in action_maps(INPUT_MODE).items():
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
                    cases.append(
                        pytest.param(
                            scene_class,
                            action,
                            key,
                            id=f'{game}-{prefix}{action}-{pygame.key.name(key)}',
                        )
                    )
    return cases


KEY_BINDING_CASES = _key_binding_cases()


def test_there_are_key_bindings_to_hold():
    """An empty table would leave the invariant below with no case (it would pass on nothing)."""
    assert len(KEY_BINDING_CASES) > 1


class ActionWatch:
    """What every ActionMap did with each key press of a hold, by the frame it came in."""

    def __init__(self) -> None:
        """Start at the press's frame, with nothing seen."""
        self.frame = 0
        # (frame, action) for each action a map named for a key press, or just pressed on one
        self.named: list[tuple[int, str]] = []
        self.just_pressed: list[tuple[int, str]] = []

    def watch(self, *, mocker: MockerFixture) -> None:
        """Wrap every map's ``get_actions`` and ``handle_event`` to note what they do."""
        get_actions = ActionMap.get_actions
        handle_event = ActionMap.handle_event

        def noting_get_actions(action_map: ActionMap, event: HashableEvent) -> list[str]:
            actions = get_actions(action_map, event)
            if event.type == pygame.KEYDOWN:
                self.named.extend((self.frame, action) for action in actions)
            return actions

        def noting_handle_event(action_map: ActionMap, event: HashableEvent) -> None:
            actions = [name for name in action_map.to_dict() if name != SETTINGS_KEY]
            before = {name for name in actions if action_map.just_pressed(name)}
            handle_event(action_map, event)
            if event.type == pygame.KEYDOWN:
                self.just_pressed.extend(
                    (self.frame, name)
                    for name in actions
                    if name not in before and action_map.just_pressed(name)
                )

        mocker.patch.object(ActionMap, 'get_actions', autospec=True, side_effect=noting_get_actions)
        mocker.patch.object(
            ActionMap, 'handle_event', autospec=True, side_effect=noting_handle_event
        )

    def next_frame(self, frame: int) -> None:
        """Count the frame just run (``RunningGame.hold_key``'s ``after_each_frame``)."""
        self.frame = frame + 1


@pytest.mark.draws_frames
@pytest.mark.parametrize(('scene_class', 'action', 'key'), KEY_BINDING_CASES)
def test_a_held_key_acts_once_per_press(
    scene_class: type[Scene], action: str, key: int, mocker: MockerFixture
):
    """The key held with SDL's repeats: its action on the press, nothing on any repeat."""
    with running_game(scene_class=scene_class, frame_seconds=1 / 60) as (game, _scene):
        game.settle(frames=1)
        watch = ActionWatch()
        watch.watch(mocker=mocker)
        repeat_frames = set(key_repeat_frames(frames=HELD_FRAMES))
        assert repeat_frames

        next_frame: Callable[[int], None] = watch.next_frame
        game.hold_key(key, frames=HELD_FRAMES, after_each_frame=next_frame)
        # Whatever the release brought up (PaddleSlap pauses on Space's release) draws
        game.settle()

        assert (0, action) in {*watch.named, *watch.just_pressed}
        assert [seen for seen in watch.named if seen[0] in repeat_frames] == []
        assert [seen for seen in watch.just_pressed if seen[0] in repeat_frames] == []
