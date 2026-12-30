"""Tests for FilmStripCoordinator (src/apps/bitmappy/src/bitmappy/film_strip_coordinator.py).

The coordinator is driven through Bitmappy's real editor (``BitmapEditorScene``, the shared
``bitmap_editor`` fixture), with real film strips: a sprite with the animations a test needs is
written with the engine and opened the way File > Load does (``real_editor_support.open_sprite``).
Each test checks the state the coordinator leaves behind in the editor: its selection, scroll
offset, the canvas's animation and frame, the film strips and their sprites (and whether they are
marked to redraw), the undo history, and, where the behavior is visual, the screen.
"""

import logging
import tomllib
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import (
    animations_shown_in_slots,
    open_sprite,
    strip_slot_points,
    write_sprite_of_colored_animations,
)
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_manager,
)

from bitmappy.controllers.selection import ControllerSelection
from bitmappy.history.commands import (
    AnimationAddCommand,
    AnimationDeleteCommand,
    AnimationRenameCommand,
    SelectionRestoringCommand,
)
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.dialogs import DeleteAnimationDialogScene, DeleteFrameDialogScene

if TYPE_CHECKING:
    from pathlib import Path

    from bitmappy.editor import BitmapEditorScene
    from bitmappy.film_strip import FilmStripWidget
    from bitmappy.film_strip_sprite import FilmStripSprite

# The size of the frames the tests write (real_editor_support.SPRITE_FRAME_SIZE)
FRAME_WIDTH = 4
FRAME_HEIGHT = 4
MAGENTA = (255, 0, 255, 255)
FRAME_COLOR = (10, 20, 30, 255)
# The film strips start one pixel right of the color well, and the up arrow ten pixels right of that
FILM_STRIP_GAP_FROM_COLOR_WELL = 1
SCROLL_ARROW_OFFSET_FROM_STRIP = 10
# The film strips' spacing: a slot is the strip height (145) less the overlap (19)
STRIP_SLOT_HEIGHT = 145 - 19
# Dragging a film strip scrolls one strip per 100 pixels
DRAG_PIXELS_PER_STRIP = 100
# The editor's film strip view shows this many strips at a time
VISIBLE_STRIPS = 2


@pytest.fixture(autouse=True)
def _display_surface():
    """Give the coordinator a display surface (it sizes film strips from it)."""
    if not pygame.get_init():
        pygame.init()
    if pygame.display.get_surface() is None:
        set_display_mode(size=(800, 600))


# ---------------------------------------------------------------------------
# Helpers over the real editor
# ---------------------------------------------------------------------------


def _make_frame(*, color=FRAME_COLOR, duration=0.5):
    """Create a real SpriteFrame filled with one color.

    Returns:
        SpriteFrame: A FRAME_WIDTH x FRAME_HEIGHT frame with pixel data.

    """
    surface = pygame.Surface((FRAME_WIDTH, FRAME_HEIGHT), pygame.SRCALPHA)
    surface.fill(color)
    frame = SpriteFrame(surface=surface, duration=duration)
    frame.set_pixel_data([color] * (FRAME_WIDTH * FRAME_HEIGHT))
    return frame


def _open(editor: BitmapEditorScene, tmp_path, frame_counts: dict[str, int]):
    """Open a sprite with the given animations in the editor, as File > Load does.

    Returns:
        FilmStripCoordinator: The editor's own coordinator, with its strips built.

    """
    open_sprite(editor=editor, directory=tmp_path, frame_counts=frame_counts)
    return editor.film_strip_coordinator


def _widget(editor: BitmapEditorScene, animation_name: str) -> FilmStripWidget:
    """Return an animation's film strip widget."""
    return editor.film_strips[animation_name]


def _sprite_of(editor: BitmapEditorScene, animation_name: str) -> FilmStripSprite:
    """Return an animation's film strip sprite."""
    return editor.film_strip_sprites[animation_name]


def _strip_animated_sprite(widget: FilmStripWidget) -> AnimatedSprite:
    """Return the animated sprite a film strip widget plays its previews from."""
    return required(widget.animated_sprite, what='the film strip widget animated sprite')


def _animation_names(editor: BitmapEditorScene) -> list[str]:
    """Return the canvas sprite's animation names, in order."""
    return list(editor.canvas.animated_sprite.animation_data)


def _clear_redraw_marks(editor: BitmapEditorScene) -> None:
    """Clear every mark to redraw on the film strips, their sprites and their animated sprites.

    Loading a sprite marks them all; a test clears the marks so that what it sees marked is what
    the call under test marked.
    """
    for widget in editor.film_strips.values():
        widget.force_redraw = False
        if widget.animated_sprite is not None:
            widget.animated_sprite.dirty = 0
    for strip_sprite in editor.film_strip_sprites.values():
        strip_sprite.dirty = 0


def _top_undo_command(editor: BitmapEditorScene, command_type):
    """Return the action's command on top of the editor's undo stack, checking its type.

    An action that selects a frame as part of itself (adding, deleting or renaming an
    animation) is one undo step: its command is on top, wrapped with the selections around it
    (SelectionRestoringCommand), never under a selection step of its own.

    Returns:
        The action's own command.

    """
    top = editor.undo_redo_manager.undo_stack[-1]
    assert isinstance(top, SelectionRestoringCommand)
    assert isinstance(top.action, command_type)
    return top.action


def _saved_animation_order(editor: BitmapEditorScene, path) -> list[str]:
    """Save the editor's sprite as File > Save does and return the file's animation names, in order.

    Returns:
        list[str]: The animations as the saved file lists them.

    """
    editor.canvas.on_save_file_event(str(path))
    document = tomllib.loads(path.read_text(encoding='utf-8'))
    return [animation['namespace'] for animation in document['animation']]


def _screen_digest(*, area: pygame.Rect | pygame.FRect) -> bytes:
    """Return the RGB bytes of an area of the screen: what the player sees there."""
    screen = required(pygame.display.get_surface(), what='the display surface')
    visible_area = area.clip(screen.get_rect())
    return pygame.image.tobytes(screen.subsurface(visible_area), 'RGB')


# ---------------------------------------------------------------------------
# Film strip creation
# ---------------------------------------------------------------------------


class TestSelectFrameWithoutAnUndoStep:
    """select_frame_without_an_undo_step selects an existing frame and refuses any other."""

    @pytest.mark.expected_log('WARNING', 'game.tools.bitmappy', 'no such frame')
    @pytest.mark.parametrize(
        ('animation', 'frame'),
        [('missing', 0), ('idle', 2), ('idle', -1)],
        ids=['no such animation', 'past the last frame', 'negative frame'],
    )
    def test_a_frame_that_does_not_exist_is_refused(
        self, bitmap_editor, tmp_path, caplog, animation, frame
    ):
        """No such frame: False, a warning, and the selection and undo history are unchanged."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2})
        selection_before = (bitmap_editor.selected_animation, bitmap_editor.selected_frame)
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        with caplog.at_level(logging.WARNING):
            selected = coordinator.select_frame_without_an_undo_step(animation, frame)

        assert selected is False
        assert f'Cannot select {animation}[{frame}]: no such frame' in caplog.text
        assert (bitmap_editor.selected_animation, bitmap_editor.selected_frame) == (
            selection_before
        )
        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before

    def test_an_existing_frame_is_selected_without_an_undo_step(self, bitmap_editor, tmp_path):
        """An existing frame is selected; the undo history is unchanged."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2})
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        assert coordinator.select_frame_without_an_undo_step('idle', 1) is True

        assert (bitmap_editor.selected_animation, bitmap_editor.selected_frame) == ('idle', 1)
        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before


class TestSetupFilmStrips:
    """setup_film_strips builds one real strip per animation."""

    def test_each_animation_gets_a_strip_and_the_first_is_selected(self, bitmap_editor, tmp_path):
        """Two animations make two strips; frame 0 of the first is selected."""
        _open(bitmap_editor, tmp_path, {'idle': 2, 'walk': 3})

        assert list(bitmap_editor.film_strips) == ['idle', 'walk']
        assert list(bitmap_editor.film_strip_sprites) == ['idle', 'walk']
        assert bitmap_editor.selected_animation == 'idle'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.parent_scene is bitmap_editor
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'idle',
            0,
        )

    def test_film_strip_x_follows_the_color_well(self, bitmap_editor, tmp_path):
        """With a color well, the strips start one pixel right of it."""
        _open(bitmap_editor, tmp_path, {'idle': 1})

        expected_x = bitmap_editor.color_well.rect.right + FILM_STRIP_GAP_FROM_COLOR_WELL
        assert _widget(bitmap_editor, 'idle').rect.x == expected_x
        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')
        assert scroll_up_arrow.rect.x == expected_x + SCROLL_ARROW_OFFSET_FROM_STRIP

    def test_film_strip_x_follows_a_moved_color_well(self, bitmap_editor, tmp_path):
        """Rebuilt strips start one pixel right of the color well wherever it now is."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        bitmap_editor.color_well.rect.x += 20

        coordinator.setup_film_strips()

        expected_x = bitmap_editor.color_well.rect.right + FILM_STRIP_GAP_FROM_COLOR_WELL
        assert _widget(bitmap_editor, 'idle').rect.x == expected_x

    def test_empty_animations_are_left_alone(self, bitmap_editor):
        """A sprite without animations gets no strips from setup."""
        bitmap_editor.canvas.animated_sprite = AnimatedSprite()

        bitmap_editor.film_strip_coordinator.setup_film_strips()

        assert bitmap_editor.film_strips == {}
        assert bitmap_editor.canvas.parent_scene is bitmap_editor


class TestCreateScrollArrows:
    """_create_scroll_arrows needs a canvas."""

    def test_the_arrow_sits_thirty_pixels_above_the_canvas_top(self, bitmap_editor):
        """The editor's construction made the canvas first, so the arrow is placed from it."""
        bitmap_editor.film_strip_coordinator._create_scroll_arrows()

        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')
        assert scroll_up_arrow.rect.y == bitmap_editor.canvas.rect.y - 30
        assert scroll_up_arrow in bitmap_editor.all_sprites


# ---------------------------------------------------------------------------
# Initial selection and visibility
# ---------------------------------------------------------------------------


class TestSelectInitialFilmStrip:
    """_select_initial_film_strip picks frame 0 of the first animation."""

    def test_uses_the_canvas_sprite_order_and_redraws_the_strips(self, bitmap_editor, tmp_path):
        """The first animation of the canvas sprite is selected and shown; the strips redraw."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'idle': 1})
        bitmap_editor.selected_animation = None
        bitmap_editor.selected_frame = None
        _clear_redraw_marks(bitmap_editor)

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'walk'
        assert _widget(bitmap_editor, 'idle').force_redraw
        assert _sprite_of(bitmap_editor, 'idle').dirty == 1

    def test_nothing_is_selected_when_the_sprite_has_no_animations(self, bitmap_editor, tmp_path):
        """An empty animation list selects nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        bitmap_editor.canvas.animated_sprite = AnimatedSprite()
        bitmap_editor.selected_animation = None

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation is None


class TestUpdateFilmStripVisibility:
    """update_film_strip_visibility shows only the scrolled-to strips."""

    def test_visible_strips_take_slots_from_the_canvas_top(self, bitmap_editor, tmp_path):
        """Scrolled by one, the second and third strips fill the slots from the canvas's top."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1, 'jump': 1})
        bitmap_editor.film_strip_scroll_offset = 1

        coordinator.update_film_strip_visibility()

        assert [
            film_strip_sprite.visible
            for film_strip_sprite in bitmap_editor.film_strip_sprites.values()
        ] == [False, True, True]
        canvas_top = bitmap_editor.canvas.rect.y
        assert _widget(bitmap_editor, 'walk').rect.y == canvas_top
        assert _widget(bitmap_editor, 'jump').rect.y == canvas_top + STRIP_SLOT_HEIGHT

    def test_visible_strips_sit_in_the_first_two_slots_of_the_canvas(self, bitmap_editor, tmp_path):
        """With a canvas the strips are placed from the canvas's top, one slot each."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1, 'jump': 1})
        bitmap_editor.film_strip_scroll_offset = 1

        coordinator.update_film_strip_visibility()

        canvas_top = bitmap_editor.canvas.rect.y
        assert _sprite_of(bitmap_editor, 'idle').visible is False
        assert _widget(bitmap_editor, 'walk').rect.y == canvas_top
        assert _sprite_of(bitmap_editor, 'walk').rect.y == canvas_top
        assert _widget(bitmap_editor, 'jump').rect.y == canvas_top + STRIP_SLOT_HEIGHT

    def test_no_strips_leaves_the_sprites_alone(self, bitmap_editor, tmp_path):
        """Without strips nothing is hidden or shown."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        bitmap_editor.film_strips = {}

        coordinator.update_film_strip_visibility()

        assert _sprite_of(bitmap_editor, 'idle').visible is True

    def test_strip_without_a_sprite_is_not_shown(self, bitmap_editor, tmp_path):
        """A strip widget with no sprite is not positioned."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        del bitmap_editor.film_strip_sprites['idle']
        widget = _widget(bitmap_editor, 'idle')
        widget.rect.y = 500
        widget.force_redraw = False

        coordinator.update_film_strip_visibility()

        assert widget.rect.y == 500
        assert widget.force_redraw is False


