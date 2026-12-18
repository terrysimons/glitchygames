"""Test suite for widget UI components.

This module consolidates tests from:
- test_ui_buttons.py: ButtonSprite functionality
- test_ui_controls.py: SliderSprite, CheckboxSprite, ColorWellSprite functionality
- test_ui_text.py: TextSprite, TextBoxSprite, MultiLineTextBox functionality
- test_widgets_coverage.py: Coverage tests for widgets module
- test_widgets_deeper_coverage.py: Deeper coverage tests for widgets module

Every widget here is built on the real display, with real surfaces and the real default font
(FontManager); drawing is checked through the pixels it leaves. Comparisons use RGB only: the
display's pixel format (per-pixel alpha or not) depends on the video driver.
"""

import contextlib
import functools
import importlib
import pkgutil
import random
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast, override

import pygame
import pygame.freetype
import pytest

import glitchygames.ui
from glitchygames import clock, events
from glitchygames.checks import required
from glitchygames.clipboard import ClipboardUnavailableError, install_clipboard
from glitchygames.color import WHITE
from glitchygames.events import KeyEvent, MouseButtonEvent, MouseMotionEvent, MouseWheelEvent
from glitchygames.events.base import HashableEvent
from glitchygames.fonts import FontManager
from glitchygames.fonts import font_manager as font_manager_module
from glitchygames.fonts.font_manager import (
    DEFAULT_FONT_NAME,
    TextFont,
    ink_extent,
    render_label,
)
from glitchygames.fonts.shaping import render_shaped_line
from glitchygames.input.state import (
    InputSnapshot,
    set_current_input,
)
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.sources import advance_frame_clock
from glitchygames.sprites import Sprite
from glitchygames.sprites.root_sprite import RootSprite
from glitchygames.testing import regressed_seeds
from glitchygames.ui import (
    ButtonSprite,
    CheckboxSprite,
    ColorWellSprite,
    InputDialog,
    MenuBar,
    MenuItem,
    MultiLineTextBox,
    SliderSprite,
    TextBoxSprite,
    TextLine,
    TextSprite,
)
from glitchygames.ui.dialogs import ConfirmationDialogPanel
from glitchygames.ui.input_settings import held_input_focus_widgets
from glitchygames.ui.inputs import InputBox
from glitchygames.ui.sliders import (
    DECIMAL_INPUT_FORMAT,
    HEX_INPUT_FORMAT,
    TabControlSprite,
    format_channel,
    parse_channel,
)
from glitchygames.ui.text_widgets import EDITING_BACKGROUND_COLOR
from tests.fonts.font_fixtures import (
    fixture_font_path,
    font_manager_pygame_font,
    ink_pixels,
    patch_shaping_capabilities,
    surface_pixels,
)
from tests.running_game_support import key_event
from tests.ui.mouse_capture_support import (
    EMPTY_PLACE,
    WidgetsGame,
    move,
    press,
    release,
    scrollbar_thumb_center,
)
from tests.ui.running_widgets_support import hold_modifiers, running_widgets

if TYPE_CHECKING:
    from collections.abc import Callable

    from glitchygames.fonts import GameFont

# Test constants from test_ui_buttons.py
BUTTON_X = 10
BUTTON_Y = 20
BUTTON_WIDTH = 100
BUTTON_HEIGHT = 40

# Test constants from test_ui_controls.py
SLIDER_X = 10
SLIDER_Y = 20
SLIDER_WIDTH = 200
SLIDER_HEIGHT = 20
CHECKBOX_X = 10
CHECKBOX_Y = 20
CHECKBOX_WIDTH = 20
CHECKBOX_HEIGHT = 20
COLORWELL_X = 10
COLORWELL_Y = 20
COLORWELL_WIDTH = 50
COLORWELL_HEIGHT = 30

# Test constants from test_ui_text.py
TEST_X_POS = 10
TEST_Y_POS = 20
TEST_MULTILINE_WIDTH = 300
TEST_MULTILINE_HEIGHT = 100
TEST_SCROLL_OFFSET = 10

# Test constants shared by test_widgets_coverage.py and test_widgets_deeper_coverage.py
TEST_X = 10
TEST_Y = 20
TEST_WIDTH = 200
TEST_HEIGHT = 30
TEST_MENUBAR_WIDTH = 800
TEST_MENUBAR_HEIGHT = 50

# A channel value above this counts as lit (text, a cursor) against a dark or magenta background
LIT_CHANNEL_THRESHOLD = 128
# A fill no widget draws, so a pixel still holding it was not drawn over
PLACEHOLDER_FILL = (9, 9, 9)


@pytest.fixture(autouse=True)
def drop_posted_menu_events():
    """Drop the MENUEVENTs a menu click posted to the real event queue, so none leak on."""
    yield
    pygame.event.clear(events.MENUEVENT)


def _rgb_at(surface, position):
    """Return the RGB colour of one pixel (the alpha is not the point here).

    Returns:
        tuple: The (red, green, blue) colour.
    """
    return tuple(surface.get_at(position))[:3]


def _mouse_event(event_type, position, *, button=1):
    """Build a real mouse event at a position.

    Returns:
        HashableEvent: The event.
    """
    if event_type == pygame.MOUSEMOTION:
        return HashableEvent(event_type, pos=position, rel=(0, 0), buttons=(0, 0, 0))
    return HashableEvent(event_type, pos=position, button=button)


def _key_down(*, key, unicode='', mod=0):
    """Build a real key down event.

    Returns:
        HashableEvent: The event.
    """
    return KeyEvent(pygame.KEYDOWN, key=key, unicode=unicode, mod=mod)


def _key_up(*, key, mod=0):
    """Build a real key up event.

    Returns:
        HashableEvent: The event.
    """
    return KeyEvent(pygame.KEYUP, key=key, mod=mod)


def _install_frame_input(*, modifiers=0, mouse_position=(0, 0)):
    """Make this frame's polled input (``current_input()``) hold modifiers and a mouse position.

    The autouse ``reset_engine_sources`` fixture (tests/harness.py) resets it after the test.
    """
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=modifiers,
            mouse_position=mouse_position,
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        ),
    )


def _lit_pixel_count(surface, area=None, *, channel=None):
    """Count the lit pixels of a surface, or of an area of it.

    A pixel is lit when every RGB channel (or the one channel given: 0 red, 1 green, 2 blue)
    is above LIT_CHANNEL_THRESHOLD.

    Returns:
        int: The number of lit pixels.
    """
    area = surface.get_rect() if area is None else pygame.Rect(area)
    rgb_pixels = pygame.surfarray.pixels3d(surface)
    region = rgb_pixels[area.left : area.right, area.top : area.bottom]
    if channel is None:
        count = int((region > LIT_CHANNEL_THRESHOLD).all(axis=2).sum())
    else:
        count = int((region[:, :, channel] > LIT_CHANNEL_THRESHOLD).sum())
    del region, rgb_pixels
    return count


def _pixel_count_of(surface, rgb, area=None):
    """Count the pixels of a surface (or of an area of it) holding exactly one RGB colour.

    Returns:
        int: The number of pixels in that colour.
    """
    area = surface.get_rect() if area is None else pygame.Rect(area)
    rgb_pixels = pygame.surfarray.pixels3d(surface)
    region = rgb_pixels[area.left : area.right, area.top : area.bottom]
    count = int((region == rgb).all(axis=2).sum())
    del region, rgb_pixels
    return count


def _rgb_bytes(surface):
    """Return a surface's RGB pixels as bytes, to compare two renderings.

    Returns:
        bytes: The RGB pixel data.
    """
    return pygame.image.tobytes(surface, 'RGB')


# ============================================================================
# From test_ui_buttons.py
# ============================================================================


class TestButtonSpriteFunctionality:
    """Test ButtonSprite functionality."""

    @pytest.mark.draws_frames
    def test_button_mouse_down_up_changes_background(self):
        """A press draws the button in its active colour; the release, inactive again."""
        with running_widgets() as stage:
            button = stage.place(
                ButtonSprite(x=10, y=20, width=100, height=40, name='ClickMe', groups=stage.groups)
            )
            assert stage.screen_rgb(_inside(button)) == button.inactive_color

            stage.mouse_down((60, 40))

            assert button.background_color == button.active_color
            assert stage.screen_rgb(_inside(button)) == button.active_color

            stage.mouse_up((60, 40))

            assert button.background_color == button.inactive_color
            assert stage.screen_rgb(_inside(button)) == button.inactive_color

    @pytest.mark.draws_frames
    def test_pressed_button_is_drawn_in_its_active_color(self):
        """A pressed button shows its active colour on screen."""
        with running_widgets() as stage:
            button = stage.place(
                ButtonSprite(x=10, y=20, width=100, height=40, name='ClickMe', groups=stage.groups)
            )
            # Inside the button, clear of its border and of its centred label
            inside_point = (button.rect.x + 5, button.rect.y + 5)

            stage.mouse_down(button.rect.center)

            assert stage.screen_rgb(inside_point) == button.active_color
            stage.mouse_up(button.rect.center)

    @pytest.mark.draws_frames
    def test_button_hover_state_changes(self, mocker):
        """Hovering does not change the button's colour (only a click does).

        The engine tells a sprite the pointer came and went with its mouse focus and unfocus
        events (the mouse manager's), never ``on_mouse_enter_event``: only a menu hands those on.
        They go to the topmost sprite under the pointer: the label, which covers the button.
        """
        with running_widgets() as stage:
            button = stage.place(
                ButtonSprite(
                    x=10, y=20, width=100, height=40, name='HoverButton', groups=stage.groups
                )
            )
            entered = mocker.spy(button.text, 'on_mouse_focus_event')
            exited = mocker.spy(button.text, 'on_mouse_unfocus_event')

            stage.move_mouse(_inside(button))

            assert entered.call_count == 1
            assert button.background_color == button.inactive_color

            stage.move_mouse((500, 500))

            assert exited.call_count == 1
            assert stage.screen_rgb(_inside(button)) == button.inactive_color

    @pytest.mark.draws_frames
    def test_button_click_behavior(self, mocker):
        """A click changes the colour and runs the button's down and up callbacks."""
        with running_widgets() as stage:
            button = stage.place(
                ButtonSprite(
                    x=10, y=20, width=100, height=40, name='ClickButton', groups=stage.groups
                )
            )
            down_callback = mocker.Mock()
            up_callback = mocker.Mock()
            button.callbacks = {
                'on_left_mouse_button_down_event': down_callback,
                'on_left_mouse_button_up_event': up_callback,
            }

            stage.mouse_down((60, 40))

            assert button.background_color == button.active_color
            down_callback.assert_called_once()
            assert down_callback.call_args.kwargs['trigger'] is button
            assert down_callback.call_args.kwargs['event'].pos == (60, 40)

            stage.mouse_up((60, 40))

            assert button.background_color == button.inactive_color
            up_callback.assert_called_once()
            assert up_callback.call_args.kwargs['trigger'] is button
            assert up_callback.call_args.kwargs['event'].type == pygame.MOUSEBUTTONUP

    def test_button_initialization(self):
        """Test ButtonSprite initialization draws a one-pixel border in its border colour."""
        # Act
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TestButton')

        # Assert
        assert button.rect.x == BUTTON_X
        assert button.rect.y == BUTTON_Y
        assert button.rect.width == BUTTON_WIDTH
        assert button.rect.height == BUTTON_HEIGHT
        assert button.name == 'TestButton'
        assert button.background_color == (0, 0, 0)
        assert button.active_color == (128, 128, 128)
        assert button.inactive_color == (0, 0, 0)
        assert button.border_color == (255, 255, 255)
        assert button.image.get_size() == (BUTTON_WIDTH, BUTTON_HEIGHT)
        for corner in [(0, 0), (BUTTON_WIDTH - 1, 0), (0, BUTTON_HEIGHT - 1)]:
            assert _rgb_at(button.image, corner) == button.border_color
        assert _rgb_at(button.image, (1, 1)) != button.border_color

    def test_button_text_rendering(self):
        """Test that the button's label is a TextSprite drawing its name, centred on it."""
        # Act
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TextButton')

        # Assert - ButtonSprite creates a TextSprite internally that shows its name
        assert button.text.name == 'TextButton'
        assert button.text.text == 'TextButton'
        assert button.text.rect.center == button.rect.center
        # The label's white text is drawn on its image
        assert _lit_pixel_count(button.text.image) > 0

    @pytest.mark.draws_frames
    def test_button_disabled_state(self):
        """Test the button changes colour on a press and back on the release."""
        with running_widgets() as stage:
            button = stage.place(
                ButtonSprite(
                    x=10, y=20, width=100, height=40, name='DisabledButton', groups=stage.groups
                )
            )
            assert button.name == 'DisabledButton'
            initial_color = button.background_color

            stage.mouse_down((60, 40))

            assert button.background_color != initial_color

            stage.mouse_up((60, 40))

            assert button.background_color == button.inactive_color


# ============================================================================
# From test_ui_controls.py
# ============================================================================


class TestSliderSpriteFunctionality:
    """Test SliderSprite functionality."""

    def test_slider_initialization(self):
        """Test SliderSprite initialization: rect, knob at the left end, value 0 shown."""
        # Act
        slider = SliderSprite(x=10, y=20, width=200, height=20, name='TestSlider')

        # Assert
        assert slider.rect.x == SLIDER_X
        assert slider.rect.y == SLIDER_Y
        assert slider.rect.width == SLIDER_WIDTH
        assert slider.rect.height == SLIDER_HEIGHT
        assert slider.name == 'TestSlider'
        assert slider.value == 0
        assert slider.slider_knob.rect.x == SLIDER_X
        assert slider.text_sprite.text == '0'
        # The text box sits 4 pixels right of the slider
        assert slider.text_sprite.rect.x == SLIDER_X + SLIDER_WIDTH + 4

    def test_slider_value_change(self):
        """Test setting the value moves the knob and updates the text."""
        slider = SliderSprite(x=10, y=20, width=200, height=20, name='TestSlider')

        slider.value = 255

        assert slider.value == 255
        assert slider.slider_knob.rect.x == slider.max_x
        assert slider.text_sprite.text == '255'

    @pytest.mark.draws_frames
    def test_slider_mouse_drag(self):
        """Test a press then a drag moves the value to the mouse position."""
        with running_widgets() as stage:
            slider = stage.place(
                SliderSprite(
                    x=10, y=20, width=200, height=20, name='TestSlider', groups=stage.groups
                )
            )

            # Act: press at the left end, then drag to the middle
            stage.move_mouse((10, 30))
            stage.mouse_down((10, 30))
            assert slider.dragging is True
            assert slider.value == 0
            stage.move_mouse((110, 30), buttons=(1, 0, 0))

            # Assert: the value follows the mouse
            expected_value = (110 - slider.min_x) * 255 // (slider.max_x - slider.min_x)
            assert slider.value == expected_value
            stage.mouse_up((110, 30))

    @pytest.mark.draws_frames
    def test_slider_callback(self):
        """Test a slider without a parent takes a click without notifying anyone."""
        with running_widgets() as stage:
            slider = stage.place(
                SliderSprite(
                    x=10, y=20, width=200, height=20, name='TestSlider', groups=stage.groups
                )
            )

            stage.click((slider.max_x, 30))

            assert slider.parent is None
            assert slider.value == 255


class TestCheckboxSpriteFunctionality:
    """Test CheckboxSprite functionality."""

    def test_checkbox_initialization(self):
        """Test CheckboxSprite initialization."""
        # Act
        checkbox = CheckboxSprite(x=10, y=20, width=20, height=20, name='TestCheckbox')

        # Assert
        assert checkbox.rect.x == CHECKBOX_X
        assert checkbox.rect.y == CHECKBOX_Y
        assert checkbox.rect.width == CHECKBOX_WIDTH
        assert checkbox.rect.height == CHECKBOX_HEIGHT
        assert checkbox.name == 'TestCheckbox'
        assert not checkbox.checked

    @pytest.mark.draws_frames
    def test_checkbox_toggle(self):
        """Test CheckboxSprite toggle functionality."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert not checkbox.checked

            stage.click((20, 30))

            assert checkbox.checked

            stage.click((20, 30))

            assert not checkbox.checked

    @pytest.mark.draws_frames
    def test_checkbox_click_toggle(self):
        """Test a click checks the box, and the next draw shows the X."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert not checkbox.checked

            stage.click((20, 30))

            # The frame drew the X's diagonals
            assert checkbox.checked
            assert _rgb_at(checkbox.image, (10, 10)) == checkbox.color
            assert _rgb_at(checkbox.image, (10, 9)) == checkbox.color

    @pytest.mark.draws_frames
    def test_checkbox_callback(self):
        """Test a click toggles the box and the frame draws the change."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert _rgb_at(checkbox.image, (10, 10)) != checkbox.color

            stage.click((20, 30))

            assert checkbox.checked is True
            assert _rgb_at(checkbox.image, (10, 10)) == checkbox.color

    @pytest.mark.draws_frames
    def test_checkbox_click_runs_its_callback(self, mocker):
        """A checkbox click runs its on_left_mouse_button_up_event callback, as a button's does."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            up_callback = mocker.Mock()
            checkbox.callbacks = {'on_left_mouse_button_up_event': up_callback}

            stage.click((20, 30))

            up_callback.assert_called_once()
            assert up_callback.call_args.kwargs['trigger'] is checkbox
            assert up_callback.call_args.kwargs['event'].pos == (20, 30)

    @pytest.mark.draws_frames
    def test_checkbox_set_checked(self):
        """Test CheckboxSprite set checked state."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert not checkbox.checked

            stage.click((20, 30))

            assert checkbox.checked

            stage.click((20, 30))

            assert not checkbox.checked


class TestColorWellSpriteFunctionality:
    """Test ColorWellSprite functionality."""

    def test_colorwell_initialization(self):
        """Test ColorWellSprite initialization."""
        # Act
        colorwell = ColorWellSprite(x=10, y=20, width=50, height=30, name='TestColorWell')

        # Assert
        assert colorwell.rect.x == COLORWELL_X
        assert colorwell.rect.y == COLORWELL_Y
        assert colorwell.rect.width == COLORWELL_WIDTH
        assert colorwell.rect.height == COLORWELL_HEIGHT
        assert colorwell.name == 'TestColorWell'
        assert colorwell.active_color == (0, 0, 0, 255)  # Default color (RGBA)
        # Its image keeps per-pixel alpha, so a translucent colour shows as one
        assert colorwell.image.get_flags() & pygame.SRCALPHA

    def test_colorwell_color_change(self):
        """Test changing the colour marks the well dirty and the next draw shows it."""
        colorwell = ColorWellSprite(x=10, y=20, width=50, height=30, name='TestColorWell')
        colorwell.dirty = 0

        colorwell.active_color = (10, 200, 30)
        colorwell.update()

        assert colorwell.dirty == 1
        assert _rgb_at(colorwell.image, (25, 15)) == (10, 200, 30)

    @pytest.mark.draws_frames
    def test_colorwell_hover_effect(self, mocker):
        """Test hovering over the well changes nothing it draws.

        The pointer's coming and going reach the well as its mouse focus and unfocus events.
        """
        with running_widgets() as stage:
            colorwell = stage.place(
                ColorWellSprite(
                    x=10, y=20, width=50, height=30, name='TestColorWell', groups=stage.groups
                )
            )
            colorwell.active_color = (10, 200, 30)
            stage.run_frame()
            drawn_pixels = _rgb_bytes(colorwell.image)
            entered = mocker.spy(colorwell, 'on_mouse_focus_event')
            left = mocker.spy(colorwell, 'on_mouse_unfocus_event')

            stage.move_mouse((35, 35))
            stage.move_mouse((500, 500))

            assert (entered.call_count, left.call_count) == (1, 1)
            assert colorwell.active_color == (10, 200, 30, 255)
            assert _rgb_bytes(colorwell.image) == drawn_pixels

    def test_colorwell_color_validation(self):
        """Test the well's colour channels start at opaque black."""
        colorwell = ColorWellSprite(x=10, y=20, width=50, height=30, name='TestColorWell')

        assert colorwell.name == 'TestColorWell'
        assert (colorwell.red, colorwell.green, colorwell.blue, colorwell.alpha) == (0, 0, 0, 255)


# ============================================================================
# From test_ui_text.py
# ============================================================================


class TestTextSpriteFunctionality:
    """Test TextSprite functionality."""

    def test_text_sprite_initialization(self):
        """Test TextSprite initialization renders its text centred on its image."""
        # Act
        text_sprite = TextSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            text='Hello World',
            name='TestText',
        )

        # Assert
        assert text_sprite.rect.x == TEST_X_POS
        assert text_sprite.rect.y == TEST_Y_POS
        assert text_sprite.text == 'Hello World'
        assert text_sprite.name == 'TestText'
        assert text_sprite.image.get_size() == (TEST_WIDTH, TEST_HEIGHT)
        # The default background is magenta (no green); the white text lights the green channel
        assert _rgb_at(text_sprite.image, (0, 0)) == (255, 0, 255)
        left_half_text = _lit_pixel_count(text_sprite.image, (0, 0, TEST_WIDTH // 2, TEST_HEIGHT))
        right_half_text = _lit_pixel_count(
            text_sprite.image, (TEST_WIDTH // 2, 0, TEST_WIDTH // 2, TEST_HEIGHT)
        )
        assert left_half_text > 0
        assert right_half_text > 0

    def test_text_sprite_text_update(self):
        """Test changing the text renders the new text."""
        text_sprite = TextSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            text='Hello',
            name='TestText',
        )
        short_text_pixels = _lit_pixel_count(text_sprite.image)

        # Act
        text_sprite.text = 'Updated Text'

        # Assert: the longer text lights more pixels
        assert text_sprite.text == 'Updated Text'
        assert text_sprite.dirty == 2
        assert _lit_pixel_count(text_sprite.image) > short_text_pixels


class _FixedWidthLine(TextLine):
    """A line sized once for its widest text, as a frame-rate readout is."""

    WIDEST_TEXT = 'FPS: 99999.99'


class TestTextLine:
    """A TextLine draws its own font from its top-left corner, sized to its text."""

    def test_a_line_is_exactly_as_big_as_its_text_where_it_was_put(self):
        """The rect is the font's size of the text, its top-left where the line was put."""
        font = _pygame_font()
        line = TextLine(
            font=font,
            text='Hello',
            name='greeting',
            groups=pygame.sprite.LayeredDirty(),
            topleft=(12, 34),
        )
        assert line.rect.topleft == (12, 34)
        assert line.rect.size == font.size('Hello')
        assert line.text_color == WHITE

    def test_new_text_resizes_the_line(self):
        """Changing the text redraws it, and the rect follows the new text's size."""
        font = _pygame_font()
        line = TextLine(font=font, text='Hi', name='line', groups=pygame.sprite.LayeredDirty())
        line.text = 'A much longer line'
        assert line.rect.size == font.size('A much longer line')

    def test_an_empty_line_is_still_made(self):
        """Empty text makes a sprite (a pixel wide at first), then takes the text's size."""
        font = _pygame_font()
        line = TextLine(font=font, text='', name='empty', groups=pygame.sprite.LayeredDirty())
        assert line.rect.height == font.size('')[1]

    def test_a_fixed_width_line_keeps_its_rect_whatever_it_shows(self):
        """A WIDEST_TEXT line is sized for that text once and never resized; text is at its left."""
        font = _pygame_font()
        line = _FixedWidthLine(
            font=font,
            text='FPS: 1',
            color=(0, 255, 0),
            name='fps',
            groups=pygame.sprite.LayeredDirty(),
        )
        widest_size = font.size('FPS: 99999.99')
        line.text = 'FPS: 60.00'
        assert line.rect.size == widest_size
        assert line.image.get_size() == widest_size
        drawn_width = font.size('FPS: 60.00')[0]
        assert _lit_pixel_count(line.image, (0, 0, drawn_width, widest_size[1]), channel=1) > 0
        assert (
            _lit_pixel_count(
                line.image, (drawn_width, 0, widest_size[0] - drawn_width, widest_size[1])
            )
            == 0
        )

    def test_place_moves_the_line_only_when_it_moves(self):
        """place() moves the top-left; placing it where it already is leaves it clean."""
        line = TextLine(
            font=_pygame_font(), text='Hi', name='line', groups=pygame.sprite.LayeredDirty()
        )
        line.place(topleft=(5, 6))
        assert line.rect.topleft == (5, 6)
        line.dirty = 0
        line.place(topleft=(5, 6))
        assert line.dirty == 0


class TestTextBoxSpriteFunctionality:
    """Test TextBoxSprite functionality."""

    def test_textbox_initialization(self):
        """Test TextBoxSprite initialization."""
        # Act
        textbox = TextBoxSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestTextBox',
        )

        # Assert
        assert textbox.rect.x == TEST_X_POS
        assert textbox.rect.y == TEST_Y_POS
        assert textbox.rect.width == TEST_WIDTH
        assert textbox.rect.height == TEST_HEIGHT
        assert textbox.name == 'TestTextBox'
        # Its text sprite sits on it, one border width smaller
        assert textbox.text_box.rect.topleft == (TEST_X_POS, TEST_Y_POS)
        assert textbox.text_box.rect.size == (TEST_WIDTH - 1, TEST_HEIGHT - 1)
        assert not textbox.text_box.text

    def test_textbox_text_input(self):
        """Test text set on the text box's text sprite is rendered by it."""
        textbox = TextBoxSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestTextBox',
        )
        assert _lit_pixel_count(textbox.text_box.image) == 0

        # Act: set the text on the text box's text sprite
        textbox.text_box.text = 'Hello'

        # Assert - TextBoxSprite has text_box attribute that contains the text
        assert textbox.text_box.text == 'Hello'
        assert _lit_pixel_count(textbox.text_box.image) > 0

    def test_textbox_backspace(self):
        """Test a shorter text replaces the longer one on the text sprite."""
        textbox = TextBoxSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestTextBox',
        )
        textbox.text_box.text = 'Hello'
        longer_text_pixels = _lit_pixel_count(textbox.text_box.image)

        # Act: simulate backspace by setting the text without its last character
        textbox.text_box.text = 'Hell'

        # Assert
        assert textbox.text_box.text == 'Hell'
        assert 0 < _lit_pixel_count(textbox.text_box.image) < longer_text_pixels

    @pytest.mark.draws_frames
    def test_textbox_focus_handling(self):
        """Test a press greys the text box's background and the release restores it."""
        with running_widgets() as stage:
            textbox = stage.place(
                TextBoxSprite(
                    x=TEST_X_POS,
                    y=TEST_Y_POS,
                    width=TEST_WIDTH,
                    height=TEST_HEIGHT,
                    name='TestTextBox',
                    groups=stage.groups,
                )
            )

            stage.mouse_down((15, 25))

            # The background changes on the press, and the frame draws it
            assert textbox.background_color == (128, 128, 128)
            assert stage.screen_rgb((textbox.rect.right - 3, textbox.rect.y + 3)) == (128, 128, 128)

            stage.mouse_up((15, 25))

            assert textbox.background_color == (0, 0, 0)


