"""Test suite for slider and color well UI components.

This module tests SliderSprite and ColorWellSprite functionality including
slider dragging, text input, value validation, and color well display.
"""

import pygame
import pytest

from glitchygames.checks import required
from glitchygames.events import MouseButtonEvent
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.ui import ColorChannel, ColorWellSprite, MultiLineTextBox, SliderSprite
from glitchygames.ui.checkerboard import CHECKERBOARD_DARK, CHECKERBOARD_LIGHT
from tests.ui.mouse_capture_support import EMPTY_PLACE, WidgetsGame
from tests.ui.running_widgets_support import running_widgets

# Test constants to avoid magic values
TEST_X_POS = 10
TEST_Y_POS = 20
TEST_WIDTH = 200
TEST_HEIGHT = 20
TEST_MIN_VALUE = 0
TEST_MAX_VALUE = 255
TEST_DEFAULT_VALUE = 128
TEST_COLOR_WELL_X = 250
TEST_COLOR_WELL_Y = 20
TEST_COLOR_WELL_WIDTH = 100
TEST_COLOR_WELL_HEIGHT = 60

# Additional constants for magic values
TEST_VALUE_180 = 180
TEST_VALUE_150 = 150
TEST_VALUE_100 = 100
TEST_VALUE_75 = 75
TEST_VALUE_64 = 64
TEST_VALUE_200 = 200
TEST_VALUE_NEGATIVE_10 = -10
TEST_VALUE_300 = 300
KNOB_COLOR = (200, 200, 200)
COLOR_WELL_BORDER_COLOR = (128, 128, 255)


def _mouse_event(position):
    """Build a real mouse event at a position.

    Returns:
        HashableEvent: The event.
    """
    return MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=position, button=1)


def _is_drawn_over_a_check(rgb, color):
    """Return whether an RGB color is the color blended over either check, at its alpha.

    SDL's blend rounds each channel its own way, so a channel may be one level off the exact
    blend, color * alpha / 255 + check * (255 - alpha) / 255.

    Returns:
        bool: Whether it is.

    """
    alpha = color[3]
    return any(
        all(
            abs(drawn - round((top * alpha + under * (255 - alpha)) / 255)) <= 1
            for drawn, top, under in zip(rgb, color[:3], check, strict=True)
        )
        for check in (CHECKERBOARD_LIGHT, CHECKERBOARD_DARK)
    )


def _rgb_at(surface, position):
    """Return the RGB colour of one pixel (the alpha is not the point here).

    Returns:
        tuple: The (red, green, blue) colour.
    """
    return tuple(surface.get_at(position))[:3]


def _stage_slider(stage, **options):
    """Make the test slider (at the test position and size) on a running stage, and draw it.

    Returns:
        SliderSprite: The slider.
    """
    return stage.place(
        SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            groups=stage.groups,
            **options,
        )
    )


def _type_into_the_slider_box(stage, slider, text):
    """Click the slider's text box, which starts editing it with no text, then type the text.

    The box then showing the text shows each typed key reached it.
    """
    stage.click(slider.text_sprite.rect.center)
    assert slider.text_sprite.is_active is True
    assert not slider.text_sprite.text
    stage.type_text(text)
    assert slider.text_sprite.text == text


class _ColorWellParent:
    """A minimal slider parent: it copies each slider's value into a colour well channel."""

    def __init__(self, *, color_well):
        self.color_well = color_well

    def slider_changed(self, slider):
        channel = {'R': 'red', 'G': 'green', 'B': 'blue'}[slider.name]
        setattr(self.color_well, channel, slider.value)