class TestUpdateScrollArrows:
    """update_scroll_arrows shows the up arrow only when scrolled down."""

    def test_arrow_visibility_follows_the_scroll_offset(self, bitmap_editor, tmp_path):
        """The arrow shows at offset 1 and hides again at offset 0."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')

        bitmap_editor.film_strip_scroll_offset = 1
        coordinator.update_scroll_arrows()
        shown_after_scrolling = scroll_up_arrow.visible
        scroll_up_arrow.dirty = 0
        bitmap_editor.film_strip_scroll_offset = 0
        coordinator.update_scroll_arrows()

        assert shown_after_scrolling is True
        assert scroll_up_arrow.visible is False
        assert scroll_up_arrow.dirty == 1

    def test_no_arrow_yet_leaves_nothing_to_update(self, bitmap_editor, tmp_path):
        """With no arrow made, scrolling only moves the strips."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.scroll_up_arrow = None
        bitmap_editor.film_strip_scroll_offset = 1

        coordinator.update_scroll_arrows()

        assert bitmap_editor.scroll_up_arrow is None

    def test_arrow_already_in_place_is_not_redrawn(self, bitmap_editor, tmp_path):
        """An arrow already shown or hidden as the offset asks is left as it is."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')
        scroll_up_arrow.dirty = 0

        coordinator.update_scroll_arrows()

        assert scroll_up_arrow.visible is False
        assert scroll_up_arrow.dirty == 0

    def test_arrow_follows_the_offset_alone(self, bitmap_editor, tmp_path):
        """The arrow shows for any offset above 0, even one past the strips there are."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')
        bitmap_editor.film_strip_scroll_offset = 3

        coordinator.update_scroll_arrows()

        assert scroll_up_arrow.visible is True


# ---------------------------------------------------------------------------
# Adding animations
# ---------------------------------------------------------------------------


class TestAddNewAnimation:
    """add_new_animation adds a blank strip and selects it."""

    def test_the_new_animation_has_one_transparent_frame_of_the_canvas_size(
        self, bitmap_editor, tmp_path
    ):
        """The added animation's one frame is the canvas's size, every pixel the key."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator.add_new_animation()

        (new_frame,) = bitmap_editor.canvas.animated_sprite.animation_data['strip_2']
        canvas_size = (bitmap_editor.canvas.pixels_across, bitmap_editor.canvas.pixels_tall)
        assert new_frame.image.get_size() == canvas_size
        assert set(new_frame.pixels) == {TRANSPARENCY_KEY_COLOR}

    def test_appended_animation_is_selected_and_undoable(self, bitmap_editor, tmp_path):
        """A new strip is added at the end, selected, scrolled to and undoable."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator.add_new_animation()

        animations = bitmap_editor.canvas.animated_sprite.animation_data
        assert list(animations) == ['idle', 'walk', 'strip_3']
        assert animations['strip_3'][0].pixels == [TRANSPARENCY_KEY_COLOR] * (
            FRAME_WIDTH * FRAME_HEIGHT
        )
        assert bitmap_editor.selected_animation == 'strip_3'
        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_animation == 'strip_3'
        assert bitmap_editor.film_strip_scroll_offset == 1
        assert 'strip_3' in bitmap_editor.film_strips
        assert _top_undo_command(bitmap_editor, AnimationAddCommand).animation_name == 'strip_3'

    def test_add_points_the_undo_manager_at_the_new_frame(self, bitmap_editor, tmp_path):
        """After an add, the undo manager's current frame is the new animation's frame 0."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator.add_new_animation()

        assert _animation_names(bitmap_editor) == ['idle', 'walk', 'strip_3']
        assert bitmap_editor.undo_redo_manager.current_frame == ('strip_3', 0)
        assert bitmap_editor.canvas.current_animation == 'strip_3'

    def test_insert_after_index_places_the_animation(self, bitmap_editor, tmp_path):
        """insert_after_index=0 puts the new strip second."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator.add_new_animation(insert_after_index=0)

        assert _animation_names(bitmap_editor) == ['idle', 'strip_3', 'walk']

    def test_insert_after_index_past_the_end_appends(self, bitmap_editor, tmp_path):
        """An index past the last animation appends the new strip."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator.add_new_animation(insert_after_index=5)

        assert _animation_names(bitmap_editor) == ['idle', 'strip_2']
        assert bitmap_editor.selected_animation == 'strip_2'


class TestTheStripsFollowTheSpritesOrder:
    """The sprite's animation order is the one order: the strips shown, the controllers, the file.

    The conservation rules behind
    bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md and
    bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md. The strip dicts are looked up
    by name; every reader of the animations' order takes it from the sprite
    (FilmStripCoordinator.animation_names_in_order). So after each film strip action, and its
    undo and redo, each animation has its one strip, the screen shows the strips slot by slot in
    the sprite's order at every scroll position, a controller's "next animation" walks that order,
    and the saved file lists it; an undo gives back the order before the action and a redo the
    order after it. The tests run the real editor in the frame harness, over a sprite whose
    animations each have their own color, so the display shows which animation each slot holds.
    """

    ANIMATIONS = ('walk', 'run', 'jump')

    def _open_on_screen(self, manager, tmp_path) -> tuple[RunningEditor, list[tuple[int, int]]]:
        """Open walk, run and jump, each its own color, in the running editor; find the slots.

        Returns:
            tuple[RunningEditor, list[tuple[int, int]]]: The running editor, and a screen point
                in each strip slot, top first (read with the view at the top).

        """
        running_editor = RunningEditor(manager)
        running_editor.scene.load_opened_file(
            write_sprite_of_colored_animations(
                directory=tmp_path, animation_names=list(self.ANIMATIONS)
            )
        )
        running_editor.settle()
        return running_editor, strip_slot_points(running_editor.scene)

    @staticmethod
    def _slots_shown_at_each_scroll(
        running_editor: RunningEditor, *, slot_points: list[tuple[int, int]]
    ) -> list[list[str | None]]:
        """Scroll through every offset and read off the screen what each slot shows there.

        The scroll offset is put back afterwards.

        Returns:
            list[list[str | None]]: For each scroll offset, per slot (top first), the animation
                the screen shows there, or None.

        """
        editor = running_editor.scene
        offset_before = editor.film_strip_scroll_offset
        shown_at_each_scroll = []
        for offset in range(len(editor.film_strip_sprites)):
            editor.film_strip_scroll_offset = offset
            editor.update_film_strip_visibility()
            running_editor.settle()
            shown_at_each_scroll.append(animations_shown_in_slots(editor, slot_points=slot_points))
        editor.film_strip_scroll_offset = offset_before
        editor.update_film_strip_visibility()
        running_editor.settle()
        return shown_at_each_scroll

    @staticmethod
    def _controller_walk(editor: BitmapEditorScene) -> list[str]:
        """Walk a controller from the first animation through "next animation", once around.

        The controller is removed and the scroll offset put back afterwards.

        Returns:
            list[str]: The animations the controller visited, the first one first.

        """
        first_animation = _animation_names(editor)[0]
        offset_before = editor.film_strip_scroll_offset
        selection = ControllerSelection(controller_id=0, instance_id=10)
        selection.set_selection(first_animation, 0)
        selection.activate()
        editor.controller_selections[0] = selection
        visited = [first_animation]
        for _step in range(len(editor.film_strips) - 1):
            editor.controller_handler.film_strip.multi_controller_next_animation(controller_id=0)
            visited.append(selection.get_animation())
        del editor.controller_selections[0]
        editor.film_strip_scroll_offset = offset_before
        editor.update_film_strip_visibility()
        return visited

    @classmethod
    def _assert_one_order(
        cls, running_editor: RunningEditor, *, slot_points: list[tuple[int, int]], tmp_path
    ) -> list[str]:
        """Check the strips, the screen, a controller and the saved file follow the sprite's order.

        Returns:
            list[str]: That order.

        """
        editor = running_editor.scene
        names = _animation_names(editor)
        assert sorted(editor.film_strips) == sorted(names)
        assert sorted(editor.film_strip_sprites) == sorted(names)
        for name in names:
            strip_sprite = editor.film_strip_sprites[name]
            assert strip_sprite.film_strip_widget is editor.film_strips[name]
            strip_animated_sprite = required(
                editor.film_strips[name].animated_sprite, what=f"the {name!r} strip's sprite"
            )
            assert list(strip_animated_sprite.animation_data) == [name]
        slots = len(slot_points)
        padded = [*names, *([None] * slots)]
        assert cls._slots_shown_at_each_scroll(running_editor, slot_points=slot_points) == [
            padded[offset : offset + slots] for offset in range(len(names))
        ]
        undo_steps_before = len(editor.undo_redo_manager.undo_stack)
        assert cls._controller_walk(editor) == names
        assert len(editor.undo_redo_manager.undo_stack) == undo_steps_before
        assert _saved_animation_order(editor, tmp_path / 'saved.toml') == names
        return names

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('position', ['first', 'middle', 'last'])
    def test_each_action_and_its_undo_and_redo_keep_one_order(self, tmp_path, position):
        """Insert after, rename and delete the first, middle or last animation, undone and redone.

        The strip tab's insert goes after the strip's own animation (after the last appends).
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            editor = running_editor.scene
            coordinator = editor.film_strip_coordinator
            index = {'first': 0, 'middle': 1, 'last': 2}[position]
            renamed = self.ANIMATIONS[index]
            actions = [
                lambda: coordinator.add_new_animation(insert_after_index=index),
                lambda: coordinator.on_animation_rename(renamed, 'sprint'),
                lambda: coordinator.delete_animation('sprint', confirmed=True),
            ]
            for action in actions:
                before = self._assert_one_order(
                    running_editor, slot_points=slot_points, tmp_path=tmp_path
                )
                action()
                after = self._assert_one_order(
                    running_editor, slot_points=slot_points, tmp_path=tmp_path
                )
                editor.handle_undo()
                assert (
                    self._assert_one_order(
                        running_editor, slot_points=slot_points, tmp_path=tmp_path
                    )
                    == before
                )
                editor.handle_redo()
                assert (
                    self._assert_one_order(
                        running_editor, slot_points=slot_points, tmp_path=tmp_path
                    )
                    == after
                )

    @pytest.mark.draws_frames
    def test_a_chain_of_actions_undone_and_redone_keeps_one_order(self, tmp_path):
        """Insert, rename the first, delete the last; undo all three, then redo all three."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open_on_screen(manager, tmp_path)
            editor = running_editor.scene
            coordinator = editor.film_strip_coordinator
            orders = [
                self._assert_one_order(running_editor, slot_points=slot_points, tmp_path=tmp_path)
            ]
            for action in (
                lambda: coordinator.add_new_animation(insert_after_index=0),
                lambda: coordinator.on_animation_rename('walk', 'stroll'),
                lambda: coordinator.delete_animation('jump', confirmed=True),
            ):
                action()
                orders.append(
                    self._assert_one_order(
                        running_editor, slot_points=slot_points, tmp_path=tmp_path
                    )
                )

            for expected in reversed(orders[:-1]):
                editor.handle_undo()
                shown = self._assert_one_order(
                    running_editor, slot_points=slot_points, tmp_path=tmp_path
                )
                assert shown == expected
            for expected in orders[1:]:
                editor.handle_redo()
                shown = self._assert_one_order(
                    running_editor, slot_points=slot_points, tmp_path=tmp_path
                )
                assert shown == expected

    def test_redo_of_an_insert_puts_the_animation_back_in_its_place(self, bitmap_editor, tmp_path):
        """Insert after the first, undo, redo: the animation is second again, saved second too.

        bugs/2026-12-07-redo-of-an-inserted-animation-put-it-last.md: the redo appended it.
        """
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'run': 1, 'jump': 1})
        coordinator.add_new_animation(insert_after_index=0)
        inserted = _animation_names(bitmap_editor)[1]

        bitmap_editor.handle_undo()
        bitmap_editor.handle_redo()

        expected = ['walk', inserted, 'run', 'jump']
        assert _animation_names(bitmap_editor) == expected
        assert _saved_animation_order(bitmap_editor, tmp_path / 'saved.toml') == expected


class TestANewAnimationIsShown:
    """A new animation is selected and scrolled into view, wherever it goes in the order.

    bugs/2026-12-08-an-inserted-animation-was-selected-but-scrolled-out-of-view.md: the add
    always scrolled to the last strip, so an animation inserted between others was selected but
    not shown. The tests run the real editor over a, b, c and d, each its own color, and read
    which animation each slot shows off the screen.
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('scroll_offset', 'insert_after_index', 'shown_after'),
        [
            pytest.param(0, 0, ['a', 'new'], id='after-a-at-the-top'),
            pytest.param(2, 0, ['new', 'b'], id='after-a-scrolled-to-the-bottom'),
            pytest.param(0, 2, ['c', 'new'], id='after-c-at-the-top'),
            pytest.param(0, None, ['d', 'new'], id='at-the-end'),
        ],
    )
    def test_the_new_animation_is_drawn_in_a_slot(
        self, tmp_path, scroll_offset, insert_after_index, shown_after
    ):
        """Insert (or append) a strip: the screen shows it, and it is the selected animation."""
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            editor.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['a', 'b', 'c', 'd']
                )
            )
            running_editor.settle()
            slot_points = strip_slot_points(editor)
            editor.film_strip_scroll_offset = scroll_offset
            editor.update_film_strip_visibility()
            running_editor.settle()

            editor.film_strip_coordinator.add_new_animation(insert_after_index=insert_after_index)
            running_editor.settle()

            new_animation = editor.selected_animation
            assert new_animation not in {'a', 'b', 'c', 'd'}
            assert editor.canvas.current_animation == new_animation
            shown = animations_shown_in_slots(editor, slot_points=slot_points)
            assert shown == [new_animation if name == 'new' else name for name in shown_after]


