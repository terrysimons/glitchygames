"""Test scene event handling functionality.

This module tests scene event handling including:
- Event processing and handling
- Event delegation to scenes
- Event filtering and routing
- Scene-specific event handling
- Event manager integration

Real scenes and the real SceneManager handle real events; QUIT posts go to pygame's real
event queue and are read back from it.
"""

from typing import TYPE_CHECKING

import pygame
import pytest

from glitchygames import events
from glitchygames.events.base import FPSEVENT, GAMEEVENT
from glitchygames.input.input_devices import InputMode
from glitchygames.replay.tools.golden_traces import (
    GoldenTraceEngine,
    GoldenTraceSceneManager,
    command_line,
)
from glitchygames.scenes import Scene, SceneManager
from tests.input.stand_in_devices import STAND_IN_PAD, STAND_IN_STICK
from tests.ui.running_widgets_support import WidgetStage, held_buttons, running_widgets

if TYPE_CHECKING:
    from pytest_mock import MockType


class RecordingScene(Scene):
    """A real scene that records the FPS events its handler receives, in order."""

    def __init__(self):
        """Start with no events handled."""
        super().__init__()
        self.handled_events: list[tuple[str, events.HashableEvent]] = []

    def on_fps_event(self, event):
        """Record the FPS event, then let the base scene store its FPS."""
        self.handled_events.append(('fps', event))
        super().on_fps_event(event)


def _take_quit_events() -> list[pygame.event.Event]:
    """Remove and return the QUIT events waiting in pygame's real event queue.

    Returns:
        list[pygame.event.Event]: The QUIT events.

    """
    return pygame.event.get(eventtype=pygame.QUIT)


