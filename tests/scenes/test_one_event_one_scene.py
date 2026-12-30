"""One event stays with one scene, and a closing takeover hands back right after its event.

Two rules (``SceneManager.deliver_event``, docs/architecture/event_system.md):

- **Scenes change between events, never during one.** A manager sends one event to several scene
  handlers (a release, then its chord), each looked up on the active scene. ``switch_to_scene``
  called inside one of them waits until the event is over, so they all run on one scene
  (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
- **A takeover that asked to hand back does so as that event ends**, not at the frame's end, so the
  frame's later events reach the scene it hands back to
  (bugs/2026-12-15-escape-pressed-and-let-go-in-one-frame-closes-the-dialog-and-the-game.md).

Real scenes run on the real SceneManager through the harness engine's frame loop, and the events
are real posted ones.
"""

import functools
import logging
from typing import TYPE_CHECKING, Any, Self, override

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager
from glitchygames.scenes import Scene
from glitchygames.scenes.builtin_scene import BuiltInScene
from glitchygames.scenes.builtin_scenes.game_over_scene import GameOverScene
from glitchygames.scenes.builtin_scenes.pause_scene import PauseScene
from glitchygames.sprites import Sprite
from glitchygames.transitions import FadeTransition
from glitchygames.ui.dialogs import (
    DeleteAnimationDialogScene,
    DeleteFrameDialogScene,
    InputConfirmationDialogScene,
    LoadDialogScene,
    NewCanvasDialogScene,
    SaveDialogScene,
)
from tests.input.stand_in_devices import STAND_IN_STICK
from tests.scenes.builtin_scenes.test_builtin_scenes_handle_every_event import (
    EVENT_CASES,
    GAME_EVENT_SUBTYPE,
    _before,
    _drag_then_drop,
    _event,
)
from tests.scenes.builtin_scenes.test_pause_screen import (
    WALK_ACTION,
    AnyButtonClickableGame,
    DeviceTolerantGame,
    HeldInputGame,
    _confirmation_dialog,
    _left_mouse_button,
    _mouse_button,
    _posted_key,
    _space,
    _start_held_input_game,
)
from tests.world.test_frame_integration import step
from tests.world.test_transition_input import step_until_transition_ends

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.engine import GameEngine
    from glitchygames.events.base import KeyEvent, MouseButtonEvent
    from glitchygames.input.input_devices import InputDevice

# Every handler an event can reach a scene through, from the base scene
SCENE_HANDLERS = tuple(
    sorted(name for name in dir(Scene) if name.startswith('on_') and name.endswith('_event'))
)
# The one handler call that may leave the scene an event belongs to: the mouse manager keeps the
# sprite under the pointer past a scene switch, so the next motion tells that old sprite it lost
# the focus. A known neighbor of this defect, not fixed (plans/future-work.md, "Mouse focus
# outlives a scene switch"); fixing it removes this exception, and
# test_the_old_sprite_is_told_it_lost_the_focus_by_the_next_event fails until it is removed
OLD_SPRITE_LOSES_FOCUS = 'sprite.on_mouse_unfocus_event'


class Journal:
    """What the recording scenes' handlers were called, in order, and where one asks to leave."""

    def __init__(self) -> None:
        """Start empty, with no scene change planted."""
        self.calls: list[tuple[str, str]] = []
        self.leave_at_call: int | None = None
        self.leave: Callable[[], object] = lambda: None
        # What every later handler call does, once one asked to leave
        self.after_leaving: Callable[[], None] = lambda: None

    def note(self, *, scene: RecordingScene, handler_name: str) -> None:
        """Note one handler call; ask for the planted scene change if this is its place."""
        call_number = len(self.calls)
        self.calls.append((scene.label, handler_name))
        if call_number == self.leave_at_call:
            self.leave()
        elif self.leave_at_call is not None and call_number > self.leave_at_call:
            self.after_leaving()

    def start_over(
        self, *, leave_at_call: int | None = None, leave: Callable[[], object] = lambda: None
    ) -> None:
        """Forget the calls, and plant ``leave`` in the handler call with this number."""
        self.calls.clear()
        self.leave_at_call = leave_at_call
        self.leave = leave
        self.after_leaving = lambda: None


class RecordingScene(Scene):
    """A scene whose every event handler notes its call (``recording_handlers`` sets them)."""

    NAME = 'Recording'
    VERSION = '1.0'

    def __init__(self: Self, *, label: str, journal: Journal, options: dict[str, Any]) -> None:
        """Keep the label and journal, with a sprite in the corner the events point at."""
        super().__init__(options=options)
        self.label = label
        self.journal = journal
        self.background_color = (20, 60, 90)
        self.spot = FocusSprite(scene=self)

    @override
    def on_input_device_added(self: Self, *, device: InputDevice) -> None:
        """Note the call."""
        self.journal.note(scene=self, handler_name='on_input_device_added')

    @override
    def on_input_device_removed(self: Self, *, device: InputDevice) -> None:
        """Note the call."""
        self.journal.note(scene=self, handler_name='on_input_device_removed')


class RecordingTakeover(RecordingScene):
    """A recording scene that takes over, as a game's own pause screen does."""

    PAUSES_PREVIOUS_SCENE = True


class FocusSprite(Sprite):
    """A sprite under the pointer that notes when the mouse moves over it, comes and goes."""

    def __init__(self: Self, *, scene: RecordingScene) -> None:
        """Cover the window's corner."""
        super().__init__(x=0, y=0, width=60, height=60, groups=scene.all_sprites)
        self.recording_scene = scene
        self.image.fill((200, 30, 30))

    def _note(self: Self, handler_name: str) -> None:
        self.recording_scene.journal.note(
            scene=self.recording_scene, handler_name=f'sprite.{handler_name}'
        )

    @override
    def on_mouse_motion_event(self: Self, event: Any) -> None:
        """Note the call."""
        self._note('on_mouse_motion_event')

    @override
    def on_mouse_focus_event(self: Self, event: Any, entering_focus: Any) -> None:
        """Note the call."""
        self._note('on_mouse_focus_event')

    @override
    def on_mouse_unfocus_event(self: Self, event: Any, leaving_focus: Any = None) -> None:
        """Note the call (the mouse manager passes only the event)."""
        self._note('on_mouse_unfocus_event')


def _noting_handler(handler_name: str) -> Callable[..., None]:
    """Return a scene handler that only notes its call.

    Returns:
        The handler.

    """

    def handler(scene: RecordingScene, *_arguments: object, **_keywords: object) -> None:
        scene.journal.note(scene=scene, handler_name=handler_name)

    return handler


@pytest.fixture
def recording_handlers(mocker):
    """Make every event handler of RecordingScene note its call, whatever the family."""
    for handler_name in SCENE_HANDLERS:
        mocker.patch.object(RecordingScene, handler_name, new=_noting_handler(handler_name))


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


def _two_recording_scenes(
    scene_manager: GoldenTraceSceneManager,
) -> tuple[Journal, RecordingScene, RecordingScene]:
    """Make the recording scene labeled 'first' active, with one labeled 'second' to switch to.

    Returns:
        The journal both write to, and the two scenes.

    """
    game = _start_held_input_game(scene_manager, game_class=DeviceTolerantGame)
    scene_manager.register_game_event(event_type=GAME_EVENT_SUBTYPE, callback=lambda _: None)
    journal = Journal()
    first = RecordingScene(label='first', journal=journal, options=game.options)
    second = RecordingScene(label='second', journal=journal, options=game.options)
    scene_manager.switch_to_scene(first)
    step(scene_manager)
    return journal, first, second


