"""Tests for bitmappy.editor_setup: placement of the AI panel, undo and voice setup."""

import pygame
import pytest
from src.apps.bitmappy.tests.film_strip_support import make_real_animated_sprite
from src.apps.bitmappy.tests.real_editor_support import open_sprite
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager

from bitmappy import editor_setup
from bitmappy.ai_manager import AIManager
from bitmappy.editor_setup import EditorSetup
from glitchygames.ui.input_settings import held_input_focus_widgets

SCREEN_WIDTH = 800
SCREEN_HEIGHT = 600
# Text the AI box held before a voice command clears it (typed str: what the box holds)
EARLIER_TEXT: str = 'previous text'
# One line, wider than the AI box
LONG_PROMPT = 'a small red cat with a very long tail sitting on a blue box in the rain at night'


def panel(*, color_well_rect=None, strip_slot_rects=()) -> pygame.Rect:
    """The AI panel's rect on an 800x600 screen for this colour well and these film strip slots.

    Returns:
        pygame.Rect: The text box's rect.

    """
    return editor_setup.ai_panel_rect(
        color_well_rect=color_well_rect,
        strip_slot_rects=list(strip_slot_rects),
        screen_width=SCREEN_WIDTH,
        screen_height=SCREEN_HEIGHT,
    )


class TestAIPanelRect:
    """editor_setup.ai_panel_rect: the one rule both setup and re-placement follow."""

    def test_without_color_well_the_panel_takes_the_rightmost_200_pixels(self):
        """With no color well, the panel starts 200 pixels from the right edge, at the bottom."""
        rect = panel()

        assert (rect.x, rect.width) == (SCREEN_WIDTH - 200, 200)
        assert rect.y == SCREEN_HEIGHT - editor_setup.AI_PANEL_HEIGHT

    def test_panel_sits_30_pixels_below_the_second_film_strip_slot(self):
        """From the color well's right edge, 30 pixels below the second of two slots."""
        rect = panel(
            color_well_rect=pygame.Rect(0, 0, 500, 50),
            strip_slot_rects=[pygame.Rect(501, 0, 299, 100), pygame.Rect(501, 100, 299, 100)],
        )

        assert (rect.x, rect.width) == (501, SCREEN_WIDTH - 501)
        assert rect.y == 200 + 30

    def test_panel_below_a_low_second_slot_is_clamped_to_the_screen(self):
        """A second slot near the bottom cannot push the panel off the screen."""
        rect = panel(
            strip_slot_rects=[pygame.Rect(600, 0, 200, 100), pygame.Rect(600, 500, 200, 90)],
        )

        assert rect.bottom == SCREEN_HEIGHT


class TestTheEditorPlacesItsAIPanelByTheRule:
    """The real editor's setup and re-placement both follow ai_panel_rect."""

    def test_setup_puts_the_label_right_above_the_panel(self, bitmap_editor):
        assert bitmap_editor.debug_text.rect == editor_setup.editor_ai_panel_rect(bitmap_editor)
        assert bitmap_editor.ai_label.rect.bottom == bitmap_editor.debug_text.rect.top
        assert bitmap_editor.ai_label.rect.height == editor_setup.AI_LABEL_HEIGHT

    def test_re_placement_after_film_strips_appear_follows_the_rule(self, bitmap_editor, tmp_path):
        open_sprite(editor=bitmap_editor, directory=tmp_path, frame_counts={'idle': 1, 'walk': 1})

        bitmap_editor.update_ai_sprite_position()

        assert bitmap_editor.debug_text.rect == editor_setup.editor_ai_panel_rect(bitmap_editor)
        assert bitmap_editor.ai_label.rect.bottom == bitmap_editor.debug_text.rect.top


