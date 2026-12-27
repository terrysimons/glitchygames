"""Test suite for input-related UI components.

This module tests InputBox functionality including typing, submission, cancellation, focus
and drawing, with the real default font on real surfaces.
"""

import contextlib

import numpy as np
import pygame
import pytest

from glitchygames.events import KeyEvent, MouseButtonEvent
from glitchygames.sprites import Sprite
from glitchygames.ui import InputBox
from tests.ui.key_repeat_support import (
    BUSY_GAME,
    QUIET_GAME,
    watch_game_input,
)
from tests.ui.running_widgets_support import focused_input_box, hold_modifiers, running_widgets

# Test constants to avoid magic values
TEST_INPUT_X_POS = 10
TEST_INPUT_Y_POS = 20
TEST_INPUT_WIDTH = 200
TEST_INPUT_HEIGHT = 30
INPUT_BOX_COLOR = (233, 248, 215)
BACKGROUND_COLOR = (0, 0, 0)
KEY_REPEAT_DELAY_MILLISECONDS = 200


@pytest.fixture
def input_box():
    """A real InputBox on the real display.

    Returns:
        InputBox: The input box.

    """
    box = InputBox(
        x=TEST_INPUT_X_POS,
        y=TEST_INPUT_Y_POS,
        width=TEST_INPUT_WIDTH,
        height=TEST_INPUT_HEIGHT,
        name='TestInputBox',
    )
    return box


def _surface_in_cocoa_format(size):
    """A surface in the format a plain pygame.Surface takes on cocoa: alpha mask, no SRCALPHA.

    Alpha-blending text onto such a surface leaves alpha 0, which the window shows as black
    (glitchygames/opacity.py). Built explicitly, so the rule is tested on the dummy driver too.

    Returns:
        pygame.Surface: The surface.

    """
    return pygame.Surface(size, depth=32, masks=(0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000))


@pytest.fixture
def key_repeat_off():
    """Turn key repeat off for the test and restore the previous setting after it.

    Yields:
        None

    """
    previous_delay, previous_interval = pygame.key.get_repeat()
    pygame.key.set_repeat()
    yield
    pygame.key.set_repeat(previous_delay, previous_interval)


def _key_down(key, *, unicode='', mod=pygame.KMOD_NONE):
    """Build a key down event.

    Returns:
        HashableEvent: The event.

    """
    return KeyEvent(pygame.KEYDOWN, key=key, mod=mod, unicode=unicode)


def _type_text(stage, box, text):
    """Type each character of a text into the focused input box on a running stage.

    The box's text growing by each character shows each key reached it.
    """
    for character in text:
        text_before = box.text
        stage.type_key(ord(character.lower()), unicode=character)
        assert box.text == text_before + character