class TestSliderSpriteFunctionality:
    """Test SliderSprite functionality."""

    def test_slider_initialization(self):
        """Test SliderSprite initialization."""
        # Arrange

        # Act
        slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestSlider',
        )

        # Assert
        assert slider.rect is not None
        assert slider.rect.x == TEST_X_POS
        assert slider.rect.y == TEST_Y_POS
        assert slider.rect.width == TEST_WIDTH
        assert slider.rect.height == TEST_HEIGHT
        assert slider.name == 'TestSlider'
        assert hasattr(slider, 'text_sprite')
        assert slider.text_sprite is not None
        assert hasattr(slider, 'slider_knob')
        assert slider.slider_knob is not None

    def test_slider_value_setting(self):
        """Test SliderSprite value setting."""
        # Arrange

        slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestSlider',
        )

        # Act
        slider.value = 200

        # Assert
        assert slider.value == TEST_VALUE_200
        assert slider.text_sprite.text == '200'

    def test_slider_value_clamping(self):
        """Test SliderSprite value clamping to min/max bounds."""
        # Arrange

        slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='TestSlider',
        )

        # Act - set value below minimum
        slider.value = -10

        # Assert - should be clamped to minimum
        assert slider.value == TEST_MIN_VALUE

        # Act - set value above maximum
        slider.value = 300

        # Assert - should be clamped to maximum
        assert slider.value == TEST_MAX_VALUE

    @pytest.mark.draws_frames
    def test_slider_mouse_click_handling(self, mocker):
        """A press on the slider starts a drag and sets the value where it was pressed."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            pressed = mocker.spy(slider, 'on_left_mouse_button_down_event')

            stage.mouse_down((TEST_X_POS + 100, TEST_Y_POS + 10))  # The middle of the slider

            # The value follows the press, and the knob moves to it
            assert pressed.call_count == 1
            assert slider.dragging is True
            expected_value = 100 * TEST_MAX_VALUE // (slider.max_x - slider.min_x)
            assert slider.value == expected_value
            assert slider.slider_knob.rect.x == slider.min_x + (
                expected_value * (slider.max_x - slider.min_x) // TEST_MAX_VALUE
            )
            assert slider.text_sprite.text == str(expected_value)
            stage.mouse_up((TEST_X_POS + 100, TEST_Y_POS + 10))

    def test_slider_mouse_click_outside_the_slider_is_ignored(self):
        """A click outside the slider neither starts a drag nor changes the value.

        Called by hand: the engine never hands a press to a sprite it is not over (the scene
        finds the sprites under it). The handler's own bounds check.
        """
        slider = SliderSprite(x=TEST_X_POS, y=TEST_Y_POS, width=TEST_WIDTH, height=TEST_HEIGHT)

        slider.on_left_mouse_button_down_event(_mouse_event((0, 0)))

        assert slider.dragging is False
        assert slider.value == 0

    @pytest.mark.draws_frames
    def test_slider_mouse_drag_handling(self, mocker):
        """A drag of the left press that began on the slider sets its value.

        Through the generic drag handler, which the scene hands the drag to wherever the pointer
        is (bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md); the slider
        followed the motion before. Past its end, where only the drag reaches it, the value is
        held at the maximum.
        """
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            start = (TEST_X_POS + 10, TEST_Y_POS + 10)
            stage.move_mouse(start)
            stage.mouse_down(start)
            assert slider.dragging is True
            dragged = mocker.spy(slider, 'on_mouse_drag_event')

            # Drag to 75% of the way along
            stage.move_mouse((TEST_X_POS + 150, TEST_Y_POS + 10), buttons=(1, 0, 0))

            # The knob's 150 px of its 195 px travel is about 75% of the maximum
            assert dragged.call_count == 1
            assert slider.value == 150 * TEST_MAX_VALUE // (slider.max_x - slider.min_x)
            assert TEST_VALUE_180 <= slider.value <= TEST_VALUE_200

            # Dragged on past the slider's right end, where it gets no motion: the drag still
            # reaches it and holds the value at the maximum
            past_the_end = (TEST_X_POS + TEST_WIDTH + 190, TEST_Y_POS + 10)
            stage.move_mouse(past_the_end, buttons=(1, 0, 0))

            assert dragged.call_count == 2
            assert slider.value == TEST_MAX_VALUE
            stage.mouse_up(past_the_end)

    @pytest.mark.draws_frames
    def test_slider_mouse_motion_without_a_drag_changes_nothing(self, mocker):
        """Moving the mouse over the slider without dragging keeps the value."""
        with running_widgets() as stage:
            slider = _stage_slider(stage)
            moved = mocker.spy(slider, 'on_mouse_motion_event')

            stage.move_mouse((TEST_X_POS + 150, TEST_Y_POS + 10))

            assert moved.call_count == 1
            assert slider.value == 0

    @pytest.mark.draws_frames
    def test_slider_mouse_release_handling(self, mocker):
        """Letting go of the slider ends its drag."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            position = (TEST_X_POS + 100, TEST_Y_POS + 10)
            stage.move_mouse(position)
            stage.mouse_down(position)
            assert slider.dragging is True
            released = mocker.spy(slider, 'on_left_mouse_button_up_event')

            stage.mouse_up(position)

            assert released.call_count == 1
            assert slider.dragging is False

    @pytest.mark.draws_frames
    def test_slider_text_input_activation(self, mocker):
        """A press on the slider's text box starts editing it, with the box cleared."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            pressed = mocker.spy(slider.text_sprite, 'on_left_mouse_button_down_event')

            stage.mouse_down((TEST_X_POS + TEST_WIDTH + 10, TEST_Y_POS + 10))  # The text box

            assert pressed.call_count == 1
            assert pressed.spy_return is True  # It handled the press
            assert slider.text_sprite.is_active is True
            assert not slider.text_sprite.text  # Cleared for editing
            stage.mouse_up((TEST_X_POS + TEST_WIDTH + 10, TEST_Y_POS + 10))

    @pytest.mark.draws_frames
    def test_slider_text_input_validation(self):
        """Typed text in range, then Enter, sets the value and ends the edit."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            _type_into_the_slider_box(stage, slider, '150')

            stage.type_key(pygame.K_RETURN)

            assert slider.value == TEST_VALUE_150
            assert slider.text_sprite.is_active is False

    @pytest.mark.draws_frames
    def test_slider_text_input_invalid_value(self):
        """Typed text above the maximum, then Enter, puts back the value it had."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            original_value = slider.value
            _type_into_the_slider_box(stage, slider, '300')  # Invalid: above the maximum

            stage.type_key(pygame.K_RETURN)

            assert slider.value == original_value
            assert slider.text_sprite.is_active is False

    @pytest.mark.draws_frames
    def test_slider_text_input_escape_key(self):
        """Escape while editing puts back the value it had and ends the edit."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            original_value = slider.value
            _type_into_the_slider_box(stage, slider, '200')

            stage.type_key(pygame.K_ESCAPE)

            assert slider.value == original_value
            assert slider.text_sprite.is_active is False

    @pytest.mark.draws_frames
    def test_slider_text_input_character_typing(self, mocker):
        """A digit typed into the box being edited is added to its text."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            _type_into_the_slider_box(stage, slider, '')
            typed = mocker.spy(slider.text_sprite, 'on_key_down_event')

            stage.type_key(pygame.K_1, unicode='1')

            assert typed.call_count == 1
            assert slider.text_sprite.text == '1'

    @pytest.mark.draws_frames
    def test_slider_text_input_backspace(self):
        """Backspace in the box being edited takes off its last character."""
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='TestSlider')
            _type_into_the_slider_box(stage, slider, '12')

            stage.type_key(pygame.K_BACKSPACE)

            assert slider.text_sprite.text == '1'


class TestColorWellSpriteFunctionality:
    """Test ColorWellSprite functionality."""

    def test_color_well_initialization(self):
        """Test ColorWellSprite initialization."""
        # Act
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Assert
        assert color_well.rect is not None
        assert color_well.rect.x == TEST_COLOR_WELL_X
        assert color_well.rect.y == TEST_COLOR_WELL_Y
        assert color_well.rect.width == TEST_COLOR_WELL_WIDTH
        assert color_well.rect.height == TEST_COLOR_WELL_HEIGHT
        assert color_well.name == 'TestColorWell'

    def test_color_well_color_setting(self):
        """Test ColorWellSprite color setting."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act
        color_well.active_color = (255, 128, 64)

        # Assert
        assert color_well.red == TEST_MAX_VALUE
        assert color_well.green == TEST_DEFAULT_VALUE
        assert color_well.blue == TEST_VALUE_64

    def test_color_well_color_getting(self):
        """Test ColorWellSprite color getting."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )
        color_well.active_color = (100, 150, 200)

        # Act - active_color returns RGBA 4-tuple
        red, green, blue, alpha = color_well.active_color

        # Assert
        assert red == TEST_VALUE_100
        assert green == TEST_VALUE_150
        assert blue == TEST_VALUE_200
        assert alpha == TEST_MAX_VALUE

    @staticmethod
    def _well_interior_colors(color_well):
        """Return every RGB color drawn inside the color well's 1 pixel outline.

        Returns:
            set[tuple[int, int, int]]: The colors.

        """
        color_well.update()
        return {
            tuple(color_well.image.get_at((x, y)))[:3]
            for x in range(1, color_well.width - 1)
            for y in range(1, color_well.height - 1)
        }

    def test_a_transparent_color_shows_the_checkerboard(self):
        """A color at alpha 0 (the eraser, the transparency key) draws a checkerboard."""
        color_well = ColorWellSprite(x=0, y=0, width=20, height=12, name='TestColorWell')
        color_well.active_color = (255, 0, 255, 0)

        assert self._well_interior_colors(color_well) == {CHECKERBOARD_LIGHT, CHECKERBOARD_DARK}

    @pytest.mark.parametrize('alpha', [1, 128, 254])
    def test_a_translucent_color_is_opaque_on_the_left_and_blended_on_the_right(self, alpha):
        """The split swatch: the color itself on the left, over the checks on the right.

        Both halves are opaque, so nothing behind the well shows.
        """
        color = (10, 200, 10, alpha)
        color_well = ColorWellSprite(x=0, y=0, width=20, height=12, name='TestColorWell')
        color_well.active_color = color
        color_well.update()
        width, height = int(color_well.width), int(color_well.height)
        half = 1 + (width - 2) // 2

        left = {
            tuple(color_well.image.get_at((x, y)))
            for x in range(1, half)
            for y in range(1, height - 1)
        }
        drawn = {
            tuple(color_well.image.get_at((x, y)))
            for x in range(half, width - 1)
            for y in range(1, height - 1)
        }
        assert left == {(*color[:3], 255)}
        assert {rgba[3] for rgba in drawn} == {255}
        assert all(_is_drawn_over_a_check(rgba[:3], color) for rgba in drawn), drawn
        # Both checks show through, unless near alpha 255 they blend to the same color
        light, dark = (
            tuple(
                round((top * alpha + under * (255 - alpha)) / 255)
                for top, under in zip(color[:3], check)
            )
            for check in (CHECKERBOARD_LIGHT, CHECKERBOARD_DARK)
        )
        assert len(drawn) == len({light, dark})

    def test_opaque_magenta_shows_magenta(self):
        """Opaque magenta is a color: the well is all magenta."""
        color_well = ColorWellSprite(x=0, y=0, width=20, height=12, name='TestColorWell')
        color_well.active_color = (255, 0, 255, 255)

        assert self._well_interior_colors(color_well) == {(255, 0, 255)}

    def test_color_well_color_clamping(self):
        """Test ColorWellSprite color value clamping."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act - set values outside valid range
        color_well.active_color = (-10, 300, 128)

        # Assert - ColorWellSprite doesn't clamp values, so they remain as set
        assert color_well.red == TEST_VALUE_NEGATIVE_10
        assert color_well.green == TEST_VALUE_300
        assert color_well.blue == TEST_DEFAULT_VALUE

    def test_color_well_red_property(self):
        """Test ColorWellSprite red property."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act
        color_well.red = 200

        # Assert
        assert color_well.red == TEST_VALUE_200

    def test_color_well_green_property(self):
        """Test ColorWellSprite green property."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act
        color_well.green = 150

        # Assert
        assert color_well.green == TEST_VALUE_150

    def test_color_well_blue_property(self):
        """Test ColorWellSprite blue property."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act
        color_well.blue = 75

        # Assert
        assert color_well.blue == TEST_VALUE_75

    def test_color_well_update_display(self):
        """Test ColorWellSprite display update."""
        # Arrange
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )
        color_well.active_color = (255, 0, 0)  # Red color

        # Act
        color_well.update()

        # Assert - a 1 px border around the colour
        assert color_well.red == TEST_MAX_VALUE
        assert color_well.green == 0
        assert color_well.blue == 0
        assert _rgb_at(color_well.image, (0, 0)) == COLOR_WELL_BORDER_COLOR
        assert (
            _rgb_at(color_well.image, (TEST_COLOR_WELL_WIDTH - 1, TEST_COLOR_WELL_HEIGHT - 1))
            == COLOR_WELL_BORDER_COLOR
        )
        assert _rgb_at(color_well.image, (1, 1)) == (255, 0, 0)
        assert _rgb_at(
            color_well.image, (TEST_COLOR_WELL_WIDTH // 2, TEST_COLOR_WELL_HEIGHT // 2)
        ) == (255, 0, 0)

    def test_color_well_shows_its_alpha_over_the_checkerboard_on_its_right_half(self):
        """A translucent color is itself on the left half, over the checks on the right half."""
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )
        color_well.active_color = (10, 20, 30, 128)

        color_well.update()

        assert tuple(color_well.image.get_at((5, 5))) == (10, 20, 30, 255)
        drawn = tuple(color_well.image.get_at((TEST_COLOR_WELL_WIDTH - 5, 5)))
        assert drawn[3] == 255
        assert _is_drawn_over_a_check(drawn[:3], (10, 20, 30, 128))

    def test_color_well_initial_color(self):
        """Test ColorWellSprite initial color values."""
        # Act
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Assert - opaque black by default
        assert color_well.active_color == (0, 0, 0, TEST_MAX_VALUE)


class TestSliderColorWellIntegration:
    """Test integration between SliderSprite and ColorWellSprite."""

    @pytest.mark.draws_frames
    def test_slider_color_well_synchronization(self):
        """A slider tells its parent its new value, so the parent's colour well follows it."""
        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )
        parent = _ColorWellParent(color_well=color_well)
        with running_widgets() as stage:
            slider = _stage_slider(stage, name='R', parent=parent, on_change=parent.slider_changed)

            # Type a value and press Enter
            _type_into_the_slider_box(stage, slider, '200')
            stage.type_key(pygame.K_RETURN, unicode='\r')

            # The colour well shows the slider's value
            assert slider.value == TEST_VALUE_200
            assert color_well.red == TEST_VALUE_200
            color_well.update()
            assert _rgb_at(
                color_well.image, (TEST_COLOR_WELL_WIDTH // 2, TEST_COLOR_WELL_HEIGHT // 2)
            ) == (
                TEST_VALUE_200,
                0,
                0,
            )

    def test_multiple_sliders_color_well_integration(self):
        """Test integration of multiple sliders with color well."""
        # Arrange

        # Create RGB sliders
        red_slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='RedSlider',
        )
        red_slider.value = 255

        green_slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS + 30,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='GreenSlider',
        )
        green_slider.value = 128

        blue_slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS + 60,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name='BlueSlider',
        )
        blue_slider.value = 64

        color_well = ColorWellSprite(
            x=TEST_COLOR_WELL_X,
            y=TEST_COLOR_WELL_Y,
            width=TEST_COLOR_WELL_WIDTH,
            height=TEST_COLOR_WELL_HEIGHT,
            name='TestColorWell',
        )

        # Act - set color well based on slider values
        color_well.active_color = (red_slider.value, green_slider.value, blue_slider.value)

        # Assert
        assert color_well.red == TEST_MAX_VALUE
        assert color_well.green == TEST_DEFAULT_VALUE
        assert color_well.blue == TEST_VALUE_64