class TestTheAIPromptInTheRunningEditor:
    """Real mouse and key events, through the real frame loop, submit the prompt to the AI."""

    @pytest.mark.draws_frames
    def test_ctrl_enter_submits_the_prompt_once(self, mocker):
        """Click the box, type, Ctrl+Enter: one submit, its answer shown, the keyboard free."""
        submitted = mocker.spy(AIManager, 'on_text_submit_event')
        modifiers_before = pygame.key.get_mods()
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            prompt_box = editor.scene.debug_text
            editor.click(prompt_box.rect.center)
            assert held_input_focus_widgets() == [prompt_box]
            for key in (pygame.K_c, pygame.K_a, pygame.K_t):
                editor.press_key(key)

            # The box asks the frame's polled input for Control, which a posted key never holds
            pygame.key.set_mods(pygame.KMOD_LCTRL)
            try:
                editor.key_down(pygame.K_RETURN)
            finally:
                pygame.key.set_mods(modifiers_before)
            editor.key_up(pygame.K_RETURN)
            editor.settle()

            submitted.assert_called_once_with(mocker.ANY, 'cat')
            # The run has the AI off, and the editor answers so in the box
            assert 'Lucid Circuit is off' in prompt_box.text
            assert prompt_box.is_active is False
            assert held_input_focus_widgets() == []

    @staticmethod
    def _press_with_control(editor, *keys):
        """Press each key with the Control the box polls held."""
        modifiers_before = pygame.key.get_mods()
        for key in keys:
            # The box asks the frame's polled input for Control, which a posted key never holds
            pygame.key.set_mods(pygame.KMOD_LCTRL)
            try:
                editor.key_down(key)
            finally:
                pygame.key.set_mods(modifiers_before)
            editor.key_up(key)

    @staticmethod
    def _type(editor, text):
        """Type the text into the focused box, a key a frame."""
        for character in text:
            key = pygame.K_RETURN if character == '\n' else pygame.key.key_code(character)
            for event_type in (pygame.KEYDOWN, pygame.KEYUP):
                editor.run_frame(
                    pygame.event.Event(event_type, key=key, unicode=character, mod=0, scancode=0)
                )

    def _assert_submitted(self, editor, submitted, mocker, text):
        """Ctrl+Enter hands the AI manager the text, though the box draws it on more lines."""
        box = editor.scene.debug_text
        assert len(box.wrapped_text.split('\n')) > len(text.split('\n'))
        self._press_with_control(editor, pygame.K_RETURN)
        submitted.assert_called_once_with(mocker.ANY, text)

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'text', [LONG_PROMPT, f'  {LONG_PROMPT}', f'one\n\n{LONG_PROMPT}\ntwo']
    )
    def test_a_long_prompt_is_submitted_as_typed(self, mocker, text):
        """No wrap the box draws reaches the AI: typed newlines and leading spaces do."""
        submitted = mocker.spy(AIManager, 'on_text_submit_event')
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            editor.click(editor.scene.debug_text.rect.center)

            self._type(editor, text)

            self._assert_submitted(editor, submitted, mocker, text)

    @pytest.mark.draws_frames
    def test_a_long_prompt_copied_and_pasted_back_is_submitted_as_typed(self, mocker):
        """Ctrl+C, Ctrl+D (clear), Ctrl+V: the clipboard held no wraps."""
        submitted = mocker.spy(AIManager, 'on_text_submit_event')
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            box = editor.scene.debug_text
            editor.click(box.rect.center)
            self._type(editor, LONG_PROMPT)

            self._press_with_control(editor, pygame.K_c, pygame.K_d)
            assert not box.text
            self._press_with_control(editor, pygame.K_v)

            self._assert_submitted(editor, submitted, mocker, LONG_PROMPT)

    @pytest.mark.draws_frames
    def test_a_loaded_description_is_submitted_as_it_is_in_the_file(self, mocker, tmp_path):
        """Opening a sprite shows its description; submitted unedited, it has no wraps."""
        submitted = mocker.spy(AIManager, 'on_text_submit_event')
        sprite = make_real_animated_sprite(frame_counts={'idle': 2}, frame_size=(4, 4))
        sprite.description = LONG_PROMPT
        sprite_file = tmp_path / 'described.toml'
        sprite.save(str(sprite_file))
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            editor.scene.load_opened_file(sprite_file)
            editor.settle()
            editor.click(editor.scene.debug_text.rect.center)

            self._assert_submitted(editor, submitted, mocker, LONG_PROMPT)

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI returned error/apology message'
    )
    def test_a_prompt_with_an_ai_error_added_keeps_its_line(self, mocker):
        """The AI's refusal goes below the prompt; the prompt above it has no wraps."""
        submitted = mocker.spy(AIManager, 'on_text_submit_event')
        with running_editor_manager() as manager:
            editor = UndoingEditor(manager)
            editor.settle()
            editor.click(editor.scene.debug_text.rect.center)
            self._type(editor, LONG_PROMPT)

            editor.scene._ai_integration._handle_ai_error_message('no such request', 'Sorry.')
            editor.settle()

            self._assert_submitted(editor, submitted, mocker, f'{LONG_PROMPT}\n\nSorry.')