def _append_an_animation(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    running_editor.scene.film_strip_coordinator.add_new_animation(insert_after_index=None)


def _insert_after_the_selected_animation(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    editor = running_editor.scene
    selected_index = editor.film_strip_coordinator.animation_names_in_order().index(
        editor.selected_animation
    )
    editor.film_strip_coordinator.add_new_animation(insert_after_index=selected_index)


def _delete_the_selected_animation(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    editor = running_editor.scene
    editor.film_strip_coordinator.delete_animation(editor.selected_animation, confirmed=True)


def _delete_the_last_animation(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    editor = running_editor.scene
    last_animation = editor.film_strip_coordinator.animation_names_in_order()[-1]
    editor.film_strip_coordinator.delete_animation(last_animation, confirmed=True)


def _rename_the_selected_animation(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    editor = running_editor.scene
    editor.on_animation_rename(editor.selected_animation, 'renamed')


def _undo_an_insert(running_editor: RunningEditor, tmp_path: Path) -> None:
    _insert_after_the_selected_animation(running_editor, tmp_path)
    running_editor.settle()
    running_editor.scene.handle_undo()


def _redo_an_insert(running_editor: RunningEditor, tmp_path: Path) -> None:
    _undo_an_insert(running_editor, tmp_path)
    running_editor.settle()
    running_editor.scene.handle_redo()


def _undo_a_delete(running_editor: RunningEditor, tmp_path: Path) -> None:
    _delete_the_selected_animation(running_editor, tmp_path)
    running_editor.settle()
    running_editor.scene.handle_undo()


def _redo_a_delete(running_editor: RunningEditor, tmp_path: Path) -> None:
    _undo_a_delete(running_editor, tmp_path)
    running_editor.settle()
    running_editor.scene.handle_redo()


def _scroll_to_the_other_end(running_editor: RunningEditor) -> None:
    editor = running_editor.scene
    last_full_offset = max(
        0, len(editor.film_strip_coordinator.animation_names_in_order()) - editor.max_visible_strips
    )
    editor.film_strip_scroll_offset = 0 if editor.film_strip_scroll_offset else last_full_offset
    editor.update_film_strip_visibility()
    running_editor.settle()


def _scroll_then_redo_an_insert(running_editor: RunningEditor, tmp_path: Path) -> None:
    _undo_an_insert(running_editor, tmp_path)
    running_editor.settle()
    _scroll_to_the_other_end(running_editor)
    running_editor.scene.handle_redo()


def _scroll_then_undo_an_insert(running_editor: RunningEditor, tmp_path: Path) -> None:
    _insert_after_the_selected_animation(running_editor, tmp_path)
    running_editor.settle()
    _scroll_to_the_other_end(running_editor)
    running_editor.scene.handle_undo()


def _scroll_then_undo_a_delete(running_editor: RunningEditor, tmp_path: Path) -> None:
    _delete_the_selected_animation(running_editor, tmp_path)
    running_editor.settle()
    _scroll_to_the_other_end(running_editor)
    running_editor.scene.handle_undo()


def _scroll_then_redo_a_delete(running_editor: RunningEditor, tmp_path: Path) -> None:
    _undo_a_delete(running_editor, tmp_path)
    running_editor.settle()
    _scroll_to_the_other_end(running_editor)
    running_editor.scene.handle_redo()


def _undo_an_append(running_editor: RunningEditor, tmp_path: Path) -> None:
    _append_an_animation(running_editor, tmp_path)
    running_editor.settle()
    running_editor.scene.handle_undo()


def _make_a_new_canvas(running_editor: RunningEditor, tmp_path: Path) -> None:
    del tmp_path
    running_editor.scene.on_new_file_event('8x8')


def _open_another_file(running_editor: RunningEditor, tmp_path: Path) -> None:
    (tmp_path / 'opened').mkdir()
    running_editor.scene.load_opened_file(
        write_sprite_of_colored_animations(
            directory=tmp_path / 'opened', animation_names=['p', 'q', 'r', 's']
        )
    )


class TestTheSelectedAnimationIsAlwaysShown:
    """After every film strip step the selected animation's strip is drawn in a slot.

    The invariant behind three bugs of one family, the view not following the selection:
    bugs/2026-12-08-an-inserted-animation-was-selected-but-scrolled-out-of-view.md (an insert),
    bugs/2026-12-08-undo-and-redo-left-the-selected-animation-scrolled-out-of-view.md (a history
    step) and bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md (a load). The real
    editor opens a, b, c and d, each its own color; the player scrolls (or not) and clicks a
    shown strip, then takes one step. Which animation each slot shows is read off the screen.
    A new canvas starts at the top too
    (bugs/2026-12-08-opening-a-file-kept-the-previous-files-scroll.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        ('scroll_offset', 'clicked_animation'),
        [
            pytest.param(0, 'b', id='at-the-top'),
            pytest.param(2, 'c', id='scrolled-to-the-bottom'),
            pytest.param(2, 'd', id='scrolled-to-the-bottom-on-the-last'),
        ],
    )
    @pytest.mark.parametrize(
        'step',
        [
            pytest.param(_append_an_animation, id='add'),
            pytest.param(_insert_after_the_selected_animation, id='insert'),
            pytest.param(_delete_the_selected_animation, id='delete-the-selected'),
            pytest.param(_delete_the_last_animation, id='delete-the-last'),
            pytest.param(_rename_the_selected_animation, id='rename'),
            pytest.param(_undo_an_insert, id='undo-an-insert'),
            pytest.param(_redo_an_insert, id='redo-an-insert'),
            pytest.param(_undo_a_delete, id='undo-a-delete'),
            pytest.param(_redo_a_delete, id='redo-a-delete'),
            pytest.param(_scroll_then_undo_an_insert, id='scroll-then-undo-an-insert'),
            pytest.param(_scroll_then_redo_an_insert, id='scroll-then-redo-an-insert'),
            pytest.param(_scroll_then_undo_a_delete, id='scroll-then-undo-a-delete'),
            pytest.param(_scroll_then_redo_a_delete, id='scroll-then-redo-a-delete'),
            pytest.param(_undo_an_append, id='undo-an-append'),
            pytest.param(_open_another_file, id='open-a-file'),
            pytest.param(_make_a_new_canvas, id='new-canvas'),
        ],
    )
    def test_the_selected_animation_is_in_a_shown_slot(
        self, tmp_path, scroll_offset, clicked_animation, step
    ):
        """The canvas's animation and the selection agree, its strip is on screen, no slot empty.

        A slot may be empty only when there are fewer strips than slots: on_sprite_loaded clamps the
        scroll a rebuild keeps
        (bugs/2026-12-08-the-ai-panel-was-placed-over-scrolled-film-strips.md), so undoing an append
        of the last strip, scrolled to the bottom, still shows two strips, not one.
        """
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            editor.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['a', 'b', 'c', 'd']
                )
            )
            running_editor.settle()
            slot_points = strip_slot_points(editor)
            editor.film_strip_scroll_offset = scroll_offset
            editor.update_film_strip_visibility()
            editor.on_film_strip_frame_selected(
                editor.film_strips[clicked_animation], clicked_animation, 0
            )
            running_editor.settle()

            step(running_editor, tmp_path)
            running_editor.settle()

            selected_animation = editor.selected_animation
            assert editor.canvas.current_animation == selected_animation
            shown = animations_shown_in_slots(editor, slot_points=slot_points)
            assert selected_animation in shown, (
                f'{selected_animation!r} is selected, the slots show {shown}'
            )
            strips_to_show = min(
                editor.max_visible_strips,
                len(editor.film_strip_coordinator.animation_names_in_order()),
            )
            assert None not in shown[:strips_to_show], f'a slot is empty: {shown}'


class TestAPaintUndoKeepsTheView:
    """An undo or redo that leaves the canvas on the same animation leaves the view where it is.

    The owner's rule (2026-12-08): undo and redo scroll only when the step changes which
    animation is on the canvas
    (bugs/2026-12-08-undo-and-redo-left-the-selected-animation-scrolled-out-of-view.md). A paint
    stroke's undo or redo keeps the player's scroll, and a controller's walked-to strip stays
    shown. The real editor opens a, b, c and d; the slots are read off the screen.
    """

    PAINT_COLOR = (10, 20, 30)

    @staticmethod
    def _open(manager, tmp_path):
        running_editor = UndoingEditor(manager)
        editor = running_editor.scene
        editor.load_opened_file(
            write_sprite_of_colored_animations(
                directory=tmp_path, animation_names=['a', 'b', 'c', 'd']
            )
        )
        running_editor.settle()
        return running_editor, strip_slot_points(editor)

    @staticmethod
    def _first_pixel_on_screen(running_editor: UndoingEditor) -> tuple[int, int, int]:
        """The color the screen shows at the center of the canvas's pixel (0, 0).

        Returns:
            tuple[int, int, int]: The color.

        """
        canvas = running_editor.scene.canvas
        return running_editor.canvas_screen_rgb(
            x=canvas.pixel_width // 2, y=canvas.pixel_height // 2
        )

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('history_step', ['undo', 'redo'])
    def test_a_rename_step_from_a_scrolled_view_keeps_the_view(self, tmp_path, history_step):
        """Rename a to z, scroll to the bottom, undo (or undo, scroll, redo): c and d stay shown.

        A rename's undo changes the canvas animation's name, not the animation: the view stays
        (the Ledger's ruling on the owner's "only when the animation on the canvas changes").
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open(manager, tmp_path)
            editor = running_editor.scene
            editor.on_animation_rename('a', 'z')
            running_editor.settle()
            if history_step == 'redo':
                running_editor.press_with_control(pygame.K_z)
            editor.film_strip_scroll_offset = 2
            editor.update_film_strip_visibility()
            running_editor.settle()

            running_editor.press_with_control(pygame.K_z if history_step == 'undo' else pygame.K_y)

            assert editor.canvas.current_animation == ('a' if history_step == 'undo' else 'z')
            assert editor.film_strip_scroll_offset == 2
            assert animations_shown_in_slots(editor, slot_points=slot_points) == ['c', 'd']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('history_step', ['undo', 'redo'])
    @pytest.mark.parametrize('frame_step', ['add', 'delete'])
    def test_a_frame_step_from_a_scrolled_view_keeps_the_view(
        self, tmp_path, frame_step, history_step
    ):
        """Add (or delete) a frame of a, scroll to the bottom, undo or redo: c and d stay shown.

        The canvas stays on a, whose frame list the step edits in place: the rule compares the
        list itself (`_frames_of_the_canvas_animation`), so a frame editor that rebuilt the list
        would scroll the view as if the animation had changed.
        """
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open(manager, tmp_path)
            editor = running_editor.scene
            running_editor.click_tab(animation='a', tab_class_name='FilmTabWidget')
            if frame_step == 'delete':
                running_editor.strip_sprite('a').film_strip_widget._remove_frame('a', 1)
                running_editor.settle()
            frame_count_after_the_step = len(editor.canvas.animated_sprite.animation_data['a'])
            if history_step == 'redo':
                running_editor.press_with_control(pygame.K_z)
            editor.film_strip_scroll_offset = 2
            editor.update_film_strip_visibility()
            running_editor.settle()

            running_editor.press_with_control(pygame.K_z if history_step == 'undo' else pygame.K_y)

            frame_count = len(editor.canvas.animated_sprite.animation_data['a'])
            if history_step == 'undo':
                assert frame_count != frame_count_after_the_step
            else:
                assert frame_count == frame_count_after_the_step
            assert editor.canvas.current_animation == 'a'
            assert editor.film_strip_scroll_offset == 2
            assert animations_shown_in_slots(editor, slot_points=slot_points) == ['c', 'd']

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('history_step', ['undo', 'redo'])
    def test_a_paint_step_from_a_scrolled_view_keeps_the_view(self, tmp_path, history_step):
        """Paint on a, scroll to the bottom, undo (or undo, scroll, redo): c and d stay shown."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open(manager, tmp_path)
            editor = running_editor.scene
            painted_before = self._first_pixel_on_screen(running_editor)
            running_editor.paint(x=0, y=0, color=self.PAINT_COLOR)
            assert self._first_pixel_on_screen(running_editor) == self.PAINT_COLOR
            if history_step == 'redo':
                running_editor.press_with_control(pygame.K_z)
            editor.film_strip_scroll_offset = 2
            editor.update_film_strip_visibility()
            running_editor.settle()

            running_editor.press_with_control(pygame.K_z if history_step == 'undo' else pygame.K_y)

            expected_pixel = painted_before if history_step == 'undo' else self.PAINT_COLOR
            assert self._first_pixel_on_screen(running_editor) == expected_pixel
            assert editor.canvas.current_animation == 'a'
            assert editor.film_strip_scroll_offset == 2
            assert animations_shown_in_slots(editor, slot_points=slot_points) == ['c', 'd']

    @pytest.mark.draws_frames
    def test_a_paint_undo_keeps_a_controllers_strip_shown(self, tmp_path):
        """Paint on a, a controller walks to d (the view follows it), undo: d stays shown."""
        with running_editor_manager() as manager:
            running_editor, slot_points = self._open(manager, tmp_path)
            editor = running_editor.scene
            running_editor.paint(x=0, y=0, color=self.PAINT_COLOR)
            selection = ControllerSelection(controller_id=0, instance_id=10)
            selection.set_selection('a', 0)
            selection.activate()
            editor.controller_selections[0] = selection
            for _ in range(3):
                editor.controller_handler.film_strip.multi_controller_next_animation(
                    controller_id=0
                )
            running_editor.settle()
            assert selection.get_animation() == 'd'
            assert animations_shown_in_slots(editor, slot_points=slot_points) == ['c', 'd']

            running_editor.press_with_control(pygame.K_z)

            assert editor.canvas.current_animation == 'a'
            assert selection.get_animation() == 'd'
            assert animations_shown_in_slots(editor, slot_points=slot_points) == ['c', 'd']


# ---------------------------------------------------------------------------
# Deleting animations
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteAnimation:
    """delete_animation removes an animation once confirmed."""

    def test_unknown_animation_deletes_nothing(self, bitmap_editor, tmp_path):
        """A confirmed delete of an animation the sprite does not have changes nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        selected_before = bitmap_editor.selected_animation
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        coordinator.delete_animation('missing', confirmed=True)

        assert bitmap_editor.selected_animation == selected_before
        assert list(bitmap_editor.film_strips) == ['idle', 'walk']
        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.film_strip_coordinator',
        'Cannot delete the last remaining animation',
    )
    def test_last_animation_is_kept(self, bitmap_editor, tmp_path):
        """The only animation cannot be deleted."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator.delete_animation('idle', confirmed=True)

        assert _animation_names(bitmap_editor) == ['idle']

    def test_unknown_animation_is_ignored(self, bitmap_editor, tmp_path):
        """A confirmed delete of a missing animation changes nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator.delete_animation('missing', confirmed=True)

        assert _animation_names(bitmap_editor) == ['idle', 'walk']

    def test_unconfirmed_delete_asks_first(self, bitmap_editor, tmp_path):
        """Without confirmation the dialog for that animation opens and nothing is deleted yet."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator.delete_animation('walk')

        dialog = bitmap_editor.next_scene
        assert isinstance(dialog, DeleteAnimationDialogScene)
        assert dialog.animation_name == 'walk'
        assert _animation_names(bitmap_editor) == ['idle', 'walk']

    def test_confirmed_delete_selects_the_previous_frame_and_rebuilds_strips(
        self, bitmap_editor, tmp_path
    ):
        """With frame 2 selected, frame 1 of the first remaining animation is selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 3, 'walk': 3})
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 2

        coordinator.delete_animation('walk', confirmed=True)

        assert _animation_names(bitmap_editor) == ['idle']
        assert bitmap_editor.selected_animation == 'idle'
        assert list(bitmap_editor.film_strips) == ['idle']
        assert _top_undo_command(bitmap_editor, AnimationDeleteCommand).animation_name == 'walk'
        # BUGS.md #99: rebuilding the strips reset the selection to frame 0 afterwards
        assert bitmap_editor.selected_frame == 1
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'idle',
            1,
        )

    def test_confirmed_delete_is_one_undo_step(self, bitmap_editor, tmp_path):
        """A confirmed delete records one AnimationDeleteCommand with the deleted frames."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2, 'walk': 1})
        bitmap_editor.selected_frame = 0

        coordinator.delete_animation('idle', confirmed=True)

        assert _animation_names(bitmap_editor) == ['walk']
        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 0
        command = _top_undo_command(bitmap_editor, AnimationDeleteCommand)
        assert command.animation_name == 'idle'

    def test_select_after_deletion_clamps_to_the_last_frame(self, bitmap_editor, tmp_path):
        """A selected frame past the remaining animation's end is clamped."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2})
        bitmap_editor.selected_frame = 5

        coordinator._select_animation_after_deletion(['idle'], 'walk')

        assert bitmap_editor.selected_frame == 1
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'idle',
            1,
        )


