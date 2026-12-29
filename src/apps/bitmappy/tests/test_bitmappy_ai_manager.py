"""Tests for bitmappy.ai_manager.AIManager.

The worker process and its queues are local fakes (the process boundary), but for TestRealWorker,
whose runs are child processes of their own and whose AI service is nowhere: no test sends a real
AI request. A test that needs the AI on uses ``live_run_with_the_ai_on`` (conftest.py, which says
why that counts as a live run). Sprites are real AnimatedSprites loaded from TOML, and every
temporary file the manager writes goes to the test's tmp_path.
"""

import contextlib
import json
import logging
import os
import queue
import re
import select
import signal
import socket
import struct
import sys
import tempfile
import textwrap
import threading
import tomllib
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import IO, TYPE_CHECKING, NoReturn, override

import pygame
import pytest
from src.apps.bitmappy.tests.ai_run_support import WINDOWED_ARGUMENTS, make_engine
from src.apps.bitmappy.tests.ai_worker_stand_ins import (
    ASKED,
    END,
    REPORT,
    SERVICE_PORT_ENVIRONMENT_VARIABLE,
)
from src.apps.bitmappy.tests.replacement_guard_support import EditorWithNothingUnsaved
from src.apps.bitmappy.tests.running_editor_support import UndoingEditor, running_editor_manager
from src.apps.bitmappy.tests.training_library_support import use_training_library

import bitmappy
from bitmappy import ai_manager as ai_manager_module
from bitmappy import ai_worker
from bitmappy.ai_manager import (
    AI_WORKER_JOIN_TIMEOUT_SECONDS,
    AI_WORKER_KILL_TIMEOUT_SECONDS,
    AIManager,
    ai_off_reason,
    shut_down_running_ai_workers,
)
from bitmappy.ai_response_reader import AIResponseReader
from bitmappy.ai_worker import run_ai_worker_process
from bitmappy.animated_canvas import AnimatedCanvasSprite
from bitmappy.constants import (
    AI_VALIDATION_MAX_RETRIES,
    TRANSPARENT_GLYPH,
)
from bitmappy.models import AIRequest, AIRequestState, AIResponse
from glitchygames import ai_link, feature_flags, randomness
from glitchygames.ai import build_refinement_messages, build_sprite_generation_messages
from glitchygames.ai.request_log import draw_request_seed, retry_seed
from glitchygames.audio import reserve_inner_game_channels
from glitchygames.checks import MissingValueError, required
from glitchygames.color import TRANSPARENCY_KEY_COLOR
from glitchygames.engine import ExitCode
from glitchygames.engine_context import EngineContext
from glitchygames.inner_game import InnerGame
from glitchygames.process import (
    ErrorOutput,
    ProcessGroupSurvivedError,
    StartOptions,
    start_command,
    stop_command,
)
from glitchygames.sources import pop_scoped_sources, push_scoped_sources
from glitchygames.sprites import (
    CORE_SPRITE_GLYPHS,
    SPRITE_GLYPHS,
    SpriteFactory,
    SpriteGlyphLimitError,
    sprite_glyphs,
)
from glitchygames.sprites.animated import AnimatedSprite
from glitchygames.sprites.constants import DEFAULT_FILE_FORMAT
from glitchygames.sprites.sprite_text import sprite_from_text, sprite_to_text
from glitchygames.sprites.sprite_toml import CURRENT_SPRITE_FORMAT_VERSION, sprite_header_text
from tests.wait_for_work import WAIT_SECONDS, wait_for_exit, wait_until

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable, Generator, Sequence

    from bitmappy.protocols import AICanvas
    from glitchygames.events import HashableEvent

# Both color keys at their defaults, as every file the writer writes declares them
DEFAULT_COLOR_KEYS = {'color_budget': 'Modern', 'color_palette': '32-bit RGBA'}

STATIC_SPRITE_TOML = (
    '[sprite]\nname = "ball"\npixels = """\n#.\n.#\n"""\n\n'
    '[colors."#"]\nred = 255\ngreen = 0\nblue = 0\n\n'
    '[colors."."]\nred = 255\ngreen = 0\nblue = 255\n'
)

ANIMATED_SPRITE_TOML = (
    '[sprite]\nname = "blinker"\n\n'
    '[[animation]]\nnamespace = "blink"\nframe_interval = 0.5\nloop = true\n\n'
    '[[animation.frame]]\nnamespace = "blink"\nframe_index = 0\npixels = """\n#.\n.#\n"""\n\n'
    '[[animation.frame]]\nnamespace = "blink"\nframe_index = 1\npixels = """\n.#\n#.\n"""\n\n'
    '[colors."#"]\nred = 0\ngreen = 0\nblue = 0\n\n'
    '[colors."."]\nred = 255\ngreen = 255\nblue = 255\n'
)

# A static sprite whose second row is short: valid TOML that needs a pixel-row repair
RAGGED_SPRITE_TOML = (
    '[sprite]\nname = "ball"\npixels = """\n##\n#\n"""\n\n'
    '[colors."#"]\nred = 255\ngreen = 0\nblue = 0\n'
)

BITMAPPY_DEMO_PATH = Path(bitmappy.__file__).parent / 'demos' / 'drawing.jsonl.gz'
BROWSER_REASON = 'unavailable in the browser, which cannot start processes'
OFF_ON_THE_COMMAND_LINE_REASON = 'turned off by --no-lucid-circuit'
HEADLESS_REASON = 'never used with --headless'
REPLAY_REASON = 'never used in a replay'
NO_ENGINE_REASON = 'no game engine is running'
NOWHERE = '/nonexistent/glitchygames-ai-service'
# A child process's run: a cold interpreter, one real worker and its shutdown
CHILD_TIMEOUT_SECONDS = 120.0
# A run whose quit would hang if it regressed: far past the few seconds it takes
QUIT_TIMEOUT_SECONDS = 60.0
# What a multiprocessing pipe holds on each platform: more than this unread, and a write waits
PIPE_BYTES = 64 * 1024
# How long the frame loop's check of the responses may take in a test: it never waits, so any
# wait is the bug; the test's backstop for a call that never returns
FRAME_LOOP_SECONDS = 10.0
# The longest command line Windows starts a process with
WINDOWS_COMMAND_LINE_CHARACTERS = 32_767
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]

DEFAULT_PROMPT_TEXT = 'Enter a description of the sprite you want to create:'


class FakeQueue[ItemT]:
    """A queue standing in for a multiprocessing.Queue between editor and worker.

    It has the queue's methods the manager calls (``protocols.WorkerQueue``).
    """

    def __init__(self) -> None:
        """Start empty and open."""
        self.items: deque[ItemT] = deque()
        self.closed = False
        self.editors_write_end_closed = False
        self.exit_waits_for_it = True
        self.put_error: BaseException | None = None
        self.get_error: BaseException | None = None
        self.close_error: BaseException | None = None

    def put(self, obj: ItemT, *, block: bool = True, timeout: float | None = None) -> None:
        """Queue an item, or raise the configured error."""
        if self.put_error is not None:
            raise self.put_error
        self.items.append(obj)

    def get_nowait(self) -> ItemT:
        """Take the oldest item.

        Returns:
            The oldest item.

        Raises:
            queue.Empty: When nothing is queued.

        """
        if self.get_error is not None:
            raise self.get_error
        if not self.items:
            raise queue.Empty
        return self.items.popleft()

    def get(self, *, timeout: float | None = None) -> ItemT:
        """Take the oldest item, as the response reader's thread does (queue.Empty when none).

        Returns:
            The oldest item.

        """
        del timeout
        return self.get_nowait()

    def close_editors_write_end(self) -> None:
        """Close the editor's copy of the pipe's write end (there is no pipe)."""
        self.editors_write_end_closed = True

    def close(self) -> None:
        """Close the queue, or raise the configured error."""
        if self.close_error is not None:
            raise self.close_error
        self.closed = True

    def cancel_join_thread(self) -> None:
        """Let the exit go on without the queue's writing."""
        self.exit_waits_for_it = False


class StuckResponses(FakeQueue[tuple[str, AIResponse]]):
    """A response queue whose read never ends until ``release`` (a worker holding the pipe)."""

    def __init__(self) -> None:
        """Start open, with the read not yet entered."""
        super().__init__()
        self.in_get = threading.Event()
        self.release = threading.Event()
        self.close_calls = 0

    @override
    def get(self, *, timeout: float | None = None) -> NoReturn:
        """Block as a read waiting for the rest of a response does, then fail as a closed one.

        Raises:
            OSError: When released.

        """
        del timeout
        self.in_get.set()
        self.release.wait()
        message = 'handle is closed'
        raise OSError(message)

    @override
    def close(self) -> None:
        """Count the close (the reader's stop and the manager's cleanup both make one)."""
        self.close_calls += 1
        super().close()


class FakeProcess:
    """A worker process that answers is_alive() from a script and records lifecycle calls."""

    start_error: BaseException | None = None

    def __init__(
        self,
        *,
        target: object = None,
        args: tuple = (),
        daemon: bool = False,
    ) -> None:
        """Remember how the process was created."""
        self.target = target
        self.args = args
        self.daemon = daemon
        self.pid = 4242
        self.started = False
        self.alive_answers: deque[bool] = deque()
        self.calls: list[str] = []
        self.join_error: BaseException | None = None
        self.is_alive_error: BaseException | None = None

    def start(self) -> None:
        """Start the process, or raise the class's configured error."""
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    def is_alive(self) -> bool:
        """Answer from the script; False once it runs out.

        Returns:
            Whether the process is alive.

        """
        if self.is_alive_error is not None:
            raise self.is_alive_error
        return self.alive_answers.popleft() if self.alive_answers else False

    def join(self, timeout: float | None = None) -> None:
        """Record a join."""
        self.calls.append(f'join({timeout})')
        if self.join_error is not None:
            raise self.join_error

    def terminate(self) -> None:
        """Record a terminate."""
        self.calls.append('terminate')

    def kill(self) -> None:
        """Record a kill."""
        self.calls.append('kill')


class ProcessThatEndsLate(FakeProcess):
    """A worker that ends some seconds after it is first told to stop, on the joins' own clock.

    As on Windows, where terminate and kill are the same request, which returns before the process
    has ended (and may be refused once it is ending): only waiting sees the end. No time passes
    but the timeouts given to join.
    """

    def __init__(self, *, seconds_to_end: float, refusal: OSError | None = None) -> None:
        """Remember how long the end takes, and what a request to stop raises."""
        super().__init__()
        self.seconds_to_end = seconds_to_end
        self.refusal = refusal
        self.told_to_stop = False
        self.seconds_joined = 0.0
        # Raised by the wait that follows the kill, as a signal's handler raises in it, and what
        # is_alive raises from then on
        self.interruption: BaseException | None = None
        self.error_once_interrupted: BaseException | None = None

    @override
    def is_alive(self) -> bool:
        """Answer from the time joined since it was told to stop.

        Returns:
            Whether the process is alive.

        """
        if self.is_alive_error is not None:
            raise self.is_alive_error
        return self.seconds_to_end > 0

    @override
    def join(self, timeout: float | None = None) -> None:
        """Let the timeout pass, or only what the end still takes."""
        super().join(timeout)
        if self.interruption is not None and 'kill' in self.calls:
            self.is_alive_error = self.error_once_interrupted
            raise self.interruption
        waited = required(timeout, what='a bounded wait')
        if self.told_to_stop:
            waited = min(waited, self.seconds_to_end)
            self.seconds_to_end -= waited
        self.seconds_joined += waited

    def _take_the_request(self) -> None:
        self.told_to_stop = True
        if self.refusal is not None:
            raise self.refusal

    @override
    def terminate(self) -> None:
        """Start to end."""
        super().terminate()
        self._take_the_request()

    @override
    def kill(self) -> None:
        """Start to end: the same request as terminate."""
        super().kill()
        self._take_the_request()


class FakeCanvas:
    """A canvas that loads sprite files into a real AnimatedSprite (``protocols.AICanvas``)."""

    def __init__(
        self,
        *,
        pixels: Sequence[tuple[int, ...]] | None = None,
        pixels_across: int = 2,
        pixels_tall: int = 2,
    ) -> None:
        """Start with the given pixels and no sprite."""
        self.pixels: list[tuple[int, ...]] = list(pixels) if pixels is not None else []
        self.pixels_across = pixels_across
        self.pixels_tall = pixels_tall
        self.animated_sprite: AnimatedSprite | None = None
        self.current_animation = ''
        self.loaded_paths: list[str] = []
        # Each loaded file's text, read at load time: the manager deletes an AI response's
        # temp file once it is loaded (BUGS.md #178 item 9)
        self.loaded_contents: list[str] = []
        # Each load's counts_as_saved: an AI answer is no file of the user's, so never saved
        self.loads_counted_as_saved: list[bool] = []
        self.dirty = 0
        self.redraw_count = 0

    def on_load_file_event(
        self, event: HashableEvent | str, *, counts_as_saved: bool = True
    ) -> bool:
        """Load the file (or the event's ``text``, the file) as the canvas sprite.

        Returns:
            True: the load finished.

        """
        path = event if isinstance(event, str) else str(event.text)
        self.loaded_paths.append(path)
        self.loads_counted_as_saved.append(counts_as_saved)
        self.loaded_contents.append(Path(path).read_text(encoding='utf-8'))
        self.animated_sprite = SpriteFactory.load_sprite(filename=path)
        return True

    def request_redraw(self) -> None:
        """Count repaint requests and mark the canvas, as the real canvas's request does."""
        self.redraw_count += 1
        self.dirty = 1


def _write_sprite(*, tmp_path: Path, name: str, content: str) -> str:
    """Write a sprite TOML file.

    Returns:
        Its path as a string.

    """
    sprite_path = tmp_path / name
    sprite_path.write_text(content, encoding='utf-8')
    return str(sprite_path)


def _canvas_with_sprite(*, tmp_path: Path, content: str) -> FakeCanvas:
    """Build a canvas holding a real sprite loaded from ``content``.

    Returns:
        The canvas, its pixels taken from the sprite's first frame.

    """
    canvas = FakeCanvas()
    canvas.on_load_file_event(_write_sprite(tmp_path=tmp_path, name='canvas.toml', content=content))
    sprite = required(canvas.animated_sprite, what='the loaded sprite')
    canvas.current_animation = next(iter(sprite.animations))
    first_frame = next(iter(sprite.animations.values()))[0]
    width, height = first_frame.image.get_size()
    canvas.pixels = [
        tuple(first_frame.image.get_at((x, y))) for y in range(height) for x in range(width)
    ]
    canvas.loaded_paths.clear()
    return canvas


class StandInTextBox:
    """The editor's AI text box (``protocols.TextBox``): only its text."""

    def __init__(self) -> None:
        """Start empty."""
        self.text = ''


class StandInEditor(EditorWithNothingUnsaved):
    """An editor with only what AIManager reads (``protocols.AIEditorContext``).

    No canvas or no text box is None, as an editor still being built has none.
    """

    def __init__(self, *, canvas: AICanvas | None = None, with_debug_text: bool = True) -> None:
        """Hold the canvas, a text box (unless left out) and no other sprites."""
        self.canvas = canvas
        self.debug_text: StandInTextBox | None = StandInTextBox() if with_debug_text else None
        self.all_sprites: list[pygame.sprite.DirtySprite] = []


def _editor(*, canvas: AICanvas | None = None, with_debug_text: bool = True) -> StandInEditor:
    """Build an editor context with an optional canvas and a debug text box.

    Returns:
        The editor.

    """
    return StandInEditor(canvas=canvas, with_debug_text=with_debug_text)


def _text_box(editor: StandInEditor) -> StandInTextBox:
    """Return the editor's text box (the test built it with one).

    Returns:
        The text box.

    """
    return required(editor.debug_text, what="the editor's text box")


def _fake_requests(manager: AIManager) -> FakeQueue[AIRequest | None]:
    """Return the manager's request queue, a fake (``_manager_with_queues``).

    Returns:
        The fake queue.

    """
    request_queue = manager.ai_request_queue
    assert isinstance(request_queue, FakeQueue)
    return request_queue


def _fake_responses(manager: AIManager) -> FakeQueue[tuple[str, AIResponse]]:
    """Return the manager's response queue, a fake (``_manager_with_queues``).

    Returns:
        The fake queue.

    """
    response_queue = manager.ai_response_queue
    assert isinstance(response_queue, FakeQueue)
    return response_queue


def _queued_requests(manager: AIManager) -> list[AIRequest]:
    """Return the requests the manager queued (none of them the shutdown sentinel).

    Returns:
        The requests, oldest first.

    """
    return [required(request, what='a queued request') for request in _fake_requests(manager).items]


def _sprite(canvas: FakeCanvas) -> AnimatedSprite:
    """Return the sprite a canvas loaded (the test loaded one).

    Returns:
        The sprite.

    """
    return required(canvas.animated_sprite, what="the canvas's sprite")


def _fake_process(manager: AIManager) -> FakeProcess:
    """Return the manager's worker process, a fake.

    Returns:
        The fake process.

    """
    process = manager.ai_process
    assert isinstance(process, FakeProcess)
    return process


def _manager_with_queues(editor: StandInEditor) -> AIManager:
    """Build a manager whose request and response queues are fakes.

    Returns:
        The manager.

    """
    manager = AIManager(editor)
    manager.ai_request_queue = FakeQueue[AIRequest | None]()
    manager.ai_response_queue = FakeQueue[tuple[str, AIResponse]]()
    # The frame loop polls what the reader thread delivered; the fake holds it directly
    manager.arrived_responses = manager.ai_response_queue
    return manager


@pytest.fixture(autouse=True)
def temporary_files_in_tmp_path(mocker, tmp_path):
    """Make every tempfile the manager creates land in a temp subdirectory of tmp_path.

    Returns:
        The directory temporary files are written to.

    """
    temporary_directory = tmp_path / 'temporary'
    temporary_directory.mkdir()
    mocker.patch.object(tempfile, 'tempdir', str(temporary_directory))
    return temporary_directory


def reader_threads() -> list[threading.Thread]:
    """Return the editor's AI response reader threads that are alive.

    Returns:
        The threads.

    """
    return [thread for thread in threading.enumerate() if thread.name == 'ai-response-reader']


def relay_threads() -> list[threading.Thread]:
    """Return the AI worker's log relay threads that are alive.

    Returns:
        The threads.

    """
    return [thread for thread in threading.enumerate() if thread.name == 'worker-log-relay']


@pytest.fixture(autouse=True)
def toml_training_state(mocker):
    """Use the TOML training format with no training examples."""
    use_training_library(mocker, examples=[])


@pytest.fixture
def fake_process_class(mocker):
    """Replace multiprocessing.Process and Queue in the manager with fakes.

    Yields:
        The FakeProcess class.

    """
    mocker.patch.object(ai_manager_module.multiprocessing, 'Process', FakeProcess)
    mocker.patch.object(ai_manager_module.multiprocessing, 'Queue', FakeQueue)
    mocker.patch.object(ai_manager_module, 'ResponseQueue', FakeQueue)
    FakeProcess.start_error = None
    yield FakeProcess
    FakeProcess.start_error = None


