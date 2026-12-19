"""Test suite for MultiLineTextBox coverage.

This module tests MultiLineTextBox key handling, activation/deactivation,
mouse wheel scrolling, and regular key input including backspace, delete,
and navigation, on real surfaces with the real (FontManager) font and real events.
"""

import functools
import itertools
import logging
import random
from pathlib import Path

import pygame
import pygame.freetype
import pytest
from pydantic import BaseModel, ConfigDict

from glitchygames import clock
from glitchygames.checks import required
from glitchygames.events import MouseButtonEvent
from glitchygames.fonts import FontManager
from glitchygames.fonts import font_manager as font_manager_module
from glitchygames.fonts.font_manager import ink_extent
from glitchygames.fonts.shaping import render_shaped_line
from glitchygames.input.state import InputSnapshot, set_current_input
from glitchygames.recording import post_input_event
from glitchygames.replay.tools.golden_traces import golden_game
from glitchygames.scenes import Scene
from glitchygames.sprites import Sprite
from glitchygames.testing import regressed_seeds
from glitchygames.ui import MultiLineTextBox
from glitchygames.ui.input_settings import held_input_focus_widgets
from tests.fonts.font_fixtures import (
    fixture_font_path,
    font_manager_pygame_font,
    patch_shaping_capabilities,
    surface_pixels,
)
from tests.running_game_support import UndeliveredInputError, key_event
from tests.ui.key_repeat_support import BUSY_GAME, QUIET_GAME, watch_game_input
from tests.ui.mouse_capture_support import EMPTY_PLACE, WidgetsGame, scrollbar_thumb_center
from tests.ui.running_widgets_support import RunningWidgets, hold_modifiers, running_widgets

# Test constants
# The cursor's height before it followed the font's line height
FIXED_CURSOR_HEIGHT = 20
TEST_TEXTBOX_X = 10
TEST_TEXTBOX_Y = 20
TEST_TEXTBOX_WIDTH = 300
TEST_TEXTBOX_HEIGHT = 200

# Where the mouse is when a test says it is "outside" the text box
OUTSIDE_POSITION = (TEST_TEXTBOX_X + TEST_TEXTBOX_WIDTH + 50, TEST_TEXTBOX_Y + 10)


def _install_frame_input(*, modifiers=0, mouse_position=(0, 0)):
    """Make this frame's polled input (``current_input()``) hold modifiers and a mouse position.

    The text box reads held modifiers and the mouse from the frame's InputSnapshot, never from
    pygame. The autouse ``reset_engine_sources`` fixture (tests/harness.py) resets it after
    the test.
    """
    set_current_input(
        snapshot=InputSnapshot(
            pressed_scancodes=frozenset(),
            modifiers=modifiers,
            mouse_position=mouse_position,
            mouse_buttons=(False, False, False),
            mouse_focused=True,
        )
    )


def _create_multiline_textbox(text='', parent=None, on_submit=None):
    """Create a MultiLineTextBox with standard test configuration in a real sprite group.

    Returns:
        A MultiLineTextBox instance configured for testing.
    """
    return MultiLineTextBox(
        x=TEST_TEXTBOX_X,
        y=TEST_TEXTBOX_Y,
        width=TEST_TEXTBOX_WIDTH,
        height=TEST_TEXTBOX_HEIGHT,
        name='test_textbox',
        text=text,
        parent=parent,
        groups=pygame.sprite.LayeredDirty(),
        on_submit=on_submit,
    )


def _make_key_event(key, unicode_char='', mods=0):
    """Create a real KEYDOWN event.

    Returns:
        pygame.event.Event: An event with key, unicode, and mod attributes.
    """
    return pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode_char, mod=mods, scancode=0)


def _wheel_event(wheel_y):
    """Create a real MOUSEWHEEL event (positive y scrolls up).

    Returns:
        pygame.event.Event: The event.
    """
    return pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=wheel_y, flipped=False)


@pytest.fixture
def stage():
    """A running stage for the test's widgets (tests/ui/running_widgets_support.py).

    Yields:
        RunningWidgets: The stage.
    """
    with running_widgets() as running:
        yield running


@pytest.fixture
def held_modifiers(mocker):
    """The modifier keys the stage's later frames show held: none until a test sets them.

    Returns:
        The patched keyboard read: its ``return_value`` is what is held.
    """
    return hold_modifiers(mocker, modifiers=0)


def _stage_multiline_textbox(stage, *, text='', parent=None, on_submit=None):
    """Make the standard test box on a running stage, and draw a frame with it.

    Returns:
        MultiLineTextBox: The box.
    """
    return stage.place(
        MultiLineTextBox(
            x=TEST_TEXTBOX_X,
            y=TEST_TEXTBOX_Y,
            width=TEST_TEXTBOX_WIDTH,
            height=TEST_TEXTBOX_HEIGHT,
            name='test_textbox',
            text=text,
            parent=parent,
            groups=stage.groups,
            on_submit=on_submit,
        )
    )


def _press_on_the_stage(stage, held_modifiers, *, key, modifiers=0, unicode_char=''):
    """Press and let go of a key in one frame, the modifiers held through it."""
    held_modifiers.return_value = modifiers
    stage.press_key(key, modifiers=modifiers, unicode=unicode_char)
    held_modifiers.return_value = 0


class TestMultiLineTextBoxKeyDownEscape:
    """Test on_key_down_event() with Escape key."""

    @pytest.mark.draws_frames
    def test_escape_deactivates_textbox(self, stage):
        """Test Escape key deactivates the textbox."""
        textbox = _stage_multiline_textbox(stage, text='hello')
        textbox.activate()

        stage.type_key(pygame.K_ESCAPE)

        assert textbox.is_active is False
        assert pygame.key.get_repeat() == (0, 0)  # Key repeat is off again

    def test_escape_marks_the_box_to_redraw(self):
        """Escape marks the box to redraw.

        Called by hand: the box marks itself every frame (its update sets dirty = 2), so no
        running frame shows whether the key marked it. The handler's own contract.
        """
        textbox = _create_multiline_textbox(text='hello')
        textbox.activate()
        textbox.dirty = 0
        _install_frame_input(modifiers=0)

        textbox.on_key_down_event(_make_key_event(pygame.K_ESCAPE))

        assert textbox.is_active is False
        assert textbox.dirty == 2

    def test_escape_does_nothing_when_inactive(self):
        """Test Escape does nothing when textbox is already inactive.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        textbox = _create_multiline_textbox(text='hello')
        textbox.is_active = False

        textbox.on_key_down_event(_make_key_event(pygame.K_ESCAPE))

        assert textbox.is_active is False
        assert textbox._original_text == 'hello'


class TestMultiLineTextBoxKeyDownCtrlD:
    """Test on_key_down_event() with Ctrl+D to clear."""

    @pytest.mark.draws_frames
    def test_ctrl_d_clears_text(self, stage, held_modifiers):
        """Test Ctrl+D clears text contents."""
        textbox = _stage_multiline_textbox(stage, text='some text content')
        textbox.is_active = True

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_d, modifiers=pygame.KMOD_CTRL)

        assert not textbox._original_text
        assert textbox.cursor_pos == 0
        assert textbox.selection_start is None
        assert textbox.selection_end is None

    def test_ctrl_d_marks_the_box_to_redraw(self):
        """Ctrl+D marks the box to redraw.

        Called by hand: the box marks itself every frame (its update sets dirty = 2), so no
        running frame shows whether the key marked it. The handler's own contract.
        """
        textbox = _create_multiline_textbox(text='some text content')
        textbox.is_active = True
        textbox.dirty = 0
        _install_frame_input(modifiers=pygame.KMOD_CTRL)

        textbox.on_key_down_event(_make_key_event(pygame.K_d))

        assert not textbox._original_text
        assert textbox.dirty == 2


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxKeyDownCtrlEnter:
    """Test on_key_down_event() with Ctrl+Enter for submission."""

    @pytest.mark.draws_frames
    def test_ctrl_enter_calls_on_submit(self, stage, held_modifiers):
        """Test Ctrl+Enter calls on_submit once with the text, and gives up the focus."""
        submitted = []
        textbox = _stage_multiline_textbox(stage, text='submitted text', on_submit=submitted.append)
        textbox.activate()

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert submitted == ['submitted text']
        # Ctrl+Enter submits: it does not type a newline
        assert textbox._original_text == 'submitted text'
        assert textbox.is_active is False
        assert held_input_focus_widgets() == []

    @pytest.mark.draws_frames
    def test_ctrl_enter_without_on_submit_keeps_the_selection(self, stage, held_modifiers):
        """Editing has not ended, so the selection stays with the focus."""
        textbox = _stage_multiline_textbox(stage, text='hello')
        textbox.activate()
        textbox.selection_start, textbox.selection_end = 1, 3

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert textbox.is_active is True
        assert (textbox.selection_start, textbox.selection_end) == (1, 3)
        textbox.deactivate()

    @pytest.mark.draws_frames
    def test_ctrl_enter_without_on_submit_only_logs(self, stage, held_modifiers, caplog):
        """Ctrl+Enter is logged, whatever handler the parent has: the box keeps the focus."""
        parent = _ParentWithTheOldHandler()
        textbox = _stage_multiline_textbox(stage, text='hello', parent=parent)
        textbox.activate()

        with caplog.at_level(logging.DEBUG, logger=textbox.log.name):
            _press_on_the_stage(
                stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL
            )

        assert f'MultiLineTextBox {textbox.name} has no on_submit' in caplog.text
        assert parent.submitted == []
        assert textbox._original_text == 'hello'
        assert textbox.is_active is True
        assert held_input_focus_widgets() == [textbox]

    @pytest.mark.draws_frames
    def test_on_submit_may_remove_the_box_and_put_another_in_its_place(self, stage, held_modifiers):
        """The box touches nothing after its callback: the replacement keeps the focus."""
        replacements = []
        state_the_callback_left = {}

        def replace(text):
            textbox.kill()
            textbox.dirty = 0
            state_the_callback_left.update(vars(textbox))
            replacement = MultiLineTextBox(
                x=0, y=0, width=50, height=40, text=f'after {text}', groups=stage.groups
            )
            replacement.activate()
            replacements.append(replacement)

        textbox = stage.place(
            MultiLineTextBox(
                x=0, y=0, width=200, height=40, text='old', groups=stage.groups, on_submit=replace
            )
        )
        textbox.activate()

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert stage.scene.widgets() == replacements
        assert replacements[0]._original_text == 'after old'
        assert held_input_focus_widgets() == replacements
        assert vars(textbox) == state_the_callback_left
        assert textbox.is_active is False

    @pytest.mark.draws_frames
    def test_on_submit_may_activate_the_box_again(self, stage, held_modifiers):
        """The box gives up the focus before its callback, so one that keeps typing has it."""
        textbox = _stage_multiline_textbox(
            stage, text='chat', on_submit=lambda _text: textbox.activate()
        )
        textbox.activate()

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert textbox.is_active is True
        assert held_input_focus_widgets() == [textbox]


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxActivateDeactivate:
    """Test activate() and deactivate() methods."""

    def test_activate_sets_active_and_starts_text_input(self, busy_game_input):
        """Test activate() sets active=True, starts text input and turns on key repeat.

        The game had stopped text input (SDL starts with it on, so a start would be no change).
        """
        textbox = _create_multiline_textbox()
        assert busy_game_input.text_input_on is False

        textbox.activate()

        assert textbox.is_active is True
        assert busy_game_input.text_input_on is True
        assert pygame.key.get_repeat() == (200, 200)
        textbox.deactivate()

    def test_deactivate_clears_active_and_stops_text_input(self, busy_game_input):
        """Test deactivate() sets active=False and gives the game its text input and repeat."""
        textbox = _create_multiline_textbox()
        textbox.activate()

        textbox.deactivate()

        assert textbox.is_active is False
        assert busy_game_input.text_input_on is False
        assert pygame.key.get_repeat() == BUSY_GAME.repeat


class TestMultiLineTextBoxMouseWheel:
    """Test on_mouse_wheel_event() scrolling."""

    @staticmethod
    def _scrollable_textbox(scroll_offset):
        textbox = _create_multiline_textbox(text='line1\nline2\nline3\n' * 20)
        textbox.scroll_offset = scroll_offset
        return textbox

    @staticmethod
    def _staged_scrollable_textbox(stage, scroll_offset):
        textbox = _stage_multiline_textbox(stage, text='line1\nline2\nline3\n' * 20)
        textbox.scroll_offset = scroll_offset
        return textbox

    @pytest.mark.draws_frames
    def test_wheel_scroll_up_decreases_offset(self, stage):
        """Test scrolling up decreases scroll_offset by three lines."""
        textbox = self._staged_scrollable_textbox(stage, 10)

        stage.turn_wheel(notches=1, at=textbox.rect.center)

        assert textbox.scroll_offset == 7

    @pytest.mark.draws_frames
    def test_wheel_scroll_down_increases_offset(self, stage):
        """Test scrolling down increases scroll_offset by three lines."""
        textbox = self._staged_scrollable_textbox(stage, 5)

        stage.turn_wheel(notches=-1, at=textbox.rect.center)

        assert textbox.scroll_offset == 8

    @pytest.mark.draws_frames
    def test_wheel_clamps_offset_to_zero(self, stage):
        """Test scrolling up does not go below 0."""
        textbox = self._staged_scrollable_textbox(stage, 1)

        stage.turn_wheel(notches=10, at=textbox.rect.center)

        assert textbox.scroll_offset == 0

    def test_wheel_does_nothing_when_mouse_outside(self):
        """Test mouse wheel is ignored when mouse is outside the textbox.

        Called by hand: the mouse manager hands the wheel only to the box under the pointer, so
        the box's own check of where the pointer is is reached no other way. The handler's own
        contract.
        """
        textbox = self._scrollable_textbox(10)
        assert not textbox.rect.collidepoint(OUTSIDE_POSITION)
        _install_frame_input(mouse_position=OUTSIDE_POSITION)

        textbox.on_mouse_wheel_event(_wheel_event(1))

        assert textbox.scroll_offset == 10

    @pytest.mark.draws_frames
    def test_wheel_syncs_scrollbar(self, stage):
        """Test mouse wheel scrolling syncs the scrollbar offset."""
        textbox = self._staged_scrollable_textbox(stage, 5)

        stage.turn_wheel(notches=-1, at=textbox.rect.center)

        assert textbox.scroll_offset == 8
        assert textbox.scrollbar.scroll_offset == textbox.scroll_offset


class TestMultiLineTextBoxRegularKeys:
    """Test _handle_regular_key() for text input, backspace, delete, navigation."""

    @staticmethod
    def _active_textbox(stage, text, cursor_pos):
        textbox = _stage_multiline_textbox(stage, text=text)
        textbox.is_active = True
        textbox.cursor_pos = cursor_pos
        return textbox

    @pytest.mark.draws_frames
    def test_typing_character_inserts_at_cursor(self, stage):
        """Test typing a character inserts it at the cursor position."""
        textbox = self._active_textbox(stage, 'helo', 3)

        stage.type_key(pygame.K_l, unicode='l')

        assert textbox._original_text == 'hello'
        assert textbox.cursor_pos == 4

    @pytest.mark.draws_frames
    def test_backspace_removes_character_before_cursor(self, stage):
        """Test backspace removes the character before the cursor."""
        textbox = self._active_textbox(stage, 'hello', 5)

        stage.type_key(pygame.K_BACKSPACE)

        assert textbox._original_text == 'hell'
        assert textbox.cursor_pos == 4

    @pytest.mark.draws_frames
    def test_backspace_at_position_zero_does_nothing(self, stage, mocker):
        """Test backspace at position 0 does not change cursor or text."""
        textbox = self._active_textbox(stage, 'hello', 0)
        pressed = mocker.spy(textbox, 'on_key_down_event')

        stage.type_key(pygame.K_BACKSPACE)

        assert pressed.call_count == 1
        assert textbox._original_text == 'hello'
        assert textbox.cursor_pos == 0

    @pytest.mark.draws_frames
    def test_delete_removes_character_at_cursor(self, stage):
        """Test delete removes the character at the cursor position."""
        textbox = self._active_textbox(stage, 'hello', 0)

        stage.type_key(pygame.K_DELETE)

        assert textbox._original_text == 'ello'
        assert textbox.cursor_pos == 0

    @pytest.mark.draws_frames
    def test_left_arrow_moves_cursor_left(self, stage):
        """Test left arrow moves cursor one position left."""
        textbox = self._active_textbox(stage, 'hello', 3)

        stage.type_key(pygame.K_LEFT)

        assert textbox.cursor_pos == 2

    @pytest.mark.draws_frames
    def test_right_arrow_moves_cursor_right(self, stage):
        """Test right arrow moves cursor one position right."""
        textbox = self._active_textbox(stage, 'hello', 2)

        stage.type_key(pygame.K_RIGHT)

        assert textbox.cursor_pos == 3

    @pytest.mark.draws_frames
    def test_left_arrow_clamps_at_zero(self, stage, mocker):
        """Test left arrow does not go below 0."""
        textbox = self._active_textbox(stage, 'hello', 0)
        pressed = mocker.spy(textbox, 'on_key_down_event')

        stage.type_key(pygame.K_LEFT)

        assert pressed.call_count == 1
        assert textbox.cursor_pos == 0

    @pytest.mark.draws_frames
    def test_right_arrow_clamps_at_text_length(self, stage, mocker):
        """Test right arrow does not exceed text length."""
        textbox = self._active_textbox(stage, 'hello', 5)
        pressed = mocker.spy(textbox, 'on_key_down_event')

        stage.type_key(pygame.K_RIGHT)

        assert pressed.call_count == 1
        assert textbox.cursor_pos == 5

    @pytest.mark.draws_frames
    def test_enter_inserts_newline(self, stage):
        """Test Enter key inserts a newline at cursor position."""
        textbox = self._active_textbox(stage, 'hello', 5)

        stage.type_key(pygame.K_RETURN)

        assert textbox._original_text == 'hello\n'
        assert textbox.cursor_pos == 6

    @pytest.mark.draws_frames
    def test_up_arrow_moves_cursor_up(self, stage):
        """Test up arrow key moves cursor up one line, keeping its column."""
        textbox = self._active_textbox(stage, 'line1\nline2', 8)  # Column 2 of line2

        stage.type_key(pygame.K_UP)

        # Cursor should be on line1 now
        assert textbox.cursor_pos == 2

    @pytest.mark.draws_frames
    def test_down_arrow_moves_cursor_down(self, stage):
        """Test down arrow key moves cursor down one line, keeping its column."""
        textbox = self._active_textbox(stage, 'line1\nline2', 2)  # Column 2 of line1

        stage.type_key(pygame.K_DOWN)

        # Cursor should be on line2 now
        assert textbox.cursor_pos == 8


class TestMultiLineTextBoxClipboardOperations:
    """Test clipboard operations (copy, cut, paste); the real system clipboard is never used."""

    @pytest.mark.draws_frames
    def test_ctrl_a_selects_all(self, stage, held_modifiers):
        """Test Ctrl+A selects all text."""
        textbox = _stage_multiline_textbox(stage, text='hello world')
        textbox.is_active = True

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_a, modifiers=pygame.KMOD_CTRL)

        assert textbox.selection_start == 0
        assert textbox.selection_end == len(textbox._original_text)
        assert textbox.cursor_pos == len(textbox._original_text)

    @pytest.mark.draws_frames
    def test_ctrl_c_copies_text(self, stage, held_modifiers, in_process_clipboard):
        """Test Ctrl+C copies the text to the clipboard."""
        textbox = _stage_multiline_textbox(stage, text='hello world')
        textbox.is_active = True

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)

        assert in_process_clipboard.text == 'hello world'
        assert textbox._original_text == 'hello world'

    @pytest.mark.draws_frames
    def test_shift_arrow_selects_text(self, stage, held_modifiers):
        """Test Shift+Arrow selects text."""
        textbox = _stage_multiline_textbox(stage, text='hello')
        textbox.is_active = True
        textbox.cursor_pos = 2

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT)

        assert textbox.selection_start == 2
        assert textbox.selection_end == 3
        assert textbox.cursor_pos == 3


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestMultiLineTextBoxMouseUpEvent:
    """Test on_mouse_up_event() activate/deactivate.

    Called by hand: no dispatcher calls ``on_mouse_up_event``; the box's owner calls it (an
    InputDialog, the text-input demo, Bitmappy). The handler's own contract.
    """

    def test_mouse_up_inside_activates(self):
        """Test mouse up inside textbox activates it."""
        textbox = _create_multiline_textbox()

        textbox.on_mouse_up_event(
            pygame.event.Event(pygame.MOUSEBUTTONUP, pos=textbox.rect.center, button=1)
        )

        assert textbox.is_active is True

    def test_mouse_up_outside_deactivates(self):
        """Test mouse up outside textbox deactivates it."""
        textbox = _create_multiline_textbox()
        textbox.is_active = True

        textbox.on_mouse_up_event(
            pygame.event.Event(pygame.MOUSEBUTTONUP, pos=OUTSIDE_POSITION, button=1)
        )

        assert textbox.is_active is False


BACKGROUND_RGB = (32, 32, 32)


def _real_textbox(text=''):
    """A MultiLineTextBox on real surfaces and the real font, in no group.

    Returns:
        The text box.
    """
    return MultiLineTextBox(
        x=TEST_TEXTBOX_X,
        y=TEST_TEXTBOX_Y,
        width=TEST_TEXTBOX_WIDTH,
        height=TEST_TEXTBOX_HEIGHT,
        name='real_textbox',
        text=text,
    )


def _has_text_pixels(surface, *, top, bottom):
    """Return whether any pixel in rows top..bottom-1 (x 5..59, inside the border) is bright text.

    Returns:
        True when a text pixel is found.
    """
    red_values = pygame.surfarray.pixels_red(surface)
    found = bool((red_values[5:60, top:bottom] > 128).any())
    del red_values
    return found


def _text_rows(surface):
    """Return the rows (x 5..59, rows 2 to height - 2, inside the border) holding bright text.

    Returns:
        list[int]: The rows, top to bottom.
    """
    red_values = pygame.surfarray.pixels_red(surface)
    inside_the_border = range(2, surface.get_height() - 2)
    rows = [int(row) for row in inside_the_border if (red_values[5:60, row] > 128).any()]
    del red_values
    return rows


def _rgb_at(surface, position):
    """Return the RGB colour of one pixel (the alpha is not the point here).

    Returns:
        tuple: The (red, green, blue) colour.
    """
    return tuple(surface.get_at(position))[:3]


class TestMultiLineTextBoxRealRendering:
    """update() drawing on real surfaces."""

    def test_empty_text_draws_only_the_background_and_border(self):
        textbox = _real_textbox()

        textbox.update()

        assert not _has_text_pixels(textbox.image, top=2, bottom=TEST_TEXTBOX_HEIGHT - 2)
        # No scrollbar either: its column is background
        assert _rgb_at(textbox.image, (TEST_TEXTBOX_WIDTH - 6, 10)) == BACKGROUND_RGB

    def test_text_is_drawn(self):
        textbox = _real_textbox(text='Hello')

        textbox.update()

        assert _has_text_pixels(textbox.image, top=5, bottom=5 + textbox._get_line_height())

    def test_lines_are_spaced_to_fit_the_fonts_real_ink(self):
        """The default Vera 14 needs 17 px: 'A-grave' rises 14 above the baseline, 'J' drops 3.

        Not its point size (14) nor its stated line height (16), which let accented capitals
        reach into the line above (2026-12-05).
        """
        textbox = _real_textbox(text='A')

        assert textbox._get_line_height() == 17
        assert textbox.visible_lines == (TEST_TEXTBOX_HEIGHT - 10) // 17

    def test_accented_capitals_never_share_a_row_with_the_line_above(self):
        """Two lines of the tallest and deepest glyphs: line two's ink starts below line one's."""
        tallest_and_deepest = 'ÀÅÃĨJĢ_gjy'
        single = _real_textbox(text=tallest_and_deepest)
        single.update()
        double = _real_textbox(text=f'{tallest_and_deepest}\n{tallest_and_deepest}')
        double.update()
        line_one_rows = _text_rows(single.image)
        both_rows = _text_rows(double.image)
        line_two_rows = [row for row in both_rows if row not in line_one_rows]

        assert line_two_rows
        assert min(line_two_rows) > max(line_one_rows)
        # The same ink, one line further down
        assert line_two_rows == [row + double._get_line_height() for row in line_one_rows]

    def test_lines_without_capitals_share_the_baseline(self):
        """'ace' sits on the same baseline as 'Ace' (a render is cropped to its ink)."""
        lower = _real_textbox(text='ace')
        lower.update()
        capital = _real_textbox(text='Ace')
        capital.update()

        assert max(_text_rows(lower.image)) == max(_text_rows(capital.image))

    def test_a_blank_line_is_skipped_but_keeps_its_height(self):
        textbox = _real_textbox(text='A\n\nB')
        line_height = textbox._get_line_height()

        textbox.update()

        assert _has_text_pixels(textbox.image, top=5, bottom=5 + line_height)
        assert not _has_text_pixels(textbox.image, top=5 + line_height, bottom=5 + 2 * line_height)
        assert _has_text_pixels(textbox.image, top=5 + 2 * line_height, bottom=5 + 3 * line_height)

    def test_cursor_blinks_off_after_the_blink_interval(self):
        textbox = _real_textbox(text='A')
        textbox.is_active = True
        textbox.cursor_visible = True
        textbox.cursor_blink_time -= textbox.cursor_blink_rate

        textbox.update()

        assert textbox.cursor_visible is False
        # The cursor would be drawn just after the text, from row 5 down
        line_height = textbox._get_line_height()
        cursor_x = textbox._get_text_width('A') + 5
        rgb_pixels = pygame.surfarray.pixels3d(textbox.image)
        cursor_column = rgb_pixels[cursor_x, 6 : 5 + line_height]
        assert (cursor_column == BACKGROUND_RGB).all()
        del cursor_column, rgb_pixels

    def test_the_cursor_is_as_tall_as_the_fonts_line(self):
        """The cursor spans the line height of the font, not a fixed 20 px (BUGS.md #165)."""
        textbox = _real_textbox(text='A')
        textbox.is_active = True
        textbox.cursor_visible = True
        line_height = textbox._get_line_height()
        assert line_height != FIXED_CURSOR_HEIGHT, 'the font must differ from the old 20 px'
        # Visible at once: the blink timer has not run out
        textbox.cursor_blink_time = clock.frame_clock_milliseconds()
        cursor_x = textbox._get_text_width('A') + 5

        textbox.update()

        assert textbox.cursor_visible is True
        assert _rgb_at(textbox.image, (cursor_x, 5 + line_height - 1)) == tuple(
            textbox.cursor_color[:3]
        )
        assert _rgb_at(textbox.image, (cursor_x, 5 + line_height + 1)) == BACKGROUND_RGB

    def test_the_frame_dump_is_not_logged_without_debug_logging(self, caplog):
        """update() runs every frame: with DEBUG off it draws but logs no frame dump."""
        textbox = _real_textbox(text='Hello')
        caplog.clear()  # only this update counts

        with caplog.at_level(logging.INFO, logger=textbox.log.name):
            textbox.update()

        assert _has_text_pixels(textbox.image, top=5, bottom=5 + textbox._get_line_height())
        assert '--- Frame' not in caplog.text
        assert 'Update called after' not in caplog.text

    def test_the_frame_dump_is_logged_with_debug_logging(self, caplog):
        """With DEBUG on, update() logs the frame number, time since the last update, state."""
        textbox = _real_textbox(text='Hello')

        with caplog.at_level(logging.DEBUG, logger=textbox.log.name):
            textbox.update()

        assert f'--- Frame {textbox._frame_count} ---' in caplog.text
        assert 'Update called after' in caplog.text
        assert 'State: active=False, cursor_visible=' in caplog.text
        assert 'Dirty flag:' in caplog.text


class TestMultiLineTextBoxRealEvents:
    """Event handling that leaves the text box unchanged."""

    @pytest.mark.draws_frames
    def test_paste_from_an_empty_clipboard_changes_nothing(self, stage, held_modifiers, mocker):
        textbox = _stage_multiline_textbox(stage, text='keep')
        textbox.is_active = True
        pressed = mocker.spy(textbox, 'on_key_down_event')

        _press_on_the_stage(
            stage, held_modifiers, key=pygame.K_v, modifiers=pygame.KMOD_CTRL, unicode_char='\x16'
        )

        assert pressed.call_count == 1
        assert textbox._original_text == 'keep'

    @pytest.mark.draws_frames
    def test_a_control_character_is_not_typed(self, stage, mocker):
        textbox = _stage_multiline_textbox(stage, text='keep')
        textbox.is_active = True
        pressed = mocker.spy(textbox, 'on_key_down_event')

        stage.type_key(pygame.K_F1, unicode='\x1b')
        stage.type_key(pygame.K_LSHIFT, unicode='')

        assert pressed.call_count == 2
        assert textbox._original_text == 'keep'
        assert textbox.cursor_pos == len('keep')

    def test_motion_keeps_the_hover_state_it_already_has(self):
        """A motion that leaves the hover as it was does not mark the box.

        Called by hand: the box marks itself every frame (its update sets dirty = 2), so no
        running frame shows whether the motion marked it; and the mouse manager hands the box
        no motion outside it. The handler's own contract.
        """
        textbox = _real_textbox(text='keep')
        inside = textbox.rect.center
        outside = (textbox.rect.right + 50, textbox.rect.bottom + 50)

        textbox.is_hovered = True
        textbox.dirty = 0
        textbox.on_mouse_motion_event(
            pygame.event.Event(pygame.MOUSEMOTION, pos=inside, rel=(0, 0), buttons=(0, 0, 0))
        )
        assert textbox.is_hovered is True
        assert textbox.dirty == 0

        textbox.is_hovered = False
        textbox.on_mouse_motion_event(
            pygame.event.Event(pygame.MOUSEMOTION, pos=outside, rel=(0, 0), buttons=(0, 0, 0))
        )
        assert textbox.is_hovered is False
        assert textbox.dirty == 0

    @pytest.mark.draws_frames
    def test_a_wheel_event_without_a_y_does_not_scroll(self, stage, mocker):
        """A wheel event with no ``y`` over the box scrolls nothing."""
        textbox = _stage_multiline_textbox(stage, text='line\n' * 40)
        textbox.scroll_offset = 3
        stage.move_mouse(textbox.rect.center)
        wheel = mocker.spy(textbox, 'on_mouse_wheel_event')

        stage.run_frame(pygame.event.Event(pygame.MOUSEWHEEL))

        assert wheel.call_count == 1
        assert textbox.scroll_offset == 3
        assert textbox.scrollbar.scroll_offset == 3

    def test_a_middle_button_press_does_not_scroll(self):
        """A middle button press handed to the wheel handler scrolls nothing.

        Called by hand: the engine hands the wheel handler only MOUSEWHEEL events, so its
        pygame 1.9 branch (a button press as a wheel notch) is reached no other way. The
        handler's own contract.
        """
        textbox = _real_textbox(text='line\n' * 40)
        textbox.scroll_offset = 3
        _install_frame_input(mouse_position=textbox.rect.center)

        textbox.on_mouse_wheel_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=2))

        assert textbox.scroll_offset == 3
        assert textbox.scrollbar.scroll_offset == 3


