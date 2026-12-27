"""The running editor's own checks: posted input is delivered, and the frame leaves no watcher.

``RunningEditor.run_frame`` (``RunningGame``'s, tests/running_game_support.py) fails a frame
whose posted input the engine did not deliver, but for the release of a wheel notch the editor
pressed and the discards a caller declares. These tests hold that check to its contract: the
matching of posted events to delivered ones (``undelivered_events``), what it accepts and refuses
on the real editor, and that the watchers it sets on the engine are gone after every frame.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    running_editor_with_devices,
    running_editor_with_posted_input,
)

from glitchygames.input.input_devices import InputMode
from glitchygames.scenes import Scene
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.running_game_support import (
    ExpectedDiscards,
    UndeliveredInputError,
    joystick_button,
    pad_button,
    pad_button_handlers,
    running_game,
    undelivered_events,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# The engine entries run_frame watches for a frame: never left on the engine afterwards
WATCHED_ENGINE_ENTRIES = ('process_events', 'deliver_pygame_event')
# A wheel notch's button (4 is the wheel turned up)
WHEEL_UP_BUTTON = 4


def key_event(event_type: int, key: int) -> pygame.event.Event:
    """Return a key event of the type for the key, with no modifiers.

    Returns:
        pygame.event.Event: The event.

    """
    return pygame.event.Event(event_type, key=key, mod=0, unicode='', scancode=0)


class TestUndeliveredEvents:
    """``undelivered_events`` matches each posted event to a later delivered one, in order."""

    def test_every_event_delivered_in_order_leaves_none(self):
        """Posted A then B, delivered A then B: nothing is undelivered."""
        first = key_event(pygame.KEYDOWN, pygame.K_a)
        second = key_event(pygame.KEYUP, pygame.K_a)

        assert undelivered_events(posted=[first, second], delivered=[first, second]) == []

    def test_a_delivery_matches_only_after_the_last_match(self):
        """Posted A then B, delivered B then A: B matches after A's match, so B is undelivered."""
        first = key_event(pygame.KEYDOWN, pygame.K_a)
        second = key_event(pygame.KEYDOWN, pygame.K_b)

        assert undelivered_events(posted=[first, second], delivered=[second, first]) == [second]

    def test_fields_pygame_adds_on_the_way_still_match(self):
        """A delivered event with every posted field and more (a window id) matches."""
        posted = key_event(pygame.KEYDOWN, pygame.K_a)
        delivered = pygame.event.Event(pygame.KEYDOWN, {**posted.dict, 'window': None})

        assert undelivered_events(posted=[posted], delivered=[delivered]) == []

    def test_a_posted_field_that_differs_does_not_match(self):
        """The same type with a different key is another event."""
        posted = key_event(pygame.KEYDOWN, pygame.K_a)
        delivered = key_event(pygame.KEYDOWN, pygame.K_b)

        assert undelivered_events(posted=[posted], delivered=[delivered]) == [posted]

    def test_each_delivery_matches_one_post(self):
        """Two identical posts and one delivery: the second post is undelivered."""
        press = key_event(pygame.KEYDOWN, pygame.K_a)
        again = key_event(pygame.KEYDOWN, pygame.K_a)

        assert undelivered_events(posted=[press, again], delivered=[press]) == [again]

    def test_two_identical_posts_both_delivered_leave_none(self):
        """Two identical posts and two deliveries match one to one."""
        press = key_event(pygame.KEYDOWN, pygame.K_a)

        assert undelivered_events(posted=[press, press], delivered=[press, press]) == []

    def test_the_engines_own_events_match_nothing(self):
        """Delivered events no one posted (the engine's own) are passed over, not counted."""
        press = key_event(pygame.KEYDOWN, pygame.K_a)
        engine_own = pygame.event.Event(pygame.USEREVENT, goal=True)

        assert undelivered_events(posted=[press], delivered=[engine_own, press, engine_own]) == []
        assert undelivered_events(posted=[], delivered=[engine_own]) == []


def test_a_declared_discard_needs_a_reason():
    """An expected discard with an empty reason is refused."""
    with pytest.raises(ValueError, match='at least 1 character'):
        ExpectedDiscards(events=(), reason='')


@pytest.fixture
def editor() -> Generator[RunningEditor]:
    """The running editor, its snapshots following the posted input, settled.

    Yields:
        RunningEditor: The editor.

    """
    with running_editor_with_posted_input(RunningEditor) as running:
        running.settle()
        yield running