class TestMultiLineTextBoxFunctionality:
    """Test MultiLineTextBox functionality."""

    def test_multiline_textbox_initialization(self):
        """Test MultiLineTextBox initialization sizes its visible lines from the font."""
        # Act
        multiline = MultiLineTextBox(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_MULTILINE_WIDTH,
            height=TEST_MULTILINE_HEIGHT,
            name='TestMultiLine',
        )

        # Assert
        assert multiline.rect.x == TEST_X_POS
        assert multiline.rect.y == TEST_Y_POS
        assert multiline.rect.width == TEST_MULTILINE_WIDTH
        assert multiline.rect.height == TEST_MULTILINE_HEIGHT
        assert multiline.name == 'TestMultiLine'
        line_height = multiline._get_line_height()
        assert multiline.visible_lines == (TEST_MULTILINE_HEIGHT - 10) // line_height
        assert multiline.scrollbar.x == TEST_MULTILINE_WIDTH - 8 - 2

    def test_multiline_textbox_line_breaks(self):
        """Test a newline puts the second line's text below the first."""
        multiline = MultiLineTextBox(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_MULTILINE_WIDTH,
            height=TEST_MULTILINE_HEIGHT,
            name='TestMultiLine',
        )

        # Act: set text with a line break, then draw it
        multiline.text = 'Line 1\nLine 2'
        multiline.update()

        # Assert: each line's band of the box holds text
        assert multiline.text == 'Line 1\nLine 2'
        line_height = multiline._get_line_height()
        text_width = TEST_MULTILINE_WIDTH - 20
        first_line_band = (5, 5, text_width, line_height)
        second_line_band = (5, 5 + line_height, text_width, line_height)
        below_text_band = (5, 5 + 2 * line_height, text_width, line_height)
        assert _lit_pixel_count(multiline.image, first_line_band) > 0
        assert _lit_pixel_count(multiline.image, second_line_band) > 0
        assert _lit_pixel_count(multiline.image, below_text_band) == 0

    def test_multiline_textbox_scrolling(self):
        """Test the scroll offset picks the first line drawn."""
        multiline = MultiLineTextBox(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_MULTILINE_WIDTH,
            height=TEST_MULTILINE_HEIGHT,
            name='TestMultiLine',
        )
        multiline.text = '\n'.join(['' if index else 'Top' for index in range(30)])
        line_height = multiline._get_line_height()
        first_line_band = (5, 5, TEST_MULTILINE_WIDTH - 20, line_height)

        # Act: scroll down, then draw
        multiline.scroll_offset = TEST_SCROLL_OFFSET
        multiline.update()

        # Assert: the top line ('Top') is scrolled out of view
        assert multiline.scroll_offset == TEST_SCROLL_OFFSET
        assert _lit_pixel_count(multiline.image, first_line_band) == 0

        # Act: scroll back to the top
        multiline.scroll_offset = 0
        multiline.update()

        # Assert: the top line is drawn again
        assert multiline.scroll_offset == 0
        assert _lit_pixel_count(multiline.image, first_line_band) > 0


# ============================================================================
# From test_widgets_coverage.py
# ============================================================================


def _menubar(*, x=0, y=0, width=TEST_MENUBAR_WIDTH, height=TEST_MENUBAR_HEIGHT):
    """Build a MenuBar in its own real sprite group.

    Returns:
        MenuBar: The menu bar.
    """
    return MenuBar(
        x=x,
        y=y,
        width=width,
        height=height,
        name='test_menubar',
        groups=pygame.sprite.LayeredDirty(),
    )


def _menubar_state(menubar):
    """Return the menu bar state its event handlers could change.

    Returns:
        tuple: Its menu items, focus, dirty flag and pixels.
    """
    return (dict(menubar.menu_items), menubar.has_focus, menubar.dirty, _rgb_bytes(menubar.image))


def _drag_over_the_menubar(mocker, *, handler, button):
    """Drag over a menu bar on the running stage; its handler gets it once and does nothing.

    The press comes first, on its own; then the drag and the release, each in its own frame. The
    bar's state is compared across the frame its handler is called in.
    """
    with running_widgets() as stage:
        menubar = stage.place(
            MenuBar(
                x=0,
                y=0,
                width=TEST_MENUBAR_WIDTH,
                height=TEST_MENUBAR_HEIGHT,
                name='test_menubar',
                groups=stage.groups,
            )
        )
        stage.move_mouse((10, 10))
        stage.mouse_down((10, 10), button=button)
        stage.settle()
        handled = mocker.spy(menubar, handler)
        held = (int(button == 1), int(button == 2), int(button == 3))

        for step in (
            functools.partial(stage.move_mouse, (20, 10), buttons=held),
            functools.partial(stage.mouse_up, (20, 10), button=button),
        ):
            calls_before = handled.call_count
            state_before = _menubar_state(menubar)
            step()
            if handled.call_count != calls_before:
                assert _menubar_state(menubar) == state_before

        assert handled.call_count == 1


class TestMenuBarEventHandlers:
    """Test the MenuBar event handlers.

    The drag, drop, motion and wheel handlers only log: each test checks the event leaves the
    menu bar as it was. A drag over the bar on the running stage reaches each of them.
    """

    @pytest.mark.draws_frames
    def test_menubar_left_mouse_drag_event(self, mocker):
        """Test MenuBar on_left_mouse_drag_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_left_mouse_drag_event', button=1)

    @pytest.mark.draws_frames
    def test_menubar_left_mouse_drop_event(self, mocker):
        """Test MenuBar on_left_mouse_drop_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_left_mouse_drop_event', button=1)

    @pytest.mark.draws_frames
    def test_menubar_middle_mouse_drag_event(self, mocker):
        """Test MenuBar on_middle_mouse_drag_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_middle_mouse_drag_event', button=2)

    @pytest.mark.draws_frames
    def test_menubar_middle_mouse_drop_event(self, mocker):
        """Test MenuBar on_middle_mouse_drop_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_middle_mouse_drop_event', button=2)

    @pytest.mark.draws_frames
    def test_menubar_mouse_drag_event(self, mocker):
        """Test MenuBar on_mouse_drag_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_mouse_drag_event', button=1)

    @pytest.mark.draws_frames
    def test_menubar_mouse_drop_event(self, mocker):
        """Test MenuBar on_mouse_drop_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_mouse_drop_event', button=1)

    @pytest.mark.draws_frames
    def test_menubar_mouse_motion_event(self, mocker):
        """Test MenuBar on_mouse_motion_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_mouse_motion_event', button=1)

    @pytest.mark.draws_frames
    def test_menubar_right_mouse_drag_event(self, mocker):
        """Test MenuBar on_right_mouse_drag_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_right_mouse_drag_event', button=3)

    @pytest.mark.draws_frames
    def test_menubar_right_mouse_drop_event(self, mocker):
        """Test MenuBar on_right_mouse_drop_event changes nothing."""
        _drag_over_the_menubar(mocker, handler='on_right_mouse_drop_event', button=3)

    def test_menubar_mouse_wheel_event(self):
        """Test MenuBar on_mouse_wheel_event changes nothing.

        Called by hand: the engine never gives a menu bar the wheel (it does not take it,
        ``TAKES_MOUSE_WHEEL``, and a plain scene hands the wheel to no one else). The handler's
        own contract: should a game hand it on, it changes nothing.
        """
        menubar = _menubar()
        state_before = _menubar_state(menubar)

        menubar.on_mouse_wheel_event(MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1))

        assert _menubar_state(menubar) == state_before

    def test_menubar_update_with_menu_items(self):
        """Test MenuBar update draws each menu item's image at the item's position."""
        menubar = _menubar()
        # A nameless item is an icon: its image is drawn as it is (no colour key)
        icon_item = MenuItem(
            x=40, y=10, width=20, height=15, name=None, groups=pygame.sprite.LayeredDirty()
        )
        icon_item.image.fill((10, 200, 30))
        menubar.menu_items['Icon'] = icon_item

        # Update should blit menu items
        menubar.update()

        assert _rgb_at(menubar.image, (40, 10)) == (10, 200, 30)
        assert _rgb_at(menubar.image, (59, 24)) == (10, 200, 30)
        assert _rgb_at(menubar.image, (60, 25)) != (10, 200, 30)

    def test_menubar_update_with_focus(self):
        """Test MenuBar update draws its focus border around itself when focused."""
        menubar = _menubar()
        menubar.image.fill((0, 0, 0, 255))
        menubar.has_focus = True

        menubar.update()

        border_rgb = WHITE[:3]
        assert _rgb_at(menubar.image, (0, 0)) == border_rgb
        assert _rgb_at(menubar.image, (TEST_MENUBAR_WIDTH - 1, TEST_MENUBAR_HEIGHT - 1)) == (
            border_rgb
        )
        # One pixel wide: the next pixel in is untouched
        assert _rgb_at(menubar.image, (1, 1)) == (0, 0, 0)

    def test_menubar_update_without_focus_draws_no_border(self):
        """Test an unfocused MenuBar's update leaves its edges alone."""
        menubar = _menubar()
        menubar.image.fill((0, 0, 0, 255))
        menubar.has_focus = False

        menubar.update()

        assert _rgb_at(menubar.image, (0, 0)) == (0, 0, 0)

    def test_menubar_away_from_the_origin_draws_its_background_on_all_of_itself(self):
        """A menu bar at x=50 draws its translucent white background from its own left edge."""
        menubar = _menubar(x=50, width=200, height=30)

        assert tuple(menubar.image.get_at((1, 1))) == (255, 255, 255, 128)

    def test_menubar_add_menu_item_with_menu(self):
        """Test MenuBar add_menu_item with an explicit menu only logs: no menu is added."""
        menubar = _menubar()
        menu_item = MenuItem(
            x=0, y=0, width=60, height=20, name='Item', groups=pygame.sprite.LayeredDirty()
        )

        # Call with menu parameter (takes the else branch)
        menubar.add_menu_item(menu_item, menu=_menubar())

        assert menubar.menu_items == {}


def _menu_item(*, x=0, y=0, width=100, height=20, name='TestItem'):
    """Build a MenuItem in its own real sprite group.

    Returns:
        MenuItem: The menu item.
    """
    return MenuItem(
        x=x, y=y, width=width, height=height, name=name, groups=pygame.sprite.LayeredDirty()
    )


def _stage_menu_item(stage):
    """Make a menu bar on a running stage with one item, ``TestItem``, at (0, 0) to (100, 20).

    The item is reached through its bar, as in a game: it puts only its label in the scene's
    group.

    Returns:
        MenuItem: The item.
    """
    bar = MenuBar(x=0, y=0, width=TEST_MENUBAR_WIDTH, height=20, name='Bar', groups=stage.groups)
    item = MenuItem(x=0, y=0, width=100, height=20, name='TestItem', groups=stage.groups)
    bar.add_menu(item)
    stage.place(bar)
    return item


class TestMenuItemEventHandlers:
    """Test MenuItem event handlers."""

    def test_menuitem_drag_events(self):
        """Test the MenuItem drag, drop and wheel handlers (they only log) change nothing.

        Called by hand: the engine never delivers these to a menu item. An item puts only its
        label in the scene's group (``MenuItem.add``), so the scene never finds it under the
        pointer, and its menu bar hands it only presses, releases and motion. The handlers' own
        contract: should a game hand them on, they change nothing.
        """
        item = _menu_item()
        state_before = (item.is_active, item.dirty, item.rect.copy(), _rgb_bytes(item.image))
        event = _mouse_event(pygame.MOUSEMOTION, (10, 10))
        trigger = _mouse_event(pygame.MOUSEBUTTONDOWN, (10, 10))

        item.on_left_mouse_drag_event(event, trigger)
        item.on_left_mouse_drop_event(event, trigger)
        item.on_middle_mouse_drag_event(event, trigger)
        item.on_middle_mouse_drop_event(event, trigger)
        item.on_mouse_drag_event(event, trigger)
        item.on_mouse_drop_event(event, trigger)
        item.on_right_mouse_drag_event(event)
        item.on_right_mouse_drop_event(event)
        item.on_mouse_wheel_event(MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1))

        assert (item.is_active, item.dirty, item.rect, _rgb_bytes(item.image)) == state_before

    def test_menuitem_without_name(self):
        """Test a MenuItem without a name has no text sprite and no white colour key."""
        item = _menu_item(name=None)

        assert item.name is None
        assert not hasattr(item, 'text')
        assert item.image.get_colorkey() is None

    def test_menuitem_with_name_draws_its_name_on_a_text_sprite(self):
        """A named MenuItem keys out its white image and shows its name in black on white."""
        item = _menu_item()

        colorkey = item.image.get_colorkey()
        assert colorkey is not None
        assert colorkey[:3] == (255, 255, 255)
        assert item.text.text == 'TestItem'
        assert item.text.rect.topleft == item.rect.topleft
        # Black text on the text sprite's white background
        assert _pixel_count_of(item.text.image, (0, 0, 0)) > 0

    def test_menuitem_update_active(self):
        """Test an active MenuItem's update draws its menu image on its own image."""
        item = _menu_item()
        item.is_active = True
        item.menu_image = pygame.Surface((100, 100))
        item.menu_image.fill((10, 200, 30))
        item.menu_rect = item.menu_image.get_rect()

        item.update()

        assert _rgb_at(item.image, (0, 0)) == (10, 200, 30)
        assert _rgb_at(item.image, (99, 19)) == (10, 200, 30)

    def test_menuitem_update_inactive(self):
        """Test an inactive MenuItem's update leaves its image alone."""
        item = _menu_item()
        item.is_active = False
        item.menu_image = pygame.Surface((100, 100))
        item.menu_image.fill((10, 200, 30))
        drawn_pixels = _rgb_bytes(item.image)

        item.update()

        assert _rgb_bytes(item.image) == drawn_pixels

    def test_menuitem_add_method(self):
        """Test MenuItem add puts its text sprite (not itself) in the group."""
        item = _menu_item()
        group = pygame.sprite.LayeredDirty()

        item.add(group)

        assert item.text in group
        assert item not in group

    def test_menuitem_add_method_without_text(self):
        """Test MenuItem add without a text sprite adds nothing."""
        item = _menu_item(name=None)
        group = pygame.sprite.LayeredDirty()

        item.add(group)

        assert len(group) == 0

    def test_menuitem_add_menu_item_method_with_menu(self):
        """Test MenuItem add_menu_item with an explicit menu only logs: nothing is added."""
        item = _menu_item()
        sub_item = _menu_item(name='SubItem')

        # Call with menu parameter to take the else branch (just logs)
        item.add_menu_item(sub_item, menu=_menubar())

        assert item.menu_items == {}

    def test_menuitem_mouse_exit_sets_dirty(self):
        """Test MenuItem on_mouse_exit_event clears focus and sets the dirty flag.

        Called by hand: the engine never calls a menu's enter or exit handlers (the mouse manager
        sends sprites focus and unfocus events), so only a menu bar's own exit handler, itself
        never called, would hand this on. The handler's own contract.
        """
        item = _menu_item()
        item.has_focus = True
        item.dirty = 0

        item.on_mouse_exit_event(_mouse_event(pygame.MOUSEMOTION, (50, 10)))

        assert item.has_focus is False
        assert item.dirty == 1

    @pytest.mark.draws_frames
    def test_menuitem_left_button_up_resets_state(self):
        """A release on a MenuItem shows its menu-up image and posts a MENUEVENT for it."""
        with running_widgets() as stage:
            item = _stage_menu_item(stage)
            stage.mouse_down((50, 10))
            assert item.is_active == 1

            stage.mouse_up((50, 10))

            assert item.is_active == 0
            assert item.dirty == 2
            assert item.image is item.menu_up_image
            assert item.rect is item.menu_up_rect
            # The MENUEVENT reaches the scene in the next frame
            stage.run_frame()
            assert [(event.menu, event.menu_item) for event in stage.scene.menu_choices] == [
                (item, item)
            ]

    @pytest.mark.draws_frames
    def test_menuitem_left_button_up_runs_the_menu_item_callback(self, mocker):
        """A press and release on a MenuItem run its on_menu_item_event callback with the event."""
        with running_widgets() as stage:
            item = _stage_menu_item(stage)
            menu_item_callback = mocker.Mock()
            item.callbacks = {'on_menu_item_event': menu_item_callback}
            stage.mouse_down((50, 10))
            assert item.is_active == 1

            stage.mouse_up((50, 10))

            menu_item_callback.assert_called_once()
            chosen, event = menu_item_callback.call_args.args
            assert chosen is item
            assert (event.type, event.pos) == (pygame.MOUSEBUTTONUP, (50, 10))

    @pytest.mark.draws_frames
    def test_menuitem_left_button_down_activates(self):
        """Test MenuItem on_left_mouse_button_down_event shows its dropped-down menu."""
        with running_widgets() as stage:
            item = _stage_menu_item(stage)

            stage.mouse_down((50, 10))

            assert item.is_active == 1
            assert item.dirty == 2
            assert item.image is item.menu_down_image
            assert item.rect is item.menu_down_rect
            stage.mouse_up((50, 10))