ARABIC_WORD = 'سلام'
# A name in a sentence: drawn whole by the shaping path, left to right
MIXED_LINE = 'Hi سلام'
SHAPED_POINT_SIZE = 32
# The text box's background, as update() fills it
TEXT_BOX_BACKGROUND = (32, 32, 32, 200)
# The text box's padding: a line starts this far right of (and the first this far below) its edge
TEXT_BOX_PADDING = 5
# The text area compared: inside the one-pixel border, left of where a scrollbar would be drawn
COMPARED_AREA = pygame.Rect(1, 1, 200, TEST_TEXTBOX_HEIGHT - 2)


def _arabic_font(*, font_kind, mocker):
    """Return the fixture Arabic face (a script subset: no Latin glyphs) in a font system.

    Returns:
        The font: pygame.freetype's, or FontManager's pygame.font font (it knows the file).
    """
    font_path = fixture_font_path(font_id='noto-sans-arabic-regular')
    if font_kind == 'freetype':
        return pygame.freetype.Font(font_path, SHAPED_POINT_SIZE)
    return font_manager_pygame_font(mocker=mocker, font_path=font_path, size=SHAPED_POINT_SIZE)


def _text_box_drawn_in(*, font, text):
    """Draw a text box holding one line in a font.

    Returns:
        MultiLineTextBox: The box, after one update().
    """
    text_box = _create_multiline_textbox()
    text_box.font = font
    text_box.text = text
    text_box.update()
    return text_box


def _expected_shaped_text_box(*, font, text):
    """Draw what the box should show: the shaped line, its baseline on the font's rise.

    The box puts every line's baseline its rise below the line's top: the higher of the font's
    rise (ink_extent) and the shaped pygame.font font's ascent, as the build shapes and the face
    has Arabic glyphs; the shaped line's baseline is at that font's ascent.

    Returns:
        pygame.Surface: The box's background with the shaped line on it.
    """
    font_path = fixture_font_path(font_id='noto-sans-arabic-regular')
    shaped = render_shaped_line(
        font_file=font_path,
        point_size=SHAPED_POINT_SIZE,
        text=text,
        color=(255, 255, 255),
        antialias=FontManager.antialias(),
    ).surface
    shaped_ascent = pygame.font.Font(font_path, SHAPED_POINT_SIZE).get_ascent()
    expected = pygame.Surface((TEST_TEXTBOX_WIDTH, TEST_TEXTBOX_HEIGHT), pygame.SRCALPHA)
    expected.fill(TEXT_BOX_BACKGROUND)
    box_rise = max(ink_extent(font=font).rise, shaped_ascent)
    line_top = TEXT_BOX_PADDING + box_rise - shaped_ascent
    expected.blit(shaped, (TEXT_BOX_PADDING, line_top))
    return expected