# ---------------------------------------------------------------------------
# Worker lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures('live_run_with_the_ai_on')
class TestSetup:
    """Test AIManager.setup."""

    def test_starts_the_worker_process_with_both_queues(self, fake_process_class):
        """In the main process the worker is started as a daemon on the two queues."""
        manager = AIManager(_editor())

        manager.setup()

        assert isinstance(manager.ai_process, FakeProcess)
        assert _fake_process(manager).started is True
        assert _fake_process(manager).daemon is True
        assert _fake_process(manager).target is run_ai_worker_process
        assert manager.worker_log_relay is not None
        assert _fake_process(manager).args == (
            manager.ai_request_queue,
            manager.ai_response_queue,
            manager.worker_log_relay.log_connection,
            manager.worker_log_relay.worker_level,
        )
        assert manager in ai_manager_module._RUNNING_AI_MANAGERS
        manager.cleanup()

    def test_the_editors_copy_of_the_log_pipe_is_closed_once_the_worker_started(
        self, fake_process_class
    ):
        """Else a worker killed in the middle of a record leaves the relay thread blocked."""
        manager = AIManager(_editor())

        manager.setup()

        assert manager.worker_log_relay is not None
        assert manager.worker_log_relay.log_connection.closed
        manager.cleanup()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'already running, setup() skipped'
    )
    def test_a_second_setup_leaves_the_running_worker_and_its_relay_alone(self, fake_process_class):
        """The first worker's queues and log relay are not overwritten (and left running)."""
        manager = AIManager(_editor())
        manager.setup()
        process = manager.ai_process
        relay = manager.worker_log_relay
        queues = (manager.ai_request_queue, manager.ai_response_queue)

        manager.setup()

        assert manager.ai_process is process
        assert manager.worker_log_relay is relay
        assert (manager.ai_request_queue, manager.ai_response_queue) == queues
        manager.cleanup()

    def test_a_failure_of_any_kind_stops_the_relay_and_goes_on(self, fake_process_class):
        """Not only OSError and RuntimeError: nothing of the setup is left running."""
        fake_process_class.start_error = ValueError('cannot pickle the queue')
        manager = AIManager(_editor())

        with pytest.raises(ValueError, match='cannot pickle the queue'):
            manager.setup()

        assert (
            manager.ai_request_queue,
            manager.ai_response_queue,
            manager.ai_process,
            manager.worker_log_relay,
        ) == (None, None, None, None)
        assert relay_threads() == []
        assert manager not in ai_manager_module._RUNNING_AI_MANAGERS

    def test_the_exit_does_not_wait_for_unread_requests_to_be_written(self, fake_process_class):
        """From the start, so an exit that never reaches cleanup does not hang either."""
        manager = AIManager(_editor())

        manager.setup()

        assert not _fake_requests(manager).exit_waits_for_it
        manager.cleanup()

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error initializing AI worker process'
    )
    def test_start_failure_leaves_ai_unavailable(self, fake_process_class):
        """A worker that cannot start leaves no queues or process behind."""
        fake_process_class.start_error = OSError('no fork')
        manager = AIManager(_editor())

        manager.setup()

        assert (manager.ai_request_queue, manager.ai_response_queue, manager.ai_process) == (
            None,
            None,
            None,
        )
        assert manager not in ai_manager_module._RUNNING_AI_MANAGERS

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error initializing AI worker process'
    )
    def test_start_failure_closes_both_queues(self, mocker, fake_process_class):
        """A worker that cannot start closes the two queues it made (BUGS.md #178 item 10)."""
        fake_process_class.start_error = OSError('no fork')
        created_queues: list[FakeQueue] = []

        def recording_queue() -> FakeQueue:
            created_queue = FakeQueue()
            created_queues.append(created_queue)
            return created_queue

        mocker.patch.object(ai_manager_module.multiprocessing, 'Queue', recording_queue)
        mocker.patch.object(ai_manager_module, 'ResponseQueue', recording_queue)
        manager = AIManager(_editor())

        manager.setup()

        assert [created_queue.closed for created_queue in created_queues] == [True, True]

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error initializing AI worker process'
    )
    def test_a_queue_that_cannot_be_made_closes_the_one_that_was(self, mocker, fake_process_class):
        """The second queue failing (out of file descriptors): only the first exists to close."""
        created_queues: list[FakeQueue] = []

        def queue_then_failure() -> FakeQueue:
            if created_queues:
                message = 'too many open files'
                raise OSError(message)
            created_queue = FakeQueue()
            created_queues.append(created_queue)
            return created_queue

        mocker.patch.object(ai_manager_module.multiprocessing, 'Queue', queue_then_failure)
        mocker.patch.object(ai_manager_module, 'ResponseQueue', queue_then_failure)
        manager = AIManager(_editor())

        manager.setup()

        assert [created_queue.closed for created_queue in created_queues] == [True]
        assert (manager.ai_request_queue, manager.ai_response_queue, manager.ai_process) == (
            None,
            None,
            None,
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Not in main process, AI processing not available',
    )
    def test_outside_the_main_process_nothing_starts(self, mocker, fake_process_class):
        """A manager created in a child process does not start a worker."""
        mocker.patch.object(
            ai_manager_module.multiprocessing,
            'current_process',
            return_value=SimpleNamespace(name='Process-1'),
        )
        manager = AIManager(_editor())

        manager.setup()

        assert manager.ai_process is None
        assert manager.ai_request_queue is None


class TestCleanup:
    """Test AIManager.cleanup and shut_down_running_ai_workers."""

    def test_worker_that_exits_is_only_joined(self):
        """A worker that exits on the shutdown message is joined, not terminated."""
        manager = _manager_with_queues(_editor())
        request_queue = _fake_requests(manager)
        response_queue = _fake_responses(manager)
        process = FakeProcess()
        manager.ai_process = process

        manager.cleanup()

        assert list(request_queue.items) == [None]
        assert process.calls == [f'join({AI_WORKER_JOIN_TIMEOUT_SECONDS})']
        assert request_queue.closed is True
        assert response_queue.closed is True
        assert (manager.ai_process, manager.ai_request_queue, manager.ai_response_queue) == (
            None,
            None,
            None,
        )

    def test_a_second_cleanup_finds_nothing_to_do(self):
        manager = _manager_with_queues(_editor())
        request_queue = _fake_requests(manager)
        process = FakeProcess()
        manager.ai_process = process

        manager.cleanup()
        manager.cleanup()

        assert list(request_queue.items) == [None]
        assert process.calls == [f'join({AI_WORKER_JOIN_TIMEOUT_SECONDS})']

    def test_a_manager_that_never_started_a_worker_cleans_up_nothing(self):
        manager = AIManager(_editor())

        manager.cleanup()

        assert (manager.ai_process, manager.ai_request_queue, manager.ai_response_queue) == (
            None,
            None,
            None,
        )

    def test_worker_still_alive_after_join_is_terminated(self):
        """A worker that ignores the shutdown message is terminated."""
        manager = _manager_with_queues(_editor())
        process = FakeProcess()
        process.alive_answers.extend([True, False, False])
        manager.ai_process = process

        manager.cleanup()

        assert process.calls == [
            f'join({AI_WORKER_JOIN_TIMEOUT_SECONDS})',
            'terminate',
            'join(1.0)',
        ]

    def test_worker_surviving_terminate_is_killed(self):
        """A worker still alive after terminate is killed."""
        manager = _manager_with_queues(_editor())
        process = FakeProcess()
        process.alive_answers.extend([True, True, False])
        manager.ai_process = process

        manager.cleanup()

        assert process.calls == [
            f'join({AI_WORKER_JOIN_TIMEOUT_SECONDS})',
            'terminate',
            'join(1.0)',
            'kill',
            f'join({AI_WORKER_KILL_TIMEOUT_SECONDS})',
        ]

    def test_a_worker_that_ends_late_has_ended_when_cleanup_returns(self, caplog):
        """Told to stop, it ends 4 s later: cleanup waits for it, and says it completed.

        bugs/2026-12-15-bitmappy-quit-leaves-a-slow-ai-worker-running.md.
        """
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(seconds_to_end=4.0)
        manager.ai_process = process

        with caplog.at_level(logging.INFO, logger='game.tools.bitmappy.ai_integration'):
            manager.cleanup()

        assert not process.is_alive()
        assert 'AI process cleanup completed' in caplog.messages

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Killing the AI worker process 4242 was refused',
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error during AI process cleanup'
    )
    def test_a_worker_whose_stop_is_refused_is_still_waited_for(self):
        """Windows refuses to terminate a process that is ending: the wait happens anyway."""
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(
            seconds_to_end=4.0, refusal=PermissionError('Access is denied')
        )
        manager.ai_process = process

        manager.cleanup()

        assert not process.is_alive()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI worker process 4242 is still running: it was killed, and it did not end within 10.0 s',
    )
    def test_a_worker_that_never_ends_is_reported_after_a_bounded_wait(self, caplog):
        """Cleanup returns, and does not say that it completed."""
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(seconds_to_end=float('inf'))
        manager.ai_process = process

        with caplog.at_level(logging.INFO, logger='game.tools.bitmappy.ai_integration'):
            manager.cleanup()

        assert process.is_alive()
        assert process.seconds_joined == (
            AI_WORKER_JOIN_TIMEOUT_SECONDS + 1.0 + AI_WORKER_KILL_TIMEOUT_SECONDS
        )
        assert 'AI process cleanup completed' not in caplog.messages
        assert manager.ai_process is None

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'is still running: killing it was refused, and it did not end within 10.0 s',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Killing the AI worker process 4242 was refused',
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error during AI process cleanup'
    )
    def test_a_worker_that_was_never_killed_is_not_reported_as_killed(self):
        """The kill was refused and the worker stays: the warning says so."""
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(
            seconds_to_end=float('inf'), refusal=PermissionError('Access is denied')
        )
        manager.ai_process = process

        manager.cleanup()

        assert process.is_alive()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'is still running: it was killed, and the wait for its end was interrupted',
    )
    @pytest.mark.parametrize('interruption', [KeyboardInterrupt(), SystemExit(143)])
    def test_an_interrupted_last_wait_reports_the_worker_and_goes_on(self, interruption):
        """A signal's exit is not swallowed, and the worker it leaves is not left unsaid."""
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(seconds_to_end=float('inf'))
        process.interruption = interruption
        manager.ai_process = process

        with pytest.raises(type(interruption)) as raised:
            manager.cleanup()

        assert raised.value is interruption

    def test_an_interruption_goes_on_when_the_worker_cannot_be_asked(self):
        """An error from the last look at the worker does not replace a signal's exit."""
        manager = _manager_with_queues(_editor())
        process = ProcessThatEndsLate(seconds_to_end=float('inf'))
        process.interruption = SystemExit(143)
        process.error_once_interrupted = RuntimeError('gone')
        manager.ai_process = process

        with pytest.raises(SystemExit):
            manager.cleanup()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'Could not tell whether the AI worker'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error during AI process cleanup'
    )
    def test_join_error_still_kills_a_live_worker(self):
        """When joining fails, a worker that is still alive is killed in the final step."""
        manager = _manager_with_queues(_editor())
        process = FakeProcess()
        process.join_error = OSError('join failed')
        process.alive_answers.append(True)
        manager.ai_process = process

        manager.cleanup()

        assert process.calls == [
            f'join({AI_WORKER_JOIN_TIMEOUT_SECONDS})',
            'kill',
            f'join({AI_WORKER_KILL_TIMEOUT_SECONDS})',
        ]
        assert manager.ai_process is None

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'Could not tell whether the AI worker'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error during AI process cleanup'
    )
    def test_error_in_the_final_liveness_check_is_reported(self):
        """A process whose is_alive fails is still released."""
        manager = _manager_with_queues(_editor())
        process = FakeProcess()
        process.is_alive_error = RuntimeError('gone')
        manager.ai_process = process

        manager.cleanup()

        assert manager.ai_process is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error closing request queue'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error closing response queue'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error sending shutdown signal'
    )
    def test_queue_errors_do_not_stop_cleanup(self):
        """Failing to send the shutdown message or close the queues is logged, not raised."""
        manager = _manager_with_queues(_editor())
        _fake_requests(manager).put_error = ValueError('closed')
        _fake_requests(manager).close_error = OSError('broken')
        _fake_responses(manager).close_error = ValueError('broken')

        manager.cleanup()

        assert (manager.ai_request_queue, manager.ai_response_queue) == (None, None)

    def test_shut_down_running_ai_workers_cleans_up_each_registered_manager(self):
        """Every registered manager is cleaned up and unregistered."""
        manager = _manager_with_queues(_editor())
        request_queue = _fake_requests(manager)
        ai_manager_module._RUNNING_AI_MANAGERS.add(manager)

        shut_down_running_ai_workers()

        assert manager not in ai_manager_module._RUNNING_AI_MANAGERS
        assert list(request_queue.items) == [None]
        assert manager.ai_request_queue is None


# ---------------------------------------------------------------------------
# Response checking
# ---------------------------------------------------------------------------


class TestCheckResponses:
    """Test AIManager.check_responses."""

    def test_without_a_response_queue_nothing_happens(self):
        """A manager with no worker has nothing to check."""
        AIManager(_editor()).check_responses()

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'AI response content is None, cannot save sprite',
    )
    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'AI worker reported error: BadRequestError: no credit',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI request failed: BadRequestError: no credit',
    )
    def test_queued_responses_are_processed(self):
        """Each queued response is processed; an empty one reports the worker's error."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')
        _fake_responses(manager).put(
            ('request-1', AIResponse(content=None, error='BadRequestError: no credit')),
        )

        manager.check_responses()

        assert _text_box(editor).text == 'AI request failed: BadRequestError: no credit'
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error checking AI responses'
    )
    def test_queue_error_is_logged_not_raised(self, caplog):
        """A broken response queue is reported in the log."""
        manager = _manager_with_queues(_editor())
        _fake_responses(manager).get_error = OSError('broken pipe')

        with caplog.at_level(logging.ERROR, logger='game.tools.bitmappy.ai_integration'):
            manager.check_responses()

        assert 'Error checking AI responses' in caplog.messages


# ---------------------------------------------------------------------------
# Request submission
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures('live_run_with_the_ai_on')
class TestOnTextSubmitEvent:
    """Test AIManager.on_text_submit_event."""

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI request queue is not available'
    )
    def test_without_a_queue_reports_ai_unavailable(self):
        """With no worker, the debug text says AI processing is unavailable."""
        editor = _editor()

        AIManager(editor).on_text_submit_event('a ball')

        assert _text_box(editor).text == 'AI processing not available'

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI process is not alive'
    )
    def test_dead_worker_reports_the_process_unavailable(self):
        """With a dead worker, nothing is submitted."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.ai_process = FakeProcess()

        manager.on_text_submit_event('a ball')

        assert _text_box(editor).text == 'AI process not available'
        assert not _fake_requests(manager).items

    def test_new_sprite_request_uses_the_generation_messages(self, mocker):
        """Without a sprite on the canvas, a generation request with the examples is sent."""
        training_examples = [{'name': 'ball', 'sprite_type': 'static'}]
        use_training_library(mocker, examples=training_examples)
        editor = _editor(canvas=FakeCanvas())
        manager = _manager_with_queues(editor)
        manager.ai_process = FakeProcess()
        _fake_process(manager).alive_answers.append(True)
        randomness.reset_streams(seed=77)
        expected_seed = draw_request_seed()
        randomness.reset_streams(seed=77)

        manager.on_text_submit_event('  a red ball  ')

        request = _queued_requests(manager)[0]
        assert isinstance(request, AIRequest)
        assert request.seed == expected_seed
        assert request.messages == build_sprite_generation_messages(
            user_request='a red ball',
            training_examples=training_examples,
            max_examples=3,
            include_size_hint=True,
            include_animation_hint=True,
        )
        assert request.prompt == str(request.messages)
        assert manager.pending_ai_requests == {
            request.request_id: AIRequestState(
                original_prompt='  a red ball  ',
                training_examples=training_examples,
                first_seed=expected_seed,
                current_seed=expected_seed,
                current_messages=request.messages,
            ),
        }
        assert _text_box(editor).text == f'Processing AI request... (ID: {request.request_id})'

    def test_two_requests_in_one_frame_get_different_ids(self):
        """Request ids stay unique when the wall clock stands still."""
        manager = _manager_with_queues(_editor())

        manager.on_text_submit_event('one')
        manager.on_text_submit_event('two')

        first_request, second_request = _queued_requests(manager)
        assert first_request.request_id != second_request.request_id

    def test_sprite_on_the_canvas_makes_a_refinement_request(self, tmp_path):
        """With a sprite loaded, the request refines its serialized TOML."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)
        manager = _manager_with_queues(_editor(canvas=canvas))
        history = [{'role': 'user', 'content': 'earlier'}]
        manager.last_conversation_history = history

        manager.on_text_submit_event('make it blink faster')

        request = _queued_requests(manager)[0]
        request_state = manager.pending_ai_requests[request.request_id]
        assert '[[animation]]' in request_state.last_sprite_content
        assert request_state.conversation_history == history
        assert request.messages == build_refinement_messages(
            user_request='make it blink faster',
            last_sprite_content=request_state.last_sprite_content,
            conversation_history=history,
            include_size_hint=True,
            include_animation_hint=True,
        )

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error submitting AI request'
    )
    def test_failed_submission_is_reported(self):
        """A request that cannot be queued leaves no pending request."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        _fake_requests(manager).put_error = OSError('queue full')

        manager.on_text_submit_event('a ball')

        assert _text_box(editor).text == 'Error: Failed to submit AI request'
        assert manager.pending_ai_requests == {}


class TestGatherTrainingExamplesFromFrame:
    """Test AIManager._gather_training_examples_from_frame."""

    def test_empty_frame_uses_the_regular_examples(self, mocker):
        """An all-transparent frame falls back to the training examples."""
        training_examples = [{'name': 'tree'}]
        use_training_library(mocker, examples=training_examples)
        canvas = FakeCanvas(pixels=[TRANSPARENCY_KEY_COLOR] * 4)

        examples = AIManager(_editor(canvas=canvas))._gather_training_examples_from_frame('tree')

        assert examples == training_examples

    def test_single_frame_sprite_sends_only_the_frame(self, tmp_path, temporary_files_in_tmp_path):
        """A single animation with one frame needs only the frame as context."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=STATIC_SPRITE_TOML)

        examples = AIManager(_editor(canvas=canvas))._gather_training_examples_from_frame('x')

        assert len(examples) == 1
        assert examples[0]['name'] == 'selected_frame'
        assert examples[0]['sprite_type'] == 'static'
        assert len(examples[0]['pixels'].split('\n')) == 2
        assert list(temporary_files_in_tmp_path.iterdir()) == []

    def test_multi_frame_sprite_sends_the_frame_and_the_strip(self, tmp_path):
        """With several frames, both the current frame and the strip are examples."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)

        examples = AIManager(_editor(canvas=canvas))._gather_training_examples_from_frame('x')

        assert [example['name'] for example in examples] == ['selected_frame', 'selected_strip']

    def test_frame_without_a_strip_sends_only_the_frame(self):
        """A canvas with pixels but no sprite sends its frame alone."""
        canvas = FakeCanvas(pixels=[(0, 0, 0)] * 4)

        examples = AIManager(_editor(canvas=canvas))._gather_training_examples_from_frame('x')

        assert [example['name'] for example in examples] == ['selected_frame']
        assert examples[0]['pixels'] == '..\n..'

    def test_unloadable_context_falls_back_to_regular_examples(self, mocker):
        """When neither the frame nor the strip can be saved, the training examples are used."""
        training_examples = [{'name': 'rock'}]
        use_training_library(mocker, examples=training_examples)
        canvas = FakeCanvas(pixels=[(0, 0, 0)] * 4)
        manager = AIManager(_editor(canvas=canvas))
        mocker.patch.object(manager, '_save_current_frame_to_temp_toml', return_value=None)

        assert manager._gather_training_examples_from_frame('rock') == training_examples

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error loading temp TOML as example'
    )
    def test_unreadable_frame_file_falls_back_to_regular_examples(self, mocker):
        """A saved frame that cannot be read back falls back to the training examples."""
        training_examples = [{'name': 'rock'}]
        use_training_library(mocker, examples=training_examples)
        manager = AIManager(_editor(canvas=FakeCanvas(pixels=[(0, 0, 0)] * 4)))
        mocker.patch.object(
            manager,
            '_save_current_frame_to_temp_toml',
            return_value='/nonexistent/frame.toml',
        )

        assert manager._gather_training_examples_from_frame('rock') == training_examples


