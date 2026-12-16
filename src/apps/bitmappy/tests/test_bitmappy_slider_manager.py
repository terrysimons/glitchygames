"""Tests for the Bitmappy SliderManager (src/apps/bitmappy/src/bitmappy/slider_manager.py).

The sliders, color well, tab control and bounding boxes are built for real by
``setup_sliders_and_color_well`` on a lightweight editor stand-in, so the tests
check the state the manager leaves behind rather than calls on mocks.
"""

from types import SimpleNamespace

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    UndoingEditor,
    editor_sees_stand_in_pads,
    running_editor_manager,
    running_editor_with_devices,
    stand_in_pad,
)

from bitmappy.controllers.modes import ControllerMode
from glitchygames import clock, events
from glitchygames.checks import required
from glitchygames.display_mode import set_display_mode
from glitchygames.ui.dialogs import ConfirmationDialogScene

SCREEN_WIDTH = 800
SCREEN_HEIGHT = 600
TRANSPARENT = (0, 0, 0, 0)
# The sliders' rows are 13 pixels apart: text at most this tall leaves four rows of air between
MOST_INK_ROWS = 9


@pytest.fixture
def screen():
    """Provide a display surface on the dummy video driver.

    Returns:
        pygame.Surface: The display surface.

    """
    if not pygame.get_init():
        pygame.init()
    return set_display_mode(size=(SCREEN_WIDTH, SCREEN_HEIGHT))


@pytest.fixture
def editor(bitmap_editor):
    """The real editor, whose SliderManager set up its sliders and colour well.

    Returns:
        BitmapEditorScene: The editor.

    """
    return bitmap_editor


def _center_of(rect: pygame.Rect) -> tuple[int, int]:
    """Return the center point of a rect as a plain tuple.

    Returns:
        tuple[int, int]: The center point.

    """
    return (rect.centerx, rect.centery)


def _outside_everything() -> tuple[int, int]:
    """Return a point that hovers over no slider or text box.

    Returns:
        tuple[int, int]: A point in the top-left corner of the screen.

    """
    return (1, 1)


class TestSetup:
    """Test the real slider, color well and bounding box setup."""

    def test_setup_initializes_values_and_colors(self, editor):
        """Sliders start at opaque white and the canvas color follows the well."""
        assert editor.alpha_slider.value == 255
        assert (editor.red_slider.value, editor.green_slider.value, editor.blue_slider.value) == (
            255,
            255,
            255,
        )
        assert editor.color_well.active_color == (255, 255, 255, 255)
        assert editor.canvas.active_color == (255, 255, 255, 255)
        assert editor.slider_input_format == '%d'

    def test_bounding_boxes_start_hidden_around_their_sliders(self, editor):
        """Each bounding box surrounds its slider by two pixels and starts hidden."""
        slider_manager = editor._slider_manager
        for color_name in ('alpha', 'red', 'green', 'blue'):
            slider = getattr(editor, f'{color_name}_slider')
            bounding_box = getattr(slider_manager, f'{color_name}_slider_bbox')
            assert bounding_box.visible is False
            assert bounding_box.rect == slider.rect.inflate(4, 4)


def _ink_rows(sprite):
    """Return the rows of a text sprite's image that hold text.

    Returns:
        list[int]: The rows with any visible, non-black pixel.
    """
    image = sprite.image
    return [
        y
        for y in range(image.get_height())
        if any(
            image.get_at((x, y)).a > 0 and sum(image.get_at((x, y))[:3]) > 300
            for x in range(image.get_width())
        )
    ]


class TestTextRowsHaveRoom:
    """Gap: the "A R G B" letters and the "255" numbers filled their boxes, touching their edges."""

    @pytest.mark.parametrize('channel', ['alpha', 'red', 'green', 'blue'])
    def test_each_letter_leaves_a_row_of_air_above_and_below(self, editor, channel):
        label = getattr(editor._slider_manager, f'{channel}_label')

        rows = _ink_rows(label)

        assert rows[0] >= 2
        assert label.image.get_height() - 1 - rows[-1] >= 2
        assert rows[-1] - rows[0] + 1 <= MOST_INK_ROWS

    @pytest.mark.parametrize('channel', ['alpha', 'red', 'green', 'blue'])
    def test_each_number_leaves_a_row_of_air_above_and_below(self, editor, channel):
        number = getattr(editor, f'{channel}_slider').text_sprite

        rows = _ink_rows(number)

        assert rows[0] >= 2
        assert number.image.get_height() - 1 - rows[-1] >= 2
        assert rows[-1] - rows[0] + 1 <= MOST_INK_ROWS


