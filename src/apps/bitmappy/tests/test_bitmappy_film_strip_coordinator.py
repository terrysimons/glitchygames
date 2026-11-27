"""Tests for FilmStripCoordinator (src/apps/bitmappy/src/bitmappy/film_strip_coordinator.py).

The coordinator is driven through Bitmappy's real editor (``BitmapEditorScene``, the shared
``bitmap_editor`` fixture), with real film strips: a sprite with the animations a test needs is
written with the engine and opened the way File > Load does (``real_editor_support.open_sprite``).
Each test checks the state the coordinator leaves behind in the editor: its selection, scroll
offset, the canvas's animation and frame, the film strips and their sprites (and whether they are
marked to redraw), the undo history, and, where the behavior is visual, the screen.

A few tests at the end drive the coordinator against small stand-ins: they reach defensive
branches that only an object that is not a real canvas, strip or sprite can reach (the owner
decides whether those branches stay).
"""

import contextlib
import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.real_editor_support import open_sprite
from src.apps.bitmappy.tests.running_editor_support import RunningEditor, running_editor_manager

from bitmappy.controllers.selection import ControllerSelection
from bitmappy.film_strip_coordinator import FilmStripCoordinator
from bitmappy.history.commands import (
    AnimationAddCommand,
    AnimationDeleteCommand,
    AnimationRenameCommand,
    SelectionRestoringCommand,
)
from bitmappy.history.operations import FilmStripOperationTracker
from bitmappy.history.undo_redo import UndoRedoManager
from glitchygames.checks import required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.display_mode import set_display_mode
from glitchygames.sprites.animated import AnimatedSprite, SpriteFrame
from glitchygames.ui.dialogs import DeleteAnimationDialogScene, DeleteFrameDialogScene

if TYPE_CHECKING:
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
# Without a color well the strips start four pixels right of the canvas
FILM_STRIP_GAP_FROM_CANVAS = 4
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


def _screen_digest(*, area: pygame.Rect | pygame.FRect) -> bytes:
    """Return the RGB bytes of an area of the screen: what the player sees there."""
    screen = required(pygame.display.get_surface(), what='the display surface')
    visible_area = area.clip(screen.get_rect())
    return pygame.image.tobytes(screen.subsurface(visible_area), 'RGB')


# ---------------------------------------------------------------------------
# Film strip creation
# ---------------------------------------------------------------------------


class TestCreateFilmStripsWithoutSprite:
    """_create_film_strips makes nothing until the canvas exists."""

    def test_no_strips_are_made_without_a_canvas(self, bitmap_editor, tmp_path, mocker):
        """The editor before its canvas exists keeps its strips and does not reset controllers."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        strips_before = dict(bitmap_editor.film_strips)
        sprites_before = list(bitmap_editor.all_sprites)
        # A call is the only trace of resetting the controllers: no state of theirs shows it
        reinitialize = mocker.spy(
            bitmap_editor.controller_handler, 'reinitialize_multi_controller_system'
        )
        del bitmap_editor.canvas

        coordinator._create_film_strips(bitmap_editor.all_sprites)

        assert bitmap_editor.film_strips == strips_before
        assert list(bitmap_editor.all_sprites) == sprites_before
        reinitialize.assert_not_called()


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

    def test_film_strip_x_falls_back_to_the_canvas_edge_without_a_color_well(
        self, bitmap_editor, tmp_path
    ):
        """Without a color well, the strips start right of the canvas."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        del bitmap_editor.color_well

        coordinator.setup_film_strips()

        expected_x = bitmap_editor.canvas.rect.right + FILM_STRIP_GAP_FROM_CANVAS
        assert _widget(bitmap_editor, 'idle').rect.x == expected_x

    def test_empty_animations_are_left_alone(self, bitmap_editor):
        """A sprite without animations gets no strips from setup."""
        bitmap_editor.canvas.animated_sprite = AnimatedSprite()

        bitmap_editor.film_strip_coordinator.setup_film_strips()

        assert bitmap_editor.film_strips == {}
        assert bitmap_editor.canvas.parent_scene is bitmap_editor


class TestCreateScrollArrows:
    """_create_scroll_arrows needs a canvas."""

    def test_no_arrow_without_a_canvas(self, bitmap_editor):
        """Without a canvas no scroll arrow is made."""
        arrow_before = bitmap_editor.scroll_up_arrow
        sprites_before = list(bitmap_editor.all_sprites)
        del bitmap_editor.canvas

        bitmap_editor.film_strip_coordinator._create_scroll_arrows()

        assert bitmap_editor.scroll_up_arrow is arrow_before
        assert list(bitmap_editor.all_sprites) == sprites_before


