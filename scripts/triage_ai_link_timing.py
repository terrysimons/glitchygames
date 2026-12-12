"""Triage plugin: time the AI link's control script against the game's quit, per test.

What it is: a pytest plugin, kept from the triage of the flaky
``tests/engine/test_engine_ai_connection.py::test_a_service_that_never_answers_leaves_the_game_running``
(bugs/2026-12-11-ai-link-stop-reported-stopped-with-its-thread-alive.md). For every test that
starts an AI link it records, in seconds since the link's ``start()``:

- ``link_start``: the engine starts the link (its thread starts at once), with the load average
  (None on Windows, which has none) and the wall-clock time;
- ``run_command_enter`` / ``run_command_return``: the link's thread runs ``ai-service.sh start``
  (fork, exec and the script itself);
- ``link_stop_enter`` / ``link_stop_return``: the teardown's ``AiLink.stop()`` and its bounded wait,
  with the state it left (``stopping`` means the thread still ran) and, if so, every thread's stack;
- ``engine_start_return``: ``GameEngine.start()`` returned (frames done, teardown done), with
  whether the control script had written its calls file by then, and when (wall clock);
- ``probe_launch``: the same control script launched three times from the main thread once the
  game has gone, so a launch's cost with no frame loop beside it can be compared;
- ``test_teardown``: each link's state as the test ends.

How to run it, from the repository root (it is imported as ``scripts.triage_ai_link_timing``)::

    export GLITCHYGAMES_TRIAGE_AI_LINK_LOG=timeline.jsonl
    PYTHONPATH=. env -u PYTEST_ADDOPTS uv run pytest -p scripts.triage_ai_link_timing -n 0
    tests/engine/test_engine_ai_connection.py --dummy-only

(the second and third lines are one command).

One JSON line per test goes to the file ``GLITCHYGAMES_TRIAGE_AI_LINK_LOG`` names (unset: nothing
is written). It changes nothing a test sees, unless ``GLITCHYGAMES_TRIAGE_AI_LINK_DELAY_SECONDS``
is set: then the link's thread waits that long before it launches the control script, standing in
for a loaded machine's late fork, exec or scheduling (fault injection, to show a timing
dependency deterministically). ``GLITCHYGAMES_TRIAGE_REPEAT=N`` runs every selected test N times
(parametrized as pytest-repeat does, which this repository does not have), so xdist can spread the
repetitions across workers.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from glitchygames import ai_link, clock, process
from glitchygames.engine import GameEngine

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

LOG_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_TRIAGE_AI_LINK_LOG'
DELAY_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_TRIAGE_AI_LINK_DELAY_SECONDS'
REPEAT_ENVIRONMENT_VARIABLE = 'GLITCHYGAMES_TRIAGE_REPEAT'
# How many times the control script is launched again once the game has gone
PROBE_LAUNCHES = 3


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Run each test ``GLITCHYGAMES_TRIAGE_REPEAT`` times, as separate items."""
    repetitions = int(os.environ.get(REPEAT_ENVIRONMENT_VARIABLE, '0') or 0)
    if repetitions > 1:
        metafunc.fixturenames.append('triage_repetition')
        metafunc.parametrize('triage_repetition', range(repetitions))


class Timeline:
    """The events of one test, in seconds since the first one (the link's start)."""

    def __init__(self) -> None:
        """Start with no events."""
        self.origin: float | None = None
        self.events: list[dict[str, object]] = []
        self.lock = threading.Lock()

    def note(self, name: str, **details: object) -> None:
        """Record one event, with the thread it happened on.

        Args:
            name: What happened.
            **details: What else to record with it.

        """
        now = clock.raw_counter_seconds()
        with self.lock:
            if self.origin is None:
                self.origin = now
            self.events.append({
                'event': name,
                'seconds': round(now - self.origin, 4),
                'thread': threading.current_thread().name,
                **details,
            })


def every_threads_stack() -> str:
    """Return every thread's current stack, as faulthandler prints it.

    Returns:
        The stacks' text.

    """
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as dump:
        faulthandler.dump_traceback(file=dump, all_threads=True)
        dump.seek(0)
        return dump.read()


def is_control_script_launch(*, command: object) -> bool:
    """Return whether a run_command call launches an AI service control script.

    Args:
        command: The call's command.

    Returns:
        Whether it runs ``ai-service.sh`` with its one argument, as the link does.

    """
    match command:
        case [str() as program, str()]:
            return Path(program).name == 'ai-service.sh'
        case _:
            return False


def timed_link_start(*, timeline: Timeline, links: list[ai_link.AiLink]) -> Callable[..., None]:
    """Wrap ``AiLink.start`` to note when it starts, and keep the link.

    Args:
        timeline: Where to note it.
        links: Where to keep the link.

    Returns:
        The wrapper.

    """
    real_start: Callable[[ai_link.AiLink], None] = ai_link.AiLink.start

    def start(self: ai_link.AiLink) -> None:
        links.append(self)
        load = None if sys.platform == 'win32' else os.getloadavg()[0]
        timeline.note('link_start', load=load, wall=str(clock.wall_clock_time()))
        real_start(self)

    return start