class TestHoverEffects:
    """Test bounding box and text box hover borders."""

    def test_hovering_alpha_slider_draws_gradient_border(self, editor):
        """Hovering the alpha slider shows a left-transparent, right-magenta border."""
        slider_manager = editor._slider_manager
        bounding_box = slider_manager.alpha_slider_bbox

        slider_manager.update_slider_hover_effects(_center_of(editor.alpha_slider.rect))

        assert bounding_box.visible is True
        assert bounding_box.dirty == 1
        width, height = bounding_box.rect.size
        assert tuple(bounding_box.image.get_at((0, 0))) == TRANSPARENT
        assert tuple(bounding_box.image.get_at((width - 1, height // 2))) == (255, 0, 255, 255)
        # The top border fades in from left to right
        left_alpha = bounding_box.image.get_at((1, 0)).a
        right_alpha = bounding_box.image.get_at((width - 2, 0)).a
        assert left_alpha < right_alpha

    def test_leaving_alpha_slider_hides_its_border(self, editor):
        """Moving off the alpha slider clears and hides its border."""
        slider_manager = editor._slider_manager
        bounding_box = slider_manager.alpha_slider_bbox
        slider_manager.update_slider_hover_effects(_center_of(editor.alpha_slider.rect))

        slider_manager.update_slider_hover_effects(_outside_everything())

        assert bounding_box.visible is False
        width, height = bounding_box.rect.size
        assert tuple(bounding_box.image.get_at((width - 1, height // 2))) == TRANSPARENT

    @pytest.mark.parametrize(
        ('color_name', 'border_color'),
        [
            ('red', (255, 0, 0, 255)),
            ('green', (0, 255, 0, 255)),
            ('blue', (0, 0, 255, 255)),
        ],
    )
    def test_hovering_color_slider_draws_border_in_its_color(
        self, editor, color_name, border_color
    ):
        """Hovering a color slider shows a border of that color; leaving hides it."""
        slider_manager = editor._slider_manager
        slider = getattr(editor, f'{color_name}_slider')
        bounding_box = getattr(slider_manager, f'{color_name}_slider_bbox')

        slider_manager.update_slider_hover_effects(_center_of(slider.rect))

        assert bounding_box.visible is True
        assert tuple(bounding_box.image.get_at((0, 0))) == border_color
        assert slider_manager.alpha_slider_bbox.visible is False

        slider_manager.update_slider_hover_effects(_outside_everything())

        assert bounding_box.visible is False
        assert tuple(bounding_box.image.get_at((0, 0))) == TRANSPARENT

    def test_hovering_text_box_adds_white_border_once_then_removes_it(self, editor):
        """A hovered text box gets a white border, kept while hovered, removed on leave."""
        slider_manager = editor._slider_manager
        text_sprite = editor.green_slider.text_sprite
        text_center = _center_of(text_sprite.rect)

        slider_manager.update_slider_hover_effects(text_center)

        assert text_sprite in slider_manager.text_boxes_with_hover_border
        assert tuple(text_sprite.image.get_at((0, 0)))[:3] == (255, 255, 255)

        # Hovering again keeps the border without redrawing it
        text_sprite.dirty = 0
        slider_manager.update_slider_hover_effects(text_center)
        assert text_sprite.dirty == 0

        slider_manager.update_slider_hover_effects(_outside_everything())

        assert text_sprite not in slider_manager.text_boxes_with_hover_border
        assert tuple(text_sprite.image.get_at((0, 0)))[:3] != (255, 255, 255)

    def test_a_text_box_hovered_a_second_time_gets_its_border_again(self, editor):
        """Leaving a text box and coming back shows the white border again.

        The border was drawn only while the text sprite had no hover_border_added attribute
        (a hasattr probe):
        leaving set it to False, so it existed, and no later hover drew the border again.
        """
        slider_manager = editor._slider_manager
        text_sprite = editor.green_slider.text_sprite
        text_center = _center_of(text_sprite.rect)

        slider_manager.update_slider_hover_effects(text_center)
        slider_manager.update_slider_hover_effects(_outside_everything())
        slider_manager.update_slider_hover_effects(text_center)

        assert tuple(text_sprite.image.get_at((0, 0)))[:3] == (255, 255, 255)


class TestSliderEvents:
    """Test slider events updating the sliders, color well and canvas."""

    @pytest.mark.parametrize(
        ('trigger_name', 'slider_attribute'),
        [
            ('R', 'red_slider'),
            ('G', 'green_slider'),
            ('B', 'blue_slider'),
            ('A', 'alpha_slider'),
        ],
    )
    def test_slider_event_sets_named_slider_and_colors(
        self, editor, trigger_name, slider_attribute
    ):
        """The named slider takes the value and both colors follow."""
        trigger = events.HashableEvent(0, name=trigger_name, value=100)

        editor._slider_manager.on_slider_event(trigger=trigger)

        assert getattr(editor, slider_attribute).value == 100
        expected_color = (
            editor.red_slider.value,
            editor.green_slider.value,
            editor.blue_slider.value,
            editor.alpha_slider.value,
        )
        assert editor.color_well.active_color == expected_color
        assert editor.canvas.active_color == expected_color

    @pytest.mark.parametrize(
        ('requested_value', 'clamped_value'),
        [(-5, 0), (300, 255)],
    )
    def test_slider_event_clamps_out_of_range_values(self, editor, requested_value, clamped_value):
        """Values outside 0-255 are clamped on the slider; the trigger event is left unchanged."""
        trigger = events.HashableEvent(0, name='R', value=requested_value)

        editor._slider_manager.on_slider_event(trigger=trigger)

        assert trigger.value == requested_value
        assert editor.red_slider.value == clamped_value

    def test_slider_event_shows_hex_text_in_hex_format(self, editor):
        """With the hex tab selected, slider text is shown as two hex digits."""
        editor._slider_manager.on_tab_change_event('%X')
        trigger = events.HashableEvent(0, name='G', value=171)

        editor._slider_manager.on_slider_event(trigger=trigger)

        assert editor.slider_input_format == '%X'
        assert editor.green_slider.text_sprite.text == 'AB'
        assert editor.red_slider.text_sprite.text == 'FF'
        assert editor.blue_slider.text_sprite.text == 'FF'

    def test_tab_change_back_to_decimal_shows_decimal_text(self, editor):
        """Switching back to decimal shows the values as decimal numbers."""
        editor._slider_manager.on_slider_event(
            trigger=events.HashableEvent(0, name='B', value=200),
        )
        editor._slider_manager.on_tab_change_event('%X')

        editor._slider_manager.on_tab_change_event('%d')

        assert editor.blue_slider.text_sprite.text == '200'

    def test_tab_change_refreshes_the_alpha_text_too(self, editor):
        """The hex tab shows alpha in hex like R, G and B (BUGS.md #110 item 4)."""
        editor._slider_manager.on_slider_event(
            trigger=events.HashableEvent(0, name='A', value=171),
        )

        editor._slider_manager.on_tab_change_event('%X')

        assert editor.alpha_slider.text_sprite.text == 'AB'

        editor._slider_manager.on_tab_change_event('%d')

        assert editor.alpha_slider.text_sprite.text == '171'

    def test_event_from_an_unknown_slider_changes_no_slider(self, editor):
        """A trigger named after no color slider changes none, and the colors stay in step."""
        trigger = events.HashableEvent(0, name='Hue', value=100)

        editor._slider_manager.on_slider_event(trigger=trigger)

        assert (
            editor.red_slider.value,
            editor.green_slider.value,
            editor.blue_slider.value,
            editor.alpha_slider.value,
        ) == (255, 255, 255, 255)
        assert editor.color_well.active_color == (255, 255, 255, 255)
        assert editor.canvas.active_color == (255, 255, 255, 255)

    def test_tab_change_uses_the_current_format_when_none_is_given(self, editor):
        """Without a format, the slider text follows the editor's current format."""
        editor.green_slider.value = 171
        editor.slider_input_format = '%X'

        editor._slider_manager._update_slider_text_format()

        assert editor.green_slider.text_sprite.text == 'AB'


# Each slider, by its place in an RGBA color
SLIDERS_BY_COLOR_INDEX = {'red_slider': 0, 'green_slider': 1, 'blue_slider': 2, 'alpha_slider': 3}


def _well_on_the_screen(editor) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Read the color well from the screen: its left half's color, and its right half's.

    Returns:
        tuple: The left half's RGB (the opaque color) and the right half's (blended by alpha).

    """
    screen = required(pygame.display.get_surface(), what='the display surface')
    well = editor.scene.color_well.rect
    left = screen.get_at((well.x + well.width // 4, well.centery))
    right = screen.get_at((well.x + 3 * well.width // 4, well.centery))
    return tuple(left)[:3], tuple(right)[:3]


class TestTheSlidersCallbacksInTheRunningEditor:
    """Real mouse and key events, through the real frame loop, reach the editor's handlers.

    The widgets are wired only by the callbacks setup_sliders_and_color_well gives them: without
    any one of them, one of these tests fails.
    """

    @staticmethod
    def _assert_the_color_follows(editor, *, slider_name, value):
        """The slider's value is in the editor's color, and the color well shows it."""
        expected = [255, 255, 255, 255]
        expected[SLIDERS_BY_COLOR_INDEX[slider_name]] = value
        assert editor.scene.canvas.active_color == tuple(expected)
        left, right = _well_on_the_screen(editor)
        assert left == tuple(expected[:3])
        if slider_name == 'alpha_slider':
            assert right != left

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('slider_name', SLIDERS_BY_COLOR_INDEX)
    def test_pressing_a_slider_changes_the_color(self, slider_name):
        """A press on a slider's middle: the canvas color and the color well take its value."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            slider = getattr(editor.scene, slider_name)

            editor.click(_center_of(slider.rect))

            assert 0 < slider.value < 255
            self._assert_the_color_follows(editor, slider_name=slider_name, value=slider.value)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('slider_name', SLIDERS_BY_COLOR_INDEX)
    def test_typing_a_value_changes_the_color(self, slider_name):
        """42 and Enter in a slider's text box: the canvas color and the color well take it."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            slider = getattr(editor.scene, slider_name)

            editor.click(_center_of(slider.text_sprite.rect))
            for key in (pygame.K_4, pygame.K_2, pygame.K_RETURN):
                editor.press_key(key)
            editor.settle()

            assert slider.value == 42
            self._assert_the_color_follows(editor, slider_name=slider_name, value=42)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('slider_name', SLIDERS_BY_COLOR_INDEX)
    def test_the_hex_tab_changes_what_a_slider_shows_and_reads(self, slider_name):
        """A press on the hex tab: a typed 10 is 16, and shown as 10; the decimal tab shows 16."""
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            slider = getattr(editor.scene, slider_name)
            tabs = editor.scene.tab_control.rect
            decimal_tab = (tabs.x + tabs.width // 4, tabs.centery)
            hex_tab = (tabs.x + 3 * tabs.width // 4, tabs.centery)
            assert slider.text_sprite.text == '255'

            editor.click(hex_tab)
            assert slider.text_sprite.text == 'FF'
            # 10 has no hex letter: only the format makes it 16
            editor.click(_center_of(slider.text_sprite.rect))
            for key in (pygame.K_1, pygame.K_0, pygame.K_RETURN):
                editor.press_key(key)
            editor.settle()
            assert slider.value == 16
            assert slider.text_sprite.text == '10'

            editor.click(decimal_tab)
            assert slider.text_sprite.text == '16'


class TestCommitSliderTextBoxes:
    """Test committing typed text when a slider's text box loses focus (a click elsewhere)."""

    @staticmethod
    def _activate_with_text(slider, text):
        """Put the slider's text box in editing mode holding the given text."""
        slider.original_value = slider.value
        slider.text_sprite.is_active = True
        slider.text_sprite.text = text

    def test_decimal_text_commits_value_and_color(self, editor):
        """Decimal text sets the slider value, the colors follow, and the box deactivates."""
        slider = editor.red_slider
        self._activate_with_text(slider, '120')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 120
        assert slider.original_value == 120
        assert slider.text_sprite.text == '120'
        assert slider.text_sprite.is_active is False
        assert editor.color_well.active_color == (120, 255, 255, 255)
        assert editor.canvas.active_color == (120, 255, 255, 255)

    def test_hex_text_commits_value_shown_in_hex_format(self, editor):
        """Text with hex letters is parsed as hex and shown in hex in hex format."""
        editor.slider_input_format = '%X'
        slider = editor.green_slider
        self._activate_with_text(slider, 'ff')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=editor.red_slider)

        assert slider.value == 255
        assert slider.text_sprite.text == 'FF'
        assert slider.text_sprite.is_active is False

    def test_digits_typed_on_the_hex_tab_are_hex(self, editor):
        """On the hex tab "10" is 16, not 10 (BUGS.md #110 item 3)."""
        editor.slider_input_format = '%X'
        slider = editor.green_slider
        self._activate_with_text(slider, '10')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 16
        assert slider.text_sprite.text == '10'

    def test_digits_typed_on_the_decimal_tab_are_decimal(self, editor):
        """On the decimal tab "10" is 10."""
        slider = editor.green_slider
        self._activate_with_text(slider, '10')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 10
        assert slider.text_sprite.text == '10'

    def test_alpha_text_is_committed_too(self, editor):
        """The alpha text box is committed like the color channels."""
        slider = editor.alpha_slider
        self._activate_with_text(slider, '64')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 64
        assert slider.text_sprite.is_active is False
        assert editor.color_well.active_color == (255, 255, 255, 64)

    @pytest.mark.parametrize('typed_text', ['', '   ', '999', 'zz'])
    def test_empty_out_of_range_or_invalid_text_restores_original(self, editor, typed_text):
        """Empty, out-of-range or unparsable text restores the original value."""
        slider = editor.blue_slider
        slider.value = 42
        self._activate_with_text(slider, typed_text)

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 42
        assert slider.text_sprite.text == '42'
        assert slider.text_sprite.is_active is False

    @pytest.mark.parametrize('typed_text', ['', '999', 'zz'])
    def test_restoring_on_the_hex_tab_writes_hex(self, editor, typed_text):
        """On the hex tab a restored original value is written in hex ('2A', not '42')."""
        editor.slider_input_format = '%X'
        slider = editor.blue_slider
        slider.value = 42
        self._activate_with_text(slider, typed_text)

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=None)

        assert slider.value == 42
        assert slider.text_sprite.text == '2A'
        assert slider.text_sprite.is_active is False

    def test_clicking_the_same_slider_keeps_editing(self, editor):
        """Clicking the slider being edited leaves its text box active and untouched."""
        slider = editor.red_slider
        self._activate_with_text(slider, '7')

        editor._slider_manager.commit_slider_text_boxes(clicked_slider=slider)

        assert slider.text_sprite.is_active is True
        assert slider.text_sprite.text == '7'
        assert slider.value == 255


class TestInteraction:
    """Test click detection and keyboard routing to slider text boxes."""

    def test_detect_clicked_slider_finds_text_box_under_mouse(self, editor):
        """A click on a color slider's text box names that slider."""
        slider_manager = editor._slider_manager

        blue_text_center = _center_of(editor.blue_slider.text_sprite.rect)

        alpha_text_center = _center_of(editor.alpha_slider.text_sprite.rect)

        assert slider_manager.detect_clicked_slider(blue_text_center) is editor.blue_slider
        assert slider_manager.detect_clicked_slider(alpha_text_center) is editor.alpha_slider
        assert slider_manager.detect_clicked_slider(_outside_everything()) is None

    def test_text_input_returns_false_when_no_text_box_active(self, editor):
        """No active text box means the key is not consumed."""
        key_event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_1, unicode='1')

        assert editor._slider_manager.handle_slider_text_input(key_event) is False

    def test_text_input_goes_to_active_text_box(self, editor):
        """A digit typed into the active text box is appended to its text."""
        slider = editor.alpha_slider
        slider.text_sprite.is_active = True
        slider.text_sprite.text = ''
        key_event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_7, unicode='7', mod=0)

        result = editor._slider_manager.handle_slider_text_input(key_event)

        assert result is None
        assert slider.text_sprite.text == '7'

    def test_escape_in_active_text_box_is_consumed_and_restores(self, editor):
        """Escape restores the original value and is consumed so the game keeps running."""
        slider = editor.red_slider
        slider.value = 33
        slider.original_value = 33
        slider.text_sprite.is_active = True
        slider.text_sprite.text = '1'
        key_event = events.KeyEvent(pygame.KEYDOWN, key=pygame.K_ESCAPE, unicode='', mod=0)

        result = editor._slider_manager.handle_slider_text_input(key_event)

        assert result is True
        assert slider.text_sprite.is_active is False
        assert slider.text_sprite.text == '33'


class TestColorApi:
    """Test reading the current color and setting it with apply_color."""

    def test_get_current_color_reads_sliders(self, editor):
        """The current color is the RGBA slider values, alpha included."""
        editor._slider_manager.apply_color(red=10, green=20, blue=30, alpha=40)

        assert editor._slider_manager.get_current_color() == (10, 20, 30, 40)

    def test_apply_color_sets_sliders_text_color_well_and_canvas(self, editor):
        """apply_color sets the four sliders, their text, the color well and the canvas."""
        editor.slider_input_format = '%X'

        editor._slider_manager.apply_color(red=1, green=2, blue=171, alpha=4)

        assert [slider.value for slider in editor._slider_manager.channel_sliders()] == [
            1,
            2,
            171,
            4,
        ]
        assert editor.blue_slider.text_sprite.text == 'AB'
        assert editor.color_well.active_color == (1, 2, 171, 4)
        assert editor.color_well.dirty == 1
        assert editor.canvas.active_color == (1, 2, 171, 4)

    def test_apply_color_clamps_through_the_sliders(self, editor):
        """Out-of-range channels are clamped by the sliders before the colors are set."""
        editor._slider_manager.apply_color(red=-3, green=300, blue=0, alpha=255)

        assert editor.color_well.active_color == (0, 255, 0, 255)
        assert editor.canvas.active_color == (0, 255, 0, 255)

    def test_apply_color_sets_the_color_well_and_the_canvas(self, editor):
        """The real editor's canvas exists before its sliders: both take the color."""
        editor._slider_manager.apply_color(red=5, green=6, blue=7, alpha=8)

        assert editor.color_well.active_color == (5, 6, 7, 8)
        assert editor.canvas.active_color == (5, 6, 7, 8)


class TestSampleColorFromScreen:
    """Test sampling a screen pixel into the sliders."""

    @pytest.mark.draws_frames
    def test_sampled_pixel_sets_sliders_with_opaque_alpha(self, editor, screen):
        """The pixel's RGB goes to the sliders and alpha is forced to 255."""
        screen.fill((12, 34, 56))
        editor.alpha_slider.value = 7

        editor._slider_manager.sample_color_from_screen((5, 5))

        assert editor.red_slider.value == 12
        assert editor.green_slider.value == 34
        assert editor.blue_slider.value == 56
        assert editor.alpha_slider.value == 255
        assert editor.canvas.active_color == (12, 34, 56, 255)

    def test_sampling_rgb_color_without_alpha_component(self, editor):
        """A screen that answers with a 3-component color is sampled too."""
        editor.screen = SimpleNamespace(get_at=lambda position: (9, 8, 7))

        editor._slider_manager.sample_color_from_screen((0, 0))

        assert editor.color_well.active_color == (9, 8, 7, 255)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.slider_manager', 'Error sampling color from screen'
    )
    def test_sampling_without_screen_leaves_sliders_unchanged(self, editor, caplog):
        """With no screen the error is logged and the sliders keep their values."""
        editor.screen = None

        editor._slider_manager.sample_color_from_screen((0, 0))

        assert editor.color_well.active_color == (255, 255, 255, 255)
        assert 'Error sampling color from screen' in caplog.text
        # The logged error is the explicit check's, which names what was missing
        assert 'MissingValueError: the editor screen is missing' in caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.slider_manager', 'Error sampling color from screen'
    )
    def test_sampling_off_the_screen_leaves_sliders_unchanged(self, editor, screen, caplog):
        """A position outside the screen is logged and samples nothing."""
        off_screen = (screen.get_width() + 10, screen.get_height() + 10)

        editor._slider_manager.sample_color_from_screen(off_screen)

        assert editor.color_well.active_color == (255, 255, 255, 255)
        assert 'Error sampling color from screen' in caplog.text

    @pytest.mark.draws_frames
    def test_error_setting_the_sliders_propagates(self, editor, screen, mocker):
        """Only reading the screen is guarded: an error applying the sampled color is raised."""
        screen.fill((12, 34, 56))
        mocker.patch.object(
            editor._slider_manager,
            'apply_color',
            side_effect=AttributeError('editor has no color well'),
        )

        with pytest.raises(AttributeError, match='editor has no color well'):
            editor._slider_manager.sample_color_from_screen((5, 5))


