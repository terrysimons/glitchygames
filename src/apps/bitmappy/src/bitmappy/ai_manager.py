"""AI manager for the Bitmappy editor.

Manages AI sprite generation requests, response processing, and sprite loading
from AI-generated content. Extracted from BitmapEditorScene to reduce class complexity.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import multiprocessing
import os
import tempfile
import tomllib
import weakref
from pathlib import Path
from queue import Empty
from typing import TYPE_CHECKING, Any, cast

import pygame

from glitchygames import clock
from glitchygames.ai import (
    build_refinement_messages,
    build_sprite_generation_messages,
    validate_ai_response,
)
from glitchygames.ai import (
    clean_ai_response as ai_clean_response,
)
from glitchygames.ai.request_log import (
    FailedAttempt,
    draw_request_seed,
    log_failed_attempt,
    retry_seed,
)
from glitchygames.ai.sprite_generator import pixel_row_problems
from glitchygames.ai_link import (
    log_lucid_circuit_off,
    lucid_circuit_off_message,
    reason_lucid_circuit_is_off,
)
from glitchygames.checks import required
from glitchygames.engine import NoRunningEngineError, current_engine
from glitchygames.sources import is_replaying
from glitchygames.sprites import SpriteFactory, glyphs_for_color_count
from glitchygames.sprites.constants import DEFAULT_FILE_FORMAT
from glitchygames.sprites.pixel_utils import is_color_transparent
from glitchygames.sprites.sprite_toml import (
    parse_sprite_toml_with_repairs,
    transparency_key_repairs,
    upgrade_sprite_document,
    write_sprite_toml,
)
from glitchygames.sprites.tags import TAGS_KEY, normalize_sprite_tags
from glitchygames.worker_log_relay import WorkerLogRelay

from .ai_response_reader import AIResponseReader, ResponseQueue
from .ai_worker import (
    ai_call_parameters,
    build_retry_prompt,
    run_ai_worker_process,
    select_relevant_training_examples,
)
from .animated_canvas import pixel_row_repair_notice
from .constants import (
    AI_TRAINING_SINGLE_FRAME_EXAMPLE_COUNT,
    AI_VALIDATION_MAX_RETRIES,
    DEBUG_LOG_FIRST_N_PIXELS,
)
from .models import AIRequest, AIRequestState, AIResponse
from .toml_processing import (
    sprite_text_from_pixels,
)
from .training_library import TRAINING_FORMAT, ai_training_library

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from glitchygames.sprites.animated import AnimatedSprite

    from .protocols import (
        AIEditorContext,
        ArrivedResponses,
        WorkerProcess,
        WorkerQueue,
        WorkerResponseQueue,
    )


# How long cleanup waits for the worker to exit on its shutdown message before terminating it
AI_WORKER_JOIN_TIMEOUT_SECONDS = 2.0

# How long cleanup then waits for a killed worker to end before reporting that it is still running
# (the grace glitchygames.process gives a child, STOP_GRACE_SECONDS). On Windows a kill only starts
# the end, which a loaded machine can take seconds over
AI_WORKER_KILL_TIMEOUT_SECONDS = 10.0

# AIManagers whose worker process is running, so shut_down_running_ai_workers can reach them
# after a signal; weak so a discarded editor's manager does not stay alive
_RUNNING_AI_MANAGERS: weakref.WeakSet[AIManager] = weakref.WeakSet()

# Appended to each AI request id: the wall clock stands still within a frame in a replay
# (glitchygames/clock.py), so two requests made in one frame would otherwise share an id
_AI_REQUEST_COUNTER = itertools.count()


def _write_temporary_toml_file(*, prefix: str, write: Callable[[str], object]) -> str:
    """Create a temporary .toml file and fill it by calling ``write`` with its path.

    The file is removed again when ``write`` fails, so a failed save leaves no empty temporary
    file behind (the frame, strip and refinement saves each used to leave one).

    Args:
        prefix: The temporary file name's prefix.
        write: Writes the file's content, given its path.

    Returns:
        The path of the written file.

    """
    temporary_file_descriptor, temporary_path = tempfile.mkstemp(suffix='.toml', prefix=prefix)
    os.close(temporary_file_descriptor)  # Close the file descriptor, we'll use the path
    try:
        write(temporary_path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(temporary_path).unlink()
        raise
    return temporary_path


def ai_off_reason() -> str | None:
    """Say why Bitmappy's AI is off in the run going on in the current engine context.

    Ask at each use. The gate is the engine's own AI link's
    (``glitchygames.ai_link.reason_lucid_circuit_is_off``): Lucid Circuit's flag, never with
    ``--headless``, never in a replay. In-game playback (a recording played inside a live run)
    counts as a replay: its scene is rebuilt, and must not start a worker or ask the service. An
    inner game is whatever its own engine is.

    Returns:
        The reason, or None when the AI may be used. With no engine there is no run to ask, so it
        is off.

    """
    try:
        engine = current_engine()
    except NoRunningEngineError:
        return 'no game engine is running'
    return reason_lucid_circuit_is_off(
        options=engine.options,
        in_replay=is_replaying(replay_sources=engine.replay_sources),
    )


def shut_down_running_ai_workers() -> None:
    """Shut down every running AI worker the way a normal quit does (AIManager.cleanup).

    Bitmappy's main() calls it when the engine stops, so a SIGINT/SIGTERM (which ends the
    engine with SystemExit and skips the scenes' cleanup) still sends each worker its shutdown
    message, joins it with a timeout and terminates it only if it does not exit. Workers
    already shut down by a normal quit are no longer registered, so this then does nothing.
    """
    for manager in list(_RUNNING_AI_MANAGERS):
        manager.cleanup()


# Module-level, so its handler is added once: added in __init__, each instance added another
# to the one shared logger, never removed (3,545 over Bitmappy's tests, 2026-11-23)
AI_INTEGRATION_LOG = logging.getLogger('game.tools.bitmappy.ai_integration')
AI_INTEGRATION_LOG.addHandler(logging.NullHandler())


class AIManager:
    """Manages AI sprite generation for the Bitmappy editor.

    Handles AI request/response processing, training example gathering,
    sprite loading from AI-generated content, and AI worker lifecycle.
    """

    def __init__(self, editor: AIEditorContext) -> None:
        """Initialize the AIManager.

        Args:
            editor: The editor context providing access to shared state.

        """
        self.editor = editor
        self.log = AI_INTEGRATION_LOG

        # AI state
        self.pending_ai_requests: dict[str, Any] = {}
        # The worker's queues and process (multiprocessing's; any WorkerQueue or WorkerProcess)
        # None is the request queue's shutdown sentinel
        self.ai_request_queue: WorkerQueue[AIRequest | None] | None = None
        self.ai_response_queue: WorkerResponseQueue[tuple[str, AIResponse]] | None = None
        # Reads the response queue on a thread and hands whole responses to ``arrived_responses``,
        # which the frame loop polls: reading the queue itself could block the frame loop for good
        # when the worker is killed in the middle of a response (ai_response_reader.py)
        self.ai_response_reader: AIResponseReader | None = None
        self.arrived_responses: ArrivedResponses[tuple[str, AIResponse]] | None = None
        self.worker_end_reported = False
        self.ai_process: WorkerProcess | None = None
        # Delivers the worker's log lines to this process's logging (None while no worker runs)
        self.worker_log_relay: WorkerLogRelay | None = None
        self.last_successful_sprite_content: str | None = None
        self.last_conversation_history: list[dict[str, str]] | None = None
        # Each color's glyph, assigned in first-asked order (_get_glyph_for_color)
        self.glyph_for_color: dict[tuple[int, int, int] | int, str] = {}

    def setup(self) -> None:
        """Initialize AI processing components and start the worker process.

        Nothing starts while the AI is off (``ai_off_reason``), and every request then says why.
        """
        off_reason = ai_off_reason()
        if off_reason is not None:
            log_lucid_circuit_off(reason=off_reason)
            return
        # Check if we are in the main process
        if multiprocessing.current_process().name == 'MainProcess':
            if self.ai_process is not None:
                # A second worker would overwrite the first with its queues and log relay, which
                # would go on running unreachable: cleanup() first
                self.log.warning('The AI worker process is already running, setup() skipped')
                return
            self.log.info('Initializing AI worker process...')

            try:
                self._create_worker_channels()
                relay = required(self.worker_log_relay, what='the worker log relay')

                self.ai_process = multiprocessing.Process(
                    target=run_ai_worker_process,
                    args=(
                        self.ai_request_queue,
                        self.ai_response_queue,
                        relay.log_connection,
                        relay.worker_level,
                    ),
                    daemon=True,
                )

                self.ai_process.start()
                self._once_the_worker_has_started(relay=relay)
            except OSError, RuntimeError:
                self.log.exception('Error initializing AI worker process')
                self._abandon_worker_setup()
            except BaseException:
                # Any other failure (a queue that cannot be pickled to the new process...) also
                # leaves no thread, queue or pipe behind, and goes on to the caller
                self._abandon_worker_setup()
                raise
            else:
                self.log.info('AI worker process started with PID: %s', self.ai_process.pid)
                _RUNNING_AI_MANAGERS.add(self)
        else:
            self.log.warning('Not in main process, AI processing not available')

    def check_responses(self) -> None:
        """Process the AI responses that have arrived (called from the update loop).

        Never waits: the responses are read off the worker's queue by ``ai_response_reader``'s
        thread. Once every response the worker sent is processed and the reader has ended because
        the worker did (killed, say), says so once (``_report_the_worker_end``).
        """
        if not self.arrived_responses:
            return

        try:
            # An answer that must ask first (unsaved changes) holds the later ones in the queue:
            # they are processed once the player has answered
            while not self.editor.replacement_is_waiting:
                request_id, response = self.arrived_responses.get_nowait()
                self.log.info('Received AI response for request %s', request_id)
                self._process_ai_response(request_id, response)
        except Empty:
            self._report_the_worker_end()
        except OSError, ValueError, AttributeError, TypeError:
            self.log.exception('Error checking AI responses')

    def _worker_has_ended(self) -> bool:
        """Say whether the response reader ended because the worker did.

        Returns:
            True when the reader ended by itself (the pipe ended or broke): the worker is gone.

        """
        reader = self.ai_response_reader
        return reader is not None and reader.end_reason is not None

    def _report_the_worker_end(self) -> None:
        """Report, once, that the worker ended on its own, and drop the requests it will not answer.

        Shows what a dead worker shows at a request ("AI process not available"). The next
        request starts a new worker (``_restart_an_ended_worker``).
        """
        reader = self.ai_response_reader
        if reader is None or reader.end_reason is None or self.worker_end_reported:
            return
        self.worker_end_reported = True
        self.log.error(
            'The AI worker ended while the editor was waiting for it (%s): %s request(s) '
            'get no answer; the next request starts a new worker',
            reader.end_reason,
            len(self.pending_ai_requests),
        )
        self.pending_ai_requests.clear()
        self._show_ai_text('AI process not available')

    def _restart_an_ended_worker(self) -> None:
        """Start a new worker when the last one ended on its own (a no-op while one is running)."""
        if not self._worker_has_ended():
            return
        self._report_the_worker_end()
        self.cleanup()
        self.setup()

    def cleanup(self) -> None:
        """Shut down AI worker and clean up resources.

        Sends the worker its shutdown message, joins it for AI_WORKER_JOIN_TIMEOUT_SECONDS,
        terminates (then kills) it only if it is still alive, waits for a killed worker to end
        for at most AI_WORKER_KILL_TIMEOUT_SECONDS, and closes the queues. Safe to call more than
        once: later calls find nothing to shut down. Requests the worker has not read are dropped.
        """
        _RUNNING_AI_MANAGERS.discard(self)
        self._shutdown_ai_worker()
        self._cleanup_ai_process()
        # After the worker has ended, so the reader's read has ended too, and before the queue is
        # closed: closing a pipe another thread is reading from does not always wake it (macOS
        # does, Linux does not; the reader's ``stop`` tries it, then reports)
        reader_has_ended = self._stop_response_reader()
        self._cleanup_queues(close_responses=reader_has_ended)
        # After the worker has ended, so its last lines (its shutdown) are delivered
        self._stop_worker_log_relay()
        self.ai_process = None
        self.ai_request_queue = None
        self.ai_response_queue = None
        self.arrived_responses = None
        self.worker_end_reported = False

    def _on_debug_text_change(self, new_text: str) -> None:
        """Handle debug text change.

        Args:
            new_text: The new text content

        """
        self._update_sprite_description(new_text)

    def _has_single_animation_canvas(self) -> bool:
        """Check if the canvas has exactly one animation.

        Returns:
            True if the canvas has a single animation.

        """
        canvas_sprite = self._canvas_sprite()
        return canvas_sprite is not None and len(canvas_sprite.animations) == 1

    def _canvas_pixels(self) -> Sequence[tuple[int, ...]] | None:
        """Return the editor's canvas pixels, or None while there is no canvas.

        Returns:
            The canvas's pixels, or None.

        """
        canvas = self.editor.canvas
        return canvas.pixels if canvas is not None else None

    def _canvas_sprite(self) -> AnimatedSprite | None:
        """Return the sprite the editor's canvas edits, or None while there is none.

        Returns:
            The canvas's sprite, or None (no canvas yet, or a canvas with no sprite).

        """
        canvas = self.editor.canvas
        return canvas.animated_sprite if canvas is not None else None

    def _gather_training_examples_from_frame(self, text: str) -> list[dict[str, Any]]:
        """Gather training examples from the current frame and strip.

        If the current frame has content, saves both the current frame and strip
        as temporary TOML files and uses them as training examples. Falls back to
        the regular training example selection if no frame content is available.

        Args:
            text: The user's prompt text for selecting relevant examples.

        Returns:
            List of training example dicts for AI context.

        """
        current_frame_has_content = self._check_current_frame_has_content()

        if not current_frame_has_content:
            relevant_examples = select_relevant_training_examples(text)
            self.log.info('Frame is empty, using %s regular examples', len(relevant_examples))
            return relevant_examples

        frame_toml_path = self._save_current_frame_to_temp_toml()
        strip_toml_path = self._save_current_strip_to_temp_toml()

        examples: list[dict[str, Any]] = []

        if frame_toml_path:
            frame_example = self._load_temp_toml_as_example(frame_toml_path)
            if frame_example:
                frame_example['name'] = 'selected_frame'
                examples.append(frame_example)
                self.log.info('Added current frame as training example')

        if strip_toml_path:
            strip_example = self._load_temp_toml_as_example(strip_toml_path)
            if strip_example:
                strip_example['name'] = 'selected_strip'
                examples.append(strip_example)
                self.log.info('Added current strip as training example')

        if not examples:
            relevant_examples = select_relevant_training_examples(text)
            self.log.info(
                'Failed to load context examples, using %s regular examples',
                len(relevant_examples),
            )
            return relevant_examples

        # Optimize: if single animation with single frame, only send the frame
        if (
            len(examples) == AI_TRAINING_SINGLE_FRAME_EXAMPLE_COUNT
            and self._has_single_animation_canvas()
        ):
            canvas_sprite = required(self._canvas_sprite(), what="the canvas's sprite")
            single_animation = next(iter(canvas_sprite.animations.values()))
            frame_count = len(single_animation)

            if frame_count == 1:
                self.log.info('Optimization: Single frame in single strip - using only frame data')
                return [examples[0]]

        self.log.info('Using %s context examples (frame + strip)', len(examples))
        return examples

    def _serialize_current_sprite_for_refinement(
        self,
    ) -> tuple[bool, str | None, list[dict[str, str]] | None]:
        """Serialize the current sprite for AI refinement context.

        Returns:
            Tuple of (is_refinement, last_sprite_content, conversation_history).

        """
        if self._canvas_sprite() is None:
            return (False, None, None)

        try:
            last_sprite_content = self._read_canvas_sprite_as_toml()
        except OSError, ValueError, AttributeError, TypeError:
            self.log.exception('Failed to serialize sprite')
            self.log.warning('Will use standard generation mode instead')
            return (False, None, None)

        conversation_history = self.last_conversation_history

        animation_count = last_sprite_content.count('[[animation]]')
        frame_count = last_sprite_content.count('[[animation.frame]]')
        self.log.info(
            'Sprite loaded - serialized for AI context (%s chars, %s animations, %s frames)',
            len(last_sprite_content),
            animation_count,
            frame_count,
        )
        self.log.debug('Serialized sprite preview:\n%s', last_sprite_content[:500])
        return (True, last_sprite_content, conversation_history)

    def _read_canvas_sprite_as_toml(self) -> str:
        """Save the canvas sprite to a temporary TOML file and return the file's text.

        The temporary file is removed afterwards, whether or not it could be read.

        Returns:
            The sprite's TOML text.

        """
        canvas_sprite = required(self._canvas_sprite(), what="the canvas's sprite")
        temporary_path = _write_temporary_toml_file(
            prefix='bitmappy_refinement_',
            write=lambda path: canvas_sprite.save(path, DEFAULT_FILE_FORMAT),
        )
        try:
            return Path(temporary_path).read_text(encoding='utf-8')
        finally:
            with contextlib.suppress(OSError):
                Path(temporary_path).unlink()

    def _submit_ai_request(
        self,
        text: str,
        messages: list[dict[str, str]],
        relevant_examples: list[dict[str, Any]],
        conversation_history: list[dict[str, str]] | None,
        last_sprite_content: str | None,
    ) -> None:
        """Submit an AI sprite generation request to the worker process.

        Args:
            text: The original user prompt.
            messages: The built message list for the AI.
            relevant_examples: Training examples for context.
            conversation_history: Prior conversation for refinement.
            last_sprite_content: Last sprite TOML content for refinement.

        """
        request_id = f'{clock.wall_clock_epoch_seconds()}-{next(_AI_REQUEST_COUNTER)}'

        first_seed = draw_request_seed()
        request = AIRequest(
            prompt=str(messages), request_id=request_id, messages=messages, seed=first_seed
        )
        self.log.info('Submitting AI request: %s', request)

        ai_request_queue = required(self.ai_request_queue, what='the AI request queue')
        try:
            ai_request_queue.put(request)
        except AttributeError, OSError, ValueError:
            self.log.exception('Error submitting AI request')
            self._show_ai_text('Error: Failed to submit AI request')
            return

        self.pending_ai_requests[request_id] = AIRequestState(
            original_prompt=text,
            retry_count=0,
            training_examples=relevant_examples,
            conversation_history=conversation_history,
            last_sprite_content=last_sprite_content,
            first_seed=first_seed,
            current_seed=first_seed,
            current_messages=messages,
        )

        self._show_ai_text(f'Processing AI request... (ID: {request_id})')

    def _show_ai_text(self, text: str) -> None:
        """Show a message in the editor's AI text box, when the editor has one.

        Every path works on an editor with no text box (one being built, or a test's): the
        message is then only in the log.
        """
        text_box = self.editor.debug_text
        if text_box is not None:
            text_box.text = text

    def _refuse_while_the_ai_is_off(self) -> bool:
        """Ask ``ai_off_reason``, and log and show why when the AI is off.

        Returns:
            True when it is off: nothing may be asked of the worker.

        """
        off_reason = ai_off_reason()
        if off_reason is None:
            return False
        log_lucid_circuit_off(reason=off_reason)
        self._show_ai_text(lucid_circuit_off_message(reason=off_reason))
        return True

    def on_text_submit_event(self, text: str) -> None:
        """Handle text submission from MultiLineTextBox."""
        self.log.info("AI Sprite Generation Request: '%s'", text)
        self.log.debug('Text length: %s', len(text))
        self.log.debug('Text type: %s', type(text))

        if self._refuse_while_the_ai_is_off():
            return

        self._restart_an_ended_worker()

        if not self.ai_request_queue:
            self.log.error('AI request queue is not available')
            self._show_ai_text('AI processing not available')
            return

        if self.ai_process and not self.ai_process.is_alive():
            self.log.error('AI process is not alive')
            self._show_ai_text('AI process not available')
            return

        relevant_examples = self._gather_training_examples_from_frame(text)
        is_refinement, last_sprite_content, conversation_history = (
            self._serialize_current_sprite_for_refinement()
        )

        if is_refinement and last_sprite_content:
            messages = build_refinement_messages(
                user_request=text.strip(),
                last_sprite_content=last_sprite_content,
                conversation_history=conversation_history,
                include_size_hint=True,
                include_animation_hint=True,
            )
        else:
            messages = build_sprite_generation_messages(
                user_request=text.strip(),
                training_examples=relevant_examples,
                max_examples=3,
                include_size_hint=True,
                include_animation_hint=True,
            )

        self._submit_ai_request(
            text,
            messages,
            relevant_examples,
            conversation_history,
            last_sprite_content,
        )

    def _handle_empty_ai_response(self, request_id: str, error: str | None) -> None:
        """Report an AI response that has no content and clean up its request.

        Args:
            request_id: The AI request identifier.
            error: The worker's error description, if it reported one.

        """
        self.log.error('AI response content is None, cannot save sprite')
        if error:
            self.log.error('AI worker reported error: %s', error)
        # The request and its seed too, as for every failed attempt (no reply came)
        self._log_failed_attempt(
            headline=f'AI request failed: {error}' if error else 'AI response was empty',
            request_state=self.pending_ai_requests.get(request_id),
            reply=None,
        )
        self._show_ai_text(f'AI request failed: {error}' if error else 'AI response was empty')
        # Clean up
        if request_id in self.pending_ai_requests:
            del self.pending_ai_requests[request_id]

    def _process_ai_response(self, request_id: str, response: AIResponse) -> None:
        """Process an AI response with automatic validation-driven retry."""
        self.log.info('Got AI response for request %s', request_id)

        # Handle empty response
        if response.content is None:
            self._handle_empty_ai_response(request_id, response.error)
            return

        # Get request state
        if request_id not in self.pending_ai_requests:
            self.log.warning('Request %s not found in pending requests', request_id)
            self._load_ai_sprite_after_asking(request_id, response.content)
            return

        request_state = self.pending_ai_requests[request_id]

        # Validate the response
        is_valid, validation_error = self._validate_ai_content(response.content)

        if not is_valid:
            self._log_failed_attempt(
                headline=f'AI response validation failed: {validation_error}',
                request_state=request_state,
                reply=response.content,
            )

            # Check if we can retry
            if request_state.retry_count < AI_VALIDATION_MAX_RETRIES:
                if not self._retry_ai_request(request_id, request_state, validation_error):
                    # Refused: show the answer (and the original prompt) below the reason, then
                    # drop the request, as when the retries run out
                    self._handle_ai_error_message(request_id, response.content)
                # DON'T delete a request being retried from pending_ai_requests
                return
            # Max retries reached: give up without loading. This used to say "loading sprite
            # anyway", but _load_ai_sprite validates the same content and rejects it, so nothing
            # was ever loaded
            self.log.error(
                'Max retries (%s) reached, the sprite was not loaded: %s (first seed %s)',
                AI_VALIDATION_MAX_RETRIES,
                validation_error,
                request_state.first_seed,
            )
            self._show_ai_text(
                f'Failed after {AI_VALIDATION_MAX_RETRIES} retries:\n{validation_error}\n\n'
                f'The sprite was not loaded.'
            )
            # Show the answer (and the original prompt) below the notice, then drop the request
            self._handle_ai_error_message(request_id, response.content)
            return

        # Rows the loader would have to repair are retried too, but the last attempt is loaded
        # repaired rather than thrown away (the owner, 2026-10-30): the repair only adds
        # transparent pixels, and the load says what it repaired
        pixel_rows_error = self._ai_pixel_row_problems(request_id, response.content)
        if pixel_rows_error and self._retry_pixel_rows(
            request_id, request_state, pixel_rows_error, response.content
        ):
            return

        # Valid response - load the sprite (asking first when it would replace unsaved changes)
        self._load_ai_sprite_after_asking(request_id, response.content)

    def _load_ai_sprite_after_asking(self, request_id: str, content: str) -> None:
        """Load an answer's sprite, asking first when it would replace unsaved changes.

        The editor's replace prompt (Save... / Discard changes / Cancel) holds the answer; the
        player's drawing is replaced only once they say so. Answers that arrive meanwhile wait in
        the queue (``check_responses``), and are processed after. Cancel drops the answer, says so
        in the AI text box and keeps the drawing.

        Args:
            request_id: The AI request identifier.
            content: The answer's content.

        """
        self.editor.replace_content_after_asking(
            what='The AI sprite',
            proceed=lambda: self._load_ai_sprite_and_forget_request(request_id, content),
            declined=lambda: self._keep_the_drawing_instead_of_the_ai_sprite(request_id),
            replaces_ai_result=True,
        )

    def _load_ai_sprite_and_forget_request(self, request_id: str, content: str) -> None:
        """Load an answer's sprite, then remove its request from the pending ones."""
        self._load_ai_sprite(request_id, content)
        if request_id in self.pending_ai_requests:
            del self.pending_ai_requests[request_id]

    def _keep_the_drawing_instead_of_the_ai_sprite(self, request_id: str) -> None:
        """The player kept the drawing: the answer is not loaded and its request is dropped."""
        self.log.info('AI sprite for request %s not loaded: the drawing was kept', request_id)
        self._show_ai_text('The AI sprite was not loaded: your drawing was kept.')
        self._cleanup_ai_request(request_id)

    def _retry_pixel_rows(
        self, request_id: str, request_state: AIRequestState, pixel_rows_error: str, reply: str
    ) -> bool:
        """Retry an answer whose rows need repair, unless it is the last there will be.

        Returns:
            True when it is retried, False when it is to be loaded repaired: the retries ran out,
            or the AI is off.

        """
        self._log_failed_attempt(
            headline=f'AI response pixel rows need repair: {pixel_rows_error}',
            request_state=request_state,
            reply=reply,
        )
        if request_state.retry_count >= AI_VALIDATION_MAX_RETRIES:
            self.log.warning(
                'Max retries (%s) reached, loading the sprite with its pixel rows repaired',
                AI_VALIDATION_MAX_RETRIES,
            )
            return False
        if self._retry_ai_request(request_id, request_state, pixel_rows_error):
            return True
        self.log.warning('No retry, loading the sprite with its pixel rows repaired')
        return False

    def _ai_pixel_row_problems(self, request_id: str, content: str) -> str:
        """Check the pixel rows of what loading this response would load.

        Runs on _prepare_ai_content's result (cleaned, and rewritten when there is a prompt),
        so the rows checked are the rows drawn.

        Returns:
            str: '' when no block needs repair or the content isn't TOML (the loader reports
                that); otherwise the error (pixel_row_problems).

        """
        # What the one loader repairs loading this text (pixel_row_problems asks the loader)
        return pixel_row_problems(self._prepare_ai_content(request_id, content))

    def _retry_ai_request(
        self, request_id: str, request_state: AIRequestState, validation_error: str
    ) -> bool:
        """Queue the request again, under the same id, with a correction for the error.

        While the AI is off (a later run in the same process turned it off) nothing is queued and
        the reason is shown: the answer is then the request's last.

        Returns:
            True when the request was queued again, False when the AI is off.

        """
        if self._refuse_while_the_ai_is_off():
            return False

        request_state.retry_count += 1
        request_state.last_error = validation_error

        self.log.info(
            'Retrying request (attempt %s/%s)',
            request_state.retry_count + 1,
            AI_VALIDATION_MAX_RETRIES + 1,
        )

        # Build retry prompt with specific corrections
        retry_prompt = build_retry_prompt(request_state.original_prompt, validation_error)

        # Rebuild messages with retry prompt
        messages = build_sprite_generation_messages(
            user_request=retry_prompt,
            training_examples=request_state.training_examples,
            max_examples=3,
            include_size_hint=True,
            include_animation_hint=True,
        )

        # Each attempt has its own seed, derived from the first one (so --random-seed repeats
        # the whole chain)
        if request_state.first_seed is None:
            # A state made without one (the request was not submitted here): seed the chain now
            request_state.first_seed = draw_request_seed()
        seed = retry_seed(first_seed=request_state.first_seed, attempt=request_state.retry_count)
        request_state.current_seed = seed
        request_state.current_messages = messages

        # Create new request with same ID
        retry_request = AIRequest(
            prompt=str(messages),
            request_id=request_id,  # Reuse same ID
            messages=messages,
            seed=seed,
        )

        # Submit retry
        ai_request_queue = required(self.ai_request_queue, what='the AI request queue')
        ai_request_queue.put(retry_request)

        # Update UI
        self._show_ai_text(
            f'Retrying with corrections... (attempt'
            f' {request_state.retry_count + 1}/{AI_VALIDATION_MAX_RETRIES + 1})\n'
            f'Error: {validation_error}'
        )
        return True

    def _log_ai_response_content(self, content: str) -> None:
        """Log AI response content for debugging."""
        # Count animations and frames in response
        anim_count = content.count('[[animation]]')
        frame_count = content.count('[[animation.frame]]')
        self.log.info(
            'AI response received, content length: %s, %s animations, %s frames',
            len(content),
            anim_count,
            frame_count,
        )

        # Debug: Dump the sprite content
        self.log.info('=== AI GENERATED SPRITE CONTENT ===')
        self.log.info('AI Generated Content:\n%s', content)
        self.log.info('=== END SPRITE CONTENT ===')

    def _prepare_ai_content(self, request_id: str, content: str) -> str:
        """Clean AI response content and add description if needed.

        Returns:
            str: The resulting string.

        """
        # Check if this is an error message BEFORE cleaning
        if self._is_ai_error_message(content):
            self.log.warning('AI returned error/apology message, skipping processing')
            return content

        # Get the original user prompt from the request
        original_prompt = ''
        if request_id in self.pending_ai_requests:
            request_state = self.pending_ai_requests[request_id]
            original_prompt = request_state.original_prompt
            self.log.debug("Using original prompt: '%s'", original_prompt)

        # Clean up any markdown formatting from AI response (an error message never gets
        # here: _is_ai_error_message above rejects content that is not valid even once cleaned)
        cleaned_content = self._clean_ai_response(content)

        # Add description to the content if we have an original prompt
        if original_prompt and ai_training_library().training_format == TRAINING_FORMAT:
            try:
                data = self._read_ai_reply(cleaned_content)
                data.setdefault('sprite', {})['description'] = original_prompt

                # Manually construct TOML to preserve formatting instead of using toml.dumps()
                cleaned_content = self._construct_toml_with_preserved_formatting(data)
            except (KeyError, ValueError) as e:
                self.log.warning('Failed to add description to TOML content: %s', e)
            else:
                self.log.debug("Added description to TOML content: '%s'", original_prompt)

        return cleaned_content

    def _read_ai_reply(self, cleaned_content: str) -> dict[str, Any]:
        """Read an AI reply with the engine's one reader, logging what it repaired.

        A key given twice, escaped newlines in pixel strings and a color written as one string or
        list are repaired and reported (``sprite_toml.parse_sprite_toml_with_repairs``). Text that
        is not TOML is a ValueError from the reader.

        Returns:
            The reply's document at the current version.

        """
        data, text_repairs, color_repairs = parse_sprite_toml_with_repairs(
            text=cleaned_content, source_name='the AI response'
        )
        if text_repairs or color_repairs:
            self.log.warning(
                'AI response repaired on load: %s', '; '.join(text_repairs + color_repairs)
            )
        return data

    def _construct_toml_with_preserved_formatting(self, data: dict[str, Any]) -> str:
        """Write an AI response's parsed document back as text, through the engine's one writer.

        ``write_sprite_toml`` writes the current format version, the ``[glitchygames]`` header
        first (an AI response's own header was read and replaced by the reader), pixel
        rows as given (the loader then repairs and reports what needs it), and refuses a key it
        does not know with a ValueError, so the caller keeps the response as it was.

        Before writing, the response's tags are put in their one spelling, a name that is not a
        string is written as text (an AI can write ``name = 5``), and a color missing red, green or
        blue is refused with a KeyError, as the AI rewrite always did. A missing or wrong
        transparency key is logged (``sprite_toml.transparency_key_repairs``); the writer declares
        it.

        Args:
            data: Parsed TOML data

        Returns:
            TOML content string

        Raises:
            KeyError: For a color missing red, green or blue.

        """
        document = dict(data)
        sprite = document.get('sprite')
        if isinstance(sprite, dict):
            sprite = dict(cast('dict[str, Any]', sprite))
            if 'name' in sprite:
                sprite['name'] = str(sprite['name'])
            if TAGS_KEY in sprite:
                sprite[TAGS_KEY] = list(normalize_sprite_tags(sprite[TAGS_KEY]))
            document['sprite'] = sprite
        colors = document.get('colors')
        color_tables = cast('dict[str, Any]', colors) if isinstance(colors, dict) else {}
        for glyph, color in color_tables.items():
            missing = [part for part in ('red', 'green', 'blue') if part not in color]
            if missing:
                message = f'colors.{glyph}: no {", ".join(missing)}'
                raise KeyError(message)
        # The writer repairs a missing or wrong transparency key silently (every write is
        # clean); the response's own repairs are logged here, as the loader logs a file's
        _, key_repairs = transparency_key_repairs(
            document=upgrade_sprite_document(document=document, source_name='the AI response')
        )
        if key_repairs:
            self.log.warning('The AI response was repaired: %s', '; '.join(key_repairs))
        return write_sprite_toml(data=document)

    def _remove_temp_file(self, tmp_path: str) -> None:
        """Delete a loaded AI response's temp file; failing to only logs a warning.

        Args:
            tmp_path: The temp file's path.

        """
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            self.log.warning('Could not remove the AI response temp file %s', tmp_path)
        else:
            self.log.debug('Removed the AI response temp file %s', tmp_path)

    def _create_temp_file_from_content(self, content: str) -> str:
        """Create temporary file from AI content and return the path.

        Returns:
            str: The resulting string.

        """
        # Determine file extension based on training format
        file_extension = f'.{ai_training_library().training_format or TRAINING_FORMAT}'

        with tempfile.NamedTemporaryFile(
            mode='w',
            suffix=file_extension,
            delete=False,
            encoding='utf-8',
        ) as tmp:
            tmp.write(content)
            tmp_path = tmp.name
            self.log.info('Saved AI response to temp file: %s', tmp_path)
            return tmp_path

    def _load_animated_ai_sprite(self, tmp_path: str) -> bool:
        """Load animated AI sprite into canvas.

        Returns:
            bool: Whether the canvas loaded it (when not, it has shown why).

        """
        self.log.info('Loading animated sprite into existing animated canvas...')

        # Not a file of the user's (its temp file is deleted): the sprite stays unsaved
        if not required(self.editor.canvas, what='the canvas').on_load_file_event(
            tmp_path, counts_as_saved=False
        ):
            return False

        # Animation will be started by on_load_file_event, no need to start here
        self.log.info('AI animated sprite loaded successfully')
        return True

    def _load_static_ai_sprite(self, tmp_path: str) -> bool:
        """Load static AI sprite into canvas.

        Returns:
            bool: Whether the canvas loaded it (when not, it has shown why).

        """
        self.log.info('Loading static sprite into animated canvas...')

        # Load the static sprite into the current animated canvas
        canvas = required(self.editor.canvas, what='the canvas')
        # Not a file of the user's (its temp file is deleted): the sprite stays unsaved
        if not canvas.on_load_file_event(tmp_path, counts_as_saved=False):
            return False

        # Animation will be started by on_load_file_event, no need to start here
        # Just verify the state after loading
        canvas_sprite = self._canvas_sprite()
        if canvas_sprite is not None:
            self.log.debug(
                "AI sprite loaded - animated_sprite state: current_animation='%s', is_playing=%s",
                canvas_sprite.current_animation,
                canvas_sprite.is_playing,
            )
            self.log.debug('AI sprite animations: %s', list(canvas_sprite.animations))

            # Note: Live preview functionality is now integrated into the film strip

        # Force canvas redraw to show the new sprite
        canvas.request_redraw()

        # Also force a scene update to ensure everything is redrawn
        for sprite in list(self.editor.all_sprites):
            sprite.dirty = 1

        self.log.info('AI static sprite loaded successfully into animated canvas')
        return True

    def _update_ui_after_ai_load(self, request_id: str) -> None:
        """Update UI components after AI sprite load."""
        # Restore the original prompt text that was submitted
        if request_id in self.pending_ai_requests:
            request_state = self.pending_ai_requests[request_id]
            original_prompt = request_state.original_prompt
        else:
            original_prompt = 'Enter a description of the sprite you want to create:'

        # The canvas's own load notice is replaced along with its text, so it goes back too
        canvas_sprite = self._canvas_sprite()
        self._show_ai_text(original_prompt + pixel_row_repair_notice(canvas_sprite))

    def _cleanup_ai_request(self, request_id: str) -> None:
        """Clean up pending AI request."""
        # Clean up the pending request
        if request_id in self.pending_ai_requests:
            del self.pending_ai_requests[request_id]

    def _check_current_frame_has_content(self) -> bool:
        """Check if the current frame has any visible pixel.

        Only alpha 0 hides (sprite format version 2): opaque magenta is content.

        Returns:
            True if the frame has a visible pixel, False if every pixel is transparent

        """
        pixels = self._canvas_pixels()
        if pixels is None:
            self.log.debug('No canvas or canvas.pixels found, returning False')
            return False

        self.log.debug('Checking frame content: %s pixels', len(pixels))
        if not pixels:
            self.log.debug('No pixels found, returning False')
            return False
        return self._count_visible_pixels(pixels) > 0

    def _count_visible_pixels(self, pixels: Sequence[Sequence[int]]) -> int:
        """Count the pixels that are not transparent (is_color_transparent: alpha 0).

        Args:
            pixels: The frame's pixels.

        Returns:
            The number of visible pixels.

        """
        visible_count = 0
        for pixel_index, pixel in enumerate(pixels):
            color = tuple(int(channel) for channel in pixel)
            if not is_color_transparent(color):
                visible_count += 1
                if visible_count <= DEBUG_LOG_FIRST_N_PIXELS:
                    self.log.debug('Found visible pixel %s: %s', pixel_index, color)

        self.log.debug('Found %s visible pixels out of %s total', visible_count, len(pixels))
        return visible_count

    def _save_current_frame_to_temp_toml(self) -> str | None:
        """Save the current frame to a temporary TOML file.

        Returns:
            Path to the temporary TOML file, or None if failed

        """
        # Get current frame data
        pixels = self._canvas_pixels()
        if not pixels:
            return None

        # Generate TOML content with single-char glyphs only
        # This ensures the AI sees only single-character glyphs in the training data
        toml_content = self._generate_frame_toml_content(pixels, force_single_char_glyphs=True)

        try:
            temp_path = _write_temporary_toml_file(
                prefix='bitmappy_frame_',
                write=lambda path: Path(path).write_text(toml_content, encoding='utf-8'),
            )
        except OSError, ValueError, AttributeError, TypeError:
            self.log.exception('Error saving frame to temp TOML')
            return None

        self.log.info('Saved current frame to temporary TOML: %s', temp_path)
        return temp_path

    def _save_current_strip_to_temp_toml(self) -> str | None:
        """Save the current animation strip to a temporary TOML file.

        Returns:
            Path to the temporary TOML file, or None if failed

        """
        try:
            strip_sprite = self._build_current_strip_sprite()
            if strip_sprite is None:
                return None

            # Save the sprite to TOML using the existing save method
            temp_path = _write_temporary_toml_file(
                prefix='bitmappy_strip_', write=strip_sprite.save
            )
        except OSError, ValueError, AttributeError, KeyError, TypeError:
            self.log.exception('Error saving strip to temp TOML')
            return None

        self.log.info('Saved current strip to temporary TOML: %s', temp_path)
        return temp_path

    def _build_current_strip_sprite(self) -> AnimatedSprite | None:
        """Build a sprite holding only the canvas's current animation.

        Returns:
            The new sprite, or None when the canvas has no current animation to copy.

        """
        # Get current animation data
        animated_sprite = self._canvas_sprite()
        if animated_sprite is None:
            return None

        # The canvas exists: _canvas_sprite found its sprite
        current_animation = required(self.editor.canvas, what='the canvas').current_animation
        if not current_animation or current_animation not in animated_sprite.animation_data:
            return None

        # Create a new AnimatedSprite with just the current animation
        from glitchygames.sprites.animated import AnimatedSprite

        # Get the current animation frames
        current_frames = animated_sprite.animation_data[current_animation]

        # Create new sprite with the current animation
        new_sprite = AnimatedSprite()
        new_sprite.name = f'current_strip_{current_animation}'
        new_sprite.description = f'Current animation strip: {current_animation}'

        # Copy the animation data
        new_sprite.animation_data = {current_animation: current_frames}
        # A still picture stays one in the AI's example, as in the saved file
        new_sprite.unchosen_animation_name = animated_sprite.unchosen_animation_name
        # With no loop flag, it loops in the example as it would in the saved file
        new_sprite.is_looping = animated_sprite.is_looping
        new_sprite.looping_to_save = animated_sprite.looping_to_save
        # The sprite will automatically play the first (and only) animation
        return new_sprite

    def _generate_frame_toml_content(
        self,
        pixels: Sequence[Sequence[int]],
        *,
        force_single_char_glyphs: bool = False,
    ) -> str:
        """Generate TOML content for the current frame, sized by the canvas.

        Args:
            pixels: List of pixel colors
            force_single_char_glyphs: If True, limit to 64 single-character glyphs for AI training

        Returns:
            TOML content string

        """
        canvas = required(self.editor.canvas, what='the canvas to size the frame by')
        # The one path from pixels to sprite text, shared with the PNG import: only alpha 0
        # becomes the key, every other pixel keeps its color and alpha
        return sprite_text_from_pixels(
            pixels,
            width=canvas.pixels_across,
            height=canvas.pixels_tall,
            name='current_frame',
            force_single_char_glyphs=force_single_char_glyphs,
            log=self.log,
        )

    def _get_glyph_for_color(self, color: tuple[int, int, int] | int) -> str:
        """Get the glyph for a color: its own, never shared, the same on every call.

        Colors take the glyph list's glyphs in the order they are first asked for (the core
        glyphs first), the shared generator's assignment (``glyphs_for_color_count``), so two
        colors never share a glyph. This manager remembers each assignment. Past the glyph list the
        generator's ``SpriteGlyphLimitError`` propagates.

        Args:
            color: RGB color tuple or integer color value

        Returns:
            Single character glyph, one per color

        """
        if color not in self.glyph_for_color:
            # The new color's glyph is the last of the glyphs for one more color than known
            self.glyph_for_color[color] = glyphs_for_color_count(len(self.glyph_for_color) + 1)[-1]
        return self.glyph_for_color[color]

    def _load_temp_toml_as_example(self, temp_toml_path: str) -> dict[str, Any] | None:
        """Load a temporary TOML file as a training example.

        Args:
            temp_toml_path: Path to the temporary TOML file

        Returns:
            Training example dict, or None if failed

        """
        try:
            file_content = Path(temp_toml_path).read_text(encoding='utf-8')
            # tomllib keeps the newlines inside a multi-line pixels string; only the newline
            # before the closing quotes is extra
            config_data = tomllib.loads(file_content)
            sprite_data = self._training_example_from_toml(
                config_data=config_data,
                file_content=file_content,
            )
        except OSError, ValueError, KeyError, TypeError:
            self.log.exception('Error loading temp TOML as example')
            return None
        finally:
            # Clean up temporary file, also when it could not be read (it used to be left)
            self._remove_temporary_file(temp_toml_path)

        self.log.info('Loaded current frame as training example: %s', sprite_data['name'])
        return sprite_data

    def _remove_temporary_file(self, temporary_path: str) -> None:
        """Remove a temporary file, logging (not raising) a failure.

        Args:
            temporary_path: The file to remove; one that is already gone is fine.

        """
        try:
            Path(temporary_path).unlink(missing_ok=True)
            self.log.debug('Cleaned up temporary file: %s', temporary_path)
        except OSError as cleanup_error:
            self.log.warning('Failed to clean up temp file %s: %s', temporary_path, cleanup_error)

    @staticmethod
    def _training_example_from_toml(
        *,
        config_data: dict[str, Any],
        file_content: str,
    ) -> dict[str, Any]:
        """Build a training example from a parsed sprite TOML file.

        Args:
            config_data: The parsed TOML.
            file_content: The file's text (an animated example carries it).

        Returns:
            The training example dict.

        """
        sprite_name = config_data.get('sprite', {}).get('name', 'current_frame')
        tags = normalize_sprite_tags(config_data.get('sprite', {}).get(TAGS_KEY))
        colors = config_data.get('colors', {})

        animations = config_data.get('animation', [])
        if not animations:
            pixels_data = config_data.get('sprite', {}).get('pixels', '')
            return {
                'name': sprite_name,
                'tags': tags,
                'sprite_type': 'static',
                'pixels': pixels_data.removesuffix('\n'),
                'colors': colors,
            }

        # An animation strip: every frame goes in, not only the first pixels block
        # (which was all the example held, labelled static)
        for animation in animations:
            for frame in animation.get('frame', []):
                frame['pixels'] = frame.get('pixels', '').removesuffix('\n')
        every_frame_pixels = [
            frame['pixels'] for animation in animations for frame in animation.get('frame', [])
        ]
        return {
            'name': sprite_name,
            'tags': tags,
            'sprite_type': 'animated',
            # Every frame's rows, one blank line between frames
            'pixels': '\n\n'.join(every_frame_pixels),
            'animations': animations,
            'colors': colors,
            # format_training_example sends the file itself, frames and all
            'raw_content': file_content,
        }

    def _validate_ai_content(self, content: str) -> tuple[bool, str]:
        """Validate AI response content, accepting content that cleaning makes valid.

        Loading cleans markdown fences and leading explanations off an answer before parsing
        it, so an answer that is valid once cleaned is valid: validating only the raw answer
        rejected (and retried) every fenced one (BUGS.md #93).

        Args:
            content: The raw AI response content.

        Returns:
            Tuple of (is_valid, error_message); the error is the raw content's.

        """
        # Pixel rows are checked on what loads (_ai_pixel_row_problems), not here, so a sprite
        # whose rows need repair is never mistaken for an error message
        is_valid, error_message = validate_ai_response(content, check_pixel_rows=False)
        if is_valid:
            return True, ''

        cleaned_is_valid, _ = validate_ai_response(
            self._clean_ai_response(content), check_pixel_rows=False
        )
        if cleaned_is_valid:
            return True, ''
        return False, error_message

    def _log_failed_attempt(
        self, *, headline: str, request_state: AIRequestState | None, reply: str | None
    ) -> None:
        """Log a failed attempt with its request, the whole reply and its seed (one code path).

        Args:
            headline: What failed and why.
            request_state: The request's state, or None when it is not (or no longer) pending:
                then the request and the seed are not known.
            reply: The reply received, whole, or None when none came.

        """
        seed = request_state.current_seed if request_state is not None else None
        log_failed_attempt(
            log=self.log,
            failure=FailedAttempt(
                headline=headline,
                # The attempt number is known only from the request's state
                attempt=request_state.retry_count + 1 if request_state is not None else None,
                attempts_allowed=AI_VALIDATION_MAX_RETRIES + 1
                if request_state is not None
                else None,
                messages=request_state.current_messages if request_state is not None else None,
                reply=reply,
                seed=seed,
                parameters=ai_call_parameters(seed=seed),
            ),
        )

    def _is_ai_error_message(self, content: str) -> bool:
        """Check if an AI response is not valid sprite code.

        Any validation failure counts (see _validate_ai_content: the raw answer and its cleaned
        form both fail validate_ai_response), whatever the reason; it does not look for
        apologies or error wording. The failure is logged as a warning.

        Args:
            content: The AI response content to check

        Returns:
            True if the content fails validation, False if it is valid sprite code

        """
        # Use the new AI module's validation function
        is_valid, error_msg = self._validate_ai_content(content)

        if not is_valid:
            self._log_failed_attempt(
                headline=f'AI response validation failed: {error_msg}',
                request_state=None,
                reply=content,
            )
            return True

        return False

    def _get_original_prompt_for_request(self, request_id: str) -> str:
        """Get the original prompt associated with a pending AI request.

        Args:
            request_id: The AI request identifier.

        Returns:
            The original prompt string, or empty string if not found.

        """
        if request_id in self.pending_ai_requests:
            return self.pending_ai_requests[request_id].original_prompt
        return ''

    def _handle_ai_unavailable(self, request_id: str) -> None:
        """Handle AI returning an unavailable message.

        Args:
            request_id: The AI request identifier.

        """
        self.log.warning('AI returned error message, cannot load sprite')
        self._show_ai_text('AI features not available. Please check your AI configuration.')
        self._cleanup_ai_request(request_id)

    def _handle_ai_error_message(self, request_id: str, content: str) -> None:
        """Handle AI returning an error/apology message instead of sprite code.

        Args:
            request_id: The AI request identifier.
            content: The AI response content.

        """
        self.log.debug('AI returned error/apology message instead of sprite code')
        self.log.debug('Detected error message, content preview: %s...', content[:100])

        original_prompt = self._get_original_prompt_for_request(request_id)

        text_box = self.editor.debug_text
        if text_box is not None:
            # Append the error message to the input box, with original prompt at the bottom
            current_text = text_box.text
            error_text = current_text + '\n\n' + content if current_text else content

            # Add original prompt at the bottom if we have it
            if original_prompt:
                error_text = error_text + '\n\n--- Original Prompt ---\n' + original_prompt

            text_box.text = error_text
            self.log.info('Appended error message to debug_text input box')

        self._cleanup_ai_request(request_id)

    def _detect_and_load_ai_sprite(self, tmp_path: str) -> bool:
        """Detect sprite type from a temp file and load it into the canvas.

        Args:
            tmp_path: Path to the temporary TOML file.

        Returns:
            bool: Whether the canvas loaded it (when not, it has shown why).

        """
        self.log.info('Detecting AI sprite type...')

        # Use SpriteFactory to detect the sprite type
        sprite = SpriteFactory.load_sprite(filename=tmp_path)
        is_animated = bool(sprite.animation_data)
        self.log.info('AI sprite type: %s', 'Animated' if is_animated else 'Static')
        # SpriteFactory.load_sprite always returns an AnimatedSprite, which always has them
        self.log.debug('AI sprite animations: %s', list(sprite.animation_data.keys()))
        self.log.debug('AI sprite current_animation: %s', sprite.current_animation)
        self.log.debug('AI sprite is_playing: %s', sprite.is_playing)

        if is_animated:
            return self._load_animated_ai_sprite(tmp_path)
        return self._load_static_ai_sprite(tmp_path)

    def _update_sprite_description(self, original_prompt: str) -> None:
        """Update the loaded sprite's description with the original AI prompt.

        Args:
            original_prompt: The original prompt used to generate the sprite.

        """
        canvas_sprite = self._canvas_sprite()
        if not original_prompt or canvas_sprite is None:
            return

        canvas_sprite.description = original_prompt
        self.log.info("Updated sprite description with generation prompt: '%s'", original_prompt)

    def _update_conversation_history(
        self,
        request_id: str,
        original_prompt: str,
        cleaned_content: str,
    ) -> None:
        """Update conversation history for multi-turn AI refinement.

        Args:
            request_id: The AI request identifier.
            original_prompt: The original prompt sent to the AI.
            cleaned_content: The cleaned AI response content.

        """
        if request_id not in self.pending_ai_requests:
            return

        request_state = self.pending_ai_requests[request_id]
        # Build conversation history: previous history + new user request + assistant response
        new_history: list[dict[str, str]] = []
        if request_state.conversation_history:
            new_history.extend(request_state.conversation_history)

        # Add user's request
        new_history.extend((
            {'role': 'user', 'content': original_prompt},
            # Add assistant's response (cleaned sprite content)
            {'role': 'assistant', 'content': cleaned_content},
        ))

        # Save for next request
        self.last_conversation_history = new_history
        self.log.info('Updated conversation history (now %s messages)', len(new_history))

    def _handle_ai_sprite_load_error(
        self,
        sprite_error: Exception,
        request_id: str,
        content: str,
    ) -> None:
        """Handle errors that occur during AI sprite loading.

        Args:
            sprite_error: The exception that occurred.
            request_id: The AI request identifier.
            content: The original AI response content.

        """
        self.log.error('Failed to load AI sprite', exc_info=sprite_error)
        self._log_failed_attempt(
            headline=f'AI sprite load failed: {sprite_error}',
            request_state=self.pending_ai_requests.get(request_id),
            reply=content,
        )
        self._show_ai_sprite_load_error(
            f'Error loading AI sprite: {sprite_error}', request_id, content
        )

    def _show_why_the_canvas_refused(self, request_id: str, content: str) -> None:
        """Show the refused answer below the error the canvas has just put in the text box.

        Args:
            request_id: The AI request identifier.
            content: The original AI response content.

        """
        text_box = self.editor.debug_text
        if text_box is not None:
            self._show_ai_sprite_load_error(text_box.text, request_id, content)

    def _show_ai_sprite_load_error(self, error_text: str, request_id: str, content: str) -> None:
        """Show why an answer was not loaded, then the original prompt and the answer.

        Args:
            error_text: Why it was not loaded.
            request_id: The AI request identifier.
            content: The original AI response content.

        """
        original_prompt = self._get_original_prompt_for_request(request_id)

        if self.editor.debug_text is None:
            return

        # Show error with original prompt at the bottom
        if original_prompt:
            error_text = error_text + '\n\n--- Original Prompt ---\n' + original_prompt

        # Also include the AI response content for debugging
        error_text = error_text + '\n\n--- AI Response ---\n' + content

        self._show_ai_text(error_text)

    def _ai_was_sent_one_frame_that_stops(self, request_id: str) -> bool:
        """Whether the sprite sent with a request was one frame written with loop = false.

        A still picture's file says nothing of looping, so it is not one.

        Returns:
            bool: True for one frame in an [[animation]] that does not loop.

        """
        request_state = self.pending_ai_requests.get(request_id)
        if request_state is None or not request_state.last_sprite_content:
            return False
        animations = tomllib.loads(request_state.last_sprite_content).get('animation', [])
        return [
            animation['loop'] for animation in animations for _ in animation.get('frame', [])
        ] == [False]

    def _load_ai_sprite(self, request_id: str, content: str) -> None:
        """Load sprite from AI content using SpriteFactory APIs."""
        # Log AI response content for debugging
        self._log_ai_response_content(content)

        # Check if this is an error message
        if content.strip() in {'AI features not available', 'AI features not available.'}:
            self._handle_ai_unavailable(request_id)
            return

        # Check if this looks like an error/apology message
        if self._is_ai_error_message(content):
            self._handle_ai_error_message(request_id, content)
            return

        # Prepare AI content (clean and add description if needed)
        cleaned_content = self._prepare_ai_content(request_id, content)
        original_prompt = self._get_original_prompt_for_request(request_id)

        # Create temporary file from content
        tmp_path = self._create_temp_file_from_content(cleaned_content)

        # Detect sprite type and load appropriately
        try:
            loaded = self._detect_and_load_ai_sprite(tmp_path)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            pygame.error,
        ) as sprite_error:
            # Kept: the file the loader refused is the one worth inspecting
            self.log.info('Kept the AI response that failed to load: %s', tmp_path)
            self._handle_ai_sprite_load_error(sprite_error, request_id, content)
            return

        if not loaded:
            # The canvas catches, logs and shows its own load errors. A refused answer leaves it
            # its sprite, which is not the answer: nothing below may touch it, or count the
            # answer as loaded. Its own answer, not whether it still holds the sprite it held: a
            # load failing after the canvas took the answer counted as loaded, and the prompt
            # hid the error (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md)
            self.log.info('Kept the AI response the canvas refused: %s', tmp_path)
            self._log_failed_attempt(
                headline='AI sprite refused by the canvas',
                request_state=self.pending_ai_requests.get(request_id),
                reply=content,
            )
            self._show_why_the_canvas_refused(request_id, content)
            return

        if self._ai_was_sent_one_frame_that_stops(request_id):
            # An answer of several frames that repeats its loop = false would play once
            required(self._canvas_sprite(), what="the canvas's sprite").was_one_frame = True
        self._update_sprite_description(original_prompt)
        # What the canvas holds now is the AI's result: the next answer replaces it unasked
        # while no edit has touched it
        self.editor.remember_content_as_ai_result()

        # Loaded: the canvas has the sprite, and the content is kept below, so the file goes
        # (each response used to leave one in the temp directory: BUGS.md #178 item 9)
        self._remove_temp_file(tmp_path)

        # Save successful sprite content for future refinements
        self.last_successful_sprite_content = cleaned_content
        self.log.info('Saved sprite content for potential refinement requests')

        self._update_conversation_history(request_id, original_prompt, cleaned_content)

        # Update UI components
        self._update_ui_after_ai_load(request_id)

        # Clean up pending request
        self._cleanup_ai_request(request_id)

    def _clean_ai_response(self, content: str) -> str:
        """Clean up markdown formatting from AI response using AI module.

        Returns:
            str: The resulting string.

        """
        # Check if this is an error message instead of valid content
        if content.strip() in {'AI features not available', 'AI features not available.'}:
            self.log.warning('AI returned error message instead of sprite content')
            return content  # Return as-is for error handling upstream

        # Use the new AI module's cleaning function
        cleaned = ai_clean_response(content)
        self.log.info('Cleaned AI response using AI module')
        return cleaned or content

    def _shutdown_ai_worker(self) -> None:
        """Signal AI worker to shut down."""
        if self.ai_request_queue:
            try:
                self.log.info('Sending shutdown signal to AI worker...')
                self.ai_request_queue.put(None, timeout=1.0)  # Sentinel for shutdown
                self.log.info('Shutdown signal sent successfully')
            except OSError, ValueError:
                self.log.exception('Error sending shutdown signal')

    def _cleanup_ai_process(self) -> None:
        """Clean up AI process."""
        if not self.ai_process:
            return

        try:
            self._stop_ai_process(self.ai_process)
        except OSError, RuntimeError, AttributeError:
            self.log.exception('Error during AI process cleanup')
        finally:
            # Also after an error above (the check at the top made sure there is a process)
            try:
                self._kill_ai_process_and_wait(self.ai_process)
            except OSError, AttributeError, RuntimeError:
                self.log.warning(
                    'Could not tell whether the AI worker process ended', exc_info=True
                )

    def _stop_ai_process(self, ai_process: WorkerProcess) -> None:
        """Join the worker, terminating it only if it does not exit on its shutdown message.

        Args:
            ai_process: The worker process (any step may raise OSError, RuntimeError or
                AttributeError; _cleanup_ai_process logs it and still kills a live worker).

        """
        self.log.info('Waiting for AI process to finish...')
        ai_process.join(timeout=AI_WORKER_JOIN_TIMEOUT_SECONDS)
        if ai_process.is_alive():
            self.log.info('AI process still alive, terminating...')
            ai_process.terminate()
            ai_process.join(timeout=1.0)  # Longer timeout for terminate

    def _kill_ai_process_and_wait(self, ai_process: WorkerProcess) -> None:
        """Kill the worker if it is still alive, wait for its end, and log whether it ended.

        On Windows terminate and kill are the same request, which returns before the process has
        ended, so only the wait can tell
        (bugs/2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md).

        Args:
            ai_process: The worker process.

        Raises:
            KeyboardInterrupt: From a signal during the wait, once the worker is reported.
            SystemExit: The same.

        """
        if not ai_process.is_alive():
            self.log.info('AI process cleanup completed')
            return
        self.log.info('AI process still alive, force killing...')
        kill_outcome = 'it was killed'
        try:
            ai_process.kill()
        except OSError:
            # Windows may refuse to terminate a process that is already ending: wait for it
            kill_outcome = 'killing it was refused'
            self.log.warning(
                'Killing the AI worker process %s was refused', ai_process.pid, exc_info=True
            )
        try:
            ai_process.join(timeout=AI_WORKER_KILL_TIMEOUT_SECONDS)
        except KeyboardInterrupt, SystemExit:
            # A signal during the wait: it goes on, whatever this last look at the worker finds
            with contextlib.suppress(OSError, AttributeError, RuntimeError):
                self._report_ai_process_end(
                    ai_process, why_not=f'{kill_outcome}, and the wait for its end was interrupted'
                )
            raise
        self._report_ai_process_end(
            ai_process,
            why_not=f'{kill_outcome}, and it did not end within {AI_WORKER_KILL_TIMEOUT_SECONDS} s',
        )

    def _report_ai_process_end(self, ai_process: WorkerProcess, *, why_not: str) -> None:
        """Log that the shutdown completed, or that the worker is still running and why.

        Args:
            ai_process: The worker process.
            why_not: What was done to end it, for a worker that is still running.

        """
        if ai_process.is_alive():
            self.log.warning(
                'The AI worker process %s is still running: %s', ai_process.pid, why_not
            )
            return
        self.log.info('AI process cleanup completed')

    def _abandon_worker_setup(self) -> None:
        """Drop what a failed ``setup`` made: close the queues, stop the log relay, forget all."""
        # The reader first: closing a pipe under its blocked read does not always wake it
        self._stop_response_reader()
        # Close the queues before dropping them: each holds a pipe (BUGS.md #178 item 10)
        for unused_queue in (self.ai_request_queue, self.ai_response_queue):
            if unused_queue is not None:
                unused_queue.close()
        self._stop_worker_log_relay()
        self.ai_request_queue = None
        self.ai_response_queue = None
        self.ai_process = None
        self.arrived_responses = None

    def _once_the_worker_has_started(self, *, relay: WorkerLogRelay) -> None:
        """Close the editor's copies of the worker's pipe ends, and start reading its responses."""
        relay.worker_started()
        self._start_reading_responses()

    def _start_reading_responses(self) -> None:
        """Close the editor's copy of the response pipe's write end, and start reading it.

        The write end first (the owner's yes, 2026-12-28, to ``ResponseQueue``'s private
        ``_writer``): the worker's copy is then the only one, so a worker killed in the middle of a
        response ends the read at once instead of leaving it waiting for good.
        """
        responses = required(self.ai_response_queue, what='the AI response queue')
        responses.close_editors_write_end()
        reader = AIResponseReader(source=responses, close_source=responses.close)
        self.ai_response_reader = reader
        self.arrived_responses = reader.arrived
        self.worker_end_reported = False
        reader.start()

    def _stop_response_reader(self) -> bool:
        """End the response reader's thread (a no-op with none).

        Returns:
            False when the thread is left running (it logged why), else True.

        """
        reader = self.ai_response_reader
        self.ai_response_reader = None
        return True if reader is None else reader.stop()

    def _create_worker_channels(self) -> None:
        """Create the worker's two queues and its log pipe, and start delivering its log lines.

        The log relay starts first: the worker logs from its first line.
        """
        self.worker_log_relay = self._start_worker_log_relay()
        self.ai_request_queue = multiprocessing.Queue()
        # Python's exit waits, with no limit, until all that was put on a queue is written,
        # which never happens once the worker is gone and the pipe is full: the quit hung.
        # Not waiting loses nothing the worker would read, as the writing goes on while
        # cleanup waits for it. Here, not in cleanup, which a signal can end or prevent
        # (bugs/2026-12-15-bitmappy-quit-hangs-with-ai-requests-unread.md)
        self.ai_request_queue.cancel_join_thread()
        self.ai_response_queue = ResponseQueue()

    @staticmethod
    def _start_worker_log_relay() -> WorkerLogRelay:
        """Start delivering the worker's log lines (before the worker, which logs at once).

        Returns:
            The running relay.

        """
        relay = WorkerLogRelay()
        relay.start()
        return relay

    def _stop_worker_log_relay(self) -> None:
        """Deliver what the worker logged, and end the thread that does (a no-op with none)."""
        if self.worker_log_relay is not None:
            self.worker_log_relay.stop()
            self.worker_log_relay = None

    def _cleanup_queues(self, *, close_responses: bool = True) -> None:
        """Clean up AI queues.

        Args:
            close_responses: False leaves the response queue open: its reader thread is still
                reading it (closing a pipe under a blocked read does not always wake it).

        """
        if self.ai_request_queue:
            try:
                self.ai_request_queue.close()
                self.log.info('AI request queue closed')
            except OSError, ValueError:
                self.log.exception('Error closing request queue')

        if self.ai_response_queue and close_responses:
            try:
                self.ai_response_queue.close()
                self.log.info('AI response queue closed')
            except OSError, ValueError:
                self.log.exception('Error closing response queue')