def discarding(
    *, matches: Callable[[pygame.event.Event], bool]
) -> Callable[[pygame.event.Event], bool]:
    """Return a frame discard rule that discards what ``matches`` says (an injected rule).

    Returns:
        The rule, as the scene manager's ``_drops_outside_transition`` answers.

    """
    return matches


@pytest.mark.draws_frames
class TestTheDeliveryCheck:
    """``run_frame`` fails a frame whose posted input was discarded, but for the accepted ones."""

    def test_delivered_input_passes(self, editor):
        """A key pressed and released in one frame is delivered: the frame passes."""
        editor.press_key(pygame.K_a)

    def test_an_undeclared_discard_fails(self, editor, mocker):
        """A press the frame's rules discard, with no declaration, fails the frame."""
        mocker.patch.object(
            editor.manager,
            '_drops_outside_transition',
            side_effect=discarding(matches=lambda event: event.type == pygame.KEYDOWN),
        )

        with pytest.raises(UndeliveredInputError, match='no discard was declared'):
            editor.run_frame(key_event(pygame.KEYDOWN, pygame.K_a))

    def test_a_declared_discard_passes(self, editor, mocker):
        """The same discard, declared with its reason, passes."""
        press = key_event(pygame.KEYDOWN, pygame.K_a)
        mocker.patch.object(
            editor.manager,
            '_drops_outside_transition',
            side_effect=discarding(matches=lambda event: event.type == pygame.KEYDOWN),
        )

        editor.run_frame(
            press,
            expected_discards=ExpectedDiscards(events=(press,), reason='the injected rule'),
        )

    def test_a_declared_discard_that_is_delivered_fails(self, editor):
        """A declaration the frame does not bear out (the press was delivered) fails."""
        press = key_event(pygame.KEYDOWN, pygame.K_a)

        with pytest.raises(UndeliveredInputError, match='declared as discarded, but delivered'):
            editor.run_frame(
                press,
                expected_discards=ExpectedDiscards(events=(press,), reason='a stale declaration'),
            )

    def test_the_release_of_a_wheel_notch_the_editor_pressed_passes(self, editor, mocker):
        """A wheel release the engine's own rule discards, its press posted, is accepted unsaid.

        The editor takes no notch as a click (``WHEEL_NOTCHES_ARE_CLICKS``), so no scene owns the
        press, and the engine drops its release (``HeldPresses``): no rule is patched.
        """
        position = editor.mouse_position
        editor.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=WHEEL_UP_BUTTON)
        )
        frame_rule = mocker.spy(editor.manager, '_drops_outside_transition')

        editor.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=WHEEL_UP_BUTTON)
        )

        # Precondition: the engine's rule did discard the release
        assert [
            (call.args[0].dict.get('button'), answer)
            for call, answer in zip(
                frame_rule.call_args_list, frame_rule.spy_return_list, strict=True
            )
            if call.args[0].type == pygame.MOUSEBUTTONUP
        ] == [(WHEEL_UP_BUTTON, True)]

    def test_a_wheel_release_with_no_press_posted_fails(self, editor, mocker):
        """A discarded wheel release whose press the editor never posted is not accepted."""
        mocker.patch.object(
            editor.manager,
            '_drops_outside_transition',
            side_effect=discarding(matches=lambda event: event.type == pygame.MOUSEBUTTONUP),
        )

        with pytest.raises(UndeliveredInputError, match='no discard was declared'):
            editor.run_frame(
                pygame.event.Event(
                    pygame.MOUSEBUTTONUP, pos=editor.mouse_position, button=WHEEL_UP_BUTTON
                )
            )


@pytest.mark.draws_frames
class TestTheWatchersAreTakenOff:
    """The frame's watchers on the engine are gone after it, so the class's methods are back."""

    def test_none_is_left_after_a_frame(self, editor):
        """After a frame, the engine holds no watcher of its own."""
        engine = editor.manager.game_engine

        editor.press_key(pygame.K_a)

        assert not set(WATCHED_ENGINE_ENTRIES) & set(vars(engine))

    def test_none_is_left_after_a_frame_that_raised(self, editor, mocker):
        """After a frame that raised, the engine holds no watcher of its own."""
        engine = editor.manager.game_engine
        mocker.patch.object(editor.manager, 'run_frame', side_effect=RuntimeError('the frame'))

        with pytest.raises(RuntimeError, match='the frame'):
            editor.run_frame()

        assert not set(WATCHED_ENGINE_ENTRIES) & set(vars(engine))

    def test_a_spy_on_the_class_sees_later_frames(self, editor, mocker):
        """A spy set on the engine's class after a frame sees the next frame's delivery."""
        editor.press_key(pygame.K_a)
        engine = editor.manager.game_engine
        deliveries = mocker.spy(type(engine), 'deliver_pygame_event')

        editor.press_key(pygame.K_a)

        assert deliveries.call_count >= 2


