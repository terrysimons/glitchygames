"""Bitmappy asks before anything replaces a drawing with unsaved changes.

Load (the dialog and a browser's file picker), New, a file dropped on the canvas and an AI sprite
all replace the canvas's content. Each goes through one guard, ``replace_content_after_asking``:
with nothing unsaved it proceeds at once; with unsaved changes the editor shows the replace prompt
(the quit prompt's kind: Save... focused, Discard changes, Cancel), and

- Cancel leaves everything as it was (the pixels, the undo history, the film strips);
- Discard changes replaces the sprite;
- Save... opens the Save dialog and replaces only once the save worked.

A path that bypassed the guard would lose hours of pixel work to one stray drop
(bugs/2026-12-28-bitmappy-replaced-unsaved-work-without-asking.md).

The real editor runs in the engine's frame harness and is driven with posted input.
"""

from __future__ import annotations

import ast
import queue
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pygame
import pytest
from src.apps.bitmappy.tests.running_editor_support import (
    RunningEditor,
    UndoingEditor,
    running_editor_with_posted_input,
)
from src.apps.bitmappy.tests.test_bitmappy_file_io import (
    _make_a_new_canvas_with_the_dialog,
    _open_from_the_browser,
    _open_with_the_load_dialog,
)
from src.apps.bitmappy.tests.test_bitmappy_quit_prompt import (
    PAINT_COLOR,
    SAVE_FAILED_MESSAGE,
    SAVE_LOGGER,
    SETTLE_FRAMES,
    SMALL_SPRITE_COLOR,
    SMALL_SPRITE_TOML,
    _choose,
    _confirm_the_save_dialog,
    _painted,
    _pixel_at,
)
from src.apps.bitmappy.tests.training_library_support import use_training_library

from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.models import AIRequestState, AIResponse
from glitchygames.ui.dialogs import ConfirmationDialogScene

if TYPE_CHECKING:
    from collections.abc import Callable

# The replace prompt's choices, left to right
REPLACE_PROMPT_LABELS = ('Save...', 'Discard changes', 'Cancel')
# The size the New dialog is given
NEW_CANVAS_SIZE = 8
# The color of a dropped picture (write_picture)
PICTURE_COLOR = (0, 160, 0)
SOURCE_FOLDER = Path(__file__).resolve().parents[1] / 'src' / 'bitmappy'


def _replace_prompt(editor: RunningEditor) -> ConfirmationDialogScene | None:
    """The replace prompt, when it is the active scene.

    Returns:
        ConfirmationDialogScene | None: The prompt, or None when another scene is active.

    """
    scene = editor.manager.active_scene
    if isinstance(scene, ConfirmationDialogScene):
        assert tuple(choice.label for choice in scene.choices) == REPLACE_PROMPT_LABELS
        return scene
    return None


class _AnswerQueue(queue.Queue):
    """The AI worker's answers, in this process; closing it is nothing."""

    def close(self) -> None:
        """Do nothing: there is no worker process behind it."""


@dataclass(frozen=True)
class ReplacingPath:
    """One way to replace the canvas's content, and how to see that it did."""

    name: str
    start: Callable[..., None]
    replaced: Callable[[RunningEditor], bool]


def _start_the_load_dialog(
    editor: UndoingEditor, folder: Path, content: str = SMALL_SPRITE_TOML
) -> None:
    """File > Load, posted: click the menu item, type the name, click Load."""
    ball = folder / 'ball.toml'
    ball.write_text(content, encoding='utf-8')
    _open_with_the_load_dialog(editor, ball)
    editor.settle(SETTLE_FRAMES)


def _start_the_browser_picker(
    editor: UndoingEditor, folder: Path, content: str = SMALL_SPRITE_TOML
) -> None:
    """File > Load in a browser: click the menu item; the picker hands the file over."""
    chosen = folder / 'ball.toml'
    chosen.write_text(content, encoding='utf-8')
    _open_from_the_browser(editor, chosen)
    editor.settle(SETTLE_FRAMES)


def _start_a_new_canvas(
    editor: UndoingEditor, folder: Path, content: str = SMALL_SPRITE_TOML
) -> None:
    """File > New, posted: click the menu item, type a size, click Create."""
    _make_a_new_canvas_with_the_dialog(editor, f'{NEW_CANVAS_SIZE}x{NEW_CANVAS_SIZE}')
    editor.settle(SETTLE_FRAMES)