class TestSceneEvents:
    """Test scene event handling functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()
        self.scene_manager = SceneManager()
        _take_quit_events()

    def teardown_method(self):
        """Clean up test fixtures."""
        # Reset singleton state for clean test
        SceneManager._reset()
        _take_quit_events()

    def test_scene_event_handling(self):
        """A scene stores the FPS an FPS event carries."""
        scene = Scene()

        scene.on_fps_event(events.FpsEvent(FPSEVENT, fps=59.5))

        assert scene.fps == pytest.approx(59.5)

    def test_scene_event_handling_with_manager(self):
        """The manager forwards FPS events to the active scene, which stores the FPS."""
        manager = self.scene_manager
        scene = RecordingScene()
        manager.switch_to_scene(scene)
        assert manager.active_scene == scene
        fps_event = events.FpsEvent(FPSEVENT, fps=30.0)

        manager.on_fps_event(fps_event)

        assert scene.handled_events == [('fps', fps_event)]
        assert scene.fps == pytest.approx(30.0)

    def test_scene_event_handling_with_manager_integration(self):
        """A QUIT event sets the manager's quit_requested; the scene's handler only logs it."""
        manager = self.scene_manager
        scene1 = RecordingScene()
        scene2 = RecordingScene()
        manager.switch_to_scene(scene1)
        manager.switch_to_scene(scene2)
        assert manager.active_scene == scene2
        assert manager.quit_requested is False

        manager.on_quit_event(events.HashableEvent(pygame.QUIT))

        assert manager.quit_requested is True

    @pytest.mark.expected_log(
        'ERROR', 'game.scenes', "Unregistered Event: GameEvent({'type': 32867, 'subtype': 12345})"
    )
    def test_scene_event_handling_with_exceptions(self, caplog):
        """A game event of an unregistered subtype is logged as an error, not raised.

        On the real harness engine, running a plain scene that registered no game events.
        """
        manager = GoldenTraceSceneManager.install()
        try:
            with command_line(['--windowed', '--resolution', '64x48', '--log-level', 'warning']):
                engine = GoldenTraceEngine(game=Scene)
            engine.install_game(scene_class=Scene)
            assert 12345 not in engine.registered_events

            with caplog.at_level('ERROR'):
                manager.on_game_event(events.GameEvent(GAMEEVENT, subtype=12345))
        finally:
            GoldenTraceSceneManager.uninstall()

        assert 'Unregistered Event' in caplog.text

    def test_scene_event_handling_with_manager_exceptions(self):
        """The manager refuses attributes other than on_*_event handlers."""
        manager = self.scene_manager
        scene = Scene()
        manager.switch_to_scene(scene)
        assert manager.active_scene == scene

        with pytest.raises(AttributeError, match='no attribute'):
            _ = manager.not_an_event_handler


class WheelTakingStage(WidgetStage):
    """The widget stage with its own on_mouse_wheel_event, noting each turn it is handed."""

    def setup(self) -> None:
        """Start with no turn noted."""
        super().setup()
        self.custom_events_handled: list[events.HashableEvent] = []

    def on_mouse_wheel_event(self, event):
        """Note the turn."""
        self.custom_events_handled.append(event)


@pytest.mark.draws_frames
class TestSceneEventsOnARunningGame:
    """The scene manager hands a running game's input to its active scene, and to no other.

    Each event is posted to the running stage and delivered by the engine's own frame
    (tests/ui/running_widgets_support.py), as a player's is.
    """

    def test_scene_event_processing(self):
        """Q down then up, routed by the manager, quits: QUIT reaches the real queue."""
        with running_widgets() as stage:
            _take_quit_events()

            stage.key_down(pygame.K_q)
            assert _take_quit_events() == []  # the quit waits for the release

            stage.key_up(pygame.K_q)

            assert len(_take_quit_events()) == 1

    def test_scene_event_routing(self, mocker):
        """The manager routes events it does not handle itself to the active scene."""
        with running_widgets() as stage:
            motion_handler = mocker.spy(stage.scene, 'on_mouse_motion_event')

            stage.run_frame(
                pygame.event.Event(pygame.MOUSEMOTION, pos=(10, 20), rel=(1, 2), buttons=(0, 0, 0))
            )

            assert [(event.pos, event.rel) for event in _handed(motion_handler)] == [
                ((10, 20), (1, 2))
            ]

    def test_scene_event_handling_multiple_scenes(self, mocker):
        """Only the active scene receives events: the scene the game left, still known, hears none.

        The manager keeps the scene it switched away from (``previous_scene``); a key goes to the
        active scene alone.
        """
        with running_widgets() as stage:
            idle_scene = stage.scene
            active_scene = WidgetStage()
            stage.manager.switch_to_scene(active_scene)
            stage.run_frame()
            assert stage.manager.previous_scene is idle_scene
            idle_keys = mocker.spy(idle_scene, 'on_key_down_event')
            active_keys = mocker.spy(active_scene, 'on_key_down_event')

            stage.key_down(pygame.K_a)

            assert [event.key for event in _handed(active_keys)] == [pygame.K_a]
            assert idle_keys.call_count == 0

    def test_scene_event_handling_scene_transition(self, mocker):
        """After a switch, events go to the new scene and no longer to the old one."""
        with running_widgets() as stage:
            scene1 = stage.scene
            scene2 = WidgetStage()
            scene1_keys = mocker.spy(scene1, 'on_key_down_event')
            scene2_keys = mocker.spy(scene2, 'on_key_down_event')
            stage.key_down(pygame.K_a)
            assert stage.manager.active_scene is scene1

            stage.manager.switch_to_scene(scene2)
            stage.run_frame()
            stage.key_down(pygame.K_b)

            assert stage.manager.active_scene is scene2
            assert [event.key for event in _handed(scene1_keys)] == [pygame.K_a]
            assert [event.key for event in _handed(scene2_keys)] == [pygame.K_b]

    def test_scene_event_handling_with_custom_handlers(self):
        """A scene's own on_*_event override receives the events the manager routes."""
        with running_widgets(scene_class=WheelTakingStage) as stage:
            scene = stage.scene
            assert isinstance(scene, WheelTakingStage)

            # Where the pointer already is: a turn of the wheel carries no position
            stage.turn_wheel(notches=1, at=stage.mouse_position)

            assert [(event.x, event.y, event.flipped) for event in scene.custom_events_handled] == [
                (0, 1, False)
            ]

    def test_scene_event_handling_edge_cases(self, mocker):
        """A key release whose press the scene never saw does not quit, even for Q.

        A lone release, posted with no press, as the old test handed it.
        """
        with running_widgets() as stage:
            _take_quit_events()
            release = mocker.spy(stage.scene, 'on_key_up_event')

            stage.key_up(pygame.K_q)

            assert release.call_count == 1
            assert _take_quit_events() == []


# Where the plain sprites lie, and a point over them
PLAIN_SPRITE_RECT = (80, 80, 40, 40)
OVER_THE_PLAIN_SPRITES = (100, 100)
# The plain sprites' color: neither the backdrop's nor black
PLAIN_SPRITE_COLOR = (200, 120, 40)


class PlainSpriteStage(WidgetStage):
    """The widget stage, ignoring the input it is handed that a plain scene leaves unhandled.

    Each is the scene's, not a sprite's: what this stage is for is the sprites beside it.
    """

    def on_mouse_button_up_event(self, event):
        """Ignore the generic release: a release over the backdrop alone ends here."""

    def on_mouse_scroll_up_event(self, event):
        """Ignore the wheel's button 4."""

    def on_mouse_scroll_down_event(self, event):
        """Ignore the wheel's button 5."""

    def on_mouse_wheel_event(self, event):
        """Ignore the wheel."""

    def on_joy_axis_motion_event(self, event):
        """Ignore a stick's axis."""

    def on_joy_hat_motion_event(self, event):
        """Ignore a stick's hat."""

    def on_drop_file_event(self, event):
        """Ignore a dropped file."""