def _interior_text_pixel_count(box):
    """Count the non-background pixels inside the input box's border.

    Returns:
        int: The number of pixels drawn inside the border.

    """
    rgb_pixels = pygame.surfarray.array3d(box.image)
    interior = rgb_pixels[1:-1, 1:-1]
    return int((interior != BACKGROUND_COLOR).any(axis=2).sum())


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxFunctionality:
    """Test InputBox functionality."""

    def test_inputbox_initialization(self, input_box):
        """Test InputBox initialization."""
        assert input_box.rect.x == TEST_INPUT_X_POS
        assert input_box.rect.y == TEST_INPUT_Y_POS
        assert input_box.rect.width == TEST_INPUT_WIDTH
        assert input_box.rect.height == TEST_INPUT_HEIGHT
        assert input_box.name == 'TestInputBox'
        assert not input_box.text
        assert input_box.is_active is False
        assert input_box.color == INPUT_BOX_COLOR
        assert input_box.image.get_size() == (TEST_INPUT_WIDTH, TEST_INPUT_HEIGHT)
        assert input_box.dirty == 2

    @pytest.mark.draws_frames
    def test_inputbox_text_input(self):
        """Typing into an active input box appends the characters and draws them."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            stage.run_frame()
            assert _interior_text_pixel_count(input_box) == 0

            _type_text(stage, input_box, 'hello')

            assert input_box.text == 'hello'
            assert _interior_text_pixel_count(input_box) > 0

    def test_inputbox_ignores_typing_while_inactive(self, input_box):
        """Keys typed while the box is inactive are dropped.

        Called by hand: the engine never delivers a key to a box without the focus (a scene
        hands keys only to its focused sprites). The handler's own contract.
        """
        for character in 'hello':
            input_box.on_key_down_event(_key_down(ord(character), unicode=character))

        assert not input_box.text

    @pytest.mark.draws_frames
    def test_inputbox_enter_key_submission(self):
        """Return calls on_confirm with the key event and the box, and adds no text."""
        confirmations = []
        with focused_input_box(
            name='TestInputBox', on_confirm=lambda event, box: confirmations.append((event, box))
        ) as (stage, input_box):
            input_box.text = 'sprite.toml'

            stage.type_key(pygame.K_RETURN, unicode='\r')

            # Once, with the box and the engine's own event for the key
            assert [(event.type, event.key, box) for event, box in confirmations] == [
                (pygame.KEYDOWN, pygame.K_RETURN, input_box)
            ]
            assert input_box.text == 'sprite.toml'

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('key_repeat_off')
    def test_inputbox_escape_key_cancellation(self, mocker):
        """Releasing Escape deactivates the box and stops it redrawing.

        The scene hands the box the release of the press it took (key capture).
        """
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            released = mocker.spy(input_box, 'on_key_up_event')

            stage.key_down(pygame.K_ESCAPE, unicode='\x1b')
            # The press alone keeps the focus: the release takes it
            assert input_box.is_active is True

            stage.key_up(pygame.K_ESCAPE, unicode='\x1b')

            assert released.call_count == 1
            assert input_box.is_active is False
            assert input_box.dirty == 0

    def test_inputbox_focus_handling(self, input_box):
        """A mouse up activates the box; deactivate clears it.

        Called by hand: no dispatcher calls ``on_mouse_up_event``; only the box's owner does.
        The handler's own contract.
        """
        input_box.on_mouse_up_event(
            MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=input_box.rect.center, button=1)
        )
        assert input_box.is_active is True
        assert input_box.dirty == 2

        input_box.deactivate()
        assert input_box.is_active is False
        assert input_box.dirty == 0

    @pytest.mark.draws_frames
    def test_inputbox_shift_semicolon_types_a_colon(self, mocker):
        """Shift+; types a colon even when the event carries no unicode text."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            hold_modifiers(mocker, modifiers=pygame.KMOD_LSHIFT)

            stage.type_key(pygame.K_SEMICOLON, modifiers=pygame.KMOD_LSHIFT)

            assert input_box.text == ':'

    @pytest.mark.draws_frames
    def test_inputbox_key_without_text_adds_nothing(self, mocker):
        """A key with no unicode text (an arrow) leaves the text unchanged."""
        with focused_input_box(name='TestInputBox', text='abc') as (stage, input_box):
            typed = mocker.spy(input_box, 'on_key_down_event')

            stage.type_key(pygame.K_LEFT)

            assert typed.call_count == 1
            assert input_box.text == 'abc'

    def test_inputbox_initial_text_is_drawn(self):
        """Text given to the constructor is drawn by the first update."""
        box = InputBox(
            x=TEST_INPUT_X_POS,
            y=TEST_INPUT_Y_POS,
            width=TEST_INPUT_WIDTH,
            height=TEST_INPUT_HEIGHT,
            text='name',
            name='TestInputBox',
        )

        box.update()

        assert box.text == 'name'
        assert _interior_text_pixel_count(box) > 0

    def test_inputbox_with_a_parent_sits_at_its_own_position(self):
        """A parent elsewhere on screen moves the box nowhere (BUGS.md #165: no parent offset)."""
        parent = Sprite(x=300, y=200, width=400, height=300)

        box = InputBox(
            x=TEST_INPUT_X_POS,
            y=TEST_INPUT_Y_POS,
            width=TEST_INPUT_WIDTH,
            height=TEST_INPUT_HEIGHT,
            name='ParentedInputBox',
            parent=parent,
        )

        assert box.rect == pygame.Rect(
            TEST_INPUT_X_POS, TEST_INPUT_Y_POS, TEST_INPUT_WIDTH, TEST_INPUT_HEIGHT
        )
        assert box.parent is parent

    @pytest.mark.draws_frames
    def test_inputbox_has_no_length_limit(self):
        """The box keeps every character typed (it has no maximum length)."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            long_text = 'x' * 100

            _type_text(stage, input_box, long_text)

            assert input_box.text == long_text

    @pytest.mark.draws_frames
    def test_inputbox_clear_functionality(self, mocker):
        """Backspace removes the last character, and does nothing on an empty box."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            _type_text(stage, input_box, 'ab')

            stage.type_key(pygame.K_BACKSPACE, unicode='\b')
            assert input_box.text == 'a'

            stage.type_key(pygame.K_BACKSPACE, unicode='\b')
            typed = mocker.spy(input_box, 'on_key_down_event')
            stage.type_key(pygame.K_BACKSPACE, unicode='\b')
            # The second Backspace emptied the box; the third reached it and did nothing
            assert (typed.call_count, input_box.text) == (1, '')

            stage.run_frame()
            assert _interior_text_pixel_count(input_box) == 0


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxDrawing:
    """InputBox.update() on its real image."""

    def test_update_draws_the_border_on_a_black_background(self, input_box):
        input_box.update()

        rgb_pixels = pygame.surfarray.array3d(input_box.image)
        assert tuple(rgb_pixels[0, 0]) == INPUT_BOX_COLOR
        assert tuple(rgb_pixels[TEST_INPUT_WIDTH - 1, TEST_INPUT_HEIGHT - 1]) == INPUT_BOX_COLOR
        assert tuple(rgb_pixels[TEST_INPUT_WIDTH // 2, TEST_INPUT_HEIGHT // 2]) == BACKGROUND_COLOR

    def test_active_box_draws_its_cursor_in_the_second_half_of_each_second(self, input_box, mocker):
        """The cursor is drawn in the box colour only while frame clock % 1 > 0.5."""
        input_box.activate()
        clock = mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.25)
        input_box.update()
        without_cursor = pygame.surfarray.array3d(input_box.image)

        clock.return_value = 0.75
        input_box.update()
        with_cursor = pygame.surfarray.array3d(input_box.image)

        changed = (with_cursor != without_cursor).any(axis=2)
        assert changed.any()
        assert (with_cursor[changed] == INPUT_BOX_COLOR).all()
        # The cursor is 3 px wide
        assert np.flatnonzero(changed.any(axis=1)).size == input_box.cursor.width

    def test_the_image_stays_opaque_under_its_text_in_the_cocoa_format(self, input_box):
        """The text is blended onto the image, which is then opaque: no black hole on cocoa."""
        input_box.image = _surface_in_cocoa_format((TEST_INPUT_WIDTH, TEST_INPUT_HEIGHT))
        input_box.text = 'hello'
        input_box.render()

        input_box.update()

        assert (pygame.surfarray.array_alpha(input_box.image) == 255).all()
        assert _interior_text_pixel_count(input_box) > 0

    def test_inactive_box_draws_no_cursor(self, input_box, mocker):
        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.75)

        input_box.update()

        assert _interior_text_pixel_count(input_box) == 0