class TestHasSingleAnimationCanvas:
    """Test AIManager._has_single_animation_canvas."""

    def test_no_canvas_is_not_single_animation(self):
        """Without a canvas there is no animation."""
        assert AIManager(_editor())._has_single_animation_canvas() is False

    def test_canvas_without_a_sprite_is_not_single_animation(self):
        """A canvas with no sprite has no animation."""
        manager = AIManager(_editor(canvas=FakeCanvas()))

        assert manager._has_single_animation_canvas() is False

    def test_one_animation_is_single_animation(self, tmp_path):
        """A sprite with one animation is a single-animation canvas."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)

        assert AIManager(_editor(canvas=canvas))._has_single_animation_canvas() is True


class TestSerializeCurrentSpriteForRefinement:
    """Test AIManager._serialize_current_sprite_for_refinement."""

    def test_without_a_sprite_is_not_a_refinement(self):
        """An empty canvas is not refined."""
        manager = AIManager(_editor(canvas=FakeCanvas()))

        assert manager._serialize_current_sprite_for_refinement() == (False, None, None)

    def test_sprite_is_serialized_and_its_temp_file_removed(
        self,
        tmp_path,
        temporary_files_in_tmp_path,
    ):
        """The sprite's TOML is returned with the conversation so far."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)
        manager = AIManager(_editor(canvas=canvas))

        is_refinement, content, history = manager._serialize_current_sprite_for_refinement()

        assert is_refinement is True
        sprite_text = required(content, what='the sprite text')
        assert tomllib.loads(sprite_text)['animation'][0]['namespace'] == 'blink'
        assert history is None
        assert list(temporary_files_in_tmp_path.iterdir()) == []

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to serialize sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'Will use standard generation mode instead'
    )
    def test_save_failure_falls_back_to_generation(self):
        """A sprite that cannot be saved is not refined."""

        class UnsavableSprite(AnimatedSprite):
            """A sprite whose save fails."""

            @override
            def save(
                self,
                filename: str,
                file_format: str = DEFAULT_FILE_FORMAT,
                *,
                version: int = CURRENT_SPRITE_FORMAT_VERSION,
            ) -> None:
                msg = 'disk full'
                raise OSError(msg)

        canvas = FakeCanvas()
        canvas.animated_sprite = UnsavableSprite()

        manager = AIManager(_editor(canvas=canvas))

        assert manager._serialize_current_sprite_for_refinement() == (False, None, None)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to serialize sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'Will use standard generation mode instead'
    )
    def test_save_failure_leaves_no_temporary_file(self, temporary_files_in_tmp_path):
        """The temporary file a failed save was meant to fill is removed (it used to stay)."""

        class UnsavableSprite(AnimatedSprite):
            """A sprite whose save fails."""

            @override
            def save(
                self,
                filename: str,
                file_format: str = DEFAULT_FILE_FORMAT,
                *,
                version: int = CURRENT_SPRITE_FORMAT_VERSION,
            ) -> None:
                msg = 'disk full'
                raise OSError(msg)

        canvas = FakeCanvas()
        canvas.animated_sprite = UnsavableSprite()

        AIManager(_editor(canvas=canvas))._serialize_current_sprite_for_refinement()

        assert list(temporary_files_in_tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Response processing
# ---------------------------------------------------------------------------


class TestProcessAiResponse:
    """Test AIManager._process_ai_response."""

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'AI response content is None, cannot save sprite',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI response was empty'
    )
    def test_empty_response_without_an_error_says_so(self):
        """An empty response with no error reports an empty answer."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')

        manager._process_ai_response('request-1', AIResponse(content=None))

        assert _text_box(editor).text == 'AI response was empty'
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'AI response content is None, cannot save sprite',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI response was empty'
    )
    def test_empty_response_for_an_unknown_request_is_reported(self):
        """An empty response for a request no longer pending still updates the UI."""
        editor = _editor()

        _manager_with_queues(editor)._process_ai_response('gone', AIResponse(content=None))

        assert _text_box(editor).text == 'AI response was empty'

    def test_valid_response_loads_the_sprite_and_records_the_turn(self):
        """A valid answer is loaded, described, remembered and its request finished."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        history = [{'role': 'user', 'content': 'before'}, {'role': 'assistant', 'content': 'x'}]
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            conversation_history=history,
        )

        manager._process_ai_response('request-1', AIResponse(content=STATIC_SPRITE_TOML))

        assert len(canvas.loaded_paths) == 1
        # An AI answer is no file of the user's: the editor must not count it as saved
        assert canvas.loads_counted_as_saved == [False]
        assert _sprite(canvas).description == 'a red ball'
        loaded_data = tomllib.loads(canvas.loaded_contents[0])
        assert loaded_data['sprite']['description'] == 'a red ball'
        # The rewrite keeps the pixel block as the answer had it (BUGS.md #110 item 7), the
        # answer's old key glyph moved onto the block by the upgrade to the current version
        assert loaded_data['sprite']['pixels'] == '#█\n█#\n'
        assert _sprite(canvas).animations[_sprite(canvas).current_animation][
            0
        ].image.get_size() == (2, 2)
        assert manager.last_successful_sprite_content == canvas.loaded_contents[0]
        # The loaded response's temp file is removed (BUGS.md #178 item 9)
        assert not Path(canvas.loaded_paths[0]).exists()
        assert manager.last_conversation_history == [
            *history,
            {'role': 'user', 'content': 'a red ball'},
            {'role': 'assistant', 'content': manager.last_successful_sprite_content},
        ]
        assert _text_box(editor).text == 'a red ball'
        assert manager.pending_ai_requests == {}

    def test_fenced_valid_response_loads_without_a_retry(self):
        """An answer wrapped in markdown fences is cleaned, not retried (BUGS.md #93)."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a red ball')

        manager._process_ai_response(
            'request-1',
            AIResponse(content=f'```toml\n{STATIC_SPRITE_TOML}```'),
        )

        assert not _fake_requests(manager).items
        assert len(canvas.loaded_paths) == 1
        loaded_data = tomllib.loads(canvas.loaded_contents[0])
        assert loaded_data['sprite']['pixels'] == '#█\n█#\n'
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Request gone not found in pending requests',
    )
    def test_response_for_an_unknown_request_is_loaded_anyway(self):
        """A valid answer whose request is not pending is still loaded."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)

        manager._process_ai_response('gone', AIResponse(content=ANIMATED_SPRITE_TOML))

        assert list(_sprite(canvas).animations) == ['blink']
        # An animated answer is no file of the user's either
        assert canvas.loads_counted_as_saved == [False]
        assert _text_box(editor).text == DEFAULT_PROMPT_TEXT
        assert manager.last_conversation_history is None

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_invalid_response_is_retried_with_a_corrective_prompt(self):
        """An answer missing [colors] is retried under the same id with a correction."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a red ball')

        manager._process_ai_response(
            'request-1',
            AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n"""\n'),
        )

        retry_request = _queued_requests(manager)[0]
        assert retry_request.request_id == 'request-1'
        assert 'You must include [colors] sections' in str(retry_request.messages)
        request_state = manager.pending_ai_requests['request-1']
        assert request_state.retry_count == 1
        assert request_state.last_error == 'Missing [colors] section'
        assert _text_box(editor).text.startswith(
            f'Retrying with corrections... (attempt 2/{AI_VALIDATION_MAX_RETRIES + 1})',
        )

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, the sprite was not loaded: AI returned error',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    def test_invalid_response_after_the_last_retry_shows_the_error(self):
        """Out of retries, an apology is shown with the original prompt and not loaded."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        _text_box(editor).text = ''
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
        )
        apology = "I'm sorry, I cannot draw that."

        manager._process_ai_response('request-1', AIResponse(content=apology))

        assert canvas.loaded_paths == []
        assert not _fake_requests(manager).items
        # The failure notice is shown first, then the apology is appended below it
        assert _text_box(editor).text.startswith(
            f'Failed after {AI_VALIDATION_MAX_RETRIES} retries:',
        )
        assert _text_box(editor).text.endswith(
            f'\n\n{apology}\n\n--- Original Prompt ---\na red ball',
        )
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, the sprite was not loaded: Missing [colors]',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    def test_invalid_response_after_the_last_retry_says_it_was_not_loaded(self, caplog):
        """Out of retries, the log and the text box say the sprite was not loaded.

        They said "loading sprite anyway", but loading validates the same content and
        rejects it, so nothing was ever loaded.
        """
        caplog.set_level('DEBUG', logger='game.tools.bitmappy.ai_integration')
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        _text_box(editor).text = ''
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
        )

        manager._process_ai_response(
            'request-1',
            AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n"""\n'),
        )

        assert canvas.loaded_paths == []
        assert 'Missing [colors] section' in _text_box(editor).text
        assert 'The sprite was not loaded.' in _text_box(editor).text
        assert 'anyway' not in _text_box(editor).text
        assert 'the sprite was not loaded' in caplog.text
        assert 'anyway' not in caplog.text
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: sprite: row widths differ (1, 2);',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response pixel rows need repair: Pixel rows need repair: sprite',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_bitmappy_retries_ragged_rows(self):
        """Rows that need repair are retried, quoting the loader's own repair message."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a red ball')

        manager._process_ai_response('request-1', AIResponse(content=RAGGED_SPRITE_TOML))

        retry_request = _queued_requests(manager)[0]
        assert 'sprite: row widths differ (1, 2)' in str(retry_request.messages)
        assert manager.pending_ai_requests['request-1'].retry_count == 1

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'pixel rows repaired: sprite: row widths differ (1, 2); short rows',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: sprite: row widths differ (1, 2);',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response pixel rows need repair: Pixel rows need repair: sprite',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, loading the sprite with its pixel rows',
    )
    def test_bitmappy_loads_ragged_rows_after_last_retry(self):
        """Out of retries, rows that need repair load repaired instead of being thrown away."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
        )

        manager._process_ai_response('request-1', AIResponse(content=RAGGED_SPRITE_TOML))

        assert not _fake_requests(manager).items
        assert len(canvas.loaded_paths) == 1
        frame = required(_sprite(canvas).get_current_frame(), what='the current frame')
        assert frame.image.get_size() == (2, 2)
        assert _sprite(canvas).pixel_row_repairs
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'pixel rows repaired: sprite: row widths differ (1, 2); short rows',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: sprite: row widths differ (1, 2);',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response pixel rows need repair: Pixel rows need repair: sprite',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, loading the sprite with its pixel rows',
    )
    def test_ai_load_with_repairs_shows_the_notice(self):
        """After the AI manager puts the prompt back, the repair notice is still below it."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
        )

        manager._process_ai_response('request-1', AIResponse(content=RAGGED_SPRITE_TOML))

        assert _text_box(editor).text == (
            'a red ball\nRepaired the pixel rows of 1 block(s) while loading (details in the '
            'log). Saving writes the repaired rows.'
        )

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'message, skipping processing'
    )
    def test_row_check_skips_a_response_that_is_not_toml(self):
        """Content that isn't TOML has no rows to check; loading reports what's wrong with it."""
        manager = _manager_with_queues(_editor())

        assert not manager._ai_pixel_row_problems('request-1', '[sprite]\nname = = "x"\n')

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, the sprite was not loaded: Missing [colors]',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    def test_bitmappy_still_discards_other_failures(self):
        """Out of retries, any other failure is still not loaded."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
        )

        manager._process_ai_response(
            'request-1',
            AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n#.\n"""\n'),
        )

        assert canvas.loaded_paths == []
        assert 'The sprite was not loaded.' in _text_box(editor).text


class TestFailedAttemptRecords:
    """A failed AI attempt logs its request, its whole reply and its seed; seeds are seeded."""

    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_submitted_request_carries_a_seed_from_the_named_stream(self):
        """The first seed is the named stream's, so --random-seed repeats a request."""
        randomness.reset_streams(seed=21)
        manager = _manager_with_queues(_editor())

        manager.on_text_submit_event('a ball')

        request = _queued_requests(manager)[0]
        randomness.reset_streams(seed=21)
        assert request.seed == draw_request_seed()
        request_state = manager.pending_ai_requests[request.request_id]
        assert request_state.first_seed == request.seed
        assert request_state.current_seed == request.seed
        assert request_state.current_messages == request.messages

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_each_retry_sends_its_own_seed_derived_from_the_first(self):
        """A retry's seed is derived from the first seed and its attempt number."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('a ball')
        first_request = _queued_requests(manager)[0]
        bad_reply = AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n"""\n')

        manager._process_ai_response(first_request.request_id, bad_reply)

        retry_request = _queued_requests(manager)[1]
        first_seed = required(first_request.seed, what='the first request seed')
        assert retry_request.seed == retry_seed(first_seed=first_seed, attempt=1)
        assert retry_request.seed != first_request.seed
        request_state = manager.pending_ai_requests[first_request.request_id]
        assert request_state.current_seed == retry_request.seed
        assert request_state.first_seed == first_request.seed
        assert request_state.current_messages == retry_request.messages

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_the_logged_parameters_are_what_the_worker_sent(self, caplog):
        """The record's parameters equal the worker's call arguments but for the messages."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('a ball')
        request = _queued_requests(manager)[0]
        sent = ai_worker._build_ai_api_arguments(request=request, log=logging.getLogger('test'))
        sent_parameters = {name: value for name, value in sent.items() if name != 'messages'}

        manager._process_ai_response(
            request.request_id,
            AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n"""\n'),
        )

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI response validation failed')
        )
        assert f'parameters: {sent_parameters}\n' in text
        assert 'seed' in sent_parameters

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_failed_attempt_logs_the_request_the_whole_reply_and_the_seed(self, caplog):
        """The default-visible warning holds what was sent, all that came back and the seed."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('a marker_prompt_text ball')
        first_request = _queued_requests(manager)[0]
        reply = '[sprite]\nname = "x"\npixels = """\n#\n"""\n# last_line_of_the_reply\n'

        manager._process_ai_response(first_request.request_id, AIResponse(content=reply))

        (record,) = [
            logged
            for logged in caplog.records
            if logged.getMessage().startswith('AI response validation failed')
        ]
        assert record.levelno == logging.WARNING
        text = record.getMessage()
        assert f'seed: {first_request.seed}' in text
        assert 'attempt: 1 of 3' in text
        assert 'marker_prompt_text' in text
        assert text.endswith(f'reply:\n{reply}')

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_request_made_without_a_seed_gets_its_chain_seeded_at_the_first_retry(self):
        """A pending request that was not submitted here still retries with seeds."""
        manager = _manager_with_queues(_editor())
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a ball')

        manager._process_ai_response(
            'request-1', AIResponse(content='[sprite]\nname = "x"\npixels = """\n#\n"""\n')
        )

        request_state = manager.pending_ai_requests['request-1']
        assert request_state.first_seed is not None
        assert _queued_requests(manager)[0].seed == retry_seed(
            first_seed=request_state.first_seed, attempt=1
        )

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed: bad sprite'
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_reply_the_loader_refuses_logs_the_request_the_whole_reply_and_the_seed(self, caplog):
        """A reply that validates but fails to load is a failed attempt like any other."""

        class FailingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                msg = 'bad sprite'
                raise ValueError(msg)

        manager = _manager_with_queues(_editor(canvas=FailingCanvas()))
        manager.on_text_submit_event('a marker_prompt_text ball')
        request = _queued_requests(manager)[0]

        manager._load_ai_sprite(request.request_id, ANIMATED_SPRITE_TOML)

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI sprite load failed')
        )
        assert f'seed: {request.seed}' in text
        assert 'attempt: 1 of 3' in text
        assert 'marker_prompt_text' in text
        assert text.endswith(f'reply:\n{ANIMATED_SPRITE_TOML}')

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite refused by the canvas'
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_reply_the_canvas_refuses_logs_the_request_the_whole_reply_and_the_seed(self, caplog):
        """A reply the canvas turns down (after its own error) is logged with request and seed."""

        class RefusingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                return False

        manager = _manager_with_queues(_editor(canvas=RefusingCanvas()))
        manager.on_text_submit_event('a marker_prompt_text ball')
        request = _queued_requests(manager)[0]

        manager._load_ai_sprite(request.request_id, ANIMATED_SPRITE_TOML)

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI sprite refused by the canvas')
        )
        assert f'seed: {request.seed}' in text
        assert 'attempt: 1 of 3' in text
        assert 'marker_prompt_text' in text
        assert text.endswith(f'reply:\n{ANIMATED_SPRITE_TOML}')

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Request gone not found in pending requests',
    )
    def test_an_unknown_request_logs_the_failure_without_a_request_or_seed(self, caplog):
        """A failed reply of a request no longer pending says the request is not recorded."""
        manager = _manager_with_queues(_editor())

        manager._process_ai_response('gone', AIResponse(content="I'm sorry, no."))

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI response validation failed')
        )
        assert 'seed: None' in text
        assert 'attempt: unknown' in text
        assert '(not recorded)' in text
        assert "reply:\nI'm sorry, no." in text

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, the sprite was not loaded: AI returned error',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    def test_the_last_attempt_logs_its_own_seed_and_exhaustion_names_the_first(self, caplog):
        """Out of retries, the failed last attempt logs its seed; the give-up names the first."""
        manager = _manager_with_queues(_editor())
        manager.pending_ai_requests['request-1'] = AIRequestState(
            original_prompt='a red ball',
            retry_count=AI_VALIDATION_MAX_RETRIES,
            first_seed=500,
            current_seed=retry_seed(first_seed=500, attempt=AI_VALIDATION_MAX_RETRIES),
            current_messages=[{'role': 'user', 'content': 'the last request'}],
        )

        manager._process_ai_response('request-1', AIResponse(content="I'm sorry, no."))

        texts = [record.getMessage() for record in caplog.records]
        (attempt_text,) = [text for text in texts if text.startswith('AI response validation')]
        assert f'seed: {retry_seed(first_seed=500, attempt=2)}' in attempt_text
        assert 'attempt: 3 of 3' in attempt_text
        assert 'the last request' in attempt_text
        assert attempt_text.endswith("reply:\nI'm sorry, no.")
        assert any('first seed 500' in text for text in texts)

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: sprite: row widths differ (1, 2);',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response pixel rows need repair: Pixel rows need repair: sprite',
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_ragged_rows_log_the_request_the_whole_reply_and_the_seed(self, caplog):
        """A reply whose rows need repair is a failed attempt: its record has all three."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('a marker_prompt_text ball')
        request = _queued_requests(manager)[0]

        manager._process_ai_response(request.request_id, AIResponse(content=RAGGED_SPRITE_TOML))

        (record,) = [
            logged
            for logged in caplog.records
            if logged.getMessage().startswith('AI response pixel rows need repair')
        ]
        assert record.levelno == logging.WARNING
        text = record.getMessage()
        assert f'seed: {request.seed}' in text
        assert 'attempt: 1 of 3' in text
        assert 'marker_prompt_text' in text
        assert text.endswith(f'reply:\n{RAGGED_SPRITE_TOML}')

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI response content is None'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI worker reported error: Boom: 503'
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI request failed: Boom: 503'
    )
    def test_a_worker_error_logs_the_request_and_the_seed_with_no_reply(self, caplog):
        """An answer with no content (the worker's error) still logs what was asked and the seed."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('a marker_prompt_text ball')
        request = _queued_requests(manager)[0]

        manager._process_ai_response(
            request.request_id, AIResponse(content=None, error='Boom: 503')
        )

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI request failed')
        )
        assert text.startswith('AI request failed: Boom: 503\n')
        assert f'seed: {request.seed}' in text
        assert 'attempt: 1 of 3' in text
        assert 'marker_prompt_text' in text
        assert text.endswith('reply:\n(none)')

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI response content is None'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI response was empty'
    )
    def test_an_empty_answer_for_an_unknown_request_logs_that_it_is_not_recorded(self, caplog):
        """With no pending request the record says so, and the attempt is unknown, not a guess."""
        manager = _manager_with_queues(_editor())

        manager._process_ai_response('gone', AIResponse(content=None))

        text = next(
            record.getMessage()
            for record in caplog.records
            if record.getMessage().startswith('AI response was empty')
        )
        assert 'attempt: unknown' in text
        assert 'seed: None' in text
        assert '(not recorded)' in text


class TestLoadAiSprite:
    """Test AIManager._load_ai_sprite error handling."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI returned error message, cannot load sprite',
    )
    def test_ai_unavailable_message_asks_to_check_the_configuration(self):
        """The worker's 'AI features not available' answer is explained to the user."""
        editor = _editor()
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='x')

        manager._load_ai_sprite('request-1', 'AI features not available')

        assert _text_box(editor).text == (
            'AI features not available. Please check your AI configuration.'
        )
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    def test_error_message_replaces_an_empty_debug_text(self):
        """An apology with no prior text and no pending prompt is shown alone."""
        editor = _editor()

        _manager_with_queues(editor)._load_ai_sprite('gone', 'I apologize, unable to help.')

        assert _text_box(editor).text == 'I apologize, unable to help.'

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    def test_error_message_without_a_debug_text_is_only_logged(self):
        """With no debug text box, an apology only finishes the request."""
        manager = _manager_with_queues(_editor(with_debug_text=False))
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='x')

        manager._load_ai_sprite('request-1', 'I apologize, unable to help.')

        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed'
    )
    def test_load_failure_shows_the_error_prompt_and_response(self):
        """A sprite the canvas cannot load shows the error, the prompt and the AI answer."""

        class FailingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                msg = 'bad sprite'
                raise ValueError(msg)

        editor = _editor(canvas=FailingCanvas())
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a red ball')

        manager._load_ai_sprite('request-1', ANIMATED_SPRITE_TOML)

        assert _text_box(editor).text == (
            'Error loading AI sprite: bad sprite\n\n--- Original Prompt ---\na red ball'
            f'\n\n--- AI Response ---\n{ANIMATED_SPRITE_TOML}'
        )
        assert 'request-1' in manager.pending_ai_requests

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed'
    )
    def test_a_response_that_fails_to_load_keeps_its_temp_file(
        self, temporary_files_in_tmp_path, caplog
    ):
        """The refused response's file stays, and its path is logged, for inspection (#178.9)."""

        class FailingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                msg = 'bad sprite'
                raise ValueError(msg)

        manager = _manager_with_queues(_editor(canvas=FailingCanvas()))

        with caplog.at_level(logging.INFO):
            manager._load_ai_sprite('request-1', ANIMATED_SPRITE_TOML)

        (kept_file,) = temporary_files_in_tmp_path.iterdir()
        assert str(kept_file) in caplog.text

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Could not remove the AI response temp file',
    )
    def test_a_temp_file_that_cannot_be_removed_only_warns(self, mocker, caplog):
        """A failed delete of a loaded response's file is a warning, not a load failure."""
        manager = _manager_with_queues(_editor())
        mocker.patch.object(Path, 'unlink', side_effect=PermissionError('in use'))

        with caplog.at_level(logging.WARNING):
            manager._remove_temp_file('/no/such/response.toml')

        assert 'Could not remove the AI response temp file /no/such/response.toml' in caplog.text

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite', count=2
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed', count=2
    )
    def test_load_failure_without_a_prompt_or_debug_text(self):
        """Without a pending prompt the error omits it; without a text box nothing is shown."""

        class FailingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                msg = 'bad sprite'
                raise ValueError(msg)

        editor = _editor(canvas=FailingCanvas())
        _manager_with_queues(editor)._load_ai_sprite('gone', ANIMATED_SPRITE_TOML)
        assert _text_box(editor).text == (
            f'Error loading AI sprite: bad sprite\n\n--- AI Response ---\n{ANIMATED_SPRITE_TOML}'
        )

        silent_editor = _editor(canvas=FailingCanvas(), with_debug_text=False)
        _manager_with_queues(silent_editor)._load_ai_sprite('gone', ANIMATED_SPRITE_TOML)
        assert silent_editor.debug_text is None