def _start_a_drop(editor: RunningEditor, folder: Path, content: str = SMALL_SPRITE_TOML) -> None:
    """Drop a sprite file on the canvas."""
    dropped = folder / 'ball.toml'
    dropped.write_text(content, encoding='utf-8')
    editor.drop_file_at(dropped, position=editor.scene.canvas.rect.center)
    editor.settle(SETTLE_FRAMES)


def _queue_answers(
    editor: RunningEditor, *request_ids: str, content: str = SMALL_SPRITE_TOML
) -> _AnswerQueue:
    """Make requests pending, as a submit does, and queue the worker's answer to each.

    Returns:
        _AnswerQueue: The queue the editor's AI manager reads answers from.

    """
    answers = _AnswerQueue()
    ai_manager = editor.scene._ai_integration
    for request_id in request_ids:
        ai_manager.pending_ai_requests[request_id] = AIRequestState(original_prompt='a ball')
        answers.put((request_id, AIResponse(content=content)))
    ai_manager.ai_response_queue = answers
    return answers


def _start_an_ai_answer(
    editor: RunningEditor, folder: Path, content: str = SMALL_SPRITE_TOML
) -> None:
    """The AI worker's answer arrives."""
    _queue_answers(editor, 'request-1', content=content)
    editor.settle(SETTLE_FRAMES)


def _loaded_the_small_sprite(editor: RunningEditor) -> bool:
    return _pixel_at(editor, x=0, y=0) == SMALL_SPRITE_COLOR


def _made_the_new_canvas(editor: RunningEditor) -> bool:
    return editor.scene.canvas.pixels_across == NEW_CANVAS_SIZE


PATHS = (
    ReplacingPath('load dialog', _start_the_load_dialog, _loaded_the_small_sprite),
    ReplacingPath('browser picker', _start_the_browser_picker, _loaded_the_small_sprite),
    ReplacingPath('new canvas', _start_a_new_canvas, _made_the_new_canvas),
    ReplacingPath('canvas drop', _start_a_drop, _loaded_the_small_sprite),
    ReplacingPath('ai answer', _start_an_ai_answer, _loaded_the_small_sprite),
)
# The ways a file reaches the canvas
LOAD_PATH_NAMES = ('load dialog', 'browser picker', 'canvas drop')
EVERY_PATH = pytest.mark.parametrize('path', PATHS, ids=[path.name for path in PATHS])


@pytest.fixture(autouse=True)
def _ai_has_no_training_examples(mocker, tmp_path, monkeypatch):
    """Work in the test's folder, and give the AI no training examples (no library to read)."""
    use_training_library(mocker, examples=[])
    monkeypatch.chdir(tmp_path)