def _calls_of_one_event(
    *, posted: tuple[pygame.event.Event, ...], event_number: int, switch_at_call: int | None
) -> tuple[list[tuple[str, str]], Scene | None]:
    """Run a fresh game up to one event, and return the handler calls that event makes.

    Args:
        posted: The events of the case, in order.
        event_number: Which of them is looked at; those before it run in the frame before.
        switch_at_call: The handler call that switches to the second scene (None: none does).

    Returns:
        The calls as (scene label, handler name), and the scene active after the event's frame.

    """
    GoldenTraceSceneManager.uninstall()
    scene_manager = GoldenTraceSceneManager.install()
    journal, _first, second = _two_recording_scenes(scene_manager)
    step(scene_manager, *_before(posted[0].type), *posted[:event_number])
    journal.start_over(
        leave_at_call=switch_at_call, leave=lambda: scene_manager.switch_to_scene(second)
    )
    step(scene_manager, posted[event_number])
    return list(journal.calls), scene_manager.active_scene


def _unpause(*, game: RecordingScene, elsewhere: RecordingScene) -> RecordingScene:
    """Resume the paused game.

    Returns:
        The scene that must be active after it.

    """
    del elsewhere
    game.unpause()
    return game


def _unpause_then_switch(*, game: RecordingScene, elsewhere: RecordingScene) -> RecordingScene:
    """Resume the paused game, then switch on from it (a pause screen's "Give up").

    Returns:
        The scene that must be active after it.

    """
    game.unpause()
    game.scene_manager.switch_to_scene(elsewhere)
    return elsewhere


def _calls_around_an_unpause(
    *,
    posted: tuple[pygame.event.Event, ...],
    event_number: int,
    unpause_at_call: int | None,
    leaving: Callable[..., RecordingScene] = _unpause,
) -> tuple[list[str], list[str], Scene | None]:
    """Run an event on a takeover that resumes the game in one of the event's handlers.

    Args:
        posted: The events of the case, in order.
        event_number: Which of them is looked at; those before it run in the frame before.
        unpause_at_call: The takeover's handler call that runs ``leaving`` (None: it runs right
            after the event's frame, outside any event).
        leaving: How the takeover is left: ``_unpause`` or ``_unpause_then_switch``.

    Returns:
        The takeover's handler calls for the event, what the game was given since the takeover
        came up, and the scene active at the end.

    """
    GoldenTraceSceneManager.uninstall()
    scene_manager = GoldenTraceSceneManager.install()
    journal, game, elsewhere = _two_recording_scenes(scene_manager)
    step(scene_manager, *_before(posted[0].type))
    journal.start_over()
    takeover = RecordingTakeover(label='takeover', journal=journal, options=game.options)
    game.next_scene = takeover
    step(scene_manager)
    step(scene_manager, *posted[:event_number])
    calls_before = len(journal.calls)
    journal.leave = lambda: leaving(game=game, elsewhere=elsewhere)
    if unpause_at_call is not None:
        journal.leave_at_call = calls_before + unpause_at_call
    step(scene_manager, posted[event_number])
    if unpause_at_call is None:
        leaving(game=game, elsewhere=elsewhere)
    during_the_event = journal.calls[calls_before:]
    return (
        [handler_name for label, handler_name in during_the_event if label == 'takeover'],
        [handler_name for label, handler_name in journal.calls if label == 'first'],
        scene_manager.active_scene,
    )