class TestSliderSpriteWithRealSurfaces:
    """SliderSprite built on real pygame surfaces (no pygame mocks)."""

    @pytest.fixture
    def slider(self):
        """A real slider.

        Returns:
            The slider.

        """
        return SliderSprite(x=TEST_X_POS, y=TEST_Y_POS, width=TEST_WIDTH, height=TEST_HEIGHT)

    def test_the_kept_gradient_repaints_the_image_opaque_in_the_cocoa_format(self, slider):
        """The kept gradient is copied back, never blended: blending left alpha 0 on cocoa."""
        cocoa_format_image = pygame.Surface(
            (TEST_WIDTH, TEST_HEIGHT),
            depth=32,
            masks=(0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000),
        )
        slider.image = cocoa_format_image
        slider.update()  # Draws the gradient column by column and keeps a copy
        gradient_colours = pygame.image.tobytes(slider.image, 'RGB')

        slider.update()  # Repaints the image from the kept copy

        assert pygame.image.tobytes(slider.image, 'RGB') == gradient_colours
        assert (pygame.surfarray.array_alpha(slider.image) == 255).all()

    @pytest.mark.parametrize(
        ('channel', 'full_color'),
        [
            (ColorChannel.RED, (255, 0, 0)),
            (ColorChannel.GREEN, (0, 255, 0)),
            (ColorChannel.BLUE, (0, 0, 255)),
            (ColorChannel.ALPHA, (255, 255, 255)),
        ],
    )
    def test_each_channel_draws_its_own_gradient(self, channel, full_color):
        """A slider named by a ColorChannel ramps that channel; alpha ramps grey (#155.3)."""
        slider = SliderSprite(
            x=TEST_X_POS, y=TEST_Y_POS, width=TEST_WIDTH, height=TEST_HEIGHT, name=channel
        )
        slider.update_slider_appearance()

        last_column = TEST_WIDTH - 1
        expected = tuple(
            int((last_column / TEST_WIDTH) * 255) if component else 0 for component in full_color
        )
        assert slider.image.get_at((last_column, 0))[:3] == expected
        assert slider.image.get_at((0, 0))[:3] == (0, 0, 0)

    def test_a_channel_is_its_letter(self):
        """The enum's members equal the letters slider events and recordings carry."""
        assert [str(channel) for channel in ColorChannel] == ['R', 'G', 'B', 'A']
        assert ColorChannel('G') is ColorChannel.GREEN

    def test_the_text_box_keeps_the_class_recordings_know_it_by(self, slider):
        """A recording knows a sprite by its class's name: a new one makes older ones diverge."""
        assert type(slider.text_sprite).__name__ == 'TextSprite'

    def test_a_press_elsewhere_changes_nothing_in_text_without_on_leave(self, slider):
        """A plain text sprite has nothing to commit when its focus is taken."""
        slider.text_sprite.text = '42'
        slider.text_sprite.on_leave = None

        slider.text_sprite.on_focus_lost()

        assert slider.text_sprite.text == '42'
        assert slider.value != 42

    @pytest.mark.draws_frames
    def test_typing_a_key_that_is_not_a_hex_digit_is_ignored(self, mocker):
        with running_widgets() as stage:
            slider = _stage_slider(stage)
            _type_into_the_slider_box(stage, slider, '1')
            typed = mocker.spy(slider.text_sprite, 'on_key_down_event')

            stage.type_key(pygame.K_z, unicode='z')

            assert typed.call_count == 1
            assert slider.text_sprite.text == '1'
            assert slider.text_sprite.is_active is True

    def test_update_redraws_the_track_only_when_dirty(self, slider):
        slider.dirty = 2
        slider.update()
        slider.image.fill((1, 2, 3))
        slider.dirty = 0

        slider.update()

        assert slider.image.get_at((0, 0))[:3] == (1, 2, 3)

    def test_update_draws_a_grey_gradient_for_an_unnamed_slider(self, slider):
        slider.update()

        assert _rgb_at(slider.image, (0, 0)) == (0, 0, 0)
        middle = TEST_WIDTH // 2
        middle_intensity = int(middle / TEST_WIDTH * 255)
        assert _rgb_at(slider.image, (middle, TEST_HEIGHT // 2)) == (middle_intensity,) * 3
        last_intensity = int((TEST_WIDTH - 1) / TEST_WIDTH * 255)
        assert _rgb_at(slider.image, (TEST_WIDTH - 1, 0)) == (last_intensity,) * 3

    @pytest.mark.parametrize(
        ('name', 'channel_index'),
        [('R', 0), ('G', 1), ('B', 2)],
    )
    def test_update_draws_a_channel_gradient_for_a_named_slider(self, name, channel_index):
        slider = SliderSprite(
            x=TEST_X_POS, y=TEST_Y_POS, width=TEST_WIDTH, height=TEST_HEIGHT, name=name
        )

        slider.update()

        middle = TEST_WIDTH // 2
        expected = [0, 0, 0]
        expected[channel_index] = int(middle / TEST_WIDTH * 255)
        assert _rgb_at(slider.image, (middle, 0)) == tuple(expected)

    @pytest.mark.draws_frames
    def test_drawing_the_group_puts_the_knob_at_the_value_on_the_screen(self):
        """Drawn to the real display, the knob covers the track where the value puts it."""
        group = pygame.sprite.LayeredDirty()
        slider = SliderSprite(
            x=TEST_X_POS, y=TEST_Y_POS, width=TEST_WIDTH, height=TEST_HEIGHT, groups=group
        )
        slider.value = TEST_VALUE_200
        screen = required(pygame.display.get_surface(), what='the display')
        screen.fill((0, 0, 0))
        group.update()

        group.draw(screen)

        knob_rect = slider.slider_knob.rect
        assert knob_rect.x == TEST_X_POS + TEST_VALUE_200 * (TEST_WIDTH - 5) // TEST_MAX_VALUE
        assert _rgb_at(screen, knob_rect.center) == KNOB_COLOR
        # Left of the knob is the track's gradient, not the knob
        track_x = knob_rect.x - 10
        assert (
            _rgb_at(screen, (track_x, knob_rect.centery))
            == (int((track_x - TEST_X_POS) / TEST_WIDTH * 255),) * 3
        )
        # The value is drawn in the text box right of the track
        text_rect = slider.text_sprite.rect
        text_area = pygame.surfarray.array3d(screen.subsurface(text_rect))
        assert (text_area == (255, 255, 255)).all(axis=2).any()

    @staticmethod
    def _draw_slider_group(*, slider, group, screen):
        """Update and draw a slider's group on a black screen, as one frame.

        Returns:
            numpy.ndarray: The RGB pixels the frame shows inside the slider's rect.

        """
        screen.fill((0, 0, 0))
        group.update()
        group.draw(screen)
        return pygame.surfarray.array3d(screen.subsurface(slider.rect))

    @staticmethod
    def _expected_slider_pixels(*, slider, name, screen):
        """Draw what the slider should show onto a copy of the screen, in its pixel format.

        The track is one column per x, intensity int(x / width * 255) in the slider's channel
        (all three for a slider that is not R, G or B), with the knob drawn over it.

        Returns:
            numpy.ndarray: The RGB pixels expected inside the slider's rect.

        """
        expected_screen = screen.copy()
        expected_screen.fill((0, 0, 0))
        for column in range(TEST_WIDTH):
            intensity = int(column / TEST_WIDTH * 255)
            channels = {
                'R': (intensity, 0, 0),
                'G': (0, intensity, 0),
                'B': (0, 0, intensity),
            }.get(name, (intensity, intensity, intensity))
            expected_screen.fill(
                channels, pygame.Rect(TEST_X_POS + column, TEST_Y_POS, 1, TEST_HEIGHT)
            )
        expected_screen.fill(KNOB_COLOR, slider.slider_knob.rect)
        return pygame.surfarray.array3d(expected_screen.subsurface(slider.rect))

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('name', ['R', 'G', 'B', 'A', None])
    def test_the_drawn_slider_shows_its_gradient_and_knob_frame_after_frame(self, name):
        """On the real display, every frame shows the track's gradient with the knob over it.

        The knob moves between frames, so the track must show again where the knob was.
        """
        group = pygame.sprite.LayeredDirty()
        slider = SliderSprite(
            x=TEST_X_POS,
            y=TEST_Y_POS,
            width=TEST_WIDTH,
            height=TEST_HEIGHT,
            name=name,
            groups=group,
        )
        screen = pygame.display.get_surface()

        for value in (TEST_MIN_VALUE, TEST_DEFAULT_VALUE, TEST_MAX_VALUE, TEST_VALUE_64):
            slider.value = value
            drawn_pixels = self._draw_slider_group(slider=slider, group=group, screen=screen)

            expected_pixels = self._expected_slider_pixels(slider=slider, name=name, screen=screen)
            assert (drawn_pixels == expected_pixels).all(), f'value {value}'

    def test_the_gradient_is_drawn_once_across_many_dirty_updates(self, slider, mocker):
        """A dirty slider whose size and name have not changed repaints its track in one blit."""
        draw_line_spy = mocker.spy(pygame.draw, 'line')
        slider.dirty = 2

        for value in range(TEST_MAX_VALUE + 1):
            slider.value = value
            slider.update()

        assert draw_line_spy.call_count == 0

    def test_resizing_the_slider_redraws_its_gradient_for_the_new_width(self, slider):
        new_width = TEST_WIDTH // 2
        slider.width = new_width

        slider.update()

        middle = new_width // 2
        assert _rgb_at(slider.image, (middle, 0)) == (int(middle / new_width * 255),) * 3

    def test_renaming_the_slider_redraws_its_gradient_in_the_new_channel(self, slider):
        slider.name = 'G'

        slider.update()

        middle = TEST_WIDTH // 2
        assert _rgb_at(slider.image, (middle, 0)) == (0, int(middle / TEST_WIDTH * 255), 0)

    def test_a_new_image_gets_the_gradient_drawn_on_it(self, slider):
        slider.image = pygame.Surface((TEST_WIDTH, TEST_HEIGHT))

        slider.update()

        middle = TEST_WIDTH // 2
        assert _rgb_at(slider.image, (middle, 0)) == (int(middle / TEST_WIDTH * 255),) * 3


class _SlidersGame(Scene):
    """A game outside Bitmappy: a plain Scene with two sliders and a text box."""

    NAME = 'Sliders'

    def setup(self):
        """Make the widgets; every change the sliders report is noted."""
        super().setup()
        self.changes: list[tuple[str, int]] = []
        self.red = self._slider(name='R', y=20)
        self.green = self._slider(name='G', y=60)
        self.notes = MultiLineTextBox(20, 120, 200, 80, groups=self.all_sprites)

    def _slider(self, *, name: str, y: int) -> SliderSprite:
        """Make a slider that notes its changes.

        Returns:
            SliderSprite: The slider.
        """
        return SliderSprite(
            20,
            y,
            name=name,
            groups=self.all_sprites,
            on_change=lambda slider: self.changes.append((name, slider.value)),
        )

    def cleanup(self):
        """Let go of the focus, as a scene with a text box does."""
        self.notes.deactivate()
        super().cleanup()


def _post_key(manager, key, *, unicode=''):
    """Post a key's press and its release, each in its own frame."""
    for event_type in (pygame.KEYDOWN, pygame.KEYUP):
        post_input_event(
            pygame.event.Event(event_type, key=key, mod=0, unicode=unicode, scancode=0)
        )
        manager.run_frame()


def _post_press(manager, position):
    """Post a left press in a frame of its own: the press is what moves the focus.

    No release: a plain Scene's text sprite has no handler for one.
    """
    post_input_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=1))
    manager.run_frame()


