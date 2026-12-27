"""A long file name typed into Bitmappy's Save dialog stays inside its input box, end in view.

The real editor runs in the engine's frame harness; what the box shows is read from the screen.
"""

from __future__ import annotations

import numpy as np
import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager

from glitchygames.checks import required
from glitchygames.ui import InputBox
from glitchygames.ui.dialogs import SaveDialogScene

LONG_FILE_NAME = 'a_very_long_sprite_file_name_' * 4 + 'END.toml'
TEXT_MARGIN = 4
WIDE_BOX_WIDTH = 2000


def _screen_pixels() -> np.ndarray:
    """The display's pixels, indexed [x][y][channel].

    Returns:
        np.ndarray: The red, green and blue values.

    """
    return pygame.surfarray.array3d(required(pygame.display.get_surface(), what='the display'))


SHORT_FILE_NAME = 'cat.toml'


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestTheSaveDialogsFileNameBox:
    """The Save dialog's file name box, read from the display."""

    @pytest.mark.draws_frames
    def test_a_long_name_stays_in_the_box_and_shows_its_end(self, mocker):
        # The cursor's blink phase is pinned off, so only the typed text is drawn in the box
        mocker.patch('glitchygames.clock.frame_clock_seconds', return_value=0.25)
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.scene.on_save_dialog_event(pygame.event.Event(pygame.USEREVENT))
            editor.settle()
            save_dialog = editor.manager.active_scene
            assert isinstance(save_dialog, SaveDialogScene)
            input_box = save_dialog.dialog.input_box
            box_rect = input_box.rect

            input_box.text = SHORT_FILE_NAME
            input_box.dirty = 2
            editor.settle()
            with_short_name = _screen_pixels()

            input_box.text = LONG_FILE_NAME
            input_box.dirty = 2
            editor.settle()
            after = _screen_pixels()

        # The whole screen outside the box is what the short name left: the long name spilled
        # nowhere (every pixel of the screen outside the box's rectangle)
        outside_the_box = np.ones(after.shape[:2], dtype=bool)
        outside_the_box[box_rect.left : box_rect.right, box_rect.top : box_rect.bottom] = False
        differs = (after != with_short_name).any(axis=2)
        assert not (differs & outside_the_box).any()
        # The end of the name is drawn, clear of the border, exactly as a box wide enough draws it
        wide_box = InputBox(
            x=0, y=0, width=WIDE_BOX_WIDTH, height=box_rect.height, text=LONG_FILE_NAME
        )
        wide_box.update()
        wide_pixels = pygame.surfarray.array3d(wide_box.image)
        wide_ink = np.flatnonzero((wide_pixels[1:-1, 1:-1] != 0).any(axis=2).any(axis=1)) + 1
        inside = after[box_rect.left : box_rect.right, box_rect.top : box_rect.bottom]
        screen_ink = np.flatnonzero((inside[1:-1, 1:-1] != 0).any(axis=2).any(axis=1)) + 1
        assert screen_ink.max() < box_rect.width - 1 - TEXT_MARGIN + 1
        shown_width = screen_ink.max() - TEXT_MARGIN + 1
        assert (
            inside[TEXT_MARGIN : screen_ink.max() + 1]
            == wide_pixels[wide_ink.max() - shown_width + 1 : wide_ink.max() + 1]
        ).all()
