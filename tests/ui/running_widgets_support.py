"""Widgets on a running plain scene, driven by posted input the engine must deliver.

The UI tests' one way to press, click, move over, scroll and type into a widget: the test makes
its widgets, places them on the stage (a plain ``Scene`` running in the engine's frame harness)
and posts the input. Each event goes through ``recording.post_input_event`` and reaches the
widget through the engine's own frame and the scene's own dispatch (``process_events``, through
``HeldPresses``, then ``Scene``'s mouse and focus handling), as a player's does; a frame whose
posted input the engine did not deliver fails (``RunningGame.run_frame``,
tests/running_game_support.py)::

    with running_widgets() as stage:
        button = stage.place(
            ButtonSprite(x=10, y=20, width=100, height=40, name='Go', groups=stage.groups)
        )
        stage.click(button.rect.center)

The stage's snapshots follow the posted input (``polled_input_follows``), so the frame's mouse
position is where the last posted motion put it, and a key posted down is held.

A scene shown over the stage (a dialog: ``RunningWidgets.open_scene``) is the active scene, so
the input posted after it goes to that scene. Stand-in pads (``running_widgets``'
``stand_in_devices``) take ``controller_press``.
"""

from __future__ import annotations

import contextlib
import math
from typing import TYPE_CHECKING, Final

import pygame

from glitchygames.checks import required
from glitchygames.input.input_devices import InputMode
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.replay.tools.scripted_sessions import PostedPolledInput, polled_input_follows
from glitchygames.scenes import Scene
from glitchygames.sprites import Sprite
from glitchygames.ui.inputs import InputBox
from tests.running_game_support import RunningGame, key_event

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

    from pytest_mock import MockType

    from glitchygames.events import HashableEvent, KeyEvent, MouseMotionEvent
    from glitchygames.input.devices import DeviceDescriptor
    from glitchygames.sprites.root_sprite import RootSprite

# A position on the screen: a widget's rect may be a pygame.FRect, so its points may be floats
type ScreenPoint = tuple[float, float]
# The backdrop's color: no widget's, and not black
BACKDROP_COLOR: Final = (40, 44, 64)


class WidgetStage(Scene):
    """A plain Scene with nothing of its own: the test places the widgets.

    It ignores a motion itself, as a plain game does: the mouse manager hands the motion to the
    widget under the pointer. It notes each menu choice (``menu_choices``). A backdrop under
    every widget takes each press over no widget: a release over nothing would reach the scene's
    own stub, which reports it under ``--no-unhandled-events``. The pointer-capture games
    (tests/ui/mouse_capture_support.py) are stages with widgets of their own.
    """

    NAME = 'Widget stage'

    def setup(self) -> None:
        """Lay the backdrop; start with no menu choice noted."""
        super().setup()
        self.menu_choices: list[HashableEvent] = []
        self.backdrop = Sprite(
            0, 0, self.screen_width, self.screen_height, name='Backdrop', groups=self.all_sprites
        )
        # Not black: a stage whose widgets are all gone still draws a frame (tests/display_canvas.py
        # fails a last frame that is entirely black)
        self.backdrop.image.fill(BACKDROP_COLOR)

    def widgets(self) -> list[object]:
        """Return the sprites on the stage but its backdrop, in their group's order.

        Returns:
            The sprites.
        """
        return [sprite for sprite in self.all_sprites if sprite is not self.backdrop]

    def on_menu_item_event(self, event: HashableEvent) -> None:
        """Note the menu choice a menu posted (its ``MENUEVENT``), as a game takes it."""
        self.menu_choices.append(event)

    def on_mouse_motion_event(self, event: MouseMotionEvent) -> None:
        """Ignore it: the widget under the pointer gets it from the mouse manager."""

    def let_go_of_the_focus(self) -> None:
        """Take the focus from every widget holding it, as a scene with a text box does."""
        self._unfocus_sprites(self._get_focused_sprites())

    def cleanup(self) -> None:
        """Let go of the focus."""
        self.let_go_of_the_focus()
        super().cleanup()