class TestAnAnswerTheCanvasRefuses:
    """The running editor is sent an answer it can't open, while another sprite is open.

    bugs/2026-12-16-a-one-frame-sprite-lost-its-name-and-duration-on-save.md
    """

    BLANK_PIXELS = '[sprite]\nname = "x"\npixels = ""\n\n[colors."#"]\nred = 9\ngreen = 9\nblue = 9'
    BLANK_FRAME = (
        '[sprite]\nname = "x"\n\n[[animation]]\nnamespace = "a"\nframe_interval = 0.5\n'
        'loop = false\n\n[[animation.frame]]\nnamespace = "a"\nframe_index = 0\npixels = ""\n\n'
        '[colors."#"]\nred = 9\ngreen = 9\nblue = 9'
    )
    # The sprite sent: one frame that does not loop, so an answer would be noted as grown from it
    SENT = BLANK_FRAME.replace('pixels = ""', 'pixels = "#"')

    def _answer_while_another_sprite_is_open(
        self,
        *,
        answer: str,
        directory: Path,
        mocker,
        before_the_answer: Callable[[], object] | None = None,
    ) -> tuple[list[object], list[object], AIManager, str]:
        """Open two frames that say loop = false, paint, and get the answer to another sprite.

        ``before_the_answer`` runs once the editor holds the painted sprite, just before the
        answer arrives (a test plants a failure there).

        Returns:
            tuple[list[object], list[object], AIManager, str]: What the editor held before and
            after (the sprite, its saved file, the undo steps, whether a quit would ask), the
            manager, and the text box's text.

        """
        saved = directory / 'saved.toml'
        with running_editor_manager() as engine_manager:
            editor = UndoingEditor(engine_manager)
            editor.settle()
            editor.click_tab(animation='strip_1', tab_class_name='FilmTabWidget')
            canvas = editor.scene.canvas
            canvas.on_save_file_event(str(saved))
            saved.write_text(
                saved.read_text(encoding='utf-8').replace('loop = true', 'loop = false'),
                encoding='utf-8',
            )
            editor.scene.load_opened_file(saved)
            editor.discard_changes_if_asked()
            editor.settle()
            editor.paint(x=3, y=3, color=(200, 0, 0))

            def what_the_editor_holds() -> list[object]:
                canvas.on_save_file_event(str(saved))
                return [
                    canvas.animated_sprite,
                    saved.read_bytes(),
                    editor.undo_steps(),
                    editor.canvas_screen_digest(),
                ]

            before = what_the_editor_holds()
            manager = editor.scene._ai_integration
            manager.pending_ai_requests['request-1'] = AIRequestState(
                original_prompt='a red ball', last_sprite_content=self.SENT
            )
            # The answer's temp file lands here
            answers = directory / 'answers'
            answers.mkdir()
            mocker.patch.object(tempfile, 'tempdir', str(answers))
            if before_the_answer is not None:
                before_the_answer()
            # The answer's own load, as set-up: the asking is tested in test_bitmappy_replace_prompt
            with editor.scene.replacing_content():
                manager._load_ai_sprite('request-1', answer)
            editor.settle()
            return before, what_the_editor_holds(), manager, editor.scene.debug_text.text

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('answer', [BLANK_PIXELS, BLANK_FRAME], ids=['no pixels', 'no frame'])
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite refused by the canvas'
    )
    def test_the_open_sprite_saves_as_before_and_the_user_is_told(self, answer, tmp_path, mocker):
        """Nothing of the answer is taken over: not a field, not into the next request."""
        before, after, manager, shown = self._answer_while_another_sprite_is_open(
            answer=answer, directory=tmp_path, mocker=mocker
        )

        assert after == before
        assert 'loop = false' in str(after[1])
        (kept_file,) = (tmp_path / 'answers').iterdir()
        assert f'{kept_file} has no pixels to draw' in shown
        assert shown.endswith(
            f'\n\n--- Original Prompt ---\na red ball\n\n--- AI Response ---\n{answer}'
        )
        assert manager.last_conversation_history is None
        assert manager.last_successful_sprite_content is None

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite'
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'Failed to add description to TOML content',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed'
    )
    def test_an_unreadable_answer_changes_nothing_either(self, tmp_path, mocker):
        """An answer the sprite loader can't read fails before it reaches the canvas."""
        before, after, manager, shown = self._answer_while_another_sprite_is_open(
            answer=self.SENT.replace('red = 9', 'red = "nine"'), directory=tmp_path, mocker=mocker
        )

        assert after == before
        assert shown.startswith('Error loading AI sprite: ')
        assert manager.last_conversation_history is None

    @pytest.mark.draws_frames
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy', 'Error in on_load_file_event for animated sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite refused by the canvas'
    )
    def test_an_answer_whose_load_fails_late_is_not_taken_as_loaded(self, tmp_path, mocker):
        """The canvas takes the answer, then a later step fails: the error stays, nothing follows.

        The check was whether the canvas still held its sprite, so a load that failed after the
        canvas had taken the answer counted as loaded, and the prompt replaced the error
        (bugs/2026-12-16-a-refused-dropped-sprite-file-carries-on.md).
        """
        _, _, manager, shown = self._answer_while_another_sprite_is_open(
            answer=self.SENT,
            directory=tmp_path,
            mocker=mocker,
            before_the_answer=lambda: mocker.patch.object(
                AnimatedCanvasSprite, '_update_ui_components', side_effect=ValueError('planted')
            ),
        )

        (kept_file,) = (tmp_path / 'answers').iterdir()
        assert shown.startswith(f'Error loading sprite: planted ({kept_file})')
        assert manager.last_conversation_history is None
        assert manager.last_successful_sprite_content is None

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite refused by the canvas'
    )
    def test_an_editor_without_a_text_box_only_logs_it(self, caplog):
        """With nowhere to show the refusal, the answer is still not counted as loaded."""

        class RefusingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                """Keep the sprite, as the real canvas does after its own load error."""
                return False

        editor = _editor(canvas=RefusingCanvas(), with_debug_text=False)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a red ball')

        with caplog.at_level(logging.INFO):
            manager._load_ai_sprite('request-1', ANIMATED_SPRITE_TOML)

        assert 'Kept the AI response the canvas refused' in caplog.text
        assert manager.last_conversation_history is None
        assert editor.debug_text is None


class TestPrepareAiContent:
    """Test AIManager._prepare_ai_content."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'message, skipping processing'
    )
    def test_error_message_is_returned_unchanged(self):
        """An apology is not cleaned or rewritten."""
        manager = AIManager(_editor())

        assert manager._prepare_ai_content('id', 'I apologize.') == 'I apologize.'

    def test_leading_explanation_is_removed_and_description_added(self):
        """Text before the first section is dropped and the prompt becomes the description."""
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='a red ball')

        prepared = manager._prepare_ai_content('id', f'Here is your sprite:\n{STATIC_SPRITE_TOML}')

        data = tomllib.loads(prepared)
        assert data['sprite']['name'] == 'ball'
        assert data['sprite']['description'] == 'a red ball'
        assert data['sprite']['pixels'].rstrip('\n') == '#█\n█#'
        assert data['colors']['#'] == {'red': 255, 'green': 0, 'blue': 0}

    def test_without_a_pending_prompt_only_cleans(self):
        """Without an original prompt, no description is added."""
        manager = AIManager(_editor())

        prepared = manager._prepare_ai_content('id', f'Here you go:\n{STATIC_SPRITE_TOML}')

        assert prepared == STATIC_SPRITE_TOML.strip()

    def test_non_toml_training_format_adds_no_description(self, mocker):
        """The description is only added for the TOML format."""
        use_training_library(mocker, examples=[], training_format=None)
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='a red ball')

        assert manager._prepare_ai_content('id', STATIC_SPRITE_TOML) == STATIC_SPRITE_TOML.strip()

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        "Failed to add description to TOML content: 'colors.#: no blue",
    )
    def test_color_without_all_components_keeps_the_cleaned_content(self):
        """A color missing a component cannot be rewritten, so the cleaned answer is kept."""
        content = '[sprite]\nname = "x"\npixels = """\n#\n"""\n\n[colors."#"]\nred = 1\ngreen = 2\n'
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='x')

        assert manager._prepare_ai_content('id', content) == content.strip()

    def test_sprite_without_a_sprite_table_gets_one_for_the_description(self):
        """Content whose sections parse without [sprite] still gets a described sprite table."""
        content = '# [sprite]\n[colors."#"]\nred = 1\ngreen = 2\nblue = 3\n'
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='dot')

        prepared = manager._prepare_ai_content('id', content)

        assert tomllib.loads(prepared) == {
            'glitchygames': {'kind': 'sprite', 'version': CURRENT_SPRITE_FORMAT_VERSION},
            'sprite': {'description': 'dot', **DEFAULT_COLOR_KEYS},
            'colors': {
                '#': {'red': 1, 'green': 2, 'blue': 3},
                '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            },
        }


class TestTheAiPathUsesTheOneReader:
    """An AI reply is read by the engine's reader, which repairs and reports (Task 5b step 3)."""

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        "AI response repaired on load: [sprite]: 'name' was given twice; kept the last; "
        "colors.#: red was '255, 0, 0'; split into red, green and blue",
    )
    def test_a_duplicate_key_and_a_one_field_color_are_repaired_and_logged(self):
        """The written sprite is the repaired one; the log names each repair."""
        content = (
            '[sprite]\nname = "first"\nname = "ball"\npixels = """\n#\n"""\n\n'
            '[colors."#"]\nred = "255, 0, 0"\n'
        )
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='a red ball')

        data = tomllib.loads(manager._prepare_ai_content('id', content))

        assert data['sprite']['name'] == 'ball'
        assert data['colors']['#'] == {'red': 255, 'green': 0, 'blue': 0}

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: the response is not valid TOML: Expected newline',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'message, skipping processing'
    )
    def test_a_reply_that_is_not_toml_is_refused_not_guessed_at(self):
        """Nothing guesses at text that is not TOML: it fails validation, so it is not rewritten.

        In a request, that failure is what retries it, quoting the parser's error
        (``_process_ai_response``, ``build_retry_prompt``).
        """
        content = '[sprite]\nname = "x" oops\n\n[colors."#"]\nred = 1\ngreen = 2\nblue = 3\n'
        manager = AIManager(_editor())
        manager.pending_ai_requests['id'] = AIRequestState(original_prompt='x')

        assert manager._prepare_ai_content('id', content) == content


class TestConstructTomlWithPreservedFormatting:
    """Test AIManager._construct_toml_with_preserved_formatting."""

    def test_animated_sprite_round_trips(self):
        """Animation sections are written back so the TOML parses to the same data."""
        data = tomllib.loads(ANIMATED_SPRITE_TOML)

        content = AIManager(_editor())._construct_toml_with_preserved_formatting(data)

        reparsed = tomllib.loads(content)
        assert reparsed['animation'][0]['loop'] is True
        assert reparsed['animation'][0]['frame_interval'] == pytest.approx(0.5)
        assert [frame['pixels'] for frame in reparsed['animation'][0]['frame']] == [
            '#.\n.#\n',
            '.#\n#.\n',
        ]
        assert reparsed['colors'] == {
            **data['colors'],
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'The AI response was repaired: no [colors."█"]: declared the',
    )
    def test_a_version_two_response_missing_its_key_is_logged_and_written_with_it(self, caplog):
        """Liberal in what we accept: the key is declared, and the repair is in the log."""
        data = {
            'glitchygames': {'kind': 'sprite', 'version': 2},
            'sprite': {'name': 'gem', 'pixels': '█M\n'},
            'colors': {'M': {'red': 255, 'green': 0, 'blue': 255}},
        }

        with caplog.at_level(logging.WARNING):
            content = AIManager(_editor())._construct_toml_with_preserved_formatting(data)

        assert tomllib.loads(content)['colors'] == {
            'M': {'red': 255, 'green': 0, 'blue': 255},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }
        assert 'no [colors."█"]: declared the transparency key' in caplog.text

    def test_the_ais_tags_are_kept_in_their_one_spelling(self):
        """Tags the AI wrote survive the rewrite (it used to keep only name and description)."""
        data = tomllib.loads(STATIC_SPRITE_TOML)
        data['sprite']['tags'] = ['Ball ', 'TOY', 'ball']

        content = AIManager(_editor())._construct_toml_with_preserved_formatting(data)

        assert tomllib.loads(content)['sprite']['tags'] == ['ball', 'toy']

    def test_an_untagged_sprite_is_written_without_tags(self):
        """No tags from the AI, no tags line."""
        content = AIManager(_editor())._construct_toml_with_preserved_formatting(
            tomllib.loads(STATIC_SPRITE_TOML)
        )

        assert 'tags' not in tomllib.loads(content)['sprite']

    def test_rewriting_twice_adds_no_blank_lines_to_pixel_blocks(self):
        """A rewrite of a rewrite keeps every pixel block unchanged (BUGS.md #110 item 7)."""
        manager = AIManager(_editor())
        static_data = tomllib.loads(STATIC_SPRITE_TOML)
        animated_data = tomllib.loads(ANIMATED_SPRITE_TOML)

        static_once = manager._construct_toml_with_preserved_formatting(static_data)
        static_twice = manager._construct_toml_with_preserved_formatting(
            tomllib.loads(static_once),
        )
        animated_once = manager._construct_toml_with_preserved_formatting(animated_data)
        animated_twice = manager._construct_toml_with_preserved_formatting(
            tomllib.loads(animated_once),
        )

        assert static_twice == static_once
        assert tomllib.loads(static_twice)['sprite']['pixels'] == '#█\n█#\n'
        assert animated_twice == animated_once

    def test_sprite_without_name_or_pixels_writes_only_what_it_has(self):
        """Only the sprite fields present are written."""
        content = AIManager(_editor())._construct_toml_with_preserved_formatting(
            {'sprite': {}},
        )

        # The engine writer's layout: the table with the two color keys every file declares,
        # then the key's own entry
        assert content == (
            sprite_header_text()
            + '[sprite]\ncolor_budget = "Modern"\ncolor_palette = "32-bit RGBA"\n\n'
            + '[colors]\n[colors."█"]\nred = 255\ngreen = 0\nblue = 255\nalpha = 0\n\n'
        )

    def test_ai_rewrite_accepts_a_non_string_name(self):
        """An AI that writes name = 5 still gets a rewrite, as it did before escaping."""
        content = AIManager(_editor())._construct_toml_with_preserved_formatting(
            {'sprite': {'name': 5}},
        )

        assert tomllib.loads(content)['sprite']['name'] == '5'

    def test_ai_rewrite_keeps_alpha(self):
        """A color's alpha is written back, so a see-through color stays see-through."""
        data = tomllib.loads(STATIC_SPRITE_TOML)
        first_glyph = next(iter(data['colors']))
        data['colors'][first_glyph]['alpha'] = 128

        content = AIManager(_editor())._construct_toml_with_preserved_formatting(data)

        assert tomllib.loads(content)['colors'][first_glyph]['alpha'] == 128

    def test_ai_rewrite_escapes_name_description_and_rows(self):
        """Text and rows with TOML's own characters parse back to the same values."""
        data = {
            'sprite': {
                'name': 'a "quoted" \\ name',
                'description': 'draw """ a \\ thing',
                'pixels': 'b\\\nbb\n',
            },
            'animation': [
                {
                    'namespace': 'walk',
                    'frame_interval': 0.5,
                    'loop': True,
                    'frame': [{'frame_index': 0, 'pixels': '"b\nb\\\n'}],
                }
            ],
            'colors': {
                '\\': {'red': 1, 'green': 2, 'blue': 3},
                '"': {'red': 4, 'green': 5, 'blue': 6},
                'b': {'red': 7, 'green': 8, 'blue': 9},
            },
        }

        content = AIManager(_editor())._construct_toml_with_preserved_formatting(data)

        reparsed = tomllib.loads(content)
        assert reparsed['sprite'] == {**data['sprite'], **DEFAULT_COLOR_KEYS}
        assert reparsed['animation'][0]['frame'][0]['pixels'] == '"b\nb\\\n'
        assert reparsed['colors'] == {
            **data['colors'],
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }


class TestTemporaryFilesAndStaticLoad:
    """Test temp file creation and the static sprite load path."""

    def test_temp_file_uses_the_training_format_extension(self, temporary_files_in_tmp_path):
        """The temp file is named after the training format and holds the content."""
        temp_path = Path(AIManager(_editor())._create_temp_file_from_content('abc'))

        assert temp_path.parent == temporary_files_in_tmp_path
        assert temp_path.suffix == '.toml'
        assert temp_path.read_text(encoding='utf-8') == 'abc'

    def test_temp_file_defaults_to_toml_without_a_format(self, mocker):
        """With no detected training format the extension is .toml."""
        use_training_library(mocker, examples=[], training_format=None)

        temp_path = AIManager(_editor())._create_temp_file_from_content('abc')

        assert temp_path.endswith('.toml')

    def test_static_load_redraws_the_canvas_and_marks_sprites_dirty(self, tmp_path):
        """Loading a static sprite redraws the canvas and dirties every scene sprite."""
        canvas = FakeCanvas()
        other_sprite = pygame.sprite.DirtySprite()
        other_sprite.dirty = 0
        editor = _editor(canvas=canvas)
        editor.all_sprites = [other_sprite]
        sprite_path = _write_sprite(tmp_path=tmp_path, name='s.toml', content=STATIC_SPRITE_TOML)

        AIManager(editor)._load_static_ai_sprite(sprite_path)

        assert canvas.loaded_paths == [sprite_path]
        assert canvas.dirty == 1
        assert canvas.redraw_count == 1
        assert other_sprite.dirty == 1

    def test_static_load_without_a_resulting_sprite_still_redraws(self, tmp_path):
        """A canvas whose load leaves no sprite is still redrawn."""

        class NoSpriteCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                self.loaded_paths.append(event if isinstance(event, str) else str(event.text))
                return True

        canvas = NoSpriteCanvas()
        editor = _editor(canvas=canvas)

        AIManager(editor)._load_static_ai_sprite('x.toml')

        assert canvas.redraw_count == 1

    def test_detected_static_file_loads_through_the_canvas(self, tmp_path):
        """SpriteFactory turns a static file into a one-animation sprite, loaded as animated."""
        canvas = FakeCanvas()
        sprite_path = _write_sprite(tmp_path=tmp_path, name='s.toml', content=STATIC_SPRITE_TOML)

        AIManager(_editor(canvas=canvas))._detect_and_load_ai_sprite(sprite_path)

        assert canvas.loaded_paths == [sprite_path]
        assert canvas.redraw_count == 0

    def test_detected_file_without_frames_loads_as_static(self, tmp_path):
        """An animation with no frames leaves no animations, so it takes the static load path."""
        canvas = FakeCanvas()
        sprite_path = _write_sprite(
            tmp_path=tmp_path,
            name='frameless.toml',
            content='[sprite]\nname = "frameless"\n\n[[animation]]\nnamespace = "idle"\n',
        )

        AIManager(_editor(canvas=canvas))._detect_and_load_ai_sprite(sprite_path)

        assert canvas.loaded_paths == [sprite_path]
        assert canvas.redraw_count == 1


# ---------------------------------------------------------------------------
# Current frame and strip context
# ---------------------------------------------------------------------------


class TestCheckCurrentFrameHasContent:
    """Test AIManager._check_current_frame_has_content."""

    @pytest.mark.parametrize(
        ('pixels', 'has_content'),
        [
            ([], False),
            ([TRANSPARENCY_KEY_COLOR] * 4, False),
            ([TRANSPARENCY_KEY_COLOR, (10, 20, 30, 0)], False),
            ([TRANSPARENCY_KEY_COLOR, (255, 0, 255, 255)], True),
            ([(255, 0, 255)] * 3, True),
            ([TRANSPARENCY_KEY_COLOR, (255, 0, 255, 1)], True),
            ([TRANSPARENCY_KEY_COLOR, (0, 0, 0)], True),
            ([(1, 2, 3)] * 8, True),
            ([(5,)], True),
        ],
        ids=[
            'empty',
            'only the key',
            'only alpha 0',
            'opaque magenta',
            'RGB magenta',
            'nearly transparent magenta',
            'black',
            'a color',
            'one channel',
        ],
    )
    def test_any_visible_pixel_is_content(self, pixels, has_content):
        """A frame has content when any pixel is visible: only alpha 0 hides (format version 2).

        Opaque magenta is a color since version 2, so a frame of it has content.
        """
        manager = AIManager(_editor(canvas=FakeCanvas(pixels=pixels)))

        assert manager._check_current_frame_has_content() is has_content

    def test_without_a_canvas_there_is_no_content(self):
        """No canvas means no content."""
        assert AIManager(_editor())._check_current_frame_has_content() is False


class TestSaveCurrentFrameToTempToml:
    """Test AIManager._save_current_frame_to_temp_toml."""

    def test_frame_is_written_as_a_sprite(self, temporary_files_in_tmp_path):
        """The frame becomes a static sprite TOML in the temp directory."""
        canvas = FakeCanvas(pixels=[(0, 0, 0), (9, 9, 9), (9, 9, 9), (0, 0, 0)])

        temp_path = AIManager(_editor(canvas=canvas))._save_current_frame_to_temp_toml()

        assert temp_path is not None
        assert Path(temp_path).parent == temporary_files_in_tmp_path
        data = tomllib.loads(Path(temp_path).read_text(encoding='utf-8'))
        assert data['sprite'] == {
            'name': 'current_frame',
            **DEFAULT_COLOR_KEYS,
            'pixels': '.a\na.\n',
        }

    def test_without_a_canvas_nothing_is_saved(self):
        """No canvas, no file."""
        assert AIManager(_editor())._save_current_frame_to_temp_toml() is None

    def test_empty_frame_is_not_saved(self):
        """A canvas without pixels saves nothing."""
        manager = AIManager(_editor(canvas=FakeCanvas()))

        assert manager._save_current_frame_to_temp_toml() is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error saving frame to temp TOML'
    )
    def test_unwritable_temp_directory_saves_nothing(self, mocker, tmp_path):
        """A temp directory that does not exist makes the save fail quietly."""
        mocker.patch.object(tempfile, 'tempdir', str(tmp_path / 'missing'))
        manager = AIManager(_editor(canvas=FakeCanvas(pixels=[(0, 0, 0)] * 4)))

        assert manager._save_current_frame_to_temp_toml() is None