class TestOneEventStaysWithOneScene:
    """Rule 1: scenes change between events, never during one."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('posted', EVENT_CASES)
    @pytest.mark.usefixtures('isolated_scene_manager', 'recording_handlers')
    def test_a_switch_in_any_handler_leaves_the_event_with_its_scene(self, posted):
        """Every event type, button, drag and drop: a switch planted in each handler in turn.

        The event's handlers are the same calls, on the same scene, as when nothing switches;
        the second scene is active once the event is over. The types are the engine's own
        (``test_the_event_types_are_the_engines_handler_map`` holds EVENT_CASES to its map).
        """
        for event_number in range(len(posted)):
            undisturbed, _active = _calls_of_one_event(
                posted=posted, event_number=event_number, switch_at_call=None
            )
            assert {label for label, _handler_name in undisturbed} <= {'first'}
            for switch_at_call in range(len(undisturbed)):
                calls, active_scene = _calls_of_one_event(
                    posted=posted, event_number=event_number, switch_at_call=switch_at_call
                )

                assert calls == undisturbed, f'switching in {undisturbed[switch_at_call]}'
                assert isinstance(active_scene, RecordingScene)
                assert active_scene.label == 'second'

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('leaving', 'left_for'),
        [
            pytest.param(_unpause, 'first', id='unpause'),
            pytest.param(_unpause_then_switch, 'second', id='unpause-then-switch'),
        ],
    )
    @pytest.mark.parametrize('posted', EVENT_CASES)
    @pytest.mark.usefixtures('isolated_scene_manager', 'recording_handlers')
    def test_an_unpause_in_any_handler_is_an_unpause_right_after_the_event(
        self, posted, leaving, left_for
    ):
        """Every event type again, left through ``unpause()``: the game loses and repeats nothing.

        Alone, and with a switch to another scene right behind it. Whichever of the event's
        handlers resumes the game, the whole event stays the takeover's,
        and the game is given exactly what it is given when resumed right after the event: the
        releases, stick values and device changes kept for it, this event's included.
        """
        for event_number in range(len(posted)):
            of_the_takeover, given_to_the_game, _active = _calls_around_an_unpause(
                posted=posted, event_number=event_number, unpause_at_call=None, leaving=leaving
            )
            for unpause_at_call in range(len(of_the_takeover)):
                calls, given, active_scene = _calls_around_an_unpause(
                    posted=posted,
                    event_number=event_number,
                    unpause_at_call=unpause_at_call,
                    leaving=leaving,
                )

                where = f'resuming in {of_the_takeover[unpause_at_call]}'
                assert calls == of_the_takeover, where
                assert given == given_to_the_game, where
                assert isinstance(active_scene, RecordingScene)
                assert active_scene.label == left_for

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('posted', EVENT_CASES)
    @pytest.mark.usefixtures('isolated_scene_manager', 'recording_handlers')
    def test_a_stop_in_any_handler_is_never_lost(self, posted):
        """Every event type again: one handler stops the run, and every later one asks to go on.

        The event's handlers all still run on its scene, and then the run has no scene.
        """
        for event_number in range(len(posted)):
            undisturbed, _active = _calls_of_one_event(
                posted=posted, event_number=event_number, switch_at_call=None
            )
            for stop_at_call in range(len(undisturbed)):
                GoldenTraceSceneManager.uninstall()
                scene_manager = GoldenTraceSceneManager.install()
                journal, _first, second = _two_recording_scenes(scene_manager)
                step(scene_manager, *_before(posted[0].type), *posted[:event_number])
                journal.start_over(leave_at_call=stop_at_call, leave=scene_manager.stop)
                journal.after_leaving = functools.partial(scene_manager.switch_to_scene, second)
                post_input_event(posted[event_number])
                # Only the events, because a frame goes on to draw the scene that is gone: a
                # to-do in plans/future-work.md
                _engine_of(scene_manager).process_events()

                assert journal.calls == undisturbed, f'stopping in {undisturbed[stop_at_call]}'
                assert scene_manager.active_scene is None

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('posted', 'given_to_the_game'),
        [
            pytest.param((_event(pygame.KEYUP),), ['on_key_up_event'], id='key-up'),
            pytest.param(
                (_event(pygame.JOYDEVICEREMOVED),), ['on_input_device_removed'], id='removed'
            ),
            pytest.param((_event(pygame.JOYDEVICEADDED),), ['on_input_device_added'], id='added'),
        ],
    )
    @pytest.mark.usefixtures('isolated_scene_manager', 'recording_handlers')
    def test_the_unpause_invariant_sees_kept_input(self, posted, given_to_the_game):
        """The comparison is not of two empty lists: these events are kept for the game."""
        _calls, given, _active = _calls_around_an_unpause(
            posted=posted, event_number=0, unpause_at_call=None
        )

        assert given == given_to_the_game

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('posted', 'expected_handlers'),
        [
            pytest.param(
                (_event(pygame.KEYUP),), {'on_key_up_event', 'on_key_chord_up_event'}, id='key-up'
            ),
            pytest.param(
                _drag_then_drop(1),
                {
                    'on_left_mouse_button_up_event',
                    'on_mouse_button_up_event',
                    'on_mouse_drop_event',
                    'on_left_mouse_drop_event',
                },
                id='drop',
            ),
            pytest.param(
                (_event(pygame.JOYDEVICEREMOVED),),
                {'on_joy_device_removed_event', 'on_input_device_removed'},
                id='device-removed',
            ),
        ],
    )
    @pytest.mark.usefixtures('isolated_scene_manager', 'recording_handlers')
    def test_the_invariant_sees_events_with_several_handlers(self, posted, expected_handlers):
        """The invariant's recording is not empty: these events do reach several handlers."""
        calls, _active = _calls_of_one_event(
            posted=posted, event_number=len(posted) - 1, switch_at_call=None
        )

        assert expected_handlers <= {handler_name for _label, handler_name in calls}

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('recording_handlers')
    def test_the_old_sprite_is_told_it_lost_the_focus_by_the_next_event(
        self, isolated_scene_manager
    ):
        """The named exception, exactly: the next motion reaches one handler of the old scene."""
        journal, _first, second = _two_recording_scenes(isolated_scene_manager)
        step(isolated_scene_manager, _event(pygame.MOUSEMOTION))
        journal.start_over(
            leave_at_call=0, leave=lambda: isolated_scene_manager.switch_to_scene(second)
        )
        step(isolated_scene_manager, _event(pygame.KEYUP))
        journal.start_over()

        step(isolated_scene_manager, _event(pygame.MOUSEMOTION))

        of_the_old_scene = [handler for label, handler in journal.calls if label == 'first']
        assert of_the_old_scene == [OLD_SPRITE_LOSES_FOCUS]
        assert ('second', 'on_mouse_motion_event') in journal.calls

    @pytest.mark.draws_frames
    def test_code_after_the_switch_still_sees_the_old_scene(self, isolated_scene_manager):
        """Inside a handler the switch has not happened yet; after the event it has."""
        seen: list[Scene | None] = []

        class SwitchesOnAKey(Scene):
            @override
            def on_key_down_event(self: Self, event: KeyEvent) -> None:
                self.scene_manager.switch_to_scene(target)
                seen.append(self.scene_manager.active_scene)

        game = _start_held_input_game(isolated_scene_manager)
        target = Scene(options=game.options)
        switching = SwitchesOnAKey(options=game.options)
        isolated_scene_manager.switch_to_scene(switching)

        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert seen == [switching]
        assert isolated_scene_manager.active_scene is target

    @pytest.mark.draws_frames
    def test_a_raw_event_scene_also_switches_between_events(self, isolated_scene_manager):
        """A scene with ``process_event`` is active until its event is over, then never again."""
        seen: list[tuple[int, Scene | None]] = []

        class RawEventScene(Scene):
            def process_event(self: Self, event: pygame.event.Event) -> None:
                self.scene_manager.switch_to_scene(target)
                seen.append((event.type, self.scene_manager.active_scene))

        game = _start_held_input_game(isolated_scene_manager)
        target = BuiltInScene(options=game.options)  # It takes the motion: it ignores the mouse
        raw_event_scene = RawEventScene(options=game.options)
        isolated_scene_manager.switch_to_scene(raw_event_scene)

        step(isolated_scene_manager, _space(pygame.KEYDOWN), _left_mouse_button(pygame.MOUSEMOTION))

        assert seen == [(pygame.KEYDOWN, raw_event_scene)]
        assert isolated_scene_manager.active_scene is target

    @pytest.mark.draws_frames
    def test_a_scene_switched_to_in_a_device_handler_learns_of_the_device(
        self, isolated_scene_manager
    ):
        """It is set up after the registry followed the event, so it sees the devices left."""
        devices_at_setup: list[set[int | None]] = []
        told_to_the_old_scene: list[int | None] = []

        class DeviceListingScene(Scene):
            @override
            def setup(self: Self) -> None:
                super().setup()
                devices_at_setup.append({device.instance_id for device in self.input_devices})

        class LeavesWhenAStickGoes(Scene):
            @override
            def on_joy_device_removed_event(self: Self, event: Any) -> None:
                self.scene_manager.switch_to_scene(DeviceListingScene(options=self.options))

            @override
            def on_input_device_removed(self: Self, *, device: InputDevice) -> None:
                told_to_the_old_scene.append(device.instance_id)

        game = _start_held_input_game(isolated_scene_manager)
        if STAND_IN_STICK.instance_id not in game.device_ids:
            pytest.fail('The stand-in stick was never plugged in')
        isolated_scene_manager.switch_to_scene(LeavesWhenAStickGoes(options=game.options))

        step(isolated_scene_manager, _event(pygame.JOYDEVICEREMOVED))

        assert len(devices_at_setup) == 1
        assert STAND_IN_STICK.instance_id not in devices_at_setup[0]
        assert told_to_the_old_scene == [STAND_IN_STICK.instance_id]

    @pytest.mark.draws_frames
    def test_a_takeover_opened_at_once_inside_a_release(self, isolated_scene_manager):
        """The game gets that release once from each handler, not again at the hand-back."""

        class PausesAtOnceOnARelease(HeldInputGame):
            @override
            def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
                super().on_left_mouse_button_up_event(event)
                self.scene_manager.switch_to_scene(PauseScene(options=self.options))

        game = _start_held_input_game(isolated_scene_manager, game_class=PausesAtOnceOnARelease)
        step(isolated_scene_manager, _left_mouse_button(pygame.MOUSEBUTTONDOWN))
        step(isolated_scene_manager, _left_mouse_button(pygame.MOUSEBUTTONUP))
        if not isinstance(isolated_scene_manager.active_scene, PauseScene):
            pytest.fail('The release never paused the game')

        game.unpause()
        step(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is game
        assert game.mouse_releases_by_handler == [('left', 1), ('generic', 1)]
        assert game.mouse_buttons_held == set()


class SetupCountingScene(Scene):
    """A scene to switch to that counts its setups, and can fail in one."""

    def __init__(self: Self, *, options: dict[str, Any], failure: Exception | None = None) -> None:
        """Count from zero; ``failure`` is raised by every setup."""
        super().__init__(options=options)
        self.setup_count = 0
        self.cleanup_count = 0
        self.failure = failure

    @override
    def setup(self: Self) -> None:
        """Count, then fail if asked to."""
        super().setup()
        self.setup_count += 1
        if self.failure is not None:
            raise self.failure

    @override
    def cleanup(self: Self) -> None:
        """Count."""
        super().cleanup()
        self.cleanup_count += 1


class KeyActionScene(Scene):
    """A scene that runs the test's action on each key press, and counts the releases it gets."""

    def __init__(self: Self, *, options: dict[str, Any]) -> None:
        """Do nothing on a key until the test sets ``action``."""
        super().__init__(options=options)
        self.action: Callable[[], None] = lambda: None
        self.released_keys: list[int] = []

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Run the action."""
        self.action()

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Note the key."""
        self.released_keys.append(event.key)


def _key_action_scene(scene_manager: GoldenTraceSceneManager) -> KeyActionScene:
    """Make a KeyActionScene active.

    Returns:
        The scene.

    """
    game = _start_held_input_game(scene_manager)
    scene = KeyActionScene(options=game.options)
    scene_manager.switch_to_scene(scene)
    return scene


class TestAskingForASwitch:
    """What ``switch_to_scene`` does during an event, outside one, and when something fails."""

    @pytest.mark.draws_frames
    def test_outside_an_event_it_switches_at_once(self, isolated_scene_manager):
        """A direct call, and one in ``dt_tick``, are no event: the next line sees the new scene."""
        seen: list[Scene | None] = []

        class SwitchesInItsTick(Scene):
            @override
            def dt_tick(self: Self, dt: float) -> None:
                self.scene_manager.switch_to_scene(target)
                seen.append(self.scene_manager.active_scene)

        game = _start_held_input_game(isolated_scene_manager)
        target = Scene(options=game.options)
        ticking = SwitchesInItsTick(options=game.options)

        isolated_scene_manager.switch_to_scene(ticking)
        assert isolated_scene_manager.active_scene is ticking
        step(isolated_scene_manager)

        assert seen == [target]

    @pytest.mark.draws_frames
    def test_the_last_switch_asked_for_wins(self, isolated_scene_manager, caplog):
        """The earlier target is never set up; a debug record names both."""
        scene = _key_action_scene(isolated_scene_manager)
        earlier = SetupCountingScene(options=scene.options)
        later = SetupCountingScene(options=scene.options)

        def ask_twice() -> None:
            isolated_scene_manager.switch_to_scene(earlier)
            isolated_scene_manager.switch_to_scene(later)

        scene.action = ask_twice
        with caplog.at_level(logging.DEBUG, logger=isolated_scene_manager.log.name):
            step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is later
        assert (earlier.setup_count, later.setup_count) == (0, 1)
        replaced = [
            record
            for record in caplog.records
            if record.levelno == logging.DEBUG and record.args == (later, earlier)
        ]
        assert len(replaced) == 1

    @pytest.mark.draws_frames
    def test_asking_for_the_active_scene_last_stays(self, isolated_scene_manager):
        scene = _key_action_scene(isolated_scene_manager)
        earlier = SetupCountingScene(options=scene.options)

        def ask_then_stay() -> None:
            isolated_scene_manager.switch_to_scene(earlier)
            isolated_scene_manager.switch_to_scene(scene)

        scene.action = ask_then_stay
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is scene
        assert earlier.setup_count == 0

    @pytest.mark.draws_frames
    def test_asking_for_no_scene_waits_for_the_events_end_too(self, isolated_scene_manager):
        """None ends the run; the rest of the event still has its scene."""
        scene = _key_action_scene(isolated_scene_manager)
        seen: list[Scene | None] = []

        def ask_for_none() -> None:
            isolated_scene_manager.switch_to_scene(None)
            seen.append(isolated_scene_manager.active_scene)

        scene.action = ask_for_none
        post_input_event(_space(pygame.KEYDOWN))
        _engine_of(isolated_scene_manager).process_events()

        assert seen == [scene]
        assert isolated_scene_manager.active_scene is None

    @pytest.mark.draws_frames
    def test_the_wrong_type_raises_at_the_call(self, isolated_scene_manager):
        """The error names the handler that asked, not the engine's event loop."""
        scene = _key_action_scene(isolated_scene_manager)
        raised_in_the_handler: list[TypeError] = []
        not_a_scene: Any = object()

        def ask_for_no_scene() -> None:
            with pytest.raises(TypeError) as raised:
                isolated_scene_manager.switch_to_scene(not_a_scene)
            raised_in_the_handler.append(raised.value)

        scene.action = ask_for_no_scene
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert len(raised_in_the_handler) == 1
        assert isolated_scene_manager.active_scene is scene

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('error', [RuntimeError('planted'), KeyboardInterrupt(), SystemExit(3)])
    def test_a_handler_that_raises_after_asking_leaves_nothing_behind(
        self, isolated_scene_manager, error
    ):
        """The error gets out unchanged, no scene is set up, and the next event is ordinary."""
        scene = _key_action_scene(isolated_scene_manager)
        target = SetupCountingScene(options=scene.options)

        def ask_then_raise() -> None:
            isolated_scene_manager.switch_to_scene(target)
            raise error

        scene.action = ask_then_raise
        post_input_event(_space(pygame.KEYDOWN))
        with pytest.raises(type(error)) as raised:
            _engine_of(isolated_scene_manager).process_events()

        assert raised.value is error
        assert isolated_scene_manager.active_scene is scene
        step(isolated_scene_manager, _space(pygame.KEYUP))
        assert scene.released_keys == [pygame.K_SPACE]
        assert isolated_scene_manager.active_scene is scene
        assert target.setup_count == 0
        # No event is being delivered any more: a switch is immediate again
        isolated_scene_manager.switch_to_scene(target)
        assert isolated_scene_manager.active_scene is target

    @pytest.mark.draws_frames
    def test_a_switch_that_fails_is_not_tried_again(self, isolated_scene_manager):
        """The target's setup raises: the error gets out, as from a direct switch, once."""
        scene = _key_action_scene(isolated_scene_manager)
        failure = RuntimeError('the setup failed')
        failing = SetupCountingScene(options=scene.options, failure=failure)
        scene.action = lambda: isolated_scene_manager.switch_to_scene(failing)
        post_input_event(_space(pygame.KEYDOWN))
        with pytest.raises(RuntimeError) as raised:
            _engine_of(isolated_scene_manager).process_events()
        assert raised.value is failure

        step(isolated_scene_manager, _space(pygame.KEYUP))

        assert failing.setup_count == 1
        assert isolated_scene_manager.active_scene is scene
        following = SetupCountingScene(options=scene.options)
        isolated_scene_manager.switch_to_scene(following)
        assert isolated_scene_manager.active_scene is following

    @pytest.mark.draws_frames
    def test_only_the_outermost_event_makes_the_switch(self, isolated_scene_manager):
        """A handler that has the engine process events itself: the outer event keeps its scene."""
        scene = _key_action_scene(isolated_scene_manager)
        target = SetupCountingScene(options=scene.options)
        seen: list[Scene | None] = []

        def process_a_release_inside() -> None:
            scene.action = lambda: isolated_scene_manager.switch_to_scene(target)
            post_input_event(_posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT))
            _engine_of(isolated_scene_manager).process_events()
            seen.append(isolated_scene_manager.active_scene)

        scene.action = process_a_release_inside
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert seen == [scene]
        assert isolated_scene_manager.active_scene is target
        assert target.setup_count == 1


