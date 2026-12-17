"""Test film strip event handling with return value pattern."""

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import (
    FRAME_INDEX_2,
    PIXEL_SIZE,
    PIXELS_ACROSS,
    PIXELS_TALL,
    frame_color_for_index,
    make_real_animated_sprite,
)
from src.apps.bitmappy.tests.running_editor_support import (
    UndoingEditor,
    running_editor_manager,
    running_editor_with_posted_input,
)

from bitmappy import editor as bitmappy
from bitmappy.onion_skinning import get_onion_skinning_manager
from glitchygames import events
from glitchygames.checks import required

# Frame colours far from magenta, so no frame is drawn or sampled as transparent
BASE_FRAME_COLOR = (200, 40, 10)
OPAQUE_ALPHA = 255


def right_click_event(*, position: tuple[int, int]) -> events.MouseButtonEvent:
    """Build a real right MOUSEBUTTONUP event.

    Returns:
        The event.

    """
    return events.MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=position, button=3)


def right_click(editor: UndoingEditor, position: tuple[int, int]) -> None:
    """Press and let go of the right mouse button at a screen position, in one frame.

    Both are posted as a player's input (``post_input_event``) and delivered by the engine's
    own frame (``process_events``), as a player's click reaches the editor.
    """
    editor.run_frame(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=position, button=3),
        pygame.event.Event(pygame.MOUSEBUTTONUP, pos=position, button=3),
    )


def label_position(film_strip_sprite) -> tuple[int, int]:
    """Return a screen position inside a film strip that is on no frame: its label's centre.

    Returns:
        The screen position.

    """
    widget = film_strip_sprite.film_strip_widget
    film_position = widget.animation_layouts['idle'].center
    assert widget.get_frame_at_position(film_position) is None
    return (
        int(film_strip_sprite.rect.x + film_position[0]),
        int(film_strip_sprite.rect.y + film_position[1]),
    )


@pytest.fixture
def idle_editor():
    """The running editor with a five-frame 'idle' animation loaded, its frames' colours apart.

    Yields:
        UndoingEditor: The editor.

    """
    with running_editor_with_posted_input(UndoingEditor) as editor:
        editor.settle()
        editor.scene.film_strip_coordinator.on_sprite_loaded(
            make_real_animated_sprite(base_color=BASE_FRAME_COLOR),
        )
        editor.settle()
        yield editor