def _plain_sprite_image() -> pygame.Surface:
    """Return a plain sprite's image: its size, in its color.

    Returns:
        The image.

    """
    image = pygame.Surface(PLAIN_SPRITE_RECT[2:])
    image.fill(PLAIN_SPRITE_COLOR)
    return image


class KeyPressOnlySprite(pygame.sprite.DirtySprite):
    """pygame's own sprite holding the keyboard focus, with a key press handler and no release."""

    def __init__(self) -> None:
        """Make it focused, beside the other plain sprite, with no press taken."""
        super().__init__()
        self.image = _plain_sprite_image()
        self.rect = pygame.Rect(PLAIN_SPRITE_RECT).move(200, 0)
        self.is_active = True
        self.keys_pressed: list[int] = []

    def on_key_down_event(self, event: events.KeyEvent) -> None:
        """Note the key: the press is captured, so its release comes back to this sprite."""
        self.keys_pressed.append(event.key)


def _plain_pygame_sprite() -> pygame.sprite.DirtySprite:
    """Return pygame's own sprite with an image and a place, and none of the engine's methods.

    Returns:
        The sprite.

    """
    sprite = pygame.sprite.DirtySprite()
    sprite.image = _plain_sprite_image()
    sprite.rect = pygame.Rect(PLAIN_SPRITE_RECT)
    return sprite


@pytest.mark.draws_frames
def test_plain_pygame_sprites_in_a_running_scene_survive_every_kind_of_input():
    """A scene's group may hold pygame's own sprites: no frame and no input raises for them.

    Every engine path asks a sprite for a method before calling it (the owner, 2026-12-19:
    bugs/2026-12-18-a-plain-pygame-sprite-in-a-running-scene-crashes-the-frame). One plain sprite
    has nothing of the engine's; the other holds the keyboard focus and takes key presses, but
    has no release handler, so the key capture that hands it the release must ask first.
    """
    with running_widgets(
        scene_class=PlainSpriteStage,
        input_mode=InputMode.AUTO,
        stand_in_devices=(STAND_IN_STICK, STAND_IN_PAD),
    ) as stage:
        plain_sprite = _plain_pygame_sprite()
        focused_sprite = KeyPressOnlySprite()
        stage.scene.all_sprites.add(plain_sprite, focused_sprite)
        stage.run_frame()

        # Keys first, while the focused sprite has the focus: a press elsewhere takes it away
        stage.type_key(pygame.K_a, unicode='a')
        stage.run_frame(
            pygame.event.Event(pygame.TEXTINPUT, text='a', window=None),
            pygame.event.Event(pygame.TEXTEDITING, text='a', start=0, length=1, window=None),
        )
        for button in range(1, 9):
            stage.move_mouse(OVER_THE_PLAIN_SPRITES)
            stage.mouse_down(OVER_THE_PLAIN_SPRITES, button=button)
            stage.move_mouse((105, 105), buttons=held_buttons(button))
            stage.mouse_up((105, 105), button=button)
        stage.turn_wheel(notches=1, at=OVER_THE_PLAIN_SPRITES)
        stage.run_frame(pygame.event.Event(pygame.DROPFILE, file='plain.toml', window=None))
        stage.run_frame(
            pygame.event.Event(
                pygame.JOYBUTTONDOWN, instance_id=STAND_IN_STICK.instance_id, button=0
            ),
            pygame.event.Event(
                pygame.JOYBUTTONUP, instance_id=STAND_IN_STICK.instance_id, button=0
            ),
            pygame.event.Event(
                pygame.JOYAXISMOTION, instance_id=STAND_IN_STICK.instance_id, axis=0, value=0.5
            ),
            pygame.event.Event(
                pygame.JOYHATMOTION, instance_id=STAND_IN_STICK.instance_id, hat=0, value=(1, 0)
            ),
        )
        stage.controller_press(
            instance_id=STAND_IN_PAD.instance_id, button=pygame.CONTROLLER_BUTTON_A
        )
        touch = {'touch_id': 1, 'finger_id': 0, 'pressure': 1.0, 'window': None}
        stage.run_frame(
            pygame.event.Event(pygame.FINGERDOWN, x=0.125, y=0.125, dx=0.0, dy=0.0, **touch),
            pygame.event.Event(pygame.FINGERMOTION, x=0.13, y=0.13, dx=0.005, dy=0.005, **touch),
            pygame.event.Event(pygame.FINGERUP, x=0.13, y=0.13, dx=0.0, dy=0.0, **touch),
        )
        stage.settle()

        assert focused_sprite.keys_pressed == [pygame.K_a]
        assert plain_sprite in stage.scene.all_sprites
        assert stage.screen_rgb(OVER_THE_PLAIN_SPRITES) == PLAIN_SPRITE_COLOR


def _handed(spy: MockType) -> list[events.HashableEvent]:
    """Return the event a spied handler was handed at each call, in order.

    Returns:
        The events.

    """
    return [call.args[0] for call in spy.call_args_list]