def _kept_everything(editor: RunningEditor, *, undo_steps: int) -> bool:
    """Whether the drawing, its undo history and its unsaved mark are all as they were."""
    return (
        _pixel_at(editor, x=0, y=0) == PAINT_COLOR
        and editor.undo_steps() == undo_steps
        and editor.scene.has_unsaved_changes()
        and editor.manager.active_scene is editor.scene
    )


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestWithUnsavedChanges:
    """Each way of replacing the sprite asks first, and each choice does what it says."""

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_it_asks_and_replaces_nothing_yet(self, path, tmp_path):
        """The prompt shows over the drawing, which is still the painted one."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            undo_steps = editor.undo_steps()

            path.start(editor, tmp_path)

            prompt = _replace_prompt(editor)
            assert prompt is not None
            assert prompt.focused_choice == 0
            assert not path.replaced(editor)
            assert editor.scene.has_unsaved_changes()
            # The paused editor still holds its drawing
            assert editor.undo_steps() == undo_steps

    @pytest.mark.draws_frames
    @EVERY_PATH
    @pytest.mark.parametrize('cancel_keys', [[pygame.K_ESCAPE], [pygame.K_RIGHT, pygame.K_RIGHT]])
    def test_cancel_leaves_everything_as_it_was(self, path, tmp_path, cancel_keys):
        """Esc, or the Cancel button chosen: the pixels, undo history and strips are untouched."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            undo_steps = editor.undo_steps()
            strips = dict(editor.scene.film_strip_sprites)
            path.start(editor, tmp_path)
            assert _replace_prompt(editor) is not None

            _choose(editor, keys=cancel_keys + ([pygame.K_RETURN] if len(cancel_keys) > 1 else []))

            assert _kept_everything(editor, undo_steps=undo_steps)
            assert not path.replaced(editor)
            assert editor.scene.film_strip_sprites == strips
            assert _replace_prompt(editor) is None

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_discard_replaces_the_sprite(self, path, tmp_path):
        """Discard changes: the sprite is replaced, and nothing else asks."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            path.start(editor, tmp_path)
            assert _replace_prompt(editor) is not None

            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            assert path.replaced(editor)
            assert editor.manager.active_scene is editor.scene
            assert _replace_prompt(editor) is None

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_save_saves_then_replaces(self, path, tmp_path):
        """Save...: the Save dialog opens; once the save worked the sprite is replaced."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            path.start(editor, tmp_path)
            assert _replace_prompt(editor) is not None

            _choose(editor, keys=[pygame.K_RETURN])
            _confirm_the_save_dialog(editor, file_name='mine.toml')

            assert (tmp_path / 'mine.toml').is_file()
            assert _holds_the_color(tmp_path / 'mine.toml', PAINT_COLOR)
            assert path.replaced(editor)
            assert editor.manager.active_scene is editor.scene

    @pytest.mark.draws_frames
    @EVERY_PATH
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    def test_a_failed_save_does_not_replace(self, path, tmp_path):
        """Save... that could not write the file: the drawing is kept, still unsaved."""
        (tmp_path / 'not-a-folder').write_text('', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            undo_steps = editor.undo_steps()
            path.start(editor, tmp_path)
            _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='not-a-folder/mine.toml')

            assert not path.replaced(editor)
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR
            assert editor.undo_steps() == undo_steps
            assert editor.scene.has_unsaved_changes()

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_cancelling_the_save_dialog_does_not_replace(self, path, tmp_path):
        """Save..., then Cancel in the Save dialog: back to the drawing, nothing replaced."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            undo_steps = editor.undo_steps()
            path.start(editor, tmp_path)
            _choose(editor, keys=[pygame.K_RETURN])

            _choose(editor, keys=[pygame.K_ESCAPE])

            assert not path.replaced(editor)
            assert _kept_everything(editor, undo_steps=undo_steps)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestWithNothingUnsaved:
    """With nothing to lose, no prompt: the sprite is replaced at once."""

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_it_replaces_at_once(self, path, tmp_path):
        """A drawing nothing has changed since it was made: no prompt."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            assert not editor.scene.has_unsaved_changes()

            path.start(editor, tmp_path)

            assert _replace_prompt(editor) is None
            assert path.replaced(editor)

    @pytest.mark.draws_frames
    @EVERY_PATH
    def test_a_saved_drawing_replaces_at_once(self, path, tmp_path):
        """Painted, then saved: nothing unsaved, so no prompt."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            editor.scene.remember_content_as_saved()

            path.start(editor, tmp_path)

            assert _replace_prompt(editor) is None
            assert path.replaced(editor)


def _holds_the_color(path: Path, color: tuple[int, int, int]) -> bool:
    """Whether the sprite file Save wrote has a color of this value.

    Returns:
        bool: True when it has.

    """
    text = path.read_text(encoding='utf-8')
    red, green, blue = color
    return f'red = {red}' in text and f'green = {green}' in text and f'blue = {blue}' in text


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAnAiAnswerThatArrivesWhileThePromptIsUp:
    """The AI's answers wait in the queue while the player answers; none is dropped silently."""

    @pytest.mark.draws_frames
    def test_the_next_answer_is_offered_after_the_first_is_answered(self, tmp_path):
        """Two answers: the first asks, the second waits, and is offered once the first is done."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            answers = _queue_answers(editor, 'request-1', 'request-2')

            editor.settle(SETTLE_FRAMES)

            assert _replace_prompt(editor) is not None
            assert answers.qsize() == 1

            _choose(editor, keys=[pygame.K_ESCAPE])

            # The first was declined, and says so; the second is offered next
            assert 'your drawing was kept' in editor.scene.debug_text.text
            editor.settle(SETTLE_FRAMES)
            assert _replace_prompt(editor) is not None
            assert answers.qsize() == 0
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR

    @pytest.mark.draws_frames
    def test_cancelling_the_save_dialog_declines_the_answer(self, tmp_path):
        """Save..., then Cancel in the Save dialog: the drawing is kept, it says so, no leak."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _start_an_ai_answer(editor, tmp_path)
            _choose(editor, keys=[pygame.K_RETURN])

            _choose(editor, keys=[pygame.K_ESCAPE])

            assert 'your drawing was kept' in editor.scene.debug_text.text
            assert not editor.scene._ai_integration.pending_ai_requests
            assert not editor.scene.replacement_is_waiting
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR

    @pytest.mark.draws_frames
    @pytest.mark.expected_log('ERROR', SAVE_LOGGER, SAVE_FAILED_MESSAGE)
    def test_a_failed_save_declines_the_answer(self, tmp_path):
        """Save... that could not write: the drawing is kept, it says so, the request is gone."""
        (tmp_path / 'not-a-folder').write_text('', encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _start_an_ai_answer(editor, tmp_path)
            _choose(editor, keys=[pygame.K_RETURN])

            _confirm_the_save_dialog(editor, file_name='not-a-folder/mine.toml')
            editor.settle(SETTLE_FRAMES)

            assert 'your drawing was kept' in editor.scene.debug_text.text
            assert not editor.scene._ai_integration.pending_ai_requests
            assert not editor.scene.replacement_is_waiting
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR

    @pytest.mark.draws_frames
    def test_cancel_says_the_drawing_was_kept(self, tmp_path):
        """Cancel on an AI answer shows why nothing loaded, in the AI's text box."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _start_an_ai_answer(editor, tmp_path)

            _choose(editor, keys=[pygame.K_ESCAPE])

            assert 'your drawing was kept' in editor.scene.debug_text.text


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestARequestThatIsReplacedWhileWaiting:
    """A newer replacement replaces a waiting one, which counts as declined and says so."""

    @pytest.mark.draws_frames
    def test_three_drops_in_one_frame_ask_about_the_first_and_drop_the_second(self, tmp_path):
        """The first drop asks; the second waits; the third replaces the second."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            for name, content in (
                ('first', SMALL_SPRITE_TOML),
                ('second', GREEN_SPRITE_TOML),
                ('third', BLUE_SPRITE_TOML),
            ):
                (tmp_path / f'{name}.toml').write_text(content, encoding='utf-8')
            drops = [
                pygame.event.Event(pygame.DROPFILE, file=str(tmp_path / f'{name}.toml'))
                for name in ('first', 'second', 'third')
            ]
            pointer_before = editor.mouse_position

            editor.run_frame(editor.motion_to(editor.scene.canvas.rect.center), *drops)
            editor.run_frame(editor.motion_to(pointer_before))
            editor.settle(SETTLE_FRAMES)

            prompt = _replace_prompt(editor)
            assert prompt is not None
            assert editor.scene.replacement_is_waiting
            assert editor.scene.debug_text.text == (
                'Loading second.toml was dropped: a newer request replaced it.'
            )
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR

            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])
            editor.settle(SETTLE_FRAMES)

            # The first was loaded; the one that waited is the third, never the second
            assert _pixel_at(editor, x=0, y=0) == BLUE_SPRITE_COLOR

    @pytest.mark.draws_frames
    def test_a_window_close_while_the_prompt_is_up_leaves_it_up(self, tmp_path):
        """The quit prompt's convention: the editor says no to a close, and the prompt stays."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            _start_a_drop(editor, tmp_path)
            assert _replace_prompt(editor) is not None

            editor.run_frame(pygame.event.Event(pygame.QUIT))
            editor.settle(SETTLE_FRAMES)

            assert _replace_prompt(editor) is not None
            assert editor.manager.quit_requested is not True
            _choose(editor, keys=[pygame.K_ESCAPE])
            assert _replace_prompt(editor) is None
            assert _pixel_at(editor, x=0, y=0) == PAINT_COLOR


# The same sprite in another color, as the AI's next answer
GREEN_SPRITE_TOML = SMALL_SPRITE_TOML.replace(
    'red = 255\ngreen = 0\nblue = 0', 'red = 0\ngreen = 255\nblue = 0'
)
GREEN_SPRITE_COLOR = (0, 255, 0)
BLUE_SPRITE_TOML = SMALL_SPRITE_TOML.replace(
    'red = 255\ngreen = 0\nblue = 0', 'red = 0\ngreen = 0\nblue = 255'
)
BLUE_SPRITE_COLOR = (0, 0, 255)
# A file the canvas refuses: not TOML
REFUSED_FILE_TEXT = 'this is not a sprite file ['
REFUSED_LOAD_LOG = (
    'ERROR',
    'game.tools.bitmappy',
    'Error in on_load_file_event for animated sprite',
)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAnUntouchedAiResultIsReplacedWithoutAsking:
    """An AI answer counts as unsaved, but refining it while it is untouched loses nothing.

    The editor remembers the content fingerprint right after the last AI result loaded
    (``remember_content_as_ai_result``); an answer replaces a canvas still equal to it unasked.
    Any edit makes it ask.
    """

    @pytest.mark.draws_frames
    def test_refining_twice_with_no_edit_asks_nothing(self, tmp_path):
        """Answer, answer again with the sprite untouched: no prompt, the second is loaded."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            _start_an_ai_answer(editor, tmp_path)
            assert _pixel_at(editor, x=0, y=0) == SMALL_SPRITE_COLOR
            assert editor.scene.has_unsaved_changes()

            _start_an_ai_answer(editor, tmp_path, GREEN_SPRITE_TOML)

            assert _replace_prompt(editor) is None
            assert _pixel_at(editor, x=0, y=0) == GREEN_SPRITE_COLOR

    @pytest.mark.draws_frames
    def test_an_edit_after_the_answer_makes_the_next_one_ask(self, tmp_path):
        """Answer, paint a pixel, answer again: the prompt shows and nothing is replaced yet."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            _start_an_ai_answer(editor, tmp_path)
            editor.paint(x=1, y=1, color=PAINT_COLOR)

            _start_an_ai_answer(editor, tmp_path, GREEN_SPRITE_TOML)

            assert _replace_prompt(editor) is not None
            assert _pixel_at(editor, x=0, y=0) == SMALL_SPRITE_COLOR
            assert _pixel_at(editor, x=1, y=1) == PAINT_COLOR

    @pytest.mark.draws_frames
    def test_undoing_back_to_the_answer_counts_as_untouched(self, tmp_path):
        """Answer, paint, undo, answer: the canvas is exactly the answer again, so no prompt."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            _start_an_ai_answer(editor, tmp_path)
            editor.paint(x=1, y=1, color=PAINT_COLOR)
            editor.press_with_control(pygame.K_z)
            editor.settle(SETTLE_FRAMES)

            _start_an_ai_answer(editor, tmp_path, GREEN_SPRITE_TOML)

            assert _replace_prompt(editor) is None
            assert _pixel_at(editor, x=0, y=0) == GREEN_SPRITE_COLOR

    @pytest.mark.draws_frames
    def test_saving_between_answers_asks_nothing(self, tmp_path):
        """Answer, save, answer, answer: the saved sprite is replaced, then the untouched result."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            _start_an_ai_answer(editor, tmp_path)
            editor.scene.canvas.on_save_file_event(str(tmp_path / 'mine.toml'))
            editor.scene.remember_content_as_saved()

            _start_an_ai_answer(editor, tmp_path, GREEN_SPRITE_TOML)
            assert _replace_prompt(editor) is None
            _start_an_ai_answer(editor, tmp_path)

            assert _replace_prompt(editor) is None
            assert _pixel_at(editor, x=0, y=0) == SMALL_SPRITE_COLOR

    @pytest.mark.draws_frames
    def test_work_that_is_not_an_ai_result_still_asks(self, tmp_path):
        """Painted by hand, never an AI result: the answer asks, as before."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)

            _start_an_ai_answer(editor, tmp_path)

            assert _replace_prompt(editor) is not None

    @pytest.mark.draws_frames
    def test_a_load_over_an_untouched_ai_result_still_asks(self, tmp_path):
        """Only an AI answer is let through: Load over the AI's untouched result asks."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            editor.settle()
            _start_an_ai_answer(editor, tmp_path)

            _start_the_load_dialog(editor, tmp_path, GREEN_SPRITE_TOML)

            assert _replace_prompt(editor) is not None


PATHS_THAT_LOAD_A_FILE = tuple(path for path in PATHS if path.name in LOAD_PATH_NAMES)
FILE_PATH = pytest.mark.parametrize(
    'path', PATHS_THAT_LOAD_A_FILE, ids=[path.name for path in PATHS_THAT_LOAD_A_FILE]
)


@pytest.mark.usefixtures('widgets_let_go_of_the_focus')
class TestAFileIsCheckedBeforeAsking:
    """A file the canvas refuses shows only its error; a good one asks, then loads what was read."""

    @pytest.mark.draws_frames
    @FILE_PATH
    @pytest.mark.expected_log(*REFUSED_LOAD_LOG)
    def test_a_refused_file_gets_its_error_and_no_prompt(self, path, tmp_path):
        """Over unsaved work a corrupt file is refused with its notice: no question, no change."""
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            undo_steps = editor.undo_steps()

            path.start(editor, tmp_path, REFUSED_FILE_TEXT)

            assert _replace_prompt(editor) is None
            assert editor.scene.debug_text.text.startswith('Error loading sprite')
            assert _kept_everything(editor, undo_steps=undo_steps)

    @pytest.mark.draws_frames
    @FILE_PATH
    def test_a_good_file_asks_then_loads_without_parsing_again(self, path, tmp_path, mocker):
        """The file is read once, before the question; Discard loads that result."""
        read_file = mocker.spy(AnimatedCanvasSprite, '_load_sprite_from_file')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)

            path.start(editor, tmp_path)

            assert _replace_prompt(editor) is not None
            assert read_file.call_count == 1
            assert not path.replaced(editor)

            _choose(editor, keys=[pygame.K_RIGHT, pygame.K_RETURN])

            assert path.replaced(editor)
            assert read_file.call_count == 1


# Every call of ``on_load_file_event`` in the editor's sources, by the function it is in
LOADERS = {
    ('editor.py', 'setup'): 'startup --file: nothing is open yet, so nothing to lose',
    ('editor.py', '_load_file_after_asking'): 'Load dialog and browser picker: inside the guard',
    ('file_io.py', '_load_sprite_into_canvas'): 'canvas drop: reached only through the guard',
    ('ai_manager.py', '_load_animated_ai_sprite'): 'AI: reached only through the guard',
    ('ai_manager.py', '_load_static_ai_sprite'): 'AI: reached only through the guard',
}


class TestNoPathReplacesWithoutAsking:
    """The invariant: every caller of the content-replacing calls is the guard or behind it."""

    @staticmethod
    def _calls_of(name: str) -> list[tuple[str, str, ast.Call]]:
        """Every call of a method or function called ``name`` in the sources.

        Returns:
            list[tuple[str, str, ast.Call]]: The file, the function it is in and the call.

        """
        found = []
        for source in sorted(SOURCE_FOLDER.rglob('*.py')):
            tree = ast.parse(source.read_text(encoding='utf-8'))
            for function in ast.walk(tree):
                if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                for node in ast.walk(function):
                    if not isinstance(node, ast.Call):
                        continue
                    callee = node.func
                    called = (
                        callee.attr
                        if isinstance(callee, ast.Attribute)
                        else getattr(callee, 'id', None)
                    )
                    if called == name:
                        found.append((str(source.relative_to(SOURCE_FOLDER)), function.name, node))
        return found

    @staticmethod
    def _references_of(name: str) -> set[tuple[str, str]]:
        """Every place (file, function) that names ``name`` as an attribute, call or not.

        Returns:
            set[tuple[str, str]]: The places.

        """
        places = set()
        for source in sorted(SOURCE_FOLDER.rglob('*.py')):
            tree = ast.parse(source.read_text(encoding='utf-8'))
            for function in ast.walk(tree):
                if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                    for node in ast.walk(function):
                        if isinstance(node, ast.Attribute) and node.attr == name:
                            places.add((str(source.relative_to(SOURCE_FOLDER)), function.name))
        return places

    def test_the_callers_of_the_canvas_load_are_the_known_ones(self):
        """A new caller of the canvas load must join this list, and the guard (or say why not)."""
        callers = {
            (file_name, function) for file_name, function, _ in self._calls_of('on_load_file_event')
        }
        # animated_canvas.py defines the load; its own tests and calls are the loader itself
        callers = {entry for entry in callers if entry[0] != 'animated_canvas.py'}

        assert callers == set(LOADERS)

    def test_each_guarded_caller_is_reached_only_through_the_guard(self):
        """The functions that load for a drop and for the AI, and the New canvas, run only from it.

        Each is named only inside the lambda handed to ``replace_content_after_asking``'s caller,
        so no other path reaches it.
        """
        assert self._references_of('_load_dropped_file') == {('file_io.py', '_try_canvas_drop')}
        assert self._references_of('_replace_with_new_canvas') == {
            ('editor.py', 'on_new_file_event')
        }
        assert self._references_of('_load_ai_sprite_and_forget_request') == {
            ('ai_manager.py', '_load_ai_sprite_after_asking')
        }
        # The AI's loaders run only from the AI's own load, which only the guarded entry reaches
        assert {function for file_name, function, _ in self._calls_of('_load_ai_sprite')} == {
            '_load_ai_sprite_and_forget_request'
        }

    def test_the_guarded_entries_hand_the_guard_the_load(self):
        """Load, the picker, the drop, New and the AI each call the guard in their own function."""
        guard_callers = {
            (file_name, function)
            for file_name, function, _ in self._calls_of('replace_content_after_asking')
        }

        assert guard_callers >= {
            ('editor.py', '_load_file_after_asking'),
            ('editor.py', 'on_new_file_event'),
            ('file_io.py', '_try_canvas_drop'),
            ('ai_manager.py', '_load_ai_sprite_after_asking'),
        }


class TestTheCanvasRefusesALoadOutsideTheGuard:
    """The invariant at run time: a path that goes around the guard fails when it runs.

    The source scan above is the backstop; these plants take the ways it cannot see (an alias,
    a ``getattr``, a call of a private step).
    """

    @pytest.fixture
    def idle_editor(self, tmp_path):
        """The real editor, with a sprite file to load.

        Yields:
            UndoingEditor: The editor.

        """
        (tmp_path / 'ball.toml').write_text(SMALL_SPRITE_TOML, encoding='utf-8')
        with running_editor_with_posted_input(UndoingEditor) as editor:
            _painted(editor)
            yield editor

    @pytest.mark.draws_frames
    @pytest.mark.parametrize(
        'how',
        ['direct', 'alias', 'getattr', 'private step'],
    )
    def test_a_load_outside_the_guard_raises_and_changes_nothing(self, idle_editor, tmp_path, how):
        """Each way of calling the canvas's load without the guard raises, and the drawing stays."""
        canvas = idle_editor.scene.canvas
        path = str(tmp_path / 'ball.toml')
        loader_name = 'on_load_file_event'
        aliased_load = canvas.on_load_file_event
        loaders = {
            'direct': lambda: canvas.on_load_file_event(path),
            'alias': lambda: aliased_load(path),
            'getattr': lambda: getattr(canvas, loader_name)(path),
            'private step': lambda: canvas._load_file_into_canvas(path, counts_as_saved=True),
        }

        with pytest.raises(RuntimeError, match='replace_content_after_asking'):
            loaders[how]()

        assert _pixel_at(idle_editor, x=0, y=0) == PAINT_COLOR
        assert idle_editor.scene.has_unsaved_changes()

    @pytest.mark.draws_frames
    def test_a_new_canvas_outside_the_guard_raises(self, idle_editor):
        """The New step is refused the same way."""
        with pytest.raises(RuntimeError, match='replace_content_after_asking'):
            idle_editor.scene._replace_with_new_canvas(width=8, height=8, pixel_size=1)

        assert _pixel_at(idle_editor, x=0, y=0) == PAINT_COLOR

    @pytest.mark.draws_frames
    def test_the_guard_closes_again_after_the_replacement(self, idle_editor):
        """Inside the guard's proceed it is open; after it, closed (also when proceed raises)."""
        scene = idle_editor.scene
        seen: list[bool] = []
        scene.remember_content_as_saved()

        scene.replace_content_after_asking(
            what='A test', proceed=lambda: seen.append(scene.content_replacement_is_open)
        )

        assert seen == [True]
        assert not scene.content_replacement_is_open