def _type_in_red(manager, text):
    """Click red's text box and type the text."""
    _post_press(manager, manager.active_scene.red.text_sprite.rect.center)
    for character in text:
        _post_key(manager, ord(character), unicode=character)


def _box_on_screen(slider):
    """Return the screen's pixels over a slider's text box.

    Returns:
        bytes: The pixels.
    """
    screen = required(pygame.display.get_surface(), what='the display surface')
    return pygame.image.tobytes(screen.subsurface(slider.text_sprite.rect), 'RGB')


WAYS_OUT_OF_THE_BOX = {
    'an empty place': lambda manager: _post_press(manager, (600, 400)),
    'the other slider box': lambda manager: _post_press(
        manager, manager.active_scene.green.text_sprite.rect.center
    ),
    'the other slider': lambda manager: _post_press(
        manager, manager.active_scene.green.rect.center
    ),
    'the text box': lambda manager: _post_press(manager, manager.active_scene.notes.rect.center),
    'Enter': lambda manager: _post_key(manager, pygame.K_RETURN, unicode='\r'),
    'keypad Enter': lambda manager: _post_key(manager, pygame.K_KP_ENTER, unicode='\r'),
    'Tab': lambda manager: _post_key(manager, pygame.K_TAB, unicode='\t'),
}