class TestFrameImageRepair:
    """Frames without an image get one built from their pixels or a transparent fill."""

    def test_image_is_built_from_pixel_data(self, bitmap_editor):
        """The new image holds the frame's pixels in row-major order; extras are dropped."""
        frame = _make_frame(color=MAGENTA)
        frame.pixels = [(index, 0, 0, 255) for index in range(FRAME_WIDTH * FRAME_HEIGHT + 1)]

        bitmap_editor.film_strip_coordinator._create_frame_image_from_pixels(frame, 0)

        assert frame.image.get_at((1, 0)) == (1, 0, 0, 255)
        assert frame.image.get_at((0, 1)) == (FRAME_WIDTH, 0, 0, 255)

    def test_empty_pixel_data_keeps_the_old_image(self, bitmap_editor):
        """A frame with no pixels at all (no area) keeps its image."""
        frame = SpriteFrame(surface=pygame.Surface((0, 0), pygame.SRCALPHA))
        original_image = frame.image

        bitmap_editor.film_strip_coordinator._create_frame_image_from_pixels(frame, 0)

        assert frame.image is original_image

    def test_invalid_pixel_data_is_logged_not_raised(self, bitmap_editor, caplog):
        """A pixel that is not a color (two channels) is logged and the image is left alone."""
        frame = _make_frame()
        frame.pixels = [(1, 2)] * (FRAME_WIDTH * FRAME_HEIGHT)
        original_image = frame.image

        with caplog.at_level(logging.ERROR):
            bitmap_editor.film_strip_coordinator._create_frame_image_from_pixels(frame, 0)

        assert frame.image is original_image
        assert any(
            'Failed to create image for frame 0' in record.message for record in caplog.records
        )

    def test_default_frame_is_transparent(self, bitmap_editor):
        """The default frame's pixels are all the key, and its image is transparent."""
        frame = _make_frame()

        bitmap_editor.film_strip_coordinator._create_default_transparent_frame(frame, 0)

        # Nothing visible, whatever kind of surface the frame draws from
        assert frame.image.get_bounding_rect().size == (0, 0)
        assert frame.pixels == [TRANSPARENCY_KEY_COLOR] * (FRAME_WIDTH * FRAME_HEIGHT)

    def test_default_frame_failure_is_logged_not_raised(self, bitmap_editor, mocker, caplog):
        """A frame that cannot report its size is logged and left without a new image."""
        frame = _make_frame()
        original_image = frame.image
        # An injected failure: a real frame always has a size
        mocker.patch.object(frame, 'get_size', side_effect=AttributeError('no size'))

        with caplog.at_level(logging.ERROR):
            bitmap_editor.film_strip_coordinator._create_default_transparent_frame(frame, 0)

        assert frame.image is original_image
        assert any(
            'Failed to create default frame for frame 0' in record.message
            for record in caplog.records
        )

    def test_sprite_without_animations_is_left_alone(self, bitmap_editor):
        """A sprite with no animations is returned from without change."""
        animated_sprite = AnimatedSprite()

        bitmap_editor.film_strip_coordinator._ensure_frames_have_image_data(animated_sprite)

        assert animated_sprite.animation_data == {}


# ---------------------------------------------------------------------------
# Initial selection and visibility
# ---------------------------------------------------------------------------


class TestSelectInitialFilmStrip:
    """_select_initial_film_strip picks frame 0 of the first animation."""

    def test_uses_strip_order_without_a_canvas_sprite(self, bitmap_editor, tmp_path):
        """Without a canvas, the first strip key is selected and the strips redraw."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1, 'idle': 1})
        bitmap_editor.selected_animation = None
        bitmap_editor.selected_frame = None
        _clear_redraw_marks(bitmap_editor)
        del bitmap_editor.canvas

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 0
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

    def test_strip_order_is_used_without_a_canvas(self, bitmap_editor, tmp_path):
        """Without a canvas the strips are placed in their own order from y 0."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1, 'jump': 1})
        bitmap_editor.film_strip_scroll_offset = 1
        del bitmap_editor.canvas

        coordinator.update_film_strip_visibility()

        assert [
            film_strip_sprite.visible
            for film_strip_sprite in bitmap_editor.film_strip_sprites.values()
        ] == [False, True, True]
        assert _widget(bitmap_editor, 'walk').rect.y == 0
        assert _widget(bitmap_editor, 'jump').rect.y == STRIP_SLOT_HEIGHT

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

    def test_no_canvas_leaves_the_arrow_alone(self, bitmap_editor, tmp_path):
        """Without a canvas the arrow is not touched."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        scroll_up_arrow = required(bitmap_editor.scroll_up_arrow, what='the scroll up arrow')
        bitmap_editor.film_strip_scroll_offset = 3
        del bitmap_editor.canvas

        coordinator.update_scroll_arrows()

        assert scroll_up_arrow.visible is False


# ---------------------------------------------------------------------------
# Adding animations
# ---------------------------------------------------------------------------


class TestAddNewAnimation:
    """_add_new_animation adds a blank strip and selects it."""

    def test_no_canvas_adds_nothing(self, bitmap_editor, tmp_path):
        """Without a canvas nothing is added."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})
        strips_before = list(bitmap_editor.film_strips)
        del bitmap_editor.canvas

        coordinator._add_new_animation()

        assert list(bitmap_editor.film_strips) == strips_before

    def test_appended_animation_is_selected_and_undoable(self, bitmap_editor, tmp_path):
        """A new strip is added at the end, selected, scrolled to and undoable."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator._add_new_animation()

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

    def test_add_without_history_still_adds(self, bitmap_editor, tmp_path):
        """An editor with no undo history still adds the animation and selects it."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        del bitmap_editor.film_strip_operation_tracker
        del bitmap_editor.undo_redo_manager

        coordinator._add_new_animation()

        assert _animation_names(bitmap_editor) == ['idle', 'walk', 'strip_3']
        assert bitmap_editor.selected_animation == 'strip_3'
        assert bitmap_editor.canvas.current_animation == 'strip_3'

    def test_insert_after_index_places_the_animation(self, bitmap_editor, tmp_path):
        """insert_after_index=0 puts the new strip second."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator._add_new_animation(insert_after_index=0)

        assert _animation_names(bitmap_editor) == ['idle', 'strip_3', 'walk']

    def test_insert_after_index_past_the_end_appends(self, bitmap_editor, tmp_path):
        """An index past the last animation appends the new strip."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator._add_new_animation(insert_after_index=5)

        assert _animation_names(bitmap_editor) == ['idle', 'strip_2']
        assert bitmap_editor.selected_animation == 'strip_2'