class TestFilmStripEventHandling:
    """A right-click on the film strip, posted as a player's and delivered by the engine.

    The real running editor with a five-frame 'idle' animation (``idle_editor``); what the
    strip's handler answers (handled or not) is read with a spy.
    """

    @pytest.mark.draws_frames
    def test_right_click_inside_bounds_returns_true(self, idle_editor, mocker):
        """Test that right-click inside film strip bounds returns True."""
        handled = mocker.spy(idle_editor.strip_sprite('idle'), 'on_right_mouse_button_up_event')

        right_click(idle_editor, idle_editor.frame_position(animation='idle', frame=0))

        assert handled.spy_return, 'Film strip should return True when handling event inside bounds'

    @pytest.mark.draws_frames
    def test_right_click_with_frame_selection_returns_true(self, idle_editor, mocker):
        """Test that right-click on a frame samples its colour into the editor and returns True."""
        handled = mocker.spy(idle_editor.strip_sprite('idle'), 'on_right_mouse_button_up_event')

        right_click(idle_editor, idle_editor.frame_position(animation='idle', frame=1))

        assert handled.spy_return, (
            'Film strip should return True when handling frame selection event'
        )
        expected_color = frame_color_for_index(base_color=BASE_FRAME_COLOR, frame_index=1)
        assert tuple(idle_editor.scene.color_well.active_color) == (*expected_color, OPAQUE_ALPHA)

    @pytest.mark.draws_frames
    def test_right_click_off_the_frames_returns_true(self, idle_editor, mocker):
        """Test that a right-click inside the strip but on no frame is still handled.

        It goes to the widget's handle_click (the onion-skinning path), which does nothing
        off the frames, and the sprite still reports the click as handled.
        """
        sprite = idle_editor.strip_sprite('idle')
        handled = mocker.spy(sprite, 'on_right_mouse_button_up_event')

        right_click(idle_editor, label_position(sprite))

        assert handled.spy_return, (
            'Film strip should return True for a right-click inside its bounds'
        )

    @pytest.mark.draws_frames
    def test_right_click_when_invisible_returns_false(self, idle_editor, mocker):
        """Test that right-click when sprite is invisible returns False."""
        sprite = idle_editor.strip_sprite('idle')
        sprite.visible = False
        handled = mocker.spy(sprite, 'on_right_mouse_button_up_event')

        right_click(idle_editor, idle_editor.frame_position(animation='idle', frame=0))

        assert handled.call_count == 1
        assert not handled.spy_return, 'Film strip should return False when sprite is invisible'

    @pytest.mark.draws_frames
    def test_right_click_without_widget_returns_false(self, idle_editor, mocker):
        """Test that right-click without widget returns False."""
        sprite = idle_editor.strip_sprite('idle')
        position = idle_editor.frame_position(animation='idle', frame=0)
        sprite.film_strip_widget = None
        handled = mocker.spy(sprite, 'on_right_mouse_button_up_event')

        right_click(idle_editor, position)

        assert handled.call_count == 1
        assert not handled.spy_return, 'Film strip should return False when no widget'

    @pytest.mark.draws_frames
    def test_event_coordinate_conversion(self, idle_editor):
        """Test that screen coordinates are converted to film strip coordinates.

        The strip sits away from the screen origin, so only a converted position lands on
        frame 2 and samples frame 2's colour.
        """
        assert idle_editor.strip_sprite('idle').rect.topleft != (0, 0)

        right_click(idle_editor, idle_editor.frame_position(animation='idle', frame=FRAME_INDEX_2))

        expected_color = frame_color_for_index(
            base_color=BASE_FRAME_COLOR,
            frame_index=FRAME_INDEX_2,
        )
        assert tuple(idle_editor.scene.color_well.active_color) == (*expected_color, OPAQUE_ALPHA)

    @pytest.mark.draws_frames
    def test_frame_selection_takes_priority_over_onion_skinning(self, idle_editor, mocker):
        """Test that a right-click on a frame samples its colour and leaves onion skinning."""
        onion_manager = get_onion_skinning_manager()
        onion_state_before = onion_manager.is_frame_onion_skinned('idle', 1)
        handled = mocker.spy(idle_editor.strip_sprite('idle'), 'on_right_mouse_button_up_event')

        right_click(idle_editor, idle_editor.frame_position(animation='idle', frame=1))

        assert handled.spy_return
        expected_color = frame_color_for_index(base_color=BASE_FRAME_COLOR, frame_index=1)
        assert tuple(idle_editor.scene.color_well.active_color) == (*expected_color, OPAQUE_ALPHA)
        assert onion_manager.is_frame_onion_skinned('idle', 1) == onion_state_before


class TestTheStripsOwnBoundsCheck:
    """The strip's own answer to a right-click outside it, which the engine never gives it.

    The scene hands a click only to the sprites under it (``sprites_at_position``), so this
    calls the handler itself: it is the handler's own contract.
    """

    @pytest.fixture(autouse=True)
    def setup_real_editor(self):
        """Load a five-frame 'idle' animation into a real editor scene."""
        self.scene = bitmappy.BitmapEditorScene(
            options={
                'pixels_across': PIXELS_ACROSS,
                'pixels_tall': PIXELS_TALL,
                'pixel_size': PIXEL_SIZE,
            },
        )
        self.scene.film_strip_coordinator.on_sprite_loaded(
            make_real_animated_sprite(base_color=BASE_FRAME_COLOR),
        )
        self.film_strip_sprite = self.scene.film_strip_sprites['idle']
        self.film_strip_widget = required(
            self.film_strip_sprite.film_strip_widget, what="the strip sprite's widget"
        )

    def test_right_click_outside_bounds_returns_false(self):
        """Test that right-click outside film strip bounds returns False.

        It calls the handler itself: the editor hands a sprite only the clicks over it, so the
        sprite's own bounds check is reached no other way.
        """
        outside_position = (
            int(self.film_strip_sprite.rect.x) - 1,
            int(self.film_strip_sprite.rect.y) - 1,
        )

        result = self.film_strip_sprite.on_right_mouse_button_up_event(
            right_click_event(position=outside_position),
        )

        assert not result, 'Film strip should return False when not handling event outside bounds'