def _box_showing(text, *, width=TEST_INPUT_WIDTH):
    """An inactive InputBox holding the text, drawn once.

    Returns:
        InputBox: The box, after one update.

    """
    box = InputBox(
        x=TEST_INPUT_X_POS,
        y=TEST_INPUT_Y_POS,
        width=width,
        height=TEST_INPUT_HEIGHT,
        text=text,
        name='ScrollingInputBox',
    )
    box.update()
    return box


def _ink_columns(box):
    """The columns inside the border where the box draws anything but its background.

    Returns:
        numpy.ndarray: The column numbers, ascending.

    """
    rgb_pixels = pygame.surfarray.array3d(box.image)
    interior = rgb_pixels[1:-1, 1:-1]
    return np.flatnonzero((interior != BACKGROUND_COLOR).any(axis=2).any(axis=1)) + 1


LONG_TEXT = 'a_very_long_sprite_file_name_' * 4 + 'END.toml'
# The text starts this far inside the box (INPUT_BOX_TEXT_MARGIN)
TEXT_MARGIN = 4


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxLongText:
    """Text wider than the box scrolls so its end (and the cursor) stay inside the box."""

    def test_long_text_ends_inside_the_border(self):
        """The last letter is drawn clear of the right border, not cut off at it."""
        narrow_box = _box_showing(LONG_TEXT)

        assert _ink_columns(narrow_box).max() < TEST_INPUT_WIDTH - 1 - TEXT_MARGIN + 1

    def test_the_visible_text_is_the_end_of_the_typed_text(self):
        """The columns shown are the last columns of the same text drawn in a box wide enough."""
        narrow_box = _box_showing(LONG_TEXT)
        wide_box = _box_showing(LONG_TEXT, width=2000)

        narrow_columns = _ink_columns(narrow_box)
        wide_last_column = _ink_columns(wide_box).max()
        shown_width = narrow_columns.max() - TEXT_MARGIN + 1
        narrow_pixels = pygame.surfarray.array3d(narrow_box.image)
        wide_pixels = pygame.surfarray.array3d(wide_box.image)

        shown = narrow_pixels[TEXT_MARGIN : narrow_columns.max() + 1]
        expected = wide_pixels[wide_last_column - shown_width + 1 : wide_last_column + 1]
        assert (shown == expected).all()

    def test_scrolled_text_is_clipped_at_the_text_margin(self):
        """Guards the blit's `area=` clip, not the original bug (that never drew left of 4 px).

        Scrolling without the clip would draw the hidden left part of the text over the left
        margin and the border; this fails if the clip is removed.
        """
        narrow_box = _box_showing(LONG_TEXT)

        assert _ink_columns(narrow_box).min() >= TEXT_MARGIN

    def test_the_cursor_stays_inside_the_box_beside_the_end_of_the_text(self, mocker):
        """With long text the blinking cursor is drawn in the box, right of the last letter."""
        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.25)
        narrow_box = _box_showing(LONG_TEXT)
        narrow_box.activate()
        text_columns = _ink_columns(narrow_box)
        before = pygame.surfarray.array3d(narrow_box.image)

        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.75)
        narrow_box.update()
        after = pygame.surfarray.array3d(narrow_box.image)

        changed_columns = np.flatnonzero((after != before).any(axis=2).any(axis=1))
        assert changed_columns.size == narrow_box.cursor.width
        assert changed_columns.min() > text_columns.max()
        assert changed_columns.max() < TEST_INPUT_WIDTH - 1

    @pytest.mark.draws_frames
    def test_typing_past_the_edge_keeps_showing_the_end(self):
        """Each letter typed on a full box is visible: the box shows the new end."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            _type_text(stage, input_box, LONG_TEXT)
            before = pygame.surfarray.array3d(input_box.image)

            _type_text(stage, input_box, 'Z')
            after = pygame.surfarray.array3d(input_box.image)

            assert (after != before).any()
            assert _ink_columns(input_box).max() < TEST_INPUT_WIDTH - 1

    @pytest.mark.draws_frames
    def test_deleting_scrolls_back_to_the_start_of_short_text(self):
        """Backspacing a long text down to a short one draws it from the margin, as ever."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            _type_text(stage, input_box, LONG_TEXT)
            for _ in LONG_TEXT[3:]:
                stage.type_key(pygame.K_BACKSPACE, unicode='\b')
            assert input_box.text == LONG_TEXT[:3]
            short_box = _box_showing(LONG_TEXT[:3])

            assert (
                pygame.surfarray.array3d(input_box.image)
                == pygame.surfarray.array3d(short_box.image)
            ).all()

    def test_text_that_fits_is_drawn_from_the_margin_unchanged(self):
        """Short text starts at the margin: the same pixels the box drew before it scrolled."""
        short_box = _box_showing('hello')

        assert _ink_columns(short_box).min() >= TEXT_MARGIN
        assert _ink_columns(short_box).min() <= TEXT_MARGIN + 2
        reference = pygame.Surface(short_box.image.get_size())
        reference.fill(BACKGROUND_COLOR)
        reference.blit(
            short_box.text_image,
            (TEXT_MARGIN, (TEST_INPUT_HEIGHT - short_box.font.get_height()) // 2),
        )
        pygame.draw.rect(reference, INPUT_BOX_COLOR, (0, 0, TEST_INPUT_WIDTH, TEST_INPUT_HEIGHT), 1)
        assert (
            pygame.surfarray.array3d(short_box.image) == pygame.surfarray.array3d(reference)
        ).all()


def _drawn_as_before_scrolling(box):
    """What the box drew before it scrolled: the text from the margin, border, then the cursor.

    Returns:
        numpy.ndarray: The box's RGB pixels, indexed [x][y][channel].

    """
    reference = pygame.Surface(box.image.get_size())
    reference.fill(BACKGROUND_COLOR)
    text_top = (box.rect.height - box.font.get_height()) // 2
    reference.blit(box.text_image, (TEXT_MARGIN, text_top))
    pygame.draw.rect(reference, box.color, (0, 0, box.rect.width, box.rect.height), 1)
    if box.is_active:
        cursor = pygame.Rect(
            TEXT_MARGIN + box.text_image.get_width(), 0, 3, box.text_image.get_height()
        )
        cursor.centery = text_top + box.text_image.get_height() // 2
        pygame.draw.rect(reference, box.color, cursor)
    return pygame.surfarray.array3d(reference)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxFitBoundary:
    """Text that fits the box is drawn pixel-identically to before scrolling existed."""

    @pytest.mark.parametrize('active', [False, True])
    @pytest.mark.parametrize('pixels_over', [-1, 0])
    def test_text_that_fits_is_unchanged(self, pixels_over, active, mocker):
        """Text 1 px short of the visible width, and exactly its width, do not scroll."""
        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.75)
        text_width = _box_showing('hello').text_image.get_width()
        box_width = text_width + 2 * TEXT_MARGIN - pixels_over
        box = _box_showing('hello', width=box_width)
        if active:
            box.activate()
            box.update()

        assert (pygame.surfarray.array3d(box.image) == _drawn_as_before_scrolling(box)).all()

    def test_text_one_pixel_too_wide_scrolls_by_one_pixel(self):
        """One pixel over the visible width hides exactly one pixel column at the left."""
        text_width = _box_showing('hello').text_image.get_width()
        box = _box_showing('hello', width=text_width + 2 * TEXT_MARGIN - 1)

        unscrolled = _drawn_as_before_scrolling(box)
        shown = pygame.surfarray.array3d(box.image)
        visible_width = text_width - 1
        assert (
            shown[TEXT_MARGIN : TEXT_MARGIN + visible_width]
            == unscrolled[TEXT_MARGIN + 1 : TEXT_MARGIN + 1 + visible_width]
        ).all()