class TestSaveCurrentStripToTempToml:
    """Test AIManager._save_current_strip_to_temp_toml."""

    def test_current_animation_is_saved_alone(self, tmp_path):
        """The strip file holds only the canvas's current animation."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)

        temp_path = AIManager(_editor(canvas=canvas))._save_current_strip_to_temp_toml()

        assert temp_path is not None
        data = tomllib.loads(Path(temp_path).read_text(encoding='utf-8'))
        assert data['sprite']['name'] == 'current_strip_blink'
        assert [animation['namespace'] for animation in data['animation']] == ['blink']
        assert len(data['animation'][0]['frame']) == 2

    def test_without_a_canvas_nothing_is_saved(self):
        """No canvas, no strip."""
        assert AIManager(_editor())._save_current_strip_to_temp_toml() is None

    def test_without_a_sprite_nothing_is_saved(self):
        """A canvas with no sprite has no strip."""
        manager = AIManager(_editor(canvas=FakeCanvas()))

        assert manager._save_current_strip_to_temp_toml() is None

    def test_unknown_current_animation_is_not_saved(self, tmp_path):
        """A current animation the sprite does not have saves nothing."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)
        canvas.current_animation = 'missing'

        assert AIManager(_editor(canvas=canvas))._save_current_strip_to_temp_toml() is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error saving strip to temp TOML'
    )
    def test_unwritable_temp_directory_saves_nothing(self, mocker, tmp_path):
        """A temp directory that does not exist makes the save fail quietly."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)
        mocker.patch.object(tempfile, 'tempdir', str(tmp_path / 'missing'))

        assert AIManager(_editor(canvas=canvas))._save_current_strip_to_temp_toml() is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error saving strip to temp TOML'
    )
    def test_save_failure_leaves_no_temporary_file(
        self,
        mocker,
        tmp_path,
        temporary_files_in_tmp_path,
    ):
        """A strip that cannot be saved gives no path and leaves no temporary file behind."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=ANIMATED_SPRITE_TOML)
        mocker.patch.object(AnimatedSprite, 'save', side_effect=OSError('disk full'))

        assert AIManager(_editor(canvas=canvas))._save_current_strip_to_temp_toml() is None
        assert list(temporary_files_in_tmp_path.iterdir()) == []


class TestGenerateFrameTomlContent:
    """Test AIManager._generate_frame_toml_content."""

    def test_many_colors_are_quantized_to_single_char_glyphs(self):
        """More than 64 colors are reduced so every glyph is one of the first 64."""
        pixels = [(index * 3, 0, 0) for index in range(80)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=80, pixels_tall=1)

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(
            pixels,
            force_single_char_glyphs=True,
        )

        data = tomllib.loads(content)
        assert len(data['colors']) <= 64
        assert set(data['sprite']['pixels'].strip()) <= set(SPRITE_GLYPHS[:64])

    def test_the_frame_is_written_as_a_current_sprite_file(self):
        """The training example starts with the format header and loads as a sprite."""
        pixels = [(0, 0, 0), (255, 0, 0)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=2, pixels_tall=1)

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(pixels)

        assert content.startswith(sprite_header_text() + '[sprite]\n')
        assert tomllib.loads(content)['glitchygames'] == {
            'kind': 'sprite',
            'version': CURRENT_SPRITE_FORMAT_VERSION,
        }

    def test_the_key_defines_the_transparent_glyph(self):
        """A frame with the key defines the transparency glyph as the key, magenta at alpha 0."""
        pixels = [TRANSPARENCY_KEY_COLOR, (0, 0, 0)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=2, pixels_tall=1)

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(pixels)

        colors = tomllib.loads(content)['colors']
        assert colors[TRANSPARENT_GLYPH] == {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0}

    def test_the_frame_text_is_the_engine_writers_text(self):
        """The frame is the engine writer's text: its loaded sprite writes it back unchanged."""
        pixels = [TRANSPARENCY_KEY_COLOR, (0, 0, 0), (255, 0, 0), (255, 0, 0)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=2, pixels_tall=2)

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(pixels)

        assert content == sprite_to_text(sprite=sprite_from_text(text=content, source_name='frame'))

    def test_a_glyph_two_colors_share_is_defined_once_with_the_first(self, mocker):
        """Past the glyph limit two colors can share a glyph: it is defined once (BUGS.md #171)."""
        pixels = [(0, 0, 0), (1, 1, 1)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=2, pixels_tall=1)
        mocker.patch(
            'bitmappy.toml_processing.build_color_to_glyph_mapping',
            return_value={(0, 0, 0, 255): 'a', (1, 1, 1, 255): 'a'},
        )

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(pixels)

        assert tomllib.loads(content)['colors'] == {
            'a': {'red': 0, 'green': 0, 'blue': 0},
            '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
        }

    def test_only_alpha_zero_becomes_the_key_and_every_other_pixel_keeps_its_color(self):
        """Opaque magenta stays visible, any alpha-0 pixel is the key, partial alpha is kept.

        Sprite format version 2: only alpha 0 hides. The frame writer used to key colors by red,
        green and blue alone, so opaque magenta became the key, an alpha-0 black pixel became
        opaque black and a half-transparent pixel became opaque.
        """
        pixels = [(255, 0, 255, 255), (0, 0, 0, 0), TRANSPARENCY_KEY_COLOR, (10, 200, 10, 128)]
        canvas = FakeCanvas(pixels=pixels, pixels_across=4, pixels_tall=1)

        content = AIManager(_editor(canvas=canvas))._generate_frame_toml_content(pixels)

        document = tomllib.loads(content)
        colors = {
            glyph: (color['red'], color['green'], color['blue'], color.get('alpha', 255))
            for glyph, color in document['colors'].items()
        }
        assert [colors[glyph] for glyph in document['sprite']['pixels'].strip()] == [
            (255, 0, 255, 255),
            TRANSPARENCY_KEY_COLOR,
            TRANSPARENCY_KEY_COLOR,
            (10, 200, 10, 128),
        ]
        assert document['sprite']['pixels'].strip()[1:3] == '██'

    def test_no_canvas_is_refused(self):
        """Without a canvas to size the frame by, no TOML is generated: it is an error."""
        manager = AIManager(_editor())

        with pytest.raises(MissingValueError, match='the canvas to size the frame by is missing'):
            manager._generate_frame_toml_content([(0, 0, 0)])


class TestLoadTempTomlAsExample:
    """Test AIManager._load_temp_toml_as_example."""

    def test_example_keeps_pixel_newlines_and_removes_the_file(self, tmp_path):
        """The example has the sprite's name, tags, raw pixel rows and colors; the file goes."""
        sprite_path = _write_sprite(tmp_path=tmp_path, name='e.toml', content=STATIC_SPRITE_TOML)

        example = AIManager(_editor())._load_temp_toml_as_example(sprite_path)

        assert example == {
            'name': 'ball',
            'tags': [],
            'sprite_type': 'static',
            'pixels': '#.\n.#',
            'colors': {
                '#': {'red': 255, 'green': 0, 'blue': 0},
                '.': {'red': 255, 'green': 0, 'blue': 255},
            },
        }
        assert not Path(sprite_path).exists()

    def test_animated_example_carries_every_frame(self, tmp_path):
        """An animated strip's example holds every frame, not only the first one.

        It used to extract only the first pixels block and label the strip static.
        """
        sprite_path = _write_sprite(
            tmp_path=tmp_path, name='strip.toml', content=ANIMATED_SPRITE_TOML
        )

        example = AIManager(_editor())._load_temp_toml_as_example(sprite_path)

        assert example is not None
        assert example['name'] == 'blinker'
        assert example['sprite_type'] == 'animated'
        assert example['raw_content'] == ANIMATED_SPRITE_TOML
        [animation] = example['animations']
        assert animation['namespace'] == 'blink'
        assert [frame['pixels'] for frame in animation['frame']] == ['#.\n.#', '.#\n#.']
        assert example['pixels'] == '#.\n.#\n\n.#\n#.'
        assert set(example['colors']) == {'#', '.'}
        assert not Path(sprite_path).exists()

    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'Failed to clean up temp file'
    )
    def test_file_that_cannot_be_removed_still_gives_an_example(self, mocker, tmp_path):
        """Failing to delete the temp file does not lose the example."""
        sprite_path = _write_sprite(tmp_path=tmp_path, name='e.toml', content=STATIC_SPRITE_TOML)
        mocker.patch.object(Path, 'unlink', side_effect=OSError('busy'))

        example = AIManager(_editor())._load_temp_toml_as_example(sprite_path)

        assert example is not None
        assert example['name'] == 'ball'

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error loading temp TOML as example'
    )
    def test_invalid_toml_gives_no_example(self, tmp_path):
        """A file that is not TOML yields no example."""
        sprite_path = _write_sprite(tmp_path=tmp_path, name='bad.toml', content='[sprite\n')

        assert AIManager(_editor())._load_temp_toml_as_example(sprite_path) is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error loading temp TOML as example'
    )
    def test_unreadable_example_file_is_still_removed(self, tmp_path):
        """A temporary file that is not TOML is removed too (it used to be left behind)."""
        sprite_path = _write_sprite(tmp_path=tmp_path, name='bad.toml', content='[sprite\n')

        AIManager(_editor())._load_temp_toml_as_example(sprite_path)

        assert not Path(sprite_path).exists()

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error loading temp TOML as example'
    )
    def test_missing_example_file_gives_no_example(self, tmp_path):
        """A file that is already gone yields no example and no cleanup error."""
        missing_path = str(tmp_path / 'missing.toml')

        assert AIManager(_editor())._load_temp_toml_as_example(missing_path) is None


class TestSmallHelpers:
    """Tests for the manager's small helpers."""

    def test_glyph_for_color_is_stable_and_single_char(self):
        """A color always gets the same glyph from the first 64."""
        manager = AIManager(_editor())

        glyph = manager._get_glyph_for_color((1, 2, 3))

        assert glyph == manager._get_glyph_for_color((1, 2, 3))
        assert glyph in SPRITE_GLYPHS[:64]

    def test_colors_that_hashed_to_one_slot_get_distinct_glyphs(self):
        """(2, 0, 0) and (14, 0, 0) shared a glyph under ``hash(color) % 64``: now they differ."""
        manager = AIManager(_editor())

        first = manager._get_glyph_for_color((2, 0, 0))
        second = manager._get_glyph_for_color((14, 0, 0))

        assert first != second
        assert manager._get_glyph_for_color((2, 0, 0)) == first

    def test_every_color_gets_its_own_glyph_in_first_seen_order(self):
        """65 colors get 65 distinct glyphs, the core glyphs first, in the order first asked."""
        manager = AIManager(_editor())

        glyphs = [manager._get_glyph_for_color((red, 0, 0)) for red in range(65)]

        assert len(set(glyphs)) == 65
        assert ''.join(glyphs)[:64] == CORE_SPRITE_GLYPHS

    def test_more_colors_than_the_glyph_list_raises(self):
        """Past the glyph list the shared generator's refusal is raised, not wrapped."""
        manager = AIManager(_editor())
        for red in range(len(sprite_glyphs())):
            manager._get_glyph_for_color((red, 0, 0))

        with pytest.raises(SpriteGlyphLimitError, match='glyph list holds'):
            manager._get_glyph_for_color((len(sprite_glyphs()), 0, 0))

    def test_debug_text_change_becomes_the_sprite_description(self, tmp_path):
        """Editing the prompt text updates the loaded sprite's description."""
        canvas = _canvas_with_sprite(tmp_path=tmp_path, content=STATIC_SPRITE_TOML)

        AIManager(_editor(canvas=canvas))._on_debug_text_change('a shiny ball')

        assert _sprite(canvas).description == 'a shiny ball'

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI returned error message instead of sprite content',
    )
    def test_clean_ai_response_keeps_the_unavailable_message(self):
        """The unavailable message is passed through for upstream handling."""
        manager = AIManager(_editor())

        assert manager._clean_ai_response('AI features not available.') == (
            'AI features not available.'
        )

    def test_clean_ai_response_strips_markdown_fences(self):
        """A fenced answer is reduced to its TOML."""
        manager = AIManager(_editor())

        assert manager._clean_ai_response(f'```toml\n{STATIC_SPRITE_TOML}```') == (
            STATIC_SPRITE_TOML.strip()
        )

    def test_clean_ai_response_that_cleans_to_nothing_keeps_the_original(self):
        """When cleaning leaves nothing, the original answer is kept."""
        manager = AIManager(_editor())

        assert manager._clean_ai_response('```\n```') == '```\n```'


@pytest.mark.usefixtures('live_run_with_the_ai_on')
class TestWithoutDebugText:
    """Every path works on an editor that has no debug text box."""

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error submitting AI request'
    )
    def test_submission_and_its_failure_need_no_debug_text(self):
        """Requests are queued, and failures handled, without a debug text box."""
        editor = _editor(with_debug_text=False)
        manager = _manager_with_queues(editor)

        manager.on_text_submit_event('a ball')
        _fake_requests(manager).put_error = OSError('queue full')
        manager.on_text_submit_event('a tree')

        assert len(_fake_requests(manager).items) == 1
        assert len(manager.pending_ai_requests) == 1
        assert editor.debug_text is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI process is not alive'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI request queue is not available'
    )
    def test_unavailable_worker_needs_no_debug_text(self):
        """No queue or a dead worker is only logged."""
        editor = _editor(with_debug_text=False)
        AIManager(editor).on_text_submit_event('a ball')
        manager = _manager_with_queues(editor)
        manager.ai_process = FakeProcess()

        manager.on_text_submit_event('a ball')

        assert not _fake_requests(manager).items
        assert editor.debug_text is None

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'AI response content is None, cannot save sprite',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI returned error message, cannot load sprite',
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI response was empty'
    )
    def test_empty_and_unavailable_responses_need_no_debug_text(self):
        """Empty and 'not available' answers finish their requests silently."""
        manager = _manager_with_queues(_editor(with_debug_text=False))
        manager.pending_ai_requests['empty'] = AIRequestState(original_prompt='x')
        manager.pending_ai_requests['unavailable'] = AIRequestState(original_prompt='y')

        manager._process_ai_response('empty', AIResponse(content=None))
        manager._load_ai_sprite('unavailable', 'AI features not available')

        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR',
        'game.tools.bitmappy.ai_integration',
        'Max retries (2) reached, the sprite was not loaded: AI returned error',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: AI returned error message instead of',
        count=3,
    )
    def test_retries_need_no_debug_text(self):
        """An invalid answer is retried, and finally given up on, without a text box."""
        manager = _manager_with_queues(_editor(with_debug_text=False))
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='x')

        for _ in range(AI_VALIDATION_MAX_RETRIES + 1):
            manager._process_ai_response('request-1', AIResponse(content='I apologize.'))

        assert len(_fake_requests(manager).items) == AI_VALIDATION_MAX_RETRIES
        assert manager.pending_ai_requests == {}

    def test_successful_load_needs_no_debug_text(self):
        """A valid answer loads into the canvas without a text box."""
        canvas = FakeCanvas()
        manager = _manager_with_queues(_editor(canvas=canvas, with_debug_text=False))
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')

        manager._process_ai_response('request-1', AIResponse(content=STATIC_SPRITE_TOML))

        assert len(canvas.loaded_paths) == 1
        assert manager.pending_ai_requests == {}


class TestRemainingBranches:
    """Smaller branches of the response and cleanup paths."""

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Failed to load AI sprite'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI sprite load failed'
    )
    def test_valid_response_that_fails_to_load_finishes_the_request(self):
        """A valid answer the canvas rejects is still removed from the pending requests."""

        class FailingCanvas(FakeCanvas):
            def on_load_file_event(
                self, event: HashableEvent | str, *, counts_as_saved: bool = True
            ) -> bool:
                msg = 'cannot read'
                raise OSError(msg)

        editor = _editor(canvas=FailingCanvas())
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')

        manager._process_ai_response('request-1', AIResponse(content=STATIC_SPRITE_TOML))

        assert _text_box(editor).text.startswith('Error loading AI sprite: cannot read')
        assert manager.pending_ai_requests == {}

    def test_first_turn_starts_the_conversation_history(self):
        """A request with no earlier history starts one with its own turn."""
        manager = AIManager(_editor())
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')

        manager._update_conversation_history('request-1', 'ball', '[sprite]')

        assert manager.last_conversation_history == [
            {'role': 'user', 'content': 'ball'},
            {'role': 'assistant', 'content': '[sprite]'},
        ]

    def test_conversation_history_ignores_unknown_requests(self):
        """A request that is not pending leaves the history alone."""
        manager = AIManager(_editor())

        manager._update_conversation_history('gone', 'ball', '[sprite]')

        assert manager.last_conversation_history is None

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'Error loading temp TOML as example'
    )
    def test_strip_that_cannot_be_read_sends_only_the_frame(self, mocker):
        """When the strip file cannot be read back, the frame is the only example."""
        manager = AIManager(_editor(canvas=FakeCanvas(pixels=[(0, 0, 0)] * 4)))
        mocker.patch.object(
            manager,
            '_save_current_strip_to_temp_toml',
            return_value='/nonexistent/strip.toml',
        )

        examples = manager._gather_training_examples_from_frame('x')

        assert [example['name'] for example in examples] == ['selected_frame']

    def test_colors_only_data_writes_only_colors(self):
        """Data with no sprite or animation writes just the color tables."""
        content = AIManager(_editor())._construct_toml_with_preserved_formatting(
            {'colors': {'#': {'red': 1, 'green': 2, 'blue': 3}}},
        )

        assert tomllib.loads(content) == {
            'glitchygames': {'kind': 'sprite', 'version': CURRENT_SPRITE_FORMAT_VERSION},
            'colors': {
                '#': {'red': 1, 'green': 2, 'blue': 3},
                '█': {'red': 255, 'green': 0, 'blue': 255, 'alpha': 0},
            },
        }

    def test_cleanup_without_a_worker_does_nothing(self):
        """Cleaning up a manager that never started is safe."""
        manager = AIManager(_editor())

        manager.cleanup()
        manager.cleanup()

        assert (manager.ai_process, manager.ai_request_queue, manager.ai_response_queue) == (
            None,
            None,
            None,
        )


def off_message(*, reason: str) -> str:
    """Return what a request shows while the AI is off.

    Returns:
        The message.

    """
    return f'Lucid Circuit is off: {reason}'


def replay_arguments(*extra: str) -> tuple[str, ...]:
    """Return the arguments of a replay of the bundled demo.

    Returns:
        The arguments.

    """
    return ('--replay-trace', str(BITMAPPY_DEMO_PATH), *extra)


OFF_RUNS = [
    pytest.param(('--no-lucid-circuit',), OFF_ON_THE_COMMAND_LINE_REASON, id='command-line'),
    pytest.param(('--lucid-circuit', '--headless'), HEADLESS_REASON, id='headless'),
    pytest.param(replay_arguments('--lucid-circuit'), REPLAY_REASON, id='watched-replay'),
    pytest.param(replay_arguments('--headless'), REPLAY_REASON, id='headless-replay'),
    # One reason in every replay, so what a replayed request shows never depends on the machine
    pytest.param(replay_arguments('--no-lucid-circuit'), REPLAY_REASON, id='off-in-a-replay'),
]


def assert_the_ai_is_off(*, reason: str) -> None:
    """Check that a manager starts nothing, says why at a request, and cleans up safely."""
    editor = _editor()
    manager = AIManager(editor)

    manager.setup()

    assert ai_off_reason() == reason
    assert (manager.ai_process, manager.ai_request_queue, manager.ai_response_queue) == (
        None,
        None,
        None,
    )
    assert manager not in ai_manager_module._RUNNING_AI_MANAGERS
    manager.check_responses()
    manager.on_text_submit_event('a ball')
    assert _text_box(editor).text == off_message(reason=reason)
    assert manager.pending_ai_requests == {}
    manager.cleanup()
    manager.cleanup()