class RunningWidgets(RunningGame):
    """The running stage: place widgets on it, then press, move, scroll and type at them."""

    @property
    def groups(self) -> pygame.sprite.LayeredDirty:
        """The stage's sprite group: make each widget with ``groups=stage.groups``.

        A widget made in the group puts the sprites it is built of (a button's label, a slider's
        knob and text box) there too, as a game's widgets are; one added afterwards would leave
        them out.
        """
        return self.scene.all_sprites

    def place[SpriteT: RootSprite](self, widget: SpriteT) -> SpriteT:
        """Draw a frame with a widget made on the stage (``groups=stage.groups``).

        Returns:
            The widget.

        Raises:
            ValueError: The widget was not made in the stage's group.
        """
        if widget not in self.scene.all_sprites:
            message = f'{widget!r} was not made on the stage: make it with groups=stage.groups'
            raise ValueError(message)
        self.run_frame()
        return widget

    def open_scene(self, scene: Scene) -> None:
        """Show a scene over the stage (a dialog), as a game opens one, in a frame.

        The stage asks for it through its ``next_scene``, and the scene manager switches to it
        at the frame's end; the input posted after that goes to it, as the active scene.

        Raises:
            AssertionError: The scene is not the active one after the frame.
        """
        self.scene.next_scene = scene
        self.run_frame()
        if self.manager.active_scene is not scene:
            message = f'{scene!r} was asked for, but {self.manager.active_scene!r} is active'
            raise AssertionError(message)

    def mouse_down(self, position: ScreenPoint, *, button: int = 1) -> None:
        """Press a mouse button at a screen position (held until ``mouse_up``), in one frame."""
        self.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=screen_pixel(position), button=button)
        )

    def mouse_up(self, position: ScreenPoint, *, button: int = 1) -> None:
        """Let go of a mouse button at a screen position, in one frame."""
        self.run_frame(
            pygame.event.Event(pygame.MOUSEBUTTONUP, pos=screen_pixel(position), button=button)
        )

    def click(self, position: ScreenPoint, *, button: int = 1) -> None:
        """Press and let go of a mouse button at a screen position, each in its own frame."""
        self.mouse_down(position, button=button)
        self.mouse_up(position, button=button)

    def move_mouse(
        self, position: ScreenPoint, *, buttons: tuple[int, int, int] = (0, 0, 0)
    ) -> None:
        """Move the mouse to a screen position (buttons held as ``buttons`` says), in one frame."""
        self.run_frame(self.motion_to(screen_pixel(position), buttons=buttons))

    def drag(self, start: ScreenPoint, end: ScreenPoint, *, button: int = 1) -> None:
        """Press at ``start``, move to ``end`` with the button held, let go there; a frame each."""
        self.move_mouse(start)
        self.mouse_down(start, button=button)
        self.move_mouse(end, buttons=held_buttons(button))
        self.mouse_up(end, button=button)

    def turn_wheel(self, *, notches: int, at: ScreenPoint) -> None:
        """Turn the mouse wheel over a screen position (up for positive notches), in one frame.

        The pointer moves there first, in its own frame: a wheel turn carries no position.
        """
        if self.mouse_position != screen_pixel(at):
            self.move_mouse(at)
        self.run_frame(
            pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=notches, flipped=False, which=0)
        )

    def type_key(self, key: int, *, unicode: str = '', modifiers: int = 0) -> None:
        """Press and let go of a key (typing ``unicode``), each in its own frame."""
        self.run_frame(
            key_event(event_type=pygame.KEYDOWN, key=key, modifiers=modifiers, unicode=unicode)
        )
        self.run_frame(
            key_event(event_type=pygame.KEYUP, key=key, modifiers=modifiers, unicode=unicode)
        )

    def type_text(self, text: str) -> None:
        """Type each character of a text, a key press and release each."""
        for character in text:
            self.type_key(ord(character.lower()), unicode=character)

    def screen_rgb(self, position: ScreenPoint) -> tuple[int, int, int]:
        """Return the color on the screen at a position: what the player sees there.

        Returns:
            The (red, green, blue) color.
        """
        screen = required(pygame.display.get_surface(), what='the display surface')
        red, green, blue, *_ = screen.get_at(screen_pixel(position))
        return (red, green, blue)