@pytest.mark.draws_frames
class TestEventsTheEngineDrops:
    """A device event the engine drops on its way to the scene is not delivered.

    ``GameEngine.deliver_pygame_event`` takes every event, but the engine's device dispatch
    drops the input events of a layer the device does not dispatch (``InputDevices.dispatches``,
    rules 1 and 2), as handled: such an event never reaches the scene, so ``run_frame`` fails.
    """

    def test_a_mapped_pads_joystick_layer_press_in_auto_fails(self):
        """In auto mode a mapped pad dispatches its controller layer: its joystick press fails."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            editor.settle()

            with pytest.raises(UndeliveredInputError, match='dropped by the device dispatch'):
                editor.run_frame(
                    joystick_button(
                        instance_id=STAND_IN_PAD.instance_id,
                        button=pygame.CONTROLLER_BUTTON_A,
                        pressed=True,
                    )
                )

    def test_a_press_from_a_device_the_game_does_not_see_fails(self):
        """A button press naming no device the game sees fails the frame."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            editor.settle()
            unseen_instance_id = STAND_IN_PAD.instance_id + 1

            with pytest.raises(UndeliveredInputError, match='dropped by the device dispatch'):
                editor.run_frame(
                    joystick_button(
                        instance_id=unseen_instance_id,
                        button=pygame.CONTROLLER_BUTTON_A,
                        pressed=True,
                    )
                )

    def test_a_declared_drop_passes(self):
        """The mapped pad's joystick press, declared with its reason, passes."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            editor.settle()
            press = joystick_button(
                instance_id=STAND_IN_PAD.instance_id,
                button=pygame.CONTROLLER_BUTTON_A,
                pressed=True,
            )

            editor.run_frame(
                press,
                expected_discards=ExpectedDiscards(
                    events=(press,), reason='auto mode dispatches a mapped pad on its controller'
                ),
            )

    def test_the_dispatch_watcher_is_taken_off(self):
        """After a frame with a dropped press, the device list holds no watcher of its own."""
        with running_editor_with_devices(descriptors=[STAND_IN_PAD]) as editor:
            editor.settle()
            devices = editor.manager.game_engine.input_devices

            with pytest.raises(UndeliveredInputError):
                editor.run_frame(
                    joystick_button(
                        instance_id=STAND_IN_PAD.instance_id,
                        button=pygame.CONTROLLER_BUTTON_A,
                        pressed=True,
                    )
                )

            assert 'dispatches' not in vars(devices)


class TestPadButton:
    """``pad_button`` builds the event on the layer the input mode dispatches for the pad."""

    @pytest.mark.parametrize(
        ('input_mode', 'pad', 'expected_type'),
        [
            (InputMode.AUTO, STAND_IN_PAD, pygame.CONTROLLERBUTTONDOWN),
            (InputMode.AUTO, STAND_IN_STICK, pygame.JOYBUTTONDOWN),
            (InputMode.CONTROLLER, STAND_IN_PAD, pygame.CONTROLLERBUTTONDOWN),
            (InputMode.JOYSTICK, STAND_IN_PAD, pygame.JOYBUTTONDOWN),
            (InputMode.JOYSTICK, STAND_IN_STICK, pygame.JOYBUTTONDOWN),
        ],
    )
    def test_the_layer_follows_the_mode_and_the_pad(self, input_mode, pad, expected_type):
        """Auto picks the pad's own layer: the controller layer if mapped, else the joystick."""
        event = pad_button(input_mode=input_mode, pad=pad, button=0, pressed=True)

        assert (event.type, event.instance_id) == (expected_type, pad.instance_id)

    def test_a_pad_the_mode_hides_is_refused(self):
        """Controller mode hides an unmapped device: no layer of it is dispatched."""
        with pytest.raises(ValueError, match='hides Stand-in Flight Stick'):
            pad_button(input_mode=InputMode.CONTROLLER, pad=STAND_IN_STICK, button=0, pressed=True)

    @pytest.mark.draws_frames
    def test_an_auto_mode_press_on_a_mapped_pad_reaches_the_scene(self, mocker):
        """In auto mode a mapped pad's press reaches the scene's controller-button handler."""
        with running_editor_with_devices(
            descriptors=[STAND_IN_PAD], input_mode=InputMode.AUTO
        ) as editor:
            editor.settle()
            handler = mocker.spy(editor.scene, 'on_controller_button_down_event')

            editor.run_frame(
                pad_button(
                    input_mode=InputMode.AUTO,
                    pad=STAND_IN_PAD,
                    button=pygame.CONTROLLER_BUTTON_A,
                    pressed=True,
                )
            )

            assert [call.args[0].instance_id for call in handler.call_args_list] == [
                STAND_IN_PAD.instance_id
            ]