class TestMultiLineTextBoxAsksTheShapingHelperFirst:
    """A text box line that needs shaping is the shaping helper's render, on the line's baseline."""

    @pytest.mark.parametrize('text', [ARABIC_WORD, MIXED_LINE])
    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    def test_a_line_that_needs_shaping_is_the_shaped_render_on_the_baseline(
        self, mocker, text, font_kind
    ):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = _arabic_font(font_kind=font_kind, mocker=mocker)

        text_box = _text_box_drawn_in(font=font, text=text)

        expected = _expected_shaped_text_box(font=font, text=text)
        assert surface_pixels(surface=text_box.image, area=COMPARED_AREA) == surface_pixels(
            surface=expected, area=COMPARED_AREA
        )

    def test_without_shaping_arabic_draws_through_the_boxs_own_render(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)
        font = _arabic_font(font_kind='freetype', mocker=mocker)

        text_box = _text_box_drawn_in(font=font, text=ARABIC_WORD)

        expected = _expected_shaped_text_box(font=font, text=ARABIC_WORD)
        drawn = surface_pixels(surface=text_box.image, area=COMPARED_AREA)
        background_only = pygame.Surface(COMPARED_AREA.size, pygame.SRCALPHA)
        background_only.fill(TEXT_BOX_BACKGROUND)
        assert drawn != surface_pixels(surface=background_only)
        assert drawn != surface_pixels(surface=expected, area=COMPARED_AREA)

    def test_a_latin_text_is_drawn_as_before(self, mocker):
        """Latin never reaches the shaping helper and its pixels are the box's own render."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        shaping_render = mocker.spy(font_manager_module, 'render_shaped_line')
        text_box = _create_multiline_textbox()
        text_box.text = 'Line 1\nagyp ÀÉÇ'

        text_box.update()
        drawn = surface_pixels(surface=text_box.image)
        mocker.patch.object(font_manager_module, 'needs_shaping', return_value=False)
        text_box.update()

        assert shaping_render.call_count == 0
        assert drawn == surface_pixels(surface=text_box.image)


# The tallest and deepest Thai text: ฏ and ญ reach below the line, ิ and ์ stack above ฏ, ู hangs
# below ญ
THAI_STACKED_MARKS = 'ปฏิ์ญู'

# Devanagari reaching above and below: a reph, the vowel sign i and a candrabindu over ka, the
# vowel sign vocalic r under ka, and the vowel sign u under the conjunct hra
DEVANAGARI_STACKED_MARKS = 'र्किँकृह्रु'


def _thai_font(*, font_kind, mocker, point_size):
    """Return the fixture Thai face (a script subset: no Latin glyphs) in a font system.

    Returns:
        The font: pygame.freetype's, or FontManager's pygame.font font (it knows the file).
    """
    return _script_font(
        font_id='noto-sans-thai-regular', font_kind=font_kind, mocker=mocker, point_size=point_size
    )


def _script_font(*, font_id, font_kind, mocker, point_size):
    """Return a fixture script face (a script subset: no Latin glyphs) in a font system.

    Returns:
        The font: pygame.freetype's, or FontManager's pygame.font font (it knows the file).
    """
    font_path = fixture_font_path(font_id=font_id)
    if font_kind == 'freetype':
        return pygame.freetype.Font(font_path, point_size)
    return font_manager_pygame_font(mocker=mocker, font_path=font_path, size=point_size)


def _ink_rows(surface):
    """Return the rows inside the text area (COMPARED_AREA) holding any pixel but the background.

    Returns:
        list[int]: The rows, top to bottom.
    """
    rgb_pixels = pygame.surfarray.pixels3d(surface)
    area = rgb_pixels[
        COMPARED_AREA.left : COMPARED_AREA.right, COMPARED_AREA.top : COMPARED_AREA.bottom
    ]
    differs = (area != BACKGROUND_RGB).any(axis=2).any(axis=0)
    rows = [COMPARED_AREA.top + int(row) for row, inked in enumerate(differs) if inked]
    del area, rgb_pixels
    return rows


class TestTextBoxesShareMeasuredInk:
    """The ink extent is measured once per font file, size and style in an engine context."""

    def test_two_text_boxes_in_the_same_font_measure_once(self, mocker):
        """Two boxes, each with its own font object of the same file and size: one measurement."""
        vera = font_manager_module.bundled_font_path(font_name='Vera')
        measuring = mocker.spy(font_manager_module, 'ink_extent')

        first = _text_box_drawn_in(font=pygame.freetype.Font(vera, 14), text='Hello')
        second = _text_box_drawn_in(font=pygame.freetype.Font(vera, 14), text='World')

        assert measuring.call_count == 1
        assert first._get_line_height() == second._get_line_height()

    def test_another_size_is_measured_again(self, mocker):
        """The size is part of what identifies the measurement."""
        vera = font_manager_module.bundled_font_path(font_name='Vera')
        measuring = mocker.spy(font_manager_module, 'ink_extent')

        _text_box_drawn_in(font=pygame.freetype.Font(vera, 14), text='Hello')
        _text_box_drawn_in(font=pygame.freetype.Font(vera, 24), text='Hello')

        assert measuring.call_count == 2


class TestMultiLineTextBoxStacksMarksWithoutTouching:
    """Thai and Devanagari marks above and below the line: two lines never share an ink row."""

    @pytest.mark.parametrize('point_size', [14, 32])
    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    @pytest.mark.parametrize(
        ('font_id', 'text'),
        [
            ('noto-sans-thai-regular', THAI_STACKED_MARKS),
            ('noto-sans-devanagari-regular', DEVANAGARI_STACKED_MARKS),
        ],
    )
    def test_two_lines_of_stacked_marks_share_no_ink_row(
        self, mocker, font_id, text, font_kind, point_size
    ):
        """The drawn pixels: line one's lowest ink row is above line two's highest."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = _script_font(
            font_id=font_id, font_kind=font_kind, mocker=mocker, point_size=point_size
        )

        line_one_rows = _ink_rows(_text_box_drawn_in(font=font, text=text).image)
        # The first line blank (a blank line is skipped, keeping its height): only line two drawn
        line_two_rows = _ink_rows(_text_box_drawn_in(font=font, text=f'\n{text}').image)

        assert line_one_rows
        assert line_two_rows
        assert max(line_one_rows) < min(line_two_rows)

    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    def test_the_line_height_does_not_change_when_thai_is_typed(self, mocker, font_kind):
        """A face that has Thai spaces every line for shaped lines, so typing never moves lines."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = _thai_font(font_kind=font_kind, mocker=mocker, point_size=SHAPED_POINT_SIZE)
        latin_only = _text_box_drawn_in(font=font, text='abc')

        thai = _text_box_drawn_in(font=font, text=THAI_STACKED_MARKS)

        assert thai._get_line_height() == latin_only._get_line_height()

    def test_without_shaping_a_thai_face_is_spaced_by_its_own_ink(self, mocker):
        """No shaping: the box's own render draws every line, so the font's extent is the line."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=False)
        font = _thai_font(font_kind='freetype', mocker=mocker, point_size=SHAPED_POINT_SIZE)

        text_box = _text_box_drawn_in(font=font, text=THAI_STACKED_MARKS)

        assert text_box._get_line_height() == ink_extent(font=font).height

    @pytest.mark.parametrize('shapes_text', [True, False])
    def test_a_latin_face_keeps_its_line_height_when_thai_is_typed(self, mocker, shapes_text):
        """Vera has no Thai: its box stays 17 px (Latin layouts and goldens are unchanged)."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=shapes_text)

        text_box = _real_textbox(text=THAI_STACKED_MARKS)
        text_box.update()

        assert text_box._get_line_height() == 17


class _ParentWithTheOldHandler:
    """A parent with the handler the box once looked up by name, recording its calls."""

    def __init__(self):
        self.submitted = []

    def on_text_submit_event(self, text):
        self.submitted.append(text)


def _mouse_down(position):
    return MouseButtonEvent(pygame.MOUSEBUTTONDOWN, pos=position, button=1)


def _mouse_up(position):
    return MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=position, button=1)


def _focus_by_click(stage, textbox):
    stage.click((TEST_TEXTBOX_X + 10, TEST_TEXTBOX_Y + 10))
    assert textbox.is_active is True


def _lose_focus_by_click_outside(_stage, textbox, _held_modifiers):
    """The box's own press away from it.

    Called by hand: the scene hands a press only to the sprites under it, so the box's own
    outside-press branch is reached no other way (the stage's press elsewhere is
    ``_lose_focus_by_a_press_elsewhere_on_the_stage``). The handler's own contract.
    """
    textbox.on_left_mouse_button_down_event(_mouse_down(OUTSIDE_POSITION))


def _lose_focus_by_mouse_up_outside(_stage, textbox, _held_modifiers):
    """A release away from the box, which its owner hands it.

    Called by hand: no dispatcher calls ``on_mouse_up_event``; the box's owner does. The
    handler's own contract.
    """
    textbox.on_mouse_up_event(_mouse_up(OUTSIDE_POSITION))


def _lose_focus_by_a_press_elsewhere_on_the_stage(stage, _textbox, _held_modifiers):
    stage.click(OUTSIDE_POSITION)


def _lose_focus_by_escape(stage, _textbox, _held_modifiers):
    stage.type_key(pygame.K_ESCAPE)


def _lose_focus_by_deactivate(_stage, textbox, _held_modifiers):
    textbox.deactivate()


def _lose_focus_by_ctrl_enter(stage, _textbox, held_modifiers):
    _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)


LOSE_FOCUS_PATHS = pytest.mark.parametrize(
    'lose_focus',
    [
        _lose_focus_by_click_outside,
        _lose_focus_by_mouse_up_outside,
        _lose_focus_by_a_press_elsewhere_on_the_stage,
        _lose_focus_by_escape,
        _lose_focus_by_deactivate,
        _lose_focus_by_ctrl_enter,
    ],
    ids=[
        'click-outside',
        'mouse-up-outside',
        'press-elsewhere',
        'escape',
        'deactivate',
        'ctrl-enter',
    ],
)

CLICK_OUTSIDE_PATHS = pytest.mark.parametrize(
    'click_outside',
    [
        _lose_focus_by_click_outside,
        _lose_focus_by_mouse_up_outside,
        _lose_focus_by_a_press_elsewhere_on_the_stage,
    ],
    ids=['mouse-down', 'mouse-up', 'press-elsewhere'],
)


@pytest.fixture
def quiet_game_input(mocker):
    """The process as a game that set neither key repeat nor text input leaves it.

    Yields:
        GameInputWatch: The watch on key repeat and text input.
    """
    yield from watch_game_input(mocker=mocker, scenario=QUIET_GAME)


@pytest.fixture
def busy_game_input(mocker):
    """The process as a game with its own key repeat and text input on leaves it.

    Yields:
        GameInputWatch: The watch on key repeat and text input.
    """
    yield from watch_game_input(mocker=mocker, scenario=BUSY_GAME)


class TestMultiLineTextBoxHandsBackTheGamesInputSettings:
    """After the box loses the focus, key repeat and text input are what the game had."""

    @pytest.mark.draws_frames
    @LOSE_FOCUS_PATHS
    def test_a_game_with_repeat_and_text_input_off_gets_them_back(
        self, stage, held_modifiers, quiet_game_input, lose_focus
    ):
        textbox = _stage_multiline_textbox(stage, text='hello', on_submit=lambda _text: None)
        _focus_by_click(stage, textbox)

        lose_focus(stage, textbox, held_modifiers)

        assert textbox.is_active is False
        assert quiet_game_input.current_scenario() == QUIET_GAME

    @pytest.mark.draws_frames
    @LOSE_FOCUS_PATHS
    def test_a_game_with_its_own_repeat_and_text_input_gets_them_back(
        self, stage, held_modifiers, busy_game_input, lose_focus
    ):
        textbox = _stage_multiline_textbox(stage, text='hello', on_submit=lambda _text: None)
        _focus_by_click(stage, textbox)

        lose_focus(stage, textbox, held_modifiers)

        assert textbox.is_active is False
        assert busy_game_input.current_scenario() == BUSY_GAME

    def test_activate_then_deactivate_gives_the_game_its_settings_back(self, busy_game_input):
        textbox = _create_multiline_textbox()

        textbox.activate()
        textbox.deactivate()

        assert busy_game_input.current_scenario() == BUSY_GAME

    @pytest.mark.draws_frames
    @CLICK_OUTSIDE_PATHS
    def test_a_click_outside_a_box_that_never_had_focus_changes_nothing_for_a_quiet_game(
        self, stage, held_modifiers, quiet_game_input, click_outside
    ):
        textbox = _stage_multiline_textbox(stage, text='hello')

        click_outside(stage, textbox, held_modifiers)

        assert quiet_game_input.current_scenario() == QUIET_GAME

    @pytest.mark.draws_frames
    @CLICK_OUTSIDE_PATHS
    def test_a_click_outside_a_box_that_never_had_focus_changes_nothing(
        self, stage, held_modifiers, busy_game_input, click_outside
    ):
        textbox = _stage_multiline_textbox(stage, text='hello')

        click_outside(stage, textbox, held_modifiers)

        assert textbox.is_active is False
        assert busy_game_input.current_scenario() == BUSY_GAME

    @pytest.mark.draws_frames
    def test_the_scene_unfocusing_the_box_gives_the_game_its_settings_back(
        self, stage, busy_game_input
    ):
        textbox = _stage_multiline_textbox(stage, text='hello')
        _focus_by_click(stage, textbox)

        # What Scene._unfocus_sprites does: is_active first, then on_focus_lost
        textbox.is_active = False
        textbox.on_focus_lost()

        assert busy_game_input.current_scenario() == BUSY_GAME


NARROW_WIDTH = 120
LONG_LINE = 'a small red cat with a very long tail'
# Each wraps in a narrow box; wrapping drops the spaces a long line starts with
TEXTS_THAT_WRAP = [
    pytest.param(LONG_LINE, id='one-long-line'),
    pytest.param(f'first line\n{LONG_LINE}\n\nlast', id='typed-newlines'),
    pytest.param(f'  {LONG_LINE}', id='leading-spaces'),
    pytest.param(f'first\n   {LONG_LINE}\n  {LONG_LINE}', id='indented-lines'),
    pytest.param('a small red cat  with a very  long tail', id='double-spaces'),
]


def _narrow_textbox(*, text='', height=TEST_TEXTBOX_HEIGHT, on_submit=None):
    """Create an active box narrow enough to wrap the long line.

    Returns:
        MultiLineTextBox: The box.
    """
    textbox = MultiLineTextBox(
        x=0, y=0, width=NARROW_WIDTH, height=height, text=text, on_submit=on_submit
    )
    textbox.is_active = True
    return textbox


def _staged_narrow_textbox(stage, *, text='', height=TEST_TEXTBOX_HEIGHT, on_submit=None):
    """Make an active box narrow enough to wrap the long line on a running stage.

    Returns:
        MultiLineTextBox: The box, drawn in a frame.
    """
    textbox = stage.place(
        MultiLineTextBox(
            x=0,
            y=0,
            width=NARROW_WIDTH,
            height=height,
            text=text,
            on_submit=on_submit,
            groups=stage.groups,
        )
    )
    textbox.is_active = True
    return textbox


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTypedAndWrappedText:
    """The box's text is what was typed; only wrapped_text holds the wraps it draws."""

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    @pytest.mark.draws_frames
    def test_text_is_as_typed_and_wrapped_text_fits(self, stage, text):
        """The typed text comes back as it was; the drawn text has more lines, each fitting."""
        textbox = _staged_narrow_textbox(stage)

        for character in text:
            if character == '\n':
                stage.type_key(pygame.K_RETURN)
            else:
                stage.type_key(pygame.key.key_code(character), unicode=character)

        assert textbox.text == text
        wrapped_lines = textbox.wrapped_text.split('\n')
        assert len(wrapped_lines) > len(text.split('\n'))
        assert all(textbox._get_text_width(line) <= NARROW_WIDTH - 10 for line in wrapped_lines)
        assert textbox.wrapped_text.split() == text.split()

    def test_wrapped_text_is_read_only(self):
        """The drawn text follows from the text and the width: it cannot be set."""
        textbox = _narrow_textbox(text=LONG_LINE)

        with pytest.raises(AttributeError):
            textbox.wrapped_text = 'other'

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    def test_assigning_the_text_to_itself_changes_nothing(self, text):
        """Cursor, selection, scrolling and both texts stay (``text += ''`` does the same)."""
        textbox = _narrow_textbox(height=40)
        textbox.text = text
        textbox.cursor_pos, textbox.selection_start, textbox.selection_end = 3, 3, 20
        textbox.scroll_offset = 0
        textbox.dirty = 0
        before = dict(vars(textbox))

        textbox.text = textbox.text
        textbox.text += ''

        assert vars(textbox) == before

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    @pytest.mark.draws_frames
    def test_submit_gives_the_typed_text_and_keeps_the_cursor_and_ends_the_selection(
        self, stage, held_modifiers, text
    ):
        """Ctrl+Enter submits what was typed; the cursor stays and the selection ends."""
        submitted = []
        textbox = _staged_narrow_textbox(stage, on_submit=submitted.append)
        textbox.text = text
        textbox.cursor_pos, textbox.selection_start, textbox.selection_end = 20, 4, 20

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert submitted == [text]
        assert (textbox.cursor_pos, textbox.selection_start, textbox.selection_end) == (
            20,
            None,
            None,
        )

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    @pytest.mark.draws_frames
    def test_copy_then_paste_gives_the_typed_text(self, stage, held_modifiers, text):
        """Everything copied and pasted into an empty box is the same text, with the same wraps.

        One box has the focus at a time: the scene hands a key to the first focused box only.
        """
        textbox = _staged_narrow_textbox(stage)
        textbox.text = text
        other = _staged_narrow_textbox(stage)
        other.is_active = False

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)
        textbox.is_active, other.is_active = False, True
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_v, modifiers=pygame.KMOD_CTRL)

        assert other.text == text
        assert other.wrapped_text == textbox.wrapped_text
        assert other.cursor_pos == len(text)

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    @pytest.mark.parametrize('way', [pygame.K_RIGHT, pygame.K_LEFT])
    @pytest.mark.draws_frames
    def test_every_selection_copies_the_typed_characters(
        self, stage, held_modifiers, text, way, in_process_clipboard
    ):
        """Shift+arrow from each position to each other, across every wrap, either way round."""
        textbox = _staged_narrow_textbox(stage)
        textbox.text = text
        wrong = []
        for start in range(len(text) + 1):
            textbox.selection_start = textbox.selection_end = None
            textbox.cursor_pos = start
            steps = len(text) - start if way == pygame.K_RIGHT else start
            for step in range(1, steps + 1):
                _press_on_the_stage(stage, held_modifiers, key=way, modifiers=pygame.KMOD_SHIFT)
                _press_on_the_stage(
                    stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL
                )
                end = start + step if way == pygame.K_RIGHT else start - step
                expected = text[min(start, end) : max(start, end)]
                if in_process_clipboard.text != expected or textbox.cursor_pos != end:
                    wrong.append((start, end, in_process_clipboard.text))

        assert wrong == []

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    @pytest.mark.draws_frames
    def test_a_selection_between_two_clicks_copies_what_is_drawn_there(
        self, stage, held_modifiers, text, in_process_clipboard
    ):
        """From the start of each drawn line to its last character: that line, as it is drawn.

        The typed and the drawn positions differ by the spaces wrapping dropped before the line.
        """
        textbox = _staged_narrow_textbox(stage)
        textbox.text = text
        wrapped_lines = textbox.wrapped_text.split('\n')

        for line, drawn in enumerate(wrapped_lines):
            textbox.selection_start = textbox._map_wrapped_position_to_original(line, 0)
            textbox.cursor_pos = textbox.selection_start
            for _ in drawn:
                _press_on_the_stage(
                    stage, held_modifiers, key=pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT
                )
            textbox.selection_end = textbox.cursor_pos
            _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)

            if drawn:
                assert in_process_clipboard.text == drawn
                assert textbox._get_cursor_line_and_column_in_wrapped_text(textbox.cursor_pos) == (
                    line,
                    len(drawn),
                )

    @pytest.mark.parametrize('height', [40, TEST_TEXTBOX_HEIGHT])
    @pytest.mark.parametrize(
        'text', ['', 'short', '\n'.join(str(line) for line in range(50)), *TEXTS_THAT_WRAP]
    )
    def test_text_given_to_the_constructor_is_as_if_assigned(self, text, height):
        """It is wrapped, scrolled to its end, counted by the scrollbar and drawn the same."""
        built = _narrow_textbox(text=text, height=height)
        assigned = _narrow_textbox(height=height)
        assigned.text = text

        line_count = len(assigned.wrapped_text.split('\n'))
        assert built.text == text
        assert built.wrapped_text == assigned.wrapped_text
        assert built.cursor_pos == len(text)
        assert built.scrollbar.total_items == line_count
        assert built.scroll_offset == max(0, line_count - built.visible_lines)
        assert built.scrollbar.scroll_offset == built.scroll_offset
        for textbox in (built, assigned):
            textbox.update()
        assert pygame.image.tobytes(built.image, 'RGBA') == pygame.image.tobytes(
            assigned.image, 'RGBA'
        )