class TestControllerSliderMode:
    """Test detecting controllers in a slider mode."""

    @staticmethod
    def _mode_switcher(modes):
        """Build a mode switcher stand-in answering the given controller modes.

        Returns:
            SimpleNamespace: The mode switcher.

        """
        return SimpleNamespace(
            controller_modes=dict(modes),
            get_controller_mode=lambda controller_id: modes[controller_id],
        )

    def test_no_mode_switcher_means_no_slider_mode(self, editor):
        """An editor without a mode switcher has no controller in slider mode."""
        assert editor._slider_manager.is_any_controller_in_slider_mode() is False

    def test_controller_in_slider_mode_is_detected(self, editor):
        """A controller in the green slider mode is detected."""
        editor.mode_switcher = self._mode_switcher(
            {0: SimpleNamespace(value='canvas'), 1: None, 2: SimpleNamespace(value='g_slider')},
        )

        assert editor._slider_manager.is_any_controller_in_slider_mode() is True

    def test_controller_in_alpha_slider_mode_is_detected(self, editor):
        """The alpha slider mode is a slider mode too (BUGS.md #153)."""
        editor.mode_switcher = self._mode_switcher({0: SimpleNamespace(value='a_slider')})

        assert editor._slider_manager.is_any_controller_in_slider_mode() is True

    def test_controllers_outside_slider_modes_are_not_detected(self, editor):
        """Controllers in other modes, or with no mode, are not in slider mode."""
        editor.mode_switcher = self._mode_switcher(
            {0: SimpleNamespace(value='film_strip'), 1: None},
        )

        assert editor._slider_manager.is_any_controller_in_slider_mode() is False