class CleanupCountingGame(HeldInputGame):
    """A held-input game that counts its cleanups, and notes the scene active at each release."""

    def __init__(self: Self, options: dict[str, Any] | None = None) -> None:
        """Count from zero."""
        super().__init__(options=options)
        self.cleanup_count = 0
        self.active_at_releases: list[Scene | None] = []

    @override
    def on_key_up_event(self: Self, event: KeyEvent) -> None:
        """Note the active scene, then take the release."""
        self.active_at_releases.append(self.scene_manager.active_scene)
        super().on_key_up_event(event)

    @override
    def cleanup(self: Self) -> None:
        """Count."""
        super().cleanup()
        self.cleanup_count += 1


class ActingPauseScreen(PauseScene):
    """A game's own pause screen: the test's ``action`` runs on each key press there."""

    def __init__(self: Self, *, options: dict[str, Any]) -> None:
        """Do nothing on a key until the test sets ``action``."""
        super().__init__(options=options)
        self.action: Callable[[], None] = lambda: None

    @override
    def on_key_down_event(self: Self, event: KeyEvent) -> None:
        """Run the action."""
        self.action()


def _walking_game_behind_a_pause_screen(
    scene_manager: GoldenTraceSceneManager,
) -> tuple[CleanupCountingGame, ActingPauseScreen]:
    """Hold RIGHT in the game, open its pause screen, and let RIGHT go there.

    Returns:
        The game, still walking (the release is kept for it), and the active pause screen.

    """
    game = _start_held_input_game(scene_manager, game_class=CleanupCountingGame)
    assert isinstance(game, CleanupCountingGame)
    step(scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT))
    pause_screen = ActingPauseScreen(options=game.options)
    game.next_scene = pause_screen
    step(scene_manager)
    step(scene_manager, _posted_key(event_type=pygame.KEYUP, key=pygame.K_RIGHT))
    if scene_manager.active_scene is not pause_screen or not game.actions.is_held(WALK_ACTION):
        pytest.fail('RIGHT was not let go on the pause screen')
    return game, pause_screen