# ---------------------------------------------------------------------------
# Deleting animations
# ---------------------------------------------------------------------------


class TestDeleteAnimation:
    """_delete_animation removes an animation once confirmed."""

    def test_no_canvas_deletes_nothing(self, bitmap_editor, tmp_path):
        """Without a canvas the call does nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})
        selected_before = bitmap_editor.selected_animation
        del bitmap_editor.canvas

        coordinator._delete_animation('walk', confirmed=True)

        assert bitmap_editor.selected_animation == selected_before
        assert list(bitmap_editor.film_strips) == ['idle', 'walk']

    def test_last_animation_is_kept(self, bitmap_editor, tmp_path):
        """The only animation cannot be deleted."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator._delete_animation('idle', confirmed=True)

        assert _animation_names(bitmap_editor) == ['idle']

    def test_unknown_animation_is_ignored(self, bitmap_editor, tmp_path):
        """A confirmed delete of a missing animation changes nothing."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator._delete_animation('missing', confirmed=True)

        assert _animation_names(bitmap_editor) == ['idle', 'walk']

    def test_unconfirmed_delete_asks_first(self, bitmap_editor, tmp_path):
        """Without confirmation the dialog for that animation opens and nothing is deleted yet."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

        coordinator._delete_animation('walk')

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

        coordinator._delete_animation('walk', confirmed=True)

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

    def test_confirmed_delete_without_history_still_deletes(self, bitmap_editor, tmp_path):
        """An editor with no undo history still deletes the animation."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 2, 'walk': 1})
        bitmap_editor.selected_frame = 0
        del bitmap_editor.film_strip_operation_tracker
        del bitmap_editor.undo_redo_manager

        coordinator._delete_animation('idle', confirmed=True)

        assert _animation_names(bitmap_editor) == ['walk']
        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 0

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


def test_delete_animation_dialog_opens_from_a_new_coordinator(bitmap_editor, tmp_path):
    """An unconfirmed delete on a freshly built coordinator opens the dialog (BUGS.md #90)."""
    coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 1})

    coordinator._delete_animation('walk')

    assert isinstance(bitmap_editor.next_scene, DeleteAnimationDialogScene)
    assert _animation_names(bitmap_editor) == ['idle', 'walk']


def test_delete_frame_dialog_opens_from_a_new_coordinator(bitmap_editor, tmp_path):
    """Asking to delete a frame on a freshly built coordinator opens the dialog (BUGS.md #90)."""
    coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})

    coordinator._show_delete_frame_confirmation('walk', 1)

    assert isinstance(bitmap_editor.next_scene, DeleteFrameDialogScene)
    assert len(bitmap_editor.canvas.animated_sprite.animation_data['walk']) == 2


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