# A word too long for the narrow box: what follows it on its typed line wraps or is dropped
OVERLONG_WORD = 'abcabcabcabcabcabc'
# Each ends a wrapped line with a space too many, typed before a newline and an empty line
TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE = [
    pytest.param(f'{OVERLONG_WORD} \n\nb', id='after-an-overlong-word'),
    pytest.param('c c cc c c c c cb \n\nb', id='after-words-that-fill-the-line'),
    pytest.param(f'{OVERLONG_WORD}   \n\nb', id='several-spaces'),
]


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestANewlineAfterADroppedSpace:
    """A typed newline keeps its own place when the wrap drops the space before it.

    bugs/2026-12-16-multi-line-text-box-loses-a-newline-after-a-dropped-space.md
    """

    @staticmethod
    def _cursor_row(textbox):
        """Return the shown line the cursor is drawn on, read from the box's pixels."""
        textbox.cursor_visible = False
        textbox.update()
        without = textbox.image.copy()
        textbox.cursor_visible = True
        textbox.update()
        rows = [
            y
            for y in range(textbox.height)
            if any(
                textbox.image.get_at((x, y)) != without.get_at((x, y)) for x in range(textbox.width)
            )
        ]
        return (min(rows) - TEXT_BOX_PADDING) // textbox._get_line_height()

    @staticmethod
    def _click(stage, textbox, shown_line, *, x=TEXT_BOX_PADDING):
        """Press on a shown line of the box at (0, 0), and let go after the test's checks."""
        y = TEXT_BOX_PADDING + shown_line * textbox._get_line_height() + 3
        stage.mouse_down((x, y))
        return (x, y)

    @pytest.mark.parametrize('text', TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE)
    def test_the_texts_do_drop_a_space_before_the_newline(self, text):
        """Without one, the tests below would pass for nothing."""
        textbox = _narrow_textbox(text=text)

        assert text.endswith(' \n\nb')
        assert textbox.wrapped_text == text.replace(' \n', '\n').replace('  ', '')

    @pytest.mark.parametrize('text', TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE)
    def test_the_cursor_is_drawn_on_its_own_line(self, text):
        textbox = _narrow_textbox(text=text)
        last_line = len(textbox.wrapped_text.split('\n')) - 1

        rows = []
        for position in range(text.index('\n') + 1, len(text) + 1):
            textbox.cursor_pos = position
            rows.append(self._cursor_row(textbox))

        # On the empty line, before the 'b' and after it
        assert rows == [last_line - 1, last_line, last_line]
        # Before the first newline it is at its line's end (past the box's edge, so not in the
        # pixels, after a word too long for the box)
        assert textbox._get_cursor_line_and_column_in_wrapped_text(text.index('\n')) == (
            last_line - 2,
            len(textbox.wrapped_text.split('\n')[last_line - 2]),
        )

    @pytest.mark.parametrize('text', TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE)
    @pytest.mark.draws_frames
    def test_a_click_on_the_empty_line_types_there(self, stage, text):
        textbox = _staged_narrow_textbox(stage, text=text)
        empty_line = len(textbox.wrapped_text.split('\n')) - 2

        pressed_at = self._click(stage, textbox, empty_line)
        stage.type_key(pygame.K_z, unicode='z')

        assert textbox.text == text.replace('\n\nb', '\nz\nb')
        stage.mouse_up(pressed_at)

    @pytest.mark.parametrize('spaces', [1, 3])
    @pytest.mark.draws_frames
    def test_a_click_past_the_end_of_the_line_goes_after_its_dropped_spaces(self, stage, spaces):
        """As in any text editor, and as at the text's last line: the end is the newline's place."""
        line = 'c c cc c c c c cb'
        textbox = _staged_narrow_textbox(stage, text=f'{line}{" " * spaces}\n\nb')
        assert textbox.wrapped_text == f'{line}\n\nb'
        past_the_end = NARROW_WIDTH - 2
        assert TEXT_BOX_PADDING + sum(textbox._character_advances(line)) < past_the_end

        pressed_at = self._click(stage, textbox, 0, x=past_the_end)

        assert textbox.cursor_pos == len(line) + spaces
        assert textbox.text[textbox.cursor_pos] == '\n'
        stage.mouse_up(pressed_at)

    @pytest.mark.draws_frames
    def test_the_second_of_two_overlong_words_starts_at_its_own_place(self, stage):
        """Each has a line to itself, with nothing but the break between them."""
        text = f'{OVERLONG_WORD} {OVERLONG_WORD}\nb'
        second_word = len(OVERLONG_WORD) + 1
        textbox = _staged_narrow_textbox(stage, text=text)
        assert textbox.wrapped_text == f'{OVERLONG_WORD}\n{OVERLONG_WORD}\nb'

        pressed_at = self._click(stage, textbox, 1)

        assert textbox.cursor_pos == second_word
        assert [
            textbox._get_cursor_line_and_column_in_wrapped_text(second_word + column)
            for column in range(len(OVERLONG_WORD) + 1)
        ] == [(1, column) for column in range(len(OVERLONG_WORD) + 1)]
        stage.mouse_up(pressed_at)

    @pytest.mark.parametrize('text', TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE)
    @pytest.mark.draws_frames
    def test_up_and_down_stop_on_the_empty_line(self, stage, text):
        textbox = _staged_narrow_textbox(stage, text=text)
        empty_line = text.index('\n') + 1

        textbox.cursor_pos = len(text)
        stage.type_key(pygame.K_UP)
        after_up = textbox.cursor_pos
        stage.type_key(pygame.K_DOWN)

        assert after_up == empty_line
        assert textbox.cursor_pos == len(text) - 1

    @pytest.mark.parametrize('text', TEXTS_WITH_A_SPACE_DROPPED_BEFORE_A_NEWLINE)
    def test_the_selected_newline_of_the_empty_line_is_highlighted(self, text):
        textbox = _narrow_textbox(text=text)
        empty_line = len(textbox.wrapped_text.split('\n')) - 2
        textbox.selection_start = text.index('\n') + 1
        textbox.selection_end = textbox.selection_start + 1

        space = textbox._character_advances(' ')[0]
        assert _drawn_spans(textbox, shown_line=empty_line) == [
            (TEXT_BOX_PADDING, TEXT_BOX_PADDING + space)
        ]
        assert _drawn_spans(textbox, shown_line=empty_line + 1) == []

    @pytest.mark.parametrize(
        ('text', 'drawn'),
        [
            (f'{" " * 40}\nb', '\nb'),
            (f'a\n{" " * 40}\nb', 'a\n\nb'),
            (f'a\n{" " * 40}', 'a\n'),
            (' ' * 40, ''),
        ],
        ids=['first-line', 'middle-line', 'last-line', 'only-line'],
    )
    def test_a_line_of_spaces_wider_than_the_box_keeps_its_line(self, text, drawn):
        """Its spaces are dropped, as any that start a wrapped line; its line break is not."""
        textbox = _narrow_textbox(text=text)

        assert textbox.wrapped_text == drawn
        lines = [
            textbox._get_cursor_line_and_column_in_wrapped_text(position)[0]
            for position in range(len(text) + 1)
        ]
        assert lines == [text[:position].count('\n') for position in range(len(text) + 1)]


class _ChatScene(Scene):
    """A scene with an active text box, and what its ``on_submit`` does."""

    NAME = 'Chat'
    VERSION = '1.0'

    def __init__(self, options=None, groups=None, on_submit=None):
        super().__init__(options=options, groups=groups)
        self.background_color = (20, 60, 90)
        self.box = MultiLineTextBox(
            x=10, y=10, width=200, height=80, parent=self, groups=self.all_sprites
        )
        self.box.on_submit = on_submit

    def setup(self):
        self.box.activate()

    def cleanup(self):
        self.box.deactivate()
        super().cleanup()


def _switch_at_once(scene, following):
    scene.scene_manager.switch_to_scene(following)


def _switch_at_the_frames_end(scene, following):
    scene.next_scene = following


@pytest.mark.draws_frames
@pytest.mark.parametrize('switch', [_switch_at_once, _switch_at_the_frames_end])
@pytest.mark.parametrize('box_keeps_typing', [False, True])
def test_on_submit_may_switch_scenes(switch, box_keeps_typing):
    """The box gives up the focus, the callback runs on its own scene, then the next one has it.

    Scenes change between events (docs/architecture/event_system.md), so the callback and the rest
    of the key press see the old scene, and the next scene's box takes the focus only after it.
    """
    modifiers_before = pygame.key.get_mods()
    with golden_game(scene_class=_ChatScene, random_seed=1) as manager:
        chat = manager.active_scene
        assert isinstance(chat, _ChatScene)
        seen_in_the_callback = []

        def submit(text):
            seen_in_the_callback.append((text, chat.box.is_active, held_input_focus_widgets()))
            if box_keeps_typing:
                chat.box.activate()
            switch(chat, following)
            assert manager.active_scene is chat

        chat.box.on_submit = submit
        following = _ChatScene(options=chat.options)
        chat.box.text = 'hello'
        pygame.key.set_mods(pygame.KMOD_LCTRL)
        try:
            post_input_event(_make_key_event(pygame.K_RETURN))
            manager.run_frame()
        finally:
            pygame.key.set_mods(modifiers_before)
        post_input_event(
            pygame.event.Event(pygame.KEYUP, key=pygame.K_RETURN, unicode='', mod=0, scancode=0)
        )
        post_input_event(_make_key_event(pygame.K_a, unicode_char='a'))
        manager.run_frame()

        assert seen_in_the_callback == [('hello', False, [])]
        assert manager.active_scene is following
        assert chat.box.is_active is False
        assert chat.box.text == 'hello'
        assert following.box.text == 'a'
        assert held_input_focus_widgets() == [following.box]
        # The harness stops without the last scene's cleanup
        following.box.deactivate()


# The color a selection is filled with (the focused border's), and the box's own background
SELECTION_COLOR = (64, 64, 255)
BOX_BACKGROUND = (32, 32, 32)


def _selected_box(*, text, start, end, height=TEST_TEXTBOX_HEIGHT, width=NARROW_WIDTH):
    """Return an active box holding text with positions ``start`` to ``end`` selected."""
    textbox = MultiLineTextBox(x=0, y=0, width=width, height=height, text=text)
    textbox.is_active = True
    textbox.selection_start = start
    textbox.selection_end = end
    return textbox


def _drawn_spans(textbox, *, shown_line=0):
    """Return where a shown line's top row is the selection's color, as drawn: (first, after last).

    The cursor is hidden: it is drawn over the highlight.
    """
    textbox.cursor_visible = False
    textbox.update()
    row = 5 + shown_line * textbox._get_line_height()
    columns = [
        x
        for x in range(1, textbox.width - 1)
        if tuple(textbox.image.get_at((x, row)))[:3] == SELECTION_COLOR
    ]
    spans = []
    for x in columns:
        if spans and spans[-1][1] == x:
            spans[-1] = (spans[-1][0], x + 1)
        else:
            spans.append((x, x + 1))
    return spans