class TestMenuItemAddMenu:
    """Test MenuItem.add_menu() layout recalculation.

    Note: MenuItem.add_menu references self.x which is set by the MenuItem's
    __init__ but only through rect.x. We need to set self.x manually since
    the Sprite base class doesn't set it as an instance attribute.
    """

    @staticmethod
    def _create_menuitem_with_x(rect, name):
        """Create a MenuItem and ensure self.x is set for add_menu compatibility.

        Args:
            rect: A tuple of (x, y, width, height) for the menu item bounds.
            name: The name of the menu item.

        Returns:
            A MenuItem with self.x set.
        """
        x, y, width, height = rect
        item = _menu_item(x=x, y=y, width=width, height=height, name=name)
        # MenuItem.add_menu references self.x which isn't set by Sprite.__init__
        # This is needed for the add_menu path to work
        item.x = x  # type: ignore[unresolved-attribute]
        return item

    def test_add_menu_first_item(self):
        """Test MenuItem.add_menu adds the first submenu item below the item."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')

        parent_item.add_menu(sub_item)

        assert parent_item.menu_items == {'Open': sub_item}
        # The next sub-item's offset moves down one item height
        assert parent_item.menu_offset_y == parent_item.border_width + 20

    def test_add_menu_puts_the_first_sub_item_right_below_the_item(self):
        """The first sub-item of a 20-pixel-tall item starts at y=20, inside the menu image."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')

        parent_item.add_menu(sub_item)

        assert sub_item.rect.y == 20
        assert sub_item.rect.bottom <= parent_item.menu_down_image.get_height()

    def test_add_menu_second_item_adjusts_offset(self):
        """Test MenuItem.add_menu stacks the second item below the first."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item1 = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')
        sub_item2 = self._create_menuitem_with_x((0, 0, 80, 20), 'Save')

        parent_item.add_menu(sub_item1)
        parent_item.add_menu(sub_item2)

        assert list(parent_item.menu_items) == ['Open', 'Save']
        assert sub_item2.rect.y == sub_item1.rect.bottom

    def test_second_add_menu_sizes_the_image_for_the_item_and_both_sub_items(self):
        """A second add_menu counts the item's own height once, not the whole first menu."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        parent_item.add_menu(self._create_menuitem_with_x((0, 0, 80, 20), 'Open'))
        parent_item.add_menu(self._create_menuitem_with_x((0, 0, 80, 20), 'Save'))

        assert parent_item.menu_down_image.get_height() == 20 + 20 + 20

    def test_add_menu_recalculates_image_dimensions(self):
        """Test MenuItem.add_menu sizes the dropped-down image to hold the item and its menu."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')
        item_height = parent_item.rect.height

        parent_item.add_menu(sub_item)

        # Wide enough for the widest sub-item (plus 20) times 2.5; tall enough for both
        expected_width = int((sub_item.rect.width + 20) * 2.5)
        assert parent_item.menu_down_image.get_size() == (expected_width, item_height + 20)
        assert parent_item.menu_down_rect.size == parent_item.menu_down_image.get_size()

    def test_add_menu_updates_rect_dimensions(self):
        """Test MenuItem.add_menu updates parent rect width and height."""
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')
        parent_item.add_menu(sub_item)

        # After adding menu, rect should have been resized
        assert parent_item.rect.width == parent_item.menu_down_rect.width
        assert parent_item.rect.height == parent_item.menu_down_rect.height

    def test_add_menu_multiple_items_layouts_correctly(self):
        """Test MenuItem.add_menu stacks multiple sub items one below the other."""
        parent_item = self._create_menuitem_with_x((10, 5, 100, 20), 'FileMenu')
        sub_items = []
        for name in ['New', 'Open', 'Save', 'Close']:
            item = self._create_menuitem_with_x((0, 0, 80, 20), name)
            parent_item.add_menu(item)
            sub_items.append(item)

        assert list(parent_item.menu_items) == ['New', 'Open', 'Save', 'Close']
        tops = [item.rect.y for item in sub_items]
        assert tops == sorted(tops)
        assert len(set(tops)) == len(tops)

    def test_add_menu_whose_items_have_no_rect_keeps_the_item_size(self):
        """A sub-menu without a rect takes no room: the dropped-down menu is the item's size.

        max() over the items' rects used to raise ValueError when none had one (BUGS.md #136).
        """
        parent_item = self._create_menuitem_with_x((0, 0, 100, 20), 'FileMenu')
        sub_item = self._create_menuitem_with_x((0, 0, 80, 20), 'Open')
        sub_item.rect = None
        width_before = parent_item.rect.width
        height_before = parent_item.rect.height

        parent_item.add_menu(sub_item)

        assert 'Open' in parent_item.menu_items
        assert parent_item.menu_down_image.get_size() == (width_before, height_before)


class _InputBoxOwner:
    """An InputBox's owner: its callbacks record the box's calls, with their typed arguments."""

    def __init__(self) -> None:
        """Nothing recorded."""
        self.submits: list[InputBox] = []
        self.confirms: list[tuple[KeyEvent, InputBox]] = []
        self.cancels: list[tuple[KeyEvent, InputBox]] = []

    def submitted(self, input_box: InputBox) -> None:
        """Record a submit."""
        self.submits.append(input_box)

    def confirmed(self, event: KeyEvent, input_box: InputBox) -> None:
        """Record a confirm."""
        self.confirms.append((event, input_box))

    def canceled(self, event: KeyEvent, input_box: InputBox) -> None:
        """Record a cancel."""
        self.cancels.append((event, input_box))


class _ParentWithTheOldHandlers(Sprite):
    """A parent with the handlers the box once looked up by name: none may be called."""

    def __init__(self) -> None:
        """At the origin, nothing recorded."""
        super().__init__(x=0, y=0, width=1, height=1)
        self.calls: list[str] = []

    def on_confirm_event(self, event: object, trigger: object) -> None:
        """Record a confirm."""
        del event, trigger
        self.calls.append('on_confirm_event')

    def on_cancel_event(self, event: object, trigger: object) -> None:
        """Record a cancel."""
        del event, trigger
        self.calls.append('on_cancel_event')

    def on_input_box_submit_event(self, control: object) -> None:
        """Record a submit."""
        del control
        self.calls.append('on_input_box_submit_event')


class _TabChangeParent:
    """A parent with the handler a tab control once looked up by name, recording its calls."""

    def __init__(self) -> None:
        """Nothing recorded."""
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def on_tab_change_event(self, tab: object) -> None:
        """Record a tab change."""
        self.calls.append(('on_tab_change_event', (tab,), {}))


class _RecordingMenuItem(MenuItem):
    """A real sub-menu item recording the mouse events its menu passes on to it."""

    def __init__(self, *, groups: pygame.sprite.LayeredDirty[Any]) -> None:
        """A small item, nothing recorded."""
        super().__init__(x=0, y=0, width=60, height=20, name='SubItem', groups=groups)
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    @override
    def on_left_mouse_button_up_event(self, event: MouseButtonEvent) -> None:
        """Record the button release."""
        self.calls.append(('on_left_mouse_button_up_event', (event,), {}))

    @override
    def on_mouse_motion_event(self, event: MouseMotionEvent) -> None:
        """Record the motion."""
        self.calls.append(('on_mouse_motion_event', (event,), {}))

    @override
    def on_mouse_enter_event(self, event: HashableEvent) -> None:
        """Record the pointer entering."""
        self.calls.append(('on_mouse_enter_event', (event,), {}))

    @override
    def on_mouse_exit_event(self, event: HashableEvent) -> None:
        """Record the pointer leaving."""
        self.calls.append(('on_mouse_exit_event', (event,), {}))


def _text_sprite(*, text='Hello', **keyword_arguments):
    """Build a TextSprite at the shared test position and size.

    Returns:
        TextSprite: The text sprite.
    """
    return TextSprite(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        text=text,
        groups=pygame.sprite.LayeredDirty(),
        **keyword_arguments,
    )


class TestTextSpritePropertyAccessors:
    """Test TextSprite property accessors and cursor blinking."""

    def test_text_sprite_x_setter(self):
        """Test TextSprite x property setter updates rect and dirty flag."""
        text_sprite = _text_sprite()
        text_sprite.x = 50
        assert text_sprite.x == 50
        assert text_sprite.rect.x == 50
        assert text_sprite.dirty == 2

    def test_text_sprite_y_setter(self):
        """Test TextSprite y property setter updates rect and dirty flag."""
        text_sprite = _text_sprite()
        text_sprite.y = 100
        assert text_sprite.y == 100
        assert text_sprite.rect.y == 100
        assert text_sprite.dirty == 2

    def test_text_sprite_text_setter_same_value_no_update(self):
        """Test TextSprite text setter does not re-render when the value is the same."""
        text_sprite = _text_sprite()
        image_before = text_sprite.image
        text_sprite.dirty = 0

        text_sprite.text = 'Hello'  # Same value

        # Rendering makes a new image; the same text keeps the old one and the dirty flag
        assert text_sprite.image is image_before
        assert text_sprite.dirty == 0

    def test_text_sprite_update_active_cursor_blink(self):
        """Test TextSprite update with active state toggles cursor."""
        text_sprite = _text_sprite()
        text_sprite.is_active = True
        text_sprite._cursor_timer = 29  # Just before blink threshold

        text_sprite.update()
        # After update, timer should have rolled over and cursor toggled
        assert text_sprite._cursor_timer == 0
        assert text_sprite._cursor_visible is False
        assert text_sprite.dirty == 2

    def test_text_sprite_active_draws_a_cursor_only_while_it_is_visible(self):
        """An active text sprite draws its cursor in the visible half of the blink only."""
        text_sprite = _text_sprite()
        text_sprite.is_active = True
        text_sprite._cursor_visible = False
        text_sprite.update_text('Hello')
        without_cursor = _lit_pixel_count(text_sprite.image)

        text_sprite._cursor_visible = True
        text_sprite.update_text('Hello')

        assert _lit_pixel_count(text_sprite.image) > without_cursor

    def test_text_sprite_update_inactive(self):
        """Test TextSprite update when not active sets dirty to 1 and draws no cursor."""
        text_sprite = _text_sprite()
        text_sprite.is_active = False
        text_pixels = _lit_pixel_count(text_sprite.image)

        text_sprite.update()

        assert text_sprite.dirty == 1
        assert _lit_pixel_count(text_sprite.image) == text_pixels

    def test_text_sprite_transparent_background(self):
        """Test TextSprite with transparent background (alpha=0) draws only its text."""
        text_sprite = _text_sprite(background_color=(0, 0, 0, 0))

        # The corner is transparent; the text is drawn opaque
        assert text_sprite.image.get_at((0, 0)).a == 0
        assert _lit_pixel_count(text_sprite.image) > 0

    @pytest.mark.draws_frames
    def test_text_sprite_on_mouse_motion_event(self, mocker):
        """Test TextSprite on_mouse_motion_event changes nothing (hover disabled)."""
        with running_widgets() as stage:
            text_sprite = stage.place(_stage_text_sprite(stage))
            stage.settle()
            drawn_pixels = _rgb_bytes(text_sprite.image)
            moved = mocker.spy(text_sprite, 'on_mouse_motion_event')

            stage.move_mouse((15, 25))

            assert moved.call_count == 1
            assert _rgb_bytes(text_sprite.image) == drawn_pixels

    def test_text_sprite_on_mouse_motion_event_does_not_mark_it(self):
        """A motion over a TextSprite does not mark it to redraw.

        Called by hand: a TextSprite marks itself every frame (its update), so on a running scene
        whether the motion marked it can't be seen. The handler's own contract.
        """
        text_sprite = _text_sprite()
        text_sprite.dirty = 0

        text_sprite.on_mouse_motion_event(_mouse_event(pygame.MOUSEMOTION, (15, 25)))

        assert text_sprite.dirty == 0

    def test_text_sprite_text_box_self_reference(self):
        """Test TextSprite text_box is self-referential for compatibility."""
        text_sprite = _text_sprite()
        assert text_sprite.text_box is text_sprite


class TestButtonSpriteExtended:
    """Extended coverage tests for ButtonSprite."""

    def test_button_x_property_setter(self):
        """Test ButtonSprite x property setter moves the button and its label."""
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TestBtn')
        button.x = 50
        assert button.x == 50
        assert button.rect.x == 50
        assert button.text.rect.x == 50
        assert button.dirty == 1

    def test_button_y_property_setter(self):
        """Test ButtonSprite y property setter moves the button and its label."""
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TestBtn')
        button.y = 80
        assert button.y == 80
        assert button.rect.y == 80
        assert button.text.rect.y == 80
        assert button.dirty == 1

    def test_button_update_nested_sprites(self):
        """Test ButtonSprite update_nested_sprites propagates dirty flag."""
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TestBtn')
        button.dirty = 2
        button.update_nested_sprites()
        assert button.text.dirty == 2

    def test_button_callbacks_initialized_to_empty_dict(self):
        """Test ButtonSprite callbacks attribute is initialized to an empty dict.

        The base Sprite class initializes callbacks as {} (empty dict).
        """
        button = ButtonSprite(x=10, y=20, width=100, height=40, name='TestBtn')
        assert button.callbacks == {}


def _stage_text_sprite(stage):
    """Make a TextSprite at the shared test position and size on a running stage.

    Returns:
        TextSprite: The text sprite.
    """
    return TextSprite(
        x=TEST_X, y=TEST_Y, width=TEST_WIDTH, height=TEST_HEIGHT, text='Hello', groups=stage.groups
    )


@contextlib.contextmanager
def _focused_input_box(*, text, on_confirm=None, on_cancel=None, on_submit=None):
    """Run an InputBox at (10, 20), 200 by 30, on the stage, with the focus.

    The box is given the focus by its owner's call (``activate``), as its owners do: a plain
    scene never activates a bare box on a click (``test_inputbox_on_mouse_up_activates``).

    Yields:
        tuple: The running stage and the box.
    """
    with running_widgets() as stage:
        inputbox = stage.place(
            InputBox(
                x=10,
                y=20,
                width=200,
                height=30,
                text=text,
                on_confirm=on_confirm,
                on_cancel=on_cancel,
                on_submit=on_submit,
                groups=stage.groups,
            )
        )
        inputbox.activate()
        yield stage, inputbox


class TestCheckboxSpriteCoverage:
    """Coverage tests for CheckboxSprite."""

    def test_checkbox_initialization(self):
        """Test CheckboxSprite initialization."""
        checkbox = CheckboxSprite(x=10, y=20, width=20, height=20, name='TestCheck')
        assert checkbox.checked is False
        assert checkbox.color == (128, 128, 128)

    @pytest.mark.draws_frames
    def test_checkbox_toggle_on_click(self):
        """Test CheckboxSprite toggles checked state on left mouse button up, and is redrawn."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert checkbox.checked is False

            stage.click((20, 30))

            assert checkbox.checked is True
            assert _rgb_at(checkbox.image, (10, 10)) == checkbox.color

            stage.click((20, 30))

            assert checkbox.checked is False

    def test_checkbox_update_unchecked(self):
        """Test an unchecked CheckboxSprite draws a grey border around a black inside."""
        checkbox = CheckboxSprite(x=10, y=20, width=20, height=20, name='TestCheck')
        checkbox.image.fill((255, 255, 255))
        checkbox.checked = False

        checkbox.update()

        assert _rgb_at(checkbox.image, (0, 0)) == checkbox.color
        assert _rgb_at(checkbox.image, (19, 19)) == checkbox.color
        assert _pixel_count_of(checkbox.image, (0, 0, 0), (1, 1, 18, 18)) == 18 * 18

    def test_checkbox_update_checked(self):
        """Test a checked CheckboxSprite draws an X corner to corner inside its border."""
        checkbox = CheckboxSprite(x=10, y=20, width=20, height=20, name='TestCheck')
        checkbox.update()
        checkbox.checked = True

        checkbox.update()

        assert _rgb_at(checkbox.image, (0, 0)) == checkbox.color
        for diagonal_point in [(5, 5), (14, 14), (5, 14), (14, 5)]:
            assert _rgb_at(checkbox.image, diagonal_point) == checkbox.color
        # Off the diagonals the inside stays black
        assert _rgb_at(checkbox.image, (10, 3)) == (0, 0, 0)

    @pytest.mark.draws_frames
    def test_checkbox_left_mouse_down_does_nothing(self, mocker):
        """Test CheckboxSprite on_left_mouse_button_down_event is a no-op."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            stage.settle()
            initial_checked = checkbox.checked
            pressed = mocker.spy(checkbox, 'on_left_mouse_button_down_event')

            # A checkbox marked to redraw is drawn over this fill: unmarked, the screen keeps it
            _fill_the_screen_under(checkbox)

            stage.mouse_down((20, 30))

            assert pressed.call_count == 1
            assert checkbox.checked == initial_checked
            assert checkbox.background_color == checkbox.inactive_color
            assert stage.screen_rgb(_inside(checkbox)) == PLACEHOLDER_FILL
            stage.mouse_up((20, 30))


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxCoverage:
    """Coverage tests for InputBox."""

    def test_inputbox_initialization(self):
        """Test InputBox initialization renders its text in its colour."""
        inputbox = InputBox(x=10, y=20, width=200, height=30, text='initial')
        assert inputbox.text == 'initial'
        assert inputbox.is_active is False
        assert inputbox.rect == pygame.Rect(10, 20, 200, 30)
        assert inputbox.image.get_size() == (200, 30)
        assert _lit_pixel_count(inputbox.text_image) > 0

    def test_inputbox_activate_deactivate(self):
        """Test InputBox activate and deactivate methods."""
        inputbox = InputBox(x=10, y=20, width=200, height=30)
        inputbox.activate()
        assert inputbox.is_active is True
        assert inputbox.dirty == 2

        inputbox.deactivate()
        assert inputbox.is_active is False
        assert inputbox.dirty == 0

    def test_inputbox_render(self):
        """Test InputBox render redraws its text image from the current text, in white."""
        inputbox = InputBox(x=10, y=20, width=200, height=30, text='')
        inputbox.text = 'hello'

        inputbox.render()

        assert inputbox.text_image.get_width() == inputbox.font.size('hello')[0]
        assert _pixel_count_of(inputbox.text_image, (255, 255, 255)) > 0

    def test_inputbox_on_mouse_up_activates(self):
        """Test InputBox on_mouse_up_event activates the input box.

        Called by hand: no dispatcher calls ``on_mouse_up_event`` (the scene hands a sprite
        ``on_mouse_button_up_event`` and the left-button handlers), so a click on a bare box in
        a plain scene never activates it; its owner calls this (or ``activate``) itself. The
        handler's own contract.
        """
        inputbox = InputBox(x=10, y=20, width=200, height=30)
        inputbox.on_mouse_up_event(_mouse_event(pygame.MOUSEBUTTONUP, (20, 30)))
        assert inputbox.is_active is True

    def test_inputbox_key_up_tab_deactivates(self):
        """Test InputBox on_key_up_event with Tab key deactivates and turns on key repeat.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        inputbox = InputBox(x=10, y=20, width=200, height=30)
        inputbox.activate()
        inputbox.on_key_up_event(_key_up(key=pygame.K_TAB))
        assert inputbox.is_active is False
        # The box's 200 ms repeat ended with its focus: the game's (here off) is back
        assert pygame.key.get_repeat() == (0, 0)

    def test_inputbox_key_up_escape_deactivates(self):
        """Test InputBox on_key_up_event with Escape key deactivates.

        Called by hand: a plain scene never hands a focused sprite its key releases (see
        ``test_inputbox_key_up_tab_deactivates``). The handler's own contract.
        """
        inputbox = InputBox(x=10, y=20, width=200, height=30)
        inputbox.activate()
        inputbox.on_key_up_event(_key_up(key=pygame.K_ESCAPE))
        assert inputbox.is_active is False

    @pytest.mark.draws_frames
    def test_inputbox_key_down_backspace(self):
        """Test InputBox on_key_down_event with backspace removes character."""
        with _focused_input_box(text='hello') as (stage, inputbox):
            stage.type_key(pygame.K_BACKSPACE)

            assert inputbox.text == 'hell'
            assert inputbox.text_image.get_width() == inputbox.font.size('hell')[0]

    @pytest.mark.draws_frames
    def test_inputbox_key_down_unicode_input(self):
        """Test InputBox on_key_down_event with unicode character input."""
        with _focused_input_box(text='') as (stage, inputbox):
            stage.type_key(pygame.K_a, unicode='a')

            assert inputbox.text == 'a'
            assert inputbox.text_image.get_width() == inputbox.font.size('a')[0]

    @pytest.mark.draws_frames
    def test_inputbox_key_down_return_triggers_confirm(self):
        """Test InputBox on_key_down_event with Return calls on_confirm."""
        owner = _InputBoxOwner()
        with _focused_input_box(text='test', on_confirm=owner.confirmed) as (stage, inputbox):
            stage.type_key(pygame.K_RETURN, unicode='\r')

            assert [(event.key, box) for event, box in owner.confirms] == [
                (pygame.K_RETURN, inputbox)
            ]
            assert inputbox.text == 'test'

    @pytest.mark.draws_frames
    def test_inputbox_key_down_colon_via_shift_semicolon(self):
        """Test InputBox on_key_down_event with Shift+semicolon produces colon."""
        with _focused_input_box(text='') as (stage, inputbox):
            stage.type_key(pygame.K_SEMICOLON, modifiers=pygame.KMOD_SHIFT)

            assert inputbox.text == ':'

    def test_inputbox_on_input_box_submit_no_callback(self):
        """Test InputBox submit event with no on_submit changes nothing."""
        inputbox = InputBox(x=10, y=20, width=200, height=30, text='test')
        inputbox.on_input_box_submit_event(_key_down(key=pygame.K_RETURN, unicode='\r'))
        assert inputbox.text == 'test'

    def test_inputbox_on_input_box_submit_with_a_callback(self):
        """Test InputBox submit event passes the input box to on_submit."""
        owner = _InputBoxOwner()
        inputbox = InputBox(
            x=10, y=20, width=200, height=30, text='test', on_submit=owner.submitted
        )
        inputbox.on_input_box_submit_event(_key_down(key=pygame.K_RETURN, unicode='\r'))
        assert owner.submits == [inputbox]

    def test_inputbox_update(self):
        """Test InputBox update draws its text inside a border in its colour."""
        inputbox = InputBox(x=10, y=20, width=200, height=30, text='hello')
        inputbox.image.fill(PLACEHOLDER_FILL)

        inputbox.update()

        assert _rgb_at(inputbox.image, (0, 0)) == inputbox.color
        assert _rgb_at(inputbox.image, (199, 29)) == inputbox.color
        assert _rgb_at(inputbox.image, (1, 1)) == (0, 0, 0)
        assert _pixel_count_of(inputbox.image, PLACEHOLDER_FILL) == 0
        # The text, drawn at (4, 4), lights pixels inside the border
        assert _lit_pixel_count(inputbox.image, (2, 2, 196, 26)) > 0

    def test_the_text_is_centered_vertically_in_a_short_box(self):
        """Gap: the box drew its text 4 px down whatever its height.

        The text-input demo's 20 px box had its text on the bottom edge. Capitals with no
        descenders: their top and bottom margins inside the border must be about equal.
        """
        inputbox = InputBox(x=0, y=0, width=200, height=20, text='HEH')

        inputbox.update()

        lit_rows = [y for y in range(1, 19) if _lit_pixel_count(inputbox.image, (2, y, 196, 1)) > 0]
        top_margin = lit_rows[0] - 1
        bottom_margin = 18 - lit_rows[-1]
        assert abs(top_margin - bottom_margin) <= 2
        assert bottom_margin >= 2

    def test_the_cursor_follows_the_text(self):
        """The cursor sits right after the text, on the text's own line."""
        inputbox = InputBox(x=0, y=0, width=200, height=20, text='HEH')
        inputbox.is_active = True
        advance_frame_clock(seconds=1.7)

        inputbox.update()

        text_top = (20 - inputbox.font.get_height()) // 2
        assert inputbox.cursor_rect.topleft == (4, text_top)

    def test_inputbox_text_is_white_before_and_after_a_render(self):
        """The first text is drawn white, as render() redraws it (BUGS.md #178 item 30)."""
        inputbox = InputBox(x=10, y=20, width=200, height=30, text='hello')
        first_text_colors = {
            inputbox.text_image.get_at((x, y))[:3]
            for x in range(inputbox.text_image.get_width())
            for y in range(inputbox.text_image.get_height())
            if inputbox.text_image.get_at((x, y))[3] == 255
        }

        inputbox.render()

        assert first_text_colors == {(255, 255, 255)}
        assert pygame.image.tobytes(inputbox.text_image, 'RGBA') == pygame.image.tobytes(
            InputBox(x=10, y=20, width=200, height=30, text='hello').text_image, 'RGBA'
        )


class TestTextBoxSpriteCoverage:
    """Coverage tests for TextBoxSprite."""

    def test_textbox_update_nested_sprites(self):
        """Test TextBoxSprite update_nested_sprites propagates dirty flag."""
        textbox = TextBoxSprite(x=10, y=20, width=200, height=30, name='TestTB')
        textbox.dirty = 2
        textbox.update_nested_sprites()
        assert textbox.text_box.dirty == 2

    def test_textbox_update_with_border(self):
        """Test TextBoxSprite update draws a grey border border_width pixels wide."""
        textbox = TextBoxSprite(x=10, y=20, width=200, height=30, name='TestTB')
        textbox.border_width = 2
        textbox.image.fill(PLACEHOLDER_FILL)

        textbox.update()

        for border_point in [(0, 0), (1, 1), (199, 29), (198, 28)]:
            assert _rgb_at(textbox.image, border_point) == (128, 128, 128)
        assert _rgb_at(textbox.image, (2, 2)) != (128, 128, 128)

    def test_text_box_at_the_origin_shows_its_text(self):
        """A TextBoxSprite at (0, 0) draws its text sprite's text on its own image."""
        textbox = TextBoxSprite(x=0, y=0, width=200, height=30, name='TestTB')
        textbox.text_box.text = 'Hello'
        textbox.image.fill(PLACEHOLDER_FILL)

        textbox.update()

        assert _lit_pixel_count(textbox.image, (1, 1, 198, 28)) > 0

    def test_text_box_away_from_the_origin_shows_its_text(self):
        """A TextBoxSprite at (10, 20) draws its text sprite's text on its own image."""
        textbox = TextBoxSprite(x=10, y=20, width=200, height=30, name='TestTB')
        textbox.text_box.text = 'Hello'
        textbox.image.fill(PLACEHOLDER_FILL)

        textbox.update()

        assert _lit_pixel_count(textbox.image, (1, 1, 198, 28)) > 0
        assert _pixel_count_of(textbox.image, PLACEHOLDER_FILL) == 0


class TestColorWellSpriteCoverage:
    """Coverage tests for ColorWellSprite."""

    def test_color_well_rgba_setter(self):
        """Test ColorWellSprite active_color setter with 4-tuple RGBA."""
        color_well = ColorWellSprite(x=10, y=20, width=100, height=60, name='TestCW')
        color_well.active_color = (10, 20, 30, 40)
        assert color_well.red == 10
        assert color_well.green == 20
        assert color_well.blue == 30
        assert color_well.alpha == 40

    def test_color_well_rgb_setter_defaults_alpha(self):
        """Test ColorWellSprite active_color setter with 3-tuple defaults alpha to 255."""
        color_well = ColorWellSprite(x=10, y=20, width=100, height=60, name='TestCW')
        color_well.active_color = (10, 20, 30)
        assert color_well.alpha == 255

    def test_color_well_update(self):
        """Test ColorWellSprite update draws a border and the colour over the checkerboard."""
        color_well = ColorWellSprite(x=10, y=20, width=100, height=60, name='TestCW')
        color_well.active_color = (255, 0, 0, 100)

        color_well.update()

        assert _rgb_at(color_well.image, (0, 0)) == (128, 128, 255)
        assert _rgb_at(color_well.image, (99, 59)) == (128, 128, 255)
        # A translucent colour blends over the checks: opaque, between the colour and a check
        drawn = tuple(color_well.image.get_at((50, 30)))
        assert drawn[3] == 255
        assert drawn[:3] != (255, 0, 0)
        assert drawn[0] > drawn[1]

    def test_color_well_update_nested_sprites(self):
        """Test ColorWellSprite update_nested_sprites is a no-op."""
        color_well = ColorWellSprite(x=10, y=20, width=100, height=60, name='TestCW')
        color_well.dirty = 0
        drawn_pixels = _rgb_bytes(color_well.image)

        color_well.update_nested_sprites()

        assert color_well.dirty == 0
        assert _rgb_bytes(color_well.image) == drawn_pixels


def _input_dialog(**keyword_arguments):
    """Build a 400x200 InputDialog at (100, 100).

    Returns:
        InputDialog: The dialog.
    """
    return InputDialog(
        x=100,
        y=100,
        width=400,
        height=200,
        name='TestDialog',
        groups=pygame.sprite.LayeredDirty(),
        **keyword_arguments,
    )


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputDialogCoverage:
    """Coverage tests for InputDialog widget."""

    def test_input_dialog_initialization(self):
        """Test InputDialog lays out its text, input box and buttons inside itself."""
        dialog = _input_dialog(dialog_text='Enter value:', confirm_text='OK', cancel_text='Cancel')

        assert dialog.dialog_text_sprite.rect.topleft == (120, 120)
        assert dialog.input_box.rect == pygame.Rect(120, 190, 360, 20)
        assert dialog.cancel_button.rect.topleft == (405, 260)
        assert dialog.confirm_button.rect.topleft == (320, 260)
        # The owning scene's setup() gives it the focus, not the constructor
        assert dialog.input_box.is_active is False
        for child in [
            dialog.dialog_text_sprite,
            dialog.input_box,
            dialog.cancel_button,
            dialog.confirm_button,
        ]:
            assert dialog.rect.contains(child.rect)

    def test_input_dialog_custom_text(self):
        """Test InputDialog with custom dialog text (and no groups: it makes its own)."""
        dialog = InputDialog(
            x=100,
            y=100,
            width=400,
            height=200,
            name='TestDialog',
            dialog_text='Custom prompt',
            confirm_text='Save',
            cancel_text='Abort',
        )
        assert dialog.dialog_text_sprite.text_box.text == 'Custom prompt'
        assert dialog.confirm_button.name == 'Save'
        assert dialog.cancel_button.name == 'Abort'
        assert dialog.confirm_button.text.text == 'Save'
        assert dialog.cancel_button.text.text == 'Abort'

    def test_input_dialog_update_draws_its_border_and_buttons(self):
        """InputDialog.update draws its grey border and each button's border where it sits."""
        dialog = _input_dialog()
        dialog.image.fill(PLACEHOLDER_FILL)

        dialog.update()

        assert _rgb_at(dialog.image, (0, 0)) == (128, 128, 128)
        assert _rgb_at(dialog.image, (399, 199)) == (128, 128, 128)
        for button in [dialog.cancel_button, dialog.confirm_button]:
            button_corner = (button.rect.x - dialog.rect.x, button.rect.y - dialog.rect.y)
            assert _rgb_at(dialog.image, button_corner) == button.border_color
        # The input box's border is drawn where the input box sits
        input_box_corner = (
            dialog.input_box.rect.x - dialog.rect.x,
            dialog.input_box.rect.y - dialog.rect.y,
        )
        dialog.input_box.update()
        dialog.update()
        assert _rgb_at(dialog.image, input_box_corner) == dialog.input_box.color
        assert _pixel_count_of(dialog.image, PLACEHOLDER_FILL) == 0


def _slider(*, name='TestSlider', owner=None, width=200, height=10):
    """Build a slider at (10, 20), given its owner's callbacks.

    Returns:
        SliderSprite: The slider.
    """
    return SliderSprite(
        x=10,
        y=20,
        width=width,
        height=height,
        name=name,
        groups=pygame.sprite.LayeredDirty(),
        on_change=None if owner is None else owner.changed,
        get_input_format=None if owner is None else owner.current_input_format,
    )


def _return_key():
    """Build the Enter key event that commits slider text.

    Returns:
        HashableEvent: The event.
    """
    return _key_down(key=pygame.K_RETURN, unicode='\r')


class TestSliderSpriteCoverage:
    """Additional coverage tests for SliderSprite."""

    def test_slider_update_method(self):
        """Test a dirty SliderSprite's update redraws its grey gradient."""
        slider = _slider()
        slider.image.fill(PLACEHOLDER_FILL)
        slider.dirty = 2

        slider.update()

        assert _rgb_at(slider.image, (0, 5)) == (0, 0, 0)
        right_end_intensity = int((199 / 200) * 255)
        assert _rgb_at(slider.image, (199, 5)) == (right_end_intensity,) * 3
        assert _pixel_count_of(slider.image, PLACEHOLDER_FILL) == 0

    def test_slider_update_while_clean_keeps_its_image(self):
        """A clean SliderSprite's update leaves its gradient alone."""
        slider = _slider()
        slider.image.fill(PLACEHOLDER_FILL)
        slider.dirty = 0

        slider.update()

        assert _rgb_at(slider.image, (199, 5)) == PLACEHOLDER_FILL

    def test_slider_restore_original_value(self):
        """Test SliderSprite _restore_original_value restores text."""
        slider = _slider()
        slider.value = 100
        slider.original_value = 100
        slider.text_sprite.is_active = True
        slider.text_sprite.text = '200'
        slider._restore_original_value()
        assert slider.text_sprite.text == '100'
        assert slider.text_sprite.is_active is False

    def test_slider_commit_text_empty(self):
        """Test SliderSprite commit_text with empty text restores."""
        slider = _slider()
        slider.value = 50
        slider.original_value = 50
        slider.text_sprite.text = '  '
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider.text_sprite.text == '50'

    def test_slider_commit_text_hex_value(self):
        """Test SliderSprite commit_text with hex input."""
        slider = _slider()
        slider.text_sprite.text = 'ff'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider.value == 255
        assert slider.slider_knob.rect.x == slider.max_x

    def test_slider_handle_text_character_max_length(self):
        """Test SliderSprite _handle_text_character_input respects max length."""
        slider = _slider()
        slider.text_sprite.text = '12'
        slider.text_sprite.is_active = True
        slider._handle_text_character_input(_key_down(key=pygame.K_3, unicode='3'))
        assert slider.text_sprite.text == '123'

        # Try adding a 4th character - should be truncated to 3
        slider._handle_text_character_input(_key_down(key=pygame.K_4, unicode='4'))
        assert slider.text_sprite.text == '123'

    def test_slider_commit_text_out_of_range_restores(self):
        """Test SliderSprite commit_text with out-of-range value restores."""
        slider = _slider()
        slider.value = 50
        slider.original_value = 50
        slider.text_sprite.text = '999'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider.text_sprite.text == '50'
        assert slider.value == 50

    def test_slider_commit_text_invalid_value_restores(self):
        """Test SliderSprite commit_text with invalid input restores."""
        slider = _slider()
        slider.value = 50
        slider.original_value = 50
        slider.text_sprite.text = 'xyz'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider.text_sprite.text == '50'
        assert slider.value == 50

    def test_slider_handle_text_character_backspace(self):
        """Test SliderSprite _handle_text_character_input handles backspace."""
        slider = _slider()
        slider.text_sprite.text = '12'
        slider._handle_text_character_input(_key_down(key=pygame.K_BACKSPACE))
        assert slider.text_sprite.text == '1'

    def test_slider_commit_text_with_hex_format(self):
        """Test SliderSprite commit_text uses hex format when its owner asks for it."""
        owner = _SliderOwner(input_format=HEX_INPUT_FORMAT)
        slider = _slider(name='R', owner=owner)
        # On the hex tab digits without a-f are hex too (BUGS.md #110 item 3)
        slider.text_sprite.text = '80'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider.value == 128
        assert slider.text_sprite.text == '80'
        assert owner.changes == [('R', 128)]


def _multiline_text_box(*, x=100, y=100, width=300, height=200, text=''):
    """Build a MultiLineTextBox in its own real sprite group, with its text set.

    The text is set after construction, as the editor does, so it is wrapped and scrolled.

    Returns:
        MultiLineTextBox: The text box.
    """
    text_box = MultiLineTextBox(
        x=x, y=y, width=width, height=height, groups=pygame.sprite.LayeredDirty()
    )
    text_box.text = text
    return text_box


class _UnavailableClipboard:
    """A clipboard that cannot be used (a machine without a clipboard program)."""

    def copy(self, text):
        """Fail as pyperclip's clipboard does without a clipboard program.

        Raises:
            ClipboardUnavailableError: Always.
        """
        raise ClipboardUnavailableError(text)

    def paste(self):
        """Fail as pyperclip's clipboard does without a clipboard program.

        Raises:
            ClipboardUnavailableError: Always.
        """
        raise ClipboardUnavailableError