class TestUnpausingInAnEvent:
    """``unpause()`` in an event handler only asks: the game waits until the event is over."""

    @pytest.mark.draws_frames
    def test_the_game_gets_what_was_kept_once_the_event_is_over(self, isolated_scene_manager):
        """Not while the pause screen's handler still runs; then once, before the switch."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        held_in_the_handler: list[bool] = []

        def resume() -> None:
            game.unpause()
            held_in_the_handler.append(game.actions.is_held(WALK_ACTION))

        pause_screen.action = resume
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert held_in_the_handler == [True]
        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)
        assert game.active_at_releases == [pause_screen]

    @pytest.mark.draws_frames
    def test_outside_an_event_it_resumes_before_it_returns(self, isolated_scene_manager):
        """What was kept is delivered, then the game is active, by the next line."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)

        game.unpause()

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)
        assert game.active_at_releases == [pause_screen]

    @pytest.mark.draws_frames
    def test_a_handler_that_raises_after_unpausing_leaves_the_game_resumable(
        self, isolated_scene_manager
    ):
        """The game still waits: a release after the error is kept, and no key stays down."""
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT))
        pause_screen = ActingPauseScreen(options=game.options)
        game.next_scene = pause_screen
        step(isolated_scene_manager)
        error = RuntimeError('planted')

        def resume_then_raise() -> None:
            game.unpause()
            raise error

        pause_screen.action = resume_then_raise
        post_input_event(_space(pygame.KEYDOWN))
        with pytest.raises(RuntimeError) as raised:
            _engine_of(isolated_scene_manager).process_events()
        assert raised.value is error
        assert isolated_scene_manager.active_scene is pause_screen

        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYUP, key=pygame.K_RIGHT))
        pause_screen.action = game.unpause
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_later_switch_leaves_from_the_resumed_game(self, isolated_scene_manager):
        """Both are made, in order: the game gets what was kept, then is left, cleaned up once."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        dropped = SetupCountingScene(options=game.options)
        target = SetupCountingScene(options=game.options)

        def resume_then_go_elsewhere() -> None:
            game.unpause()
            isolated_scene_manager.switch_to_scene(dropped)
            isolated_scene_manager.switch_to_scene(target)

        pause_screen.action = resume_then_go_elsewhere
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is target
        assert isolated_scene_manager.previous_scene is game
        assert (dropped.setup_count, target.setup_count) == (0, 1)
        assert game.active_at_releases == [pause_screen]
        assert game.cleanup_count == 1

    @pytest.mark.draws_frames
    def test_giving_up_on_the_pause_screen_restarts_the_game(self, isolated_scene_manager, mocker):
        """``unpause()``, then ``game_over()``: SPACE there starts the game again.

        Resuming the game on the way costs nothing: each scene is cleaned up once, nothing is set
        up again, and one frame is drawn, the game-over screen's.
        """
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)

        def give_up() -> None:
            game.unpause()
            game.game_over()

        pause_screen.action = give_up
        game_setup = mocker.spy(game, 'setup')
        pause_screen_cleanup = mocker.spy(pause_screen, 'cleanup')
        game_render = mocker.spy(game, 'render')
        present_frame = mocker.spy(isolated_scene_manager, '_present_frame')
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_g))

        assert isinstance(isolated_scene_manager.active_scene, GameOverScene)
        assert isolated_scene_manager.previous_scene is game
        assert game.active_at_releases == [pause_screen]
        assert (game.cleanup_count, pause_screen_cleanup.call_count) == (1, 1)
        assert (game_setup.call_count, game_render.call_count) == (0, 0)
        assert present_frame.call_count == 1

        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYUP, key=pygame.K_g))
        step(isolated_scene_manager, _space(pygame.KEYDOWN))
        step(isolated_scene_manager, _space(pygame.KEYUP))

        new_game = isolated_scene_manager.active_scene
        assert isinstance(new_game, CleanupCountingGame)
        assert new_game is not game

    @pytest.mark.draws_frames
    def test_an_unpause_after_a_switch_wins(self, isolated_scene_manager):
        """The other scene is never set up, and the game resumes with what was kept."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        target = SetupCountingScene(options=game.options)

        def go_elsewhere_then_resume() -> None:
            isolated_scene_manager.switch_to_scene(target)
            game.unpause()

        pause_screen.action = go_elsewhere_then_resume
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is game
        assert (target.setup_count, game.cleanup_count) == (0, 0)
        assert not game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_a_switch_a_kept_release_asks_for_is_made(self, isolated_scene_manager):
        """The game resumes with what was kept, then the release's switch is made from it.

        Changed from "is not made" when the gap closed (plans/future-work.md, "A scene change
        asked for by a kept release is lost"): the earlier version pinned the bug.
        """
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        target = SetupCountingScene(options=game.options)
        release = game.on_key_up_event

        def release_then_go_elsewhere(event: KeyEvent) -> None:
            release(event)
            isolated_scene_manager.switch_to_scene(target)

        game.on_key_up_event = release_then_go_elsewhere
        pause_screen.action = game.unpause
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is target
        assert isolated_scene_manager.previous_scene is game
        assert not game.actions.is_held(WALK_ACTION)
        assert (target.setup_count, game.cleanup_count) == (1, 1)

    @pytest.mark.draws_frames
    def test_a_kept_release_asking_for_no_scene_ends_the_run(self, isolated_scene_manager):
        """``switch_to_scene(None)`` from a kept release ends the run, as in any handler."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        game.on_key_up_event = lambda event: isolated_scene_manager.switch_to_scene(None)
        pause_screen.action = game.unpause
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.should_run_frames() is False
        isolated_scene_manager.end_frames()
        assert isolated_scene_manager.active_scene is None
        assert game.cleanup_count == 1

    @pytest.mark.draws_frames
    def test_a_kept_release_asks_for_a_switch_outside_an_event(
        self, isolated_scene_manager, mocker
    ):
        """``unpause()`` outside an event: each scene is cleaned up once, none set up twice."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        target = SetupCountingScene(options=game.options)
        game.on_key_up_event = lambda event: isolated_scene_manager.switch_to_scene(target)
        pause_screen_cleanup = mocker.spy(pause_screen, 'cleanup')
        game_setup = mocker.spy(game, 'setup')

        game.unpause()

        assert isolated_scene_manager.active_scene is target
        assert isolated_scene_manager.previous_scene is game
        assert (target.setup_count, game.cleanup_count) == (1, 1)
        assert (pause_screen_cleanup.call_count, game_setup.call_count) == (1, 0)

    @pytest.mark.draws_frames
    def test_a_kept_releases_switch_is_the_later_one(self, isolated_scene_manager):
        """The release is delivered last, so its switch is the later one and wins, as any later.

        The earlier switch's scene is never set up, and the game is cleaned up once.
        """
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        asked_by_the_release = SetupCountingScene(options=game.options)
        asked_on_the_pause_screen = SetupCountingScene(options=game.options)
        game.on_key_up_event = lambda event: isolated_scene_manager.switch_to_scene(
            asked_by_the_release
        )

        def resume_then_go_elsewhere() -> None:
            game.unpause()
            isolated_scene_manager.switch_to_scene(asked_on_the_pause_screen)

        pause_screen.action = resume_then_go_elsewhere
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is asked_by_the_release
        assert asked_on_the_pause_screen.setup_count == 0
        assert (asked_by_the_release.setup_count, game.cleanup_count) == (1, 1)

    @pytest.mark.draws_frames
    def test_a_kept_release_asks_for_a_switch_when_a_fade_hands_the_game_back(
        self, isolated_scene_manager
    ):
        """A fade back to the game: the release's switch is made as the fade ends."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        target = SetupCountingScene(options=game.options)
        game.on_key_up_event = lambda event: isolated_scene_manager.switch_to_scene(target)
        pause_screen.transition_to(game, FadeTransition(duration=0.25))
        step(isolated_scene_manager)
        step_until_transition_ends(isolated_scene_manager)

        step(isolated_scene_manager)

        assert isolated_scene_manager.active_scene is target
        assert (target.setup_count, game.cleanup_count) == (1, 1)


class TestStoppingInAnEvent:
    """``stop()`` in an event handler waits until the event is over.

    Most tests here deliver the events outside a frame, so the run is torn down as the event
    ends. In a real frame the frame is finished first (test_the_rest_of_the_frame_runs_first, and
    tests/engine/test_engine_lifecycle.py from every other place).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('goes_on', [False, True], ids=['stop', 'stop, then a switch'])
    def test_the_rest_of_the_frame_runs_first(self, isolated_scene_manager, mocker, goes_on):
        """The frame's later events arrive, it is drawn, and no scene asked for after undoes it."""
        scene = _key_action_scene(isolated_scene_manager)
        target = SetupCountingScene(options=scene.options)
        cleanup = mocker.spy(scene, 'cleanup')
        present_frame = mocker.spy(isolated_scene_manager, '_present_frame')
        scene.action = isolated_scene_manager.stop
        later_events = [_space(pygame.KEYUP)]
        if goes_on:
            mocker.patch.object(
                scene,
                'on_mouse_button_down_event',
                side_effect=lambda event: isolated_scene_manager.switch_to_scene(target),
            )
            later_events.append(_left_mouse_button(pygame.MOUSEBUTTONDOWN))

        step(isolated_scene_manager, _space(pygame.KEYDOWN), *later_events)

        assert scene.released_keys == [pygame.K_SPACE]
        assert present_frame.call_count == 1
        assert isolated_scene_manager.active_scene is (target if goes_on else scene)
        assert isolated_scene_manager.should_run_frames() is False
        isolated_scene_manager.end_frames()
        assert isolated_scene_manager.active_scene is None
        assert cleanup.call_count == 1

    @pytest.mark.draws_frames
    def test_the_voices_are_released_after_the_scenes_cleanup(self, isolated_scene_manager, mocker):
        """``terminate`` releases the live voices last, also those the cleanup started."""
        order: list[str] = []
        scene = _key_action_scene(isolated_scene_manager)
        mocker.patch.object(scene, 'cleanup', side_effect=lambda: order.append('cleanup'))
        mocker.patch.object(
            isolated_scene_manager,
            'release_live_voices',
            side_effect=lambda: order.append('voices released'),
        )

        def stop() -> None:
            isolated_scene_manager.stop()
            order.append('stop() returned')

        scene.action = stop
        post_input_event(_space(pygame.KEYDOWN))
        _engine_of(isolated_scene_manager).process_events()

        assert order == ['stop() returned', 'cleanup', 'voices released']
        assert isolated_scene_manager.active_scene is None

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('asks_to_stop_first', [True, False])
    def test_a_scene_asked_for_in_the_same_handler_does_not_go_on_instead(
        self, isolated_scene_manager, mocker, asks_to_stop_first
    ):
        """A stop is never replaced: the run ends, and the other scene is never set up."""
        scene = _key_action_scene(isolated_scene_manager)
        target = SetupCountingScene(options=scene.options)
        release_live_voices = mocker.patch.object(isolated_scene_manager, 'release_live_voices')

        def stop_and_switch() -> None:
            if asks_to_stop_first:
                isolated_scene_manager.stop()
            isolated_scene_manager.switch_to_scene(target)
            if not asks_to_stop_first:
                isolated_scene_manager.stop()

        scene.action = stop_and_switch
        post_input_event(_space(pygame.KEYDOWN))
        _engine_of(isolated_scene_manager).process_events()

        assert isolated_scene_manager.active_scene is None
        assert target.setup_count == 0
        release_live_voices.assert_called_once_with()

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('goes_on_by', ['unpause', 'switch'])
    def test_a_later_handler_that_goes_on_does_not_undo_it(
        self, isolated_scene_manager, goes_on_by
    ):
        """A pause screen's Quit button stops; its "click anywhere to go on" hears the click too."""
        game = _start_held_input_game(isolated_scene_manager, game_class=CleanupCountingGame)
        assert isinstance(game, CleanupCountingGame)
        target = SetupCountingScene(options=game.options)

        class QuitButtonPauseScreen(PauseScene):
            @override
            def on_left_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
                self.scene_manager.stop()

            @override
            def on_mouse_button_up_event(self: Self, event: MouseButtonEvent) -> None:
                if goes_on_by == 'unpause':
                    game.unpause()
                else:
                    self.scene_manager.switch_to_scene(target)

        game.next_scene = QuitButtonPauseScreen(options=game.options)
        step(isolated_scene_manager)
        step(isolated_scene_manager, _left_mouse_button(pygame.MOUSEBUTTONDOWN))
        post_input_event(_left_mouse_button(pygame.MOUSEBUTTONUP))
        _engine_of(isolated_scene_manager).process_events()

        assert isolated_scene_manager.active_scene is None
        assert target.setup_count == 0
        assert game.cleanup_count == 1

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('stops_in', ['before', 'after', 'kept release'])
    def test_a_stop_and_an_unpause_in_one_event_stop(self, isolated_scene_manager, stops_in):
        """Asked for before the unpause, after it, or by the release kept for the game."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)

        def stop_and_unpause() -> None:
            if stops_in == 'before':
                isolated_scene_manager.stop()
            game.unpause()
            if stops_in == 'after':
                isolated_scene_manager.stop()

        if stops_in == 'kept release':
            game.on_key_up_event = lambda event: isolated_scene_manager.stop()
        pause_screen.action = stop_and_unpause
        post_input_event(_space(pygame.KEYDOWN))
        _engine_of(isolated_scene_manager).process_events()

        assert isolated_scene_manager.active_scene is None
        assert game.cleanup_count == 1

    @pytest.mark.draws_frames
    def test_a_stop_dropped_by_an_error_is_not_made_by_the_next_event(self, isolated_scene_manager):
        """As with a switch: the error goes on, and nothing is left behind."""
        scene = _key_action_scene(isolated_scene_manager)
        error = RuntimeError('planted')

        def stop_then_raise() -> None:
            isolated_scene_manager.stop()
            raise error

        scene.action = stop_then_raise
        post_input_event(_space(pygame.KEYDOWN))
        with pytest.raises(RuntimeError) as raised:
            _engine_of(isolated_scene_manager).process_events()
        assert raised.value is error

        step(isolated_scene_manager, _space(pygame.KEYUP))

        assert isolated_scene_manager.active_scene is scene


def _engine_of(scene_manager: GoldenTraceSceneManager) -> GameEngine:
    return required(scene_manager.game_engine, what="the scene manager's engine")


def _delete_frame_dialog(game: HeldInputGame) -> Scene:
    return DeleteFrameDialogScene(game, 'walk', 0, lambda: None, options=game.options)


def _delete_animation_dialog(game: HeldInputGame) -> Scene:
    return DeleteAnimationDialogScene(game, 'walk', lambda: None, options=game.options)


def _choice_dialog(game: HeldInputGame) -> Scene:
    return _confirmation_dialog(game, then=lambda: None)


# Every takeover, with each key that dismisses it at once
TAKEOVERS_AND_KEYS = [
    pytest.param(lambda game: PauseScene(options=game.options), pygame.K_SPACE, id='pause-space'),
    # Return in the New, Load and Save dialogs hands the text to a canvas, which no game here has
    *(
        pytest.param(
            lambda game, dialog_class=dialog_class: dialog_class(game, options=game.options),
            pygame.K_ESCAPE,
            id=f'{dialog_class.__name__}-escape',
        )
        for dialog_class in (
            InputConfirmationDialogScene,
            NewCanvasDialogScene,
            LoadDialogScene,
            SaveDialogScene,
        )
    ),
    pytest.param(
        lambda game: InputConfirmationDialogScene(game, options=game.options),
        pygame.K_RETURN,
        id='InputConfirmationDialogScene-return',
    ),
    pytest.param(_delete_frame_dialog, pygame.K_ESCAPE, id='delete-frame-escape'),
    pytest.param(_delete_animation_dialog, pygame.K_ESCAPE, id='delete-animation-escape'),
    *(
        pytest.param(_choice_dialog, key, id=f'confirmation-{pygame.key.name(key)}')
        for key in (pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE)
    ),
]


# Dialogs that close by switching back (a delete dialog) or by next_scene (an input dialog)
DIALOGS_THAT_HAND_BACK = [
    pytest.param(_delete_frame_dialog, id='delete-frame-dialog'),
    pytest.param(
        lambda game: InputConfirmationDialogScene(game, options=game.options),
        id='input-dialog',
    ),
]


class TestASwitchAKeptReleaseAsksForAtADialogsHandBack:
    """A scene change a kept release asks for is made once the dialog has handed the game back."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('dialog_for', DIALOGS_THAT_HAND_BACK)
    def test_it_is_made_and_every_scene_set_up_is_cleaned_up_once(
        self, isolated_scene_manager, mocker, dialog_for
    ):
        """The dialog and the game are cleaned up once each; the scene asked for is set up once."""
        game = _start_held_input_game(isolated_scene_manager, game_class=CleanupCountingGame)
        assert isinstance(game, CleanupCountingGame)
        target = SetupCountingScene(options=game.options)
        game.on_key_up_event = lambda event: isolated_scene_manager.switch_to_scene(target)
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT))
        dialog = dialog_for(game)
        dialog_cleanup = mocker.spy(dialog, 'cleanup')
        game.next_scene = dialog
        step(isolated_scene_manager)
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYUP, key=pygame.K_RIGHT))
        if isolated_scene_manager.active_scene is not dialog or not game.actions.is_held(
            WALK_ACTION
        ):
            pytest.fail('RIGHT was not let go on the dialog')

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_ESCAPE),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_ESCAPE),
        )
        step(isolated_scene_manager, frames=2)

        assert isolated_scene_manager.active_scene is target
        assert (target.setup_count, game.cleanup_count, dialog_cleanup.call_count) == (1, 1, 1)