def timed_link_stop(*, timeline: Timeline) -> Callable[..., None]:
    """Wrap ``AiLink.stop`` to note its start and end, and the state it leaves.

    Args:
        timeline: Where to note them.

    Returns:
        The wrapper.

    """
    real_stop: Callable[[ai_link.AiLink], None] = ai_link.AiLink.stop

    def stop(self: ai_link.AiLink) -> None:
        timeline.note('link_stop_enter')
        real_stop(self)
        still_running = self.state is ai_link.LinkState.STOPPING
        timeline.note(
            'link_stop_return',
            state=self.state.value,
            stacks=every_threads_stack() if still_running else None,
        )

    return stop


def timed_run_command[**Parameters, Result](
    *, real_run_command: Callable[Parameters, Result], timeline: Timeline
) -> Callable[Parameters, Result]:
    """Wrap ``process.run_command`` to time a control script's launch, delaying it if asked.

    Args:
        real_run_command: The function wrapped.
        timeline: Where to note it.

    Returns:
        The wrapper, with the wrapped function's signature.

    """

    def run_command(*arguments: Parameters.args, **keywords: Parameters.kwargs) -> Result:
        control_script = is_control_script_launch(command=keywords.get('command'))
        if control_script:
            delay = float(os.environ.get(DELAY_ENVIRONMENT_VARIABLE, '0') or 0)
            if delay:
                timeline.note('injected_delay', seconds_injected=delay)
                clock.raw_sleep(delay)
            timeline.note('run_command_enter')
        try:
            return real_run_command(*arguments, **keywords)
        finally:
            if control_script:
                timeline.note('run_command_return')

    return run_command


def timed_engine_start(*, timeline: Timeline) -> Callable[..., object]:
    """Wrap ``GameEngine.start`` to note its return, and whether the control script had run.

    Args:
        timeline: Where to note it.

    Returns:
        The wrapper.

    """
    real_engine_start: Callable[..., object] = GameEngine.start

    def engine_start(self: GameEngine, *arguments: object, **options: object) -> object:
        try:
            return real_engine_start(self, *arguments, **options)
        finally:
            root = Path(os.environ.get(ai_link.INSTALL_ROOT_ENVIRONMENT_VARIABLE, ''))
            calls = root / 'control-calls'
            written = calls.exists()
            timeline.note(
                'engine_start_return',
                calls_file_exists_at_return=written,
                # The control script's write, on the wall clock: compare with link_start's wall
                calls_file_written_at=calls.stat().st_mtime if written else None,
            )

    return engine_start


@pytest.fixture(autouse=True)
def ai_link_timeline(monkeypatch: pytest.MonkeyPatch) -> Iterator[Timeline]:
    """Record the link's timeline for this test, and write it out at its end.

    Yields:
        The timeline.

    """
    timeline = Timeline()
    links: list[ai_link.AiLink] = []
    # The probes below launch through the real one: no timing, no injected delay
    real_run_command = process.run_command
    monkeypatch.setattr(ai_link.AiLink, 'start', timed_link_start(timeline=timeline, links=links))
    monkeypatch.setattr(ai_link.AiLink, 'stop', timed_link_stop(timeline=timeline))
    monkeypatch.setattr(
        process,
        'run_command',
        timed_run_command(real_run_command=real_run_command, timeline=timeline),
    )
    monkeypatch.setattr(GameEngine, 'start', timed_engine_start(timeline=timeline))
    yield timeline
    destination = os.environ.get(LOG_ENVIRONMENT_VARIABLE)
    if not links or not destination:
        return
    for _ in range(PROBE_LAUNCHES):
        started = clock.raw_counter_seconds()
        real_run_command(
            command=[str(links[0].locations.control_script), 'probe'],
            environment=ai_link.control_script_environment(),
            timeout_seconds=ai_link.START_TIMEOUT_SECONDS,
            capture_output=process.OutputCapture.TOGETHER,
        )
        timeline.note(
            'probe_launch', launch_seconds=round(clock.raw_counter_seconds() - started, 4)
        )
    timeline.note('test_teardown', link_states=[link.state.value for link in links])
    record = {
        # pytest's own variable: the node id, then the phase in brackets
        'nodeid': os.environ.get('PYTEST_CURRENT_TEST', '').rsplit(' ', 1)[0],
        'driver': os.environ.get('SDL_VIDEODRIVER', ''),
        'events': timeline.events,
    }
    with Path(destination).open('a', encoding='utf-8') as log:
        log.write(json.dumps(record) + '\n')