class TestDeleteFrameConfirmation:
    """The delete frame dialog removes the frame on confirm and clears hover on cancel."""

    def _open_dialog(self, editor, tmp_path):
        """Open the dialog for walk[1].

        Returns:
            DeleteFrameDialogScene: The dialog, the editor's next scene.

        """
        coordinator = _open(editor, tmp_path, {'walk': 2})

        coordinator._show_delete_frame_confirmation('walk', 1)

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

    def test_drag_without_canvas_sprite_is_not_clamped(self, bitmap_editor, tmp_path):
        """Without a canvas sprite the new offset is used unclamped."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.is_dragging_film_strips = True
        bitmap_editor.film_strip_drag_start_y = 0
        bitmap_editor.film_strip_drag_start_offset = 0
        del bitmap_editor.canvas

        coordinator.handle_film_strip_drag_scroll(3 * DRAG_PIXELS_PER_STRIP + 50)

        assert bitmap_editor.film_strip_scroll_offset == 3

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

    def test_loading_without_a_canvas_still_makes_strips_state(self, bitmap_editor, tmp_path):
        """With no canvas the strips cannot be built, but the selection is set."""
        coordinator = _open(bitmap_editor, tmp_path, {'old': 1})
        loaded_sprite = AnimatedSprite()
        loaded_sprite.add_animation('run', [_make_frame()])
        del bitmap_editor.canvas

        coordinator.on_sprite_loaded(loaded_sprite)

        assert bitmap_editor.film_strips == {}
        assert bitmap_editor.selected_animation == 'run'


# ---------------------------------------------------------------------------
# Frame selection
# ---------------------------------------------------------------------------


class TestOnFilmStripFrameSelected:
    """on_film_strip_frame_selected makes the clicked frame the selection."""

    def test_selection_without_a_canvas(self, bitmap_editor, tmp_path):
        """Without a canvas or strips, the selection is still recorded."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        widget = _widget(bitmap_editor, 'walk')
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None
        del bitmap_editor.canvas

        coordinator.on_film_strip_frame_selected(widget, 'walk', 2)

        assert bitmap_editor.selected_animation == 'walk'
        assert bitmap_editor.selected_frame == 2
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

    def test_rename_onto_an_existing_animation_is_refused(self, bitmap_editor, tmp_path):
        """Renaming onto a taken name keeps both animations."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1, 'walk': 2})

        coordinator.on_animation_rename('walk', 'idle')

        assert _animation_names(bitmap_editor) == ['idle', 'walk']
        assert len(bitmap_editor.canvas.animated_sprite.animation_data['walk']) == 2

    def test_rename_of_a_missing_animation_changes_nothing(self, bitmap_editor, tmp_path):
        """Renaming an unknown animation keeps the strips."""
        coordinator = _open(bitmap_editor, tmp_path, {'idle': 1})

        coordinator.on_animation_rename('missing', 'other')

        assert list(bitmap_editor.film_strips) == ['idle']

    def test_rename_without_a_canvas_only_redraws(self, bitmap_editor, tmp_path):
        """With no canvas sprite there is nothing to rename."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        _clear_redraw_marks(bitmap_editor)
        del bitmap_editor.canvas

        coordinator.on_animation_rename('walk', 'stroll')

        assert list(bitmap_editor.film_strips) == ['walk']
        assert _widget(bitmap_editor, 'walk').force_redraw

    def test_rename_of_a_strip_not_in_the_dictionary(self, bitmap_editor, tmp_path):
        """Renaming with no strip for the animation still renames the sprite."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        bitmap_editor.film_strips = {}

        coordinator._rename_in_film_strips_dict('walk', 'stroll')
        coordinator.on_animation_rename('walk', 'stroll')

        assert _animation_names(bitmap_editor) == ['stroll']
        assert bitmap_editor.film_strips == {}

    def test_widget_internals_follow_only_a_matching_sprite(self, bitmap_editor, tmp_path):
        """A widget sprite without the old name, or without an order, is handled."""
        coordinator = _open(bitmap_editor, tmp_path, {'one': 1, 'two': 1, 'three': 1})
        unrelated_widget = _widget(bitmap_editor, 'one')
        unrelated_widget.animated_sprite = AnimatedSprite()
        unrelated_widget.animated_sprite.add_animation('other', [_make_frame()])
        frames = [_make_frame()]
        # Never loaded from a file: it keeps no animation order of its own
        unordered_sprite = AnimatedSprite()
        unordered_sprite.add_animation('walk', frames)
        assert not unordered_sprite.has_own_animation_order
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
        assert not unordered_sprite.has_own_animation_order
        assert other_current_sprite.frame_manager.current_animation == 'idle'
        # The other animation stays, in its place (BUGS.md #178 item 21)
        assert other_current_sprite.animation_order == ['idle', 'stroll']

    def test_layout_failure_after_rename_is_logged(self, bitmap_editor, tmp_path, mocker, caplog):
        """A widget whose layout update fails is still marked dirty."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        widget = _widget(bitmap_editor, 'walk')
        # An injected failure: a widget missing layout data
        mocker.patch.object(widget, 'update_layout', side_effect=KeyError('layout'))
        _clear_redraw_marks(bitmap_editor)

        with caplog.at_level(logging.WARNING):
            coordinator._update_film_strip_layout_after_rename(widget, 'stroll')

        assert widget.force_redraw
        assert any(
            'FilmStripWidget layout update failed after rename' in record.message
            for record in caplog.records
        )

    def test_rename_tracking_needs_a_tracker(self, bitmap_editor, tmp_path):
        """With no tracker, a rename records nothing and does not fail."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        commands_before = list(bitmap_editor.undo_redo_manager.undo_stack)
        del bitmap_editor.film_strip_operation_tracker

        coordinator._track_animation_rename_for_undo(old_name='walk', new_name='stroll')

        assert not hasattr(bitmap_editor, 'film_strip_operation_tracker')
        assert bitmap_editor.undo_redo_manager.undo_stack == commands_before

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

    def test_strip_falls_back_to_frame_zero_without_a_selection(self, bitmap_editor, tmp_path):
        """A strip gets frame 0 when the editor has no selected frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 5})
        widget = _widget(bitmap_editor, 'walk')
        widget.selected_frame = 4
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = None

        coordinator.on_frame_removed('walk', 0)

        assert widget.selected_frame == 0

    def test_selection_at_frame_zero_stays_without_a_canvas(self, bitmap_editor, tmp_path):
        """Removing frame 0 while it is selected keeps frame 0."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = 'walk'
        bitmap_editor.selected_frame = 0
        del bitmap_editor.canvas

        coordinator.on_frame_removed('walk', 0)

        assert bitmap_editor.selected_frame == 0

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
        assert not idle_widget.current_animation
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

    def test_switch_without_a_canvas_or_sprites(self, bitmap_editor, tmp_path):
        """Without a canvas or strip sprites the strip is still selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2, 'idle': 1})
        widget = _widget(bitmap_editor, 'walk')
        coordinator.selected_strip = _widget(bitmap_editor, 'idle')
        del bitmap_editor.film_strip_sprites
        del bitmap_editor.canvas

        coordinator.switch_to_film_strip('walk', 1)

        assert widget.is_selected is True
        assert bitmap_editor.selected_frame == 1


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
        assert not _widget(bitmap_editor, 'b').current_animation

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

    def test_no_canvas_keeps_the_scroll(self, bitmap_editor, tmp_path):
        """Without a canvas nothing scrolls."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.film_strip_scroll_offset = 1
        del bitmap_editor.canvas

        coordinator.scroll_to_current_animation()

        assert bitmap_editor.film_strip_scroll_offset == 1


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

    def test_scroll_down_without_a_canvas_does_nothing(self, bitmap_editor, tmp_path):
        """Without a canvas there is nothing to scroll to."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1, 'c': 1})
        del bitmap_editor.canvas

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
    def test_strip_order_is_used_without_a_canvas(self, bitmap_editor, tmp_path, method_name):
        """Without a canvas the strip order is used, and a missing strip is skipped."""
        coordinator = _open(bitmap_editor, tmp_path, {'only': 1, 'other': 1})
        bitmap_editor.film_strips = {'only': _widget(bitmap_editor, 'only')}
        bitmap_editor.selected_animation = None
        del bitmap_editor.canvas

        getattr(coordinator, method_name)()

        assert bitmap_editor.selected_animation == 'only'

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
        """Without strips or strip sprites the canvas still moves to the next frame."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 3})
        bitmap_editor.selected_frame = 2
        del bitmap_editor.film_strips
        del bitmap_editor.film_strip_sprites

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

        coordinator._update_film_strips_for_pixel_update()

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

    def test_no_canvas_changes_nothing(self, bitmap_editor, tmp_path):
        """Without a canvas no strip changes."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 1})
        widget = _widget(bitmap_editor, 'walk')
        widget.current_animation = 'walk'
        del bitmap_editor.canvas

        coordinator._update_film_strip_selection()

        assert widget.current_animation == 'walk'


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

    def test_sprite_with_animations_is_kept(self, bitmap_editor, tmp_path):
        """A sprite that has animations keeps them."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        animated_sprite = bitmap_editor.canvas.animated_sprite

        coordinator._ensure_default_animation_exists(animated_sprite)

        assert list(animated_sprite.animation_data) == ['walk']


class TestSetupWithoutCanvasSprite:
    """setup_film_strips without a usable canvas sprite only resets the strips."""

    def test_no_canvas_resets_the_strips(self, bitmap_editor, tmp_path):
        """Without a canvas, old strips are dropped and none are made."""
        coordinator = _open(bitmap_editor, tmp_path, {'old': 1})
        del bitmap_editor.canvas

        coordinator.setup_film_strips()

        assert bitmap_editor.film_strips == {}


class TestSelectInitialFilmStripWithoutStrips:
    """_select_initial_film_strip needs strips."""

    def test_no_strips_selects_nothing(self, bitmap_editor, tmp_path):
        """Without strips nothing is selected."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1})
        bitmap_editor.film_strips = {}
        bitmap_editor.selected_animation = None

        coordinator._select_initial_film_strip()

        assert bitmap_editor.selected_animation is None