def held_buttons(button: int) -> tuple[int, int, int]:
    """Return a motion's ``buttons`` with one mouse button held (1 left, 2 middle, 3 right).

    Returns:
        The (left, middle, right) states.
    """
    left, middle, right = (int(number == button) for number in (1, 2, 3))
    return (left, middle, right)


def screen_pixel(position: ScreenPoint) -> tuple[int, int]:
    """Return the screen pixel a position falls in.

    A widget's ``rect`` may be a ``pygame.FRect``, whose points are floats; a player's pointer is
    always on a whole pixel.

    Returns:
        The pixel's (x, y).
    """
    x, y = position
    return (math.floor(x), math.floor(y))


@contextlib.contextmanager
def running_widgets(
    *,
    scene_class: type[WidgetStage] = WidgetStage,
    input_mode: InputMode = InputMode.JOYSTICK,
    stand_in_devices: Sequence[DeviceDescriptor] = (),
) -> Generator[RunningWidgets]:
    """Run the stage (or a stage subclass), its snapshots following the posted input.

    Args:
        scene_class: The stage to run (a ``WidgetStage``, or one with handlers of its own).
        input_mode: The run's ``--input-mode`` (the golden harness's default, joystick; auto
            dispatches a mapped pad on its controller layer).
        stand_in_devices: Devices plugged in from the run's start (tests/input/
            stand_in_devices.py names the usual ones), whose input the stage may post.

    Yields:
        The running stage.
    """
    posted_input = PostedPolledInput(descriptors=stand_in_devices)
    with (
        golden_game(
            scene_class=scene_class,
            random_seed=1,
            input_mode=input_mode,
            stand_in_devices=stand_in_devices or None,
        ) as manager,
        polled_input_follows(posted_input),
    ):
        stage = RunningWidgets(manager, posted_input=posted_input)
        try:
            yield stage
        finally:
            # The harness ends the run without the scene's cleanup: a widget left holding the
            # focus (and the key repeat it set) lets go of it here
            stage.scene.let_go_of_the_focus()


@contextlib.contextmanager
def focused_input_box(
    *,
    text: str = '',
    name: str | None = None,
    on_submit: Callable[[InputBox], None] | None = None,
    on_confirm: Callable[[KeyEvent, InputBox], None] | None = None,
    on_cancel: Callable[[KeyEvent, InputBox], None] | None = None,
) -> Generator[tuple[RunningWidgets, InputBox]]:
    """Run an InputBox at (10, 20), 200 by 30, on the stage, with the focus.

    The box is given the focus by its owner's call (``activate``), as its owners do. A click on
    a bare box also gives it the focus (tests/ui/test_ui_input.py,
    ``TestABareInputBoxOnAPlainScene``); these tests start from a box that already has it.

    Args:
        text: The box's text.
        name: The box's name.
        on_submit: Called when its owner submits the box.
        on_confirm: Called on Return while the box has the focus.
        on_cancel: Called on Escape while the box has the focus.

    Yields:
        The running stage and the box.
    """
    with running_widgets() as stage:
        input_box = stage.place(
            InputBox(
                x=10,
                y=20,
                width=200,
                height=30,
                text=text,
                name=name,
                groups=stage.groups,
                on_submit=on_submit,
                on_confirm=on_confirm,
                on_cancel=on_cancel,
            )
        )
        input_box.activate()
        yield stage, input_box


def hold_modifiers(mocker, *, modifiers: int) -> MockType:
    """Hold modifier keys (``KMOD_*``) in every later frame's polled input.

    The posted input the stage's snapshots follow keeps held keys and the mouse, not the
    modifier state, which the live doors read from the keyboard (``pygame.key.get_mods``). So
    the keyboard's read is patched, as any hardware read in a test is: the frame's snapshot
    (``current_input().modifiers``) then shows the modifiers, as a held Control or Shift does.

    Args:
        mocker: The test's mocker (the patch ends with the test).
        modifiers: The modifiers held.

    Returns:
        The patched read: set its ``return_value`` to hold other modifiers in later frames.
    """
    return mocker.patch('pygame.key.get_mods', return_value=modifiers)