class TestInputBoxTextChanges:
    """The drawn text follows the text attribute, however it is set."""

    def test_clearing_the_text_clears_the_drawn_text(self, input_box):
        """Setting the text to '' (the delete-animation dialog does) draws an empty box."""
        input_box.text = 'something typed'
        input_box.update()
        assert _interior_text_pixel_count(input_box) > 0

        input_box.text = ''
        input_box.update()

        assert _interior_text_pixel_count(input_box) == 0

    def test_assigning_text_draws_the_new_text(self, input_box):
        input_box.text = 'abc'
        input_box.update()
        short_drawing = pygame.surfarray.array3d(input_box.image)

        input_box.text = 'abcdef'
        input_box.update()

        assert (pygame.surfarray.array3d(input_box.image) != short_drawing).any()


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestInputBoxKeyHandling:
    """InputBox key events while active and inactive."""

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('key_repeat_off')
    def test_key_up_while_inactive_changes_nothing(self, mocker):
        """A key release while the box is inactive turns no key repeat on and leaves it inactive.

        The box took Tab's press while it had the focus, then lost the focus with Tab held (its
        owner's call; a click elsewhere does the same). Key capture still hands it the release.
        """
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            released = mocker.spy(input_box, 'on_key_up_event')
            stage.key_down(pygame.K_TAB, unicode='\t')
            assert input_box.is_active is True
            input_box.deactivate()

            stage.key_up(pygame.K_TAB, unicode='\t')

            assert released.call_count == 1
            assert pygame.key.get_repeat() == (0, 0)
            assert input_box.is_active is False

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('key_repeat_off')
    def test_key_up_of_an_ordinary_key_keeps_the_box_active(self, mocker):
        """The release of an ordinary key keeps the box active, with its key repeat on."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            released = mocker.spy(input_box, 'on_key_up_event')

            stage.type_key(pygame.K_a, unicode='a')

            assert released.call_count == 1
            assert pygame.key.get_repeat()[0] == KEY_REPEAT_DELAY_MILLISECONDS
            assert input_box.is_active is True

    @pytest.mark.draws_frames
    @pytest.mark.usefixtures('key_repeat_off')
    def test_key_up_of_tab_deactivates_the_box(self, mocker):
        """The release of Tab deactivates the box."""
        with focused_input_box(name='TestInputBox') as (stage, input_box):
            released = mocker.spy(input_box, 'on_key_up_event')

            stage.key_down(pygame.K_TAB, unicode='\t')
            # The press alone keeps the focus: the release takes it
            assert input_box.is_active is True

            stage.key_up(pygame.K_TAB, unicode='\t')

            assert released.call_count == 1
            assert input_box.is_active is False

    @pytest.mark.draws_frames
    def test_return_without_on_confirm_does_nothing(self, mocker):
        """Return calls on_confirm; a box without one keeps its text."""
        with focused_input_box(name='TestInputBox', text='sprite.toml') as (stage, input_box):
            typed = mocker.spy(input_box, 'on_key_down_event')

            stage.type_key(pygame.K_RETURN, unicode='\r')

            assert typed.call_count == 1
            assert input_box.text == 'sprite.toml'
            assert input_box.is_active is True


@pytest.fixture(params=[QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
def game_input(request, mocker):
    """The process in the state a game had before the box took the focus.

    Yields:
        GameInputWatch: The watch on key repeat and text input.

    """
    yield from watch_game_input(mocker=mocker, scenario=request.param)


@pytest.fixture(params=[QUIET_GAME, BUSY_GAME], ids=['quiet-game', 'busy-game'])
def game_scenario(request):
    """What a game sets in its own setup, before the box takes the focus.

    Returns:
        GameInputScenario: The game's key repeat and text input.

    """
    return request.param


@contextlib.contextmanager
def _focused_box_in_a_game_with(*, scenario, mocker):
    """Run an InputBox on the stage and give it the focus after the game set its own settings.

    The settings are put in place in the running game, as a game's setup does: the engine's start
    sets SDL's text input itself, so settings made before it are not the ones the game had when
    the box took the focus.

    Yields:
        tuple: The running stage, the box and the watch on the game's settings.

    """
    with running_widgets() as stage:
        input_box = stage.place(
            InputBox(
                x=TEST_INPUT_X_POS,
                y=TEST_INPUT_Y_POS,
                width=TEST_INPUT_WIDTH,
                height=TEST_INPUT_HEIGHT,
                name='TestInputBox',
                groups=stage.groups,
            )
        )
        with contextlib.contextmanager(watch_game_input)(
            mocker=mocker, scenario=scenario
        ) as game_input:
            input_box.activate()
            yield stage, input_box, game_input


class TestInputBoxHandsBackTheGamesInputSettings:
    """After the box loses the focus, key repeat and text input are what the game had."""

    @pytest.mark.draws_frames
    def test_deactivate_after_a_key_was_let_go(self, game_scenario, mocker):
        """Deactivated after a key was let go, the box gives back the game's settings."""
        with _focused_box_in_a_game_with(scenario=game_scenario, mocker=mocker) as (
            stage,
            input_box,
            game_input,
        ):
            released = mocker.spy(input_box, 'on_key_up_event')
            stage.type_key(pygame.K_a, unicode='a')
            assert released.call_count == 1

            input_box.deactivate()

            assert input_box.is_active is False
            assert game_input.current_scenario() == game_input.scenario

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('key', 'unicode'), [(pygame.K_TAB, '\t'), (pygame.K_ESCAPE, '\x1b')], ids=['tab', 'escape']
    )
    def test_key_up_that_deactivates_the_box(self, game_scenario, key, unicode, mocker):
        """A release that deactivates the box gives back the game's settings."""
        with _focused_box_in_a_game_with(scenario=game_scenario, mocker=mocker) as (
            stage,
            input_box,
            game_input,
        ):
            released = mocker.spy(input_box, 'on_key_up_event')

            stage.key_down(key, unicode=unicode)
            # The press alone keeps the focus: the release takes it
            assert input_box.is_active is True

            stage.key_up(key, unicode=unicode)

            assert released.call_count == 1
            assert input_box.is_active is False
            assert game_input.current_scenario() == game_input.scenario

    def test_gaining_the_focus_twice_still_gives_back_the_games_settings(
        self, input_box, game_input
    ):
        input_box.activate()
        input_box.activate()

        assert pygame.key.get_repeat() == (KEY_REPEAT_DELAY_MILLISECONDS,) * 2
        input_box.deactivate()

        assert game_input.current_scenario() == game_input.scenario

    def test_the_scene_unfocusing_the_box_gives_back_the_games_settings(
        self, input_box, game_input
    ):
        input_box.activate()
        # What Scene._unfocus_sprites does: is_active first, then on_focus_lost
        input_box.is_active = False
        input_box.on_focus_lost()

        assert game_input.current_scenario() == game_input.scenario

    def test_deactivating_a_box_that_never_had_the_focus_changes_nothing(
        self, input_box, game_input
    ):
        input_box.deactivate()

        assert game_input.current_scenario() == game_input.scenario