class TestMultiLineTextBoxClipboard:
    """Test MultiLineTextBox clipboard operations (copy, paste, cut).

    Every test has an in-process clipboard (tests/harness.py): none may read or write the
    machine's clipboard.
    """

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(x=10, y=10, width=300, height=200, text='Hello World')

    @pytest.fixture
    def clipboard(self, in_process_clipboard):
        """Return the test's clipboard.

        Returns:
            InProcessClipboard: The clipboard the text box uses.
        """
        return in_process_clipboard

    def test_handle_copy_full_text(self, text_box, clipboard):
        """Test _handle_copy copies full text when no selection."""
        text_box.selection_start = None
        text_box.selection_end = None
        text_box._handle_copy()
        assert clipboard.text == 'Hello World'
        assert text_box._original_text == 'Hello World'

    def test_handle_copy_selected_text(self, text_box, clipboard):
        """Test _handle_copy copies selected text."""
        text_box.selection_start = 0
        text_box.selection_end = 5
        text_box._handle_copy()
        assert clipboard.text == 'Hello'

    def test_handle_paste_inserts_text(self, text_box, clipboard):
        """Test _handle_paste inserts clipboard text at cursor."""
        clipboard.text = 'pasted'
        text_box.cursor_pos = 5
        text_box._handle_paste()
        assert text_box._original_text == 'Hellopasted World'

    def test_handle_paste_leaves_the_cursor_after_the_pasted_text(self, text_box, clipboard):
        """Pasting 'pasted' at position 5 leaves the cursor at 11, right after it."""
        clipboard.text = 'pasted'
        text_box.cursor_pos = 5

        text_box._handle_paste()

        assert text_box.cursor_pos == len('Hellopasted')

    def test_handle_paste_no_clipboard(self, text_box, clipboard):
        """Test _handle_paste handles empty clipboard."""
        clipboard.text = ''
        original_text = text_box._original_text
        text_box._handle_paste()
        assert text_box._original_text == original_text

    def test_handle_cut_full_text(self, text_box, clipboard):
        """Test _handle_cut cuts all text when no selection."""
        text_box.selection_start = None
        text_box.selection_end = None
        text_box._handle_cut()
        assert clipboard.text == 'Hello World'
        assert not text_box._original_text
        assert text_box.cursor_pos == 0

    def test_handle_cut_selected_text(self, text_box, clipboard):
        """Test _handle_cut cuts selected text."""
        text_box.selection_start = 0
        text_box.selection_end = 5
        text_box._handle_cut()
        assert clipboard.text == 'Hello'
        assert text_box._original_text == ' World'
        assert text_box.selection_start is None
        assert text_box.selection_end is None

    @pytest.mark.parametrize(
        'operation',
        [
            pytest.param(
                'copy', marks=pytest.mark.expected_log('ERROR', 'game.ui', 'Error copying text')
            ),
            pytest.param(
                'paste', marks=pytest.mark.expected_log('ERROR', 'game.ui', 'Error pasting text')
            ),
            pytest.param(
                'cut', marks=pytest.mark.expected_log('ERROR', 'game.ui', 'Error cutting text')
            ),
        ],
    )
    def test_an_unavailable_clipboard_keeps_the_text(self, text_box, operation):
        """No clipboard program (headless Linux without xclip/xsel/wl-clipboard): no crash."""
        install_clipboard(clipboard=_UnavailableClipboard())
        text_box.selection_start = 0
        text_box.selection_end = 5
        original_text = text_box._original_text

        getattr(text_box, f'_handle_{operation}')()

        assert text_box._original_text == original_text

    def test_copy_and_paste_round_trip_through_the_clipboard(self, text_box, clipboard):
        """Copy, then paste, through a clipboard (an in-memory one: never the machine's)."""
        clipboard.text = 'what was there before'
        text_box.text = 'Round trip'
        text_box.selection_start = 0
        text_box.selection_end = len('Round')
        text_box._handle_copy()
        text_box.text = ''
        text_box.cursor_pos = 0
        text_box.selection_start = None
        text_box.selection_end = None

        text_box._handle_paste()

        assert text_box._original_text == 'Round'


class TestMultiLineTextBoxClipboardKeys:
    """Test the Ctrl key shortcuts MultiLineTextBox dispatches to clipboard operations.

    Every test has an in-process clipboard (tests/harness.py): none may read or write the
    machine's clipboard.
    """

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(x=10, y=10, width=300, height=200, text='Hello World')

    @pytest.fixture
    def clipboard(self, in_process_clipboard):
        """Return the test's clipboard.

        Returns:
            InProcessClipboard: The clipboard the text box uses.
        """
        return in_process_clipboard

    def test_clipboard_operation_copy_key(self, text_box, clipboard):
        """Test _handle_clipboard_operation dispatches Ctrl+C to copy."""
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_c, unicode='c'), is_ctrl=True
        )
        assert result is True
        assert clipboard.text == 'Hello World'

    def test_clipboard_operation_paste_key(self, text_box, clipboard):
        """Test _handle_clipboard_operation dispatches Ctrl+V to paste."""
        clipboard.text = '!'
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_v, unicode='v'), is_ctrl=True
        )
        assert result is True
        assert text_box._original_text == 'Hello World!'

    def test_clipboard_operation_cut_key(self, text_box, clipboard):
        """Test _handle_clipboard_operation dispatches Ctrl+X to cut."""
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_x, unicode='x'), is_ctrl=True
        )
        assert result is True
        assert clipboard.text == 'Hello World'
        assert not text_box._original_text

    def test_clipboard_operation_select_all(self, text_box):
        """Test _handle_clipboard_operation handles Ctrl+A select all."""
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_a, unicode='a'), is_ctrl=True
        )
        assert result is True
        assert text_box.selection_start == 0
        assert text_box.selection_end == len(text_box._original_text)
        assert text_box.cursor_pos == len(text_box._original_text)

    def test_clipboard_operation_not_ctrl(self, text_box, clipboard):
        """Test _handle_clipboard_operation returns False when not ctrl."""
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_c, unicode='c'), is_ctrl=False
        )
        assert result is False
        assert not clipboard.text

    def test_clipboard_operation_unknown_key_returns_false(self, text_box):
        """Test _handle_clipboard_operation returns False for unknown ctrl key."""
        result = text_box._handle_clipboard_operation(
            _key_down(key=pygame.K_z, unicode='z'), is_ctrl=True
        )
        assert result is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxDeactivation:
    """Test MultiLineTextBox activation and deactivation."""

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(text='Test content')

    def test_deactivate_method_sets_active_false(self, text_box):
        """Test deactivate method sets active to False and stops key repeat."""
        text_box.activate()
        text_box.deactivate()
        assert text_box.is_active is False
        assert pygame.key.get_repeat() == (0, 0)

    @pytest.mark.draws_frames
    def test_mouse_down_inside_activates(self):
        """Clicking inside activates the text box and restarts its blink on the frame clock."""
        with running_widgets() as stage:
            text_box = _stage_text_box(stage, text='Test content')
            advance_frame_clock(seconds=1.25)

            # Inside the text box (rect starts at 100, 100 with 300x200)
            stage.mouse_down((150, 150))

            assert text_box.is_active is True
            # The blink restarts at the press's frame: on the frame clock, past the 1.25 s
            assert text_box.cursor_blink_time == clock.frame_clock_milliseconds()
            assert text_box.cursor_blink_time >= 1250
            # Held keys repeat after 500 ms, every 50 ms, while editing
            assert pygame.key.get_repeat() == (500, 50)
            stage.mouse_up((150, 150))

    @pytest.mark.draws_frames
    def test_key_down_escape_deactivates(self):
        """Test pressing Escape deactivates the text box."""
        with running_widgets() as stage:
            text_box = _stage_text_box(stage, text='Test content')
            text_box.activate()

            stage.type_key(pygame.K_ESCAPE, unicode='\x1b')

            assert text_box.is_active is False
            assert text_box.dirty == 2
            assert pygame.key.get_repeat() == (0, 0)

    def test_activate_method(self, text_box):
        """Test activate method enables text input with key repeat."""
        text_box.is_active = False
        text_box.activate()
        assert text_box.is_active is True
        assert pygame.key.get_repeat()[0] == 200

    def test_deactivate_method(self, text_box):
        """Test deactivate method disables text input."""
        text_box.is_active = True
        text_box.deactivate()
        assert text_box.is_active is False


def _stage_text_box(stage, *, text):
    """Make a 300x200 MultiLineTextBox at (100, 100) on a running stage, with its text set.

    Returns:
        MultiLineTextBox: The text box, drawn in a frame.
    """
    text_box = MultiLineTextBox(x=100, y=100, width=300, height=200, groups=stage.groups)
    text_box.text = text
    return stage.place(text_box)


def _stage_scrollable_text_box(stage):
    """Make the 50-line text box on a running stage, scrolled to the top, its scrollbar shown.

    Returns:
        MultiLineTextBox: The text box.
    """
    text_box = _stage_text_box(stage, text='\n'.join(f'Line {index}' for index in range(50)))
    text_box.scroll_offset = 0
    text_box.scrollbar.update(50, text_box.visible_lines, 0)
    stage.run_frame()
    assert text_box.scrollbar.is_visible
    return text_box


def _scrollable_text_box():
    """Build a 300x200 MultiLineTextBox at (100, 100) holding 50 lines, scrolled to the top.

    Returns:
        MultiLineTextBox: The text box, whose scrollbar is visible.
    """
    text_box = _multiline_text_box(text='\n'.join(f'Line {index}' for index in range(50)))
    text_box.scroll_offset = 0
    text_box.scrollbar.update(50, text_box.visible_lines, 0)
    assert text_box.scrollbar.is_visible
    return text_box


def _scrollbar_thumb_center_on_screen(text_box):
    """Return the screen position of the centre of a text box's scrollbar thumb.

    Returns:
        tuple: The (x, y) position.
    """
    thumb_center = text_box.scrollbar.get_thumb_rect().center
    return (thumb_center[0] + text_box.rect.x, thumb_center[1] + text_box.rect.y)


class TestMultiLineTextBoxScrollbar:
    """Test MultiLineTextBox scrollbar mouse events."""

    @pytest.mark.draws_frames
    def test_left_mouse_button_up_scrollbar_handled(self):
        """A drag of the scrollbar thumb, then the release, scroll the text box with it."""
        with running_widgets() as stage:
            text_box = _stage_scrollable_text_box(stage)
            thumb_center = _scrollbar_thumb_center_on_screen(text_box)
            below = (thumb_center[0], thumb_center[1] + 60)
            stage.move_mouse(thumb_center)
            stage.mouse_down(thumb_center)
            assert text_box.scrollbar.is_dragging is True
            stage.move_mouse(below, buttons=(1, 0, 0))

            stage.mouse_up(below)

            assert text_box.scrollbar.is_dragging is False
            assert text_box.scroll_offset > 0
            assert text_box.scroll_offset == int(text_box.scrollbar.scroll_offset)
            assert text_box.dirty == 2

    @pytest.mark.draws_frames
    def test_left_mouse_button_up_scrollbar_not_handled(self, mocker):
        """A release with no scrollbar drag leaves the scroll offset alone."""
        with running_widgets() as stage:
            text_box = _stage_scrollable_text_box(stage)
            original_offset = text_box.scroll_offset
            released = mocker.spy(text_box, 'on_left_mouse_button_up_event')

            stage.click((150, 150))

            assert released.call_count == 1
            assert text_box.scroll_offset == original_offset


class TestMultiLineTextBoxMouseMotion:
    """Test MultiLineTextBox mouse motion event handling."""

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(text='Hello')

    @pytest.mark.draws_frames
    def test_mouse_motion_scrollbar_handled(self):
        """Dragging the scrollbar thumb scrolls the text box as the mouse moves."""
        with running_widgets() as stage:
            text_box = _stage_scrollable_text_box(stage)
            thumb_center = _scrollbar_thumb_center_on_screen(text_box)
            below = (thumb_center[0], thumb_center[1] + 60)
            stage.move_mouse(thumb_center)
            stage.mouse_down(thumb_center)
            assert text_box.scroll_offset == 0

            stage.move_mouse(below, buttons=(1, 0, 0))

            assert text_box.scroll_offset > 0
            assert text_box.scroll_offset == int(text_box.scrollbar.scroll_offset)
            stage.mouse_up(below)

    @pytest.mark.draws_frames
    def test_mouse_motion_hover_inside(self):
        """Test mouse motion sets hover state when inside, which the frame draws."""
        with running_widgets() as stage:
            text_box = _stage_text_box(stage, text='Hello')
            assert text_box.is_hovered is False

            stage.move_mouse((150, 150))

            assert text_box.is_hovered is True
            assert _rgb_at(text_box.image, (0, 0)) == (100, 150, 255)

    def test_mouse_motion_hover_clears_on_deactivate(self, text_box):
        """Test hover state can be cleared by setting is_hovered directly."""
        text_box.is_hovered = True
        assert text_box.is_hovered is True
        text_box.is_hovered = False
        assert text_box.is_hovered is False


class TestMultiLineTextBoxKeyHandling:
    """Test MultiLineTextBox key handling."""

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        text_box = _multiline_text_box(text='Hello World')
        text_box.is_active = True
        return text_box

    @pytest.fixture
    def editing(self):
        """The text box on a running stage, with the focus (its owner's ``activate``).

        Yields:
            tuple: The running stage and the box.
        """
        with running_widgets() as stage:
            text_box = _stage_text_box(stage, text='Hello World')
            text_box.activate()
            yield stage, text_box

    def test_key_down_inactive_returns(self, text_box):
        """Test key_down_event changes nothing when not active.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        text_box.is_active = False
        text_box.on_key_down_event(_key_down(key=pygame.K_a, unicode='a'))
        assert text_box._original_text == 'Hello World'

    @pytest.mark.draws_frames
    def test_key_down_typed_character_is_inserted_at_the_cursor(self, editing):
        """A typed character goes in at the cursor, and the cursor moves past it."""
        stage, text_box = editing
        text_box.cursor_pos = 5
        stage.type_key(pygame.K_COMMA, unicode=',')
        assert text_box._original_text == 'Hello, World'
        assert text_box.cursor_pos == 6

    @pytest.mark.draws_frames
    def test_key_down_ctrl_d_clears_text(self, editing, mocker):
        """Test Ctrl+D clears text contents."""
        stage, text_box = editing
        hold_modifiers(mocker, modifiers=pygame.KMOD_CTRL)
        stage.type_key(pygame.K_d, unicode='d', modifiers=pygame.KMOD_CTRL)
        assert not text_box._original_text
        assert text_box.cursor_pos == 0

    @pytest.mark.draws_frames
    def test_key_down_shift_arrow_extends_selection(self, editing, mocker):
        """Test Shift+Arrow extends text selection."""
        stage, text_box = editing
        hold_modifiers(mocker, modifiers=pygame.KMOD_LSHIFT)
        text_box.cursor_pos = 5
        stage.type_key(pygame.K_RIGHT, modifiers=pygame.KMOD_LSHIFT)
        assert text_box.selection_start == 5
        assert text_box.selection_end == 6
        assert text_box.cursor_pos == 6

    @pytest.mark.draws_frames
    def test_key_down_shift_left_arrow(self, editing, mocker):
        """Test Shift+Left Arrow moves selection left."""
        stage, text_box = editing
        hold_modifiers(mocker, modifiers=pygame.KMOD_LSHIFT)
        text_box.cursor_pos = 5
        stage.type_key(pygame.K_LEFT, modifiers=pygame.KMOD_LSHIFT)
        assert text_box.cursor_pos == 4
        assert (text_box.selection_start, text_box.selection_end) == (5, 4)

    @pytest.mark.draws_frames
    def test_key_down_arrow_clears_selection(self, editing):
        """Test Arrow key without shift clears selection."""
        stage, text_box = editing
        text_box.selection_start = 0
        text_box.selection_end = 5
        text_box.cursor_pos = 5
        stage.type_key(pygame.K_RIGHT)
        assert text_box.selection_start is None
        assert text_box.selection_end is None
        assert text_box.cursor_pos == 6

    def test_handle_delete_selection(self, text_box):
        """Test _handle_delete_selection removes selected text."""
        text_box.selection_start = 0
        text_box.selection_end = 5
        result = text_box._handle_delete_selection(_key_down(key=pygame.K_DELETE))
        assert result is True
        assert text_box._original_text == ' World'
        assert text_box.selection_start is None

    def test_handle_delete_no_selection(self, text_box):
        """Test _handle_delete_selection returns False with no selection."""
        text_box.selection_start = None
        text_box.selection_end = None
        result = text_box._handle_delete_selection(_key_down(key=pygame.K_DELETE))
        assert result is False
        assert text_box._original_text == 'Hello World'

    def test_handle_delete_wrong_key(self, text_box):
        """Test _handle_delete_selection returns False for non-delete key."""
        text_box.selection_start = 0
        text_box.selection_end = 5
        result = text_box._handle_delete_selection(_key_down(key=pygame.K_BACKSPACE))
        assert result is False
        assert text_box._original_text == 'Hello World'

    @pytest.mark.draws_frames
    def test_ctrl_enter_submit(self, editing, mocker):
        """Test Ctrl+Enter calls on_submit with the text and stops editing."""
        stage, text_box = editing
        hold_modifiers(mocker, modifiers=pygame.KMOD_CTRL)
        submitted: list[str] = []
        text_box.on_submit = submitted.append
        stage.type_key(pygame.K_RETURN, unicode='\r', modifiers=pygame.KMOD_CTRL)
        assert submitted == ['Hello World']
        assert text_box.is_active is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxMouseUpActivation:
    """Test MultiLineTextBox on_mouse_up_event activation."""

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(text='Test')

    def test_mouse_up_inside_activates(self, text_box):
        """Test mouse up inside textbox activates it.

        Called by hand: no dispatcher calls ``on_mouse_up_event`` (the scene hands a sprite
        ``on_mouse_button_up_event`` and the left-button handlers); an owner calls it itself
        (Bitmappy's editor does, for its debug text box). The handler's own contract.
        """
        text_box.on_mouse_up_event(_mouse_event(pygame.MOUSEBUTTONUP, (150, 150)))
        assert text_box.is_active is True

    def test_mouse_up_outside_deactivates(self, text_box):
        """Test mouse up outside the textbox deactivates it.

        Called by hand: see ``test_mouse_up_inside_activates``; and a release outside the box
        would reach it only from its owner. The handler's own contract.
        """
        text_box.is_active = True
        text_box.on_mouse_up_event(_mouse_event(pygame.MOUSEBUTTONUP, (5, 5)))
        assert text_box.is_active is False


class TestMultiLineTextBoxUpdate:
    """Test MultiLineTextBox update method."""

    @pytest.fixture
    def text_box(self):
        """Create a MultiLineTextBox for testing.

        Returns:
            A MultiLineTextBox instance.
        """
        return _multiline_text_box(text='Line 1\nLine 2')

    def test_update_hovered_not_active(self, text_box):
        """Test update with hover state but not active draws the text in the hover colour."""
        text_box.is_hovered = True
        text_box.is_active = False

        text_box.update()

        hover_text_color = (150, 200, 255)
        assert _rgb_at(text_box.image, (0, 0)) == (100, 150, 255)
        assert _pixel_count_of(text_box.image, hover_text_color, (5, 5, 200, 30)) > 0
        assert _pixel_count_of(text_box.image, WHITE, (5, 5, 200, 30)) == 0

    def test_update_active(self, text_box):
        """Test update when active draws the cursor after the last character."""
        text_box.is_active = True
        text_box.cursor_visible = True
        text_box.cursor_blink_time = clock.frame_clock_milliseconds()
        line_height = text_box._get_line_height()
        cursor_x = 5 + text_box._get_text_width('Line 2')
        # The cursor is one line tall: the rect reaches well past it, and only the line is lit
        cursor_column = (cursor_x, 5 + line_height, 1, 2 * line_height)

        text_box.update()

        assert _rgb_at(text_box.image, (0, 0)) == (64, 64, 255)
        # pygame.draw.line includes both end points: the line height and one more row
        assert (
            _pixel_count_of(text_box.image, text_box.cursor_color, cursor_column) == line_height + 1
        )

        text_box.cursor_visible = False
        text_box.cursor_blink_time = clock.frame_clock_milliseconds()
        text_box.update()

        assert _pixel_count_of(text_box.image, text_box.cursor_color, cursor_column) == 0

    def test_text_setter_wraps_and_scrolls(self, text_box):
        """Test text setter wraps text and auto-scrolls to bottom."""
        long_text = '\n'.join([f'Line {i}' for i in range(50)])
        text_box.text = long_text
        # Should auto-scroll to bottom
        assert text_box.scroll_offset == 50 - text_box.visible_lines
        assert text_box.scrollbar.scroll_offset == text_box.scroll_offset

    def test_text_setter_wraps_a_line_too_wide_for_the_box(self, text_box):
        """A line wider than the box (less its padding) is wrapped at word boundaries."""
        words = ' '.join(['word'] * 40)

        text_box.text = words

        wrapped_lines = text_box.wrapped_text.split('\n')
        assert len(wrapped_lines) > 1
        assert all(text_box._get_text_width(line) <= 300 - 10 for line in wrapped_lines)
        assert ' '.join(wrapped_lines) == words

    def test_get_border_color_active(self, text_box):
        """Test _get_border_color returns blue when active."""
        text_box.is_active = True
        color = text_box._get_border_color()
        assert color == (64, 64, 255)

    def test_get_border_color_hovered(self, text_box):
        """Test _get_border_color returns light blue when hovered."""
        text_box.is_active = False
        text_box.is_hovered = True
        color = text_box._get_border_color()
        assert color == (100, 150, 255)

    def test_get_border_color_normal(self, text_box):
        """Test _get_border_color returns white when neither active nor hovered."""
        text_box.is_active = False
        text_box.is_hovered = False
        color = text_box._get_border_color()
        assert color == WHITE


# ============================================================================
# From test_widgets_deeper_coverage.py
# ============================================================================


class TestTextSpriteUpdate:
    """Test TextSprite update method with cursor blinking."""

    def test_update_active_increments_cursor_timer(self):
        """Test update increments cursor timer when active."""
        text_sprite = _text_sprite(text='test')
        text_sprite.is_active = True
        text_sprite._cursor_timer = 0
        text_sprite.update()
        assert text_sprite._cursor_timer == 1
        assert text_sprite.dirty == 2

    def test_update_active_toggles_cursor_visibility(self):
        """Test update toggles cursor visibility at blink interval, hiding the drawn cursor."""
        text_sprite = _text_sprite(text='test')
        text_sprite.is_active = True
        text_sprite._cursor_timer = 0
        text_sprite.update()
        with_cursor = _lit_pixel_count(text_sprite.image)
        # Force the timer just below the threshold so next update toggles
        text_sprite._cursor_timer = 29
        text_sprite._cursor_visible = True

        text_sprite.update()

        # After 30 frames, cursor should toggle, and the redraw leaves it out
        assert text_sprite._cursor_visible is False
        assert _lit_pixel_count(text_sprite.image) < with_cursor

    def test_update_inactive_sets_dirty_to_one(self):
        """Test update sets dirty=1 when not active."""
        text_sprite = _text_sprite(text='test')
        text_sprite.is_active = False
        text_sprite.dirty = 2
        text_sprite.update()
        assert text_sprite.dirty == 1


class TestTextSpriteProperties:
    """Test TextSprite property setters."""

    def test_x_setter_updates_rect(self):
        """Test x setter updates rect and marks dirty."""
        text_sprite = _text_sprite(text='test')
        text_sprite.x = 50
        assert text_sprite.rect.x == 50
        assert text_sprite.dirty == 2

    def test_y_setter_updates_rect(self):
        """Test y setter updates rect and marks dirty."""
        text_sprite = _text_sprite(text='test')
        text_sprite.y = 50
        assert text_sprite.rect.y == 50
        assert text_sprite.dirty == 2

    def test_text_setter_triggers_update(self):
        """Test text setter re-renders the image when the value changes."""
        text_sprite = _text_sprite(text='old')
        image_before = text_sprite.image
        text_sprite.text = 'new'
        assert text_sprite._text == 'new'
        assert text_sprite.dirty == 2
        assert text_sprite.image is not image_before

    def test_text_setter_no_change_skips_update(self):
        """Test text setter does not update when value is the same."""
        text_sprite = _text_sprite(text='same')
        text_sprite.dirty = 0
        text_sprite.text = 'same'
        # dirty should remain 0 since text didn't change
        assert text_sprite.dirty == 0

    @pytest.mark.draws_frames
    def test_on_mouse_motion_event_does_nothing(self, mocker):
        """Test on_mouse_motion_event is a no-op (hover disabled)."""
        with running_widgets() as stage:
            text_sprite = stage.place(_stage_text_sprite(stage))
            stage.settle()
            image_before = text_sprite.image
            moved = mocker.spy(text_sprite, 'on_mouse_motion_event')

            stage.move_mouse((15, 25))

            assert moved.call_count == 1
            assert text_sprite.dirty == 0
            assert text_sprite.image is image_before


class TestTextSpriteTransparentBackground:
    """Test TextSprite with transparent background."""

    def test_update_text_transparent_background(self):
        """Test update_text with transparent (alpha=0) background draws only the text."""
        text_sprite = _text_sprite(text='transparent', background_color=(0, 0, 0, 0))

        text_sprite.update_text('transparent')

        assert text_sprite.image.get_at((0, 0)).a == 0
        assert text_sprite.image.get_at((TEST_WIDTH - 1, TEST_HEIGHT - 1)).a == 0
        assert _lit_pixel_count(text_sprite.image) > 0

    def test_update_text_active_background(self):
        """Test update_text with active state fills a darker background."""
        text_sprite = _text_sprite(text='test')
        text_sprite.is_active = True
        text_sprite.update_text('active text')
        assert _rgb_at(text_sprite.image, (0, 0)) == (50, 50, 50)
        assert _lit_pixel_count(text_sprite.image) > 0


def _button(**keyword_arguments):
    """Build a ButtonSprite at the shared test position and size.

    Returns:
        ButtonSprite: The button.
    """
    return ButtonSprite(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        name='TestButton',
        groups=pygame.sprite.LayeredDirty(),
        **keyword_arguments,
    )


def _stage_button(stage):
    """Make a ButtonSprite at the shared test position and size on a running stage.

    Returns:
        ButtonSprite: The button.
    """
    return ButtonSprite(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        name='TestButton',
        groups=stage.groups,
    )


class TestButtonSpritePropertySetters:
    """Test ButtonSprite x/y setters and update_nested_sprites."""

    def test_x_setter_updates_button_and_text(self):
        """Test x setter updates button rect and text position."""
        button = _button()
        button.x = 100
        assert button.rect.x == 100
        assert button.text.rect.x == 100
        assert button.dirty == 1

    def test_y_setter_updates_button_and_text(self):
        """Test y setter updates button rect and text position."""
        button = _button()
        button.y = 100
        assert button.rect.y == 100
        assert button.text.rect.y == 100
        assert button.dirty == 1

    def test_update_nested_sprites_propagates_dirty(self):
        """Test update_nested_sprites propagates dirty to text."""
        button = _button()
        button.dirty = 2
        button.update_nested_sprites()
        assert button.text.dirty == 2

    @pytest.mark.draws_frames
    def test_on_left_mouse_button_down_sets_active_color(self):
        """Test mouse button down changes to active color."""
        with running_widgets() as stage:
            button = stage.place(_stage_button(stage))
            stage.mouse_down((TEST_X + 5, TEST_Y + 5))
            assert button.background_color == button.active_color
            stage.mouse_up((TEST_X + 5, TEST_Y + 5))

    @pytest.mark.draws_frames
    def test_on_left_mouse_button_up_sets_inactive_color(self):
        """Test mouse button up changes to inactive color."""
        with running_widgets() as stage:
            button = stage.place(_stage_button(stage))
            stage.mouse_down((TEST_X + 5, TEST_Y + 5))
            assert button.background_color == button.active_color
            stage.mouse_up((TEST_X + 5, TEST_Y + 5))
            assert button.background_color == button.inactive_color


def _checkbox():
    """Build a 20x20 CheckboxSprite at the shared test position.

    Returns:
        CheckboxSprite: The checkbox.
    """
    return CheckboxSprite(
        x=TEST_X,
        y=TEST_Y,
        width=20,
        height=20,
        name='TestCheckbox',
        groups=pygame.sprite.LayeredDirty(),
    )


class TestCheckboxSpriteToggle:
    """Test CheckboxSprite toggle and update."""

    @pytest.mark.draws_frames
    def test_checkbox_toggle_on(self):
        """Test checkbox toggles to checked state."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            assert checkbox.checked is False
            stage.click((15, 25))
            assert checkbox.checked is True

    @pytest.mark.draws_frames
    def test_checkbox_toggle_off(self):
        """Test checkbox toggles back to unchecked state."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            checkbox.checked = True
            stage.click((15, 25))
            assert checkbox.checked is False

    def test_checkbox_update_unchecked(self):
        """Test unchecking a checkbox clears its X on the next draw."""
        checkbox = _checkbox()
        checkbox.checked = True
        checkbox.update()
        checkbox.checked = False

        checkbox.update()

        assert _rgb_at(checkbox.image, (10, 10)) == (0, 0, 0)
        assert _rgb_at(checkbox.image, (0, 0)) == checkbox.color

    def test_checkbox_update_checked(self):
        """Test checkbox update renders checked state with X marks."""
        checkbox = _checkbox()
        checkbox.checked = True
        checkbox.update()
        assert _rgb_at(checkbox.image, (3, 3)) == checkbox.color
        assert _rgb_at(checkbox.image, (3, 16)) == checkbox.color

    @pytest.mark.draws_frames
    def test_checkbox_mouse_down_is_noop(self, mocker):
        """Test checkbox mouse down is a no-op."""
        with running_widgets() as stage:
            checkbox = stage.place(_stage_checkbox(stage))
            pressed = mocker.spy(checkbox, 'on_left_mouse_button_down_event')
            stage.mouse_down((15, 25))
            assert pressed.call_count == 1
            assert checkbox.checked is False
            stage.mouse_up((15, 25))


def _input_box(*, text='', parent=None, on_submit=None, on_confirm=None, on_cancel=None):
    """Build an InputBox at the shared test position and size.

    Returns:
        InputBox: The input box.
    """
    return InputBox(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        text=text,
        parent=parent,
        groups=pygame.sprite.LayeredDirty(),
        on_submit=on_submit,
        on_confirm=on_confirm,
        on_cancel=on_cancel,
    )


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxCallbacks:
    """The box calls its owner through on_submit, on_confirm and on_cancel, and only those."""

    @staticmethod
    def _box_of(owner):
        return _input_box(
            text='typed',
            on_submit=owner.submitted,
            on_confirm=owner.confirmed,
            on_cancel=owner.canceled,
        )

    def test_return_confirms_once_and_calls_nothing_else(self):
        """Return calls on_confirm once, with the key event and the box.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        owner = _InputBoxOwner()
        input_box = self._box_of(owner)
        input_box.activate()
        event = _key_down(key=pygame.K_RETURN, unicode='\r')

        input_box.on_key_down_event(event)
        input_box.on_key_up_event(_key_up(key=pygame.K_RETURN))

        assert owner.confirms == [(event, input_box)]
        assert owner.cancels == []
        assert owner.submits == []
        assert input_box.text == 'typed'
        assert input_box.is_active is True

    def test_escape_cancels_once_and_calls_nothing_else(self):
        """Escape calls on_cancel once, as it goes down; its release only drops the focus.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        owner = _InputBoxOwner()
        input_box = self._box_of(owner)
        input_box.activate()
        event = _key_down(key=pygame.K_ESCAPE, unicode='\x1b')

        input_box.on_key_down_event(event)
        input_box.on_key_up_event(_key_up(key=pygame.K_ESCAPE))

        assert owner.cancels == [(event, input_box)]
        assert owner.confirms == []
        assert owner.submits == []
        assert input_box.text == 'typed'
        assert input_box.is_active is False

    def test_a_submit_calls_on_submit_once_and_nothing_else(self):
        """A submit calls on_submit once, with the box."""
        owner = _InputBoxOwner()
        input_box = self._box_of(owner)

        input_box.on_input_box_submit_event(_key_down(key=pygame.K_RETURN, unicode='\r'))

        assert owner.submits == [input_box]
        assert owner.confirms == []
        assert owner.cancels == []

    @pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_ESCAPE])
    def test_a_box_without_the_focus_calls_nothing(self, key):
        """Return and Escape reach no callback while the box is inactive.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        owner = _InputBoxOwner()
        input_box = self._box_of(owner)

        input_box.on_key_down_event(_key_down(key=key))

        assert (owner.submits, owner.confirms, owner.cancels) == ([], [], [])

    @pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_ESCAPE])
    @pytest.mark.draws_frames
    def test_without_callbacks_the_parents_handlers_are_never_looked_up(self, key, caplog, mocker):
        """The keys change nothing and a submit is logged, whatever handlers the parent has."""
        parent = _ParentWithTheOldHandlers()
        with running_widgets() as stage:
            input_box = stage.place(
                InputBox(
                    x=10,
                    y=20,
                    width=200,
                    height=30,
                    text='typed',
                    parent=parent,
                    groups=stage.groups,
                )
            )
            input_box.activate()
            pressed = mocker.spy(input_box, 'on_key_down_event')

            stage.run_frame(key_event(event_type=pygame.KEYDOWN, key=key, unicode=''))
            with caplog.at_level('INFO', logger='game'):
                input_box.on_input_box_submit_event(_key_down(key=key))

            assert pressed.call_count == 1
            assert parent.calls == []
            assert input_box.text == 'typed'
            assert input_box.is_active is True
            assert 'Submitted "typed" but it has no on_submit.' in caplog.text

    @pytest.mark.parametrize('key', [pygame.K_RETURN, pygame.K_ESCAPE], ids=['confirm', 'cancel'])
    @pytest.mark.draws_frames
    def test_a_callback_may_remove_the_box_and_put_another_in_its_place(self, key):
        """The box does nothing after its callback: the replacement keeps the focus and text."""
        replacements: list[InputBox] = []
        with running_widgets() as stage:

            def replace(event: KeyEvent, input_box: InputBox) -> None:
                del event
                input_box.deactivate()
                input_box.kill()
                replacement = InputBox(
                    x=0, y=0, width=50, height=20, text='new', groups=stage.groups
                )
                replacement.activate()
                replacements.append(replacement)

            input_box = stage.place(
                InputBox(
                    x=0,
                    y=0,
                    width=50,
                    height=20,
                    text='old',
                    groups=stage.groups,
                    on_confirm=replace,
                    on_cancel=replace,
                )
            )
            input_box.activate()

            stage.run_frame(key_event(event_type=pygame.KEYDOWN, key=key, unicode=''))

            assert stage.scene.widgets() == replacements
            assert replacements[0].text == 'new'
            assert held_input_focus_widgets() == replacements
            assert input_box.is_active is False


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxKeyHandling:
    """Test InputBox key handling methods."""

    @pytest.mark.draws_frames
    def test_on_key_down_return_triggers_confirm(self):
        """Test Return key calls on_confirm."""
        owner = _InputBoxOwner()
        with _focused_input_box(text='', on_confirm=owner.confirmed) as (stage, input_box):
            stage.type_key(pygame.K_RETURN, unicode='\r')
            assert [(event.key, box) for event, box in owner.confirms] == [
                (pygame.K_RETURN, input_box)
            ]

    @pytest.mark.draws_frames
    def test_on_key_down_return_without_on_confirm_changes_nothing(self, mocker):
        """Return in a box with no on_confirm leaves the text as it is."""
        with _focused_input_box(text='keep') as (stage, input_box):
            pressed = mocker.spy(input_box, 'on_key_down_event')
            stage.type_key(pygame.K_RETURN, unicode='\r')
            assert pressed.call_count == 1
            assert input_box.text == 'keep'

    @pytest.mark.draws_frames
    def test_on_key_down_backspace_removes_last_char(self):
        """Test Backspace removes last character."""
        with _focused_input_box(text='hello') as (stage, input_box):
            stage.type_key(pygame.K_BACKSPACE)
            assert input_box.text == 'hell'

    @pytest.mark.draws_frames
    def test_on_key_down_unicode_appends_char(self):
        """Test unicode input appends character."""
        with _focused_input_box(text='hi') as (stage, input_box):
            stage.type_key(pygame.K_a, unicode='a')
            assert input_box.text == 'hia'

    @pytest.mark.draws_frames
    def test_on_key_down_without_text_adds_nothing(self, mocker):
        """A key with no character (a bare Shift) adds nothing to the text."""
        with _focused_input_box(text='hi') as (stage, input_box):
            pressed = mocker.spy(input_box, 'on_key_down_event')
            stage.type_key(pygame.K_LSHIFT)
            assert pressed.call_count == 1
            assert input_box.text == 'hi'

    @pytest.mark.draws_frames
    def test_on_key_down_shift_semicolon_adds_colon(self):
        """Test Shift+semicolon adds colon character."""
        with _focused_input_box(text='example') as (stage, input_box):
            stage.type_key(pygame.K_SEMICOLON, unicode=':', modifiers=pygame.KMOD_SHIFT)
            assert input_box.text == 'example:'

    def test_on_key_down_inactive_does_nothing(self):
        """Test key down when inactive does nothing.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        input_box = _input_box(text='test')
        input_box.is_active = False
        input_box.on_key_down_event(_key_down(key=pygame.K_a, unicode='a'))
        assert input_box.text == 'test'

    def test_on_key_up_tab_deactivates(self):
        """Test Tab key deactivates input box.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        input_box = _input_box()
        input_box.is_active = True
        input_box.on_key_up_event(_key_up(key=pygame.K_TAB))
        assert input_box.is_active is False

    def test_on_key_up_escape_deactivates(self):
        """Test Escape key deactivates input box.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        input_box = _input_box()
        input_box.is_active = True
        input_box.on_key_up_event(_key_up(key=pygame.K_ESCAPE))
        assert input_box.is_active is False

    def test_on_key_up_other_key_keeps_it_active(self):
        """A key up other than Tab or Escape leaves the input box active.

        Called by hand: a plain scene hands a focused sprite its key presses, never its key
        releases (``Scene.on_key_up_event``); the box's owner (``InputDialog``, the text input
        demo) hands them on. The handler's own contract.
        """
        input_box = _input_box()
        input_box.is_active = True
        input_box.on_key_up_event(_key_up(key=pygame.K_a))
        assert input_box.is_active is True

    def test_activate_and_deactivate(self):
        """Test activate and deactivate methods."""
        input_box = _input_box()
        input_box.activate()
        assert input_box.is_active is True
        assert input_box.dirty == 2
        input_box.deactivate()
        assert input_box.is_active is False
        assert input_box.dirty == 0

    def test_on_input_box_submit_event_with_a_callback(self):
        """Test submit event calls on_submit."""
        owner = _InputBoxOwner()
        input_box = _input_box(text='submitted', on_submit=owner.submitted)
        input_box.on_input_box_submit_event(_key_down(key=pygame.K_RETURN, unicode='\r'))
        assert owner.submits == [input_box]

    def test_on_input_box_submit_without_on_submit(self, caplog):
        """Test submit event in a box with no on_submit only logs."""
        input_box = _input_box(text='submitted')
        with caplog.at_level('INFO', logger='game'):
            input_box.on_input_box_submit_event(_key_down(key=pygame.K_RETURN, unicode='\r'))
        assert 'Submitted "submitted" but it has no on_submit.' in caplog.text
        assert input_box.text == 'submitted'

    def test_render_updates_text_image(self):
        """Test render renders the text in white onto a new text image."""
        input_box = _input_box(text='rendered')
        input_box.render()
        assert input_box.text_image.get_size() == input_box.font.size('rendered')
        assert _pixel_count_of(input_box.text_image, (255, 255, 255)) > 0

    def test_update_draws_input_box(self):
        """Test update draws the input box's border and text."""
        input_box = _input_box(text='update')
        input_box.update()
        assert _rgb_at(input_box.image, (0, 0)) == input_box.color
        assert _lit_pixel_count(input_box.image, (2, 2, TEST_WIDTH - 4, TEST_HEIGHT - 4)) > 0

    def test_on_mouse_up_activates(self):
        """Test mouse up event activates the input box.

        Called by hand: no dispatcher calls ``on_mouse_up_event`` (see
        ``test_inputbox_on_mouse_up_activates``). The handler's own contract.
        """
        input_box = _input_box()
        input_box.on_mouse_up_event(_mouse_event(pygame.MOUSEBUTTONUP, (15, 25)))
        assert input_box.is_active is True