class TestCancelWithoutStripSprites:
    """Cancelling the animation dialog with no strip sprites changes nothing."""

    def test_cancel_without_strip_sprites(self, bitmap_editor, tmp_path):
        """The cancel callback copes with an editor that has no strip sprites."""
        coordinator = _open(bitmap_editor, tmp_path, {'a': 1, 'b': 1})
        coordinator._show_delete_animation_confirmation('a')
        dialog = bitmap_editor.next_scene
        assert isinstance(dialog, DeleteAnimationDialogScene)
        del bitmap_editor.film_strip_sprites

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

    def test_no_canvas_does_not_move(self, bitmap_editor, tmp_path):
        """Without a canvas nothing moves."""
        coordinator = _open(bitmap_editor, tmp_path, {'walk': 2})
        bitmap_editor.selected_animation = None
        del bitmap_editor.canvas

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


# ---------------------------------------------------------------------------
# Defensive branches only a stand-in can reach
#
# These tests are the old ones, unchanged. Each reaches a branch for an object that the real
# editor, canvas, film strips and sprites cannot be: a canvas without pixels typed away, a frame
# with no image, a widget without update_animations, a sprite that has no animations attribute,
# or an editor with no undo tracker (the real canvas needs it to show a frame). Whether those
# branches stay is the owner's decision (plans/2026-11-26-ty-checks-the-tests.md, step 2).
# ---------------------------------------------------------------------------