class TestLucidCircuit:
    """Bitmappy's AI follows Lucid Circuit's flag, and stays off with --headless and in a replay."""

    @pytest.mark.parametrize(('arguments', 'reason'), OFF_RUNS)
    def test_a_run_it_is_off_in_starts_nothing_and_says_why(
        self, fake_process_class, arguments, reason
    ):
        make_engine(*arguments)

        assert_the_ai_is_off(reason=reason)

    def test_a_browser_starts_nothing_and_says_why(self, mocker, fake_process_class):
        # Only the flags' module sees a page, as their availability asks it
        mocker.patch.object(
            feature_flags,
            'browser_platform',
            mocker.Mock(in_browser=mocker.Mock(return_value=True)),
        )
        make_engine('--lucid-circuit')

        assert_the_ai_is_off(reason=BROWSER_REASON)

    def test_with_no_engine_nothing_starts_though_the_flag_is_on(self, fake_process_class):
        """Ruling C: there is no run to ask, so it fails closed."""
        feature_flags.take_flag_options(options={'lucid_circuit': True})
        assert feature_flags.flag_state(name='lucid-circuit').value

        assert_the_ai_is_off(reason=NO_ENGINE_REASON)

    @pytest.mark.parametrize('arguments', [(), ('--lucid-circuit',)])
    def test_a_live_run_starts_the_worker(self, fake_process_class, arguments):
        """It is on by default; asking for it changes nothing."""
        make_engine(*arguments)
        manager = AIManager(_editor())

        manager.setup()

        assert ai_off_reason() is None
        assert isinstance(manager.ai_process, FakeProcess)
        assert _fake_process(manager).started
        manager.cleanup()

    def test_a_request_the_ai_is_off_for_needs_no_debug_text(self):
        """A worker's queues are there, so only the gate keeps the request out of them."""
        editor = _editor(with_debug_text=False)
        make_engine('--no-lucid-circuit')
        manager = _manager_with_queues(editor)

        manager.on_text_submit_event('a ball')

        assert editor.debug_text is None
        assert not _fake_requests(manager).items
        assert manager.pending_ai_requests == {}

    def test_the_log_says_why_at_setup_and_at_a_request(self, caplog):
        make_engine('--no-lucid-circuit')
        manager = AIManager(_editor())
        message = off_message(reason=OFF_ON_THE_COMMAND_LINE_REASON)
        # The engine's own link said it too, as the engine was made
        caplog.clear()

        with caplog.at_level(logging.INFO, logger=ai_link.LOG.name):
            manager.setup()
            assert caplog.messages.count(message) == 1
            manager.on_text_submit_event('a ball')

        assert caplog.messages.count(message) == 2

    def test_a_request_asks_again(self, live_run_with_the_ai_on):
        """A worker started by an allowed run takes no request once a later run turns it off."""
        manager = _manager_with_queues(_editor())
        manager.on_text_submit_event('allowed')
        assert len(_fake_requests(manager).items) == 1

        make_engine('--no-lucid-circuit')
        manager.on_text_submit_event('refused')

        assert len(_fake_requests(manager).items) == 1
        text_box = required(manager.editor.debug_text, what='the text box')
        assert text_box.text == off_message(reason=OFF_ON_THE_COMMAND_LINE_REASON)

    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response validation failed: Missing [colors] section',
    )
    @pytest.mark.parametrize('with_debug_text', [True, False])
    def test_a_refused_retry_drops_an_answer_that_cannot_load(
        self, live_run_with_the_ai_on, with_debug_text, caplog
    ):
        """In a later run the AI is off in: the reason, the answer, and the prompt below them."""
        editor = _editor(with_debug_text=with_debug_text)
        manager = _manager_with_queues(editor)
        manager.on_text_submit_event('a ball')
        (request,) = _queued_requests(manager)
        _fake_requests(manager).items.clear()
        make_engine('--no-lucid-circuit')
        caplog.clear()
        content = '[sprite]\nname = "x"\npixels = """\n#\n"""\n'

        with caplog.at_level(logging.INFO, logger=ai_link.LOG.name):
            manager._process_ai_response(request.request_id, AIResponse(content=content))

        message = off_message(reason=OFF_ON_THE_COMMAND_LINE_REASON)
        assert not _fake_requests(manager).items
        assert manager.pending_ai_requests == {}
        assert caplog.messages.count(message) == 1
        assert (editor.debug_text is not None) is with_debug_text
        if with_debug_text:
            assert _text_box(editor).text == (
                f'{message}\n\n{content}\n\n--- Original Prompt ---\na ball'
            )

    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'pixel rows repaired: sprite: row widths differ (1, 2); short rows',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.sprites.animated',
        'the response: pixel rows repaired: sprite: row widths differ (1, 2);',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'AI response pixel rows need repair: Pixel rows need repair: sprite',
    )
    @pytest.mark.expected_log(
        'WARNING',
        'game.tools.bitmappy.ai_integration',
        'No retry, loading the sprite with its pixel rows repaired',
    )
    def test_a_refused_retry_still_loads_ragged_rows_repaired(
        self, live_run_with_the_ai_on, caplog
    ):
        """The last answer there will be is loaded, not thrown away (the owner, 2026-10-30)."""
        canvas = FakeCanvas()
        editor = _editor(canvas=canvas)
        manager = _manager_with_queues(editor)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='a ball')
        make_engine('--no-lucid-circuit')
        caplog.clear()

        with caplog.at_level(logging.INFO, logger=ai_link.LOG.name):
            manager._process_ai_response('request-1', AIResponse(content=RAGGED_SPRITE_TOML))

        message = off_message(reason=OFF_ON_THE_COMMAND_LINE_REASON)
        assert not _fake_requests(manager).items
        assert len(canvas.loaded_paths) == 1
        assert _sprite(canvas).pixel_row_repairs
        assert manager.pending_ai_requests == {}
        assert caplog.messages.count(message) == 1
        assert 'Max retries' not in caplog.text
        assert _text_box(editor).text == (
            'a ball\nRepaired the pixel rows of 1 block(s) while loading (details in the log). '
            'Saving writes the repaired rows.'
        )

    def test_in_game_playback_is_a_replay_until_it_ends(
        self, fake_process_class, live_run_with_the_ai_on
    ):
        """A scene rebuilt from a recording inside a live run starts nothing and asks nothing."""
        engine = live_run_with_the_ai_on
        push_scoped_sources(
            sources=engine.build_live_sources(
                random_seed=engine.random_seed, captures_scene_starts=False
            )
        )
        try:
            assert_the_ai_is_off(reason=REPLAY_REASON)
        finally:
            pop_scoped_sources()

        assert ai_off_reason() is None

    def test_another_contexts_run_changes_nothing_here(self, live_run_with_the_ai_on):
        """No engine there is off there; an engine with it off there leaves this one on."""
        other = EngineContext(name='other')
        with other.active():
            assert ai_off_reason() == NO_ENGINE_REASON
            feature_flags.take_flag_options(options={'lucid_circuit': False})
        assert ai_off_reason() is None

        make_engine('--no-lucid-circuit')
        with other.active():
            assert ai_off_reason() == NO_ENGINE_REASON
        assert ai_off_reason() == OFF_ON_THE_COMMAND_LINE_REASON

    def test_an_inner_game_is_what_its_own_engine_is(self, live_run_with_the_ai_on):
        """A replay inside a live run is off; the live run around it stays on."""
        reserve_inner_game_channels(games=1)
        inner_game = InnerGame.replay(
            command='bitmappy', path=BITMAPPY_DEMO_PATH, name='tile', size=(800, 480)
        )
        with inner_game.context.active():
            inner_reason = ai_off_reason()
        inner_game.finish()

        assert inner_reason == REPLAY_REASON
        assert ai_off_reason() is None


# One run in a process of its own, with real multiprocessing as main() sets it up: what it started
REAL_RUN_PROGRAM = textwrap.dedent("""
    import json
    import logging
    import multiprocessing
    import sys
    import threading
    from pathlib import Path
    from types import SimpleNamespace

    arguments = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *arguments['command_line']]

    if __name__ == '__main__':
        from bitmappy.ai_manager import AIManager
        from bitmappy.editor import BitmapEditorScene
        from glitchygames import feature_flags
        from glitchygames.engine import GameEngine

        multiprocessing.set_start_method('spawn')
        if arguments['browser']:
            feature_flags.browser_platform = SimpleNamespace(in_browser=lambda: True)
        if arguments['engine']:
            GameEngine(game=BitmapEditorScene)
        editor = SimpleNamespace(canvas=None, debug_text=SimpleNamespace(text=''), all_sprites=[])
        threads_before = set(threading.enumerate())
        manager = AIManager(editor)
        manager.setup()
        manager.on_text_submit_event('a ball')
        result = {
            'children': len(multiprocessing.active_children()),
            'queues': manager.ai_request_queue is not None,
            'threads': len(set(threading.enumerate()) - threads_before),
            'shown': editor.debug_text.text,
        }
        # Each step of the worker's shutdown, with its time, for a test that fails
        logging.basicConfig(
            level=logging.INFO, format='%(relativeCreated)d ms %(name)s: %(message)s', force=True
        )
        manager.cleanup()
        result['children_after_cleanup'] = len(multiprocessing.active_children())
        print(json.dumps(result))
""")

# One run with the game's logging in a file, as game_engine.py's basicConfig makes it, whose real
# worker is started and shut down: what the file holds, and the threads left at the end. At INFO
# the shutdown waits (bounded) for the worker to finish starting: shut down sooner, a worker
# still importing or making its client on a loaded machine is terminated after the 2 s join
# before its shutdown line (2026-12-29, load ~165: importing the worker alone took 2.4-3.3 s).
LOGGING_RUN_PROGRAM = textwrap.dedent("""
    import json
    import logging
    import multiprocessing
    import sys
    import threading
    from pathlib import Path
    from types import SimpleNamespace

    arguments = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *arguments['command_line']]

    # The worker's last start-up lines: after either it waits on its request queue, so the
    # shutdown is read at once. Its first line alone is not enough: a loaded machine was seen
    # still starting the AI client past the 2 s join, so the shutdown line never came.
    WORKER_READY_MESSAGES = (
        'AI client initialized',
        'AI features disabled: the local AI service is not installed',
    )

    class WorkerSpoke(logging.Handler):
        # Set once the worker has started (its client is made, or AI is off)
        def __init__(self):
            super().__init__()
            self.event = threading.Event()

        def emit(self, record):
            if record.name == 'game.ai' and record.getMessage() in WORKER_READY_MESSAGES:
                self.event.set()

    if __name__ == '__main__':
        from bitmappy.ai_manager import AIManager
        from bitmappy.editor import BitmapEditorScene
        from glitchygames.engine import GameEngine

        multiprocessing.set_start_method('spawn')
        GameEngine(game=BitmapEditorScene)
        log_path = Path(arguments['log_path'])
        logging.basicConfig(
            filename=log_path, level=arguments['level'],
            format='%(name)s %(levelname)s %(message)s', force=True,
        )
        worker_spoke = WorkerSpoke()
        logging.getLogger().addHandler(worker_spoke)
        editor = SimpleNamespace(canvas=None, debug_text=SimpleNamespace(text=''), all_sprites=[])
        manager = AIManager(editor)
        manager.setup()
        relay_threads_running = sum(t.name == 'worker-log-relay' for t in threading.enumerate())
        if arguments['level'] == 'INFO':
            worker_spoke.event.wait(timeout=120)
        manager.cleanup()
        logging.shutdown()
        print(json.dumps({
            'log': log_path.read_text(encoding='utf-8').splitlines(),
            'relay_threads_running': relay_threads_running,
            'relay_threads_left': sum(t.name == 'worker-log-relay' for t in threading.enumerate()),
            'children_left': len(multiprocessing.active_children()),
        }))
""")


# A real worker, killed: whether the editor's copy of the log pipe is closed and the relay's thread
# ends by itself (a bounded wait), then the cleanup. ``wait_for_worker`` says whether the kill
# waits for the worker's first relayed record (the worker has started and closed the editor's
# duplicate of the pipe's write end) or comes right after the setup (the pre-start window).
KILLED_WORKER_PROGRAM = textwrap.dedent("""
    import ctypes
    import json
    import logging
    import multiprocessing
    import sys
    import threading
    from pathlib import Path
    from types import SimpleNamespace

    arguments = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *arguments['command_line']]

    def relay_threads():
        return [t for t in threading.enumerate() if t.name == 'worker-log-relay']

    def handle_count():
        # Windows only: how many handles this process holds (the pipe's write end is duplicated
        # into the editor to start a spawned worker, and closed in the worker once it unpickles)
        if sys.platform != 'win32':
            return None
        count = ctypes.c_ulong()
        ctypes.windll.kernel32.GetProcessHandleCount(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(count)
        )
        return count.value

    class Watch(logging.Handler):
        # The worker's first relayed record, and every record at ERROR or above
        def __init__(self):
            super().__init__()
            self.worker_spoke = threading.Event()
            self.errors = []

        def emit(self, record):
            if record.name == 'game.ai':
                self.worker_spoke.set()
            if record.levelno >= logging.ERROR:
                self.errors.append(f'{record.name}: {record.getMessage()}')

    if __name__ == '__main__':
        from bitmappy.ai_manager import AIManager
        from bitmappy.editor import BitmapEditorScene
        from glitchygames.engine import GameEngine

        multiprocessing.set_start_method('spawn')
        GameEngine(game=BitmapEditorScene)
        watch = Watch()
        logging.basicConfig(level=logging.INFO, handlers=[watch], force=True)
        handles = {'before_setup': handle_count()}
        editor = SimpleNamespace(canvas=None, debug_text=SimpleNamespace(text=''), all_sprites=[])
        manager = AIManager(editor)
        manager.setup()
        handles['after_setup'] = handle_count()
        thread = relay_threads()[0]
        closed = manager.worker_log_relay.log_connection.closed
        reader = manager.worker_log_relay._reader
        worker_spoke = arguments['wait_for_worker'] and watch.worker_spoke.wait(timeout=120)
        handles['after_the_worker_spoke'] = handle_count()
        manager.ai_process.kill()
        manager.ai_process.join(timeout=60)
        handles['after_the_kill'] = handle_count()
        # Evidence for a failure on Windows (CircleCI job 9157, 2026-12-28: the thread was still
        # alive 30 s after the kill, and ended at the cleanup): the thread's state every 50 ms,
        # what the reader's poll does, the worker's exit code, and the process's handle counts
        # (the duplicate of the write end sits in the editor until the worker has started). The
        # assertions below do not read it; a failing test prints it.
        pause = threading.Event()
        polls = 0
        timeline = []
        while polls < arguments['wait_polls']:
            alive = thread.is_alive()
            if not timeline or timeline[-1][1] != alive:
                timeline.append([polls * 0.05, alive])
            if not alive:
                break
            pause.wait(0.05)
            polls += 1
        try:
            poll = repr(reader.poll(0))
        except BaseException as error:
            poll = 'raised ' + repr(error)
        diagnostics = {
            'waited_seconds': round(polls * 0.05, 2),
            'thread_alive_changes_at_seconds': timeline,
            'reader_poll_after_the_wait': poll,
            'reader_closed': reader.closed,
            'worker_exit_code': manager.ai_process.exitcode,
            'worker_alive': manager.ai_process.is_alive(),
            'worker_spoke_before_the_kill': worker_spoke,
            'editor_write_end_closed': closed,
            'editor_write_end_closed_now': manager.worker_log_relay.log_connection.closed,
            'child_processes_alive': [p.name for p in multiprocessing.active_children()],
            'relay_threads_now': [t.name for t in relay_threads()],
            'process_handle_counts': handles,
        }
        result = {
            'editor_write_end_closed': closed,
            'relay_thread_alive_after_the_kill': thread.is_alive(),
        }
        manager.cleanup()
        result['worker_spoke_before_the_kill'] = worker_spoke
        result['relay_threads_after_cleanup'] = len(relay_threads())
        result['errors'] = watch.errors
        result['diagnostics'] = diagnostics
        print(json.dumps(result))
""")
# 30 s of the program's 50 ms waits
KILLED_WORKER_WAIT_POLLS = 600

# A real worker killed in the middle of a large response, with the editor's reader thread not yet
# started, as a reader busy elsewhere, so that the worker is blocked in its write (a bounded wait
# for the first bytes, then a settle, and the pipe, 64 KiB, is full): whether the frame loop's
# ``check_responses`` waits for it, whether the reader's thread ends, what is reported, and
# whether the next request starts a new worker
KILLED_MID_RESPONSE_PROGRAM = textwrap.dedent("""
    import json
    import logging
    import multiprocessing
    import os
    import sys
    import threading
    import time
    from pathlib import Path
    from types import SimpleNamespace

    arguments = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *arguments['command_line']]

    class Messages(logging.Handler):
        def __init__(self):
            super().__init__(level=logging.ERROR)
            self.lines = []

        def emit(self, record):
            self.lines.append(record.getMessage())

    def reader_threads():
        return [t for t in threading.enumerate() if t.name == 'ai-response-reader']

    if __name__ == '__main__':
        from bitmappy import ai_manager
        from bitmappy.editor import BitmapEditorScene
        from bitmappy.sprite_inspection import load_ai_training_data
        from glitchygames.engine import GameEngine
        from src.apps.bitmappy.tests.ai_worker_stand_ins import answer_with_a_large_response

        multiprocessing.set_start_method('spawn')
        ai_manager.run_ai_worker_process = answer_with_a_large_response
        try:
            from bitmappy.ai_response_reader import AIResponseReader
        except ImportError:
            # Before the reader thread: the frame loop reads the queue itself
            real_start = None
        else:
            real_start = AIResponseReader.start
            AIResponseReader.start = lambda reader: None
        GameEngine(game=BitmapEditorScene)
        load_ai_training_data()
        editor = SimpleNamespace(
            canvas=None,
            debug_text=SimpleNamespace(text=''),
            all_sprites=[],
            replacement_is_waiting=False,
        )
        errors = Messages()
        ai_manager.AI_INTEGRATION_LOG.addHandler(errors)
        manager = ai_manager.AIManager(editor)
        manager.setup()
        first_worker = manager.ai_process
        responses = manager.ai_response_queue
        manager.on_text_submit_event('a ball')
        first_bytes_arrived = responses._reader.poll(60)
        time.sleep(1)
        first_worker.kill()
        first_worker.join(timeout=60)
        if real_start is not None and hasattr(manager, 'ai_response_reader'):
            AIResponseReader.start = real_start
            manager.ai_response_reader.start()

        # The frame loop's call, on a thread so that a call that never returns is seen
        frame = threading.Thread(target=manager.check_responses, daemon=True)
        started = time.monotonic()
        frame.start()
        frame.join(timeout=arguments['frame_seconds'])
        result = {
            'first_bytes_arrived': first_bytes_arrived,
            'worker_exit_signal': first_worker.exitcode,
            'frame_loop_blocked': frame.is_alive(),
            'frame_seconds': time.monotonic() - started,
        }
        if result['frame_loop_blocked']:
            # The thread is stuck in its read, a daemon: the run ends without it
            print(json.dumps(result), flush=True)
            sys.exit(0)
        for _ in range(600):
            if not reader_threads():
                break
            time.sleep(0.05)
        result['reader_threads_after_the_kill'] = len(reader_threads())
        manager.check_responses()
        result['errors'] = list(errors.lines)
        result['shown'] = editor.debug_text.text
        result['pending_requests'] = len(manager.pending_ai_requests)
        manager.check_responses()
        result['errors_after_a_second_check'] = len(errors.lines)
        errors.lines.clear()
        manager.on_text_submit_event('another ball')
        result['new_worker'] = (
            manager.ai_process is not None
            and manager.ai_process is not first_worker
            and manager.ai_process.is_alive()
        )
        result['new_reader_thread'] = len(reader_threads())
        result['errors_at_the_next_request'] = list(errors.lines)
        result['pending_after_the_next_request'] = len(manager.pending_ai_requests)
        manager.cleanup()
        result['reader_threads_after_cleanup'] = len(reader_threads())
        result['children_after_cleanup'] = len(multiprocessing.active_children())
        print(json.dumps(result))
""")

# The bug's reproduction: the whole command, with each real process start counted
WHOLE_COMMAND_PROGRAM = textwrap.dedent("""
    import json
    import multiprocessing
    import sys
    from pathlib import Path

    command_line = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *command_line]

    if __name__ == '__main__':
        import bitmappy

        started = []
        real_start = multiprocessing.Process.start

        def counted_start(process):
            real_start(process)
            started.append(process.pid)

        multiprocessing.Process.start = counted_start
        try:
            bitmappy.main()
        finally:
            print(json.dumps({'started': len(started)}))
""")


# A whole run that asks the AI at frame 3, as a typed prompt would, and quits at frame 10
ASKING_RUN_PROGRAM = textwrap.dedent("""
    import json
    import multiprocessing
    import sys
    from pathlib import Path

    command_line = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', '--no-unhandled-events', *command_line]

    if __name__ == '__main__':
        from bitmappy.ai_manager import shut_down_running_ai_workers
        from bitmappy.editor import BitmapEditorScene
        from glitchygames.engine import GameEngine

        multiprocessing.set_start_method('spawn')
        shown = []
        children = []

        class AskingEditorScene(BitmapEditorScene):
            frames_run = 0

            def dt_tick(self, dt):
                super().dt_tick(dt)
                self.frames_run += 1
                if self.frames_run == 3:
                    self.on_text_submit_event('a ball')
                    shown.append(self.debug_text.text)
                    children.append(len(multiprocessing.active_children()))
                if self.frames_run == 10:
                    self.scene_manager.quit()

        try:
            GameEngine(game=AskingEditorScene).start()
        finally:
            shut_down_running_ai_workers()
            print(json.dumps({'shown': shown, 'children': children}))
""")


# A live run that asks the AI, with the training library its real requests hold, and quits
ASK_AND_QUIT_PROGRAM = textwrap.dedent("""
    import json
    import multiprocessing
    import signal
    import sys
    from multiprocessing.reduction import ForkingPickler
    from pathlib import Path
    from types import SimpleNamespace

    arguments = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    sys.argv = ['bitmappy', *arguments['command_line']]

    if __name__ == '__main__':
        from bitmappy import ai_manager
        from bitmappy.editor import BitmapEditorScene
        from bitmappy.sprite_inspection import load_ai_training_data
        from glitchygames.engine import GameEngine
        from glitchygames.engine.game_engine import exit_on_signal
        from src.apps.bitmappy.tests.ai_worker_stand_ins import read_nothing

        multiprocessing.set_start_method('spawn')
        if arguments['worker_reads']:
            # It ends by itself however slowly it starts
            ai_manager.AI_WORKER_JOIN_TIMEOUT_SECONDS = 60.0
        else:
            # It never ends by itself
            ai_manager.AI_WORKER_JOIN_TIMEOUT_SECONDS = 0.0
            ai_manager.run_ai_worker_process = read_nothing
        GameEngine(game=BitmapEditorScene)
        load_ai_training_data()
        editor = SimpleNamespace(canvas=None, debug_text=SimpleNamespace(text=''), all_sprites=[])
        manager = ai_manager.AIManager(editor)
        manager.setup()
        worker = manager.ai_process
        requests = manager.ai_request_queue
        responses = manager.ai_response_reader.arrived

        request_bytes = []
        real_put = requests.put

        def counted_put(item, **options):
            request_bytes.append(len(ForkingPickler.dumps(item)))
            real_put(item, **options)

        requests.put = counted_put
        for prompt in arguments['prompts']:
            manager.on_text_submit_event(prompt)
        if arguments['quits_once_written_to']:
            requests._reader.poll(None)
        if arguments['worker_reads']:
            # Read below, after the shutdown: cleanup closes the queue it has
            manager.ai_response_queue = None
        if arguments['interrupted']:
            signal.signal(signal.SIGTERM, exit_on_signal)
            real_join = worker.join

            def interrupted_join(timeout=None):
                worker.join = real_join
                signal.raise_signal(signal.SIGTERM)

            worker.join = interrupted_join

        result = {}
        try:
            if arguments['cleans_up']:
                manager.cleanup()
            result['answers'] = [
                responses.get(timeout=30)[1].content
                for _ in arguments['prompts']
                if arguments['worker_reads']
            ]
        finally:
            result['request_bytes'] = sum(request_bytes)
            result['worker_exit_code'] = worker.exitcode
            print(json.dumps(result))
""")