def _text_box_sprite():
    """Build a TextBoxSprite at the shared test position and size.

    Returns:
        TextBoxSprite: The text box.
    """
    return TextBoxSprite(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        name='TestTextBox',
        groups=pygame.sprite.LayeredDirty(),
    )


def _stage_text_box_sprite(stage):
    """Make a TextBoxSprite at the shared test position and size on a running stage.

    Returns:
        TextBoxSprite: The text box.
    """
    return TextBoxSprite(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=TEST_HEIGHT,
        name='TestTextBox',
        groups=stage.groups,
    )


class TestTextBoxSpriteUpdateAndEvents:
    """Test TextBoxSprite update and mouse event methods."""

    def test_textbox_update_renders(self):
        """Test TextBoxSprite update passes its background colour on and draws its border."""
        textbox = _text_box_sprite()
        textbox.background_color = (128, 128, 128)
        textbox.dirty = 1

        textbox.update()

        assert textbox.text_box.background_color == (128, 128, 128)
        assert _rgb_at(textbox.image, (0, 0)) == (128, 128, 128)
        assert _rgb_at(textbox.image, (TEST_WIDTH - 1, TEST_HEIGHT - 1)) == (128, 128, 128)

    def test_textbox_update_nested_sprites(self):
        """Test update_nested_sprites propagates dirty."""
        textbox = _text_box_sprite()
        textbox.dirty = 2
        textbox.update_nested_sprites()
        assert textbox.text_box.dirty == 2

    @pytest.mark.draws_frames
    def test_textbox_mouse_down_sets_background(self):
        """Test left mouse button down changes background color, which the frame draws."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_text_box_sprite(stage))
            stage.mouse_down((15, 25))
            assert textbox.background_color == (128, 128, 128)
            assert stage.screen_rgb((TEST_X, TEST_Y)) == (128, 128, 128)
            stage.mouse_up((15, 25))

    @pytest.mark.draws_frames
    def test_textbox_mouse_up_resets_background(self):
        """Test left mouse button up resets background color, which the frame draws."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_text_box_sprite(stage))
            stage.mouse_down((15, 25))
            assert textbox.background_color == (128, 128, 128)
            stage.mouse_up((15, 25))
            assert textbox.background_color == (0, 0, 0)
            assert stage.screen_rgb((TEST_X, TEST_Y)) == (0, 0, 0)


def _color_well():
    """Build a 30x30 ColorWellSprite at the shared test position.

    Returns:
        ColorWellSprite: The color well.
    """
    return ColorWellSprite(
        x=TEST_X,
        y=TEST_Y,
        width=30,
        height=30,
        name='TestColorWell',
        groups=pygame.sprite.LayeredDirty(),
    )


class TestColorWellSpriteDeeper:
    """Test ColorWellSprite active_color setter."""

    def test_active_color_setter_rgb(self):
        """Test active_color setter with RGB tuple defaults alpha to 255."""
        color_well = _color_well()
        color_well.active_color = (100, 150, 200)
        assert color_well.red == 100
        assert color_well.green == 150
        assert color_well.blue == 200
        assert color_well.alpha == 255

    def test_active_color_setter_rgba(self):
        """Test active_color setter with RGBA tuple."""
        color_well = _color_well()
        color_well.active_color = (100, 150, 200, 128)
        assert color_well.alpha == 128

    def test_update_nested_sprites_does_not_raise(self):
        """Test update_nested_sprites is a no-op (hex display hidden): nothing is redrawn."""
        color_well = _color_well()
        color_well.update()
        drawn_pixels = _rgb_bytes(color_well.image)
        color_well.active_color = (255, 0, 0)

        color_well.update_nested_sprites()

        assert _rgb_bytes(color_well.image) == drawn_pixels

    def test_update_renders_color(self):
        """Test update renders the active color inside the border."""
        color_well = _color_well()
        color_well.active_color = (255, 0, 0, 255)
        color_well.update()
        assert _rgb_at(color_well.image, (15, 15)) == (255, 0, 0)
        assert _rgb_at(color_well.image, (0, 15)) == (128, 128, 255)


def _tab_control(*, parent=None, on_tab_change=None):
    """Build a 100x20 TabControlSprite at the shared test position.

    Returns:
        TabControlSprite: The tab control.
    """
    return TabControlSprite(
        x=TEST_X,
        y=TEST_Y,
        width=100,
        height=20,
        name='TestTabs',
        parent=parent,
        groups=pygame.sprite.LayeredDirty(),
        on_tab_change=on_tab_change,
    )


def _stage_tab_control(stage, *, parent=None, on_tab_change=None):
    """Make the 100x20 TabControlSprite at the shared test position on a running stage.

    Returns:
        TabControlSprite: The tab control.
    """
    return TabControlSprite(
        x=TEST_X,
        y=TEST_Y,
        width=100,
        height=20,
        name='TestTabs',
        parent=parent,
        groups=stage.groups,
        on_tab_change=on_tab_change,
    )


class TestTabControlSpriteEvents:
    """Test TabControlSprite event handling and update."""

    @pytest.mark.draws_frames
    def test_tab_click_switches_active_tab(self):
        """Test clicking on a tab switches the active tab."""
        with running_widgets() as stage:
            tab_control = stage.place(_stage_tab_control(stage))
            # Click on the second tab (right half)
            stage.click((TEST_X + 75, TEST_Y + 10))
            assert tab_control.active_tab == 1
            # Redrawn once, not every frame (BUGS.md #155 item 2): the frame drew it and it is
            # no longer marked
            assert tab_control.dirty == 0
            assert _rgb_at(tab_control.image, (52, 2)) == tab_control.active_color

    def test_tab_click_outside_does_nothing(self):
        """Test clicking outside the tab control does nothing.

        Called by hand: the engine never hands a press to a sprite it is not over (the scene
        finds the sprites under it). The handler's own bounds check.
        """
        tab_control = _tab_control()
        tab_control.on_left_mouse_button_down_event(
            _mouse_event(pygame.MOUSEBUTTONDOWN, (500, 500))
        )
        assert tab_control.active_tab == 0

    @pytest.mark.draws_frames
    def test_tab_click_on_the_last_pixel_of_an_odd_width_hits_no_tab(self, mocker):
        """A 101-pixel control has two 50-pixel tabs: its last pixel column is in neither."""
        tab_changes: list[str] = []
        with running_widgets() as stage:
            tab_control = stage.place(
                TabControlSprite(
                    x=TEST_X,
                    y=TEST_Y,
                    width=101,
                    height=20,
                    name='TestTabs',
                    groups=stage.groups,
                    on_tab_change=tab_changes.append,
                )
            )
            pressed = mocker.spy(tab_control, 'on_left_mouse_button_down_event')
            stage.settle()
            # A control marked to redraw paints its image again (update): the fill would go
            tab_control.image.fill(PLACEHOLDER_FILL)

            stage.click((TEST_X + 100, TEST_Y + 10))

            assert pressed.call_count == 1
            assert tab_control.active_tab == 0
            assert _rgb_at(tab_control.image, (2, 2)) == PLACEHOLDER_FILL
            assert tab_changes == []

    @pytest.mark.draws_frames
    def test_tab_click_calls_on_tab_change(self):
        """Test clicking on a tab calls on_tab_change with its format."""
        tab_changes: list[str] = []
        with running_widgets() as stage:
            stage.place(_stage_tab_control(stage, on_tab_change=tab_changes.append))
            stage.click((TEST_X + 75, TEST_Y + 10))
            assert tab_changes == ['%X']

    @pytest.mark.draws_frames
    def test_without_on_tab_change_the_parents_handler_is_never_looked_up(self, caplog):
        """The pressed tab becomes the active one and is logged, whatever handler the parent has."""
        parent = _TabChangeParent()
        with running_widgets() as stage:
            tab_control = stage.place(_stage_tab_control(stage, parent=parent))

            with caplog.at_level('DEBUG', logger='game.ui'):
                stage.mouse_down((TEST_X + 75, TEST_Y + 10))

            assert f'Tab control {tab_control.name} has no on_tab_change' in caplog.text
            assert tab_control.active_tab == 1
            assert parent.calls == []
            stage.mouse_up((TEST_X + 75, TEST_Y + 10))

    @pytest.mark.draws_frames
    def test_on_tab_change_may_remove_the_control(self):
        """The control touches nothing after its callback: it stays as the callback left it."""
        state_the_callback_left: dict[str, object] = {}

        def remove(tab: str) -> None:
            del tab
            tab_control.kill()
            tab_control.active_tab = 0
            tab_control.dirty = 0
            state_the_callback_left.update(vars(tab_control))

        with running_widgets() as stage:
            tab_control = stage.place(_stage_tab_control(stage, on_tab_change=remove))

            stage.mouse_down((TEST_X + 75, TEST_Y + 10))

            assert state_the_callback_left
            assert vars(tab_control) == state_the_callback_left
            assert tab_control.groups() == []

    def test_tab_update_renders_tabs(self):
        """Test update renders tab backgrounds and labels."""
        tab_control = _tab_control()
        tab_control.dirty = 1
        tab_control.update()
        assert _rgb_at(tab_control.image, (2, 2)) == tab_control.active_color
        assert _rgb_at(tab_control.image, (52, 2)) == tab_control.inactive_color
        assert _pixel_count_of(tab_control.image, tab_control.text_color, (1, 1, 48, 18)) > 0


def _channel_slider(*, name='R', owner=None):
    """Build a 256-pixel channel slider at the shared test position, given its owner's callbacks.

    Returns:
        SliderSprite: The slider.
    """
    return SliderSprite(
        x=TEST_X,
        y=TEST_Y,
        width=256,
        height=9,
        name=name,
        groups=pygame.sprite.LayeredDirty(),
        on_change=None if owner is None else owner.changed,
        get_input_format=None if owner is None else owner.current_input_format,
    )


def _stage_channel_slider(stage, *, name='R', owner=None):
    """Make the 256-pixel channel slider at the shared test position on a running stage.

    Returns:
        SliderSprite: The slider.
    """
    return SliderSprite(
        x=TEST_X,
        y=TEST_Y,
        width=256,
        height=9,
        name=name,
        groups=stage.groups,
        on_change=None if owner is None else owner.changed,
        get_input_format=None if owner is None else owner.current_input_format,
    )


class TestSliderSpriteDeeper:
    """Test SliderSprite value setter and text input handling."""

    def test_slider_value_setter_clamps(self):
        """Test slider value setter clamps to 0-255 range."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.value = 300
        assert slider._value == 255
        assert slider.slider_knob.rect.x == slider.max_x
        slider.value = -10
        assert slider._value == 0
        assert slider.slider_knob.rect.x == slider.min_x

    def test_slider_update_calls_appearance(self):
        """Test slider update redraws its green gradient when dirty."""
        slider = _channel_slider(name='G', owner=_SliderOwner())
        slider.image.fill(PLACEHOLDER_FILL)
        slider.dirty = 1

        slider.update()

        assert _rgb_at(slider.image, (0, 4)) == (0, 0, 0)
        assert _rgb_at(slider.image, (128, 4)) == (0, 127, 0)
        assert _pixel_count_of(slider.image, PLACEHOLDER_FILL) == 0

    @pytest.mark.draws_frames
    def test_slider_on_mouse_up_stops_dragging(self):
        """Test mouse button up stops dragging: later motion moves nothing."""
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, name='B', owner=owner))
            stage.move_mouse((50, 24))
            stage.mouse_down((50, 24))
            assert slider.dragging is True
            value_at_the_press = slider.value
            changes_at_the_press = list(owner.changes)

            stage.mouse_up((50, 24))
            assert slider.dragging is False

            stage.move_mouse((200, 24))

            assert slider.value == value_at_the_press
            assert owner.changes == changes_at_the_press

    def test_slider_restore_original_value(self):
        """Test _restore_original_value restores and deactivates text."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.original_value = 42
        slider.text_sprite.is_active = True
        slider._restore_original_value()
        assert slider.text_sprite.text == '42'
        assert slider.text_sprite.is_active is False

    @pytest.mark.parametrize(
        ('input_format', 'expected_text'),
        [pytest.param('%X', 'FF', id='hex_tab'), pytest.param('%d', '255', id='decimal_tab')],
    )
    def test_slider_restore_original_value_uses_the_active_format(
        self, input_format, expected_text
    ):
        """Restoring writes the original value in the tab's format: 'FF' on the hex tab."""
        slider = _channel_slider(owner=_SliderOwner(input_format=input_format))
        slider.original_value = 255
        slider.text_sprite.is_active = True
        slider._restore_original_value()
        assert slider.text_sprite.text == expected_text
        assert slider.text_sprite.is_active is False

    def test_slider_commit_text_empty_restores(self):
        """Test commit_text with empty text restores original."""
        owner = _SliderOwner()
        slider = _channel_slider(owner=owner)
        slider.original_value = 100
        slider.text_sprite.text = ''
        slider.commit_text()
        assert slider.text_sprite.text == '100'
        assert owner.changes == []

    def test_slider_commit_text_valid_decimal(self):
        """Test commit_text with valid decimal value."""
        owner = _SliderOwner()
        slider = _channel_slider(owner=owner)
        slider.text_sprite.text = '128'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider._value == 128
        assert slider.text_sprite.is_active is False
        assert len(owner.changes) == 1

    def test_slider_commit_text_valid_hex(self):
        """Test commit_text with valid hex value."""
        slider = _channel_slider(owner=_SliderOwner(input_format=HEX_INPUT_FORMAT))
        slider.text_sprite.text = 'ff'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider._value == 255
        assert slider.text_sprite.text == 'FF'

    def test_slider_commit_text_digits_on_the_hex_tab_are_hex(self):
        """On the hex tab "10" is 16, not 10 (BUGS.md #110 item 3)."""
        slider = _channel_slider(owner=_SliderOwner(input_format=HEX_INPUT_FORMAT))
        slider.text_sprite.text = '10'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider._value == 16
        assert slider.text_sprite.text == '10'

    def test_slider_commit_text_digits_on_the_decimal_tab_are_decimal(self):
        """On the decimal tab "10" is 10."""
        slider = _channel_slider(owner=_SliderOwner(input_format=DECIMAL_INPUT_FORMAT))
        slider.text_sprite.text = '10'
        slider.text_sprite.is_active = True
        slider.commit_text()
        assert slider._value == 10

    def test_slider_commit_text_out_of_range_restores(self):
        """Test commit_text with out-of-range value restores."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.original_value = 50
        slider.text_sprite.text = '999'
        slider.commit_text()
        assert slider.text_sprite.text == '50'

    def test_slider_handle_text_character_input_backspace(self):
        """Test _handle_text_character_input with backspace."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.text_sprite.text = '12'
        slider.text_sprite.is_active = True
        slider._handle_text_character_input(_key_down(key=pygame.K_BACKSPACE))
        assert slider.text_sprite.text == '1'

    def test_slider_handle_text_character_input_digit(self):
        """Test _handle_text_character_input with digit appends."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.text_sprite.text = '1'
        slider.text_sprite.is_active = True
        slider._handle_text_character_input(_key_down(key=pygame.K_5, unicode='5'))
        assert slider.text_sprite.text == '15'

    def test_slider_handle_text_character_input_truncates_at_max(self):
        """Test _handle_text_character_input truncates at max length."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.text_sprite.text = '255'
        slider.text_sprite.is_active = True
        slider._handle_text_character_input(_key_down(key=pygame.K_9, unicode='9'))
        # Should truncate to 3 chars
        assert slider.text_sprite.text == '255'

    def test_slider_typed_hex_letter_is_lower_cased(self):
        """A typed hex letter goes into the text box in lower case."""
        slider = _channel_slider(owner=_SliderOwner())
        slider.text_sprite.text = ''
        slider.text_sprite.is_active = True
        slider._handle_text_character_input(_key_down(key=pygame.K_a, unicode='A'))
        assert slider.text_sprite.text == 'a'