def _make_animated_sprite(*, frame_counts):
    """Create a real AnimatedSprite with the given animations.

    Args:
        frame_counts: Mapping of animation name to its number of frames.

    Returns:
        AnimatedSprite: The sprite, showing frame 0 of its first animation.

    """
    animated_sprite = AnimatedSprite()
    animated_sprite._animations = {
        animation_name: [_make_frame() for _ in range(frame_count)]
        for animation_name, frame_count in frame_counts.items()
    }
    animated_sprite._animation_order = list(frame_counts)
    animated_sprite.frame_manager.current_animation = next(iter(frame_counts))
    animated_sprite.frame_manager.current_frame = 0
    return animated_sprite


class _CanvasInterfaceStandIn:
    """Canvas interface stand-in that remembers the frame it was told to show."""

    def __init__(self):
        self.current_frame = None

    def set_current_frame(self, animation, frame):
        """Remember the frame the canvas interface now shows."""
        self.current_frame = (animation, frame)


class _CanvasStandIn:
    """Canvas stand-in that shows frames of a real AnimatedSprite."""

    def __init__(self, *, animated_sprite):
        self.animated_sprite = animated_sprite
        self.rect = pygame.Rect(0, 24, 320, 320)
        self.pixels_across = FRAME_WIDTH
        self.pixels_tall = FRAME_HEIGHT
        self.current_animation = next(iter(animated_sprite._animations), '')
        self.current_frame = 0
        self.dirty = 0
        self.redraw_count = 0
        self.resize_checks = []
        self.canvas_interface = _CanvasInterfaceStandIn()
        self.pixels = [MAGENTA] * (FRAME_WIDTH * FRAME_HEIGHT)
        self.shown_frames = []

    def show_frame(self, animation, frame):
        """Show a frame, raising like the real canvas for a missing one.

        Raises:
            IndexError: The frame index is out of range.

        """
        frames = self.animated_sprite._animations[animation]
        if not 0 <= frame < len(frames):
            raise IndexError(frame)
        self.shown_frames.append((animation, frame))
        self.current_animation = animation
        self.current_frame = frame

    def request_redraw(self):
        """Count repaint requests (the canvas repaints them once in its frame)."""
        self.redraw_count += 1

    def _check_and_resize_canvas(self, loaded_sprite):
        """Remember which sprite the canvas was asked to fit."""
        self.resize_checks.append(loaded_sprite)


class _ControllerHandlerStandIn:
    """Controller handler stand-in that remembers the preserved selections."""

    def __init__(self):
        self.reinitialized_with = []
        # The film strips read this when they render (no controller in film strip mode)
        self.film_strip_controller_selections = {}

    def reinitialize_multi_controller_system(self, preserved_selections):
        """Remember each reinitialization."""
        self.reinitialized_with.append(preserved_selections)


class _EditorStandIn:
    """Editor stand-in carrying the state the coordinator reads and writes."""

    def __init__(self, *, animated_sprite=None):
        self.canvas = (
            _CanvasStandIn(animated_sprite=animated_sprite) if animated_sprite is not None else None
        )
        self.film_strips = {}
        self.film_strip_sprites = {}
        self.film_strip_scroll_offset = 0
        self.max_visible_strips = 2
        self.selected_animation = None
        self.selected_frame = None
        self.all_sprites = pygame.sprite.LayeredDirty()
        self.controller_handler = _ControllerHandlerStandIn()
        self.color_well = None
        self.dt = 0.016
        self.is_dragging_film_strips = False
        self.film_strip_drag_start_y = None
        self.film_strip_drag_start_offset = None
        self.screenshot = None
        self.selection_not_recorded = contextlib.nullcontext