# ---------------------------------------------------------------------------
# Confirmation dialogs
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_delete_animation_dialog_opens_from_a_new_coordinator(bitmap_editor, tmp_path):
    """An unconfirmed delete on a freshly built coordinator opens the dialog (BUGS.md #90)."""
    coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

    coordinator.delete_animation('walk')

    assert isinstance(bitmap_editor.next_scene, DeleteAnimationDialogScene)
    assert _animation_names(bitmap_editor) == ['idle', 'walk']


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
def test_delete_frame_dialog_opens_from_a_new_coordinator(bitmap_editor, tmp_path):
    """Asking to delete a frame on a freshly built coordinator opens the dialog (BUGS.md #90)."""
    coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})

    coordinator.show_delete_frame_confirmation('walk', 1)

    assert isinstance(bitmap_editor.next_scene, DeleteFrameDialogScene)
    assert len(bitmap_editor.canvas.animated_sprite.animation_data['walk']) == 2


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteAnimationConfirmation:
    """The delete animation dialog deletes on confirm and resets tabs on cancel."""

    def _open_dialog(self, editor, tmp_path):
        """Open the dialog on an editor with two animations.

        Returns:
            DeleteAnimationDialogScene: The dialog, the editor's next scene.

        """
        coordinator = _open(editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator._show_delete_animation_confirmation('walk')

        dialog = editor.next_scene
        assert isinstance(dialog, DeleteAnimationDialogScene)
        return dialog

    def test_dialog_is_shown_over_the_screenshot(self, bitmap_editor, tmp_path):
        """The dialog names the animation, is the editor's next scene and shows its screenshot."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)

        assert dialog.animation_name == 'walk'
        assert dialog.previous_scene is bitmap_editor
        assert pygame.image.tobytes(dialog.background, 'RGB') == pygame.image.tobytes(
            bitmap_editor.screenshot, 'RGB'
        )

    def test_confirm_deletes_the_animation(self, bitmap_editor, tmp_path):
        """Confirming deletes the animation."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)

        dialog.on_confirm_callback()

        assert _animation_names(bitmap_editor) == ['idle']

    def test_cancel_resets_the_tab_states(self, bitmap_editor, tmp_path):
        """Cancelling keeps the animation and resets every strip's tabs."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)
        walk_widget = _widget(bitmap_editor, 'walk')
        idle_widget = _widget(bitmap_editor, 'idle')
        for widget in (walk_widget, idle_widget):
            for tab in widget.film_tabs:
                tab.is_hovered = True
        _clear_redraw_marks(bitmap_editor)
        # A strip sprite without a widget is skipped
        _sprite_of(bitmap_editor, 'idle').film_strip_widget = None

        required(dialog.on_cancel_callback, what='the cancel callback')()

        assert not any(tab.is_hovered for tab in walk_widget.film_tabs)
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert all(tab.is_hovered for tab in idle_widget.film_tabs)
        assert _sprite_of(bitmap_editor, 'idle').dirty == 0
        assert _animation_names(bitmap_editor) == ['idle', 'walk']


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestDeleteFrameConfirmation:
    """The delete frame dialog removes the frame on confirm and clears hover on cancel."""

    def _open_dialog(self, editor, tmp_path):
        """Open the dialog for walk[1].

        Returns:
            DeleteFrameDialogScene: The dialog, the editor's next scene.

        """
        coordinator = _open(editor, tmp_path, {'walk': 2})

        coordinator.show_delete_frame_confirmation('walk', 1)

        dialog = editor.next_scene
        assert isinstance(dialog, DeleteFrameDialogScene)
        return dialog

    def _frame_count(self, editor):
        """Return how many frames the walk strip plays.

        Returns:
            int: The strip's own frame count.

        """
        return len(_strip_animated_sprite(_widget(editor, 'walk')).animation_data['walk'])

    def test_dialog_is_shown(self, bitmap_editor, tmp_path):
        """The dialog names the frame and is the editor's next scene."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)

        assert dialog.frame_index == 1
        assert dialog.animation_name == 'walk'
        assert bitmap_editor.next_scene is dialog

    def test_confirm_removes_the_frame(self, bitmap_editor, tmp_path):
        """Confirming removes the frame from the strip."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)

        dialog.on_confirm_callback()

        assert self._frame_count(bitmap_editor) == 1

    def test_cancel_clears_the_removal_hover(self, bitmap_editor, tmp_path):
        """Cancelling clears the hovered removal button and redraws the strip."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)
        widget = _widget(bitmap_editor, 'walk')
        widget.hovered_removal_button = ('walk', 1)
        _clear_redraw_marks(bitmap_editor)

        required(dialog.on_cancel_callback, what='the cancel callback')()

        assert widget.hovered_removal_button is None
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert self._frame_count(bitmap_editor) == 2

    def test_callbacks_do_nothing_for_a_strip_without_a_widget(self, bitmap_editor, tmp_path):
        """With the strip's widget gone, confirm and cancel change nothing."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)
        widget = _widget(bitmap_editor, 'walk')
        _sprite_of(bitmap_editor, 'walk').film_strip_widget = None
        widget.hovered_removal_button = ('walk', 1)

        dialog.on_confirm_callback()
        required(dialog.on_cancel_callback, what='the cancel callback')()

        assert self._frame_count(bitmap_editor) == 2
        assert widget.hovered_removal_button == ('walk', 1)

    def test_callbacks_do_nothing_for_a_removed_strip(self, bitmap_editor, tmp_path):
        """With the strip gone, confirm and cancel change nothing."""
        dialog = self._open_dialog(bitmap_editor, tmp_path)
        widget = _widget(bitmap_editor, 'walk')
        widget.hovered_removal_button = ('walk', 1)
        del bitmap_editor.film_strip_sprites['walk']

        dialog.on_confirm_callback()
        required(dialog.on_cancel_callback, what='the cancel callback')()

        assert self._frame_count(bitmap_editor) == 2
        assert widget.hovered_removal_button == ('walk', 1)


class TestADeleteDialogsClickIsTheDialogsAlone:
    """After a delete dialog's Cancel or Confirm, the editor has the keyboard, not its prompt box.

    The click's generic release once reached the editor, which gave the focus to the AI prompt
    box: the next keys were typed there and Ctrl+Z undid nothing
    (bugs/2026-12-14-built-in-scenes-raise-on-events-they-do-not-use.md).
    """

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('moved_while_pressed', [False, True], ids=['click', 'drag'])
    @pytest.mark.parametrize('answer', ['cancel', 'confirm'])
    @pytest.mark.parametrize('deleting', ['frame', 'animation'])
    def test_the_prompt_box_stays_inactive_and_control_z_undoes(
        self, deleting, answer, moved_while_pressed
    ):
        with running_editor_manager() as manager:
            running_editor = UndoingEditor(manager)
            editor = running_editor.scene
            running_editor.paint(x=1, y=1, color=(200, 30, 40))
            # A second frame or animation: the only one cannot be deleted
            running_editor.click_tab(
                animation=editor.canvas.current_animation,
                tab_class_name='FilmTabWidget' if deleting == 'frame' else 'FilmStripTab',
            )
            animation = editor.canvas.current_animation
            if deleting == 'frame':
                editor.film_strip_coordinator.show_delete_frame_confirmation(animation, 0)
            else:
                editor.film_strip_coordinator._show_delete_animation_confirmation(animation)
            running_editor.settle()
            dialog_scene = running_editor.manager.active_scene
            assert isinstance(dialog_scene, DeleteFrameDialogScene | DeleteAnimationDialogScene)
            dialog = dialog_scene.dialog
            dialog.input_box.text = 'YES' if deleting == 'frame' else animation
            button = dialog.cancel_button if answer == 'cancel' else dialog.confirm_button
            x, y = button.rect.center

            pressed = pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(x, y), button=1)
            moved = pygame.event.Event(
                pygame.MOUSEMOTION, pos=(x + 2, y), rel=(2, 0), buttons=(1, 0, 0)
            )
            running_editor.run_frame(pressed, *([moved] if moved_while_pressed else []))
            running_editor.run_frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=(x, y), button=1))
            running_editor.settle()

            assert running_editor.manager.active_scene is editor
            assert editor.debug_text.is_active is False
            undo_steps, state = running_editor.undo_steps(), running_editor.state()
            running_editor.press_with_control(pygame.K_z)
            assert running_editor.undo_steps() < undo_steps
            assert running_editor.state() != state


# ---------------------------------------------------------------------------
# Drag scrolling
# ---------------------------------------------------------------------------


class TestFilmStripDragScroll:
    """handle_film_strip_drag_scroll scrolls one strip per 100 pixels dragged."""

    def test_drag_without_start_offset_does_nothing(self, bitmap_editor, tmp_path):
        """A drag with no recorded start offset leaves the scroll alone."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 0

        coordinator.handle_film_strip_drag_scroll(2 * DRAG_PIXELS_PER_STRIP + 50)

        assert bitmap_editor.film_strip_scroll_offset == 0

    def test_drag_past_the_last_page_is_clamped(self, bitmap_editor, tmp_path):
        """With one animation, a drag of three strips leaves the offset at 0."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 0
        bitmap_editor.film_strip_drag_start_offset = 0

        coordinator.handle_film_strip_drag_scroll(3 * DRAG_PIXELS_PER_STRIP + 50)

        assert bitmap_editor.film_strip_scroll_offset == 0

    def test_small_drag_keeps_the_offset(self, bitmap_editor, tmp_path):
        """A drag shorter than one strip does not scroll."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 100
        bitmap_editor.film_strip_drag_start_offset = 0

        coordinator.handle_film_strip_drag_scroll(150)

        assert bitmap_editor.film_strip_scroll_offset == 0


# ---------------------------------------------------------------------------
# Loading sprites
# ---------------------------------------------------------------------------


class TestOnSpriteLoaded:
    """on_sprite_loaded replaces the strips with ones for the loaded sprite."""

    def test_loaded_sprite_replaces_strips_and_keeps_active_controllers(
        self, bitmap_editor, tmp_path, mocker
    ):
        """Old strips go, new ones come, and active controller selections are kept."""
        old_strip_sprite = _sprite_of(bitmap_editor, 'strip_1')
        active_selection = ControllerSelection(0, 10)
        active_selection.activate()
        active_selection.set_selection('strip_1', 0)
        bitmap_editor.controller_selections = {0: active_selection, 1: ControllerSelection(1, 11)}
        # What the coordinator hands the controller system is the call itself: the selections
        # it kept for the strips about to be rebuilt
        reinitialize = mocker.spy(
            bitmap_editor.controller_handler, 'reinitialize_multi_controller_system'
        )

        # The canvas starts 32x32; the loaded sprite's frames are 4x4
        open_sprite(editor=bitmap_editor, directory=tmp_path, frame_counts={'run': 2, 'jump': 1})

        assert list(bitmap_editor.film_strips) == ['run', 'jump']
        assert not old_strip_sprite.alive()
        assert _animation_names(bitmap_editor) == ['run', 'jump']
        assert (bitmap_editor.canvas.pixels_across, bitmap_editor.canvas.pixels_tall) == (
            FRAME_WIDTH,
            FRAME_HEIGHT,
        )
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'run',
            0,
        )
        assert bitmap_editor.selected_animation == 'run'
        assert bitmap_editor.selected_frame == 0
        reinitialize.assert_called_with({0: ('strip_1', 0)})
        assert bitmap_editor.controller_selections[0].is_active()
        assert not bitmap_editor.controller_selections[1].is_active()

    def test_sprite_without_animations_keeps_nothing(self, bitmap_editor, tmp_path):
        """A loaded sprite with no animations clears the old strips and makes none."""
        coordinator = _open(bitmap_editor, tmp_path, {'old': 1})
        old_strip_sprite = _sprite_of(bitmap_editor, 'old')
        empty_sprite = AnimatedSprite()

        coordinator.on_sprite_loaded(empty_sprite)

        assert bitmap_editor.film_strips == {}
        assert not old_strip_sprite.alive()
        assert bitmap_editor.canvas.animated_sprite is not empty_sprite