class TestMenuBarAddMenuItem:
    """Test MenuBar add_menu_item method."""

    def test_add_menu_item_without_menu_calls_add_menu(self):
        """Test add_menu_item without menu argument delegates to add_menu."""
        groups = pygame.sprite.LayeredDirty()
        menu_bar = MenuBar(x=0, y=0, width=800, height=30, groups=groups)
        menu_item = MenuItem(x=0, y=0, width=60, height=20, name='File', groups=groups)
        menu_bar.add_menu_item(menu_item=menu_item)
        assert menu_bar.menu_items == {'File': menu_item}
        # The first menu is moved inside the menu bar's border
        assert menu_item.rect.y == menu_bar.border_width
        assert menu_bar.menu_offset_x == menu_item.rect.right + menu_bar.border_width

    def test_add_menu_item_with_menu_logs(self):
        """Test add_menu_item with menu argument only logs: nothing is added."""
        groups = pygame.sprite.LayeredDirty()
        menu_bar = MenuBar(x=0, y=0, width=800, height=30, groups=groups)
        menu_item = MenuItem(x=0, y=0, width=60, height=20, name='New', groups=groups)
        menu_bar.add_menu_item(menu_item=menu_item, menu=_menubar())
        assert menu_bar.menu_items == {}


class TestMenuBarGroupsNone:
    """Test MenuBar with groups=None default branch."""

    def test_menubar_groups_none_creates_default(self):
        """Test MenuBar creates a LayeredDirty holding itself when groups is None."""
        menu_bar = MenuBar(x=0, y=0, width=800, height=30, groups=None)
        assert isinstance(menu_bar.all_sprites, pygame.sprite.LayeredDirty)
        assert menu_bar in menu_bar.all_sprites


class TestMenuItemLeftMouseButtonUpSubitems:
    """Test MenuBar on_left_mouse_button_up_event with subitems."""

    @pytest.fixture
    def stage(self):
        """The running stage.

        Yields:
            RunningWidgets: The stage.
        """
        with running_widgets() as stage:
            yield stage

    @pytest.mark.draws_frames
    def test_left_mouse_button_up_delegates_to_subitems(self, stage):
        """A release over a menu bar's item forwards the release to the item's sub-items."""
        groups = stage.groups
        menu_bar = MenuBar(x=0, y=0, width=800, height=30, groups=groups)

        # Create a menu item with a sub-menu item, and add it. The sub-item is not on the stage:
        # only its menu bar hands it anything
        menu_item = MenuItem(x=0, y=0, width=60, height=20, name='File', groups=groups)
        sub_item = _RecordingMenuItem(groups=pygame.sprite.LayeredDirty())
        menu_item.menu_items = {'SubItem': sub_item}
        menu_bar.add_menu_item(menu_item=menu_item)
        stage.place(menu_bar)

        # The click lands on the menu item, in the menu bar's group
        stage.click((5, 5))

        ((name, (event,), _),) = sub_item.calls
        assert name == 'on_left_mouse_button_up_event'
        assert isinstance(event, HashableEvent)
        assert (event.type, event.pos) == (pygame.MOUSEBUTTONUP, (5, 5))

    @pytest.mark.draws_frames
    def test_left_mouse_button_up_away_from_the_items_reaches_none(self, stage, mocker):
        """A release away from every menu item forwards nothing."""
        groups = stage.groups
        menu_bar = MenuBar(x=0, y=0, width=800, height=30, groups=groups)
        menu_item = MenuItem(x=0, y=0, width=60, height=20, name='File', groups=groups)
        sub_item = _RecordingMenuItem(groups=pygame.sprite.LayeredDirty())
        menu_item.menu_items = {'SubItem': sub_item}
        menu_bar.add_menu_item(menu_item=menu_item)
        stage.place(menu_bar)
        released = mocker.spy(menu_bar, 'on_left_mouse_button_up_event')

        stage.click((500, 25))

        assert released.call_count == 1
        assert sub_item.calls == []


class TestMenuItemAddMenuItemNoneMenu:
    """Test MenuItem add_menu_item when menu is None."""

    def test_add_menu_item_with_none_menu_calls_add_menu(self):
        """Test add_menu_item with menu=None adds the item as a sub-menu (through add_menu)."""
        groups = pygame.sprite.LayeredDirty()
        menu_item = MenuItem(x=0, y=0, width=60, height=20, name='File', groups=groups)
        sub_item = MenuItem(x=0, y=0, width=60, height=20, name='New', groups=groups)

        menu_item.add_menu_item(menu_item=sub_item, menu=None)

        assert menu_item.menu_items == {'New': sub_item}
        # add_menu grew the dropped-down image to hold the sub-item
        assert menu_item.menu_down_image.get_height() == 40


class TestMenuItemMouseEventSubmenus:
    """Test MenuItem mouse event propagation to submenu items.

    menu_items maps submenu names to submenu items; the events reach the items (the dict's
    values). These tests used mock objects as dict keys while the code iterated the keys.
    """

    @staticmethod
    def _menu_with_a_collided_item():
        """Build a 'Menu' item whose 'File' item lies under (5, 5) and has one sub-item.

        Returns:
            tuple: (menu_item, collided_item, submenu_item); the sub-item records its events.
        """
        groups = pygame.sprite.LayeredDirty()
        # The menu item itself lies away from (5, 5), so only the File item is under it
        menu_item = MenuItem(x=100, y=0, width=60, height=20, name='Menu', groups=groups)
        collided_item = MenuItem(x=0, y=0, width=60, height=20, name='File', groups=groups)
        submenu_item = _RecordingMenuItem(groups=groups)
        collided_item.menu_items = {'Submenu': submenu_item}
        menu_item.menu_items = {'File': collided_item}
        return menu_item, collided_item, submenu_item

    def test_on_mouse_motion_event_propagates_to_submenus(self):
        """Test on_mouse_motion_event propagates to submenu items.

        Called by hand: the engine never delivers this to a menu item. An item puts only its
        label in the scene's group, so the scene never finds it under the pointer; its menu bar
        hands it presses and releases only, and no dispatcher calls a menu's enter or exit
        handlers (the mouse manager sends focus and unfocus events). The handler's own contract.
        """
        menu_item, _collided_item, submenu_item = self._menu_with_a_collided_item()
        event = _mouse_event(pygame.MOUSEMOTION, (5, 5))

        menu_item.on_mouse_motion_event(event)

        assert submenu_item.calls == [('on_mouse_motion_event', (event,), {})]

    def test_on_mouse_enter_event_propagates_to_submenus(self):
        """Test on_mouse_enter_event propagates to submenu items.

        Called by hand: the engine never delivers this to a menu item. An item puts only its
        label in the scene's group, so the scene never finds it under the pointer; its menu bar
        hands it presses and releases only, and no dispatcher calls a menu's enter or exit
        handlers (the mouse manager sends focus and unfocus events). The handler's own contract.
        """
        menu_item, collided_item, submenu_item = self._menu_with_a_collided_item()
        event = _mouse_event(pygame.MOUSEMOTION, (5, 5))

        menu_item.on_mouse_enter_event(event)

        assert submenu_item.calls == [('on_mouse_enter_event', (event,), {})]
        assert collided_item.has_focus is True
        assert menu_item.has_focus is True

    def test_on_mouse_exit_event_propagates_to_submenus(self):
        """Test on_mouse_exit_event propagates the exit to submenu items.

        Called by hand: the engine never delivers this to a menu item. An item puts only its
        label in the scene's group, so the scene never finds it under the pointer; its menu bar
        hands it presses and releases only, and no dispatcher calls a menu's enter or exit
        handlers (the mouse manager sends focus and unfocus events). The handler's own contract.
        """
        menu_item, collided_item, submenu_item = self._menu_with_a_collided_item()
        event = _mouse_event(pygame.MOUSEMOTION, (5, 5))

        menu_item.on_mouse_exit_event(event)

        assert submenu_item.calls == [('on_mouse_exit_event', (event,), {})]
        assert collided_item.has_focus is False
        assert menu_item.has_focus is False


def _pygame_font():
    """Return the bundled default font as a pygame.font font (no render_to), from FontManager.

    Returns:
        pygame.font.Font: The font.
    """
    return FontManager.pygame_font(font_config={'font_name': DEFAULT_FONT_NAME, 'font_size': 14})


class TestTextSpiteRenderPygameFont:
    """Test TextSprite _render_with_pygame_font path (a pygame.font font, not freetype)."""

    def test_render_text_with_non_freetype_font(self):
        """Test _render_with_pygame_font renders the text with a pygame.font font."""
        text_sprite = _text_sprite(text='test')
        font = _pygame_font()

        surface = text_sprite._render_with_pygame_font(
            font,
            'hello',
            (255, 255, 255),
            is_transparent=False,
        )

        # The text's width, on a line of the font's height (one more than SDL_ttf reports: every
        # label then shares a baseline)
        assert surface.get_size() == (font.size('hello')[0], font.get_height() + 1)
        assert _pixel_count_of(surface, (255, 255, 255)) > 0

    def test_render_with_pygame_font_transparent(self):
        """Test _render_with_pygame_font with transparent background renders the text too."""
        text_sprite = _text_sprite(text='test')
        font = _pygame_font()

        surface = text_sprite._render_with_pygame_font(
            font,
            'hello',
            (255, 255, 255),
            is_transparent=True,
        )

        # The text's width, on a line of the font's height (one more than SDL_ttf reports: every
        # label then shares a baseline)
        assert surface.get_size() == (font.size('hello')[0], font.get_height() + 1)
        assert _pixel_count_of(surface, (255, 255, 255)) > 0

    def test_render_with_a_freetype_font_returns_the_surface_of_its_tuple(self):
        """A freetype font (a GameFont may be one) gives its surface.

        A freetype render returns (surface, rect); only the surface is handed back.
        """
        text_sprite = _text_sprite(text='test')
        font = FontManager.get_font()
        assert hasattr(font, 'render_to')

        surface = text_sprite._render_with_pygame_font(
            font,
            'hello',
            (255, 255, 255),
            is_transparent=False,
        )

        assert isinstance(surface, pygame.Surface)
        assert surface.get_width() > 0

    def test_a_rejected_background_color_draws_the_text_in_its_color_on_nothing(self):
        """A background freetype refuses still leaves the text drawn in its color, unbacked."""
        text_sprite = _text_sprite(text='test')
        font = FontManager.get_font()
        assert hasattr(font, 'render_to')

        text_surface, _text_rect = text_sprite._render_text_with_font(
            font,
            'hello',
            (255, 255, 255),
            is_transparent=False,
            background_color='not a color',
        )

        assert _pixel_count_of(text_surface, (255, 255, 255)) > 0
        # No background: the far corner (the text is drawn from the top left) is clear, not
        # filled with the text color
        width, height = text_surface.get_size()
        assert text_surface.get_at((width - 1, height - 1)).a == 0


class _SurfaceOnlyFreetypeFont:
    """The real default font, whose render returns only the surface (no rect)."""

    def __init__(self, font):
        """Wrap a real freetype font."""
        self._font = font

    def render_to(self, surface, destination, text, fgcolor):
        """Render text onto a surface with the real font.

        Returns:
            pygame.Rect: Where the text was drawn.
        """
        return self._font.render_to(surface, destination, text, fgcolor)

    def render(self, text, fgcolor, bgcolor):
        """Render text with the real font, returning only the surface.

        Returns:
            pygame.Surface: The rendered text.
        """
        return self._font.render(text, fgcolor=fgcolor, bgcolor=bgcolor)[0]


class TestTextSpriteFreetypeFallbacks:
    """TextSprite with a freetype-style font whose render returns no rect, and no text rect."""

    def test_render_with_a_font_returning_only_a_surface(self):
        """A render that returns just the surface still gives the text, without a rect."""
        text_sprite = _text_sprite(text='test', background_color=(0, 0, 0))
        font = _SurfaceOnlyFreetypeFont(FontManager.get_font())

        text_surface, text_rect = text_sprite._render_with_freetype_font(
            font, 'hello', (255, 255, 255), is_transparent=False
        )

        assert text_rect is None
        assert _lit_pixel_count(text_surface) > 0

    def test_draw_cursor_without_a_text_rect_draws_nothing(self):
        """_draw_cursor skips drawing when it has no text rect to place the cursor after."""
        text_sprite = _text_sprite(text='test')
        text_sprite._cursor_visible = True
        drawn_pixels = _rgb_bytes(text_sprite.image)

        text_sprite._draw_cursor(None, text_sprite.font)

        assert _rgb_bytes(text_sprite.image) == drawn_pixels


class TestInputBoxCursorBlink:
    """Test InputBox cursor blink during update."""

    @pytest.mark.parametrize(
        ('frame_clock_seconds', 'cursor_drawn'),
        [(1.7, True), (1.2, False)],
    )
    def test_update_draws_cursor_in_the_visible_half_of_the_blink(
        self, frame_clock_seconds, cursor_drawn
    ):
        """The InputBox cursor blinks on the frame clock: drawn when its fraction is past 0.5."""
        input_box = _input_box(text='hello')
        input_box.is_active = True
        advance_frame_clock(seconds=frame_clock_seconds)
        # Where the cursor goes: right after the text, which is drawn at the left margin, its
        # line centered vertically
        text_rect = input_box.text_image.get_rect(topleft=input_box._text_topleft())
        cursor_area = pygame.Rect(0, 0, 3, text_rect.height)
        cursor_area.midleft = text_rect.midright

        input_box.update()

        cursor_pixels = _pixel_count_of(input_box.image, input_box.color, cursor_area)
        assert (cursor_pixels == cursor_area.width * cursor_area.height) is cursor_drawn
        if not cursor_drawn:
            assert cursor_pixels == 0


class TestSliderTextInputInactive:
    """Test slider text input when inactive."""

    def test_handle_text_input_when_inactive_returns_early(self):
        """Test the text box ignores keys (even Enter) while it is not being edited.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        owner = _SliderOwner()
        slider = _channel_slider(owner=owner)
        slider.text_sprite.is_active = False
        slider.text_sprite.text = '7'

        slider.text_sprite.on_key_down_event(_key_down(key=pygame.K_RETURN, unicode='\r'))

        assert slider.value == 0
        assert slider.text_sprite.text == '7'
        assert owner.changes == []

    @pytest.mark.draws_frames
    def test_escape_while_editing_restores_the_value(self):
        """Escape while editing the text box puts back the value it showed."""
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=_SliderOwner()))
            slider.value = 12
            stage.mouse_down(slider.text_sprite.rect.center)
            stage.type_key(pygame.K_5, unicode='5')
            assert slider.text_sprite.text == '5'

            stage.type_key(pygame.K_ESCAPE, unicode='\x1b')

            assert slider.text_sprite.text == '12'
            assert slider.text_sprite.is_active is False
            assert slider.value == 12


class TestSliderTextClickOutside:
    """Test slider text click returning False."""

    def test_text_click_outside_returns_false(self):
        """Clicking away from the slider's text box does not start editing it.

        Called by hand: the engine never hands a press to a sprite it is not over (the scene
        finds the sprites under it). The handler's own bounds check.
        """
        slider = _channel_slider(owner=_SliderOwner())
        offscreen_event = MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(9999, 9999), button=1)

        result = slider.text_sprite.on_left_mouse_button_down_event(offscreen_event)

        assert result is False
        assert slider.text_sprite.is_active is False
        assert slider.text_sprite.text == '0'

    @pytest.mark.draws_frames
    def test_text_click_inside_starts_editing_with_an_empty_box(self, mocker):
        """Clicking the slider's text box clears it for typing and starts editing."""
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=_SliderOwner()))
            slider.value = 99
            pressed = mocker.spy(slider.text_sprite, 'on_left_mouse_button_down_event')

            stage.mouse_down(slider.text_sprite.rect.center)

            assert pressed.spy_return is True
            assert slider.text_sprite.is_active is True
            assert not slider.text_sprite.text
            assert slider.original_value == 99


class TestSliderMouseDownWithOnChange:
    """Test SliderSprite on_left_mouse_button_down_event with on_change."""

    @pytest.mark.draws_frames
    def test_mouse_down_calls_on_change(self):
        """Test clicking on slider calls on_change with the slider, its new value set."""
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=owner))

            stage.click((TEST_X + 128, TEST_Y + 4))

            expected_value = 128 * 255 // (slider.max_x - slider.min_x)
            assert owner.changes == [('R', expected_value)]

    @pytest.mark.draws_frames
    def test_mouse_down_hex_format(self):
        """Test clicking on slider with hex format writes the value as two hex digits."""
        owner = _SliderOwner(input_format=HEX_INPUT_FORMAT)
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=owner))
            stage.click((TEST_X + 128, TEST_Y + 4))
            assert slider.value > 0
            assert slider.text_sprite.text == f'{slider.value:02X}'

    def test_mouse_down_outside_slider_logs(self):
        """Test clicking outside slider rect changes nothing and tells no one.

        Called by hand: the engine never hands a press to a sprite it is not over (the scene
        finds the sprites under it). The handler's own bounds check.
        """
        owner = _SliderOwner()
        slider = _channel_slider(owner=owner)
        slider.on_left_mouse_button_down_event(_mouse_event(pygame.MOUSEBUTTONDOWN, (9999, 9999)))
        assert owner.changes == []
        assert slider.dragging is False


class TestSliderDragWithOnChange:
    """Test SliderSprite on_mouse_motion_event drag."""

    @pytest.mark.draws_frames
    def test_drag_calls_on_change(self):
        """Test dragging slider calls on_change."""
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=owner))
            stage.move_mouse((TEST_X, TEST_Y + 4))
            stage.mouse_down((TEST_X, TEST_Y + 4))
            assert slider.dragging is True
            changes_at_the_press = len(owner.changes)

            stage.move_mouse((TEST_X + 100, TEST_Y + 4), buttons=(1, 0, 0))

            assert len(owner.changes) == changes_at_the_press + 1
            assert slider.value == 100 * 255 // (slider.max_x - slider.min_x)
            stage.mouse_up((TEST_X + 100, TEST_Y + 4))

    @pytest.mark.draws_frames
    def test_drag_hex_format_updates_text(self):
        """Test dragging slider with hex format writes the value as two hex digits."""
        owner = _SliderOwner(input_format=HEX_INPUT_FORMAT)
        with running_widgets() as stage:
            slider = stage.place(_stage_channel_slider(stage, owner=owner))
            stage.drag((TEST_X, TEST_Y + 4), (TEST_X + 100, TEST_Y + 4))
            assert slider.value > 0
            assert slider.text_sprite.text == f'{slider.value:02X}'


class TestTabControlFontError:
    """Test TabControlSprite font error handling."""

    def test_update_handles_font_error_gracefully(self, mocker):
        """When the font fails to load, the tabs are still drawn, without their labels."""
        tab_control = _tab_control()
        tab_control.dirty = 1
        # Simulate the font failing to load
        mocker.patch('glitchygames.ui.sliders.pygame.font.Font', side_effect=pygame.error('Font'))

        tab_control.update()

        assert _rgb_at(tab_control.image, (2, 2)) == tab_control.active_color
        assert _rgb_at(tab_control.image, (52, 2)) == tab_control.inactive_color
        assert _pixel_count_of(tab_control.image, tab_control.text_color) == 0


class _FontWithoutSize:
    """The real default font, without get_linesize or size: a font that names no line height."""

    def __init__(self, font):
        """Wrap a real freetype font."""
        self._font = font

    def get_rect(self, text):
        """Measure text with the real font.

        Returns:
            pygame.Rect: The text's bounds.
        """
        return self._font.get_rect(text)

    def render(self, text, fgcolor):
        """Render text with the real font.

        Returns:
            tuple: (surface, rect).
        """
        return self._font.render(text, fgcolor=fgcolor)

    def get_metrics(self, text):
        """Measure each character with the real font.

        Returns:
            list: Each character's metrics (its advance at index 4).
        """
        return self._font.get_metrics(text)


def _small_multiline_text_box(*, text, height=100):
    """Build a MultiLineTextBox at the shared test position and width, with its text set.

    Returns:
        MultiLineTextBox: The text box.
    """
    textbox = MultiLineTextBox(
        x=TEST_X,
        y=TEST_Y,
        width=TEST_WIDTH,
        height=height,
        name='TestMLTB',
        groups=pygame.sprite.LayeredDirty(),
    )
    textbox.text = text
    return textbox