class _StripWidgetStandIn:
    """Film strip widget stand-in that records what the coordinator asks of it."""

    def __init__(self, *, animated_sprite=None, copy_result=True, paste_result=True):
        self.animated_sprite = animated_sprite
        self.rect = pygame.Rect(400, 0, 300, 145)
        self.current_animation = ''
        self.current_frame = 0
        self.selected_frame = 0
        self.is_selected = False
        self.dirty_marks = 0
        self.layout_updates = 0
        self.tab_creations = 0
        self.tab_resets = 0
        self.hovered_removal_button = None
        self.removed_frames = []
        self.frame_index = None
        self.animation_updates = []
        self.copy_result = copy_result
        self.paste_result = paste_result

    def mark_dirty(self):
        """Count redraw requests."""
        self.dirty_marks += 1

    def set_current_frame(self, animation, frame):
        """Show a frame."""
        self.current_animation = animation
        self.current_frame = frame

    def update_layout(self):
        """Count layout updates."""
        self.layout_updates += 1

    def _create_film_tabs(self):
        """Count tab rebuilds."""
        self.tab_creations += 1

    def _initialize_preview_animations(self):
        """No preview animations to set up."""

    def _calculate_layout(self):
        """No layout to calculate."""

    def reset_all_tab_states(self):
        """Count tab state resets."""
        self.tab_resets += 1

    def _remove_frame(self, animation, frame_index):
        """Remember the removed frame."""
        self.removed_frames.append((animation, frame_index))

    def set_frame_index(self, frame_index):
        """Remember the frame index shown."""
        self.frame_index = frame_index

    def update_animations(self, dt):
        """Remember each animation update."""
        self.animation_updates.append(dt)


def _strip_sprite(*, widget=None, visible=True):
    """Create a film strip sprite stand-in.

    Returns:
        SimpleNamespace: An object with the film strip sprite attributes.

    """
    return SimpleNamespace(
        film_strip_widget=widget,
        visible=visible,
        dirty=0,
        rect=pygame.Rect(400, 0, 300, 145),
        image=None,
    )


def _editor_with_strip_stand_ins(*, frame_counts):
    """Create an editor whose strips are stand-ins, one per animation.

    Returns:
        _EditorStandIn: The editor, its strips and sprites keyed by animation.

    """
    editor = _EditorStandIn(animated_sprite=_make_animated_sprite(frame_counts=frame_counts))
    for animation_name in frame_counts:
        widget = _StripWidgetStandIn()
        editor.film_strips[animation_name] = widget
        editor.film_strip_sprites[animation_name] = _strip_sprite(widget=widget)
    return editor


def _editor_with_real_film_strips(*, frame_counts, with_undo_history=False):
    """Create an editor and build its real film strips through the coordinator.

    Returns:
        tuple: (editor, coordinator).

    """
    editor = _EditorStandIn(animated_sprite=_make_animated_sprite(frame_counts=frame_counts))
    if with_undo_history:
        editor.undo_redo_manager = UndoRedoManager(max_history=50)
        editor.film_strip_operation_tracker = FilmStripOperationTracker(
            editor.undo_redo_manager,
            editor=editor,
        )
    coordinator = FilmStripCoordinator(editor)
    editor.film_strip_coordinator = coordinator
    coordinator.setup_film_strips()
    return editor, coordinator