@pytest.mark.draws_frames
class TestATypedValueInAnyScene:
    """A slider keeps a typed value in a plain Scene, with no code of the game's own.

    bugs/2026-12-15-clicking-the-canvas-drops-a-typed-slider-value.md.
    """

    @pytest.mark.parametrize(('text', 'value'), [('200', 200), ('', 0), ('999', 0), ('0', 0)])
    @pytest.mark.parametrize('way', WAYS_OUT_OF_THE_BOX)
    def test_leaving_the_box_commits_once_or_shows_the_old_value(self, way, text, value):
        """Valid text is the value, reported once; else the box shows the old value again."""
        with golden_game(scene_class=_SlidersGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SlidersGame)
            _type_in_red(manager, text)

            WAYS_OUT_OF_THE_BOX[way](manager)
            manager.run_frame()

            assert scene.red.text_sprite.is_active is False
            assert scene.red.value == value
            assert [change for change in scene.changes if change[0] == 'R'] == (
                [('R', value)] if value else []
            )
            shown = _box_on_screen(scene.red)
            scene.red.value = value
            manager.run_frame()
            assert shown == _box_on_screen(scene.red)
            scene.notes.deactivate()

    @pytest.mark.parametrize('target', ['green', 'notes'])
    def test_the_next_key_goes_to_the_box_pressed_last(self, target):
        """One widget has the focus: the one the player pressed."""
        with golden_game(scene_class=_SlidersGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SlidersGame)
            box = scene.green.text_sprite if target == 'green' else scene.notes
            _type_in_red(manager, '12')
            _post_press(manager, box.rect.center)

            _post_key(manager, pygame.K_7, unicode='7')

            assert box.text == '7'
            assert scene.red.text_sprite.text == '12'
            assert [sprite for sprite in scene.all_sprites if sprite.is_active] == [box]
            scene.notes.deactivate()

    @pytest.mark.parametrize('ending', ['Enter', 'Escape'])
    def test_a_press_in_the_box_being_edited_keeps_what_was_typed(self, ending):
        """Each press in the box started the edit again, with no text."""
        with golden_game(scene_class=_SlidersGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SlidersGame)
            scene.red.value = 9
            _type_in_red(manager, '20')

            _post_press(manager, scene.red.text_sprite.rect.center)

            assert (scene.red.text_sprite.is_active, scene.red.text_sprite.text) == (True, '20')
            assert scene.changes == []
            _post_key(manager, pygame.K_0, unicode='0')
            if ending == 'Enter':
                _post_key(manager, pygame.K_RETURN, unicode='\r')
            else:
                _post_key(manager, pygame.K_ESCAPE, unicode='\x1b')
            assert scene.red.value == (200 if ending == 'Enter' else 9)
            assert scene.red.text_sprite.text == str(scene.red.value)
            assert scene.changes == ([('R', 200)] if ending == 'Enter' else [])

    @pytest.mark.parametrize('box', ['red', 'notes'])
    def test_escape_cancels_the_edit_and_the_next_one_quits(self, box):
        """Escape in a box is the box's; with nothing focused it quits the game, as always.

        bugs/2026-12-16-escape-in-a-text-box-quits-the-game.md.
        """
        with golden_game(scene_class=_SlidersGame, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SlidersGame)
            if box == 'red':
                _type_in_red(manager, '200')
            else:
                _post_press(manager, scene.notes.rect.center)

            _post_key(manager, pygame.K_ESCAPE, unicode='\x1b')
            manager.run_frame()

            assert scene.red.value == 0
            assert scene.changes == []
            assert not any(sprite.is_active for sprite in scene.all_sprites)
            assert manager.quit_requested is False

            _post_key(manager, pygame.K_ESCAPE, unicode='\x1b')
            manager.run_frame()

            assert manager.quit_requested is True


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestASliderLetGoOfBesideItself:
    """A slider pressed and let go of anywhere stops dragging: it gets its release (capture).

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md: a later move over it
    changed its value from 13 to 196.
    """

    @pytest.mark.parametrize('let_go_over', ['an empty place', 'the button', 'the notes box'])
    def test_a_later_move_over_it_changes_nothing(self, let_go_over, mocker):
        with running_widgets(scene_class=WidgetsGame) as stage:
            scene = stage.scene
            assert isinstance(scene, WidgetsGame)
            slider = scene.slider
            places = {
                'an empty place': EMPTY_PLACE,
                'the button': scene.button.rect.center,
                'the notes box': scene.notes.rect.center,
            }
            stage.mouse_down((slider.rect.x + 13, slider.rect.centery))
            assert (slider.dragging, slider.value) == (True, 13)

            stage.mouse_up(places[let_go_over])
            moved = mocker.spy(slider, 'on_mouse_motion_event')
            stage.move_mouse((slider.rect.x + 196, slider.rect.centery))

            assert moved.call_count == 1

            # dragging is what catches a stuck drag: the slider follows drags, not motion, so
            # its value stays 13 after this move even if the drag never ended
            assert (slider.dragging, slider.value) == (False, 13)