@pytest.fixture
def real_editor(screen, mocker):
    """Build a real Bitmappy editor on the real display, with a fresh controller manager.

    Returns:
        BitmapEditorScene: The editor.

    """
    from bitmappy.controllers.manager import MultiControllerManager
    from bitmappy.editor import BitmapEditorScene

    mocker.patch.object(MultiControllerManager, '_instance', None)
    return BitmapEditorScene(options={})


class TestClickAwayCommitInTheRealEditor:
    """Typed slider text committed by clicking elsewhere, in the running editor."""

    @pytest.mark.draws_frames
    def test_click_away_commit_changes_the_color_too(self):
        """Clicking away from typed red text sets the color well and canvas color, as Enter does.

        The click-away commit used to set only the slider value, so the color well and the
        canvas kept painting the old color.
        """
        with running_editor_manager() as manager:
            editor = TypingEditor(manager)
            editor.type_into(editor.scene.red_slider, '200')

            editor.click(_center_of(editor.scene.green_slider.text_sprite.rect))

            assert editor.scene.red_slider.value == 200
            assert editor.scene.red_slider.text_sprite.is_active is False
            assert editor.scene.color_well.active_color == (200, 255, 255, 255)
            assert editor.scene.canvas.active_color == (200, 255, 255, 255)

    @pytest.mark.draws_frames
    def test_click_away_commits_the_alpha_text_box(self):
        """Clicking away from typed alpha text commits it and stops the box taking keys.

        The click-away loop covered only R, G and B, so the alpha box stayed active.
        """
        with running_editor_manager() as manager:
            editor = TypingEditor(manager)
            editor.type_into(editor.scene.alpha_slider, '128')

            editor.click(_center_of(editor.scene.red_slider.text_sprite.rect))

            assert editor.scene.alpha_slider.text_sprite.is_active is False
            assert editor.scene.alpha_slider.value == 128
            assert editor.scene.color_well.active_color == (255, 255, 255, 128)
            assert editor.scene.canvas.active_color == (255, 255, 255, 128)
            assert editor.scene.red_slider.text_sprite.is_active is True


