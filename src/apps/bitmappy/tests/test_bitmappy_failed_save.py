"""A failed Bitmappy save is reported in the editor, which keeps running (BUGS.md #217)."""

from __future__ import annotations

import pygame
import pytest

from glitchygames.events import MouseButtonEvent
from glitchygames.ui.dialogs import SaveDialogScene


@pytest.mark.expected_log('ERROR', 'game.tools.bitmappy', 'Error saving file')
def test_a_save_into_a_missing_folder_shows_the_error_and_keeps_the_drawing(
    bitmap_editor, tmp_path
):
    """The canvas's OSError reaches the Save dialog, which shows it in the editor's text box."""
    sprite_before = bitmap_editor.canvas.animated_sprite
    dialog = SaveDialogScene(
        previous_scene=bitmap_editor,
        groups=pygame.sprite.LayeredDirty(),
        on_save=bitmap_editor.save_to_named_file,
        on_error=bitmap_editor.show_save_error,
    )
    dialog.dialog.input_box.text = str(tmp_path / 'missing folder' / 'sprite.toml')
    confirm = MouseButtonEvent(pygame.MOUSEBUTTONUP, pos=(0, 0), button=1)

    dialog.on_confirm_event(confirm, dialog.dialog.confirm_button)

    # Dismissed: the dialog switches back to the editor
    assert dialog.next_scene is bitmap_editor
    assert bitmap_editor.canvas.animated_sprite is sprite_before
    assert bitmap_editor.debug_text.text.startswith('Error saving')
    assert 'sprite.toml' in bitmap_editor.debug_text.text
    assert not (tmp_path / 'missing folder').exists()