def ask_and_quit(
    *,
    prompts: Sequence[str],
    worker_reads: bool = False,
    quits_once_written_to: bool = True,
    interrupted: bool = False,
    cleans_up: bool = True,
) -> tuple[int, dict]:
    """Ask the AI and quit, in a process of its own that is stopped if the quit hangs.

    Args:
        prompts: What is asked.
        worker_reads: The real worker runs, which answers at once that there is no service; False
            is one that reads no request.
        quits_once_written_to: The first request is being written to the worker's pipe as the run
            quits; False quits at once, with all of them perhaps still to be written.
        interrupted: A SIGTERM arrives in the shutdown's first wait for the worker.
        cleans_up: False exits without the manager's cleanup, as a signal just before it does.

    Returns:
        The run's exit code, and what it saw.

    """
    return run_in_a_child(
        program=ASK_AND_QUIT_PROGRAM,
        argument={
            'command_line': WINDOWED_ARGUMENTS,
            'prompts': prompts,
            'worker_reads': worker_reads,
            'quits_once_written_to': quits_once_written_to,
            'interrupted': interrupted,
            'cleans_up': cleans_up,
        },
        # A worker that reads is waited for however slowly it starts
        timeout_seconds=CHILD_TIMEOUT_SECONDS if worker_reads else QUIT_TIMEOUT_SECONDS,
    )


# What the resource tracker prints, when a process ends with a semaphore it never unlinked
LEAKED_SEMAPHORES_WARNING = 'leaked semaphore'
# A warnings filter for a child that ends with ``os._exit``, as a killed editor does: its queues'
# semaphores (three each) are left to the resource tracker, which unlinks them and says so. The
# system is clean afterwards; only this message is the test's own doing
TRACKER_MAY_UNLINK_THE_KILLED_EDITORS_SEMAPHORES = 'ignore:resource_tracker:UserWarning'


def assert_no_semaphores_were_leaked(*, log: str) -> None:
    """Fail when a child's log holds the resource tracker's "leaked semaphore objects" warning.

    A run that ends in an orderly way closes its queues, so no semaphore is left for the tracker.
    bugs/2026-12-28-ai-manager-tests-leave-no-semaphores.md.

    Args:
        log: A child's standard error, and its workers'.

    """
    leaked_lines = [line for line in log.splitlines() if LEAKED_SEMAPHORES_WARNING in line]
    assert not leaked_lines, leaked_lines


def child_environment() -> dict[str, str]:
    """Return a child run's environment: the dummy drivers, and the AI service nowhere.

    Returns:
        The whole environment.

    """
    return {
        **os.environ,
        'PYGAME_HIDE_SUPPORT_PROMPT': '1',
        'SDL_VIDEODRIVER': 'dummy',
        'SDL_AUDIODRIVER': 'dummy',
        ai_link.INSTALL_ROOT_ENVIRONMENT_VARIABLE: NOWHERE,
    }


def run_in_a_child(
    *, program: str, argument: object, timeout_seconds: float = CHILD_TIMEOUT_SECONDS
) -> tuple[int, dict]:
    """Run a program in a process of its own, on the dummy drivers, with the AI service nowhere.

    Its standard error (and its workers', who share it) goes to this process's, which pytest shows
    when the test fails. It is a file until then, so a child that hangs, which fails the test at
    the time limit, has its log shown too: ``run_command``'s pipes lose it on Windows.

    The program's argument is JSON in a file, whose path is its command line's only argument: a long
    prompt does not fit a Windows command line.

    Returns:
        Its exit code, and the JSON its last line of output is.

    """
    with (
        tempfile.TemporaryDirectory() as argument_folder,
        tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as output_file,
        tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as error_file,
    ):
        argument_path = Path(argument_folder) / 'argument.json'
        argument_path.write_text(json.dumps(argument), encoding='utf-8')
        command = [sys.executable, '-c', program, str(argument_path)]
        # On every platform. Quoting at most doubles a part, and adds two quotes and a space
        assert sum(2 * len(part) + 3 for part in command) < WINDOWS_COMMAND_LINE_CHARACTERS
        child = start_command(
            command=command,
            environment=child_environment(),
            output=output_file,
            errors=ErrorOutput.TO_FILE,
            # The root, which the child's workers import these tests' stand-ins from
            options=StartOptions(error_file=error_file, working_directory=REPOSITORY_ROOT),
        )
        try:
            exit_code = wait_for_exit(child=child, seconds=timeout_seconds)
        finally:
            try:
                stop_command(process=child)
            finally:
                error_file.seek(0)
                child_log = error_file.read()
                sys.stderr.write(child_log)
        output_file.seek(0)
        output = output_file.read()
    assert output.strip(), child_log[-2000:]
    assert_no_semaphores_were_leaked(log=child_log)
    return exit_code, json.loads(output.splitlines()[-1])


def run_with_real_processes(
    *arguments: str, engine: bool = True, browser: bool = False
) -> dict[str, object]:
    """Set up a manager and make one request in a real run.

    Returns:
        What it started and showed.

    """
    exit_code, result = run_in_a_child(
        program=REAL_RUN_PROGRAM,
        argument={
            'command_line': [*WINDOWED_ARGUMENTS, *arguments],
            'engine': engine,
            'browser': browser,
        },
    )
    assert exit_code == ExitCode.SUCCESS
    return result


def nothing_started(*, reason: str) -> dict[str, object]:
    """Return what a run whose AI is off reports.

    Returns:
        The report.

    """
    return {
        'children': 0,
        'queues': False,
        'threads': 0,
        'shown': off_message(reason=reason),
        'children_after_cleanup': 0,
    }


# A live run with the real worker, whose AI service is the test. Told to by the test, it ends with
# no cleanup at all, as a killed editor does, or reads every answer and quits
WATCHED_WORKER_PROGRAM = textwrap.dedent("""
    import json
    import multiprocessing
    import os
    import sys
    from types import SimpleNamespace

    arguments = json.loads(sys.argv[1])
    sys.argv = ['bitmappy', '--no-unhandled-events', *arguments['command_line']]

    if __name__ == '__main__':
        from bitmappy import ai_manager
        from bitmappy.editor import BitmapEditorScene
        from glitchygames.engine import GameEngine
        from src.apps.bitmappy.tests import ai_worker_stand_ins

        ai_worker_stand_ins.log_where_it_hangs()
        # Before its worker starts: the test takes the editor's connection first
        test = ai_worker_stand_ins.connect_to_the_test()
        multiprocessing.set_start_method('spawn')
        ai_manager.run_ai_worker_process = (
            ai_worker_stand_ins.run_with_the_test_as_its_service
            if arguments['worker_connects']
            else ai_worker_stand_ins.never_connect
        )
        # The worker ends by itself at a quit, however slow the machine
        ai_manager.AI_WORKER_JOIN_TIMEOUT_SECONDS = 60.0
        GameEngine(game=BitmapEditorScene)
        editor = SimpleNamespace(canvas=None, debug_text=SimpleNamespace(text=''), all_sprites=[])
        manager = ai_manager.AIManager(editor)
        manager.setup()
        worker = manager.ai_process
        responses = manager.ai_response_reader.arrived
        for _ in range(arguments['requests']):
            manager.on_text_submit_event('a ball')
        ai_worker_stand_ins.wait_to_be_told_to_end(lines=test, worker=worker)
        if arguments['quits']:
            answers = [
                len(responses.get(timeout=60)[1].content) for _ in range(arguments['requests'])
            ]
            manager.cleanup()
            print(json.dumps({'answers': answers, 'worker_exit_code': worker.exitcode}))
        else:
            if arguments['leaves_an_answer_unread']:
                # The editor's reader thread takes the answer whole off the pipe: the editor ends
                # with it arrived and not yet handled
                responses.get(timeout=60)
            os._exit(arguments['exit_code'])
""")
# What the program above exits with when it ends with no cleanup: no other end gives it (1 is an
# exception, and 3 is ``abort`` on Windows)
ENDED_WITHOUT_CLEANUP = 97
# How long a failing test waits for the editor to say how its worker is: it may still be starting
REPORT_SECONDS = 30.0


class WatchedEditor:
    """The process that starts a watched worker, and the test's connection to it."""

    def __init__(self, *, process: subprocess.Popen[str], connection: socket.socket) -> None:
        """Take the editor's connection."""
        connection.settimeout(REPORT_SECONDS)
        self.process = process
        self.connection = connection
        self.lines = connection.makefile('r', encoding='utf-8', newline='\n')
        # Not ``process.pid`` on Windows: that is the virtual environment's launcher
        self.pid = int(self.lines.readline())

    def tell_to_end(self) -> None:
        """Send the line ``WATCHED_WORKER_PROGRAM`` waits for before it ends."""
        self.connection.sendall(f'{END}\n'.encode())

    def describe(self) -> str:
        """Say whether it and its worker run, for a failure message.

        Returns:
            The description.

        """
        exit_code = self.process.poll()
        if exit_code is not None:
            return f'the editor, process {self.pid}, ended with {exit_code}'
        try:
            self.connection.sendall(f'{REPORT}\n'.encode())
            report = self.lines.readline().strip() or 'nothing: it closed the connection'
        except OSError as error:
            report = f'nothing ({error!r})'
        return f'the editor, process {self.pid}, runs, and asked about its worker says {report}'

    def close(self) -> None:
        """Close the connection."""
        with self.connection, self.lines:
            pass


class WatchedWorker:
    """The test's end of a real worker's connection: its AI service, and how its end is seen."""

    def __init__(self, *, connection: socket.socket) -> None:
        """Take the worker's connection, and read which process it is."""
        connection.settimeout(WAIT_SECONDS)
        self.connection = connection
        self.lines = connection.makefile('r', encoding='utf-8', newline='\n')
        self.pid = int(self.lines.readline())
        self.has_ended = False

    def wait_for_a_request(self) -> None:
        """Wait until the worker starts on a request: it is then busy until it is answered."""
        assert self.lines.readline() == f'{ASKED}\n'

    def answer(self, *, characters: int) -> None:
        """Answer the request it is waiting on."""
        self.connection.sendall(f'{characters}\n'.encode())

    def wait_for_its_end(self) -> None:
        """Wait for the process to end: the system then closes its connection."""
        try:
            remaining = self.lines.read()
        except TimeoutError:
            pytest.fail(f'hung: the worker did not end within {WAIT_SECONDS} s', pytrace=False)
        except ConnectionError:
            # How Windows may close it
            remaining = ''
        self.has_ended = True
        assert not remaining

    def stop(self) -> None:
        """End it if it still runs, and close the connection, whatever happened to the worker.

        Its end is looked for first, as a test that failed early has not waited for it, and the
        system may have given its process id to another process since. It may still end between
        the look and the signal, which is then no error: a failing test's own error must show.
        """
        with self.connection, self.lines:
            if not self.has_ended and not self._connection_has_ended():
                # Windows has more than one error for a process that has gone
                with contextlib.suppress(OSError):
                    os.kill(self.pid, signal.SIGTERM)

    def _connection_has_ended(self) -> bool:
        """Look, without waiting, whether the worker's end of the connection is closed.

        Returns:
            True when it is; False while the worker holds it open.

        """
        self.connection.settimeout(0)
        try:
            while self.connection.recv(1024):
                # Lines the test did not read
                pass
        except BlockingIOError:
            return False
        except ConnectionError:
            # How Windows may close it
            pass
        return True


def accept_from(
    *,
    listener: socket.socket,
    process: subprocess.Popen[str],
    who: str,
    describe: Callable[[], str],
    seconds: float,
) -> socket.socket:
    """Take the next connection, or fail with what runs instead; the log follows it.

    Args:
        listener: Where it connects.
        process: The editor: once it has ended, nothing will connect.
        who: Who connects, for the failure message.
        describe: Says what runs, for the failure message.
        seconds: The hang backstop.

    Returns:
        The connection.

    """

    def is_connecting() -> bool:
        return bool(select.select([listener], [], [], 0)[0])

    wait_until(
        lambda: process.poll() is not None or is_connecting(),
        what=lambda: f'{who} connecting ({describe()})',
        seconds=seconds,
    )
    # Looked at again: an editor that has ended may have connected first
    if not is_connecting():
        pytest.fail(f'{who} never connected: {describe()}')
    connection, _address = listener.accept()
    return connection


@contextlib.contextmanager
def editor_with_a_watched_worker(
    *,
    requests: int,
    quits: bool = False,
    leaves_an_answer_unread: bool = False,
    worker_connects: bool = True,
    worker_seconds: float = WAIT_SECONDS,
) -> Generator[tuple[WatchedEditor, WatchedWorker]]:
    """Start a live run in a process of its own with a real worker, and stop both afterwards.

    Args:
        requests: How many requests it makes.
        quits: Told to end, it reads an answer to each and quits; False ends it with ``os._exit``,
            which leaves its queues' semaphores to the resource tracker (its warning is filtered
            out of that run's log: a run that quits must leave none, and its log is checked).
        leaves_an_answer_unread: It ends only once the worker's answer has arrived whole (the
            reader thread takes it off the pipe; the frame loop has not handled it).
        worker_connects: False starts a worker that does nothing, for the failure it gives.
        worker_seconds: The hang backstop for the worker connecting.

    Yields:
        The running editor, and its worker.

    """
    with (
        socket.create_server(('127.0.0.1', 0)) as listener,
        tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as error_file,
    ):
        arguments = {
            'command_line': WINDOWED_ARGUMENTS,
            'requests': requests,
            'quits': quits,
            'leaves_an_answer_unread': leaves_an_answer_unread,
            'worker_connects': worker_connects,
            'exit_code': ENDED_WITHOUT_CLEANUP,
        }
        process = start_command(
            command=[sys.executable, '-c', WATCHED_WORKER_PROGRAM, json.dumps(arguments)],
            environment={
                **child_environment(),
                SERVICE_PORT_ENVIRONMENT_VARIABLE: str(listener.getsockname()[1]),
                **(
                    {}
                    if quits
                    else {'PYTHONWARNINGS': TRACKER_MAY_UNLINK_THE_KILLED_EDITORS_SEMAPHORES}
                ),
            },
            output=None,
            errors=ErrorOutput.TO_FILE,
            options=StartOptions(error_file=error_file, working_directory=REPOSITORY_ROOT),
        )
        with contextlib.ExitStack() as stops:
            # Run last to first: the worker, its starter, then the log of both
            stops.callback(lambda: sys.stderr.write(read_from_the_start(file=error_file)))
            stops.callback(stop_command, process=process)
            editor = WatchedEditor(
                process=process,
                connection=accept_from(
                    listener=listener,
                    process=process,
                    who='the editor',
                    describe=lambda: f'its exit status is {process.poll()}',
                    seconds=WAIT_SECONDS,
                ),
            )
            stops.callback(editor.close)
            worker = WatchedWorker(
                connection=accept_from(
                    listener=listener,
                    process=process,
                    who='the worker',
                    describe=editor.describe,
                    seconds=worker_seconds,
                )
            )
            stops.callback(worker.stop)
            yield editor, worker
        # Reached only by a test that did not fail: a failing test shows its own error and the log
        assert_no_semaphores_were_leaked(log=read_from_the_start(file=error_file))


def read_from_the_start(*, file: IO[str]) -> str:
    """Read a file a child wrote through its descriptor.

    Returns:
        Its text.

    """
    file.seek(0)
    return file.read()


class TestAWatchedWorkerThatNeverConnects:
    """The failure says what ran and shows its log: PR #406's Windows run left only a timeout."""

    def test_one_that_runs_is_named(self):
        with (
            pytest.raises(pytest.fail.Exception, match='hung: the worker connecting') as failure,
            editor_with_a_watched_worker(requests=0, worker_connects=False, worker_seconds=0),
        ):
            pytest.fail('the worker connected')

        message = str(failure.value)
        assert re.search(r'the editor, process \d+, runs', message)
        assert re.search(r'"worker_pid": \d+, "worker_exit_code": null', message)

    def test_an_editor_that_ended_is_not_waited_for(self, mocker, capsys):
        mocker.patch.object(
            sys.modules[__name__], 'WATCHED_WORKER_PROGRAM', "import sys; sys.exit('why')"
        )

        with (
            pytest.raises(
                pytest.fail.Exception, match='the editor never connected: its exit status is 1'
            ),
            editor_with_a_watched_worker(requests=0),
        ):
            pytest.fail('the editor connected')

        assert capsys.readouterr().err == 'why\n'


class TestStoppingAWatchedWorker:
    """The tests' own cleanup signals only a worker that still runs, and raises nothing."""

    @staticmethod
    def watched_worker() -> tuple[socket.socket, WatchedWorker]:
        """Connect a stand-in worker, whose process id is never signaled for real.

        Returns:
            The worker's end of the connection, and the test's.

        """
        workers_end, tests_end = socket.socketpair()
        workers_end.sendall(b'123456789\n')
        return workers_end, WatchedWorker(connection=tests_end)

    def test_one_that_ended_unnoticed_is_not_signaled(self, mocker):
        """Its process id may be another process's by now."""
        kill = mocker.patch.object(os, 'kill')
        workers_end, worker = self.watched_worker()
        workers_end.sendall(f'{ASKED}\n'.encode())
        workers_end.close()

        worker.stop()

        kill.assert_not_called()
        assert worker.connection.fileno() == -1

    def test_one_that_ends_before_the_signal_is_no_error(self, mocker):
        kill = mocker.patch.object(os, 'kill', side_effect=ProcessLookupError)
        workers_end, worker = self.watched_worker()
        with workers_end:
            worker.stop()

        kill.assert_called_once_with(123456789, signal.SIGTERM)
        assert worker.connection.fileno() == -1

    def test_one_whose_connection_is_reset_has_ended(self, mocker):
        """As Windows may end a killed process's connection."""
        kill = mocker.patch.object(os, 'kill')
        with socket.create_server(('127.0.0.1', 0)) as listener:
            workers_end = socket.create_connection(listener.getsockname())
            workers_end.sendall(b'123456789\n')
            connection, _address = listener.accept()
        worker = WatchedWorker(connection=connection)
        # Closed with no time to linger, a connection is reset. Windows' structure has shorts
        linger = struct.pack('hh' if sys.platform == 'win32' else 'ii', 1, 0)
        workers_end.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        workers_end.close()

        worker.wait_for_its_end()
        worker.stop()

        kill.assert_not_called()


class TestNoSemaphoresAreLeaked:
    """What every real run is checked for: the resource tracker has nothing to unlink."""

    @pytest.mark.skipif(
        sys.platform == 'win32',
        reason=(
            "POSIX's named semaphores outlive a killed process and the resource tracker unlinks "
            'them; on Windows they are kernel handles the system frees at exit (PR #437, CI job '
            '9237)'
        ),
    )
    def test_a_child_that_ends_with_queues_open_is_reported_as_leaking_semaphores(self):
        """The check every real run has: a leak fails the test, as a worker's queues once did."""
        program = (
            'import json, multiprocessing, os; '
            'queue = multiprocessing.Queue(); '
            'print(json.dumps({}), flush=True); os._exit(0)'
        )

        with pytest.raises(AssertionError, match=LEAKED_SEMAPHORES_WARNING):
            run_in_a_child(program=program, argument={})

    @pytest.mark.skipif(
        sys.platform != 'win32',
        reason='the Windows half of the test above: POSIX reports the leak',
    )
    def test_on_windows_a_child_that_ends_with_queues_open_has_nothing_to_report(self):
        """Windows frees a killed process's semaphores (kernel handles): the check stays quiet."""
        program = (
            'import json, multiprocessing, os; '
            'queue = multiprocessing.Queue(); '
            'print(json.dumps({}), flush=True); os._exit(0)'
        )

        exit_code, _result = run_in_a_child(program=program, argument={})

        assert exit_code == ExitCode.SUCCESS

    def test_a_child_that_closes_its_queues_leaves_no_semaphores(self):
        """The same run, ended in an orderly way, has nothing to report."""
        program = (
            'import json, multiprocessing; '
            'queue = multiprocessing.Queue(); queue.close(); queue.join_thread(); '
            'print(json.dumps({}), flush=True)'
        )

        exit_code, _result = run_in_a_child(program=program, argument={})

        assert exit_code == ExitCode.SUCCESS


class TestAKilledRealWorkerAndTheLogRelay:
    """A real spawned worker, killed: what happens to the log relay (worker_log_relay.py)."""

    def test_a_killed_real_worker_ends_the_relay_thread(self):
        """Once the worker has started, the editor holds no copy of the write end.

        Else the thread waits for ever for a record the editor itself could still write. The kill
        waits for the worker's first relayed record: on Windows, starting a spawned worker
        duplicates the pipe's write end into the editor, and the worker closes that duplicate only
        when it unpickles its arguments (CPython's ``reduction.DupHandle`` with no process id), so
        a worker killed before it started leaves the duplicate open (see
        ``test_a_worker_killed_before_it_started_does_not_outlive_the_cleanup``). The failure's
        diagnostics hold the process's handle counts on Windows.
        """
        exit_code, result = run_in_a_child(
            program=KILLED_WORKER_PROGRAM,
            argument={
                'command_line': WINDOWED_ARGUMENTS,
                'wait_for_worker': True,
                'wait_polls': KILLED_WORKER_WAIT_POLLS,
            },
        )

        diagnostics = result.pop('diagnostics')
        assert exit_code == ExitCode.SUCCESS
        assert result == {
            'editor_write_end_closed': True,
            'worker_spoke_before_the_kill': True,
            'relay_thread_alive_after_the_kill': False,
            'relay_threads_after_cleanup': 0,
            'errors': [],
        }, f'the relay thread outlived the killed worker; diagnostics: {diagnostics}'

    def test_a_worker_killed_before_it_started_does_not_outlive_the_cleanup(self):
        """A worker killed right after the setup (Windows takes about 1 s to boot it) is cleaned up.

        On Windows the editor's duplicate of the pipe's write end stays open until the worker
        starts, so the relay thread may outlive the kill: that is not asserted (it depends on the
        platform). What holds everywhere: the cleanup ends the thread, and nothing is logged at
        ERROR (the relay's "did not end" error included).
        """
        exit_code, result = run_in_a_child(
            program=KILLED_WORKER_PROGRAM,
            argument={
                'command_line': WINDOWED_ARGUMENTS,
                'wait_for_worker': False,
                'wait_polls': 0,
            },
        )

        diagnostics = result.pop('diagnostics')
        assert exit_code == ExitCode.SUCCESS
        assert result['relay_threads_after_cleanup'] == 0, diagnostics
        assert result['errors'] == [], diagnostics