def _stage_small_text_box(stage, *, text, height=100):
    """Make a MultiLineTextBox at the shared test position and width on a running stage.

    Returns:
        MultiLineTextBox: The text box, its text set.
    """
    textbox = MultiLineTextBox(
        x=TEST_X, y=TEST_Y, width=TEST_WIDTH, height=height, name='TestMLTB', groups=stage.groups
    )
    textbox.text = text
    return textbox


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxCursorNavigation:
    """Test MultiLineTextBox cursor navigation edge cases."""

    @staticmethod
    def _make_textbox(text='Line1\nLine2\nLine3'):
        """Create a MultiLineTextBox for testing.

        Returns:
            MultiLineTextBox: A configured text box for testing.
        """
        return _small_multiline_text_box(text=text)

    def test_move_cursor_up_at_top_goes_to_beginning(self):
        """Test _move_cursor_up at top line moves cursor to 0."""
        textbox = self._make_textbox()
        textbox.cursor_pos = 2  # Middle of first line
        textbox._move_cursor_up()
        assert textbox.cursor_pos == 0

    def test_move_cursor_up_keeps_the_column(self):
        """_move_cursor_up from the middle of a line lands on the same column one line up."""
        textbox = self._make_textbox()
        textbox.cursor_pos = len('Line1\nLi')
        textbox._move_cursor_up()
        assert textbox.cursor_pos == len('Li')

    def test_move_cursor_down_at_bottom_goes_to_end(self):
        """Test _move_cursor_down at bottom line moves to end."""
        textbox = self._make_textbox()
        textbox.cursor_pos = len(textbox._original_text) - 1  # Near end
        textbox._move_cursor_down()
        assert textbox.cursor_pos == len(textbox._original_text)

    def test_map_wrapped_position_out_of_bounds(self):
        """Test _map_wrapped_position_to_original with line beyond wrap."""
        textbox = self._make_textbox(text='short')
        result = textbox._map_wrapped_position_to_original(line=999, column=0)
        assert result == len(textbox._original_text)

    def test_map_cursor_pos_stops_at_the_end_of_a_shorter_wrapped_text(self):
        """A position past the end of the wrapped text maps to the wrapped text's end.

        Wrapping never makes the text this much shorter; the mapping still stays in range.
        """
        textbox = self._make_textbox(text='aaa')
        textbox._original_text = 'aaa'
        textbox._text = 'a'

        result = textbox._map_cursor_pos_to_wrapped_text(2)

        assert result == len(textbox._text)

    def test_get_line_height_of_a_freetype_font(self):
        """A freetype font (no get_linesize) gives its measured ink height, not its point size."""
        textbox = self._make_textbox()
        assert not hasattr(textbox.font, 'get_linesize')
        assert textbox._get_line_height() == ink_extent(font=textbox.font).height
        assert textbox._get_line_height() != int(textbox.font.size)

    def test_a_new_font_is_measured_again(self):
        """The kept extent belongs to the font it was measured for: a new font gets its own."""
        textbox = self._make_textbox()
        freetype_height = textbox._get_line_height()
        textbox.font = _pygame_font()
        assert textbox._get_line_height() == ink_extent(font=textbox.font).height
        assert textbox._get_line_height() != freetype_height

    def test_get_line_height_of_a_pygame_font(self):
        """A pygame.font font's measured ink height: 18 for Vera 14, where it states 17."""
        textbox = self._make_textbox()
        textbox.font = _pygame_font()
        assert textbox._get_line_height() == ink_extent(font=textbox.font).height == 18

    def test_box_built_with_a_pygame_font_sizes_its_lines_from_it(self, mocker):
        """A text box made while the default font is a pygame.font font uses its line size."""
        font = _pygame_font()
        mocker.patch('glitchygames.fonts.FontManager.get_font', return_value=font)

        textbox = _small_multiline_text_box(text='Line1\nLine2')

        assert textbox.visible_lines == (100 - 10) // ink_extent(font=font).height

    @pytest.mark.draws_frames
    def test_click_with_a_pygame_font_picks_the_line_from_its_line_size(self):
        """A click on the second line of a pygame.font text box puts the cursor on that line."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Line1\nLine2\nLine3'))
            textbox.font = _pygame_font()
            line_height = ink_extent(font=textbox.font).height

            stage.mouse_down((TEST_X + 5 + 1, TEST_Y + 5 + line_height + 2))

            assert textbox.cursor_pos == len('Line1\n')

    def test_get_line_height_refuses_a_font_that_names_none(self):
        """A font of neither kind is refused, never given a guessed 24-pixel line."""
        textbox = self._make_textbox()
        textbox.font = _FontWithoutSize(textbox.font)
        with pytest.raises(TypeError, match='line height'):
            textbox._get_line_height()


class TestMultiLineTextBoxScrolling:
    """Test MultiLineTextBox auto-scroll and cursor visibility."""

    @staticmethod
    def _make_textbox_with_many_lines():
        """Create a MultiLineTextBox with many lines for scrolling tests.

        Returns:
            MultiLineTextBox: A configured text box with 30 lines.

        """
        return _small_multiline_text_box(
            text='\n'.join(f'Line {index}' for index in range(30)), height=60
        )

    def test_auto_scroll_when_cursor_below_visible(self):
        """Test auto-scroll adjusts when cursor is below visible area."""
        textbox = self._make_textbox_with_many_lines()
        textbox.is_active = True
        textbox.scroll_offset = 0
        # Move cursor to last line
        textbox.cursor_pos = len(textbox._original_text)
        line_height = textbox._get_line_height()
        # Render should auto-scroll
        textbox._render_visible_lines((255, 255, 255), line_height)
        assert textbox.scroll_offset == 30 - textbox.visible_lines
        assert textbox.scrollbar.scroll_offset == textbox.scroll_offset

    def test_auto_scroll_when_cursor_above_visible(self):
        """Test auto-scroll adjusts when cursor is above visible area."""
        textbox = self._make_textbox_with_many_lines()
        textbox.is_active = True
        textbox.scroll_offset = 20  # Scrolled down
        textbox.cursor_pos = 0  # Cursor at beginning
        textbox._render_visible_lines((255, 255, 255), textbox._get_line_height())
        assert textbox.scroll_offset == 0

    def test_cursor_not_in_visible_range_not_drawn(self):
        """Test cursor is not drawn when outside visible range."""
        textbox = self._make_textbox_with_many_lines()
        textbox.is_active = True
        textbox.cursor_visible = True
        textbox.scroll_offset = 20  # Scrolled far down
        textbox.cursor_pos = 0  # Cursor at top
        textbox.cursor_blink_time = clock.frame_clock_milliseconds()
        textbox.image.fill((0, 0, 0, 255))

        textbox._update_cursor_blink(clock.frame_clock_milliseconds(), textbox._get_line_height())

        assert _pixel_count_of(textbox.image, textbox.cursor_color) == 0

    def test_cursor_in_visible_range_is_drawn(self):
        """A visible cursor on a visible line is drawn as a vertical line."""
        textbox = self._make_textbox_with_many_lines()
        textbox.is_active = True
        textbox.cursor_visible = True
        textbox.scroll_offset = 0
        textbox.cursor_pos = 0
        textbox.cursor_blink_time = clock.frame_clock_milliseconds()
        textbox.image.fill((0, 0, 0, 255))

        textbox._update_cursor_blink(clock.frame_clock_milliseconds(), textbox._get_line_height())

        # The cursor runs 20 pixels down from (5, 5), two pixels wide
        assert _pixel_count_of(textbox.image, textbox.cursor_color, (3, 5, 4, 21)) >= 21

    def test_cursor_blink_hides_the_cursor_after_the_blink_rate(self):
        """After cursor_blink_rate milliseconds the cursor toggles off and is not drawn."""
        textbox = self._make_textbox_with_many_lines()
        textbox.is_active = True
        textbox.cursor_visible = True
        textbox.scroll_offset = 0
        textbox.cursor_pos = 0
        textbox.cursor_blink_time = clock.frame_clock_milliseconds()
        textbox.image.fill((0, 0, 0, 255))

        textbox._update_cursor_blink(
            clock.frame_clock_milliseconds() + textbox.cursor_blink_rate, textbox._get_line_height()
        )

        assert textbox.cursor_visible is False
        assert _pixel_count_of(textbox.image, textbox.cursor_color) == 0


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxMouseEvents:
    """Test MultiLineTextBox mouse event handlers."""

    @pytest.fixture
    def stage(self):
        """The running stage.

        Yields:
            RunningWidgets: The stage.
        """
        with running_widgets() as stage:
            yield stage

    @staticmethod
    def _make_textbox(text='Hello World'):
        """Create a MultiLineTextBox for testing.

        Returns:
            MultiLineTextBox: A configured text box for testing.

        """
        return _small_multiline_text_box(text=text)

    @pytest.mark.draws_frames
    def test_mouse_down_on_scrollbar(self):
        """A click on the scrollbar's track jumps the scroll offset there (no activation)."""
        with running_widgets() as stage:
            textbox = stage.place(
                _stage_small_text_box(
                    stage, text='\n'.join(f'Line {index}' for index in range(30)), height=60
                )
            )
            textbox.scroll_offset = 0
            textbox.scrollbar.update(30, textbox.visible_lines, 0)
            stage.run_frame()
            scrollbar = textbox.scrollbar
            # The bottom of the track, below the thumb
            track_bottom = (
                TEST_X + scrollbar.x + scrollbar.width // 2,
                TEST_Y + scrollbar.y + scrollbar.height - 1,
            )

            stage.mouse_down(track_bottom)

            assert textbox.scroll_offset == int(scrollbar.scroll_offset)
            assert textbox.scroll_offset > 0
            assert textbox.is_active is False
            stage.mouse_up(track_bottom)

    def test_mouse_down_outside_deactivates(self):
        """Test clicking outside textbox deactivates it (the box's own outside-press branch).

        Called by hand: the engine never hands a press to a sprite it is not over, and a press
        elsewhere reaches the box only as the scene taking its focus
        (``test_a_press_away_from_the_box_takes_its_focus``). The handler's own bounds check.
        """
        textbox = self._make_textbox()
        textbox.is_active = True
        far_away = (textbox.rect.right + 500, textbox.rect.bottom + 500)
        textbox.on_left_mouse_button_down_event(_mouse_event(pygame.MOUSEBUTTONDOWN, far_away))
        assert textbox.is_active is False
        assert pygame.key.get_repeat() == (0, 0)

    @pytest.mark.draws_frames
    def test_a_press_away_from_the_box_takes_its_focus(self):
        """A click away from an active box ends its editing: the scene takes the focus from it."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Hello World'))
            textbox.activate()
            assert pygame.key.get_repeat() != (0, 0)

            stage.click((textbox.rect.right + 300, textbox.rect.bottom + 200))

            assert textbox.is_active is False
            assert pygame.key.get_repeat() == (0, 0)

    @pytest.mark.draws_frames
    def test_mouse_down_on_the_first_character_puts_the_cursor_before_it(self):
        """A click on the left half of the first character puts the cursor at 0."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Hello World'))

            stage.mouse_down((TEST_X + 5 + 1, TEST_Y + 8))

            assert textbox.is_active is True
            assert textbox.cursor_pos == 0

    @pytest.mark.draws_frames
    def test_mouse_down_past_the_end_of_a_line_puts_the_cursor_at_its_end(self):
        """A click right of a line's text puts the cursor at the end of that line."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Hello World'))
            textbox.cursor_pos = 0

            stage.mouse_down((TEST_X + TEST_WIDTH - 20, TEST_Y + 8))

            assert textbox.cursor_pos == len('Hello World')

    @pytest.mark.draws_frames
    def test_mouse_down_in_the_middle_of_a_character_puts_the_cursor_before_it(self, stage):
        """A click on the middle of 'W' (character 6 of 'Hello World') puts the cursor at 6."""
        textbox = stage.place(_stage_small_text_box(stage, text='Hello World'))
        text = 'Hello World'
        advances = [
            character_metrics[4]
            for character_metrics in textbox.font.get_metrics(text)
            if character_metrics is not None
        ]
        assert len(advances) == len(text)  # The default font has every glyph of the text
        # The text is drawn from its first ink column (the first glyph's left bearing)
        left_bearing = textbox.font.get_rect(text).x
        w_middle = sum(advances[:6]) + advances[6] / 2 - left_bearing

        stage.mouse_down((TEST_X + 5 + int(w_middle), TEST_Y + 8))

        assert textbox.cursor_pos == 6

    @pytest.mark.draws_frames
    def test_mouse_down_on_the_second_line_at_the_fonts_line_height(self):
        """A click one font line down lands on the second line (the freetype font's height)."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='first\nsecond'))
            font_line_height = ink_extent(font=textbox.font).height

            stage.mouse_down((TEST_X + 5, TEST_Y + 5 + font_line_height + 1))

            assert textbox.is_active is True
            assert textbox.cursor_pos == len('first\n')


class TestMultiLineTextBoxDeleteSelection:
    """Test MultiLineTextBox _handle_delete_selection path."""

    @pytest.mark.draws_frames
    def test_delete_key_with_selection(self):
        """Test delete key with active selection removes selected text."""
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Hello World'))
            textbox.activate()
            textbox.selection_start = 5
            textbox.selection_end = 11
            stage.type_key(pygame.K_DELETE)
            assert textbox.text == 'Hello'
            assert textbox.cursor_pos == 5


class TestMultiLineTextBoxHoverExit:
    """Test MultiLineTextBox mouse motion hover exit."""

    def test_mouse_exit_clears_hover(self):
        """Test mouse motion outside textbox clears hover state.

        Called by hand: the engine never hands a sprite a motion outside it (the mouse manager
        sends the motion to the sprite under the pointer), so this branch is reached only from
        an owner that hands every motion to every sprite (Bitmappy's editor). The handler's own
        contract; the pointer leaving the box on a running stage is
        ``test_the_pointer_leaving_the_box_clears_its_hover``.
        """
        textbox = _small_multiline_text_box(text='')
        textbox.is_hovered = True
        textbox.on_mouse_motion_event(_mouse_event(pygame.MOUSEMOTION, (9999, 9999)))
        assert textbox.is_hovered is False
        assert textbox.dirty == 1


class TestMultiLineTextBoxMouseWheel:
    """Test MultiLineTextBox mouse wheel scrolling."""

    @pytest.mark.draws_frames
    def test_the_pointer_leaving_the_box_clears_its_hover(self):
        """The pointer moved over the box and away again: the box is drawn as not hovered.

        It stayed hovered: it cleared its hover only on a motion outside itself, which the engine
        never hands it. It now clears it when the mouse manager unfocuses it
        (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md).
        """
        with running_widgets() as stage:
            textbox = stage.place(_stage_small_text_box(stage, text='Hello'))
            stage.move_mouse((TEST_X + 50, TEST_Y + 30))
            assert textbox.is_hovered is True

            stage.move_mouse((700, 400))
            stage.settle()

            assert textbox.is_hovered is False

    @staticmethod
    def _many_line_textbox():
        """Build a 60-pixel-tall text box holding 30 lines.

        Returns:
            MultiLineTextBox: The text box.
        """
        return _small_multiline_text_box(
            text='\n'.join(f'Line {index}' for index in range(30)), height=60
        )

    def test_mouse_wheel_pygame19_scroll_up(self):
        """Test mouse wheel with button 4 (scroll up) in pygame 1.9 style.

        Called by hand: the engine never hands the wheel handler a button press (a turn arrives
        as MOUSEWHEEL; a notch's press and release reach nobody when a box takes the wheel).
        The handler's own contract for the older event shape.
        """
        textbox = self._many_line_textbox()
        textbox.scroll_offset = 10
        _install_frame_input(mouse_position=(TEST_X + 5, TEST_Y + 5))
        # A pygame 1.9 wheel event: a button press without a 'y'
        event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=4, pos=(TEST_X + 5, TEST_Y + 5))
        textbox.on_mouse_wheel_event(event)
        assert textbox.scroll_offset == 7
        assert textbox.scrollbar.scroll_offset == 7

    def test_mouse_wheel_pygame19_scroll_down(self):
        """Test mouse wheel with button 5 (scroll down) in pygame 1.9 style.

        Called by hand: see ``test_mouse_wheel_pygame19_scroll_up``.
        """
        textbox = self._many_line_textbox()
        textbox.scroll_offset = 5
        _install_frame_input(mouse_position=(TEST_X + 5, TEST_Y + 5))
        event = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=5, pos=(TEST_X + 5, TEST_Y + 5))
        textbox.on_mouse_wheel_event(event)
        assert textbox.scroll_offset == 8

    @pytest.mark.draws_frames
    def test_mouse_wheel_scrolls_three_lines_per_notch(self):
        """A pygame 2 wheel event scrolls three lines per notch, clamped to the text."""
        with running_widgets() as stage:
            textbox = stage.place(
                _stage_small_text_box(
                    stage, text='\n'.join(f'Line {index}' for index in range(30)), height=60
                )
            )
            textbox.scroll_offset = 5

            stage.turn_wheel(notches=-1, at=(TEST_X + 5, TEST_Y + 5))
            assert textbox.scroll_offset == 8

            stage.turn_wheel(notches=10, at=(TEST_X + 5, TEST_Y + 5))
            assert textbox.scroll_offset == 0

    def test_mouse_wheel_away_from_the_box_does_not_scroll(self):
        """A wheel turned while the mouse is elsewhere leaves the text box alone.

        Called by hand: the engine hands the wheel only to a box under the pointer
        (``TAKES_MOUSE_WHEEL``). The handler's own check of the pointer.
        """
        textbox = self._many_line_textbox()
        textbox.scroll_offset = 5
        _install_frame_input(mouse_position=(700, 500))

        textbox.on_mouse_wheel_event(MouseWheelEvent(pygame.MOUSEWHEEL, x=0, y=1))

        assert textbox.scroll_offset == 5


class TestConfirmationDialogPanelWithAPygameFont:
    """The confirmation dialog's panel drawn with a pygame.font font (--font-system pygame)."""

    def test_the_panel_draws_its_text_and_labels_with_a_pygame_font(self, mocker):
        """The title, message and every button label are drawn with a pygame.font font.

        Its render returns a surface (freetype's returns a surface and a rect); the panel
        still sizes itself to the text and draws all of it.
        """
        from glitchygames.ui.dialogs import ConfirmationDialogPanel

        # A pygame.font font: its render returns only the surface
        surface_only_font = pygame.font.Font(None, 24)
        mocker.patch('glitchygames.fonts.FontManager.get_font', return_value=surface_only_font)

        panel = ConfirmationDialogPanel(
            title='Delete?',
            message='It cannot be undone.',
            labels=['Delete', 'Cancel'],
            center=(200, 150),
            groups=pygame.sprite.LayeredDirty(),
        )

        text_area = (0, 0, panel.rect.width, panel.button_rects[0].top)
        assert _lit_pixel_count(panel.image, text_area) > 0
        for button_rect in panel.button_rects:
            assert _lit_pixel_count(panel.image, button_rect) > 0


class TestTextWidgetsWithRealSurfaces:
    """TextSprite and TextBoxSprite on real surfaces and fonts."""

    def test_text_sprite_renders_with_a_pygame_font(self, mocker):
        """A pygame.font.Font (no render_to) renders through the pygame.font path."""
        pygame_font = pygame.font.Font(None, 24)
        mocker.patch('glitchygames.fonts.FontManager.get_font', return_value=pygame_font)
        text_sprite = TextSprite(
            x=0,
            y=0,
            width=60,
            height=30,
            background_color=(0, 0, 0),
            text_color=(255, 255, 255),
            text='W',
        )

        text_sprite.update_text('W')

        assert _lit_pixel_count(text_sprite.image) > 0


class _SliderOwner:
    """A slider's owner: its callbacks record each change and give the text box's format."""

    def __init__(self, *, input_format: str = DECIMAL_INPUT_FORMAT) -> None:
        """Start with no changes, in the given text box format."""
        self.input_format = input_format
        self.changes: list[tuple[object, int]] = []

    def changed(self, slider: SliderSprite) -> None:
        """Record the slider's name and value as they are now."""
        self.changes.append((slider.name, slider.value))

    def current_input_format(self) -> str:
        """Give the text box's format.

        Returns:
            str: The format.
        """
        return self.input_format


class _ParentWithTheOldSliderNames:
    """A parent with the names a slider once used on it: none may be touched."""

    def __init__(self) -> None:
        """Nothing used yet."""
        self.uses: list[str] = []

    @property
    def slider_input_format(self) -> str:
        """Record the read and give the hex format."""
        self.uses.append('slider_input_format')
        return HEX_INPUT_FORMAT

    def on_slider_event(self, event: HashableEvent, trigger: HashableEvent) -> None:
        """Record the call."""
        del event, trigger
        self.uses.append('on_slider_event')


def _key_event(*, key: int, unicode: str) -> KeyEvent:
    """Build a key down event.

    Returns:
        HashableEvent: The event.

    """
    return KeyEvent(pygame.KEYDOWN, key=key, unicode=unicode, mod=0)


class TestChannelFormatAndParse:
    """The one formatter and parser of slider text box values."""

    @pytest.mark.parametrize(
        ('value', 'input_format', 'expected_text'),
        [
            (255, DECIMAL_INPUT_FORMAT, '255'),
            (255, HEX_INPUT_FORMAT, 'FF'),
            (5, HEX_INPUT_FORMAT, '05'),
        ],
    )
    def test_format_channel(self, value, input_format, expected_text):
        """Decimal is plain digits; hex is two upper-case digits."""
        assert format_channel(value, input_format) == expected_text

    @pytest.mark.parametrize(
        ('text', 'input_format', 'expected_value'),
        [
            ('200', DECIMAL_INPUT_FORMAT, 200),
            (' 10 ', DECIMAL_INPUT_FORMAT, 10),
            ('10', HEX_INPUT_FORMAT, 16),
            ('ff', DECIMAL_INPUT_FORMAT, 255),
            ('FF', HEX_INPUT_FORMAT, 255),
            ('', DECIMAL_INPUT_FORMAT, None),
            ('   ', HEX_INPUT_FORMAT, None),
            ('256', DECIMAL_INPUT_FORMAT, None),
            ('-1', DECIMAL_INPUT_FORMAT, None),
            ('xyz', DECIMAL_INPUT_FORMAT, None),
        ],
    )
    def test_parse_channel(self, text, input_format, expected_value):
        """Valid text gives its value; empty, unparsable or out-of-range text gives None."""
        assert parse_channel(text, input_format) == expected_value


class TestSliderSpriteOnTheRealDisplay:
    """SliderSprite with real surfaces and a real owner (no pygame mocks)."""

    @staticmethod
    def _slider(*, parent=None, owner=None, name='R', groups=None):
        """Build a 256-pixel slider at (10, 20), in the groups given (a running stage's).

        Returns:
            SliderSprite: The slider.

        """
        return SliderSprite(
            x=10,
            y=20,
            width=256,
            height=9,
            name=name,
            parent=parent,
            groups=groups,
            on_change=None if owner is None else owner.changed,
            get_input_format=None if owner is None else owner.current_input_format,
        )

    def test_the_parent_is_kept(self):
        """The parent given to the slider is its parent."""
        parent = _SliderOwner()

        assert self._slider(parent=parent).parent is parent

    @pytest.mark.draws_frames
    def test_without_callbacks_the_parents_names_are_never_looked_up(self, caplog):
        """A change is logged and shown in decimal, whatever names the parent has."""
        parent = _ParentWithTheOldSliderNames()
        with running_widgets() as stage:
            slider = stage.place(self._slider(parent=parent, groups=stage.groups))

            with caplog.at_level('INFO', logger='game'):
                stage.click((slider.rect.right - 1, 24))

            assert parent.uses == []
            assert slider.value == 255
            assert slider.text_sprite.text == '255'
            assert 'Slider R changed to 255 but has no on_change' in caplog.text

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('how', ['press', 'drag', 'typed text'])
    def test_on_change_may_remove_the_slider(self, how):
        """The slider touches nothing after its callback: its sprites stay as it left them."""
        states_the_callback_left: list[dict[str, object]] = []

        def remove(changed_slider: SliderSprite) -> None:
            changed_slider.dragging = False
            changed_slider.original_value = -1
            for sprite in sprites:
                sprite.kill()
                sprite.dirty = 0
                states_the_callback_left.append(dict(vars(sprite)))

        with running_widgets() as stage:
            slider = stage.place(self._slider(groups=stage.groups))
            sprites = (slider, slider.slider_knob, slider.text_sprite)

            if how == 'press':
                slider.on_change = remove
                stage.mouse_down((100, 24))
            elif how == 'drag':
                stage.move_mouse((20, 24))
                stage.mouse_down((20, 24))
                assert slider.dragging is True
                slider.on_change = remove
                stage.move_mouse((100, 24), buttons=(1, 0, 0))
            else:
                stage.mouse_down(slider.text_sprite.rect.center)
                stage.mouse_up(slider.text_sprite.rect.center)
                assert slider.text_sprite.is_active is True
                stage.type_text('42')
                slider.on_change = remove
                stage.run_frame(
                    key_event(event_type=pygame.KEYDOWN, key=pygame.K_RETURN, unicode='\r')
                )

            assert [dict(vars(sprite)) for sprite in sprites] == states_the_callback_left
            assert [sprite.groups() for sprite in sprites] == [[], [], []]

    def test_value_setter_writes_text_in_the_owners_format(self):
        """Setting the value shows it in hex on the hex tab and ends text editing."""
        slider = self._slider(owner=_SliderOwner(input_format=HEX_INPUT_FORMAT))
        slider.text_sprite.is_active = True

        slider.value = 171

        assert slider.text_sprite.text == 'AB'
        assert slider.text_sprite.is_active is False

    def test_value_setter_writes_decimal_without_get_input_format(self):
        """A slider without get_input_format shows decimal text."""
        slider = self._slider()

        slider.value = 171

        assert slider.text_sprite.text == '171'

    @pytest.mark.draws_frames
    def test_enter_commits_the_typed_text_and_calls_on_change(self):
        """Typing digits then Enter sets the value and calls on_change once."""
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(self._slider(owner=owner, groups=stage.groups))
            stage.mouse_down(slider.text_sprite.rect.center)
            stage.mouse_up(slider.text_sprite.rect.center)
            assert slider.text_sprite.is_active is True

            stage.type_text('42')
            stage.type_key(pygame.K_RETURN, unicode='\r')

            assert slider.value == 42
            assert slider.original_value == 42
            assert slider.text_sprite.is_active is False
            assert owner.changes == [('R', 42)]

    def test_invalid_text_is_restored_without_calling_on_change(self):
        """Out-of-range text restores the original value and calls nothing."""
        owner = _SliderOwner()
        slider = self._slider(owner=owner)
        slider.value = 7
        slider.original_value = 7
        slider.text_sprite.is_active = True
        slider.text_sprite.text = '999'

        slider.commit_text()

        assert slider.value == 7
        assert slider.text_sprite.text == '7'
        assert slider.text_sprite.is_active is False
        assert owner.changes == []

    def test_commit_without_a_parent_sets_the_value(self):
        """A slider without a parent still takes committed text."""
        slider = self._slider()
        slider.text_sprite.is_active = True
        slider.text_sprite.text = '9'

        slider.commit_text()

        assert slider.value == 9

    @pytest.mark.draws_frames
    def test_click_and_drag_set_the_value_and_call_on_change(self):
        """A click at the right end gives 255, a drag past the left end gives 0.

        The drag stopped short of 0 once the pointer left the slider: the slider followed the
        motion, which only the sprite under the pointer gets. It now follows the drag, which the
        scene hands to it wherever the pointer is
        (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md).
        """
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(self._slider(owner=owner, groups=stage.groups))
            right_end = (slider.rect.right - 1, 24)

            stage.move_mouse(right_end)
            stage.mouse_down(right_end)
            # Left of the slider, which starts at x=10: the drag holds it at 0
            stage.move_mouse((0, 24), buttons=(1, 0, 0))
            stage.mouse_up((0, 24))
            stage.move_mouse((200, 24))

            assert owner.changes == [('R', 255), ('R', 0)]
            assert slider.value == 0
            assert slider.slider_knob.rect.x == slider.min_x

    @pytest.mark.draws_frames
    def test_click_and_drag_to_the_left_end_set_the_value_and_call_on_change(self):
        """A click at the right end gives 255, a drag to the slider's left end gives 0."""
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(self._slider(owner=owner, groups=stage.groups))
            right_end = (slider.rect.right - 1, 24)

            stage.move_mouse(right_end)
            stage.mouse_down(right_end)
            stage.move_mouse((slider.min_x, 24), buttons=(1, 0, 0))
            stage.mouse_up((slider.min_x, 24))
            stage.move_mouse((200, 24))

            assert owner.changes == [('R', 255), ('R', 0)]
            assert slider.value == 0
            assert slider.slider_knob.rect.x == slider.min_x

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(('other_button', 'held'), [(2, (1, 1, 0)), (3, (1, 0, 1))])
    def test_each_drag_step_calls_on_change_once_with_another_button_held(self, other_button, held):
        """Left and another button both pressed on the slider: each step of the drag, one change.

        The mouse manager hands a drag of each held button, and the scene hands both to the
        slider, as both presses went to it. The slider follows the left one only
        (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md), so on_change is
        called once a step, as it was when the slider followed the motion.
        """
        owner = _SliderOwner()
        with running_widgets() as stage:
            slider = stage.place(self._slider(owner=owner, groups=stage.groups))
            right_end = (slider.rect.right - 1, 24)
            stage.move_mouse(right_end)
            stage.mouse_down(right_end)
            stage.mouse_down(right_end, button=other_button)
            assert owner.changes == [('R', 255)]

            for step_x in (200, 120, 0):
                stage.move_mouse((step_x, 24), buttons=held)
            stage.mouse_up((0, 24), button=other_button)
            stage.mouse_up((0, 24))

            assert len(owner.changes) == 1 + 3
            assert owner.changes[-1] == ('R', 0)
            assert slider.value == 0

    def test_click_off_the_slider_changes_nothing(self):
        """A click outside the slider's rect leaves its value and sends no event.

        Called by hand: the engine never hands a press to a sprite it is not over (the scene
        finds the sprites under it). The handler's own bounds check.
        """
        owner = _SliderOwner()
        slider = self._slider(owner=owner)

        slider.on_left_mouse_button_down_event(
            MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=(5, 5), button=1),
        )

        assert slider.dragging is False
        assert owner.changes == []

    @pytest.mark.parametrize(
        ('name', 'right_end_color'),
        [('R', (255, 0, 0)), ('G', (0, 255, 0)), ('B', (0, 0, 255)), ('A', (255, 255, 255))],
    )
    def test_gradient_runs_to_the_channel_color(self, name, right_end_color):
        """Each slider draws a gradient from black to its channel's color."""
        slider = self._slider(name=name)

        slider.update()

        assert tuple(slider.image.get_at((0, 4)))[:3] == (0, 0, 0)
        assert all(
            abs(channel - expected) <= 1
            for channel, expected in zip(
                tuple(slider.image.get_at((255, 4)))[:3], right_end_color, strict=True
            )
        )


class TestColorWellSpriteOnTheRealDisplay:
    """ColorWellSprite with real surfaces (no pygame mocks)."""

    @pytest.mark.draws_frames
    def test_click_changes_nothing(self, mocker):
        """The color well only shows the color; a click leaves it as it was."""
        with running_widgets() as stage:
            color_well = stage.place(
                ColorWellSprite(x=10, y=20, width=50, height=30, name='Well', groups=stage.groups)
            )
            color_well.active_color = (1, 2, 3, 4)
            pressed = mocker.spy(color_well, 'on_left_mouse_button_down_event')

            stage.click((35, 35))

            assert pressed.call_count == 1
            assert color_well.active_color == (1, 2, 3, 4)
            assert color_well.callbacks == {}

    def test_update_draws_the_color_inside_a_border(self):
        """The well draws its color inside a one-pixel border."""
        color_well = ColorWellSprite(x=10, y=20, width=50, height=30, name='Well')
        color_well.active_color = (200, 100, 50)

        color_well.update()

        assert tuple(color_well.image.get_at((0, 0))) == (128, 128, 255, 255)
        assert tuple(color_well.image.get_at((25, 15))) == (200, 100, 50, 255)