def _covered_characters(textbox):
    """Return the drawn characters, other than spaces, that the highlight rectangles cover."""
    lines = textbox.wrapped_text.split('\n')
    line_height = textbox._get_line_height()
    covered = []
    for rectangle in textbox._selection_highlight_rectangles():
        line = lines[int(textbox.scroll_offset) + (rectangle.y - 5) // line_height]
        pen = 5 - textbox._left_bearing(line)
        left = pen
        for character, advance in zip(line, textbox._character_advances(line), strict=True):
            if rectangle.left <= left and left + advance <= rectangle.right:
                covered.append(character)
            left += advance
    return ''.join(''.join(covered).split())


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheSelectionEndsAndIsReplaced:
    """Positions never outlive the text, and the selection works as in any text editor."""

    @staticmethod
    def _selected_hello(stage, text='hello brave world'):
        textbox = _staged_narrow_textbox(stage, text=text)
        textbox.cursor_pos = 5
        textbox.selection_start = 0
        textbox.selection_end = 5
        return textbox

    @staticmethod
    def _selected_hello_off_the_stage():
        """The same selected box, for a test that posts no input."""
        textbox = _narrow_textbox(text='hello brave world')
        textbox.cursor_pos = 5
        textbox.selection_start = 0
        textbox.selection_end = 5
        return textbox

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('key', 'modifiers'),
        [
            pytest.param(pygame.K_LEFT, 0, id='left'),
            pytest.param(pygame.K_RIGHT, 0, id='right'),
            pytest.param(pygame.K_UP, 0, id='up'),
            pytest.param(pygame.K_DOWN, 0, id='down'),
            pytest.param(pygame.K_UP, pygame.KMOD_SHIFT, id='shift-up'),
            pytest.param(pygame.K_DOWN, pygame.KMOD_SHIFT, id='shift-down'),
        ],
    )
    def test_moving_the_cursor_ends_the_selection(self, stage, held_modifiers, key, modifiers):
        textbox = self._selected_hello(stage)

        _press_on_the_stage(stage, held_modifiers, key=key, modifiers=modifiers)

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox._selection_highlight_rectangles() == []

    @pytest.mark.draws_frames
    def test_a_click_ends_the_selection(self, stage):
        textbox = self._selected_hello(stage)

        stage.mouse_down((textbox.width - 14, 8))

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        stage.mouse_up((textbox.width - 14, 8))

    @pytest.mark.draws_frames
    def test_a_key_that_moves_nothing_keeps_the_selection(self, stage, held_modifiers, mocker):
        textbox = self._selected_hello(stage)
        key_down = mocker.spy(textbox, 'on_key_down_event')

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_LSHIFT, modifiers=pygame.KMOD_SHIFT)

        assert key_down.call_count == 1
        assert (textbox.selection_start, textbox.selection_end) == (0, 5)

    @pytest.mark.draws_frames
    def test_shift_arrows_extend_and_shrink_it_from_where_it_started(self, stage, held_modifiers):
        textbox = self._selected_hello(stage)

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT)
        assert textbox._selected_range() == (0, 6)
        for _ in range(6):
            _press_on_the_stage(
                stage, held_modifiers, key=pygame.K_LEFT, modifiers=pygame.KMOD_SHIFT
            )

        assert textbox._selected_range() is None
        assert textbox.cursor_pos == 0

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('key', 'unicode_char', 'expected', 'cursor'),
        [
            pytest.param(pygame.K_z, 'z', 'z brave world', 1, id='typing'),
            pytest.param(pygame.K_RETURN, '', '\n brave world', 1, id='return'),
            pytest.param(pygame.K_BACKSPACE, '', ' brave world', 0, id='backspace'),
            pytest.param(pygame.K_DELETE, '', ' brave world', 0, id='delete'),
        ],
    )
    def test_an_edit_replaces_the_selection(self, stage, key, unicode_char, expected, cursor):
        textbox = self._selected_hello(stage)

        stage.press_key(key, unicode=unicode_char)

        assert textbox.text == expected
        assert textbox.cursor_pos == cursor
        assert (textbox.selection_start, textbox.selection_end) == (None, None)

    @pytest.mark.draws_frames
    def test_typing_what_the_selection_held_still_ends_it(self, stage, held_modifiers):
        """The text is the same after the edit, so the setter changes nothing: the edit ends it."""
        textbox = self._selected_hello(stage)

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_h, modifiers=0, unicode_char='h')
        assert textbox.text == 'h brave world'

        # The scene hands a key to one focused box: this one lets go of the focus
        textbox.deactivate()
        textbox = _staged_narrow_textbox(stage, text='aa')
        textbox.selection_start, textbox.selection_end = 0, 1
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_a, modifiers=0, unicode_char='a')
        assert textbox.text == 'aa'
        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox.cursor_pos == 1

    @pytest.mark.draws_frames
    def test_paste_replaces_the_selection(self, stage, held_modifiers, in_process_clipboard):
        in_process_clipboard.text = 'XY'
        textbox = self._selected_hello(stage)

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_v, modifiers=pygame.KMOD_CTRL)

        assert textbox.text == 'XY brave world'
        assert textbox.cursor_pos == 2
        assert textbox._selected_range() is None

    @pytest.mark.draws_frames
    def test_cut_and_copy_take_the_selection(self, stage, held_modifiers, in_process_clipboard):
        textbox = self._selected_hello(stage)

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)
        assert in_process_clipboard.text == 'hello'
        assert textbox.text == 'hello brave world'
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_x, modifiers=pygame.KMOD_CTRL)

        assert in_process_clipboard.text == 'hello'
        assert textbox.text == ' brave world'
        assert textbox._selected_range() is None

    @pytest.mark.draws_frames
    def test_copy_and_cut_take_all_the_text_when_nothing_is_selected(
        self, stage, held_modifiers, in_process_clipboard
    ):
        textbox = _staged_narrow_textbox(stage, text='all of it')

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)
        assert in_process_clipboard.text == 'all of it'
        in_process_clipboard.text = ''
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_x, modifiers=pygame.KMOD_CTRL)

        assert in_process_clipboard.text == 'all of it'
        assert not textbox.text

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_x, pygame.K_c])
    def test_copy_and_cut_of_an_emptied_selection_change_neither_text_nor_clipboard(
        self, stage, held_modifiers, key, in_process_clipboard, mocker
    ):
        """Shift+Right then Shift+Left selects nothing: cutting it must not empty the box."""
        textbox = _staged_narrow_textbox(stage, text='all of it')
        textbox.cursor_pos = 3
        in_process_clipboard.text = 'before'

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RIGHT, modifiers=pygame.KMOD_SHIFT)
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_LEFT, modifiers=pygame.KMOD_SHIFT)
        assert (textbox.selection_start, textbox.selection_end) == (3, 3)
        key_down = mocker.spy(textbox, 'on_key_down_event')
        _press_on_the_stage(stage, held_modifiers, key=key, modifiers=pygame.KMOD_CTRL)

        assert key_down.call_count == 1
        assert textbox.text == 'all of it'
        assert in_process_clipboard.text == 'before'

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('how', ['escape', 'deactivate', 'focus-lost', 'focus-lost-twice'])
    def test_the_end_of_editing_ends_the_selection(self, stage, held_modifiers, how):
        textbox = self._selected_hello(stage)
        textbox._selection_highlight_rectangles()

        if how == 'escape':
            _press_on_the_stage(stage, held_modifiers, key=pygame.K_ESCAPE, modifiers=0)
        elif how == 'deactivate':
            textbox.deactivate()
        else:
            textbox.is_active = False
            textbox.on_focus_lost()
            if how == 'focus-lost-twice':
                textbox.on_focus_lost()

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox.is_active is False
        assert _drawn_spans(textbox) == []

    def test_a_click_elsewhere_ends_the_selection(self):
        """The box's own press away from it ends the selection.

        Called by hand: the scene hands a press only to the sprites under it, so the box's own
        outside branch is reached no other way. The handler's own contract; the stage's press
        elsewhere is test_a_press_elsewhere_on_the_stage_ends_the_selection.
        """
        textbox = _narrow_textbox(text='hello brave world')
        textbox.cursor_pos = 5
        textbox.selection_start = 0
        textbox.selection_end = 5

        textbox.on_left_mouse_button_down_event(_mouse_down(OUTSIDE_POSITION))

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox.is_active is False

    def test_a_mouse_up_elsewhere_ends_the_selection(self):
        """A mouse up away from the box, from its owner, ends the selection.

        Called by hand: no dispatcher calls ``on_mouse_up_event``; the box's owner does.
        """
        textbox = _narrow_textbox(text='hello brave world')
        textbox.cursor_pos = 5
        textbox.selection_start = 0
        textbox.selection_end = 5

        textbox.on_mouse_up_event(_mouse_up(OUTSIDE_POSITION))

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox.is_active is False

    @pytest.mark.draws_frames
    def test_a_press_elsewhere_on_the_stage_ends_the_selection(self, stage):
        textbox = self._selected_hello(stage)

        stage.click(OUTSIDE_POSITION)

        assert (textbox.selection_start, textbox.selection_end) == (None, None)
        assert textbox.is_active is False

    @pytest.mark.draws_frames
    def test_submit_gives_up_the_focus_and_hands_over_the_text_whatever_is_selected(
        self, stage, held_modifiers
    ):
        submitted = []
        textbox = self._selected_hello(stage)
        textbox.on_submit = submitted.append

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_RETURN, modifiers=pygame.KMOD_CTRL)

        assert submitted == ['hello brave world']
        assert textbox.is_active is False

    @pytest.mark.draws_frames
    def test_a_selection_that_starts_where_it_ends_selects_nothing(self, stage, held_modifiers):
        textbox = _staged_narrow_textbox(stage, text='abc')
        textbox.cursor_pos = 1
        textbox.selection_start, textbox.selection_end = 1, 1

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_DELETE, modifiers=0)

        assert textbox.text == 'ac'
        assert textbox._selection_highlight_rectangles() == []

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('modifier', [pygame.KMOD_CTRL, pygame.KMOD_META])
    def test_ctrl_and_cmd_select_all(self, stage, held_modifiers, modifier):
        """Cmd (KMOD_META) is handled as Ctrl, for every shortcut (a to-do records it)."""
        textbox = _staged_narrow_textbox(stage, text='hello world')

        _press_on_the_stage(stage, held_modifiers, key=pygame.K_a, modifiers=modifier)

        assert (textbox.selection_start, textbox.selection_end) == (0, 11)
        assert textbox.cursor_pos == 11

    def test_other_text_assigned_ends_the_selection_and_the_same_text_keeps_it(self):
        textbox = self._selected_hello_off_the_stage()

        textbox.text = textbox.text
        assert (textbox.selection_start, textbox.selection_end) == (0, 5)
        textbox.text = 'hi'

        assert (textbox.selection_start, textbox.selection_end) == (None, None)

    def test_a_program_setting_the_cursor_keeps_the_selection_and_keeps_it_in_the_text(self):
        textbox = self._selected_hello_off_the_stage()

        textbox.cursor_pos = 99
        assert textbox.cursor_pos == len(textbox.text)
        textbox.cursor_pos = -4

        assert textbox.cursor_pos == 0
        assert (textbox.selection_start, textbox.selection_end) == (0, 5)

    def test_a_selection_set_past_the_text_reads_as_inside_it(self):
        textbox = _narrow_textbox(text='abc')
        textbox.selection_start, textbox.selection_end = 2, 50

        assert textbox._selected_range() == (2, 3)
        textbox.selection_start, textbox.selection_end = -5, 1
        assert textbox._selected_range() == (0, 1)
        textbox.selection_start, textbox.selection_end = 40, 50
        assert textbox._selected_range() is None


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAClickGoesToTheClickedLine:
    """The line clicked is among the lines shown: the first one shown is ``scroll_offset``'s."""

    @staticmethod
    def _scrolled_box(stage):
        textbox = _staged_narrow_textbox(
            stage, text='\n'.join(f'line {number}' for number in range(30)), height=80
        )
        assert textbox.scroll_offset == 30 - textbox.visible_lines
        return textbox

    @staticmethod
    def _press_shown_line(stage, textbox, shown_line, *, x=2):
        """Press on a shown line of the box at (0, 0); return where, to let go there.

        Returns:
            tuple[int, int]: Where the button was pressed.
        """
        line_height = textbox._get_line_height()
        position = (x, 5 + shown_line * line_height + line_height // 2)
        stage.mouse_down(position)
        return position

    @pytest.mark.draws_frames
    def test_the_first_line_shown_of_a_scrolled_box(self, stage):
        textbox = self._scrolled_box(stage)

        pressed_at = self._press_shown_line(stage, textbox, 0)

        first_shown = textbox.scroll_offset
        assert textbox.cursor_pos == textbox.text.index(f'line {first_shown}')
        stage.mouse_up(pressed_at)

    @pytest.mark.draws_frames
    def test_every_line_shown_of_a_scrolled_box(self, stage):
        textbox = self._scrolled_box(stage)
        for shown_line in range(textbox.visible_lines):
            pressed_at = self._press_shown_line(stage, textbox, shown_line)

            clicked = textbox.scroll_offset + shown_line
            assert textbox.cursor_pos == textbox.text.index(f'line {clicked}')
            stage.mouse_up(pressed_at)

    @pytest.mark.draws_frames
    def test_the_padding_above_and_below_the_lines_is_the_first_and_last_shown(self, stage):
        textbox = self._scrolled_box(stage)
        line_height = textbox._get_line_height()

        stage.mouse_down((2, 2))
        assert textbox.cursor_pos == textbox.text.index(f'line {textbox.scroll_offset}')
        stage.mouse_up((2, 2))
        stage.mouse_down((2, textbox.height - 2))

        last_shown = textbox.scroll_offset + textbox.visible_lines - 1
        assert textbox.cursor_pos == textbox.text.index(f'line {last_shown}')
        assert line_height * textbox.visible_lines <= textbox.height
        stage.mouse_up((2, textbox.height - 2))

    @pytest.mark.draws_frames
    def test_a_click_past_the_end_of_a_line_and_below_the_last_line(self, stage):
        textbox = _staged_narrow_textbox(stage, text='one\ntwo')

        pressed_at = self._press_shown_line(stage, textbox, 0, x=textbox.width - 14)
        assert textbox.cursor_pos == len('one')
        stage.mouse_up(pressed_at)
        pressed_at = self._press_shown_line(stage, textbox, 5, x=2)

        assert textbox.cursor_pos == len('one\n')
        stage.mouse_up(pressed_at)

    @pytest.mark.draws_frames
    def test_a_click_on_the_middle_of_a_character_goes_before_it(self, stage):
        """The middle belongs to the character's left half: the boundary is inclusive."""
        textbox = _staged_narrow_textbox(stage, text='abcdefgh')
        advances = textbox._character_advances('abcdefgh')
        index = next(position for position, advance in enumerate(advances) if advance % 2 == 0)
        middle = -textbox._left_bearing('abcdefgh') + sum(advances[:index]) + advances[index] // 2

        pressed_at = self._press_shown_line(stage, textbox, 0, x=5 + middle)

        assert textbox.cursor_pos == index
        stage.mouse_up(pressed_at)

    @pytest.mark.draws_frames
    def test_a_click_scrolls_the_box_nowhere(self, stage, mocker):
        textbox = self._scrolled_box(stage)
        before = textbox.scroll_offset
        pressed = mocker.spy(textbox, 'on_left_mouse_button_down_event')

        # The press's frame draws the box once, as the one update after the press did
        pressed_at = self._press_shown_line(stage, textbox, 2)

        assert pressed.call_count == 1
        assert textbox.scroll_offset == before
        stage.mouse_up(pressed_at)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheViewFollowsTheCursor:
    """An active box scrolls to keep its cursor's line shown."""

    @staticmethod
    def _box_at_the_top_with_the_cursor_on_shown_line(shown_line):
        """Return a box scrolled to the top, more lines than it shows, the cursor on a shown one."""
        textbox = _narrow_textbox(text='\n'.join(f'l{number}' for number in range(12)), height=70)
        textbox.scroll_offset = 0
        textbox.cursor_pos = textbox.text.index(f'l{shown_line}\n')
        return textbox

    def test_the_cursor_one_line_past_the_last_shown_scrolls_by_one(self):
        textbox = self._box_at_the_top_with_the_cursor_on_shown_line(0)
        textbox.cursor_pos = textbox.text.index(f'l{textbox.visible_lines}\n')

        textbox.update()

        assert textbox.scroll_offset == 1

    def test_the_cursor_on_the_last_shown_line_does_not_scroll(self):
        textbox = self._box_at_the_top_with_the_cursor_on_shown_line(0)
        textbox.cursor_pos = textbox.text.index(f'l{textbox.visible_lines - 1}\n')

        textbox.update()

        assert textbox.scroll_offset == 0

    @pytest.mark.draws_frames
    def test_down_from_the_last_shown_line_scrolls_by_one(self, stage):
        textbox = _staged_narrow_textbox(
            stage, text='\n'.join(f'l{number}' for number in range(12)), height=70
        )
        textbox.scroll_offset = 0
        textbox.cursor_pos = textbox.text.index(f'l{textbox.visible_lines - 1}\n')

        stage.press_key(pygame.K_DOWN, unicode='')

        assert textbox.scroll_offset == 1


# Thirty short lines: more than the 70-pixel box shows
THIRTY_LINES = '\n'.join(f'l{number}' for number in range(30))


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheViewStaysWhereThePlayerScrolledIt:
    """Scrolling leaves the cursor; the view goes back to it when it is used, not at each frame."""

    @staticmethod
    def _active_box_scrolled_to_the_top(stage):
        """Return an active box whose cursor is at its end, wheeled to the top and drawn."""
        textbox = _staged_narrow_textbox(stage, text=THIRTY_LINES, height=70)
        stage.turn_wheel(notches=20, at=textbox.rect.center)
        return textbox

    @pytest.mark.draws_frames
    def test_the_wheel_moves_the_view_and_not_the_cursor_or_the_selection(self, stage):
        textbox = _staged_narrow_textbox(stage, text=THIRTY_LINES, height=70)
        textbox.selection_start, textbox.selection_end = 3, 8
        stage.move_mouse(textbox.rect.center)
        bottom = textbox.scroll_offset

        # The wheel's frame and two more: three updates after the turn
        stage.turn_wheel(notches=1, at=textbox.rect.center)
        stage.settle(2)

        assert textbox.scroll_offset == bottom - 3
        assert textbox.cursor_pos == len(textbox.text)
        assert (textbox.selection_start, textbox.selection_end) == (3, 8)
        assert textbox.is_active is True

    @pytest.mark.parametrize(
        ('key', 'unicode_char'),
        [
            pytest.param(pygame.K_x, 'x', id='a letter'),
            pytest.param(pygame.K_RETURN, '', id='return'),
            pytest.param(pygame.K_BACKSPACE, '', id='backspace'),
            pytest.param(pygame.K_DELETE, '', id='delete with nothing after the cursor'),
            pytest.param(pygame.K_LEFT, '', id='left'),
            pytest.param(pygame.K_RIGHT, '', id='right with nothing after the cursor'),
            pytest.param(pygame.K_UP, '', id='up'),
        ],
    )
    @pytest.mark.draws_frames
    def test_a_key_that_types_or_moves_brings_the_cursor_back_into_view(
        self, stage, key, unicode_char
    ):
        textbox = self._active_box_scrolled_to_the_top(stage)
        assert textbox.scroll_offset == 0

        stage.press_key(key, unicode=unicode_char)

        row, _ = textbox._get_cursor_line_and_column_in_wrapped_text(textbox.cursor_pos)
        assert textbox.scroll_offset <= row < textbox.scroll_offset + textbox.visible_lines

    @pytest.mark.draws_frames
    def test_backspace_with_nothing_before_the_cursor_brings_it_back_too(self, stage):
        textbox = self._active_box_scrolled_to_the_top(stage)
        textbox.cursor_pos = 0
        stage.run_frame()
        stage.turn_wheel(notches=-20, at=textbox.rect.center)
        assert textbox.scroll_offset > 0

        stage.press_key(pygame.K_BACKSPACE, unicode='')

        assert textbox.scroll_offset == 0

    @pytest.mark.parametrize(
        ('key', 'modifiers'),
        [
            pytest.param(pygame.K_c, pygame.KMOD_CTRL, id='copy'),
            pytest.param(pygame.K_LSHIFT, pygame.KMOD_SHIFT, id='shift alone'),
        ],
    )
    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('in_process_clipboard')
    def test_a_key_that_neither_types_nor_moves_leaves_the_view(
        self, stage, held_modifiers, key, modifiers, mocker
    ):
        textbox = self._active_box_scrolled_to_the_top(stage)
        pressed = mocker.spy(textbox, 'on_key_down_event')

        _press_on_the_stage(stage, held_modifiers, key=key, modifiers=modifiers)

        assert pressed.call_count == 1
        assert textbox.scroll_offset == 0

    @pytest.mark.draws_frames
    def test_a_key_then_the_wheel_in_one_frame_scrolls_from_the_cursor(self, stage):
        """No frame is drawn between them: the key's scroll comes first, then the notch's."""
        textbox = self._active_box_scrolled_to_the_top(stage)

        stage.run_frame(
            key_event(event_type=pygame.KEYDOWN, key=pygame.K_RIGHT, unicode=''),
            key_event(event_type=pygame.KEYUP, key=pygame.K_RIGHT, unicode=''),
            pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1, flipped=False, which=0),
        )

        assert textbox.scroll_offset == 30 - textbox.visible_lines - 3

    @pytest.mark.parametrize('way', ['a press on the track', 'a drag of the thumb'])
    @pytest.mark.draws_frames
    def test_the_scrollbar_leaves_the_view_where_it_was_put(self, stage, way):
        """The scrollbar of a box being edited snapped back to the cursor at the next frame."""
        textbox = _staged_narrow_textbox(stage, text=THIRTY_LINES, height=70)
        bar = textbox.scrollbar
        x = int(bar.x) + 2
        if way == 'a press on the track':
            let_go_at = (x, int(bar.y))
            stage.mouse_down(let_go_at)
        else:
            stage.mouse_down((x, int(bar.thumb_y) + 2))
            let_go_at = (x, 0)
            stage.move_mouse(let_go_at, buttons=(1, 0, 0))
            stage.mouse_up(let_go_at)

        assert textbox.scroll_offset == 0
        assert textbox.cursor_pos == len(textbox.text)
        if way == 'a press on the track':
            stage.mouse_up(let_go_at)

    @pytest.mark.draws_frames
    def test_giving_the_box_the_focus_again_leaves_the_view(self, stage):
        """Bitmappy activates its box at the release of every click on it, the scrollbar's too."""
        textbox = self._active_box_scrolled_to_the_top(stage)

        textbox.activate()
        stage.run_frame()

        assert textbox.scroll_offset == 0

    @staticmethod
    def _box_not_being_edited(stage):
        """Return a drawn box that is not being edited, its cursor at its end, its end shown."""
        return stage.place(
            MultiLineTextBox(
                x=0, y=0, width=NARROW_WIDTH, height=70, text=THIRTY_LINES, groups=stage.groups
            )
        )

    @pytest.mark.parametrize('way', ['the wheel', 'a press on the scrollbar'])
    @pytest.mark.draws_frames
    def test_a_box_scrolled_before_it_is_edited_keeps_its_view_when_given_the_focus(
        self, stage, way
    ):
        """The text was set (which places the cursor) while the box was not being edited."""
        textbox = self._box_not_being_edited(stage)
        let_go_at = None
        if way == 'the wheel':
            stage.turn_wheel(notches=20, at=textbox.rect.center)
        else:
            bar = textbox.scrollbar
            let_go_at = (int(bar.x) + 2, int(bar.y))
            stage.mouse_down(let_go_at)
        assert textbox.scroll_offset == 0

        textbox.activate()
        stage.run_frame()

        assert textbox.scroll_offset == 0
        assert textbox.cursor_pos == len(textbox.text)
        textbox.deactivate()
        if let_go_at is not None:
            stage.mouse_up(let_go_at)

    @pytest.mark.draws_frames
    def test_a_thumb_let_go_of_outside_the_box_does_not_drag_on_the_next_pass_over_it(
        self, stage, mocker
    ):
        """The release went elsewhere: the box never heard it. No button is down any more."""
        textbox = _staged_narrow_textbox(stage, text=THIRTY_LINES, height=70)
        bar = textbox.scrollbar
        x = int(bar.x) + 2
        stage.mouse_down((x, int(bar.thumb_y) + 2))
        stage.move_mouse((x, 0), buttons=(1, 0, 0))
        stage.type_key(pygame.K_x, unicode='x')
        bottom = textbox.scroll_offset
        assert bottom > 0
        motion = mocker.spy(textbox, 'on_mouse_motion_event')

        stage.move_mouse((x, 30))

        assert motion.call_count == 1
        assert textbox.scroll_offset == bottom
        assert textbox.text.endswith('l29x')


class _SceneWithTwoBoxes(Scene):
    """A game scene with a chat log and an entry box, which says nothing of the wheel."""

    NAME = 'TwoBoxes'
    VERSION = '1.0'

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.background_color = (20, 60, 90)
        self.log_box, self.entry_box = (
            MultiLineTextBox(
                x=10,
                y=top,
                width=200,
                height=80,
                text='\n'.join(f'line {number}' for number in range(30)),
                parent=self,
                groups=self.all_sprites,
            )
            for top in (10, 110)
        )

    def setup(self):
        self.entry_box.activate()

    def cleanup(self):
        self.entry_box.deactivate()
        super().cleanup()


class _SceneUsingTheWheel(_SceneWithTwoBoxes):
    """The same, whose scene does something of its own with the wheel (a zoom, say)."""

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.turns = []

    def on_mouse_wheel_event(self, event):
        self.turns.append(('turn', event.y))

    def on_mouse_scroll_up_event(self, event):
        self.turns.append(('up', event.button))

    def on_mouse_scroll_down_event(self, event):
        self.turns.append(('down', event.button))

    def on_mouse_button_up_event(self, event):
        self.turns.append(('release', event.button))


class _PanelThatStopsTheWheel(Sprite):
    """A panel drawn over a box, which keeps the wheel from it: it takes the turn and ignores it."""

    TAKES_MOUSE_WHEEL = True

    def on_mouse_wheel_event(self, event, trigger=None):
        """Ignore the turn: the box under the panel must not scroll."""


class _SceneWithAPanelOverTheLog(_SceneUsingTheWheel):
    """The chat log with a panel drawn over its top half."""

    def __init__(self, options=None, groups=None):
        super().__init__(options=options, groups=groups)
        self.panel = _PanelThatStopsTheWheel(
            x=self.log_box.rect.x,
            y=self.log_box.rect.y,
            width=200,
            height=40,
            groups=self.all_sprites,
        )


def _turn_the_wheel(*, manager, mocker, position, notches):
    """Turn the wheel with the pointer at a position, as pygame sends it, and run a frame.

    The pointer is hardware (on a real display it is wherever the player left it), so what pygame
    says of it is patched. A notch comes as a MOUSEWHEEL and as a press and release of button 4
    or 5.
    """
    mocker.patch('pygame.mouse.get_pos', return_value=position)
    button = pygame.BUTTON_WHEELUP if notches > 0 else pygame.BUTTON_WHEELDOWN
    for _ in range(abs(notches)):
        post_input_event(_wheel_event(1 if notches > 0 else -1))
        for press_or_release in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
            post_input_event(pygame.event.Event(press_or_release, pos=position, button=button))
    manager.run_frame()