# ---------------------------------------------------------------------------
# Frame selection
# ---------------------------------------------------------------------------


class TestOnFilmStripFrameSelected:
    """on_film_strip_frame_selected makes the clicked frame the selection."""

    def test_selection_of_a_strip_no_longer_listed(self, bitmap_editor, tmp_path):
        """A strip missing from the editor's strips still selects its frame, on the canvas too."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        widget = _widget(bitmap_editor, 'walk')
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None

        coordinator.on_film_strip_frame_selected(widget, 'walk', 2)

        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 2
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'walk',
            2,
        )
        assert coordinator.selected_strip is widget

    def test_unregistered_widget_is_still_selected(self, bitmap_editor, tmp_path):
        """A widget not in the strips selects its frame on the canvas."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 3, 'stray': 1})
        stray_widget = bitmap_editor.film_strips.pop('stray')

        coordinator.on_film_strip_frame_selected(stray_widget, 'walk', 2)

        assert bitmap_editor.canvas.current_frame == 2
        assert _widget(bitmap_editor, 'walk').is_selected is True
        assert _widget(bitmap_editor, 'walk').selected_frame == 2
        assert coordinator.selected_strip is stray_widget


# ---------------------------------------------------------------------------
# Renaming
# ---------------------------------------------------------------------------


class TestOnAnimationRename:
    """on_animation_rename renames the animation everywhere it is keyed."""

    def test_rename_moves_strips_selection_and_history(self, bitmap_editor, tmp_path):
        """The sprite, strips, sprites, selection and undo history follow the new name."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 2})
        bitmap_editor.selected_animation = 'walk'
        walk_widget = _widget(bitmap_editor, 'walk')

        coordinator.on_animation_rename('walk', 'stroll')

        assert _animation_names(bitmap_editor) == ['idle', 'stroll']
        assert list(bitmap_editor.film_strips) == ['idle', 'stroll']
        assert _widget(bitmap_editor, 'stroll') is walk_widget
        assert 'stroll' in bitmap_editor.film_strip_sprites
        walk_sprite = _strip_animated_sprite(walk_widget)
        assert list(walk_sprite.animation_data) == ['stroll']
        assert walk_sprite.frame_manager.current_animation == 'stroll'
        assert bitmap_editor.selected_animation == 'stroll'
        assert _sprite_of(bitmap_editor, 'stroll').rect.size == walk_widget.rect.size
        assert _top_undo_command(bitmap_editor, AnimationRenameCommand).new_name == 'stroll'

    def test_rename_of_an_unselected_animation_keeps_the_selection(self, bitmap_editor, tmp_path):
        """Renaming an animation that is not selected leaves the selection where it is."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 2})
        bitmap_editor.selected_animation = 'idle'

        coordinator.on_animation_rename('walk', 'stroll')

        assert bitmap_editor.selected_animation == 'idle'
        assert list(bitmap_editor.film_strips) == ['idle', 'stroll']

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.film_strip_coordinator',
        "BitmapEditorScene: Cannot rename 'walk' to 'idle': that animation",
    )
    def test_rename_onto_an_existing_animation_is_refused(self, bitmap_editor, tmp_path):
        """Renaming onto a taken name keeps both animations."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 2})

        coordinator.on_animation_rename('walk', 'idle')

        assert _animation_names(bitmap_editor) == ['idle', 'walk']
        assert len(bitmap_editor.canvas.animated_sprite.animation_data['walk']) == 2

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('renamed', ['walk', 'run', 'jump'])
    def test_the_strips_keep_the_sprites_order_after_a_rename(self, tmp_path, renamed):
        """Renaming an animation anywhere keeps its strip's slot on the screen, at every scroll.

        The readers (the strips shown, controller navigation and scrolling) take the order from
        the sprite: renaming one must not move it
        (bugs/2026-12-07-renaming-an-animation-moved-its-film-strip-to-the-end-of-the-order.md).
        """
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            editor.load_opened_file(
                write_sprite_of_colored_animations(
                    directory=tmp_path, animation_names=['walk', 'run', 'jump']
                )
            )
            running_editor.settle()
            slot_points = strip_slot_points(editor)

            editor.film_strip_coordinator.on_animation_rename(renamed, 'renamed')
            running_editor.settle()

            expected = ['renamed' if name == renamed else name for name in ('walk', 'run', 'jump')]
            assert _animation_names(editor) == expected
            assert sorted(editor.film_strips) == sorted(expected)
            assert sorted(editor.film_strip_sprites) == sorted(expected)
            for offset in (0, 1):
                editor.film_strip_scroll_offset = offset
                editor.update_film_strip_visibility()
                running_editor.settle()
                shown = animations_shown_in_slots(editor, slot_points=slot_points)
                assert shown == expected[offset : offset + 2]

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.film_strip_coordinator',
        "BitmapEditorScene: Animation 'missing' not found for renaming",
    )
    def test_rename_of_a_missing_animation_changes_nothing(self, bitmap_editor, tmp_path):
        """Renaming an unknown animation keeps the strips."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator.on_animation_rename('missing', 'other')

        assert list(bitmap_editor.film_strips) == ['idle']

    def test_rename_follows_the_selection_to_the_new_name(self, bitmap_editor, tmp_path):
        """The editor's selected animation moves to the new name with the strip."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        bitmap_editor.selected_animation = 'walk'
        _clear_redraw_marks(bitmap_editor)

        coordinator.on_animation_rename('walk', 'stroll')

        assert bitmap_editor.selected_animation == 'stroll'
        assert list(bitmap_editor.film_strips) == ['stroll']
        assert _widget(bitmap_editor, 'stroll').force_redraw

    def test_rename_of_a_strip_not_in_the_dictionary(self, bitmap_editor, tmp_path):
        """Renaming with no strip for the animation still renames the sprite."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        bitmap_editor.film_strips = {}

        coordinator._rename_in_film_strips_dict('walk', 'stroll')
        coordinator.on_animation_rename('walk', 'stroll')

        assert _animation_names(bitmap_editor) == ['stroll']
        assert bitmap_editor.film_strips == {}

    def test_widget_internals_follow_only_a_matching_sprite(self, bitmap_editor, tmp_path):
        """A widget sprite without the old name, or never loaded from a file, is handled."""
        coordinator = _open(bitmap_editor, tmp_path, {'one': 1, 'two': 1, 'three': 1})
        unrelated_widget = _widget(bitmap_editor, 'one')
        unrelated_widget.animated_sprite = AnimatedSprite()
        unrelated_widget.animated_sprite.add_animation('other', [_make_frame()])
        frames = [_make_frame()]
        unordered_sprite = AnimatedSprite()
        unordered_sprite.add_animation('walk', frames)
        unordered_widget = _widget(bitmap_editor, 'two')
        unordered_widget.animated_sprite = unordered_sprite
        other_current_sprite = AnimatedSprite()
        other_current_sprite.add_animation('idle', [_make_frame()])
        other_current_sprite.add_animation('walk', [_make_frame()])
        other_current_sprite.set_animation('idle')
        other_current_widget = _widget(bitmap_editor, 'three')
        other_current_widget.animated_sprite = other_current_sprite

        coordinator._rename_film_strip_widget_internals(unrelated_widget, 'walk', 'stroll')
        coordinator._rename_film_strip_widget_internals(unordered_widget, 'walk', 'stroll')
        coordinator._rename_film_strip_widget_internals(other_current_widget, 'walk', 'stroll')

        assert list(_strip_animated_sprite(unrelated_widget).animation_data) == ['other']
        assert unordered_sprite.animation_data == {'stroll': frames}
        assert other_current_sprite.frame_manager.current_animation == 'idle'
        # The other animation stays, in its place (BUGS.md #178 item 21)
        assert other_current_sprite.animation_order == ['idle', 'stroll']

    def test_rename_tracking_records_one_undo_step(self, bitmap_editor, tmp_path):
        """Tracking a rename adds exactly one step to the undo history."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        undo_steps_before = len(bitmap_editor.undo_redo_manager.undo_stack)

        coordinator._track_animation_rename_for_undo(old_name='walk', new_name='stroll')

        assert len(bitmap_editor.undo_redo_manager.undo_stack) == undo_steps_before + 1

    def test_mark_all_dirty_reaches_strip_sprites_and_their_animations(
        self, bitmap_editor, tmp_path
    ):
        """Each strip, its sprite and its animated sprite are marked for redraw."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'loose': 1, 'bare': 1})
        # A strip with no entry in the sprites dictionary is still marked (its widget's own), and
        # one with no animated sprite has none to mark
        del bitmap_editor.film_strip_sprites['loose']
        _widget(bitmap_editor, 'bare').animated_sprite = None
        _clear_redraw_marks(bitmap_editor)

        coordinator._mark_all_film_strips_dirty()

        walk_widget = _widget(bitmap_editor, 'walk')
        assert walk_widget.force_redraw
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert _strip_animated_sprite(walk_widget).dirty == 1
        assert _widget(bitmap_editor, 'loose').force_redraw
        assert _widget(bitmap_editor, 'bare').force_redraw