def _first_letter_bottom_row(surface):
    """Return the bottom row of the first letter's ink on a surface (alpha or white text).

    The first letter must have no descender, so its bottom row is the text's baseline.

    Returns:
        int: The row.
    """
    width, height = surface.get_size()
    lit_columns = [
        x
        for x in range(width)
        if any(
            surface.get_at((x, y)).a > 0 and surface.get_at((x, y))[:3] != (0, 0, 0)
            for y in range(height)
        )
    ]
    first_letter_columns = range(lit_columns[0], lit_columns[0] + 5)
    return max(
        y
        for x in first_letter_columns
        for y in range(height)
        if surface.get_at((x, y)).a > 0
        and sum(surface.get_at((x, y))[:3]) > LIT_CHANNEL_THRESHOLD * 3
    )


class TestLabelsShareOneBaseline:
    """Gap: labels were centered on their ink, so the baseline moved with the letters (1px)."""

    @pytest.mark.parametrize(
        ('plain', 'with_descenders'),
        [('Save', 'Sgyp'), ('Load', 'Lgyp'), ('New', 'Ngyp'), ('Create', 'Cgyp'), ('1/1', '1gyp')],
    )
    @pytest.mark.parametrize('transparent', [False, True])
    @pytest.mark.parametrize('font_system', ['auto', 'freetype', 'pygame'])
    def test_labels_with_different_letters_sit_on_one_row(
        self, plain, with_descenders, transparent, font_system
    ):
        FontManager.set_font_system(font_system=font_system)
        background = (0, 0, 0, 0) if transparent else (0, 0, 0)
        first = _text_sprite(text=plain, background_color=background, text_color=(255, 255, 255))
        second = _text_sprite(
            text=with_descenders, background_color=background, text_color=(255, 255, 255)
        )

        assert _first_letter_bottom_row(first.image) == _first_letter_bottom_row(second.image)


def _move_right(widget):
    widget.x = 30


def _move_down(widget):
    widget.y = 50


def _recolor(widget):
    widget.active_color = (10, 200, 30)


@pytest.mark.parametrize(
    ('make_widget', 'change'),
    [
        (_button, _move_right),
        (_button, _move_down),
        (_color_well, _recolor),
    ],
    ids=['button x', 'button y', 'color well color'],
)
def test_a_pinned_widget_stays_pinned(make_widget, change):
    """A widget a game pins at dirty 2 is still at 2 after the change; a clean one is marked 1.

    bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md
    """
    pinned = make_widget()
    pinned.dirty = 2
    clean = make_widget()
    clean.dirty = 0

    change(pinned)
    change(clean)

    assert pinned.dirty == 2
    assert clean.dirty == 1


def _stage_checkbox(stage):
    """Make the 20 by 20 checkbox at (10, 20) on a running stage.

    Returns:
        CheckboxSprite: The checkbox.
    """
    return CheckboxSprite(x=10, y=20, width=20, height=20, name='TestCheckbox', groups=stage.groups)


@pytest.mark.draws_frames
@pytest.mark.parametrize('pinned', [True, False], ids=['pinned', 'clean'])
@pytest.mark.parametrize(
    ('make_widget', 'released'),
    [
        (_stage_button, False),
        (_stage_button, True),
        (_stage_checkbox, True),
        (_stage_text_box_sprite, False),
        (_stage_text_box_sprite, True),
    ],
    ids=['button press', 'button release', 'checkbox toggle', 'text box press', 'text box release'],
)
def test_a_pinned_widget_pressed_on_the_stage_stays_pinned(make_widget, released, pinned):
    """A press or release keeps a widget a game pins at dirty 2 at 2; a clean one is redrawn.

    bugs/2026-11-24-pinned-sprites-stop-redrawing-after-a-frame-change.md
    """
    with running_widgets() as stage:
        widget = stage.place(make_widget(stage))
        point = _inside(widget)
        if released:
            stage.mouse_down(point)
        stage.settle()
        if pinned:
            widget.dirty = 2
        # Drawn over by a widget marked to redraw; kept by one left unmarked
        _fill_the_screen_under(widget)

        if released:
            stage.mouse_up(point)
        else:
            stage.mouse_down(point)

        if pinned:
            assert widget.dirty == 2
        else:
            assert widget.dirty == 0
            assert stage.screen_rgb(point) != PLACEHOLDER_FILL
        if not released:
            stage.mouse_up(point)


def _fill_the_screen_under(widget):
    """Paint the screen under a widget with the placeholder fill, so a redraw of it shows."""
    screen = required(pygame.display.get_surface(), what='the display surface')
    screen.fill(PLACEHOLDER_FILL, widget.rect)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_an_input_dialogs_update_keeps_its_pinned_parts_pinned():
    """The dialog marks its text and buttons each update; a part pinned at 2 stays at 2."""
    dialog = _input_dialog()
    parts = (dialog.dialog_text_sprite, dialog.cancel_button, dialog.confirm_button)
    for part in parts:
        part.dirty = 2

    dialog.update()

    assert [part.dirty for part in parts] == [2, 2, 2]

    for part in parts:
        part.dirty = 0

    dialog.update()

    assert [part.dirty for part in parts] == [1, 1, 1]


ARABIC_WORD = 'سلام'
# A name in a sentence: drawn whole by the shaping path, left to right
MIXED_LINE = 'Hi سلام'
SHAPED_POINT_SIZE = 32
TRANSPARENT = (0, 0, 0, 0)


def _arabic_font_path():
    """Return the fixture Arabic face's file (a script subset: no Latin glyphs).

    Returns:
        Path: The file.
    """
    return fixture_font_path(font_id='noto-sans-arabic-regular')


def _shaped(*, font_path, text, color=WHITE):
    """Return what the shaping helper draws for a line of the file at SHAPED_POINT_SIZE.

    Returns:
        pygame.Surface: The shaped line.
    """
    return render_shaped_line(
        font_file=font_path,
        point_size=SHAPED_POINT_SIZE,
        text=text,
        color=color,
        antialias=FontManager.antialias(),
    ).surface


def _transparent_text_sprite(*, text, font_kind, mocker):
    """Build a transparent-backed TextSprite whose default font is the fixture Arabic face.

    Returns:
        TextSprite: The sprite, its text drawn.
    """
    font_path = _arabic_font_path()
    font = (
        pygame.freetype.Font(font_path, SHAPED_POINT_SIZE)
        if font_kind == 'freetype'
        else font_manager_pygame_font(mocker=mocker, font_path=font_path, size=SHAPED_POINT_SIZE)
    )
    mocker.patch.object(FontManager, 'get_font', return_value=font)
    return TextSprite(
        x=0,
        y=0,
        width=300,
        height=100,
        text=text,
        background_color=TRANSPARENT,
        groups=pygame.sprite.LayeredDirty(),
    )


class TestTextSpriteAsksTheShapingHelperFirst:
    """A TextSprite line that needs shaping is the shaping helper's render, centered."""

    @pytest.mark.parametrize('text', [ARABIC_WORD, MIXED_LINE])
    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    def test_a_line_that_needs_shaping_draws_the_shaped_ink(self, mocker, text, font_kind):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)

        sprite = _transparent_text_sprite(text=text, font_kind=font_kind, mocker=mocker)

        assert ink_pixels(surface=sprite.image) == ink_pixels(
            surface=_shaped(font_path=_arabic_font_path(), text=text)
        )

    @pytest.mark.parametrize('editing', [False, True])
    def test_a_shaped_line_on_an_opaque_background_is_the_fill_and_the_shaped_label(
        self, mocker, editing
    ):
        """On the default background (or the darker editing one) the line is the shaped label."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = pygame.freetype.Font(_arabic_font_path(), SHAPED_POINT_SIZE)
        mocker.patch.object(FontManager, 'get_font', return_value=font)
        sprite = TextSprite(
            x=0, y=0, width=300, height=100, text=ARABIC_WORD, groups=pygame.sprite.LayeredDirty()
        )
        sprite.is_active = editing

        sprite.update_text(ARABIC_WORD)

        expected = pygame.Surface((300, 100), pygame.SRCALPHA)
        expected.fill(EDITING_BACKGROUND_COLOR if editing else sprite.background_color)
        label = render_label(font=cast('GameFont', font), text=ARABIC_WORD, color=WHITE)
        label_area = label.get_rect(center=expected.get_rect().center)
        expected.blit(label, label_area)
        assert surface_pixels(surface=sprite.image, area=label_area) == surface_pixels(
            surface=expected, area=label_area
        )
        if not editing:
            # Nothing else is drawn (the editing cursor would be, right of the label)
            assert surface_pixels(surface=sprite.image) == surface_pixels(surface=expected)

    def test_without_shaping_arabic_draws_through_the_sprites_own_render(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)

        sprite = _transparent_text_sprite(text=ARABIC_WORD, font_kind='freetype', mocker=mocker)

        shaped = _shaped(font_path=_arabic_font_path(), text=ARABIC_WORD)
        drawn_ink = sprite.image.get_bounding_rect()
        # Unjoined letters: wider than the joined word (85 against 61 pixels at 32 points)
        assert drawn_ink.width > shaped.get_bounding_rect().width

    @pytest.mark.parametrize('active', [False, True])
    def test_a_latin_line_is_drawn_as_before(self, mocker, active):
        """Latin never reaches the shaping helper and its pixels are the sprite's own render."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        shaping_render = mocker.spy(font_manager_module, 'render_shaped_line')
        sprite = _text_sprite(text='Hello World')
        sprite.is_active = active

        sprite.update_text('Hello World')
        drawn = surface_pixels(surface=sprite.image)
        mocker.patch.object(font_manager_module, 'needs_shaping', return_value=False)
        sprite.update_text('Hello World')

        assert shaping_render.call_count == 0
        assert drawn == surface_pixels(surface=sprite.image)


class TestTextLineAsksTheShapingHelperFirst:
    """A TextLine draws through its TextFont, so a line that needs shaping is shaped."""

    def test_a_text_line_that_needs_shaping_is_the_shaped_render(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font_path = _arabic_font_path()
        font = TextFont(
            font=cast(
                'GameFont',
                font_manager_pygame_font(
                    mocker=mocker, font_path=font_path, size=SHAPED_POINT_SIZE
                ),
            )
        )

        line = TextLine(
            font=font, text=ARABIC_WORD, name='arabic', groups=pygame.sprite.LayeredDirty()
        )

        expected = _shaped(font_path=font_path, text=ARABIC_WORD)
        assert line.rect.size == expected.get_size()
        assert surface_pixels(surface=line.image) == surface_pixels(surface=expected)


class _SceneHandingOverTheWheel(Scene):
    """A game scene that hands the wheel to the sprites: ``Scene`` hands over the rest itself.

    Its handlers call the sprites' handlers as a game's scene does: the engine delivers the wheel
    to the scene, and the scene hands it on. Game code, not a test standing in for a press.
    """

    NAME = 'HandingOverTheWheel'
    VERSION = '1.0'

    @override
    def on_mouse_scroll_up_event(self, event: MouseButtonEvent) -> None:
        for sprite in self.sprites_at_position(pos=event.pos):
            sprite.on_mouse_scroll_up_event(event)

    @override
    def on_mouse_scroll_down_event(self, event: MouseButtonEvent) -> None:
        for sprite in self.sprites_at_position(pos=event.pos):
            sprite.on_mouse_scroll_down_event(event)

    @override
    def on_mouse_wheel_event(self, event: MouseWheelEvent) -> None:
        for sprite in self.all_sprites:
            sprite.on_mouse_wheel_event(event)


# Every widget of glitchygames.ui that is a sprite, built over the point (110, 110)
WIDGET_BUILDERS: dict[str, Callable[[], RootSprite]] = {
    'ButtonSprite': lambda: ButtonSprite(x=100, y=100, width=80, height=30, name='button'),
    'CheckboxSprite': lambda: CheckboxSprite(x=100, y=100, width=30, height=30, name='checkbox'),
    'ColorWellSprite': lambda: ColorWellSprite(x=100, y=100, width=30, height=30, name='well'),
    'ConfirmationDialogPanel': lambda: ConfirmationDialogPanel(
        title='Sure?',
        message='',
        labels=['Yes', 'No'],
        center=(110, 110),
        groups=pygame.sprite.LayeredDirty(),
    ),
    'InputBox': lambda: InputBox(x=100, y=100, width=80, height=30, name='input'),
    'InputDialog': _input_dialog,
    'MenuBar': lambda: _menubar(x=100, y=100),
    'MenuItem': lambda: _menu_item(x=100, y=100),
    'MultiLineTextBox': _multiline_text_box,
    'SliderSprite': lambda: SliderSprite(x=100, y=105, width=200, height=10, name='slider'),
    'TabControlSprite': lambda: TabControlSprite(x=100, y=100, width=100, height=30, name='tabs'),
    'TextBoxSprite': lambda: TextBoxSprite(x=100, y=100, width=80, height=30, name='box'),
    'TextLine': lambda: TextLine(
        font=_pygame_font(),
        text='A line of text',
        name='line',
        groups=pygame.sprite.LayeredDirty(),
        topleft=(100, 105),
    ),
    'TextSprite': lambda: TextSprite(x=100, y=100, width=80, height=30, name='text'),
}
POINT_OVER_EVERY_WIDGET = (110, 110)
MOUSE_BUTTONS = {'left': 1, 'middle': 2, 'right': 3, 'wheel up': 4, 'wheel down': 5}


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestEveryWidgetTakesTheWholeMouse:
    """A widget that takes a press takes its release and the wheel too, whatever the button."""

    def test_every_widget_class_has_a_builder(self):
        """A new widget joins the sweep: it fails here until it has a builder above."""
        for module_info in pkgutil.iter_modules(
            glitchygames.ui.__path__, prefix='glitchygames.ui.'
        ):
            importlib.import_module(module_info.name)
        widget_names: set[str] = set()
        pending = list(RootSprite.__subclasses__())
        while pending:
            sprite_class = pending.pop()
            pending.extend(sprite_class.__subclasses__())
            if sprite_class.__module__.startswith('glitchygames.ui.'):
                widget_names.add(sprite_class.__name__)

        assert widget_names == set(WIDGET_BUILDERS)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('button', MOUSE_BUTTONS.values(), ids=MOUSE_BUTTONS.keys())
    @pytest.mark.parametrize('widget_name', WIDGET_BUILDERS)
    def test_a_press_its_release_and_the_wheel_raise_nothing(self, widget_name, button, mocker):
        """Real events through the real frame loop: the widget under the pointer gets each.

        But for a widget that takes the wheel (``TAKES_MOUSE_WHEEL``): a notch's press and release
        are its turn's, so they reach nobody.
        """
        from glitchygames.replay.tools.golden_traces import FRAME_SECONDS, golden_game

        # The pointer is where the events are, as on a real display
        mocker.patch('pygame.mouse.get_pos', return_value=POINT_OVER_EVERY_WIDGET)
        with golden_game(scene_class=_SceneHandingOverTheWheel, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneHandingOverTheWheel)
            assert scene.options['no_unhandled_events'] is True
            widget = WIDGET_BUILDERS[widget_name]()
            scene.all_sprites.add(widget)
            assert widget in scene.sprites_at_position(pos=POINT_OVER_EVERY_WIDGET)
            press = mocker.spy(widget, 'on_mouse_button_down_event')
            release = mocker.spy(widget, 'on_mouse_button_up_event')
            wheel = mocker.spy(widget, 'on_mouse_wheel_event')
            for event in (
                pygame.event.Event(
                    pygame.MOUSEBUTTONDOWN, pos=POINT_OVER_EVERY_WIDGET, button=button
                ),
                pygame.event.Event(
                    pygame.MOUSEBUTTONUP, pos=POINT_OVER_EVERY_WIDGET, button=button
                ),
                pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False, which=0),
            ):
                post_input_event(event)
                manager.dt = FRAME_SECONDS
                manager.run_frame()

            clicks = 0 if widget.TAKES_MOUSE_WHEEL and button in {4, 5} else 1
            assert (press.call_count, release.call_count, wheel.call_count) == (clicks, clicks, 1)


def _rgb_on_screen(position):
    """Return the display's color at a position, RGB only.

    Returns:
        tuple[int, int, int]: The color.
    """
    screen = pygame.display.get_surface()
    assert screen is not None
    return tuple(screen.get_at(position))[:3]


def _inside(sprite):
    """Return a point inside a widget, clear of its border and of a centered label.

    Returns:
        tuple[int, int]: The point.
    """
    return (sprite.rect.x + 3, sprite.rect.y + 3)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAWidgetPressedAndLetGoOfElsewhere:
    """A widget gets the release of its own press wherever it is let go of, and no other release.

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md: a button and a text
    box stayed drawn pressed, and a checkbox ticked on a release whose press it never got.
    """

    @pytest.mark.parametrize('widget_name', ['button', 'text_box'])
    @pytest.mark.parametrize('let_go_over', ['an empty place', 'the checkbox'])
    def test_it_is_drawn_unpressed_again(self, widget_name, let_go_over):
        with golden_game(scene_class=WidgetsGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, WidgetsGame)
            widget = getattr(scene, widget_name)
            manager.run_frame()
            unpressed = _rgb_on_screen(_inside(widget))
            press(manager, widget.rect.center)
            assert _rgb_on_screen(_inside(widget)) != unpressed

            release(
                manager,
                EMPTY_PLACE if let_go_over == 'an empty place' else scene.checkbox.rect.center,
            )
            manager.run_frame()

            assert _rgb_on_screen(_inside(widget)) == unpressed
            assert scene.widgets_held() == []
            assert (scene.clicks, scene.checkbox.checked) == ([], False)

    def test_a_button_let_go_of_over_itself_is_a_click(self):
        with golden_game(scene_class=WidgetsGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, WidgetsGame)

            press(manager, scene.button.rect.center)
            release(manager, (scene.button.rect.right - 2, scene.button.rect.centery))

            assert scene.clicks == ['button']
            assert scene.widgets_held() == []

    @pytest.mark.parametrize(
        ('pressed_on', 'let_go_over', 'ticked'),
        [
            ('checkbox', 'checkbox', True),
            ('checkbox', 'an empty place', False),
            ('button', 'checkbox', False),
            ('an empty place', 'checkbox', False),
        ],
    )
    def test_a_checkbox_ticks_only_when_pressed_and_let_go_of_over_it(
        self, pressed_on, let_go_over, ticked
    ):
        with golden_game(scene_class=WidgetsGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, WidgetsGame)
            places = {
                'checkbox': scene.checkbox.rect.center,
                'button': scene.button.rect.center,
                'an empty place': EMPTY_PLACE,
            }

            press(manager, places[pressed_on])
            release(manager, places[let_go_over])

            assert scene.checkbox.checked is ticked
            assert scene.clicks == []


POINTER_CAPTURE_INVARIANT = 'pointer_capture_invariant'
# The seeds that once failed the invariant (glitchygames/testing/regressed_seeds.py)
SEED_FIXTURES = regressed_seeds.SeedFixtures(
    directory=Path(__file__).resolve().parent / 'fixtures' / 'regressed_seeds'
)
# Each mouse button with its own release handler's name
RELEASE_HANDLERS = {
    1: 'on_left_mouse_button_up_event',
    2: 'on_middle_mouse_button_up_event',
    3: 'on_right_mouse_button_up_event',
}
# Each mouse button with its own drag and drop handlers' names
DRAG_HANDLERS = {
    1: 'on_left_mouse_drag_event',
    2: 'on_middle_mouse_drag_event',
    3: 'on_right_mouse_drag_event',
}
DROP_HANDLERS = {
    1: 'on_left_mouse_drop_event',
    2: 'on_middle_mouse_drop_event',
    3: 'on_right_mouse_drop_event',
}
POINTER_CAPTURE_STEPS = 60


def _places_over_the_widgets(scene):
    """Return where the invariant presses, moves and lets go: each widget, its edges, and nowhere.

    Returns:
        list[tuple[int, int]]: The places.
    """
    places = [EMPTY_PLACE, scrollbar_thumb_center(scene.notes)]
    for widget in (scene.slider, scene.button, scene.checkbox, scene.text_box, scene.notes):
        places.extend([widget.rect.center, widget.rect.topleft, (widget.rect.right + 1, 5)])
    return places


def _run_the_pointer_capture_invariant(*, seed, mocker):
    """Press, move and let go of buttons 1 to 3 at random over the widgets, in real frames.

    Each press's sprites (those under it) get its release exactly once, through the button's own
    handler and the generic one, and no other sprite gets one; once every button is up, no widget
    is dragging or drawn pressed. A click is a left press and its release both over a widget: the
    button reports each, and the checkbox ticks or unticks on each, and on nothing else.

    Drags and drops are captured too
    (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md): each move with
    buttons held hands each held button's press sprites one generic drag and one of the button's
    own, wherever the pointer is, and no other sprite any; a release after a drag hands its
    press's sprites one generic drop and one of the button's own. The slider's value is always
    what its left press and the last left drag since, held to its ends, give. Once the pointer
    is over no widget, none is drawn hovered.
    """
    generator = random.Random(seed)
    with golden_game(scene_class=WidgetsGame, random_seed=1) as manager:
        scene = manager.active_scene
        assert isinstance(scene, WidgetsGame)
        manager.run_frame()
        places = _places_over_the_widgets(scene)
        handler_names = [
            *RELEASE_HANDLERS.values(),
            'on_mouse_button_up_event',
            *DRAG_HANDLERS.values(),
            'on_mouse_drag_event',
            *DROP_HANDLERS.values(),
            'on_mouse_drop_event',
        ]
        spies = {
            (sprite, name): mocker.spy(sprite, name)
            for sprite in scene.all_sprites.sprites()
            for name in handler_names
        }
        expected = _ExpectedReleases(scene=scene, handler_calls=dict.fromkeys(spies, 0))
        held: dict[int, tuple[list[object], tuple[int, int]]] = {}
        for _ in range(POINTER_CAPTURE_STEPS):
            place = generator.choice(places)
            action = generator.choice(['press', 'move', 'release'])
            if action == 'press' and len(held) < len(RELEASE_HANDLERS):
                button = generator.choice([b for b in RELEASE_HANDLERS if b not in held])
                held[button] = (scene.sprites_at_position(pos=place), place)
                expected.count_press(button=button, pressed_at=place)
                press(manager, place, button=button)
            elif action == 'release' and held:
                button = generator.choice(sorted(held))
                expected.count_release(button=button, pressed=held.pop(button), let_go_at=place)
                release(manager, place, button=button)
            else:
                expected.count_move(held=held, moved_to=place)
                buttons_held = tuple(int(b in held) for b in RELEASE_HANDLERS)
                move(manager, place, buttons_held=buttons_held)
            assert scene.slider.value == expected.slider_value
        for button in sorted(held):
            place = generator.choice(places)
            expected.count_release(button=button, pressed=held.pop(button), let_go_at=place)
            release(manager, place, button=button)
        move(manager, EMPTY_PLACE)
        manager.run_frame()

        received = {key: spy.call_count for key, spy in spies.items()}
        assert received == expected.handler_calls
        assert scene.widgets_held() == []
        assert len(scene.clicks) == expected.clicks['button']
        assert scene.checkbox.checked is (expected.clicks['checkbox'] % 2 == 1)
        assert scene.slider.value == expected.slider_value
        assert scene.notes.is_hovered is False
        assert scene.notes.scrollbar.is_hovering is False


class _ExpectedReleases:
    """What the invariant's input should reach: each handler's calls, the clicks, the slider."""

    def __init__(self, *, scene, handler_calls):
        self.scene = scene
        self.handler_calls = handler_calls
        self.clicks = {'button': 0, 'checkbox': 0}
        self.slider_value = scene.slider.value
        self.slider_dragging = False
        # A drop ends a drag: the mouse manager drops at the next release after any held move
        self.dragging = False

    def _slider_value_at(self, x):
        """Return the slider's value for a pointer at x: proportional, held to its ends."""
        slider = self.scene.slider
        x = max(slider.min_x, min(x, slider.max_x))
        return (x - slider.min_x) * 255 // (slider.max_x - slider.min_x)

    def count_press(self, *, button, pressed_at):
        """Count a press: a left one on the slider sets its value and starts its drag."""
        if button == pygame.BUTTON_LEFT and self.scene.slider.rect.collidepoint(pressed_at):
            self.slider_dragging = True
            self.slider_value = self._slider_value_at(pressed_at[0])

    def count_move(self, *, held, moved_to):
        """Count a move: each held button's press sprites get a drag of it, wherever it is."""
        for button, (sprites_pressed, _pressed_at) in held.items():
            self.dragging = True
            for sprite in sprites_pressed:
                self.handler_calls[sprite, DRAG_HANDLERS[button]] += 1
                self.handler_calls[sprite, 'on_mouse_drag_event'] += 1
            if button == pygame.BUTTON_LEFT and self.slider_dragging:
                self.slider_value = self._slider_value_at(moved_to[0])

    def count_release(self, *, button, pressed, let_go_at):
        """Count a release: its press's sprites get it, and it is a click if both are over one.

        After a drag, they get the drop too.
        """
        sprites_pressed, pressed_at = pressed
        for sprite in sprites_pressed:
            self.handler_calls[sprite, RELEASE_HANDLERS[button]] += 1
            self.handler_calls[sprite, 'on_mouse_button_up_event'] += 1
            if self.dragging:
                self.handler_calls[sprite, DROP_HANDLERS[button]] += 1
                self.handler_calls[sprite, 'on_mouse_drop_event'] += 1
        self.dragging = False
        if button != pygame.BUTTON_LEFT:
            return
        self.slider_dragging = False
        for name in self.clicks:
            widget = getattr(self.scene, name)
            if widget.rect.collidepoint(pressed_at) and widget.rect.collidepoint(let_go_at):
                self.clicks[name] += 1


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestEveryPressGetsItsReleaseOnce:
    """Over seeded random presses, moves and releases of buttons 1 to 3, capture holds.

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md (releases) and
    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md (drags, drops, hover).
    """

    @pytest.mark.parametrize(
        'seed_case',
        [
            pytest.param(case, id=str(case))
            for case in SEED_FIXTURES.cases(test=POINTER_CAPTURE_INVARIANT)
        ],
    )
    def test_after_every_run(self, seed_case, request, mocker):
        """A fresh seed each run, then every seed that once failed (a failure reports its seed)."""
        seed = SEED_FIXTURES.resolve(seed_case, node=request.node, test=POINTER_CAPTURE_INVARIANT)

        _run_the_pointer_capture_invariant(seed=seed, mocker=mocker)

    @pytest.mark.parametrize('seed', range(10))
    def test_after_every_run_for_fixed_seeds(self, seed, mocker):
        _run_the_pointer_capture_invariant(seed=seed, mocker=mocker)