class _RenamingEditor(UndoingEditor):
    """The running editor with two animations of two frames, strip_1 and strip_2, to rename."""

    def __init__(self, manager) -> None:
        """Add the second animation and the frames, then select strip_1's first frame."""
        super().__init__(manager)
        self.settle()
        self.click_tab(animation='strip_1', tab_class_name='FilmStripTab')
        for animation in ('strip_1', 'strip_2'):
            self.click_tab(animation=animation, tab_class_name='FilmTabWidget')
        self.click_frame(animation='strip_1', frame=0)

    def names(self) -> list[str]:
        """The animations' names, in order."""
        return list(self.scene.canvas.animated_sprite.animation_data)

    def label_position(self, animation: str) -> tuple[int, int]:
        """The screen position of the middle of an animation's name on its film strip."""
        strip = self.strip_sprite(animation)
        label = strip.film_strip_widget.animation_layouts[animation]
        return (strip.rect.x + label.centerx, strip.rect.y + label.centery)

    def type_name(self, name: str, *, animation: str = 'strip_1') -> None:
        """Click an animation's name, which opens its rename box, and type a new one."""
        self.click(self.label_position(animation))
        assert self.renaming() == {animation: ''}
        for character in name:
            key = ord(character)
            self.run_frame(
                *(
                    pygame.event.Event(event_type, key=key, mod=0, unicode=character, scancode=0)
                    for event_type in (pygame.KEYDOWN, pygame.KEYUP)
                )
            )

    def renaming(self) -> dict[str, str]:
        """What is typed in every rename box open, by animation."""
        return {
            strip.editing_animation: strip.editing_text
            for strip in self.scene.film_strips.values()
            if strip.editing_animation is not None
        }

    def focused_sprites(self) -> list[object]:
        """The sprites with the keyboard focus."""
        return [sprite for sprite in self.scene.all_sprites if getattr(sprite, 'is_active', False)]

    def label_on_screen(self, animation: str) -> bytes:
        """The screen's pixels over an animation's name."""
        strip = self.strip_sprite(animation)
        label = strip.film_strip_widget.animation_layouts[animation].move(strip.rect.topleft)
        screen = required(pygame.display.get_surface(), what='the display surface')
        return pygame.image.tobytes(screen.subsurface(label), 'RGB')

    def click_menu_bar(self) -> None:
        """Click the menu bar, off its items."""
        bar = self.scene.menu_bar.rect
        self.click((bar.right - 5, bar.centery))

    def open_new_dialog_and_cancel(self) -> None:
        """Click the menu's New, then close its dialog with Escape."""
        (item,) = [item for item in self.scene.menu_bar.menu_items.values() if item.name == 'New']
        self.click(item.rect.center)
        assert self.manager.active_scene is not self.scene
        self.press_and_settle(pygame.K_ESCAPE)
        assert self.manager.active_scene is self.scene


@pytest.fixture
def renaming_editor():
    """The running editor, ready to rename an animation.

    Yields:
        _RenamingEditor: The editor.

    """
    with running_editor_manager() as manager:
        editor = _RenamingEditor(manager)
        yield editor
        # As the editor's cleanup does: the AI box may have taken the focus
        editor.scene.debug_text.deactivate()


# A click anywhere but on the name being typed
CLICKS_ELSEWHERE = {
    'the canvas': lambda editor: editor.click(editor.canvas_point(x=5, y=5)),
    'the canvas, middle button': lambda editor: editor.press_button(
        editor.canvas_point(x=5, y=5), button=2
    ),
    'the canvas, right button': lambda editor: editor.press_button(
        editor.canvas_point(x=5, y=5), button=3
    ),
    'its own first frame': lambda editor: editor.click(
        editor.frame_position(animation=editor.names()[0], frame=0)
    ),
    'its own other frame': lambda editor: editor.click(
        editor.frame_position(animation=editor.names()[0], frame=1)
    ),
    'its own frame, right button': lambda editor: editor.press_button(
        editor.frame_position(animation=editor.names()[0], frame=1), button=3
    ),
    'its own strip, off the frames': lambda editor: editor.click(
        editor.strip_position_off_the_frames(editor.names()[0])
    ),
    'its own preview': lambda editor: editor.click(editor.preview_position(editor.names()[0])),
    "another strip's frame": lambda editor: editor.click_frame(animation='strip_2', frame=1),
    'another strip, off the frames': lambda editor: editor.click(
        editor.strip_position_off_the_frames('strip_2')
    ),
    'the menu bar': _RenamingEditor.click_menu_bar,
    'the menu New, then Escape': _RenamingEditor.open_new_dialog_and_cancel,
    'a slider': lambda editor: editor.click(editor.scene.green_slider.rect.center),
    'a slider box': lambda editor: editor.click(editor.scene.green_slider.text_sprite.rect.center),
    'the AI box': lambda editor: editor.click(editor.scene.debug_text.rect.center),
    'the color well': lambda editor: editor.click(editor.scene.color_well.rect.center),
    'outside everything': lambda editor: editor.click(editor.empty_place()),
}