# ---------------------------------------------------------------------------
# Frame insertion and removal notifications
# ---------------------------------------------------------------------------


class TestOnFrameInserted:
    """on_frame_inserted selects the new frame in its animation."""

    def test_new_frame_is_selected_in_its_strip(self, bitmap_editor, tmp_path):
        """The current animation's strip selects the new frame; others only redraw."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 3})
        bitmap_editor.selected_animation = 'walk'
        _clear_redraw_marks(bitmap_editor)

        coordinator.on_frame_inserted('walk', 2)

        assert bitmap_editor.canvas.current_frame == 2
        assert bitmap_editor.selected_frame == 2
        walk_widget = _widget(bitmap_editor, 'walk')
        assert walk_widget.selected_frame == 2
        assert _widget(bitmap_editor, 'idle').selected_frame == 0
        assert _widget(bitmap_editor, 'idle').force_redraw
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert _strip_animated_sprite(walk_widget).dirty == 1

    def test_strips_without_sprites_or_animated_sprites_still_redraw(self, bitmap_editor, tmp_path):
        """A strip with no sprite entry, or no animated sprite, is marked as far as it can be."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'loose': 1, 'bare': 1})
        del bitmap_editor.film_strip_sprites['loose']
        _widget(bitmap_editor, 'bare').animated_sprite = None
        bitmap_editor.selected_animation = 'walk'
        _clear_redraw_marks(bitmap_editor)

        coordinator.on_frame_inserted('walk', 1)

        assert _widget(bitmap_editor, 'loose').force_redraw
        assert _widget(bitmap_editor, 'bare').force_redraw
        assert _sprite_of(bitmap_editor, 'bare').dirty == 1

    def test_insert_without_strips_selects_on_the_canvas(self, bitmap_editor, tmp_path):
        """With no strips to update, the canvas still shows the new frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = 'walk'

        coordinator.on_frame_inserted('walk', 2)

        assert bitmap_editor.canvas.current_frame == 2
        assert bitmap_editor.selected_frame == 2

    def test_insert_in_another_animation_keeps_the_canvas(self, bitmap_editor, tmp_path):
        """A frame added to an unselected animation does not move the canvas."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2, 'other': 1})
        bitmap_editor.selected_animation = 'other'

        coordinator.on_frame_inserted('idle', 1)

        assert bitmap_editor.canvas.current_frame == 0


class TestOnFrameRemoved:
    """on_frame_removed moves the selection back one frame."""

    def test_selection_moves_back_and_strip_follows(self, bitmap_editor, tmp_path):
        """Removing frame 1 with frame 2 selected selects frame 1."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'idle': 1})
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 2
        _clear_redraw_marks(bitmap_editor)

        coordinator.on_frame_removed('walk', 1)

        assert bitmap_editor.selected_frame == 1
        assert bitmap_editor.canvas.current_frame == 1
        walk_widget = _widget(bitmap_editor, 'walk')
        assert walk_widget.selected_frame == 1
        assert _widget(bitmap_editor, 'idle').force_redraw
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert _strip_animated_sprite(walk_widget).dirty == 1

    def test_selection_in_an_animation_the_canvas_lacks_moves_back_unclamped(
        self, bitmap_editor, tmp_path
    ):
        """An animation not in the canvas sprite has no frame count to clamp to."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        bitmap_editor.selected_animation = 'missing'
        bitmap_editor.selected_frame = 3

        coordinator.on_frame_removed('missing', 0)

        # Moved back one, not clamped to a frame count; the canvas keeps its own animation
        assert bitmap_editor.selected_frame == 2
        assert bitmap_editor.canvas.current_animation == 'walk'

    def test_strips_without_sprites_or_animated_sprites_still_redraw(self, bitmap_editor, tmp_path):
        """A strip with no sprite entry, or no animated sprite, is marked as far as it can be."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'loose': 1, 'bare': 1})
        del bitmap_editor.film_strip_sprites['loose']
        _widget(bitmap_editor, 'bare').animated_sprite = None
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 1
        _clear_redraw_marks(bitmap_editor)

        coordinator.on_frame_removed('walk', 0)

        assert _widget(bitmap_editor, 'loose').force_redraw
        assert _widget(bitmap_editor, 'bare').force_redraw
        assert _sprite_of(bitmap_editor, 'bare').dirty == 1

    def test_selection_past_the_end_is_clamped(self, bitmap_editor, tmp_path):
        """A selection still past the end after the step back is clamped."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 5

        coordinator.on_frame_removed('walk', 0)

        assert bitmap_editor.selected_frame == 1

    def test_selection_at_frame_zero_stays_on_the_canvas(self, bitmap_editor, tmp_path):
        """Removing frame 0 while it is selected keeps frame 0, and the canvas shows it."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 0

        coordinator.on_frame_removed('walk', 0)

        assert bitmap_editor.selected_frame == 0
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'walk',
            0,
        )

    def test_canvas_error_falls_back_to_frame_zero(self, bitmap_editor, tmp_path, mocker):
        """If the canvas cannot show the adjusted frame, frame 0 is shown."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        canvas = bitmap_editor.canvas
        canvas.show_frame('walk', 2)
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 2
        real_show_frame = canvas.show_frame

        def show_frame_refusing_frame_one(animation, frame):
            """Fail for frame 1, like a stale canvas, and show any other frame.

            Raises:
                KeyError: For frame 1.

            """
            if frame == 1:
                raise KeyError(frame)
            real_show_frame(animation, frame)

        # An injected failure: the real canvas ignores a frame it does not have
        mocker.patch.object(canvas, 'show_frame', side_effect=show_frame_refusing_frame_one)

        coordinator.on_frame_removed('walk', 1)

        assert bitmap_editor.selected_frame == 0
        assert canvas.current_frame == 0

    def test_canvas_error_with_an_empty_animation_shows_nothing(
        self, bitmap_editor, tmp_path, mocker
    ):
        """The fallback skips showing frame 0 of an animation with no frames."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.canvas.animated_sprite.animation_data['walk'].clear()
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 1
        # An injected failure: a canvas that cannot show any frame
        show_frame = mocker.patch.object(bitmap_editor.canvas, 'show_frame', side_effect=IndexError)

        coordinator.on_frame_removed('walk', 0)

        assert bitmap_editor.selected_frame == 0
        # Only the one attempt at the adjusted frame: frame 0 of no frames is not shown
        assert show_frame.call_count == 1


# ---------------------------------------------------------------------------
# Switching strips and scrolling
# ---------------------------------------------------------------------------


class TestSwitchToFilmStrip:
    """switch_to_film_strip deselects the old strip and selects the new one."""

    def test_switch_moves_the_selection(self, bitmap_editor, tmp_path):
        """The previous strip is cleared and the new one shows the frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 3})
        idle_widget = _widget(bitmap_editor, 'idle')
        walk_widget = _widget(bitmap_editor, 'walk')
        coordinator.selected_strip = idle_widget
        idle_widget.is_selected = True
        _clear_redraw_marks(bitmap_editor)

        coordinator.switch_to_film_strip('walk', 2)

        assert idle_widget.is_selected is False
        assert idle_widget.current_animation == 'idle'
        assert _sprite_of(bitmap_editor, 'idle').dirty == 1
        assert _strip_animated_sprite(idle_widget).dirty == 1
        assert walk_widget.is_selected is True
        assert walk_widget.current_frame == 2
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert _strip_animated_sprite(walk_widget).dirty == 1
        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 2
        assert bitmap_editor.canvas.current_frame == 2
        assert coordinator.selected_strip is walk_widget

    def test_switch_from_and_to_strips_without_animated_sprites(self, bitmap_editor, tmp_path):
        """A previous strip with no sprite entry or animated sprite is cleared as it can be."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        idle_widget = _widget(bitmap_editor, 'idle')
        walk_widget = _widget(bitmap_editor, 'walk')
        idle_widget.animated_sprite = None
        walk_widget.animated_sprite = None
        del bitmap_editor.film_strip_sprites['idle']
        coordinator.selected_strip = idle_widget
        idle_widget.is_selected = True

        coordinator.switch_to_film_strip('walk', 0)

        assert idle_widget.is_selected is False
        assert walk_widget.is_selected is True
        assert coordinator.selected_strip is walk_widget

    def test_switch_to_a_missing_strip_only_deselects(self, bitmap_editor, tmp_path):
        """A missing strip leaves nothing selected and the selection unchanged."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'other': 1})
        old_widget = _widget(bitmap_editor, 'idle')
        old_widget.is_selected = True
        coordinator.selected_strip = old_widget
        selected_before = bitmap_editor.selected_animation
        _clear_redraw_marks(bitmap_editor)

        coordinator.switch_to_film_strip('missing')

        assert old_widget.is_selected is False
        assert bitmap_editor.selected_animation == selected_before
        assert _sprite_of(bitmap_editor, 'other').dirty == 0

    def test_switch_without_strip_sprites_still_shows_the_frame(self, bitmap_editor, tmp_path):
        """With no strip sprites left, the strip is still selected and the canvas follows."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'idle': 1})
        widget = _widget(bitmap_editor, 'walk')
        coordinator.selected_strip = _widget(bitmap_editor, 'idle')
        bitmap_editor.film_strip_sprites.clear()

        coordinator.switch_to_film_strip('walk', 1)

        assert widget.is_selected is True
        assert bitmap_editor.selected_frame == 1
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            'walk',
            1,
        )


class TestScrollToCurrentAnimation:
    """scroll_to_current_animation brings the canvas animation into view."""

    def test_animation_above_the_view_scrolls_up(self, bitmap_editor, tmp_path):
        """An animation above the visible strips scrolls up to it."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        bitmap_editor.film_strip_scroll_offset = 2
        bitmap_editor.canvas.show_frame('a', 0)

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert bitmap_editor.selected_animation == 'a'
        assert _widget(bitmap_editor, 'a').current_animation == 'a'
        assert _widget(bitmap_editor, 'b').current_animation == 'b'

    def test_animation_below_the_view_scrolls_down(self, bitmap_editor, tmp_path):
        """An animation below the visible strips scrolls down to show it last."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1, 'd': 1})
        bitmap_editor.canvas.show_frame('d', 0)

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 2

    def test_visible_animation_keeps_the_scroll(self, bitmap_editor, tmp_path):
        """An already visible animation does not scroll."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.canvas.show_frame('b', 0)
        selected_before = bitmap_editor.selected_animation

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert bitmap_editor.selected_animation == selected_before

    @pytest.mark.parametrize('current_animation', ['', 'missing'])
    def test_no_or_unknown_animation_keeps_the_scroll(
        self, bitmap_editor, tmp_path, current_animation
    ):
        """With no current animation, or one not in the sprite, nothing scrolls."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.film_strip_scroll_offset = 1
        bitmap_editor.canvas.current_animation = current_animation

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 1

    def test_a_visible_animation_keeps_the_scroll(self, bitmap_editor, tmp_path):
        """The canvas's animation already in view scrolls nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.film_strip_scroll_offset = 0

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 0
        assert bitmap_editor.canvas.current_animation == 'a'


class TestScrollUpAndDown:
    """scroll_film_strips_up and scroll_film_strips_down move one strip."""

    def test_scroll_down_then_up(self, bitmap_editor, tmp_path):
        """Down moves to the last page and stops; up returns to the top and stops."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})

        coordinator.scroll_film_strips_down()
        coordinator.scroll_film_strips_down()
        offset_after_scrolling_down = bitmap_editor.film_strip_scroll_offset
        coordinator.scroll_film_strips_up()
        coordinator.scroll_film_strips_up()

        assert offset_after_scrolling_down == 1
        assert bitmap_editor.film_strip_scroll_offset == 0

    def test_scroll_down_with_every_strip_in_view_does_nothing(self, bitmap_editor, tmp_path):
        """With no more animations than the view shows there is nothing to scroll to."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1})

        coordinator.scroll_film_strips_down()

        assert bitmap_editor.film_strip_scroll_offset == 0