class TestStandInOnlyBranches:
    """The old stand-in tests of branches a real editor cannot reach."""

    @pytest.mark.parametrize(
        'canvas',
        [
            pytest.param('missing', id='no_canvas_attribute'),
            pytest.param(None, id='canvas_is_none'),
            pytest.param(SimpleNamespace(), id='canvas_without_animated_sprite'),
            pytest.param(SimpleNamespace(animated_sprite=None), id='animated_sprite_is_none'),
        ],
    )
    def test_no_strips_are_created(self, canvas):
        """Without a canvas sprite no strip is made and controllers are not reset."""
        editor = _EditorStandIn()
        if canvas == 'missing':
            del editor.canvas
        else:
            editor.canvas = canvas
        coordinator = FilmStripCoordinator(editor)

        coordinator._create_film_strips(editor.all_sprites)

        assert editor.film_strips == {}
        assert editor.controller_handler.reinitialized_with == []

    def test_frames_without_images_are_repaired(self):
        """Missing frames are skipped; imageless frames get their pixels or a transparent image."""
        frame_with_pixels = SimpleNamespace(
            image=None,
            get_pixel_data=lambda: [FRAME_COLOR] * 4,
            get_size=lambda: (2, 2),
        )
        frame_without_pixels = SimpleNamespace(
            image=None,
            get_pixel_data=lambda: None,
            get_size=lambda: (2, 2),
            set_pixel_data=lambda pixels: setattr(frame_without_pixels, 'pixels', pixels),
        )
        animated_sprite = SimpleNamespace(
            _animations={'idle': [None, frame_with_pixels, frame_without_pixels]},
        )
        coordinator = FilmStripCoordinator(_EditorStandIn())

        coordinator._ensure_frames_have_image_data(animated_sprite)

        assert frame_with_pixels.image.get_at((1, 1)) == FRAME_COLOR
        assert frame_without_pixels.image.get_at((1, 1)) == TRANSPARENCY_KEY_COLOR
        assert frame_without_pixels.pixels == [TRANSPARENCY_KEY_COLOR] * 4

    def test_loaded_sprite_replaces_strips_and_keeps_active_controllers(self):
        """Old strips go, new ones come, and active controller selections are kept."""
        editor, coordinator = _editor_with_real_film_strips(frame_counts={'old': 1})
        old_strip_sprite = editor.film_strip_sprites['old']
        editor.controller_selections = {
            0: SimpleNamespace(is_active=lambda: True, get_selection=lambda: ('old', 0)),
            1: SimpleNamespace(is_active=lambda: False, get_selection=lambda: ('old', 0)),
        }
        editor.canvas.pixels = None
        loaded_sprite = _make_animated_sprite(frame_counts={'run': 2, 'jump': 1})

        coordinator.on_sprite_loaded(loaded_sprite)

        assert list(editor.film_strips) == ['run', 'jump']
        assert not old_strip_sprite.alive()
        assert editor.canvas.animated_sprite is loaded_sprite
        assert editor.canvas.resize_checks == [loaded_sprite]
        assert editor.canvas.canvas_interface.current_frame == ('run', 0)
        assert editor.canvas.pixels == [TRANSPARENCY_KEY_COLOR] * (FRAME_WIDTH * FRAME_HEIGHT)
        assert editor.selected_animation == 'run'
        assert editor.selected_frame == 0
        assert editor.controller_handler.reinitialized_with[-1] == {0: ('old', 0)}

    def test_sprite_without_animation_attribute_is_ignored(self):
        """A loaded object with no animations attribute and no truth makes no strips."""
        editor = _EditorStandIn()
        coordinator = FilmStripCoordinator(editor)

        coordinator.on_sprite_loaded(None)

        assert editor.film_strips == {}

    def _editor_with_hidden_strip(self):
        """Create an editor with one visible and one hidden strip.

        Returns:
            _EditorStandIn: The editor.

        """
        editor = _editor_with_strip_stand_ins(frame_counts={'shown': 1, 'hidden': 1})
        editor.film_strip_sprites['hidden'].visible = False
        return editor

    def test_timing_update_skips_hidden_strips(self):
        """Only the visible strip's animations advance, by the editor's dt."""
        editor = self._editor_with_hidden_strip()
        editor.film_strips['plain'] = SimpleNamespace()
        coordinator = FilmStripCoordinator(editor)

        coordinator.update_film_strip_animation_timing()

        assert editor.film_strips['shown'].animation_updates == [editor.dt]
        assert editor.film_strips['hidden'].animation_updates == []

    def test_sprite_without_animations_attribute_makes_no_strips(self):
        """A canvas sprite with no animations attribute makes no strips."""
        editor = _EditorStandIn()
        editor.canvas = SimpleNamespace(animated_sprite=SimpleNamespace())
        coordinator = FilmStripCoordinator(editor)

        coordinator.setup_film_strips()

        assert editor.film_strips == {}
        assert editor.canvas.parent_scene is editor

    def test_widget_without_height_or_sprite_or_dirty_marking(self):
        """A widget with only update_layout is updated without a strip sprite."""
        editor = _EditorStandIn()
        widget = SimpleNamespace(layout_updates=[])
        widget.update_layout = lambda: widget.layout_updates.append(True)
        coordinator = FilmStripCoordinator(editor)

        coordinator._update_film_strip_layout_after_rename(widget, 'stroll')

        assert widget.layout_updates == [True]

    def test_sprite_without_animations_attribute_logs_no_animations(self, caplog):
        """A canvas sprite with no _animations attribute is reported, but its animations are not."""
        editor = _EditorStandIn()
        editor.canvas = SimpleNamespace(animated_sprite=SimpleNamespace())
        coordinator = FilmStripCoordinator(editor)

        with caplog.at_level(logging.DEBUG, logger='game.tools.bitmappy'):
            coordinator._log_film_strip_debug_state()

        messages = [record.getMessage() for record in caplog.records]
        assert (
            "DEBUG: hasattr(self.editor.canvas.animated_sprite, '_animations'): False" in messages
        )
        assert not any(
            message.startswith('DEBUG: self.editor.canvas.animated_sprite._animations:')
            for message in messages
        )