@pytest.mark.draws_frames
class TestTheWheelScrollsTheBoxUnderThePointer:
    """Through the engine's own frame loop, in a scene that does nothing for it.

    bugs/2026-12-16-multi-line-text-box-ignores-the-wheel-and-a-new-width.md. The harness has every
    unhandled event raise.
    """

    def test_a_box_that_is_not_being_edited_scrolls_three_lines_a_notch(self, mocker):
        with golden_game(scene_class=_SceneWithTwoBoxes, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneWithTwoBoxes)
            manager.run_frame()
            bottom = scene.log_box.scroll_offset
            area = pygame.Rect(scene.log_box.rect)
            screen = required(pygame.display.get_surface(), what='the display surface')
            before = pygame.image.tobytes(screen.subsurface(area), 'RGB')

            _turn_the_wheel(
                manager=manager, mocker=mocker, position=scene.log_box.rect.center, notches=2
            )

            assert scene.log_box.scroll_offset == bottom - 6
            assert scene.log_box.is_active is False
            assert scene.entry_box.scroll_offset == bottom
            assert pygame.image.tobytes(screen.subsurface(area), 'RGB') != before
            scene.entry_box.deactivate()

    def test_a_box_being_edited_stays_scrolled_until_a_key_is_typed(self, mocker):
        with golden_game(scene_class=_SceneWithTwoBoxes, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneWithTwoBoxes)
            box = scene.entry_box
            manager.run_frame()
            bottom = box.scroll_offset

            _turn_the_wheel(manager=manager, mocker=mocker, position=box.rect.center, notches=20)
            manager.run_frame()

            assert (box.scroll_offset, box.cursor_pos) == (0, len(box.text))
            assert box.is_active is True

            post_input_event(_make_key_event(pygame.K_a, unicode_char='a'))
            manager.run_frame()

            assert box.text.endswith('line 29a')
            assert box.scroll_offset == bottom
            box.deactivate()

    @pytest.mark.parametrize('notches_are_clicks', [True, False])
    def test_scrolling_one_box_leaves_another_being_edited(self, mocker, notches_are_clicks):
        """The notch's press and release are the box's too: the scene moves no focus for them."""
        mocker.patch.object(_SceneWithTwoBoxes, 'WHEEL_NOTCHES_ARE_CLICKS', new=notches_are_clicks)
        with golden_game(scene_class=_SceneWithTwoBoxes, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneWithTwoBoxes)
            entry = scene.entry_box
            entry.selection_start, entry.selection_end = 2, 9
            manager.run_frame()
            bottom = scene.log_box.scroll_offset

            _turn_the_wheel(
                manager=manager, mocker=mocker, position=scene.log_box.rect.center, notches=2
            )

            assert scene.log_box.scroll_offset == bottom - 6
            assert entry.is_active is True
            assert (entry.selection_start, entry.selection_end) == (2, 9)
            entry.deactivate()

    def test_a_box_made_smaller_leaves_nothing_of_itself_on_the_screen(self):
        with golden_game(scene_class=_SceneWithTwoBoxes, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneWithTwoBoxes)
            for _ in range(3):
                manager.run_frame()
            beside = (scene.log_box.rect.right - 5, scene.log_box.rect.top + 5)
            screen = required(pygame.display.get_surface(), what='the display surface')
            assert tuple(screen.get_at(beside))[:3] != (20, 60, 90)

            scene.log_box.width = 100
            manager.run_frame()

            assert tuple(screen.get_at(beside))[:3] == (20, 60, 90)
            scene.entry_box.deactivate()

    def test_a_panel_over_the_box_that_takes_the_wheel_and_ignores_it_stops_it(self, mocker):
        """docs/architecture/event_system.md: the way for a panel or popup to block the wheel."""
        with golden_game(scene_class=_SceneWithAPanelOverTheLog, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneWithAPanelOverTheLog)
            manager.run_frame()
            bottom = scene.log_box.scroll_offset

            _turn_the_wheel(
                manager=manager, mocker=mocker, position=scene.panel.rect.center, notches=2
            )
            assert scene.log_box.scroll_offset == bottom

            below_the_panel = (scene.log_box.rect.centerx, scene.log_box.rect.bottom - 5)
            _turn_the_wheel(manager=manager, mocker=mocker, position=below_the_panel, notches=2)
            assert scene.log_box.scroll_offset == bottom - 6
            assert scene.turns == []
            scene.entry_box.deactivate()

    @pytest.mark.parametrize('notches', [1, -1])
    def test_the_scene_hears_only_of_a_turn_no_box_takes(self, mocker, notches):
        """At the box's end too: the turn is the box's, never the game's zoom all of a sudden."""
        with golden_game(scene_class=_SceneUsingTheWheel, random_seed=1) as manager:
            scene = manager.active_scene
            assert isinstance(scene, _SceneUsingTheWheel)
            for _ in range(15):
                _turn_the_wheel(
                    manager=manager,
                    mocker=mocker,
                    position=scene.log_box.rect.center,
                    notches=notches,
                )
            assert scene.turns == []

            _turn_the_wheel(manager=manager, mocker=mocker, position=(400, 400), notches=notches)

            button = 4 if notches > 0 else 5
            heard = ('up', button) if notches > 0 else ('down', button)
            assert scene.turns == [('turn', notches), heard, ('release', button)]
            scene.entry_box.deactivate()


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheTextWrapsAgain:
    """A new width, height or font: the same text, cursor and selection, laid out for it."""

    @staticmethod
    def _box(*, height=70):
        """Return an active box of three wrapped paragraphs, part of them selected."""
        textbox = _narrow_textbox(text='\n'.join([LONG_LINE] * 3), height=height)
        textbox.cursor_pos = 45
        textbox.selection_start, textbox.selection_end = 41, 45
        textbox.update()
        return textbox

    @staticmethod
    def _staged_box(stage, *, height=70):
        """Return an active box of three wrapped paragraphs on the stage, part of them selected."""
        textbox = _staged_narrow_textbox(stage, text='\n'.join([LONG_LINE] * 3), height=height)
        textbox.cursor_pos = 45
        textbox.selection_start, textbox.selection_end = 41, 45
        stage.run_frame()
        return textbox

    @staticmethod
    def _state(textbox):
        return (
            textbox.text,
            textbox.cursor_pos,
            textbox.selection_start,
            textbox.selection_end,
            textbox.is_active,
        )

    @staticmethod
    def _built_alike(*, textbox, mocker):
        """Return the picture of a box built at this size, in this font, showing the same lines."""
        mocker.patch.object(FontManager, 'get_font', return_value=textbox.font)
        built = MultiLineTextBox(
            x=0, y=0, width=textbox.width, height=textbox.height, text=textbox.text
        )
        built.is_active = True
        built.cursor_pos = textbox.cursor_pos
        built.selection_start, built.selection_end = textbox.selection_start, textbox.selection_end
        built.update()
        built.scroll_offset = textbox.scroll_offset
        built.update()
        return surface_pixels(surface=built.image)

    @staticmethod
    def _set_the_width(textbox):
        textbox.width = 240

    @staticmethod
    def _update_the_rectangle(textbox):
        """What Bitmappy does to its AI box when the canvas changes."""
        textbox.rect.update(5, 5, 70, 90)

    @staticmethod
    def _set_the_height(textbox):
        textbox.height = 130

    @staticmethod
    def _set_the_font(textbox):
        textbox.font = FontManager.get_font(font_config={'font_size': 22})

    @pytest.mark.parametrize(
        'change', ['_set_the_width', '_update_the_rectangle', '_set_the_height', '_set_the_font']
    )
    def test_it_is_drawn_as_a_box_built_that_way(self, change, mocker):
        textbox = self._box()
        before = self._state(textbox)

        getattr(self, change)(textbox)
        textbox.update()

        assert self._state(textbox) == before
        assert textbox.image.get_size() == textbox.rect.size
        row, _ = textbox._get_cursor_line_and_column_in_wrapped_text(textbox.cursor_pos)
        assert textbox.scroll_offset <= row < textbox.scroll_offset + textbox.visible_lines
        assert surface_pixels(surface=textbox.image) == self._built_alike(
            textbox=textbox, mocker=mocker
        )

    @pytest.mark.parametrize(
        'change', ['_set_the_width', '_update_the_rectangle', '_set_the_height', '_set_the_font']
    )
    def test_text_set_before_the_next_frame_is_drawn_as_a_box_built_that_way(self, change, mocker):
        """The setter wraps to the new width and the frame then lays out the rest: its end shows."""
        textbox = self._box()
        textbox.deactivate()

        getattr(self, change)(textbox)
        textbox.text = '\n'.join([LONG_LINE] * 5)
        textbox.update()

        rows = textbox.wrapped_text.count('\n') + 1
        assert textbox.scroll_offset == max(0, rows - textbox.visible_lines)
        assert textbox.image.get_size() == textbox.rect.size
        expected = self._built_alike(textbox=textbox, mocker=mocker)
        textbox.is_active = True
        textbox.update()
        assert surface_pixels(surface=textbox.image) == expected
        textbox.is_active = False

    def test_the_wrapped_text_is_new_before_the_next_frame(self):
        textbox = self._box()
        assert textbox.wrapped_text.count('\n') > 2

        textbox.width = 600

        assert textbox.wrapped_text == textbox.text

    @pytest.mark.draws_frames
    def test_a_click_before_the_next_frame_lands_in_the_new_layout(self, stage):
        textbox = self._staged_box(stage, height=TEST_TEXTBOX_HEIGHT)
        textbox.width = 600

        second_line = TEXT_BOX_PADDING + textbox._get_line_height() + 3
        stage.mouse_down((TEXT_BOX_PADDING, second_line))

        assert textbox.cursor_pos == len(LONG_LINE) + 1
        stage.mouse_up((TEXT_BOX_PADDING, second_line))

    @pytest.mark.draws_frames
    def test_down_before_the_next_frame_moves_in_the_new_layout(self, stage):
        textbox = self._staged_box(stage)
        textbox.cursor_pos = 0
        textbox.width = 600

        stage.press_key(pygame.K_DOWN, unicode='')

        assert textbox.cursor_pos == len(LONG_LINE) + 1

    def test_a_box_not_being_edited_that_shows_its_end_still_does(self):
        """A message box shows the newest text, at any width."""
        textbox = self._box()
        textbox.deactivate()
        textbox.text = '\n'.join([LONG_LINE] * 4)
        textbox.update()

        textbox.width = 60
        textbox.update()

        rows = textbox.wrapped_text.count('\n') + 1
        assert textbox.scroll_offset == rows - textbox.visible_lines

    @pytest.mark.draws_frames
    def test_a_box_not_being_edited_keeps_the_reader_s_place(self, stage):
        """Scrolled up to read: the line at the top still holds the character it started with."""
        textbox = self._staged_box_of_paragraphs(stage)
        stage.turn_wheel(notches=4, at=textbox.rect.center)
        top = textbox._map_wrapped_position_to_original(textbox.scroll_offset, 0)
        assert textbox.scroll_offset > 0

        textbox.width = 60
        stage.run_frame()

        assert textbox._get_cursor_line_and_column_in_wrapped_text(top)[0] == textbox.scroll_offset

    @staticmethod
    def _staged_box_of_paragraphs(stage):
        """Return a box of nine paragraphs on the stage, not being edited, its end shown."""
        return stage.place(
            MultiLineTextBox(
                x=0,
                y=0,
                width=NARROW_WIDTH,
                height=70,
                text='\n'.join(f'{number} {LONG_LINE}' for number in range(9)),
                groups=stage.groups,
            )
        )

    @classmethod
    def _box_of_paragraphs_at_the_top(cls, stage):
        """Return a drawn box not being edited, wheeled to its first line (the cursor is out)."""
        textbox = cls._staged_box_of_paragraphs(stage)
        stage.turn_wheel(notches=30, at=textbox.rect.center)
        assert textbox.scroll_offset == 0
        return textbox

    @pytest.mark.draws_frames
    def test_the_wheel_before_the_next_frame_scrolls_in_the_new_layout(self, stage):
        """Three of the lines drawn at the new width, not three of the old ones."""
        textbox = self._box_of_paragraphs_at_the_top(stage)
        # The pointer goes to where the narrower box's center will be, while the box is as wide
        new_center = (60 // 2, textbox.rect.centery)
        stage.move_mouse(new_center)

        textbox.width = 60
        stage.turn_wheel(notches=-1, at=new_center)

        assert textbox.rect.center == new_center
        assert textbox.scroll_offset == 3

    @pytest.mark.draws_frames
    def test_a_motion_before_the_next_frame_finds_the_scrollbar_where_it_now_is(self, stage):
        """The pointer over the thumb at the box's new right edge lights it."""
        textbox = self._box_of_paragraphs_at_the_top(stage)

        textbox.width = 240
        over_the_thumb = (textbox.rect.right - 4, textbox.rect.top + 4)
        stage.move_mouse(over_the_thumb)

        drawn = tuple(textbox.image.get_at((textbox.width - 4, 4)))[:3]
        assert drawn == textbox.scrollbar.thumb_hover_color

    def test_a_box_of_negative_height_is_drawn_as_nothing(self):
        """A size worked out by a program's layout arithmetic; pygame's rectangle allows it."""
        textbox = self._box()

        textbox.rect.size = (40, -5)
        textbox.update()

        assert textbox.image.get_size() == (40, 0)
        assert textbox.text == '\n'.join([LONG_LINE] * 3)

    def test_a_box_too_small_to_hold_anything_is_drawn(self):
        textbox = self._box()

        textbox.rect.size = (0, 0)
        textbox.update()

        assert textbox.image.get_size() == (0, 0)
        assert textbox.text == '\n'.join([LONG_LINE] * 3)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheSelectionIsDrawn:
    """The highlight is where the selected characters are drawn, and under them."""

    def test_the_selected_letters_are_filled_and_the_others_are_not(self):
        textbox = _selected_box(text='hello brave world', start=0, end=5)
        advances = textbox._character_advances('hello brave world')
        pen = 5 - textbox._left_bearing('hello brave world')

        spans = _drawn_spans(textbox)

        assert spans == [(pen, pen + sum(advances[:5]))]

    def test_the_text_is_drawn_over_the_highlight(self):
        textbox = _selected_box(text='MM', start=0, end=2)
        textbox.cursor_visible = False

        textbox.update()

        line_height = textbox._get_line_height()
        colors = {
            tuple(textbox.image.get_at((x, y)))[:3]
            for x in range(5, 5 + sum(textbox._character_advances('MM')))
            for y in range(5, 5 + line_height)
        }
        assert SELECTION_COLOR in colors
        assert any(red > 200 and green > 200 for red, green, _ in colors)

    def test_nothing_selected_draws_no_highlight(self):
        textbox = _selected_box(text='hello', start=None, end=None)

        assert _drawn_spans(textbox) == []

    def test_a_selection_across_wrapped_lines_is_a_rectangle_for_each_line(self):
        textbox = _selected_box(text=LONG_LINE, start=0, end=len(LONG_LINE))
        wrapped_lines = textbox.wrapped_text.split('\n')

        rectangles = textbox._selection_highlight_rectangles()

        assert len(wrapped_lines) > 2
        assert len(rectangles) == len(wrapped_lines)
        assert _covered_characters(textbox) == ''.join(LONG_LINE.split())
        # The lines the wrap ended hold the break (a space wide) in their rectangle
        line_height = textbox._get_line_height()
        for shown_line, line in enumerate(wrapped_lines[:-1]):
            pen = 5 - textbox._left_bearing(line)
            text_width = sum(textbox._character_advances(line))
            assert (
                rectangles[shown_line].right
                == pen + text_width + textbox._character_advances(' ')[0]
            )
            assert rectangles[shown_line].y == 5 + shown_line * line_height

    def test_a_selection_from_the_middle_of_one_wrapped_line_to_the_next(self):
        text = LONG_LINE
        wrapped_lines = _selected_box(text=text, start=0, end=0).wrapped_text.split('\n')
        start = text.index('mall')
        end = text.index('cat') + 1
        textbox = _selected_box(text=text, start=start, end=end)

        assert wrapped_lines[0].startswith('a small')
        assert _covered_characters(textbox) == ''.join(text[start:end].split())
        assert _drawn_spans(textbox, shown_line=0)[0][0] > 5

    def test_a_selected_newline_and_a_selected_empty_line_are_a_space_wide(self):
        textbox = _selected_box(text='a\n\nb', start=1, end=3)
        space = textbox._character_advances(' ')[0]
        pen = 5 - textbox._left_bearing('a')

        first, second = textbox._selection_highlight_rectangles()

        assert (first.x, first.width) == (pen + textbox._character_advances('a')[0], space)
        assert (second.x, second.width) == (5, space)

    @staticmethod
    def _dropped_spaces(textbox):
        """Return the positions of the typed spaces that wrapping dropped."""
        text = textbox.text
        return [
            position
            for position in range(len(text))
            if text[position] == ' '
            and textbox._map_cursor_pos_to_wrapped_text(position)
            == textbox._map_cursor_pos_to_wrapped_text(position + 1)
        ]

    @pytest.mark.parametrize('text', TEXTS_THAT_WRAP)
    def test_a_space_the_wrap_drops_has_no_highlight(self, text):
        textbox = _selected_box(text=text, start=0, end=0)

        for position in self._dropped_spaces(textbox):
            textbox.selection_start, textbox.selection_end = position, position + 1
            assert textbox._selection_highlight_rectangles() == []

    def test_a_text_that_drops_a_space_is_among_those_tested(self):
        """Without one, the test above would pass for nothing."""
        textbox = _selected_box(text=f'  {LONG_LINE}', start=0, end=0)

        assert self._dropped_spaces(textbox)

    def test_lines_scrolled_out_of_view_have_no_highlight(self):
        text = '\n'.join(f'line {number}' for number in range(30))
        textbox = _selected_box(text=text, start=0, end=len(text), height=80)
        assert textbox.scroll_offset > 0
        line_height = textbox._get_line_height()

        everything = textbox._selection_highlight_rectangles()
        textbox.selection_end = len('line 0\nline 1')
        above = textbox._selection_highlight_rectangles()
        textbox.selection_start = len(text) - 3
        textbox.selection_end = len(text)
        last = textbox._selection_highlight_rectangles()

        assert len(everything) == textbox.visible_lines
        assert above == []
        assert [rectangle.y for rectangle in last] == [
            5 + (textbox.visible_lines - 1) * line_height
        ]

    def test_the_first_shown_line_of_a_scrolled_box_is_drawn_first(self):
        text = '\n'.join(f'line {number}' for number in range(30))
        textbox = _selected_box(text=text, start=0, end=len(text), height=80)
        textbox.scroll_offset = 25
        textbox.selection_start = text.index('line 25')
        textbox.selection_end = text.index('line 25') + len('line 25')
        textbox.cursor_pos = textbox.selection_end

        (rectangle,) = textbox._selection_highlight_rectangles()

        assert rectangle.y == 5
        assert _drawn_spans(textbox, shown_line=0) != []

    @pytest.mark.parametrize('character', ['W', 'M', '@', 'i', '.'])
    def test_a_wide_or_narrow_character_is_highlighted_over_its_own_ink(self, character):
        """The rectangle is the character's advance, and holds every column its ink is drawn in."""
        plain = _selected_box(text=character, start=None, end=None)
        plain.cursor_visible = False
        plain.update()
        ink_columns = [
            x
            for x in range(1, plain.width - 12)
            if any(
                tuple(plain.image.get_at((x, y)))[:3] != BOX_BACKGROUND
                for y in range(5, 5 + plain._get_line_height())
            )
        ]
        selected = _selected_box(text=character, start=0, end=1)

        (rectangle,) = selected._selection_highlight_rectangles()

        assert ink_columns
        assert rectangle.width == plain._character_advances(character)[0]
        assert rectangle.left <= min(ink_columns)
        assert max(ink_columns) < rectangle.right

    @pytest.mark.parametrize('font_kind', ['freetype', 'pygame'])
    @pytest.mark.parametrize('start', [0, 1])
    def test_a_shaped_line_is_highlighted_over_the_width_the_shaping_drew(
        self, mocker, font_kind, start
    ):
        """The characters' places are not measured: the drawn width, from where the line starts."""
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = _arabic_font(font_kind=font_kind, mocker=mocker)
        textbox = _text_box_drawn_in(font=font, text=ARABIC_WORD)
        textbox.is_active = True
        textbox.selection_start, textbox.selection_end = start, len(ARABIC_WORD)
        drawn_width = render_shaped_line(
            font_file=fixture_font_path(font_id='noto-sans-arabic-regular'),
            point_size=SHAPED_POINT_SIZE,
            text=ARABIC_WORD,
            color=(255, 255, 255),
            antialias=FontManager.antialias(),
        ).surface.get_width()

        (rectangle,) = textbox._selection_highlight_rectangles()

        assert (rectangle.x, rectangle.width) == (TEXT_BOX_PADDING, drawn_width)

    def test_a_selected_break_after_a_shaped_line_starts_after_its_drawn_width(self, mocker):
        patch_shaping_capabilities(mocker=mocker, shapes_text=True)
        font = _arabic_font(font_kind='freetype', mocker=mocker)
        textbox = _text_box_drawn_in(font=font, text=f'{ARABIC_WORD}\nb')
        textbox.selection_start, textbox.selection_end = len(ARABIC_WORD), len(ARABIC_WORD) + 1

        (rectangle,) = textbox._selection_highlight_rectangles()

        assert rectangle.x > TEXT_BOX_PADDING
        assert rectangle.width == textbox._character_advances(' ')[0]


# What the invariant test does to a box and to the plain model of a text editor
INVARIANT_ALPHABET = 'ab c'
INVARIANT_STEPS = 60
INVARIANT_LONGEST_TEXT = 70
# In pixels, and a little more: no character of the alphabet advances more than 9
INVARIANT_WIDEST_LINE = 10 * INVARIANT_LONGEST_TEXT
# Two boxes: a tall narrow one whose text wraps and never scrolls, and a short wide one whose lines
# never wrap but which scrolls
INVARIANT_LAYOUTS = ('wrapped', 'scrolled')
SCROLLED_BOX_WIDTH = 1200
SCROLLED_BOX_HEIGHT = 80
INVARIANT_OPERATIONS = (
    'type',
    'type',
    'type',
    'return',
    'backspace',
    'delete',
    'left',
    'right',
    'shift_left',
    'shift_right',
    'shift_right',
    'select_all',
    'copy',
    'cut',
    'paste',
    'copy_paste',
    'up',
    'down',
    'click',
    'set_text',
    'set_cursor',
)
# A third box, narrow and short, so its text both wraps and scrolls, which the player also scrolls
# with the wheel and the program also resizes and gives other fonts. It has its own operations: one
# more in INVARIANT_OPERATIONS would change every game the saved seeds of the other two play
CHANGING_LAYOUT = 'changing'
CHANGING_OPERATIONS = (
    *INVARIANT_OPERATIONS,
    *(['wheel'] * 4),
    'width',
    'height',
    'font',
)
CHANGING_BOX_HEIGHT = 80
# What an operation's argument is drawn from: for the wheel, the notches turned up
CHANGING_ARGUMENTS = {
    'wheel': (-2, -1, 0, 1, 2),
    'width': (45, 70, 100, NARROW_WIDTH, 121, 180, 400),
    # Each shows a line at least, in the largest font
    'height': (50, 65, CHANGING_BOX_HEIGHT, 120, 300),
    # pygame.freetype fonts and pygame.font ones, small and large
    'font': (('freetype', 10), ('freetype', 20), ('pygame', 12), ('pygame', 22)),
}
# The lines a notch of the wheel scrolls
LINES_PER_NOTCH = 3


class _EditorModel:
    """A small plain text editor: the text, the cursor, the selection and the clipboard."""

    def __init__(self):
        self.text = ''
        self.cursor = 0
        self.selection = None
        self.clipboard = ''

    def selected_range(self):
        if self.selection is None:
            return None
        start, end = sorted(self.selection)
        start, end = max(0, start), min(end, len(self.text))
        return (start, end) if start < end else None

    def replace(self, start, end, replacement):
        self.text = self.text[:start] + replacement + self.text[end:]
        self.cursor = start + len(replacement)
        self.selection = None

    def replace_selection_with(self, replacement):
        start, end = self.selected_range() or (self.cursor, self.cursor)
        self.replace(start, end, replacement)

    def remove_selection_or(self, start, end):
        selected = self.selected_range()
        if selected is not None:
            self.replace(*selected, '')
        elif 0 <= start < end <= len(self.text):
            self.replace(start, end, '')

    def move(self, position):
        self.cursor = max(0, min(position, len(self.text)))
        self.selection = None

    def extend_to(self, position):
        anchor = self.cursor if self.selection is None else self.selection[0]
        self.cursor = max(0, min(position, len(self.text)))
        self.selection = (anchor, self.cursor)

    def select_all(self):
        self.selection = (0, len(self.text))
        self.cursor = len(self.text)

    def paste(self):
        if self.clipboard:
            self.replace_selection_with(self.clipboard)

    def set_text(self, text):
        if text != self.text:
            self.text = text
            self.cursor = len(text)
            self.selection = None

    def set_cursor(self, position):
        self.cursor = max(0, min(position, len(self.text)))

    def copy_or_cut(self, *, cut):
        if not self.text:
            return
        if self.selection is None:
            start, end = 0, len(self.text)
        elif self.selected_range() is None:
            return  # An emptied selection is a selection: it takes nothing
        else:
            start, end = self.selected_range()
        self.clipboard = self.text[start:end]
        if cut:
            self.replace(start, end, '')


class _LayoutOracle:
    """Works out, from the typed text alone, where a box puts clicks, the cursor and the highlight.

    Nothing here asks the widget where something went: it uses the box's width, the font's
    measurements (text widths, advances and left bearing) and the rules of wrapping and of a text
    editor, so the box's own answers (``wrapped_text``, ``cursor_pos`` after a click,
    ``scroll_offset``, its rectangles and pixels) are checked against it.

    The wrapping's rules: a typed line that fits is one row. A longer one is filled word by word;
    a word alone wider than the box has a row to itself and runs past the edge. Of the spaces
    between two rows of a typed line the first is the break (a space wide) and the others are
    dropped, as are those before its first row and after its last, whose break is the typed
    newline. A dropped space is drawn nowhere.

    It shares this rule, filling rows word by word, and the box's ``_get_text_width`` with the box:
    it would not see a mistake in the rule or the measuring.
    ``TestWrappingByItsProperties`` checks the drawn lines without either.
    """

    def __init__(self, box, *, layout):
        self.box = box
        self.layout = layout
        self.scroll = 0
        self.top_position = 0
        self.shape = self.box_shape()

    def box_shape(self):
        """Return what the text is laid out for."""
        return self.box.width, self.box.height, self.box.font

    @property
    def visible_rows(self):
        """How many whole lines fit between the box's paddings."""
        return (self.box.height - 2 * TEXT_BOX_PADDING) // ink_extent(font=self.box.font).height

    def rows(self, text):
        """Return each drawn row: its characters' typed positions, and its break's (or None)."""
        rows = []
        line_start = 0
        for line in text.split('\n'):
            line_end = line_start + len(line)
            parts = [[line_start + column for column in part] for part in self._wrapped(line)]
            rows.extend((part, part[-1] + 1) for part in parts[:-1])
            rows.append((parts[-1], line_end if line_end < len(text) else None))
            line_start = line_end + 1
        return rows

    def _wrapped(self, line):
        """Return the columns of a typed line that each of its drawn rows holds."""
        limit = self.box.width - 2 * TEXT_BOX_PADDING
        if self.box._get_text_width(line) <= limit:
            return [list(range(len(line)))]
        rows = []
        row = []
        column = 0
        for word in line.split(' '):
            word_columns = list(range(column, column + len(word)))
            longer_row = [*row, column - 1, *word_columns] if row else word_columns
            if self.box._get_text_width(''.join(line[place] for place in longer_row)) <= limit:
                row = longer_row
            elif row:
                rows.append(row)
                row = word_columns
            else:
                rows.append(word_columns)
            column += len(word) + 1
        return [*rows, row] if row or not rows else rows

    @staticmethod
    def row_text(text, row):
        return ''.join(text[position] for position in row[0])

    def cursor_row_and_column(self, model):
        """Return where the cursor is drawn: before the first thing drawn that is not before it."""
        return self.row_and_column(text=model.text, typed_position=model.cursor)

    def row_and_column(self, *, text, typed_position):
        """Return the place of the first thing drawn that is not before a typed position."""
        rows = self.rows(text)
        for number, (characters, row_break) in enumerate(rows):
            for column, position in enumerate(characters):
                if position >= typed_position:
                    return number, column
            if row_break is not None and row_break >= typed_position:
                return number, len(characters)
        return len(rows) - 1, len(rows[-1][0])

    @staticmethod
    def typed_position(rows, number, column, text):
        """Return the typed position of a place in a row: of the character or the break there."""
        characters, row_break = rows[number]
        if column < len(characters):
            return characters[column]
        return len(text) if row_break is None else row_break

    def position(self, operation, argument, model):
        """Return where the cursor goes for a click, Up or Down."""
        rows = self.rows(model.text)
        number, column = self.cursor_row_and_column(model)
        if operation == 'up':
            if number == 0:
                return 0
            column = min(column, len(rows[number - 1][0]))
            return self.typed_position(rows, number - 1, column, model.text)
        if operation == 'down':
            if number == len(rows) - 1:
                return len(model.text)
            column = min(column, len(rows[number + 1][0]))
            return self.typed_position(rows, number + 1, column, model.text)
        shown_row, x = argument
        # The padding above and below the rows shown counts as the first and the last shown
        shown_row = max(0, min(shown_row, self.visible_rows - 1))
        clicked = min(self.scroll + shown_row, len(rows) - 1)
        row_text = self.row_text(model.text, rows[clicked])
        left = -self.box._left_bearing(row_text)
        clicked_column = len(row_text)
        for index, advance in enumerate(self.box._character_advances(row_text)):
            if left + advance / 2 >= x - TEXT_BOX_PADDING:
                clicked_column = index
                break
            left += advance
        return self.typed_position(rows, clicked, clicked_column, model.text)

    def before_step(self, model):
        """Note the typed position the top row starts at, before the box may change its layout."""
        rows = self.rows(model.text)
        self.top_position = self.typed_position(rows, self.scroll, 0, model.text)
        self.shape = self.box_shape()

    def after_step(self, *, model, text_changed, operation, argument, uses_the_cursor):
        """Follow the view: a text that changed shows its end; the wheel scrolls within the text.

        The cursor is in view once it was used or the box was laid out again, and stays where it is
        while the wheel scrolls.
        """
        visible = self.visible_rows
        last_scroll = max(0, len(self.rows(model.text)) - visible)
        if text_changed:
            self.scroll = last_scroll
        if operation == 'wheel':
            self.scroll = max(0, min(self.scroll - LINES_PER_NOTCH * argument, last_scroll))
        # The width, height or font the box already had changes nothing
        is_laid_out_again = self.box_shape() != self.shape
        if is_laid_out_again:
            top_row, _ = self.row_and_column(text=model.text, typed_position=self.top_position)
            self.scroll = min(top_row, last_scroll)
        if model.text and (uses_the_cursor or is_laid_out_again):
            cursor_row, _ = self.cursor_row_and_column(model)
            if cursor_row - self.scroll >= visible:
                self.scroll = cursor_row - visible + 1
            elif cursor_row < self.scroll:
                self.scroll = cursor_row

    def columns_under_the_scrollbar(self, model):
        """Return the columns the scrollbar covers: 8 wide, 2 from the right edge, when shown."""
        if len(self.rows(model.text)) <= self.visible_rows:
            return set()
        return set(range(self.box.width - 10, self.box.width - 2))

    def highlighted_columns(self, model):
        """Return the pixel columns the selection fills on each shown row, from the top one."""
        selected = model.selected_range()
        shown_rows = self.rows(model.text)[self.scroll : self.scroll + self.visible_rows]
        return [
            set()
            if selected is None
            else self.columns_of_row(text=model.text, row=row, selected=selected)
            for row in shown_rows
        ]

    def columns_of_row(self, *, text, row, selected):
        """Return the columns one row fills: its selected characters' and its selected break's.

        Every column of a selected character's advance that is inside the box's border counts, so
        a character the edge cuts is highlighted up to the edge, and one wholly past it not at all.
        """
        characters, row_break = row
        row_text = self.row_text(text, row)
        low, high = selected
        advances = self.box._character_advances(row_text)
        places = list(zip(characters, advances, strict=True))
        if row_break is not None:
            places.append((row_break, self.box._character_advances(' ')[0]))
        columns = set()
        left = TEXT_BOX_PADDING - self.box._left_bearing(row_text)
        for position, advance in places:
            if low <= position < high:
                columns.update(range(left, left + advance))
            left += advance
        return columns & set(range(1, self.box.width - 1))


def _apply_to_the_model(*, model, operation, argument, where_the_cursor_goes):
    """Do what a text editor does for an operation.

    ``where_the_cursor_goes`` is the cursor position a click, Up or Down leads to, the oracle's
    answer.
    """
    editor_rules = {
        'type': lambda: model.replace_selection_with(argument),
        'return': lambda: model.replace_selection_with('\n'),
        'backspace': lambda: model.remove_selection_or(model.cursor - 1, model.cursor),
        'delete': lambda: model.remove_selection_or(model.cursor, model.cursor + 1),
        'left': lambda: model.move(model.cursor - 1),
        'right': lambda: model.move(model.cursor + 1),
        'shift_left': lambda: model.extend_to(model.cursor - 1),
        'shift_right': lambda: model.extend_to(model.cursor + 1),
        'select_all': model.select_all,
        'copy': lambda: model.copy_or_cut(cut=False),
        'cut': lambda: model.copy_or_cut(cut=True),
        'paste': model.paste,
        'copy_paste': lambda: (model.copy_or_cut(cut=False), model.paste()),
        'up': lambda: model.move(where_the_cursor_goes()),
        'down': lambda: model.move(where_the_cursor_goes()),
        'click': lambda: model.move(where_the_cursor_goes()),
        'set_text': lambda: model.set_text(argument),
        'set_cursor': lambda: model.set_cursor(argument),
        # How the text is shown changes nothing in it
        **dict.fromkeys(('wheel', 'width', 'height', 'font'), lambda: None),
    }
    editor_rules[operation]()


class _BoxOnTheStage(BaseModel):
    """The invariant's box, the running stage it is on, and the modifier keys the stage holds."""

    model_config = ConfigDict(frozen=True, extra='forbid', arbitrary_types_allowed=True)

    box: MultiLineTextBox
    stage: RunningWidgets
    # The patched keyboard read (hold_modifiers): its return_value is what is held
    held_modifiers: object


def _do_to_the_box(*, on_stage, operation, argument):
    """Do an operation to the box the way a user (on the running stage) or a program does."""
    box, stage, held_modifiers = on_stage.box, on_stage.stage, on_stage.held_modifiers
    keys = {
        'return': (pygame.K_RETURN, 0, ''),
        'backspace': (pygame.K_BACKSPACE, 0, ''),
        'delete': (pygame.K_DELETE, 0, ''),
        'left': (pygame.K_LEFT, 0, ''),
        'right': (pygame.K_RIGHT, 0, ''),
        'shift_left': (pygame.K_LEFT, pygame.KMOD_SHIFT, ''),
        'shift_right': (pygame.K_RIGHT, pygame.KMOD_SHIFT, ''),
        'select_all': (pygame.K_a, pygame.KMOD_CTRL, ''),
        'copy': (pygame.K_c, pygame.KMOD_CTRL, ''),
        'cut': (pygame.K_x, pygame.KMOD_CTRL, ''),
        'paste': (pygame.K_v, pygame.KMOD_CTRL, ''),
        'up': (pygame.K_UP, 0, ''),
        'down': (pygame.K_DOWN, 0, ''),
    }
    if operation == 'type':
        _press_on_the_stage(
            stage, held_modifiers, key=pygame.key.key_code(argument), unicode_char=argument
        )
    elif operation == 'copy_paste':
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_c, modifiers=pygame.KMOD_CTRL)
        _press_on_the_stage(stage, held_modifiers, key=pygame.K_v, modifiers=pygame.KMOD_CTRL)
    elif operation in keys:
        key, modifiers, unicode_char = keys[operation]
        _press_on_the_stage(
            stage, held_modifiers, key=key, modifiers=modifiers, unicode_char=unicode_char
        )
    elif operation == 'click':
        line_height = box._get_line_height()
        line, x = argument
        stage.click((x, 5 + line * line_height + 3))
    elif operation == 'set_text':
        box.text = argument
    elif operation == 'set_cursor':
        box.cursor_pos = argument
    else:
        _change_how_the_box_shows_its_text(
            stage=stage, box=box, operation=operation, argument=argument
        )