class TestSelectVisibleFilmStrips:
    """The first and last visible strips can be selected at frame 0."""

    @pytest.mark.parametrize(
        ('method_name', 'expected_animation'),
        [('_select_first_visible_film_strip', 'b'), ('_select_last_visible_film_strip', 'c')],
    )
    def test_visible_strip_is_selected(
        self, bitmap_editor, tmp_path, method_name, expected_animation
    ):
        """At offset 1 the first visible strip is b and the last is c."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.film_strip_scroll_offset = 1
        _clear_redraw_marks(bitmap_editor)

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation == expected_animation
        assert bitmap_editor.selected_frame == 0
        assert _widget(bitmap_editor, expected_animation).current_animation == expected_animation
        assert (bitmap_editor.canvas.current_animation, bitmap_editor.canvas.current_frame) == (
            expected_animation,
            0,
        )
        assert _widget(bitmap_editor, 'a').force_redraw

    @pytest.mark.parametrize(
        'method_name',
        ['_select_first_visible_film_strip', '_select_last_visible_film_strip'],
    )
    def test_the_canvas_order_is_used_and_a_missing_strip_is_skipped(
        self, bitmap_editor, tmp_path, method_name
    ):
        """The canvas sprite's order decides; an animation with no strip is still selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'only': 1, 'other': 1})
        expected_animation = {
            '_select_first_visible_film_strip': 'only',
            '_select_last_visible_film_strip': 'other',
        }[method_name]
        bitmap_editor.film_strips = {'unrelated': _widget(bitmap_editor, 'only')}
        bitmap_editor.selected_animation = None

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation == expected_animation
        assert bitmap_editor.canvas.current_animation == expected_animation

    @pytest.mark.parametrize(
        'method_name',
        ['_select_first_visible_film_strip', '_select_last_visible_film_strip'],
    )
    def test_offset_past_the_end_selects_nothing(self, bitmap_editor, tmp_path, method_name):
        """A scroll offset past every strip selects nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1})
        bitmap_editor.film_strip_scroll_offset = 4
        bitmap_editor.selected_animation = None

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation is None

    @pytest.mark.parametrize(
        'method_name',
        ['_select_first_visible_film_strip', '_select_last_visible_film_strip'],
    )
    def test_animation_without_a_strip_is_selected_on_the_canvas(
        self, bitmap_editor, tmp_path, method_name
    ):
        """An animation with no strip widget is still selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'a2': 1})
        bitmap_editor.canvas.animated_sprite.animation_data.pop('a2')
        bitmap_editor.film_strips = {'other': _widget(bitmap_editor, 'a')}
        bitmap_editor.selected_animation = None

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation == 'a'
        assert bitmap_editor.canvas.current_animation == 'a'

    @pytest.mark.parametrize(
        'method_name',
        ['_select_first_visible_film_strip', '_select_last_visible_film_strip'],
    )
    def test_no_strips_selects_nothing(self, bitmap_editor, tmp_path, method_name):
        """Without strips nothing is selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation is None


class TestNavigateFrame:
    """_navigate_frame steps through frames with wrapping."""

    def test_animation_without_frames_does_not_move(self, bitmap_editor, tmp_path):
        """An animation with no frames keeps the selection."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.canvas.animated_sprite.animation_data['walk'].clear()
        bitmap_editor.selected_animation = None
        bitmap_editor.selected_frame = 0

        coordinator._navigate_frame(1)

        assert bitmap_editor.selected_animation is None

    def test_navigation_without_strips_still_moves(self, bitmap_editor, tmp_path):
        """With no strips or strip sprites left the canvas still moves to the next frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        bitmap_editor.selected_frame = 2
        bitmap_editor.film_strips.clear()
        bitmap_editor.film_strip_sprites.clear()

        coordinator._navigate_frame(1)

        assert bitmap_editor.selected_frame == 0
        assert bitmap_editor.canvas.current_frame == 0


# ---------------------------------------------------------------------------
# Display updates
# ---------------------------------------------------------------------------


class TestUpdateFilmStripsForFrame:
    """update_film_strips_for_frame marks the visible strips for redraw."""

    def test_unknown_animation_still_redraws_visible_sprites(self, bitmap_editor, tmp_path):
        """An animation with no strip leaves strips alone but redraws visible sprites."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2, 'walk': 1, 'hidden': 1})
        assert _sprite_of(bitmap_editor, 'hidden').visible is False
        _clear_redraw_marks(bitmap_editor)

        coordinator.update_film_strips_for_frame('missing', 3)

        assert _widget(bitmap_editor, 'idle').current_frame == 0
        assert _sprite_of(bitmap_editor, 'idle').dirty == 1
        assert _sprite_of(bitmap_editor, 'hidden').dirty == 0

    def test_known_animation_without_strip_sprites(self, bitmap_editor, tmp_path):
        """The strip follows the frame, and scrolls to it, even with no strip sprites."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 8})
        bitmap_editor.film_strip_sprites = {}
        widget = _widget(bitmap_editor, 'idle')
        assert widget.scroll_offset == 0

        coordinator.update_film_strips_for_frame('idle', 6)

        assert widget.current_frame == 6
        assert widget.current_animation == 'idle'
        assert widget.scroll_offset > 0


class TestHiddenStripsAreNotUpdated:
    """Pixel, sprite and timing updates skip hidden strips."""

    def _open_with_hidden_strip(self, editor, tmp_path):
        """Open a sprite with one visible and one hidden strip.

        Returns:
            FilmStripCoordinator: The editor's coordinator.

        """
        coordinator = _open(editor, tmp_path, {'shown': 3, 'hidden': 3})
        _sprite_of(editor, 'hidden').visible = False
        _clear_redraw_marks(editor)
        return coordinator

    def test_pixel_update_skips_hidden_strips(self, bitmap_editor, tmp_path):
        """Only the visible strip is marked dirty."""
        coordinator = self._open_with_hidden_strip(bitmap_editor, tmp_path)

        coordinator.update_film_strips_for_pixel_update()

        assert _widget(bitmap_editor, 'shown').force_redraw
        assert not _widget(bitmap_editor, 'hidden').force_redraw

    def test_sprite_update_skips_hidden_strips(self, bitmap_editor, tmp_path, mocker):
        """Only the visible strip's layout is updated, and it is marked dirty."""
        coordinator = self._open_with_hidden_strip(bitmap_editor, tmp_path)
        # A layout update recalculates positions in place, leaving no state that tells one
        # recalculation from none: the call is the behavior
        shown_layout = mocker.spy(_widget(bitmap_editor, 'shown'), 'update_layout')
        hidden_layout = mocker.spy(_widget(bitmap_editor, 'hidden'), 'update_layout')

        coordinator.update_film_strips_for_animated_sprite_update()

        shown_layout.assert_called_once_with()
        hidden_layout.assert_not_called()
        assert _widget(bitmap_editor, 'shown').force_redraw
        assert not _widget(bitmap_editor, 'hidden').force_redraw

    def test_timing_update_advances_only_visible_strips(self, bitmap_editor, tmp_path):
        """Only the visible strip's animations advance, by the editor's dt."""
        coordinator = self._open_with_hidden_strip(bitmap_editor, tmp_path)
        # Longer than frame 0 lasts (0.3 seconds), shorter than frames 0 and 1 together
        bitmap_editor.dt = 0.4

        coordinator.update_film_strip_animation_timing()

        assert _strip_animated_sprite(_widget(bitmap_editor, 'shown')).current_frame == 1
        assert _strip_animated_sprite(_widget(bitmap_editor, 'hidden')).current_frame == 0

    def test_timing_update_without_strips_does_nothing(self, bitmap_editor):
        """Without strips there is nothing to update."""
        bitmap_editor.film_strips = {}

        bitmap_editor.film_strip_coordinator.update_film_strip_animation_timing()

        assert bitmap_editor.film_strips == {}


class TestUpdateFilmStripSelection:
    """_update_film_strip_selection needs a canvas."""

    def test_strips_of_other_animations_are_cleared(self, bitmap_editor, tmp_path):
        """Every strip keeps its own animation; the others' frame goes back to the first."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'idle': 1})
        bitmap_editor.canvas.show_frame('walk', 0)
        _widget(bitmap_editor, 'idle').current_frame = 1

        coordinator._update_film_strip_selection()

        assert _widget(bitmap_editor, 'walk').current_animation == 'walk'
        assert _widget(bitmap_editor, 'idle').current_animation == 'idle'
        assert _widget(bitmap_editor, 'idle').current_frame == 0


class TestClearFilmStripsForNewCanvas:
    """clear_film_strips_for_new_canvas removes old strips from their groups."""

    def test_old_strips_leave_their_groups_and_new_ones_are_made(self, bitmap_editor, tmp_path):
        """The old strip sprite is removed from all groups and a new strip is built."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'groupless': 1})
        old_strip_sprite = _sprite_of(bitmap_editor, 'idle')
        groupless_sprite = _sprite_of(bitmap_editor, 'groupless')
        groupless_sprite.kill()
        assert groupless_sprite.groups() == []

        coordinator.clear_film_strips_for_new_canvas()

        assert old_strip_sprite.groups() == []
        assert _sprite_of(bitmap_editor, 'idle') is not old_strip_sprite
        assert _sprite_of(bitmap_editor, 'groupless') is not groupless_sprite
        assert list(bitmap_editor.film_strips) == ['idle', 'groupless']


class TestRefreshAllFilmStripWidgets:
    """refresh_all_film_strip_widgets rebuilds every strip widget."""

    def test_legacy_widget_and_strip_sprites_are_refreshed(self, bitmap_editor, tmp_path):
        """The single legacy widget and each strip sprite's widget are rebuilt."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'legacy': 1, 'no_widget': 1})
        bitmap_editor.canvas.show_frame('walk', 1)
        # The legacy widget is a strip no sprite lists; a sprite whose widget is gone is skipped
        legacy_widget = _widget(bitmap_editor, 'legacy')
        del bitmap_editor.film_strip_sprites['legacy']
        bitmap_editor.film_strip_widget = legacy_widget
        _sprite_of(bitmap_editor, 'no_widget').film_strip_widget = None
        walk_widget = _widget(bitmap_editor, 'walk')
        legacy_tabs = list(legacy_widget.film_tabs)
        walk_tabs = list(walk_widget.film_tabs)
        _clear_redraw_marks(bitmap_editor)

        coordinator.refresh_all_film_strip_widgets('walk')

        assert legacy_widget.film_tabs != legacy_tabs
        assert legacy_widget.force_redraw
        assert walk_widget.film_tabs != walk_tabs
        assert walk_widget.current_frame == 1
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1
        assert _sprite_of(bitmap_editor, 'no_widget').dirty == 0


class TestEnsureDefaultAnimationExists:
    """_ensure_default_animation_exists gives an empty sprite one transparent frame."""

    def test_empty_sprite_gets_a_default_animation(self, bitmap_editor, tmp_path):
        """A sprite without animations gets 'default' with one canvas-sized frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        animated_sprite = AnimatedSprite()

        coordinator._ensure_default_animation_exists(animated_sprite)

        assert list(animated_sprite.animation_data) == ['default']
        default_frame = animated_sprite.animation_data['default'][0]
        assert default_frame.get_size() == (FRAME_WIDTH, FRAME_HEIGHT)
        assert default_frame.pixels == [TRANSPARENCY_KEY_COLOR] * (FRAME_WIDTH * FRAME_HEIGHT)
        assert animated_sprite.frame_manager.current_animation == 'default'

    def test_the_default_animation_is_saved_as_a_still_picture(self, bitmap_editor, tmp_path):
        """Nobody chose the name 'default', so it is not written down."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        animated_sprite = AnimatedSprite()

        coordinator._ensure_default_animation_exists(animated_sprite)

        assert '[[animation]]' not in animated_sprite.to_text()

    def test_sprite_with_animations_is_kept(self, bitmap_editor, tmp_path):
        """A sprite that has animations keeps them."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        animated_sprite = bitmap_editor.canvas.animated_sprite

        coordinator._ensure_default_animation_exists(animated_sprite)

        assert list(animated_sprite.animation_data) == ['walk']


class TestSelectInitialFilmStripWithoutStrips:
    """_select_initial_film_strip needs strips."""

    def test_no_strips_selects_nothing(self, bitmap_editor, tmp_path):
        """Without strips nothing is selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation is None


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestCancelWithoutStripSprites:
    """Cancelling the animation dialog with no strip sprites changes nothing."""

    def test_cancel_without_strip_sprites(self, bitmap_editor, tmp_path):
        """The cancel callback copes with an editor whose strip sprites are all gone."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1})
        coordinator._show_delete_animation_confirmation('a')
        dialog = bitmap_editor.next_scene
        assert isinstance(dialog, DeleteAnimationDialogScene)
        bitmap_editor.film_strip_sprites.clear()

        required(dialog.on_cancel_callback, what='the cancel callback')()

        assert _animation_names(bitmap_editor) == ['a', 'b']