@pytest.mark.draws_frames
class TestAClickElsewhereEndsARename:
    """The rename box loses the keyboard focus to a press as every other text box does.

    bugs/2026-12-16-the-rename-box-keeps-the-keys-after-a-click-elsewhere.md. The input is posted to
    the running editor, and the name is read off the screen.
    """

    @pytest.mark.parametrize('elsewhere', CLICKS_ELSEWHERE)
    def test_the_name_is_committed_and_gets_no_more_keys(self, renaming_editor, elsewhere):
        """The typed name is the animation's, and the next letter goes into no name."""
        editor = renaming_editor
        editor.type_name('run')

        CLICKS_ELSEWHERE[elsewhere](editor)

        assert editor.names() == ['run', 'strip_2']
        assert editor.renaming() == {}
        assert len(editor.focused_sprites()) <= 1

        editor.press_and_settle(pygame.K_j)

        assert editor.names() == ['run', 'strip_2']
        assert editor.renaming() == {}

    def test_the_screen_shows_the_name_as_enter_leaves_it(self, renaming_editor):
        """The box's border and cursor are gone, and the new name is drawn."""
        editor = renaming_editor
        before = editor.label_on_screen('strip_1')
        editor.type_name('run')
        editor.press_and_settle(pygame.K_RETURN)
        after_enter = editor.label_on_screen('run')
        editor.press_with_control(pygame.K_z)
        assert editor.label_on_screen('strip_1') == before

        editor.type_name('run')
        editor.click(editor.empty_place())

        assert editor.label_on_screen('run') == after_enter != before

    @pytest.mark.parametrize('way', ['Enter', 'a click elsewhere'])
    @pytest.mark.parametrize(
        'name',
        [
            pytest.param('', id='empty'),
            pytest.param('strip_1', id='same'),
            pytest.param(
                'strip_2',
                id='used',
                marks=pytest.mark.expected_log(
                    'WARNING',
                    'game.tools.bitmappy.film_strip_coordinator',
                    "BitmapEditorScene: Cannot rename 'strip_1' to 'strip_2': that animation",
                ),
            ),
        ],
    )
    def test_a_name_that_renames_nothing_leaves_the_old_one(self, renaming_editor, way, name):
        """An empty, unchanged or used name closes the box and adds no undo step, both ways."""
        editor = renaming_editor
        steps_before = editor.undo_steps()
        shown_before = editor.label_on_screen('strip_1')
        editor.type_name(name)
        assert editor.label_on_screen('strip_1') != shown_before

        if way == 'Enter':
            editor.press_and_settle(pygame.K_RETURN)
        else:
            editor.click(editor.empty_place())

        assert editor.names() == ['strip_1', 'strip_2']
        assert editor.renaming() == {}
        assert editor.focused_sprites() == []
        assert editor.undo_steps() == steps_before
        assert editor.label_on_screen('strip_1') == shown_before

    @pytest.mark.parametrize('way', ['Enter', 'a click elsewhere'])
    @pytest.mark.parametrize(
        ('typed', 'name'), [(' run ', 'run'), (' ', 'strip_1')], ids=['around a name', 'alone']
    )
    def test_the_spaces_around_a_name_are_dropped(self, renaming_editor, way, typed, name):
        """The name is what is between the spaces; spaces alone are an empty name."""
        editor = renaming_editor
        editor.type_name(typed)
        assert editor.renaming() == {'strip_1': typed}

        if way == 'Enter':
            editor.press_and_settle(pygame.K_RETURN)
        else:
            editor.click(editor.empty_place())

        assert editor.names() == [name, 'strip_2']
        assert editor.renaming() == {}

    def test_the_click_still_paints_and_undo_takes_one_step_at_a_time(self, renaming_editor):
        """The rename is one step and the pixel the next; undo and redo repeat both."""
        editor = renaming_editor
        editor.choose_color((200, 40, 90))
        pixel_before = editor.pixel_at(x=5, y=5)
        steps_before = editor.undo_steps()
        editor.type_name('run')

        editor.click(editor.canvas_point(x=5, y=5))

        seen = [(editor.names()[0], editor.pixel_at(x=5, y=5))]
        assert editor.undo_steps() == steps_before + 2
        for key in (pygame.K_z, pygame.K_z, pygame.K_y, pygame.K_y):
            editor.press_with_control(key)
            seen.append((editor.names()[0], editor.pixel_at(x=5, y=5)))
        painted = (200, 40, 90)
        assert seen == [
            ('run', painted),
            ('run', pixel_before),
            ('strip_1', pixel_before),
            ('run', pixel_before),
            ('run', painted),
        ]

    @pytest.mark.parametrize('animation', ['run', 'strip_2'], ids=['its own', 'another'])
    def test_the_click_still_selects_the_frame(self, renaming_editor, animation):
        """A click on a frame commits the name, then selects that frame under its new name."""
        editor = renaming_editor
        position = editor.frame_position(
            animation='strip_1' if animation == 'run' else animation, frame=1
        )
        editor.type_name('run')

        editor.click(position)

        assert editor.names() == ['run', 'strip_2']
        assert editor.state()[1] == (animation, 1)
        assert editor.scene.canvas.current_animation == animation

    def test_a_click_on_another_name_moves_the_typing_there(self, renaming_editor):
        """The first name is committed, and the next letter goes to the second alone."""
        editor = renaming_editor
        editor.type_name('run')

        editor.click(editor.label_position('strip_2'))
        editor.press_key(pygame.K_j)

        assert editor.names() == ['run', 'strip_2']
        assert editor.renaming() == {'strip_2': 'j'}
        assert editor.focused_sprites() == [editor.strip_sprite('strip_2')]

    def test_a_click_on_the_add_frame_tab_adds_one_frame(self, renaming_editor):
        """The tab on the strip being renamed still works, once."""
        editor = renaming_editor
        editor.type_name('run')

        editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')

        assert editor.names() == ['run', 'strip_2']
        assert [len(frames) for frames in editor.state()[0].values()] == [3, 2]

    @pytest.mark.parametrize('button', [1, 2, 3])
    def test_a_click_on_the_name_being_typed_keeps_it(self, renaming_editor, button):
        """Two clicks on the name: the second one is in the box, so the typing goes on."""
        editor = renaming_editor
        editor.type_name('ru')

        editor.press_button(editor.label_position('strip_1'), button=button)

        assert editor.renaming() == {'strip_1': 'ru'}
        editor.press_key(pygame.K_n)
        editor.press_and_settle(pygame.K_RETURN)
        assert editor.names() == ['run', 'strip_2']

    def test_escape_still_cancels_and_a_click_then_renames_nothing(self, renaming_editor):
        """Escape drops what was typed for good."""
        editor = renaming_editor
        shown_before = editor.label_on_screen('strip_1')
        editor.type_name('run')

        editor.press_and_settle(pygame.K_ESCAPE)
        assert editor.label_on_screen('strip_1') == shown_before
        editor.click(editor.empty_place())

        assert editor.names() == ['strip_1', 'strip_2']
        assert editor.renaming() == {}
        assert editor.manager.quit_requested is False

    def test_a_press_over_the_hidden_strip_being_renamed_is_elsewhere(self, renaming_editor):
        """A strip scrolled out of sight keeps its place, where nothing of it can be clicked."""
        editor = renaming_editor
        position = editor.label_position('strip_1')
        editor.type_name('run')
        editor.strip_sprite('strip_1').visible = False

        editor.click(position)

        assert editor.names() == ['run', 'strip_2']
        assert editor.renaming() == {}

    def test_f3_belongs_to_the_rename_box(self, renaming_editor):
        """The debug overlay's keys are held back while a name is typed, as in any text box."""
        editor = renaming_editor
        editor.type_name('run')

        # Posted as a keyboard sends it: F3 types no character
        editor.run_frame(
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F3, mod=0, unicode='', scancode=0),
            pygame.event.Event(pygame.KEYUP, key=pygame.K_F3, mod=0, unicode='', scancode=0),
        )

        assert editor.manager.debug_overlay.is_visible is False
        assert editor.renaming() == {'strip_1': 'run'}