class TestRealWorker:
    """With real processes: a live run starts one, and no other run starts any.

    The worker that would start reports the AI service not installed: it is nowhere here.
    """

    def test_a_child_gets_an_argument_longer_than_a_windows_command_line(self):
        """Whole, whatever characters it holds (PR #394's Windows run could not start one)."""
        argument = '"█\\ é"' * WINDOWS_COMMAND_LINE_CHARACTERS
        program = (
            'import json, sys; from pathlib import Path; '
            "print(json.dumps(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))))"
        )

        exit_code, received = run_in_a_child(program=program, argument=argument)

        assert exit_code == ExitCode.SUCCESS
        assert received == argument

    def test_the_childs_log_is_shown_when_a_test_fails(self, capsys):
        """Its standard error is this test's: a failure on CI left no word of the shutdown."""
        run_in_a_child(
            program="import sys; print('why', file=sys.stderr); print('{}')", argument={}
        )

        assert capsys.readouterr().err == 'why\n'

    def test_the_log_of_a_child_that_hangs_is_shown(self, mocker, capsys):
        """The time limit, here none at all once the child has written, does not lose its log."""
        real_start_command = start_command

        def started_and_hung(*, options, **rest):
            child = real_start_command(options=options, **rest)
            log_descriptor = required(options.error_file, what="the child's log").fileno()
            wait_until(
                lambda: os.fstat(log_descriptor).st_size > 0, what='the child writing its log'
            )
            return child

        mocker.patch.object(sys.modules[__name__], 'start_command', side_effect=started_and_hung)
        program = (
            "import sys, threading; print('why', file=sys.stderr, flush=True); "
            'threading.Event().wait()'
        )

        with pytest.raises(pytest.fail.Exception, match='hung: the child ending'):
            run_in_a_child(program=program, argument={}, timeout_seconds=0)

        assert capsys.readouterr().err == 'why\n'

    def test_the_log_is_shown_when_the_child_cannot_be_stopped(self, mocker, capsys):
        """An error from the stop, as from a group that outlives its kill, does not lose the log."""
        real_stop_command = stop_command

        def stopped_with_an_error(*, process):
            real_stop_command(process=process)
            message = 'planted'
            raise ProcessGroupSurvivedError(message)

        mocker.patch.object(
            sys.modules[__name__], 'stop_command', side_effect=stopped_with_an_error
        )

        with pytest.raises(ProcessGroupSurvivedError, match='planted'):
            run_in_a_child(
                program="import sys; print('why', file=sys.stderr); print('{}')", argument={}
            )

        assert capsys.readouterr().err == 'why\n'

    def test_a_live_run_starts_one_worker(self):
        """The measure can see a worker."""
        result = run_with_real_processes()

        assert result['children'] == 1
        assert result['queues'] is True
        assert str(result['shown']).startswith('Processing AI request')
        assert result['children_after_cleanup'] == 0

    @pytest.mark.parametrize('level', ['INFO', 'ERROR'])
    def test_the_workers_lines_reach_the_games_log_file(self, tmp_path, level):
        """The real spawned worker's lines are in the file the game logs to, at the game's level.

        bugs/2026-12-28-ai-worker-logs-did-not-reach-the-game-log.md.
        """
        log_path = tmp_path / 'game.log'

        exit_code, result = run_in_a_child(
            program=LOGGING_RUN_PROGRAM,
            argument={
                'command_line': WINDOWED_ARGUMENTS,
                'log_path': str(log_path),
                'level': level,
            },
        )

        assert exit_code == ExitCode.SUCCESS
        worker_lines = [line for line in result['log'] if line.startswith('game.ai ')]
        if level == 'INFO':
            assert worker_lines[0] == 'game.ai INFO AI worker process initializing...'
            assert worker_lines[-1] == 'game.ai INFO Received shutdown signal, closing AI worker'
        else:
            # The editor's level decides: the worker's INFO lines are not written
            assert [line for line in worker_lines if line.split()[1] != 'ERROR'] == []
        assert result['relay_threads_running'] == 1
        assert result['relay_threads_left'] == 0
        assert result['children_left'] == 0

    @pytest.mark.parametrize(
        ('prompts', 'quits_once_written_to'),
        [
            pytest.param(['a ball'] * 3, True, id='three-requests'),
            pytest.param(['a ball' + ' of wool' * 10_000], True, id='one-large-request'),
            pytest.param(['a ball'] * 3, False, id='right-after-asking'),
        ],
    )
    def test_a_quit_with_requests_unread_ends(self, prompts, quits_once_written_to):
        """More is unread than the pipe holds, so a part can never be written.

        bugs/2026-12-15-bitmappy-quit-hangs-with-ai-requests-unread.md.
        """
        exit_code, result = ask_and_quit(
            prompts=prompts, quits_once_written_to=quits_once_written_to
        )

        assert result['request_bytes'] > PIPE_BYTES
        assert exit_code == ExitCode.SUCCESS

    def test_an_interrupted_quit_with_requests_unread_ends(self):
        """A signal ends cleanup in its wait for the worker, and the process still exits."""
        exit_code, result = ask_and_quit(prompts=['a ball'] * 3, interrupted=True)

        assert result['request_bytes'] > PIPE_BYTES
        assert 'answers' not in result
        assert exit_code == ExitCode.TERMINATED

    def test_an_exit_without_cleanup_with_requests_unread_ends(self):
        """A second signal, before cleanup starts, skips it: nothing in it may be needed."""
        exit_code, result = ask_and_quit(prompts=['a ball'] * 3, cleans_up=False)

        assert result['request_bytes'] > PIPE_BYTES
        assert exit_code == ExitCode.SUCCESS

    def test_a_worker_that_answers_gets_every_request_and_the_shutdown_message(self):
        """An exit that does not wait for the queue's writing loses nothing the worker reads."""
        exit_code, result = ask_and_quit(
            prompts=['a ball'] * 3, worker_reads=True, quits_once_written_to=False
        )

        assert result['request_bytes'] > PIPE_BYTES
        assert result['answers'] == ['AI features not available'] * 3
        # It ended by itself: stopped, it would have a signal's code
        assert result['worker_exit_code'] == 0
        assert exit_code == ExitCode.SUCCESS

    def test_an_idle_worker_ends_with_an_editor_that_cleans_nothing_up(self):
        """bugs/2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md."""
        with editor_with_a_watched_worker(requests=0) as (editor, worker):
            editor.tell_to_end()

            assert wait_for_exit(child=editor.process) == ENDED_WITHOUT_CLEANUP
            worker.wait_for_its_end()

    def test_a_busy_worker_ends_with_an_editor_that_cleans_nothing_up(self):
        """Its request is never answered: waiting on the queue alone would not see the end."""
        with editor_with_a_watched_worker(requests=1) as (editor, worker):
            worker.wait_for_a_request()
            editor.tell_to_end()

            assert wait_for_exit(child=editor.process) == ENDED_WITHOUT_CLEANUP
            worker.wait_for_its_end()

    def test_a_worker_with_an_unread_answer_ends_with_an_editor_that_cleans_nothing_up(self):
        """More than its pipe holds: an ordinary exit would wait for it to be read."""
        with editor_with_a_watched_worker(requests=1, leaves_an_answer_unread=True) as (
            editor,
            worker,
        ):
            worker.wait_for_a_request()
            worker.answer(characters=4 * PIPE_BYTES)
            editor.tell_to_end()

            assert wait_for_exit(child=editor.process) == ENDED_WITHOUT_CLEANUP
            worker.wait_for_its_end()

    @pytest.mark.skipif(sys.platform == 'win32', reason='SIGSTOP and SIGCONT are POSIX')
    def test_a_suspended_editor_keeps_its_worker(self):
        """While it is stopped the worker answers one request and starts the next."""
        with editor_with_a_watched_worker(requests=2, quits=True) as (editor, worker):
            worker.wait_for_a_request()
            os.kill(editor.process.pid, signal.SIGSTOP)
            try:
                _pid, status = os.waitpid(editor.process.pid, os.WUNTRACED)
                assert os.WIFSTOPPED(status)
                worker.answer(characters=1)
                worker.wait_for_a_request()
                worker.answer(characters=2)
            finally:
                os.kill(editor.process.pid, signal.SIGCONT)
            editor.tell_to_end()
            result = json.loads(required(editor.process.stdout, what="the editor's output").read())

            assert wait_for_exit(child=editor.process) == ExitCode.SUCCESS
            worker.wait_for_its_end()

        # 0: it ended by itself, at the shutdown message
        assert result == {'answers': [1, 2], 'worker_exit_code': 0}

    @pytest.mark.parametrize(('arguments', 'reason'), OFF_RUNS)
    def test_a_run_it_is_off_in_starts_no_process(self, arguments, reason):
        assert run_with_real_processes(*arguments) == nothing_started(reason=reason)

    def test_a_browser_starts_no_process(self):
        assert run_with_real_processes(browser=True) == nothing_started(reason=BROWSER_REASON)

    def test_with_no_engine_no_process_starts(self):
        assert run_with_real_processes(engine=False) == nothing_started(reason=NO_ENGINE_REASON)

    def test_the_whole_command_replays_its_demo_with_no_process(self):
        """The bug's reproduction (bugs/2026-11-24-bitmappy-starts-an-ai-worker-in-a-replay.md)."""
        exit_code, result = run_in_a_child(
            program=WHOLE_COMMAND_PROGRAM, argument=replay_arguments('--headless')
        )

        assert exit_code == ExitCode.SUCCESS
        assert result == {'started': 0}

    def test_a_recording_whose_request_got_no_answer_matches_without_the_ai(self, tmp_path):
        """Its replay's request starts no worker and shows why: text, which is never compared.

        Nothing answered as it was recorded (the AI service is nowhere), and it quit frames after
        asking. A recording whose request was answered diverges: the answer, which changed the
        canvas, is not recorded (bugs/2026-11-24-bitmappy-starts-an-ai-worker-in-a-replay.md).
        """
        recording = str(tmp_path / 'asked.jsonl.gz')
        _, recorded = run_in_a_child(
            program=ASKING_RUN_PROGRAM,
            argument=[*WINDOWED_ARGUMENTS, '--record-trace', recording],
        )
        exit_code, replayed = run_in_a_child(
            program=ASKING_RUN_PROGRAM, argument=['--headless', '--replay-trace', recording]
        )

        assert recorded['children'] == [1]
        (recorded_text,) = recorded['shown']
        assert recorded_text.startswith('Processing AI request')
        assert exit_code == ExitCode.SUCCESS
        assert replayed == {'shown': [off_message(reason=REPLAY_REASON)], 'children': [0]}


class TestKilledRealWorker:
    """A real worker killed while it writes a response: the editor goes on.

    Test gap that let the bug exist: every test of ``check_responses`` read a fake queue, and the
    real-worker tests killed an idle worker or ended the editor, never a worker in the middle of
    a message.
    """

    def test_a_worker_killed_in_the_middle_of_a_response_does_not_freeze_the_frame_loop(self):
        """The frame loop never waits for a response; the worker's end is reported, once.

        bugs/2026-12-28-the-editor-froze-when-the-ai-worker-was-killed-mid-result.md: the frame
        loop's read waited for ever for the rest of a response that would never come (the editor
        held the pipe's write end). The reader thread ends with the worker's end, and the next
        request starts a new worker.
        """
        exit_code, result = run_in_a_child(
            program=KILLED_MID_RESPONSE_PROGRAM,
            argument={'command_line': WINDOWED_ARGUMENTS, 'frame_seconds': FRAME_LOOP_SECONDS},
        )

        assert exit_code == ExitCode.SUCCESS
        assert result['first_bytes_arrived'] is True
        assert result['frame_loop_blocked'] is False
        assert result['frame_seconds'] < FRAME_LOOP_SECONDS
        assert result['reader_threads_after_the_kill'] == 0
        assert [error.split(' (')[0] for error in result['errors']] == [
            'The AI worker ended while the editor was waiting for it'
        ]
        # The cause is named in the platform's own words: CPython's POSIX pipe read reports the
        # cut-short message, Windows' named pipe reports the writer gone (PR #438, CI job 9272).
        cut_short_cause = (
            'BrokenPipeError' if sys.platform == 'win32' else 'got end of file during message'
        )
        assert cut_short_cause in result['errors'][0]
        assert result['shown'] == 'AI process not available'
        assert result['pending_requests'] == 0
        assert result['errors_after_a_second_check'] == 1
        assert result['errors_at_the_next_request'] == []
        assert result['new_worker'] is True
        assert result['new_reader_thread'] == 1
        assert result['pending_after_the_next_request'] == 1
        assert result['reader_threads_after_cleanup'] == 0
        assert result['children_after_cleanup'] == 0


# ---------------------------------------------------------------------------
# The response reader, and a worker that ends on its own
# ---------------------------------------------------------------------------


class ScriptedResponseSource:
    """A response queue whose ``get`` raises an error, as a pipe that ended does."""

    def __init__(self, error: BaseException) -> None:
        """Take the error to raise."""
        self.error = error

    def get(self, *, timeout: float | None = None) -> tuple[str, AIResponse]:
        """Raise the configured error (the read of a pipe that ended)."""
        del timeout
        raise self.error


def _manager_whose_reader_has_ended(error: BaseException) -> tuple[AIManager, StandInEditor]:
    """Build a manager whose response reader ended by itself with ``error``.

    Returns:
        The manager, and its editor.

    """
    editor = _editor()
    manager = _manager_with_queues(editor)
    reader = AIResponseReader(source=ScriptedResponseSource(error))
    manager.ai_response_reader = reader
    manager.arrived_responses = reader.arrived
    reader.start()
    wait_until(lambda: not reader.is_running, what='the reader thread to end')
    return manager, editor


class TestResponseReader:
    """The manager's use of the reader thread."""

    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_setup_closes_the_editors_write_end_and_starts_the_reader(self, fake_process_class):
        """The worker's copy is the only write end, and its responses are read on a thread."""
        manager = AIManager(_editor())

        manager.setup()

        assert _fake_responses(manager).editors_write_end_closed
        assert manager.ai_response_reader is not None
        assert manager.ai_response_reader.is_running
        assert manager.arrived_responses is manager.ai_response_reader.arrived
        manager.cleanup()
        assert manager.ai_response_reader is None
        assert manager.arrived_responses is None
        assert reader_threads() == []

    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_failed_setup_leaves_no_reader(self, fake_process_class):
        """Nothing of the setup is left running (the reader starts after the worker)."""
        fake_process_class.start_error = ValueError('cannot pickle the queue')
        manager = AIManager(_editor())

        with pytest.raises(ValueError, match='cannot pickle the queue'):
            manager.setup()

        assert (manager.ai_response_reader, manager.arrived_responses) == (None, None)
        assert reader_threads() == []

    def test_cleanup_stops_the_reader_before_it_closes_the_response_queue(self, mocker):
        """The reader's stop comes first: it ends a read before the queue goes, then the close."""
        manager = _manager_with_queues(_editor())
        steps: list[str] = []
        reader = AIResponseReader(source=_fake_responses(manager))
        manager.ai_response_reader = reader
        mocker.patch.object(reader, 'stop', side_effect=lambda: steps.append('stop') or True)
        mocker.patch.object(
            _fake_responses(manager), 'close', side_effect=lambda: steps.append('close')
        )

        manager.cleanup()

        assert steps == ['stop', 'close']

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_response_reader', 'did not end in 0.05 s'
    )
    def test_cleanup_closes_both_queues_when_the_reader_cannot_end(self, mocker):
        """A reader stuck in a read: its own stop closed the queue, and the manager's close agrees.

        The real reader, wired as ``setup`` wires it (``close_source`` is the response queue's
        ``close``), against a response queue whose read never ends. ``stop`` closes the queue under
        the read and reports; ``cleanup`` then still closes both queues and leaves nothing of the
        worker's channels behind (the bug record about the
        AI worker killed mid-result, dated 2026-12-28).
        """
        mocker.patch('bitmappy.ai_response_reader.STOP_JOIN_SECONDS', 0.05)
        mocker.patch('bitmappy.ai_response_reader.CLOSE_JOIN_SECONDS', 0.05)
        manager = _manager_with_queues(_editor())
        responses = StuckResponses()
        manager.ai_response_queue = responses
        requests = _fake_requests(manager)
        manager._start_reading_responses()
        assert responses.in_get.wait(timeout=5)

        manager.cleanup()

        assert responses.close_calls >= 1
        assert responses.closed is True
        assert requests.closed is True
        assert (manager.ai_response_queue, manager.ai_request_queue) == (None, None)
        responses.release.set()
        wait_until(lambda: reader_threads() == [], what='the stuck reader thread to end')

    def test_a_failed_setup_stops_a_reader_before_closing_the_queues(self, mocker):
        """The same order when a setup is abandoned after the reader started."""
        manager = _manager_with_queues(_editor())
        reader = AIResponseReader(source=_fake_responses(manager))
        manager.ai_response_reader = reader
        stop = mocker.patch.object(reader, 'stop', return_value=True)

        manager._abandon_worker_setup()

        stop.assert_called_once_with()
        assert (manager.ai_response_reader, manager.arrived_responses) == (None, None)

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'The AI worker ended while the editor'
    )
    @pytest.mark.parametrize(
        'error',
        [
            pytest.param(EOFError(), id='end-of-file'),
            pytest.param(OSError('got end of file during message'), id='cut-short'),
            pytest.param(AssertionError(), id='windows-assert'),
        ],
    )
    def test_a_worker_that_ended_is_reported_once_with_what_a_dead_worker_shows(
        self, error, caplog
    ):
        """The player is told as at any dead worker, and the requests it will not answer go."""
        manager, editor = _manager_whose_reader_has_ended(error)
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')

        with caplog.at_level(logging.ERROR, logger='game.tools.bitmappy.ai_integration'):
            manager.check_responses()
            manager.check_responses()

        reports = [
            message for message in caplog.messages if message.startswith('The AI worker ended')
        ]
        assert len(reports) == 1
        assert '1 request(s) get no answer' in reports[0]
        assert _text_box(editor).text == 'AI process not available'
        assert manager.pending_ai_requests == {}

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI response content is None'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'AI worker reported error: no credit'
    )
    @pytest.mark.expected_log(
        'WARNING', 'game.tools.bitmappy.ai_integration', 'AI request failed: no credit'
    )
    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'The AI worker ended while the editor'
    )
    def test_responses_that_arrived_before_the_end_are_processed_first(self):
        """The end is reported only once everything the worker wrote is handled."""
        manager, editor = _manager_whose_reader_has_ended(EOFError())
        manager.pending_ai_requests['request-1'] = AIRequestState(original_prompt='ball')
        reader = required(manager.ai_response_reader, what='the reader')
        reader.arrived.put(('request-1', AIResponse(content=None, error='no credit')))

        manager.check_responses()

        # The answer's own failure was shown, then the end replaced it
        assert _text_box(editor).text == 'AI process not available'
        assert manager.worker_end_reported
        assert manager.pending_ai_requests == {}

    def test_an_answer_that_waits_for_the_player_holds_the_report_back(self):
        """While a replace prompt waits nothing is read, and nothing is reported either."""
        manager, editor = _manager_whose_reader_has_ended(EOFError())
        editor.replacement_is_waiting = True

        manager.check_responses()

        assert not manager.worker_end_reported
        assert not _text_box(editor).text

    @pytest.mark.expected_log(
        'ERROR', 'game.tools.bitmappy.ai_integration', 'The AI worker ended while the editor'
    )
    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_the_next_request_starts_a_new_worker_after_one_ended(self, mocker, fake_process_class):
        """The player's next request is served: the old worker is cleaned up, a new one started."""
        manager = AIManager(_editor())
        manager.setup()
        first_process = _fake_process(manager)
        reader = required(manager.ai_response_reader, what='the reader')
        reader.end_reason = 'EOFError'

        class RunningProcess(FakeProcess):
            """The new worker: alive at the request, ended at the cleanup."""

            def __init__(
                self, *, target: object = None, args: tuple = (), daemon: bool = False
            ) -> None:
                super().__init__(target=target, args=args, daemon=daemon)
                self.alive_answers.append(True)

        mocker.patch.object(ai_manager_module.multiprocessing, 'Process', RunningProcess)

        manager.on_text_submit_event('a ball')

        second_process = _fake_process(manager)
        assert second_process is not first_process
        assert second_process.started
        assert manager.ai_response_reader is not reader
        assert manager.worker_end_reported is False
        assert len(_queued_requests(manager)) == 1
        manager.cleanup()

    @pytest.mark.usefixtures('live_run_with_the_ai_on')
    def test_a_running_worker_is_not_restarted_by_a_request(self, fake_process_class):
        """Only an ended worker is replaced."""
        manager = AIManager(_editor())
        manager.setup()
        process = _fake_process(manager)
        process.alive_answers.append(True)

        manager.on_text_submit_event('a ball')

        assert manager.ai_process is process
        assert len(_queued_requests(manager)) == 1
        manager.cleanup()