def _change_how_the_box_shows_its_text(*, stage, box, operation, argument):
    """Turn the wheel over the box on the stage, or give it a new width, height or font."""
    if operation == 'wheel':
        stage.turn_wheel(notches=argument, at=box.rect.center)
    elif operation == 'font':
        font_system, size = argument
        box.font = FontManager.get_font(font_system, {'font_size': size})
    elif operation == 'width':
        box.width = argument
    else:
        box.height = argument


def _draw_arguments(*, generator, operation, model, box, layout):
    """Draw an operation's argument (a character, a click's place, new text, a cursor position)."""
    choices = {'type': INVARIANT_ALPHABET, **CHANGING_ARGUMENTS}
    if operation in choices:
        return generator.choice(choices[operation])
    if operation == 'click':
        # Inside the box and left of a scrollbar (a click outside is another test's subject), on
        # any line shown and, now and then, on the padding below them
        shown_line = generator.randrange(0, box.visible_lines + 1)
        # The place along the line is drawn from the range the saved seeds were found with, so
        # they still do what they did, and spread over all the width a line can take
        places = min(box.width - 12, 200)
        reach = min(box.width, INVARIANT_WIDEST_LINE)
        if layout == CHANGING_LAYOUT:
            # Its scrollbar shows
            reach = box.width - 12
        return shown_line, generator.randrange(0, places) * reach // places
    if operation == 'set_text':
        return ''.join(
            generator.choice(INVARIANT_ALPHABET + '\n') for _ in range(generator.randrange(0, 40))
        )
    if operation == 'set_cursor':
        return generator.randrange(-3, len(model.text) + 6)
    return None


def _shown_row(box, shown_line):
    """Return the pixel row along the top of a shown line."""
    return 5 + shown_line * box._get_line_height()


def _drawn_columns(box, shown_line):
    """Return the columns inside the border whose pixel on the line's top row is the selection's."""
    row = _shown_row(box, shown_line)
    return {
        x
        for x in range(1, box.width - 1)
        if tuple(box.image.get_at((x, row)))[:3] == SELECTION_COLOR
    }


def _check_the_box_agrees_with_the_model(*, box, model, clipboard, oracle, where):
    """Assert the text, cursor, selection, clipboard and highlight all agree with the model."""
    assert box.text == model.text, where
    assert box.cursor_pos == model.cursor, where
    assert box._selected_range() == model.selected_range(), where
    assert (box.selection_start, box.selection_end) == (
        (None, None) if model.selection is None else model.selection
    ), where
    assert clipboard.text == model.clipboard, where
    assert 0 <= box.cursor_pos <= len(box.text), where

    box.cursor_visible = False
    box.update()
    assert box.image.get_size() == box.rect.size, where
    assert box.visible_lines == oracle.visible_rows, where
    assert box.scroll_offset == oracle.scroll, where
    assert box.wrapped_text.split('\n') == [
        oracle.row_text(model.text, row) for row in oracle.rows(model.text)
    ], where
    assert box._get_cursor_line_and_column_in_wrapped_text(
        box.cursor_pos
    ) == oracle.cursor_row_and_column(model), where

    # What is highlighted is exactly the selection that can be seen, to the pixel column: a
    # selection with nothing to see (a space the wrap dropped, letters past the box's edge) has
    # no highlight
    expected_columns = oracle.highlighted_columns(model)
    assert len(box._selection_highlight_rectangles()) == sum(map(bool, expected_columns)), where
    covered = oracle.columns_under_the_scrollbar(model)
    for shown_line, expected in enumerate(expected_columns):
        assert _drawn_columns(box, shown_line) - covered == expected - covered, where


def _uses_the_cursor(*, operation, argument, model):
    """Whether an operation about to be done brings the cursor into view in a text editor.

    Every one that types, deletes or moves the cursor, though nothing changes (Left at the start);
    not a copy, a cut or a paste of nothing, the same text assigned again, or the wheel.
    """
    takes_text = bool(model.text) and (
        model.selection is None or model.selected_range() is not None
    )
    sometimes = {
        **dict.fromkeys(('copy', *CHANGING_ARGUMENTS), False),
        'cut': takes_text,
        'paste': bool(model.clipboard),
        'copy_paste': bool(model.clipboard) or takes_text,
        'set_text': argument != model.text,
    }
    return sometimes.get(operation, True)