class TestAMouseReleaseKeptForAPlainSceneIsConsumed:
    """A button let go on a takeover counts as consumed by the plain scene it is handed back to."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('dialog_for', DIALOGS_THAT_HAND_BACK)
    @pytest.mark.parametrize('button', [1, 2, 3, 6])
    def test_it_does_not_raise_under_no_unhandled_events(
        self, isolated_scene_manager, dialog_for, button
    ):
        """Pressed in the game, let go on the dialog, the dialog closed: nothing raises."""
        game = _start_held_input_game(isolated_scene_manager, game_class=AnyButtonClickableGame)
        if game.options.get('no_unhandled_events') is not True:
            pytest.fail('The game runs without --no-unhandled-events: nothing here could raise')
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONDOWN, button=button))
        dialog = dialog_for(game)
        game.next_scene = dialog
        step(isolated_scene_manager)
        step(isolated_scene_manager, _mouse_button(pygame.MOUSEBUTTONUP, button=button))

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_ESCAPE),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_ESCAPE),
        )
        step(isolated_scene_manager, frames=2)

        assert isolated_scene_manager.active_scene is game


class TestAClosingTakeoverHandsBackAsItsEventEnds:
    """Rule 2: the events after the one that closed a takeover reach the scene it hands back to."""

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('takeover', 'key'), TAKEOVERS_AND_KEYS)
    def test_a_key_pressed_and_let_go_in_one_frame_only_closes_it(
        self, isolated_scene_manager, takeover, key
    ):
        """It never quits; a held key let go after it is cleared, and a new press arrives."""
        game = _start_held_input_game(isolated_scene_manager)
        step(isolated_scene_manager, _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT))
        game.next_scene = takeover(game)
        step(isolated_scene_manager)
        opened = isolated_scene_manager.active_scene
        if opened is game or not game.actions.is_held(WALK_ACTION):
            pytest.fail(f'The takeover never came up over a held key: {opened}')
        received_before = len(game.arrivals)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=key),
            _posted_key(event_type=pygame.KEYUP, key=key),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_RIGHT),
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_LEFT),
        )
        active_after_the_frame = isolated_scene_manager.active_scene
        step(isolated_scene_manager, frames=2)

        assert active_after_the_frame is game
        assert isolated_scene_manager.quit_requested is False
        assert isolated_scene_manager.active_scene is game
        assert not game.actions.is_held(WALK_ACTION)
        pressed = pygame.event.event_name(pygame.KEYDOWN)
        assert (pressed, pygame.K_LEFT) in game.arrivals[received_before:]
        assert (pressed, key) not in game.arrivals[received_before:]

    @pytest.mark.draws_frames
    def test_a_press_in_the_resumes_frame_arrives(self, isolated_scene_manager):
        """SPACE let go on the pause screen, then RIGHT pressed, in one batch: the game walks."""
        game = _start_held_input_game(isolated_scene_manager)
        game.pause()
        step(isolated_scene_manager)
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        step(
            isolated_scene_manager,
            _space(pygame.KEYUP),
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT),
        )

        assert isolated_scene_manager.active_scene is game
        assert game.actions.is_held(WALK_ACTION)

    @pytest.mark.draws_frames
    def test_opening_a_takeover_waits_for_the_frames_picture(self, isolated_scene_manager):
        """The pause screen freezes the frame the pause was asked for in, as the game drew it."""

        class MovesOnAKeyThenPauses(HeldInputGame):
            @override
            def on_key_down_event(self: Self, event: KeyEvent) -> None:
                marker.rect.topleft = (100, 100)
                marker.dirty = 1
                self.pause()
                active_after_asking.append(self.scene_manager.active_scene)

        active_after_asking: list[Scene | None] = []
        game = _start_held_input_game(isolated_scene_manager, game_class=MovesOnAKeyThenPauses)
        marker = Sprite(x=0, y=0, width=20, height=20, groups=game.all_sprites)
        marker.image.fill((200, 40, 40))
        step(isolated_scene_manager)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_LEFT),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_LEFT),
        )

        assert active_after_asking == [game]
        assert isinstance(isolated_scene_manager.active_scene, PauseScene)
        # The release after the press that paused was still the game's
        assert game.received[-1] == pygame.KEYUP
        step(isolated_scene_manager)
        display = required(pygame.display.get_surface(), what='the display')
        # The overlay dims the picture: the marker is redder than blue, the background bluer
        red, _green, blue, *_alpha = display.get_at((105, 105))
        assert red > blue
        red, _green, blue, *_alpha = display.get_at((5, 5))
        assert red < blue

    @pytest.mark.draws_frames
    def test_a_nested_event_does_not_hand_back_inside_the_outer_one(self, isolated_scene_manager):
        """A takeover's handler asks to hand back, then has the engine process another event."""
        game = _start_held_input_game(isolated_scene_manager)
        pause_screen = ActingPauseScreen(options=game.options)
        game.next_scene = pause_screen
        step(isolated_scene_manager)
        seen: list[Scene | None] = []

        def ask_then_process_a_release() -> None:
            pause_screen.next_scene = game
            post_input_event(_posted_key(event_type=pygame.KEYUP, key=pygame.K_LEFT))
            _engine_of(isolated_scene_manager).process_events()
            seen.append(isolated_scene_manager.active_scene)

        pause_screen.action = ask_then_process_a_release
        post_input_event(_space(pygame.KEYDOWN))
        _engine_of(isolated_scene_manager).process_events()

        assert seen == [pause_screen]
        assert isolated_scene_manager.active_scene is game

    @pytest.mark.draws_frames
    def test_an_explicit_switch_goes_before_the_hand_back(self, isolated_scene_manager):
        """Both asked for in one event: the game is not resumed on the way to the other scene."""
        game, pause_screen = _walking_game_behind_a_pause_screen(isolated_scene_manager)
        target = SetupCountingScene(options=game.options)

        def ask_for_both() -> None:
            pause_screen.next_scene = game
            isolated_scene_manager.switch_to_scene(target)

        pause_screen.action = ask_for_both
        step(isolated_scene_manager, _space(pygame.KEYDOWN))

        assert isolated_scene_manager.active_scene is target
        assert target.setup_count == 1
        assert game.active_at_releases == []
        assert game.cleanup_count == 1

    @pytest.mark.draws_frames
    def test_a_transition_asked_for_still_goes_first(self, isolated_scene_manager):
        """A takeover that asked for a ride and for the hand-back takes the ride, as before."""
        game = _start_held_input_game(isolated_scene_manager)
        takeover = InputConfirmationDialogScene(game, options=game.options)
        game.next_scene = takeover
        step(isolated_scene_manager)
        takeover.transition_to(game, FadeTransition(duration=0.25))
        takeover.next_scene = game

        post_input_event(_left_mouse_button(pygame.MOUSEMOTION))
        _engine_of(isolated_scene_manager).process_events()
        assert isolated_scene_manager.active_scene is takeover

        step(isolated_scene_manager)
        step_until_transition_ends(isolated_scene_manager)
        assert isolated_scene_manager.active_scene is game

    @pytest.mark.draws_frames
    def test_a_hand_back_asked_for_during_a_ride_waits_for_its_end(self, isolated_scene_manager):
        """The arriving takeover asks to hand back while its ride runs: the ride is not cut off."""
        game = _start_held_input_game(isolated_scene_manager)
        takeover = InputConfirmationDialogScene(game, options=game.options)
        game.transition_to(takeover, FadeTransition(duration=0.25))
        step(isolated_scene_manager)
        if isolated_scene_manager.active_scene is not takeover:
            pytest.fail('The ride to the takeover never started')
        takeover.next_scene = game

        # A release is delivered during a ride; motion and presses are not
        step(isolated_scene_manager, _space(pygame.KEYUP))
        assert isolated_scene_manager.active_scene is takeover

        step_until_transition_ends(isolated_scene_manager)
        step(isolated_scene_manager)
        assert isolated_scene_manager.active_scene is game