class TypingEditor(UndoingEditor):
    """The running editor with slider text boxes to type in, and what each change reported."""

    def __init__(self, manager) -> None:
        """Let the editor settle, then note every value the red slider reports."""
        super().__init__(manager)
        self.settle()
        self.changes: list[int] = []
        report_to_the_editor = self.scene.red_slider.on_change

        def note_the_change(slider) -> None:
            self.changes.append(slider.value)
            report_to_the_editor(slider)

        self.scene.red_slider.on_change = note_the_change

    def type_into(self, slider, text: str) -> None:
        """Click the slider's text box, then press the keys of the text."""
        self.click(_center_of(slider.text_sprite.rect))
        assert slider.text_sprite.is_active is True
        for character in text:
            self.press_key(pygame.key.key_code(character))

    def press_button(self, position: tuple[int, int], *, button: int) -> None:
        """Press and release a mouse button at a screen position, then settle."""
        for event_type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            self.run_frame(pygame.event.Event(event_type, pos=position, button=button))
        self.settle()

    def press_and_settle(self, key: int) -> None:
        """Press and release a key, then settle (a quit is asked for on the next frame)."""
        self.press_key(key)
        self.settle()

    def empty_place(self) -> tuple[int, int]:
        """A screen position with no sprite under it.

        Returns:
            tuple[int, int]: The position.

        """
        width, height = self.scene.screen_width, self.scene.screen_height
        return next(
            (x, y)
            for y in range(height - 2, 0, -7)
            for x in range(width - 2, 0, -7)
            if not self.scene.sprites_at_position(pos=(x, y))
        )

    def format_tab(self, label: str) -> tuple[int, int]:
        """The screen position of a format tab, '%d' or '%X'.

        Returns:
            tuple[int, int]: The middle of the tab.

        """
        tabs = self.scene.tab_control
        index = tabs.tabs.index(label)
        return (tabs.rect.x + (2 * index + 1) * tabs.tab_width // 2, tabs.rect.centery)

    def animation(self) -> str:
        """The name of the first animation on the canvas."""
        return next(iter(self.scene.canvas.animated_sprite.animations))

    def open_menu_dialog_and_cancel(self, name: str) -> None:
        """Click a menu item, then close the dialog it opens with Escape."""
        (item,) = [item for item in self.scene.menu_bar.menu_items.values() if item.name == name]
        self.click(item.rect.center)
        assert self.manager.active_scene is not self.scene
        self.press_and_settle(pygame.K_ESCAPE)
        assert self.manager.active_scene is self.scene

    def pause_and_resume(self) -> None:
        """Open the pause screen over the editor, then resume with Space."""
        self.scene.pause()
        self.settle()
        assert self.manager.active_scene is not self.scene
        self.press_and_settle(pygame.K_SPACE)
        assert self.manager.active_scene is self.scene

    def ask_to_quit_and_cancel(self) -> None:
        """Close the window with unsaved changes, then cancel the quit prompt."""
        self.scene.canvas.canvas_interface.set_pixel_at(3, 3, (9, 8, 7, 255))
        self.run_frame(pygame.event.Event(pygame.QUIT))
        self.settle()
        assert isinstance(self.manager.active_scene, ConfirmationDialogScene)
        self.press_and_settle(pygame.K_ESCAPE)
        assert self.manager.active_scene is self.scene

    def window_event(self, event_type: int) -> None:
        """Post a window event, then settle."""
        self.run_frame(pygame.event.Event(event_type))
        self.settle()

    def box_on_screen(self, slider) -> bytes:
        """The screen's pixels over a slider's text box: what the player reads.

        Without its top and bottom rows, which it shares with the next sliders' boxes.
        """
        screen = required(pygame.display.get_surface(), what='the display surface')
        own_rows = slider.text_sprite.rect.inflate(0, -6)
        return pygame.image.tobytes(screen.subsurface(own_rows), 'RGB')

    def assert_each_box_shows_its_value(self) -> None:
        """Every slider box not being edited shows its value, on the screen, and one has the keys.

        The value is set again from code, which writes it in the box: the screen must not change.
        """
        self.settle()
        assert len([sprite for sprite in self.scene.all_sprites if _has_the_keys(sprite)]) <= 1
        for slider in self.scene.slider_manager.channel_sliders():
            if slider.text_sprite.is_active:
                continue
            shown = self.box_on_screen(slider)
            slider.value = slider.value
            self.settle()
            assert shown == self.box_on_screen(slider), (
                f'slider {slider.name} is {slider.value}, and its box shows something else'
            )


def _has_the_keys(sprite) -> bool:
    """Whether the sprite has the keyboard focus."""
    return bool(getattr(sprite, 'is_active', False))


# Every way out of the box that commits: the value red ends with, and all it reported
WAYS_THAT_COMMIT = {
    'click the canvas': lambda editor: editor.click(editor.canvas_point(x=5, y=5)),
    'click the color well': lambda editor: editor.click(editor.scene.color_well.rect.center),
    'click an empty place': lambda editor: editor.click(editor.empty_place()),
    'click a frame of the film strip': lambda editor: editor.click_frame(
        animation=editor.animation(), frame=0
    ),
    'click the film strip off its frames': lambda editor: editor.click(
        editor.strip_position_off_the_frames(editor.animation())
    ),
    'click the hex tab': lambda editor: editor.click(editor.format_tab('%X')),
    'click the decimal tab, already on': lambda editor: editor.click(editor.format_tab('%d')),
    'click the green slider': lambda editor: editor.click(editor.scene.green_slider.rect.center),
    'click the green box': lambda editor: editor.click(
        editor.scene.green_slider.text_sprite.rect.center
    ),
    'click the menu bar': lambda editor: editor.click((
        editor.scene.menu_bar.rect.right - 5,
        editor.scene.menu_bar.rect.centery,
    )),
    'click the AI box': lambda editor: editor.click(editor.scene.debug_text.rect.center),
    'middle-click the canvas': lambda editor: editor.press_button(
        editor.canvas_point(x=5, y=5), button=2
    ),
    'Enter': lambda editor: editor.press_and_settle(pygame.K_RETURN),
    'keypad Enter': lambda editor: editor.press_and_settle(pygame.K_KP_ENTER),
    'Tab': lambda editor: editor.press_and_settle(pygame.K_TAB),
    'menu New, then Escape': lambda editor: editor.open_menu_dialog_and_cancel('New'),
    'menu Save, then Escape': lambda editor: editor.open_menu_dialog_and_cancel('Save'),
    'menu Load, then Escape': lambda editor: editor.open_menu_dialog_and_cancel('Load'),
}
# What happens without the box being left: the text is kept, and can be committed afterwards
WAYS_THAT_KEEP_EDITING = {
    'pause and resume': TypingEditor.pause_and_resume,
    'close the window, then cancel': TypingEditor.ask_to_quit_and_cancel,
    'the window loses the focus': lambda editor: editor.window_event(pygame.WINDOWFOCUSLOST),
    'the window is minimized': lambda editor: editor.window_event(pygame.WINDOWMINIMIZED),
    'Ctrl+Z': lambda editor: editor.press_with_control(pygame.K_z),
    'O, the onion skin key': lambda editor: editor.press_and_settle(pygame.K_o),
    'Q, the quit key': lambda editor: editor.press_and_settle(pygame.K_q),
    'the right arrow': lambda editor: editor.press_and_settle(pygame.K_RIGHT),
}
# The typed text, whether the hex tab is on, and the value it commits (None: the old value stays)
TYPED_TEXTS = [
    pytest.param('', False, None, id='nothing'),
    pytest.param('999', False, None, id='999'),
    pytest.param('255', False, None, id='the-old-value'),
    pytest.param('2', False, 2, id='2'),
    pytest.param('0', False, 0, id='0'),
    pytest.param('c8', False, 200, id='c8-on-the-decimal-tab'),
    pytest.param('c8', True, 200, id='C8-hex'),
    pytest.param('10', True, 16, id='10-hex'),
    pytest.param('999', True, None, id='999-hex'),
    pytest.param('g', True, None, id='G-hex'),
]


@pytest.fixture
def typing_editor():
    """The running editor, ready to type in a slider's box.

    Yields:
        TypingEditor: The editor.

    """
    with running_editor_manager() as manager:
        editor = TypingEditor(manager)
        yield editor
        # As the editor's cleanup does: the AI box may have taken the focus
        editor.scene.debug_text.deactivate()


@pytest.mark.draws_frames
class TestATypedValueSurvivesEveryWayOutOfTheBox:
    """However a slider's box is left, it shows the slider's value, and what was typed is it.

    bugs/2026-12-15-clicking-the-canvas-drops-a-typed-slider-value.md. The input is posted to the
    running editor, and the boxes are read off the screen.
    """

    @pytest.mark.parametrize('way', WAYS_THAT_COMMIT)
    def test_leaving_commits_the_typed_value_once(self, typing_editor, way):
        """200 typed in red is red's value after leaving, reported once, and the box shows it."""
        editor = typing_editor
        editor.type_into(editor.scene.red_slider, '200')

        WAYS_THAT_COMMIT[way](editor)

        editor.assert_each_box_shows_its_value()
        assert editor.scene.red_slider.text_sprite.is_active is False
        assert editor.scene.red_slider.value == 200
        assert editor.scene.red_slider.text_sprite.text == (
            'C8' if way.endswith('hex tab') else '200'
        )
        assert editor.changes == [200]
        assert editor.scene.canvas.active_color[0] == 200
        assert editor.scene.color_well.active_color == editor.scene.canvas.active_color

    @pytest.mark.parametrize('way', WAYS_THAT_KEEP_EDITING)
    def test_what_does_not_leave_the_box_keeps_the_text(self, typing_editor, way):
        """The box still holds 200, not yet the value, and Enter commits it afterwards."""
        editor = typing_editor
        box = editor.scene.red_slider.text_sprite
        editor.type_into(editor.scene.red_slider, '200')

        WAYS_THAT_KEEP_EDITING[way](editor)

        assert (box.is_active, box.text, editor.changes) == (True, '200', [])
        editor.assert_each_box_shows_its_value()
        editor.press_and_settle(pygame.K_RETURN)
        assert editor.changes == [200]
        editor.assert_each_box_shows_its_value()

    @pytest.mark.parametrize('way', ['click the canvas', 'click the green box', 'Enter', 'Tab'])
    @pytest.mark.parametrize(('text', 'is_hex', 'committed'), TYPED_TEXTS)
    def test_invalid_or_unchanged_text_shows_the_old_value_again(
        self, typing_editor, way, text, is_hex, committed
    ):
        """Valid text is committed; empty, invalid or unchanged text reports no change."""
        editor = typing_editor
        if is_hex:
            editor.click(editor.format_tab('%X'))
        editor.type_into(editor.scene.red_slider, text)

        WAYS_THAT_COMMIT[way](editor)

        editor.assert_each_box_shows_its_value()
        assert editor.scene.red_slider.text_sprite.is_active is False
        assert editor.scene.red_slider.value == (255 if committed is None else committed)
        assert editor.changes == ([] if committed is None else [committed])

    def test_a_press_on_its_own_slider_commits_then_takes_the_sliders_place(self, typing_editor):
        """The typed value is reported, then the value where the slider was pressed."""
        editor = typing_editor
        slider = editor.scene.red_slider
        editor.type_into(slider, '200')

        editor.click(slider.rect.center)

        editor.assert_each_box_shows_its_value()
        assert editor.changes == [200, slider.value]
        assert slider.value != 200

    @pytest.mark.parametrize('place', ['canvas', 'empty place'])
    def test_a_right_click_samples_over_the_typed_value(self, typing_editor, place):
        """The sampled color is the player's last word, and every box shows it."""
        editor = typing_editor
        editor.type_into(editor.scene.red_slider, '200')
        position = editor.canvas_point(x=5, y=5) if place == 'canvas' else editor.empty_place()

        editor.press_button(position, button=3)

        editor.assert_each_box_shows_its_value()
        assert editor.scene.red_slider.text_sprite.is_active is False
        assert editor.scene.red_slider.value == (255 if place == 'canvas' else 0)

    def test_escape_shows_the_old_value_again(self, typing_editor):
        """Escape cancels: the value the box had is back, and nothing is reported."""
        editor = typing_editor
        editor.type_into(editor.scene.red_slider, '200')

        editor.press_and_settle(pygame.K_ESCAPE)

        editor.assert_each_box_shows_its_value()
        assert editor.scene.red_slider.text_sprite.is_active is False
        assert editor.scene.red_slider.value == 255
        assert editor.changes == []

    def test_the_click_on_the_canvas_paints_the_typed_color_as_one_undo_step(self, typing_editor):
        """The same click paints with the typed color; undo takes the pixel, not the color."""
        editor = typing_editor
        pixel_before = editor.pixel_at(x=5, y=5)
        steps_before = editor.undo_steps()
        editor.type_into(editor.scene.red_slider, '200')

        editor.click(editor.canvas_point(x=5, y=5))

        assert editor.pixel_at(x=5, y=5) == (200, 255, 255)
        assert editor.undo_steps() == steps_before + 1
        editor.press_with_control(pygame.K_z)
        assert editor.pixel_at(x=5, y=5) == pixel_before
        assert editor.undo_steps() == steps_before
        assert editor.scene.red_slider.value == 200

    def test_a_press_on_a_slider_box_takes_the_keys_from_the_ai_box(self, typing_editor):
        """The digit typed after the press goes to the slider's box alone."""
        editor = typing_editor
        editor.click(editor.scene.debug_text.rect.center)
        editor.press_key(pygame.K_a)

        editor.type_into(editor.scene.green_slider, '7')

        assert editor.scene.debug_text.text == 'a'
        assert editor.scene.green_slider.text_sprite.text == '7'
        editor.assert_each_box_shows_its_value()


@pytest.mark.draws_frames
def test_a_controller_turning_another_slider_leaves_the_typed_text_alone():
    """The D-pad turns green; 200 typed in red is still being typed, and Enter commits it.

    The change set all four sliders, which ended the typing in red and dropped its text.
    """
    pad = stand_in_pad(instance_id=9)
    with running_editor_with_devices(descriptors=[pad]) as running:
        editor = TypingEditor(running.manager)
        running.controller_press(instance_id=9, button=pygame.CONTROLLER_BUTTON_START)
        slot = editor.scene.multi_controller_manager.get_controller_id(9)
        editor.scene.mode_switcher.controller_modes[slot].switch_to_mode(
            ControllerMode.G_SLIDER, clock.elapsed_seconds()
        )
        editor.type_into(editor.scene.red_slider, '200')

        running.controller_press(instance_id=9, button=pygame.CONTROLLER_BUTTON_DPAD_LEFT)
        editor.settle()

        assert editor.scene.green_slider.value == 254
        assert editor.scene.canvas.active_color == (255, 254, 255, 255)
        assert editor.scene.red_slider.text_sprite.text == '200'
        editor.press_and_settle(pygame.K_RETURN)
        editor.assert_each_box_shows_its_value()
        assert editor.scene.canvas.active_color == (200, 254, 255, 255)


def _edit_a_slider_box(editor: TypingEditor) -> None:
    """Type in red's box."""
    editor.type_into(editor.scene.red_slider, '20')


def _edit_the_ai_box(editor: TypingEditor) -> None:
    """Type in the AI box."""
    editor.click(editor.scene.debug_text.rect.center)
    editor.press_key(pygame.K_a)


def _edit_an_animation_name(editor: TypingEditor) -> None:
    """Click the film strip's label, which opens its rename box, and type in it."""
    strip = editor.strip_sprite(editor.animation())
    label = next(iter(strip.film_strip_widget.animation_layouts.values()))
    editor.click((strip.rect.x + label.centerx, strip.rect.y + label.centery))
    assert strip.film_strip_widget.editing_animation is not None
    editor.press_key(pygame.K_a)


TEXT_BOXES = {
    'slider box': _edit_a_slider_box,
    'AI box': _edit_the_ai_box,
    'rename box': _edit_an_animation_name,
}


@pytest.mark.draws_frames
class TestEscapeInATextBoxOnlyCancelsTheEdit:
    """bugs/2026-12-16-escape-in-a-text-box-quits-the-game.md."""

    @staticmethod
    def _is_quitting(editor: TypingEditor) -> bool:
        """Whether the editor is ending, or asks if it should."""
        return editor.manager.quit_requested or editor.manager.active_scene is not editor.scene

    @pytest.mark.parametrize('has_unsaved_changes', [False, True], ids=['saved', 'unsaved'])
    @pytest.mark.parametrize('text_box', TEXT_BOXES)
    def test_escape_does_not_quit_and_the_next_one_does(
        self, typing_editor, text_box, has_unsaved_changes
    ):
        """The first Escape ends the typing; with no box being edited, Escape quits as before."""
        editor = typing_editor
        if has_unsaved_changes:
            editor.scene.canvas.canvas_interface.set_pixel_at(3, 3, (9, 8, 7, 255))
        TEXT_BOXES[text_box](editor)

        editor.press_and_settle(pygame.K_ESCAPE)

        assert not self._is_quitting(editor)

        editor.press_and_settle(pygame.K_ESCAPE)

        assert self._is_quitting(editor)
        assert editor.manager.quit_requested is not has_unsaved_changes

    @pytest.mark.parametrize('text_box', TEXT_BOXES)
    def test_q_typed_in_a_text_box_does_not_quit(self, typing_editor, text_box):
        """Q is a letter while typing, not the quit key."""
        TEXT_BOXES[text_box](typing_editor)

        typing_editor.press_and_settle(pygame.K_q)

        assert not self._is_quitting(typing_editor)


class TestSliderModeIndicatorsInTheRealEditor:
    """A controller in a slider mode is shown once, centred on its own slider."""

    CONTROLLER_ID = 0
    CONTROLLER_YELLOW = (255, 255, 0)

    def _put_controller_in_red_slider_mode(self, editor, mocker) -> None:
        """Connect a yellow controller and switch it to the red slider mode, as L2/R2 do."""
        from bitmappy.controllers.manager import ControllerInfo, ControllerStatus
        from bitmappy.controllers.modes import ControllerMode
        from glitchygames import clock

        manager = editor.multi_controller_manager
        manager.controllers[self.CONTROLLER_ID] = ControllerInfo(
            controller_id=self.CONTROLLER_ID,
            instance_id=self.CONTROLLER_ID,
            status=ControllerStatus.ACTIVE,
            color=self.CONTROLLER_YELLOW,
        )
        # Its pad is plugged in, so the scan each render makes keeps it
        editor_sees_stand_in_pads(mocker, instance_ids=[self.CONTROLLER_ID])
        editor.controller_handler.render_visual_indicators()
        editor.mode_switcher.controller_modes[self.CONTROLLER_ID].switch_to_mode(
            ControllerMode.R_SLIDER,
            clock.elapsed_seconds(),
        )
        editor.controller_handler.update_controller_visual_indicator_for_mode(
            self.CONTROLLER_ID,
            ControllerMode.R_SLIDER,
        )
        editor.controller_handler.render_visual_indicators()

    @pytest.mark.draws_frames
    def test_only_the_controllers_slider_shows_its_indicator(self, real_editor, screen, mocker):
        """The indicator is drawn centred on the red slider, and on no other slider.

        The slider widget used to draw every slider-mode indicator again at the top-left of
        all four sliders.
        """
        self._put_controller_in_red_slider_mode(real_editor, mocker)
        screen.fill((0, 0, 0))

        real_editor.all_sprites.update()
        real_editor.all_sprites.draw(screen)

        red_center = _center_of(real_editor.red_slider.rect)
        assert tuple(screen.get_at(red_center))[:3] == self.CONTROLLER_YELLOW
        for slider in (
            real_editor.alpha_slider,
            real_editor.red_slider,
            real_editor.green_slider,
            real_editor.blue_slider,
        ):
            top_left_inside = (slider.rect.x + 1, slider.rect.y + 1)
            assert tuple(screen.get_at(top_left_inside))[:3] != self.CONTROLLER_YELLOW