def _one_step(*, on_stage, model, oracle, generator, history):
    """Do one random operation to the box and the model."""
    box = on_stage.box
    operation = generator.choice(
        CHANGING_OPERATIONS if oracle.layout == CHANGING_LAYOUT else INVARIANT_OPERATIONS
    )
    if operation in {'type', 'return', 'paste', 'copy_paste'} and (
        len(model.text) + len(model.clipboard) > INVARIANT_LONGEST_TEXT
    ):
        operation = 'backspace'
    argument = _draw_arguments(
        generator=generator, operation=operation, model=model, box=box, layout=oracle.layout
    )
    history.append((operation, argument))
    text_before = model.text
    uses_the_cursor = _uses_the_cursor(operation=operation, argument=argument, model=model)
    oracle.before_step(model)
    _do_to_the_box(on_stage=on_stage, operation=operation, argument=argument)
    _apply_to_the_model(
        model=model,
        operation=operation,
        argument=argument,
        where_the_cursor_goes=functools.partial(oracle.position, operation, argument, model),
    )
    oracle.after_step(
        model=model,
        text_changed=model.text != text_before,
        operation=operation,
        argument=argument,
        uses_the_cursor=uses_the_cursor,
    )


def _run_the_invariant(*, seed, clipboard, layout, held_modifiers):
    """Do seeded random input to a box and a model of a text editor, checking after each step.

    The box is on a running stage: the player's keys, clicks and wheel turns are posted and
    delivered by the engine's frames; a program's changes (text, cursor, size, font) are made
    to the box between them.
    """
    generator = random.Random(seed)
    with running_widgets() as stage:
        if layout == 'scrolled':
            width, height = SCROLLED_BOX_WIDTH, SCROLLED_BOX_HEIGHT
        elif layout == CHANGING_LAYOUT:
            width, height = NARROW_WIDTH, CHANGING_BOX_HEIGHT
        else:
            width, height = NARROW_WIDTH, 1500
        box = MultiLineTextBox(x=0, y=0, width=width, height=height, groups=stage.groups)
        oracle = _LayoutOracle(box, layout=layout)
        stage.place(box)
        box.is_active = True
        on_stage = _BoxOnTheStage(box=box, stage=stage, held_modifiers=held_modifiers)
        model = _EditorModel()
        history = []
        try:
            for step in range(INVARIANT_STEPS):
                _one_step(
                    on_stage=on_stage,
                    model=model,
                    oracle=oracle,
                    generator=generator,
                    history=history,
                )
                _check_the_box_agrees_with_the_model(
                    box=box,
                    model=model,
                    clipboard=clipboard,
                    oracle=oracle,
                    where=f'{layout} box, seed {seed}, step {step}: {history[-6:]}',
                )
        finally:
            box.deactivate()


def _plant_an_edit_that_changes_nothing_keeping_the_selection(mocker):
    original = MultiLineTextBox._replace_range

    def replace_without_clearing_first(self, start, end, replacement):
        selection = (self.selection_start, self.selection_end)
        text_before = self.text
        original(self, start, end, replacement)
        if self.text == text_before:
            self.selection_start, self.selection_end = selection

    mocker.patch.object(MultiLineTextBox, '_replace_range', replace_without_clearing_first)


def _plant_in_the_highlight(change):
    """Return a planter that has ``change(box, rectangles)`` alter the highlight's rectangles."""

    def plant(mocker):
        original = MultiLineTextBox._selection_highlight_rectangles

        def changed(self, shaped_lines=None):
            return change(self, original(self, shaped_lines))

        mocker.patch.object(MultiLineTextBox, '_selection_highlight_rectangles', changed)

    return plant


def _without_the_first_visible_character(box, rectangles):
    return [
        pygame.Rect(rectangle.left + narrower, rectangle.y, rectangle.width - narrower, rectangle.h)
        for rectangle in rectangles
        for narrower in [min(rectangle.width, box._character_advances('a')[0])]
        if rectangle.width > narrower
    ]


def _one_character_too_long(box, rectangles):
    inside = pygame.Rect(1, 1, box.width - 2, box.height - 2)
    longer = box._character_advances('a')[0]
    return [
        pygame.Rect(rectangle.topleft, (rectangle.width + longer, rectangle.height)).clip(inside)
        for rectangle in rectangles
    ]


def _without_a_wrapped_lines_last_character(box, rectangles):
    """A highlight that goes on to the next line ends a character and a break early."""
    last = box._character_advances('a')[0] + box._character_advances(' ')[0]
    return [
        *(
            pygame.Rect(rectangle.topleft, (rectangle.width - last, rectangle.height))
            for rectangle in rectangles[:-1]
            if rectangle.width > last
        ),
        *rectangles[-1:],
    ]


def _without_the_last_column_at_the_edge(box, rectangles):
    """Only a highlight cut by the box's edge is short, by one pixel."""
    return [
        pygame.Rect(rectangle.topleft, (rectangle.width - 1, rectangle.height))
        if rectangle.right == box.width - 1
        else rectangle
        for rectangle in rectangles
    ]


def _with_a_line_that_has_nothing_selected(box, rectangles):
    line_height = box._get_line_height()
    highlighted = {rectangle.y for rectangle in rectangles}
    unselected = [
        TEXT_BOX_PADDING + line * line_height
        for line in range(len(box.wrapped_text.split('\n')))
        if TEXT_BOX_PADDING + line * line_height not in highlighted
    ]
    return [
        *rectangles,
        *(pygame.Rect(TEXT_BOX_PADDING, top, 4, line_height) for top in unselected[:1]),
    ]


def _plant_a_wheel_that_moves_the_cursor(mocker):
    original = MultiLineTextBox.on_mouse_wheel_event

    def turn(self, event, trigger=None):
        original(self, event, trigger)
        self.cursor_pos = self._map_wrapped_position_to_original(int(self.scroll_offset), 0)

    mocker.patch.object(MultiLineTextBox, 'on_mouse_wheel_event', turn)


def _plant_a_view_that_goes_back_to_the_cursor_at_every_frame(mocker):
    """What the box did before the wheel reached it."""
    original = MultiLineTextBox._keep_cursor_in_view

    def keep(self):
        self._cursor_is_to_be_shown = True
        original(self)

    mocker.patch.object(MultiLineTextBox, '_keep_cursor_in_view', keep)


def _plant_a_new_layout_with_the_old_wrapping(mocker):
    original = MultiLineTextBox._lay_out_again_if_changed

    def lay_out(self):
        wrapping = self._text, self._typed_positions
        original(self)
        self._text, self._typed_positions = wrapping

    mocker.patch.object(MultiLineTextBox, '_lay_out_again_if_changed', lay_out)


def _plant_a_layout_that_forgets(*, what):
    """Return a planter whose box does not see that its ``what`` changed."""

    def plant(mocker):
        original = MultiLineTextBox._lay_out_again_if_changed

        def lay_out(self):
            width, height, font = self._laid_out_for
            seen = {'width': width, 'height': height, 'font': font}
            now = {'width': self.width, 'height': self.height, 'font': self.font}
            if now != {**now, what: seen[what]}:
                self._laid_out_for = tuple({**seen, what: now[what]}.values())
            original(self)

        mocker.patch.object(MultiLineTextBox, '_lay_out_again_if_changed', lay_out)

    return plant


# Defects planted in the widget, each with the layout whose invariant must catch it
PLANTED_DEFECT_PLANTERS = {
    'selection_survives_edits': lambda mocker: mocker.patch.object(
        MultiLineTextBox, '_clear_selection'
    ),
    'selection_not_drawn': lambda mocker: mocker.patch.object(
        MultiLineTextBox, '_selection_highlight_rectangles', return_value=[]
    ),
    'selection_is_always_the_first_character': lambda mocker: mocker.patch.object(
        MultiLineTextBox, '_selected_range', side_effect=lambda: (0, 1)
    ),
    'an_emptied_selection_cuts_everything': lambda mocker: mocker.patch.object(
        MultiLineTextBox, '_selected_range', side_effect=lambda: (0, 0)
    ),
    'an_edit_that_changes_nothing_keeps_the_selection': (
        _plant_an_edit_that_changes_nothing_keeping_the_selection
    ),
    'a_visible_character_is_not_highlighted': _plant_in_the_highlight(
        _without_the_first_visible_character
    ),
    'the_highlight_is_one_character_too_long': _plant_in_the_highlight(_one_character_too_long),
    'a_wrapped_lines_last_character_is_not_highlighted': _plant_in_the_highlight(
        _without_a_wrapped_lines_last_character
    ),
    'a_highlight_cut_by_the_edge_is_a_pixel_short': _plant_in_the_highlight(
        _without_the_last_column_at_the_edge
    ),
    'a_line_with_nothing_selected_is_highlighted': _plant_in_the_highlight(
        _with_a_line_that_has_nothing_selected
    ),
    'the_wheel_does_nothing': lambda mocker: mocker.patch.object(
        MultiLineTextBox, 'on_mouse_wheel_event'
    ),
    'the_wheel_moves_the_cursor': _plant_a_wheel_that_moves_the_cursor,
    'the_view_goes_back_to_the_cursor_at_every_frame': (
        _plant_a_view_that_goes_back_to_the_cursor_at_every_frame
    ),
    'typing_leaves_the_cursor_out_of_view': lambda mocker: mocker.patch.object(
        MultiLineTextBox, '_keep_cursor_in_view'
    ),
    'a_new_layout_keeps_the_old_wrapping': _plant_a_new_layout_with_the_old_wrapping,
    'a_new_width_is_not_seen': _plant_a_layout_that_forgets(what='width'),
    'a_new_height_is_not_seen': _plant_a_layout_that_forgets(what='height'),
    'a_new_font_is_not_seen': _plant_a_layout_that_forgets(what='font'),
}
PLANTED_DEFECTS = [
    ('selection_survives_edits', 'wrapped'),
    ('selection_not_drawn', 'wrapped'),
    ('selection_is_always_the_first_character', 'wrapped'),
    ('an_emptied_selection_cuts_everything', 'wrapped'),
    ('an_edit_that_changes_nothing_keeps_the_selection', 'wrapped'),
    ('a_visible_character_is_not_highlighted', 'wrapped'),
    ('the_highlight_is_one_character_too_long', 'wrapped'),
    ('a_wrapped_lines_last_character_is_not_highlighted', 'wrapped'),
    ('a_highlight_cut_by_the_edge_is_a_pixel_short', 'wrapped'),
    ('a_line_with_nothing_selected_is_highlighted', 'wrapped'),
    ('the_wheel_does_nothing', CHANGING_LAYOUT),
    ('the_wheel_moves_the_cursor', CHANGING_LAYOUT),
    ('the_view_goes_back_to_the_cursor_at_every_frame', CHANGING_LAYOUT),
    ('typing_leaves_the_cursor_out_of_view', CHANGING_LAYOUT),
    ('a_new_layout_keeps_the_old_wrapping', CHANGING_LAYOUT),
    ('a_new_width_is_not_seen', CHANGING_LAYOUT),
    ('a_new_height_is_not_seen', CHANGING_LAYOUT),
    ('a_new_font_is_not_seen', CHANGING_LAYOUT),
]


def _drawn_lines(*, text, width):
    box = MultiLineTextBox(x=0, y=0, width=width, height=TEST_TEXTBOX_HEIGHT, text=text)
    return box.wrapped_text.split('\n')


class TestWrappingByItsProperties:
    """What any right wrap is like, checked without wrapping the text a second time."""

    @pytest.mark.parametrize('width', [20, NARROW_WIDTH, 300])
    def test_drawn_lines_fit_and_give_back_the_typed_text(self, width):
        """Lines fit unless one word, none ends early, and no word or typed newline is lost."""
        generator = random.Random(width)
        measuring_font = FontManager.get_font()
        available_width = width - 2 * TEXT_BOX_PADDING

        def fits(line):
            return measuring_font.get_rect(line).width <= available_width

        for _ in range(300):
            length = generator.randrange(0, 120)
            text = ''.join(generator.choices('abc  \n', weights=[6, 6, 6, 3, 3, 1], k=length))
            drawn_lines = _drawn_lines(text=text, width=width)

            assert all(fits(line) or ' ' not in line for line in drawn_lines), repr(text)
            for typed_line in text.split('\n'):
                # Each typed line is the next drawn line, and more until its words are all there
                own_lines = [drawn_lines.pop(0)]
                while ' '.join(own_lines).split() != typed_line.split():
                    assert drawn_lines, repr(text)
                    own_lines.append(drawn_lines.pop(0))
                assert len(own_lines) == 1 or all(line.split() for line in own_lines), repr(text)
                for line, following in itertools.pairwise(own_lines):
                    assert not fits(f'{line} {following.split()[0]}'), repr(text)
            assert drawn_lines == [], repr(text)


INVARIANT_TEST_NAME = 'multi_line_text_box_invariant'
# The seeds that once failed the invariant (glitchygames/testing/regressed_seeds.py)
SEED_FIXTURES = regressed_seeds.SeedFixtures(
    directory=Path(__file__).resolve().parent / 'fixtures' / 'regressed_seeds'
)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheBoxAgreesWithAPlainTextEditor:
    """Over seeded random input, the text, cursor, selection, clipboard and highlight agree.

    The tall box wraps; the short, wide one scrolls; the narrow, short one does both, and has the
    wheel turned over it and its width, height and font changed. Their drawn lines, clicks, Up and
    Down, scroll and highlighted columns are worked out by an oracle that never asks the widget. The
    saved seeds: bugs/2026-12-16-multi-line-text-box-loses-a-newline-after-a-dropped-space.md, and
    the third box's 1101, where this test took a font given again for a new one.
    """

    @pytest.mark.parametrize('layout', INVARIANT_LAYOUTS)
    @pytest.mark.parametrize('seed_case', SEED_FIXTURES.cases(test=INVARIANT_TEST_NAME))
    def test_after_every_step(
        self, seed_case, layout, request, in_process_clipboard, held_modifiers
    ):
        """A fresh seed each run, then every seed that once failed (a failure reports its seed)."""
        seed = SEED_FIXTURES.resolve(seed_case, node=request.node, test=INVARIANT_TEST_NAME)

        _run_the_invariant(
            seed=seed,
            clipboard=in_process_clipboard,
            layout=layout,
            held_modifiers=held_modifiers,
        )

    @pytest.mark.parametrize(
        'seed_case', SEED_FIXTURES.cases(test=INVARIANT_TEST_NAME, vector=CHANGING_LAYOUT)
    )
    def test_after_every_step_of_a_box_that_changes(
        self, seed_case, request, in_process_clipboard, held_modifiers
    ):
        """The wheel, a new width, height and font among the steps; its seeds are its own."""
        seed = SEED_FIXTURES.resolve(
            seed_case, node=request.node, test=INVARIANT_TEST_NAME, vector=CHANGING_LAYOUT
        )

        _run_the_invariant(
            seed=seed,
            clipboard=in_process_clipboard,
            layout=CHANGING_LAYOUT,
            held_modifiers=held_modifiers,
        )

    @pytest.mark.parametrize('layout', [*INVARIANT_LAYOUTS, CHANGING_LAYOUT])
    @pytest.mark.parametrize('seed', range(20))
    def test_after_every_step_for_fixed_seeds(
        self, seed, layout, in_process_clipboard, held_modifiers
    ):
        _run_the_invariant(
            seed=seed,
            clipboard=in_process_clipboard,
            layout=layout,
            held_modifiers=held_modifiers,
        )

    @pytest.mark.parametrize(('defect', 'layout'), PLANTED_DEFECTS)
    def test_the_invariant_fails_when_a_defect_is_planted(
        self, defect, layout, mocker, in_process_clipboard, held_modifiers
    ):
        """A planted defect is found: a pass here would otherwise mean nothing was measured."""
        PLANTED_DEFECT_PLANTERS[defect](mocker)

        # The saved seeds too: few others select a word that reaches the box's edge
        saved_seeds = SEED_FIXTURES.saved(test=INVARIANT_TEST_NAME)

        def run_fixed_seeds():
            for seed in [*range(20), *saved_seeds]:
                _run_the_invariant(
                    seed=seed,
                    clipboard=in_process_clipboard,
                    layout=layout,
                    held_modifiers=held_modifiers,
                )

        with pytest.raises(AssertionError) as raised:
            run_fixed_seeds()
        # The invariant found it: not a frame whose posted input went undelivered
        assert not isinstance(raised.value, UndeliveredInputError)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAScrollbarDraggedOutOfTheBox:
    """The thumb dragged to the top, in the box or above it, scrolls to the top of the text.

    bugs/2026-12-18-a-widget-stops-hearing-the-pointer-once-it-leaves.md: the box got no motion
    once the pointer was outside it, so dragged above the box the thumb stopped where the pointer
    left the box. The thumb now follows the drag, which the scene hands to the box wherever the
    pointer is.
    """

    @pytest.mark.parametrize(
        'rows_above_the_box',
        [
            pytest.param(-1, id='the top row of the box'),
            pytest.param(20, id='above the box'),
        ],
    )
    def test_the_thumb_dragged_to_the_top_scrolls_to_the_top(self, rows_above_the_box):
        with running_widgets(scene_class=WidgetsGame) as stage:
            scene = stage.scene
            assert isinstance(scene, WidgetsGame)
            notes = scene.notes
            stage.run_frame()
            thumb = scrollbar_thumb_center(notes)
            stage.mouse_down(thumb)
            assert notes.scrollbar.is_dragging
            # The box opens scrolled to its last line
            assert notes.scroll_offset > 0

            # Above the box the pointer is over the backdrop
            above = (thumb[0], notes.rect.top - rows_above_the_box)
            stage.move_mouse(above, buttons=(1, 0, 0))

            assert notes.scroll_offset == 0
            stage.mouse_up(above)


@pytest.mark.draws_frames
@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAScrollbarLetGoOfOutsideTheBox:
    """The thumb dragged out of the box and let go of there stops dragging (pointer capture).

    bugs/2026-12-16-a-widget-pressed-and-let-go-elsewhere-stays-dragging.md: it went on dragging,
    and a later move over the box scrolled it.
    """

    @pytest.mark.parametrize('let_go_over', ['an empty place', 'the slider'])
    def test_a_later_move_over_the_box_scrolls_nothing(self, let_go_over, mocker):
        with running_widgets(scene_class=WidgetsGame) as stage:
            scene = stage.scene
            assert isinstance(scene, WidgetsGame)
            notes = scene.notes
            stage.run_frame()
            assert notes.scrollbar.is_visible
            thumb = scrollbar_thumb_center(notes)
            stage.mouse_down(thumb)
            assert notes.scrollbar.is_dragging
            offset = notes.scroll_offset

            stage.mouse_up(
                EMPTY_PLACE if let_go_over == 'an empty place' else scene.slider.rect.center
            )
            moved = mocker.spy(notes, 'on_mouse_motion_event')
            stage.move_mouse((thumb[0], notes.rect.top + 2))

            assert moved.call_count == 1

            assert notes.scrollbar.is_dragging is False
            assert notes.scroll_offset == offset > 0