def _stage_input_box(stage):
    """Place an InputBox straight on the running stage, with no owner.

    Returns:
        InputBox: The box.
    """
    return stage.place(
        InputBox(
            x=TEST_INPUT_X_POS,
            y=TEST_INPUT_Y_POS,
            width=TEST_INPUT_WIDTH,
            height=TEST_INPUT_HEIGHT,
            name='Bare box',
            groups=stage.groups,
        )
    )


class TestABareInputBoxOnAPlainScene:
    """An InputBox placed straight on a plain Scene, with no owner forwarding input to it.

    It takes the focus from its own click (the scene's pointer capture hands it the release) and
    lets go of it on a Tab or Escape release (the scene's key capture hands it the release of a
    key it took); bugs/2026-12-18-a-bare-input-box-takes-no-click-and-no-key-release.md. These
    drive the box as a player does, through the engine's own dispatch.
    """

    @pytest.mark.draws_frames
    def test_a_click_on_the_box_lets_the_player_type_into_it(self):
        """The player clicks the box and types: the text appears in it."""
        with running_widgets() as stage:
            box = _stage_input_box(stage)
            # The click lands on the box, and nothing else holds the focus
            assert box in stage.scene.sprites_at_position(pos=box.rect.center)
            assert box.is_active is False

            stage.click(box.rect.center)
            stage.type_text('hi')

            assert box.is_active is True
            assert box.text == 'hi'

    @pytest.mark.draws_frames
    def test_a_press_on_the_box_let_go_of_elsewhere_gives_it_no_focus(self, mocker):
        """Pressed on the box and let go of beside it: not a click, so the box stays unfocused."""
        with running_widgets() as stage:
            box = _stage_input_box(stage)
            released = mocker.spy(box, 'on_left_mouse_button_up_event')

            stage.mouse_down(box.rect.center)
            stage.mouse_up((700, 400))

            # The box got the release of its own press (pointer capture), away from it
            assert released.call_count == 1
            assert box.is_active is False

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('key', [pygame.K_TAB, pygame.K_ESCAPE], ids=['tab', 'escape'])
    def test_tab_or_escape_takes_the_focus_from_the_box(self, key):
        """The box has the focus; the player presses and lets go of Tab or Escape: it lets go."""
        with running_widgets() as stage:
            box = _stage_input_box(stage)
            # Given the focus as a game gives it (activate is no input handler): the scene then
            # hands the box the keys, as a typed letter shows
            box.activate()
            stage.type_text('a')
            assert box.text == 'a'
            assert box.is_active is True

            stage.key_down(key, unicode='')
            # The press alone keeps the focus: the release takes it
            assert box.is_active is True
            stage.key_up(key, unicode='')

            assert box.is_active is False