class LeavesOnEscapeScene(Scene):
    """A scene that goes to ``destination`` on Escape's press, as a title or menu scene does."""

    def __init__(self: Self, *, options: dict[str, Any], destination: Scene) -> None:
        """Remember where Escape leads."""
        super().__init__(options=options)
        self.destination = destination

    @override
    def _handle_scene_key_events(self: Self, event: KeyEvent) -> None:
        """Ask to leave on Escape (the base scene's key press hook, after it noted the press)."""
        if event.key == pygame.K_ESCAPE:
            self.next_scene = self.destination


class ReleaseCountingTakeover(KeyActionScene):
    """A takeover (a dialog) that runs the test's action on a key press and counts releases."""

    PAUSES_PREVIOUS_SCENE = True


class TestALeavingSceneNeverGetsTheFramesLaterEvents:
    """Rule 3: a press that switches scenes never delivers its same-frame release to the old one.

    bugs/2026-12-29-a-one-frame-escape-quits-after-a-next-scene-switch.md
    """

    @pytest.mark.draws_frames
    def test_escape_pressed_and_let_go_in_one_frame_leaves_without_quitting(
        self, isolated_scene_manager
    ):
        """The scene leaves on the press; the release is the scene it went to's, never quits."""
        game = _start_held_input_game(isolated_scene_manager)
        destination = SetupCountingScene(options=game.options)
        leaving = LeavesOnEscapeScene(options=game.options, destination=destination)
        isolated_scene_manager.switch_to_scene(leaving)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_ESCAPE),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_ESCAPE),
        )
        step(isolated_scene_manager, frames=2)

        assert isolated_scene_manager.active_scene is destination
        assert isolated_scene_manager.quit_requested is False

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_ESCAPE, pygame.K_q])
    def test_a_press_that_switches_never_delivers_its_release_to_the_scene_left(
        self, isolated_scene_manager, key
    ):
        """Invariant: the scene left gets the press and none of the frame's later events."""
        game = _start_held_input_game(isolated_scene_manager)
        destination = SetupCountingScene(options=game.options)
        scene = KeyActionScene(options=game.options)
        isolated_scene_manager.switch_to_scene(scene)
        scene.action = lambda: setattr(scene, 'next_scene', destination)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=key),
            _posted_key(event_type=pygame.KEYUP, key=key),
        )

        assert scene.released_keys == []
        assert isolated_scene_manager.active_scene is destination

    @pytest.mark.draws_frames
    def test_a_switch_asked_for_in_dt_tick_still_waits_for_the_frames_end(
        self, isolated_scene_manager
    ):
        """Only a change an event asked for is made as it ends; dt_tick's keeps its frame."""
        game = _start_held_input_game(isolated_scene_manager)
        destination = SetupCountingScene(options=game.options)
        scene = KeyActionScene(options=game.options)
        isolated_scene_manager.switch_to_scene(scene)
        scene.next_scene = destination
        presses: list[int] = []
        scene.action = lambda: presses.append(1)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_a),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_a),
        )

        assert presses == [1]
        assert scene.released_keys == [pygame.K_a]
        assert isolated_scene_manager.active_scene is destination
        assert destination.setup_count == 1

    @pytest.mark.draws_frames
    def test_a_withheld_release_never_reaches_the_next_scene_as_a_stray(
        self, isolated_scene_manager
    ):
        """The release is dropped for good: not now, and not in a later frame."""
        game = _start_held_input_game(isolated_scene_manager)
        destination = KeyActionScene(options=game.options)
        scene = KeyActionScene(options=game.options)
        isolated_scene_manager.switch_to_scene(scene)
        scene.action = lambda: setattr(scene, 'next_scene', destination)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_a),
            _posted_key(event_type=pygame.KEYUP, key=pygame.K_a),
        )
        step(isolated_scene_manager, frames=3)

        assert isolated_scene_manager.active_scene is destination
        assert destination.released_keys == []

    @pytest.mark.draws_frames
    def test_a_press_after_the_ask_still_arrives(self, isolated_scene_manager):
        """A press after the ask arrives: a pause pressed then is shown first (two-changes rule)."""
        game = _start_held_input_game(isolated_scene_manager)
        destination = SetupCountingScene(options=game.options)
        scene = KeyActionScene(options=game.options)
        isolated_scene_manager.switch_to_scene(scene)
        presses: list[int] = []

        def press_then_ask_to_leave_the_first_time() -> None:
            presses.append(1)
            if len(presses) == 1:
                scene.next_scene = destination

        scene.action = press_then_ask_to_leave_the_first_time

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_a),
            _posted_key(event_type=pygame.KEYDOWN, key=pygame.K_b),
        )

        assert presses == [1, 1]

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_ESCAPE, pygame.K_RETURN])
    def test_a_dialog_leaving_for_another_dialog_withholds_the_release_from_both(
        self, isolated_scene_manager, key
    ):
        """The release is the first dialog's to lose, and never reaches the second as a stray."""
        game = _start_held_input_game(isolated_scene_manager)
        first = ReleaseCountingTakeover(options=game.options)
        second = ReleaseCountingTakeover(options=game.options)
        game.next_scene = first
        step(isolated_scene_manager)
        if isolated_scene_manager.active_scene is not first:
            pytest.fail(f'The first dialog never came up: {isolated_scene_manager.active_scene}')
        first.action = lambda: setattr(first, 'next_scene', second)

        step(
            isolated_scene_manager,
            _posted_key(event_type=pygame.KEYDOWN, key=key),
            _posted_key(event_type=pygame.KEYUP, key=key),
        )
        step(isolated_scene_manager, frames=3)

        assert isolated_scene_manager.active_scene is second
        assert first.released_keys == []
        assert second.released_keys == []
