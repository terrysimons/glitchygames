"""A plain game with one of every pressable widget, and real mouse input for it, frame by frame.

For the pointer-capture tests: a widget that got a press gets its release wherever the pointer
is then, once, and a widget under the release that did not get the press gets none
(bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md).

Every event is posted to pygame's queue and taken by the engine in a frame of its own
(``SceneManager.run_frame``), as a player's is.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

import pygame

from glitchygames.scenes import Scene
from glitchygames.sprites import Sprite
from glitchygames.ui import (
    ButtonSprite,
    CheckboxSprite,
    MultiLineTextBox,
    SliderSprite,
    TextBoxSprite,
)

if TYPE_CHECKING:
    from glitchygames.events import MouseMotionEvent
    from glitchygames.replay.tools.golden_traces import GoldenTraceSceneManager

# A place over no widget
EMPTY_PLACE: Final = (600, 400)
# Enough lines that the notes box scrolls, so it shows its scrollbar
NOTES_TEXT: Final = '\n'.join(f'line {number}' for number in range(40))
# Buttons 1 to 3: left, middle, right
MOUSE_BUTTONS: Final = (1, 2, 3)


class WidgetsGame(Scene):
    """A game outside Bitmappy: a plain Scene with a slider, a button, a checkbox and text boxes.

    Every click the button reports is noted in ``clicks``. A backdrop under them all takes every
    press over no widget, so no release is ever over nothing (the scene's stub would report it).
    """

    NAME = 'Widgets'

    def setup(self) -> None:
        """Make the widgets."""
        super().setup()
        self.clicks: list[str] = []
        self.backdrop = Sprite(
            0, 0, self.screen_width, self.screen_height, name='Backdrop', groups=self.all_sprites
        )
        self.slider = SliderSprite(20, 20, name='R', groups=self.all_sprites)
        self.button = ButtonSprite(20, 60, 80, 20, name='Go', groups=self.all_sprites)
        self.button.callbacks = {
            'on_left_mouse_button_up_event': lambda event, trigger: self.clicks.append('button')
        }
        self.checkbox = CheckboxSprite(120, 60, 20, 20, name='Tick', groups=self.all_sprites)
        self.text_box = TextBoxSprite(160, 60, 80, 20, name='Box', groups=self.all_sprites)
        self.notes = MultiLineTextBox(
            20, 120, 200, 60, name='Notes', text=NOTES_TEXT, groups=self.all_sprites
        )

    def on_mouse_motion_event(self, event: MouseMotionEvent) -> None:
        """Ignore it: the mouse manager hands the motion to the widget under the pointer."""

    def cleanup(self) -> None:
        """Let go of the focus, as a scene with a text box does."""
        self.notes.deactivate()
        super().cleanup()

    def widgets_held(self) -> list[str]:
        """Name every widget still dragging or drawn pressed.

        Returns:
            The names: empty when none is.
        """
        held = []
        if self.slider.dragging:
            held.append('slider')
        if self.notes.scrollbar.is_dragging:
            held.append('scrollbar')
        if self.button.background_color != self.button.inactive_color:
            held.append('button')
        if self.text_box.background_color != (0, 0, 0):
            held.append('text box')
        return held


def post_mouse(
    manager: GoldenTraceSceneManager,
    event_type: int,
    position: tuple[float, float],
    *,
    button: int = 1,
    buttons_held: tuple[int, ...] = (0, 0, 0),
) -> None:
    """Post one mouse event and run the frame that takes it.

    Args:
        manager: The game's scene manager.
        event_type: ``MOUSEBUTTONDOWN``, ``MOUSEBUTTONUP`` or ``MOUSEMOTION``.
        position: Where the pointer is.
        button: The button pressed or let go of.
        buttons_held: For a motion, which of buttons 1 to 3 are down.
    """
    attributes: dict[str, Any] = {'pos': position}
    if event_type == pygame.MOUSEMOTION:
        attributes |= {'rel': (0, 0), 'buttons': buttons_held}
    else:
        attributes['button'] = button
    pygame.event.post(pygame.event.Event(event_type, attributes))
    manager.run_frame()


def press(
    manager: GoldenTraceSceneManager, position: tuple[float, float], *, button: int = 1
) -> None:
    """Press a button at a position, in a frame of its own."""
    post_mouse(manager, pygame.MOUSEBUTTONDOWN, position, button=button)


def release(
    manager: GoldenTraceSceneManager, position: tuple[float, float], *, button: int = 1
) -> None:
    """Let go of a button at a position, in a frame of its own."""
    post_mouse(manager, pygame.MOUSEBUTTONUP, position, button=button)


def move(
    manager: GoldenTraceSceneManager,
    position: tuple[float, float],
    *,
    buttons_held: tuple[int, ...] = (0, 0, 0),
) -> None:
    """Move the pointer to a position, in a frame of its own."""
    post_mouse(manager, pygame.MOUSEMOTION, position, buttons_held=buttons_held)


def scrollbar_thumb_center(notes: MultiLineTextBox) -> tuple[int, int]:
    """Return the notes box's scrollbar thumb's center, on the screen.

    Returns:
        The position.
    """
    thumb = notes.scrollbar.get_thumb_rect()
    return (int(notes.rect.x + thumb.centerx), int(notes.rect.y + thumb.centery))