class TestInitUndoRedoSystem:
    """Test EditorSetup.init_undo_redo_system."""

    def test_already_initialized_editor_keeps_its_font(self, bitmap_editor):
        """An editor the engine already initialized keeps its font option; undo starts fresh."""
        bitmap_editor.options['font_name'] = 'courier'

        EditorSetup(editor=bitmap_editor).init_undo_redo_system()

        assert bitmap_editor.options['font_name'] == 'courier'
        assert bitmap_editor.undo_redo_manager.max_history == 50
        assert bitmap_editor.current_pixel_changes_dict == {}
        assert bitmap_editor.pixel_change_timer is None


class FakeVoiceEventManager:
    """A stand-in VoiceEventManager that records commands instead of opening a microphone."""

    def __init__(self, logger=None) -> None:
        """Record the logger and start with no commands, not listening."""
        self.logger = logger
        self.commands = {}
        self.listening = False

    def is_available(self) -> bool:
        """Report a microphone as available.

        Returns:
            bool: Always True.

        """
        return True

    def register_command(self, phrase, callback) -> None:
        """Remember the callback for the phrase."""
        self.commands[phrase] = callback

    def start_listening(self) -> None:
        """Mark the manager as listening."""
        self.listening = True


class UnavailableVoiceEventManager(FakeVoiceEventManager):
    """A stand-in VoiceEventManager that finds no microphone."""

    def is_available(self) -> bool:
        """Report no microphone.

        Returns:
            bool: Always False.

        """
        return False


class TestSetupVoiceRecognition:
    """Test EditorSetup.setup_voice_recognition with a voice manager present."""

    def test_available_voice_manager_registers_commands_and_listens(self, bitmap_editor, mocker):
        """An available voice manager gets every clear command and starts listening."""
        mocker.patch.object(editor_setup, 'VoiceEventManager', FakeVoiceEventManager)
        bitmap_editor.debug_text.text = EARLIER_TEXT

        EditorSetup(editor=bitmap_editor).setup_voice_recognition()

        voice_manager = bitmap_editor.voice_manager
        assert isinstance(voice_manager, FakeVoiceEventManager)
        assert voice_manager.listening is True
        assert set(voice_manager.commands) == {
            'clear the ai sprite box',
            'clear ai sprite box',
            'clear ai box',
            'clear the ai sprite',
            'clear ai sprite',
            'clear the ai sprite window',
            'clear ai sprite window',
        }
        voice_manager.commands['clear ai box']()
        assert not bitmap_editor.debug_text.text

    def test_voice_manager_without_microphone_is_dropped(self, bitmap_editor, mocker):
        """A voice manager that reports no microphone is discarded and never listens."""
        mocker.patch.object(editor_setup, 'VoiceEventManager', UnavailableVoiceEventManager)

        EditorSetup(editor=bitmap_editor).setup_voice_recognition()

        assert bitmap_editor.voice_manager is None