class TestIsMouseInFilmStripArea:
    """is_mouse_in_film_strip_area hit-tests the strip sprites."""

    def test_point_inside_a_strip(self, bitmap_editor, tmp_path):
        """A point inside a strip sprite is in the area."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        inside = _sprite_of(bitmap_editor, 'walk').rect.center

        assert coordinator.is_mouse_in_film_strip_area(inside) is True

    def test_point_outside_every_strip(self, bitmap_editor, tmp_path):
        """A point outside every strip sprite is not in the area."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})

        assert coordinator.is_mouse_in_film_strip_area((10, 10)) is False


class TestDragScrollNotDragging:
    """handle_film_strip_drag_scroll ignores moves when not dragging."""

    def test_moves_without_a_drag_do_not_scroll(self, bitmap_editor, tmp_path):
        """Mouse motion with no drag in progress keeps the scroll."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.film_strip_drag_start_offset = 0

        coordinator.handle_film_strip_drag_scroll(500)

        assert bitmap_editor.film_strip_scroll_offset == 0

    def test_drag_scroll_is_clamped_to_the_last_page(self, bitmap_editor, tmp_path):
        """A long drag scrolls only as far as the last page of strips."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 0
        bitmap_editor.film_strip_drag_start_offset = 0

        coordinator.handle_film_strip_drag_scroll(900)

        assert bitmap_editor.film_strip_scroll_offset == 1


class TestRenameLayoutEdges:
    """Layout updates after a rename cope with plain widgets."""

    def test_strip_showing_another_animation_and_without_a_sprite(self, bitmap_editor, tmp_path):
        """A strip showing another animation keeps it; a missing sprite is skipped."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'idle': 1})
        widget = _widget(bitmap_editor, 'walk')
        widget.current_animation = 'idle'
        del bitmap_editor.film_strip_sprites['walk']

        coordinator._rename_in_film_strips_dict('walk', 'stroll')

        assert _widget(bitmap_editor, 'stroll') is widget
        assert 'walk' not in bitmap_editor.film_strips
        assert widget.current_animation == 'idle'
        assert 'stroll' not in bitmap_editor.film_strip_sprites


class TestUpdateFilmStripSelectionState:
    """update_film_strip_selection_state marks one strip selected."""

    def test_selected_strip_and_sprites_are_marked(self, bitmap_editor, tmp_path):
        """The selected strip gets the frame; sprites and animated sprites redraw."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 2, 'loose': 1})
        del bitmap_editor.film_strip_sprites['loose']
        _widget(bitmap_editor, 'idle').animated_sprite = None
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 1
        _widget(bitmap_editor, 'loose').current_animation = ''
        _widget(bitmap_editor, 'idle').is_selected = True
        _clear_redraw_marks(bitmap_editor)

        coordinator.update_film_strip_selection_state()

        walk_widget = _widget(bitmap_editor, 'walk')
        assert walk_widget.is_selected is True
        assert walk_widget.selected_frame == 1
        assert _widget(bitmap_editor, 'idle').is_selected is False
        assert _widget(bitmap_editor, 'loose').current_animation == 'loose'
        assert _sprite_of(bitmap_editor, 'idle').dirty == 1
        assert _strip_animated_sprite(walk_widget).dirty == 1


class TestNavigateFrameGuards:
    """_navigate_frame needs a canvas animation with frames."""

    def test_no_canvas_animation_does_not_move(self, bitmap_editor, tmp_path):
        """With no animation on the canvas nothing moves."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.selected_animation = None
        bitmap_editor.canvas.current_animation = ''

        coordinator._navigate_frame(1)

        assert bitmap_editor.selected_animation is None

    @pytest.mark.parametrize('current_animation', ['', 'missing'])
    def test_no_or_unknown_animation_does_not_move(
        self, bitmap_editor, tmp_path, current_animation
    ):
        """With no current animation, or one not in the sprite, nothing moves."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.canvas.current_animation = current_animation
        bitmap_editor.selected_animation = None

        coordinator._navigate_frame(1)

        assert bitmap_editor.selected_animation is None

    def test_previous_frame_wraps_and_updates_the_strip(self, bitmap_editor, tmp_path):
        """Stepping back from frame 0 wraps to the last frame in strip and sprite."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        bitmap_editor.selected_frame = 0
        _clear_redraw_marks(bitmap_editor)

        coordinator._navigate_frame(-1)

        assert bitmap_editor.selected_frame == 2
        assert bitmap_editor.canvas.current_frame == 2
        assert _widget(bitmap_editor, 'walk').current_frame == 2
        assert _widget(bitmap_editor, 'walk').force_redraw
        assert _sprite_of(bitmap_editor, 'walk').dirty == 1


class TestClearWithoutStrips:
    """clear_film_strips_for_new_canvas with no strips just builds new ones."""

    def test_new_strips_are_made(self, bitmap_editor, tmp_path):
        """With no old strips, strips for the canvas sprite are created."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        for strip_sprite in bitmap_editor.film_strip_sprites.values():
            strip_sprite.kill()
        bitmap_editor.film_strips = {}
        bitmap_editor.film_strip_sprites = {}

        coordinator.clear_film_strips_for_new_canvas()

        assert list(bitmap_editor.film_strips) == ['walk']


class TestRefreshWithoutLegacyWidget:
    """refresh_all_film_strip_widgets without the legacy widget."""

    def test_no_strip_sprites_does_nothing(self, bitmap_editor, tmp_path):
        """Without strip sprites nothing is refreshed."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        widget = _widget(bitmap_editor, 'walk')
        tabs_before = list(widget.film_tabs)
        bitmap_editor.film_strip_sprites = {}

        coordinator.refresh_all_film_strip_widgets('walk')

        assert widget.film_tabs == tabs_before

    def test_other_animation_keeps_the_frame_index(self, bitmap_editor, tmp_path):
        """Refreshing for another animation rebuilds but keeps the frame index."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.canvas.show_frame('walk', 1)
        widget = _widget(bitmap_editor, 'walk')
        widget.current_frame = 0
        tabs_before = list(widget.film_tabs)

        coordinator.refresh_all_film_strip_widgets('idle')

        assert widget.film_tabs != tabs_before
        assert widget.current_frame == 0


class TestCallsWithoutStrips:
    """Strip queries and updates with no strips at all."""

    def test_mouse_is_never_in_the_area(self, bitmap_editor, tmp_path):
        """With no strip sprites no point is in the film strip area."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        inside = _sprite_of(bitmap_editor, 'walk').rect.center
        bitmap_editor.film_strip_sprites = {}

        assert coordinator.is_mouse_in_film_strip_area(inside) is False

    def test_switch_without_a_previous_strip(self, bitmap_editor, tmp_path):
        """The first switch selects the strip without a previous one to clear."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        assert coordinator.selected_strip is None

        coordinator.switch_to_film_strip('walk', 1)

        assert _widget(bitmap_editor, 'walk').is_selected is True
        assert coordinator.selected_strip is _widget(bitmap_editor, 'walk')

    def test_frame_and_selection_updates_change_nothing(self, bitmap_editor, tmp_path):
        """Frame and selection updates with no strips leave the editor alone."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None

        coordinator.update_film_strips_for_frame('walk', 1)
        coordinator._update_film_strip_selection()

        assert bitmap_editor.film_strips == {}
        assert bitmap_editor.selected_animation is None


class TestLogFilmStripDebugState:
    """_log_film_strip_debug_state reports what the canvas offers for film strip creation."""

    def test_sprite_with_animations_logs_them(self, bitmap_editor, tmp_path, caplog):
        """A canvas sprite with animations has them logged."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'idle': 1})

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            coordinator._log_film_strip_debug_state()

        assert any(
            record.getMessage().startswith('DEBUG: self.editor.canvas.animated_sprite._animations:')
            for record in caplog.records
        )


# ---------------------------------------------------------------------------
# On the screen
# ---------------------------------------------------------------------------


@pytest.mark.draws_frames
class TestOnTheScreen:
    """What the player sees of the film strips follows what the coordinator does."""

    def _opened(self, manager, tmp_path):
        """Run the real editor with a sprite of three animations open, and let it settle.

        Returns:
            RunningEditor: The running editor.

        """
        running_editor = RunningEditor(manager)
        open_sprite(
            editor=running_editor.scene,
            directory=tmp_path,
            frame_counts={'a': 2, 'b': 2, 'c': 2},
        )
        running_editor.settle()
        return running_editor

    def test_scrolling_down_shows_the_up_arrow_and_the_next_strip(self, tmp_path):
        """Scrolling a page down redraws the strip slots and draws the up arrow."""
        with running_editor_manager() as manager:
            running_editor = self._opened(manager, tmp_path)
            editor = running_editor.scene
            scroll_up_arrow = required(editor.scroll_up_arrow, what='the scroll up arrow')
            first_slot = _sprite_of(editor, 'a').rect.copy()
            arrow_before = _screen_digest(area=scroll_up_arrow.rect)
            slot_before = _screen_digest(area=first_slot)

            editor.film_strip_coordinator.scroll_film_strips_down()
            running_editor.settle()

            assert scroll_up_arrow.visible is True
            assert _screen_digest(area=scroll_up_arrow.rect) != arrow_before
            # Strip b now sits in the first slot: the screen there shows another strip
            assert _widget(editor, 'b').rect.y == first_slot.y
            assert _screen_digest(area=first_slot) != slot_before

    def test_switching_the_selected_strip_redraws_it_on_the_screen(self, tmp_path):
        """Selecting a frame of another strip changes that strip's picture on the screen."""
        with running_editor_manager() as manager:
            running_editor = self._opened(manager, tmp_path)
            editor = running_editor.scene
            second_slot = _sprite_of(editor, 'b').rect.copy()
            second_slot_before = _screen_digest(area=second_slot)

            editor.film_strip_coordinator.switch_to_film_strip('b', 1)
            running_editor.settle()

            assert _screen_digest(area=second_slot) != second_slot_before


class TestEachLoadLeavesOneLoadsSprites:
    """A load rebuilds the film strips and the up arrow: the scene holds one load's sprites.

    The test gap: the up arrow's tests looked only at visible arrows, and nothing counted the
    editor's sprites across a load (bugs/2026-12-17-each-load-adds-another-up-scroll-arrow.md).
    The defect class: a sprite rebuilt on a load without the old one killed. The invariant: the
    editor's sprites, by class, are the same after any number of identical loads.
    """

    @staticmethod
    def _sprites_by_class(editor: BitmapEditorScene) -> dict[str, int]:
        """Count the sprites in the editor's group by class name.

        Returns:
            dict[str, int]: Class name to the number of sprites of it.

        """
        counts: dict[str, int] = {}
        for sprite in editor.all_sprites:
            counts[type(sprite).__name__] = counts.get(type(sprite).__name__, 0) + 1
        return counts

    @pytest.mark.draws_frames
    def test_loading_again_leaves_the_same_sprites_by_class(self, tmp_path):
        """A second and a third load of one file leave each class as many sprites as the first."""
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            sprite_file = write_sprite_of_colored_animations(
                directory=tmp_path, animation_names=['a', 'b', 'c', 'd']
            )
            counts = []
            for _load in range(3):
                editor.load_opened_file(sprite_file)
                running_editor.discard_changes_if_asked()
                running_editor.settle()
                counts.append(self._sprites_by_class(editor))

            assert counts[1] == counts[0]
            assert counts[2] == counts[0]
            assert counts[0]['ScrollArrowSprite'] == 1

    @pytest.mark.draws_frames
    def test_a_load_made_while_scrolled_leaves_no_arrow_drawn_at_the_top(self, tmp_path):
        """A scrolled list's arrow does not outlive a load: the one arrow follows the scroll."""
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            sprite_file = write_sprite_of_colored_animations(
                directory=tmp_path, animation_names=['a', 'b', 'c', 'd']
            )
            editor.load_opened_file(sprite_file)
            running_editor.settle()
            editor.film_strip_scroll_offset = 1
            editor.film_strip_coordinator.update_scroll_arrows()
            editor.load_opened_file(sprite_file)
            running_editor.discard_changes_if_asked()
            running_editor.settle()

            arrows = [
                sprite
                for sprite in editor.all_sprites
                if type(sprite).__name__ == 'ScrollArrowSprite'
            ]
            assert arrows == [editor.scroll_up_arrow]
            assert not any(arrow.visible for arrow in arrows)

    @pytest.mark.draws_frames
    def test_new_canvases_leave_the_same_sprites_by_class(self):
        """A New canvas rebuilds the strips as a load does: the second leaves what the first did."""
        with running_editor_manager() as manager:
            running_editor = RunningEditor(manager)
            editor = running_editor.scene
            counts = []
            for _new_canvas in range(2):
                editor.on_new_file_event('8x8')
                running_editor.discard_changes_if_asked()
                running_editor.settle()
                counts.append(self._sprites_by_class(editor))

            assert counts[1] == counts[0]
            assert counts[0]['ScrollArrowSprite'] == 1