class TestPadButtonHandlers:
    """``pad_button_handlers`` names the handlers for the layer ``pad_button`` posts the pad on."""

    @pytest.mark.parametrize(
        ('input_mode', 'pad', 'expected_handlers'),
        [
            (
                InputMode.AUTO,
                STAND_IN_PAD,
                ('on_controller_button_down_event', 'on_controller_button_up_event'),
            ),
            (
                InputMode.AUTO,
                STAND_IN_STICK,
                ('on_joy_button_down_event', 'on_joy_button_up_event'),
            ),
            (
                InputMode.CONTROLLER,
                STAND_IN_PAD,
                ('on_controller_button_down_event', 'on_controller_button_up_event'),
            ),
            (
                InputMode.JOYSTICK,
                STAND_IN_PAD,
                ('on_joy_button_down_event', 'on_joy_button_up_event'),
            ),
            (
                InputMode.JOYSTICK,
                STAND_IN_STICK,
                ('on_joy_button_down_event', 'on_joy_button_up_event'),
            ),
        ],
    )
    def test_the_handlers_follow_the_layer_pad_button_posts_on(
        self, input_mode, pad, expected_handlers
    ):
        """A press handler and a release handler of the same layer as the posted event."""
        assert pad_button_handlers(input_mode=input_mode, pad=pad) == expected_handlers

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('input_mode', 'pad'),
        [
            (InputMode.AUTO, STAND_IN_PAD),
            (InputMode.AUTO, STAND_IN_STICK),
            (InputMode.CONTROLLER, STAND_IN_PAD),
            (InputMode.JOYSTICK, STAND_IN_PAD),
            (InputMode.JOYSTICK, STAND_IN_STICK),
        ],
    )
    def test_the_engine_calls_the_named_handlers_for_the_event_pad_button_builds(
        self, mocker, input_mode, pad
    ):
        """For every mode and pad, the engine's dispatch calls exactly the handlers named.

        The pad's press and release go in as ``pad_button`` builds them; the scene's four
        button handlers are spied on, so a name that belongs to the other layer fails here
        (a mode that hides the pad is refused by ``pad_button``: see the test above).
        """
        with running_game(scene_class=Scene, input_mode=input_mode, stand_in_devices=(pad,)) as (
            game,
            scene,
        ):
            named = pad_button_handlers(input_mode=input_mode, pad=pad)
            every_handler = (
                'on_controller_button_down_event',
                'on_controller_button_up_event',
                'on_joy_button_down_event',
                'on_joy_button_up_event',
            )
            spies = {name: mocker.spy(scene, name) for name in every_handler}

            for is_pressed in (True, False):
                game.run_frame(
                    pad_button(input_mode=input_mode, pad=pad, button=0, pressed=is_pressed)
                )

            assert {name: spy.call_count for name, spy in spies.items()} == {
                name: int(name in named) for name in every_handler
            }

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'input_mode',
        [
            InputMode.CONTROLLER,
            pytest.param(
                InputMode.JOYSTICK,
                # Bitmappy drives only mapped controllers, and says so of a pad in joystick mode
                marks=pytest.mark.expected_log(
                    'WARNING',
                    'game.tools.multi_controller_manager',
                    'has no game-controller mapping',
                ),
            ),
        ],
    )
    def test_the_named_handlers_get_the_pads_press_and_release(self, mocker, input_mode):
        """On a running editor, the named press and release handlers each get the pad's one."""
        with running_editor_with_devices(
            descriptors=[STAND_IN_PAD], input_mode=input_mode
        ) as editor:
            editor.settle()
            press_handler, release_handler = pad_button_handlers(input_mode=input_mode)
            pressed = mocker.spy(editor.scene, press_handler)
            released = mocker.spy(editor.scene, release_handler)

            editor.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_A, pressed=True)
            )
            assert (pressed.call_count, released.call_count) == (1, 0)
            editor.run_frame(
                pad_button(input_mode=input_mode, button=pygame.CONTROLLER_BUTTON_A, pressed=False)
            )

            assert (pressed.call_count, released.call_count) == (1, 1)
