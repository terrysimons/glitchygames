"""Child processes: ``run_command`` and ``start_command``, the engine's child-process launchers.

``run_command`` waits for its child: used by the determinism audit's replays
(glitchygames/replay/audit.py), a watched replay's restarts (glitchygames/replay/rebuild.py),
the replay pytest plugin (glitchygames/testing/replays.py) and the driver comparison's tools
(scripts/build_sdl_x11.py, scripts/driver_configurations.py). ``start_command`` does not: the test
suite's driver comparison (tests/driver_comparison.py) runs the suite on the native driver
alongside the dummy run, and ``stop_command`` ends that child with every process it started.
Children get an argument list, never a shell, with the environment in place before the child's
interpreter starts. ``run_command``'s child keeps every signal this process ignores (``nohup``);
``start_command``'s, in a session of its own, starts with the stop signals at their default
(``STOP_SIGNALS``), so ``stop_command``'s first signal reaches it however this process was
launched (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md). Each of a
``start_command`` child's streams names its own destination: standard output a file or a pipe
(``output``), standard error merged into it, a pipe or a file of its own (``errors``, with
``StartOptions.error_file``), standard input this process's or a pipe (``StartOptions``), as
scripts/ai_behaviour/paired.py's workers talk over pipes and log to a file.

The engine's child commands are its own command line with options changed, and the helpers here
are the one way they are changed (``without_option``, ``with_options_appended``): options are
added after the command's options and before any bare ``--``, after which nothing is an option.

``start_command``'s child outlives this process when it is killed, as no ``finally`` runs then.
With ``StartOptions.ends_with_this_process`` it does not, however this process ends: every
long-lived child with no other way to notice should have it (``WatchedChild``).

A child started through ``multiprocessing`` (Bitmappy's AI worker) is not started here, but ends
itself through here: it calls ``end_with_the_parent`` first, so a parent that was killed, and
cleaned nothing up, does not leave it running.

This module is a leaf: it imports only the standard library and two modules that do the same (no
engine, no pygame), so the pytest plugin can import it at configuration time.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import os
import signal
import subprocess  # ruff: ignore[suspicious-subprocess-import] — runs the engine's own game commands (argument list, no shell)
import sys
import threading
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NamedTuple, Protocol

from pydantic import BaseModel, ConfigDict, PlainValidator

from glitchygames.checks import required
from glitchygames.windows_job import KillOnCloseJob, WindowsJobError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from types import FrameType

    # A signal's handling, as signal.getsignal reports it (None: set outside Python)
    type SignalHandler = Callable[[int, FrameType | None], object] | int | signal.Handlers | None

# What run_command raises for a child that outlives its timeout (subprocess's own exception,
# named here so callers need not import subprocess)
TimeoutExpired = subprocess.TimeoutExpired
# What run_command returns (subprocess's own class, named here for callers' annotations)
CompletedProcess = subprocess.CompletedProcess
# What start_command returns (subprocess's own class, named here for callers' annotations)
RunningProcess = subprocess.Popen
# The signals the launchers defer while a child is created (_defer_signals): Ctrl-C and the
# terminating signals the engine turns into SystemExit (game_engine.TERMINATING_SIGNAL_NAMES),
# as this platform has them
DEFERRED_SIGNAL_NAMES = ('SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK')
# The signals stop_command sends first that a process can ignore (SIGKILL cannot be ignored):
# start_command's child starts with each at its default (_stop_signals_at_their_default)
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM)
# How long stop_command lets a child end on its own before killing it
STOP_GRACE_SECONDS = 10.0
# The program that ends a WatchedChild once this process has ended, run by this Python without the
# working directory on its path (-P)
WATCHER_MODULE = 'glitchygames.child_watcher'
# The line the watcher prints once no stop signal can end it
WATCHER_READY = 'ready'
# How long a child Windows would not take into a job may take to show that it was ending
ENDING_SECONDS = 1.0
# What a child end_with_the_parent ends exits with. Nobody is left to read it
PARENT_ENDED_EXIT_STATUS = 1
# How often stop_command looks again whether a stopped child's process group is gone
GROUP_LOOK_SECONDS = 0.01
# ps, by its full path (macOS and Linux keep it in /bin), to name a group's members in an error
PROCESS_LISTER = '/bin/ps'
# The fields of each row _list_group asks ps for: pid, process group, state, command line
GROUP_LISTING_FIELDS = 4
# ps's state letter for a zombie: a process that has exited and waits for its parent to reap it
ZOMBIE_STATE = 'Z'

LOG = logging.getLogger(__name__)


def is_zombie_state(state: str) -> bool:
    """Tell whether a ``ps`` state is a zombie's (it has exited: it runs nothing).

    The one rule ``stop_command`` and the test suite's child-process guard both judge by.

    Args:
        state: ``ps``'s ``stat`` (its first letter is the state; the rest are flags).

    Returns:
        True for a zombie.

    """
    return state.startswith(ZOMBIE_STATE)


class GroupMember(NamedTuple):
    """One process of a process group, as ``ps`` lists it."""

    pid: int
    state: str
    command: str


class ParentProcess(Protocol):
    """What ``end_with_the_parent`` needs of the parent (``multiprocessing.parent_process()``)."""

    def join(self) -> None:
        """Wait, with no limit, until the process has ended."""
        ...


class NotAChildProcessError(RuntimeError):
    """``end_with_the_parent`` was called in a process ``multiprocessing`` did not start."""


class ProcessGroupSurvivedError(RuntimeError):
    """A stopped child, or its process group, still runs a grace after it was killed."""


class ChildWatcherError(RuntimeError):
    """The watcher of a child that ends with this process did not start, so nor did the child."""


class WatchedChild(subprocess.Popen[str]):
    """A child that ends with this process, however this process ends (SIGKILL included).

    ``start_command`` returns one with ``StartOptions.ends_with_this_process``. It is this
    process's own child, as any other is: its pid, exit status and pipes are its own.

    On POSIX a second process watches this one (glitchygames/child_watcher.py). It leads the
    group the child is started in and holds the reading end of a pipe only this process writes.
    The system closes that pipe when this process ends, whatever ended it, and the watcher then
    stops the group: SIGTERM, up to STOP_GRACE_SECONDS for the child to end, SIGKILL.

    - The watcher is ready before the child exists, and the child is in the group before its
      program runs, so there is no moment when a killed process leaves it.
    - The group is killed while its leader, the watcher, is running or not yet reaped. Its id
      cannot be given to another process meanwhile. ``stop_command`` then only looks whether it is
      gone, and kills what it still finds a grace later (``_empty_the_group`` has the one window
      this leaves, for any child).
    - A watcher that dies stops nothing. The child runs on, and ``stop_command`` still stops it;
      but if this process is then killed as well, the child is left.
    - A child that leaves the group (``setsid``) is out of the watcher's reach, so it is left when
      this process is killed. ``stop_command`` still stops it, but not the children it starts in
      its own new group: they are out of reach of both.
    - A copy of this process made by ``os.fork`` with no exec (``multiprocessing``'s ``fork``)
      holds the pipe too, so the child then runs until that has ended as well.

    On Windows the child is in a job object that only this process holds (``KillOnCloseJob``):
    Windows ends the job's processes when its last handle closes. The child joins it just after it
    starts. What it started before that is never in the job, and a process killed in that instant
    leaves the child. Windows can start a process suspended, but ``subprocess`` gives no way to
    resume it. A virtual environment's ``python.exe`` starts the real Python as its own child, in
    far longer than the joining takes.

    Attributes:
        watcher: The watching process, the leader of the child's group (POSIX; else None).
        job: The job the child is in (Windows; else None).

    """

    watcher: subprocess.Popen[str] | None = None
    job: KillOnCloseJob | None = None


class StartOffTheMainThreadError(RuntimeError):
    """``start_command`` was called from a thread other than the main one (it started nothing).

    A child gets the stop signals at their default only through handlers set for its start, and
    only the main thread can set one (``_stop_signals_at_their_default``). The refusal does not
    depend on the dispositions, so the suite sees a caller off the main thread on its first run,
    however the run was launched.
    """


class OutputCapture(StrEnum):
    """What ``run_command`` does with a child's standard output and error.

    Attributes:
        NONE: Neither is captured: the child writes to this process's.
        TOGETHER: Both are captured together, in the result's ``stdout``.
        APART: Each is captured on its own, in ``stdout`` and ``stderr`` (a child whose
            standard output is a listing: ``glitchygames unmeasured``'s).

    """

    NONE = 'none'
    TOGETHER = 'together'
    APART = 'apart'


class ErrorOutput(StrEnum):
    """Where a child ``start_command`` starts writes its standard error.

    Attributes:
        WITH_OUTPUT: Merged into its standard output, wherever that goes: the ``output`` file,
            or the output pipe when ``output`` is None.
        PIPED: To a pipe of its own, read from the process's ``stderr`` (a child whose
            standard error is a channel: Chrome prints its DevTools address there).
        TO_FILE: To a file of its own, ``StartOptions.error_file`` (a child whose standard
            output is a pipe of answers, its standard error a log: paired.py's workers).

    """

    WITH_OUTPUT = 'with-output'
    PIPED = 'piped'
    TO_FILE = 'to-file'


# The subprocess setting (stderr) that makes each ErrorOutput but TO_FILE (whose setting is the
# file itself: _error_stream)
ERROR_STREAMS: dict[ErrorOutput, int] = {
    ErrorOutput.WITH_OUTPUT: subprocess.STDOUT,
    ErrorOutput.PIPED: subprocess.PIPE,
}
# The subprocess settings (stdout, stderr) that make each capture
OUTPUT_STREAMS: dict[OutputCapture, tuple[int | None, int | None]] = {
    OutputCapture.NONE: (None, None),
    OutputCapture.TOGETHER: (subprocess.PIPE, subprocess.STDOUT),
    OutputCapture.APART: (subprocess.PIPE, subprocess.PIPE),
}


class ChildStreams(BaseModel):
    """Where a launched child's standard streams go (``subprocess.Popen``'s stdin, stdout, stderr).

    Attributes:
        standard_input: ``subprocess.PIPE`` when the launcher writes it, None for this process's.
        standard_output: ``OUTPUT_STREAMS``' first entry for the launcher's ``OutputCapture``.
        standard_error: Its second entry.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    standard_input: int | None = None
    standard_output: int | None = None
    standard_error: int | None = None


class FileWithDescriptor(Protocol):
    """A file the child can write to: what ``subprocess`` needs of one, a real descriptor.

    An open file (``open()``, ``Path.open()``), a ``tempfile.TemporaryFile`` or
    ``NamedTemporaryFile``, a binary file: anything whose ``fileno()`` names an open descriptor.
    ``start_command``'s ``output`` and ``StartOptions.error_file`` both take one, and both are
    checked by ``require_a_descriptor`` before anything starts (an ``io.StringIO`` has
    ``fileno`` but no descriptor, so it is refused).
    """

    def fileno(self) -> int:
        """Return the file's descriptor (``OSError`` or ``ValueError`` when it has none)."""
        ...


def require_a_descriptor[File: FileWithDescriptor](value: File) -> File:
    """Check that a file for a child has a real descriptor; return it unchanged.

    Asks the file for its descriptor, as ``subprocess`` will: an object without ``fileno``, an
    in-memory file (``io.StringIO``) or a closed one is refused here, before anything starts. A
    ``tempfile.SpooledTemporaryFile`` is moved to disk by the call (its ``rollover``), which is
    what the child needs anyway: it can only write to a descriptor.

    Args:
        value: The file.

    Returns:
        The same file.

    Raises:
        ValueError: If it has no descriptor.

    """
    try:
        value.fileno()
    except (AttributeError, OSError, ValueError) as refusal:
        # AttributeError: no fileno at all (the types rule that out; an untyped caller may not);
        # io.UnsupportedOperation (an in-memory file) is both OSError and ValueError; a closed
        # file raises ValueError
        message = f'a file for a child needs a real descriptor; {type(value).__name__}: {refusal}'
        raise ValueError(message) from refusal
    return value


# StartOptions' error_file: a file checked by require_a_descriptor, not by isinstance (a
# runtime-checkable Protocol misses NamedTemporaryFile's delegated fileno and admits StringIO)
type ErrorFile = Annotated[FileWithDescriptor, PlainValidator(require_a_descriptor)]


class StartOptions(BaseModel):
    """What else ``start_command`` sets up for a child (the defaults: nothing).

    For a long-lived child this process talks to (scripts/ai_behaviour/paired.py's workers).
    Where its standard output and error go is ``start_command``'s ``output`` and ``errors``.

    Attributes:
        input_piped: The child's standard input is a pipe this process writes (the returned
            process's ``stdin``); False leaves it this process's.
        error_file: The file the child's standard error goes to with
            ``errors=ErrorOutput.TO_FILE``, and only then (``FileWithDescriptor``, checked when
            the options are made). Here rather than a parameter, to keep ``start_command``
            within ruff's argument limit.
        working_directory: The child's working directory (None: this process's).
        ends_with_this_process: The child is stopped when this process ends, however it ends
            (``WatchedChild``). For a program that runs until stopped and cannot notice that its
            starter is gone. Three things differ. Its group is in this process's session, not a
            session of its own (a terminal's Ctrl-C still reaches only this process). Its
            standard input is empty unless piped, as a read from the terminal would suspend it.
            What it leaves in its group when it ends is killed with no grace. On POSIX it needs
            ``sys.executable`` to be Python, so not a frozen app.

    """

    model_config = ConfigDict(frozen=True, extra='forbid')

    input_piped: bool = False
    ends_with_this_process: bool = False
    error_file: ErrorFile | None = None
    working_directory: Path | None = None


# start_command's default: no pipes, this process's working directory (frozen, so shared safely)
DEFAULT_START_OPTIONS = StartOptions()


def child_streams(*, capture_output: OutputCapture, writes_input: bool) -> ChildStreams:
    """Return the streams of a child whose output is captured as asked, its input piped or not.

    Returns:
        The streams.

    """
    standard_output, standard_error = OUTPUT_STREAMS[capture_output]
    return ChildStreams(
        standard_input=subprocess.PIPE if writes_input else None,
        standard_output=standard_output,
        standard_error=standard_error,
    )


# Arguments after a bare -- are not options: appended options go before it
END_OF_OPTIONS = '--'


def split_at_end_of_options(*, arguments: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split a command line before its first bare ``--``.

    Args:
        arguments: A command line.

    Returns:
        The arguments before the ``--``, and the ``--`` with everything after it (empty when
        there is none).

    """
    if END_OF_OPTIONS in arguments:
        index = list(arguments).index(END_OF_OPTIONS)
        return list(arguments[:index]), list(arguments[index:])
    return list(arguments), []


def without_option(*, arguments: Sequence[str], option: str, takes_value: bool) -> list[str]:
    """Return ``arguments`` without any occurrence of a long option before a bare ``--``.

    Args:
        arguments: A command line.
        option: The option, e.g. ``--replay-trace``.
        takes_value: True for an option given as ``option VALUE`` or ``option=VALUE`` (both
            removed); False for a flag.

    Returns:
        The other arguments, in order (after a ``--``, all of them).

    """
    options, rest = split_at_end_of_options(arguments=arguments)
    kept: list[str] = []
    skips_next = False
    for argument in options:
        if skips_next:
            skips_next = False
            continue
        if argument == option:
            skips_next = takes_value
            continue
        if takes_value and argument.startswith(f'{option}='):
            continue
        kept.append(argument)
    return [*kept, *rest]


def with_options_appended(*, arguments: Sequence[str], appended: Sequence[str]) -> list[str]:
    """Return ``arguments`` with ``appended`` added after its options (before a bare ``--``).

    Args:
        arguments: A command line.
        appended: Options and their values, in order.

    Returns:
        The command line.

    """
    options, rest = split_at_end_of_options(arguments=arguments)
    return [*options, *appended, *rest]


def run_command(  # ruff: ignore[too-many-arguments] - the engine's one launcher: command, environment, timeout, capture, directory, input (keyword-only)
    *,
    command: Sequence[str],
    environment: Mapping[str, str],
    timeout_seconds: float | None,
    capture_output: OutputCapture = OutputCapture.NONE,
    working_directory: Path | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command (an argument list, never a shell) as a child process and wait for it.

    The engine's one child-process launcher: the audit's replays use it, so do a watched
    replay's restarts (glitchygames/replay/rebuild.py), the replay pytest plugin and the
    end-to-end audit tests.

    Args:
        command: The program and its arguments.
        environment: The child's whole environment, in place before its interpreter starts.
        timeout_seconds: Kill the child (TimeoutExpired) after this long; None waits for as long
            as it runs (a restarted watched replay, glitchygames/replay/rebuild.py).
        capture_output: What is captured of the child's standard output and error
            (``OutputCapture``: none, together in ``stdout``, or apart in ``stdout`` and
            ``stderr``).
        working_directory: The child's working directory (None: this process's), e.g. a
            build's directory for SDL's configure script (scripts/build_sdl_x11.py).
        input_text: Written to the child's standard input, which is then closed (git reading
            paths with ``--stdin``: glitchygames/code_tree.py); None leaves the child this
            process's standard input.

    Returns:
        The finished process (``returncode``; ``stdout`` when captured, else None; ``stderr``
        when captured apart, else None).

    The child is this process's until it is reaped (``_run_owned_child``): however the wait
    ends early (a signal's SystemExit, Ctrl-C), the child is stopped gently and reaped before
    the exception goes on. ``subprocess.run`` killed it on Ctrl-C and never reaped it
    (bugs/2026-11-20-process-stop-tests-failed-under-load.md).

    """

    def wait_for_its_output(child: subprocess.Popen[str]) -> subprocess.CompletedProcess[str]:
        try:
            output, error = child.communicate(input=input_text, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            # At its timeout the child is killed at once, as subprocess.run kills it
            # (run_command_stopped_at_timeout stops it gently); communicate reaps it and
            # collects what it wrote
            child.kill()
            child.communicate()
            raise
        return subprocess.CompletedProcess(
            args=list(command), returncode=child.returncode, stdout=output, stderr=error
        )

    return _run_owned_child(
        command=command,
        environment=environment,
        working_directory=working_directory,
        streams=child_streams(capture_output=capture_output, writes_input=input_text is not None),
        wait=wait_for_its_output,
    )


def run_command_stopped_at_timeout(
    *,
    command: Sequence[str],
    environment: Mapping[str, str],
    timeout_seconds: float,
    working_directory: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command as ``run_command`` does, its output not captured, stopping it gently.

    For a child that may start children of its own (a game given ``--verify`` or ``--measure``
    replays each recording in one): a child still running after ``timeout_seconds`` is asked to
    stop first (SIGTERM; on Windows, terminated), so its engine can stop and reap its own
    children as it ends (``exit_on_signal``), and is killed only if it is still running after
    STOP_GRACE_SECONDS. ``run_command`` kills a child at once, which would leave such a
    grandchild running. The child is stopped the same way, and reaped, however this process
    stops waiting (a signal's SystemExit, Ctrl-C), as ``run_command``'s is (``_run_owned_child``).

    Args:
        command: The program and its arguments.
        environment: The child's whole environment, in place before its interpreter starts.
        timeout_seconds: Stop the child (TimeoutExpired) after this long.
        working_directory: The child's working directory (None: this process's).

    Returns:
        The finished process (``returncode``; ``stdout`` and ``stderr`` None: the child writes
        to this process's). A child that outlived ``timeout_seconds`` raises ``TimeoutExpired``
        once it is stopped and reaped.

    """

    def wait_for_it(child: subprocess.Popen[str]) -> subprocess.CompletedProcess[str]:
        # The timeout's TimeoutExpired stops it gently, as any other early end does
        returncode = child.wait(timeout=timeout_seconds)
        return subprocess.CompletedProcess(args=list(command), returncode=returncode)

    return _run_owned_child(
        command=command,
        environment=environment,
        working_directory=working_directory,
        streams=child_streams(capture_output=OutputCapture.NONE, writes_input=False),
        wait=wait_for_it,
    )


def _run_owned_child[Finished](
    *,
    command: Sequence[str],
    environment: Mapping[str, str],
    working_directory: Path | None,
    streams: ChildStreams,
    wait: Callable[[subprocess.Popen[str]], Finished],
) -> Finished:
    """Start a child and wait for it, holding it until it is reaped: the launchers' one path.

    ``run_command`` and ``run_command_stopped_at_timeout`` differ only in how they wait
    (``wait``). However ``wait`` ends early (its timeout, a signal's SystemExit, Ctrl-C), the
    child is stopped and reaped (``stop_and_reap``) before the exception goes on, so this
    process never returns or exits with its child running or unreaped.

    A signal that arrives while the child is being created (inside ``subprocess.Popen``, after
    the fork) would raise before anything holds the child, leaving it running. So, on the main
    thread (the only one that can set handlers), SIGINT and the terminating signals that have a
    handler are deferred while ``Popen`` runs (``_defer_signals``), and handled, by the handlers
    they had, once the child is held (``_handle_deferred_signals``): their handlers are put back
    on every path. An ignored signal is left ignored, so the child still starts with it ignored
    (``nohup``); exec resets the deferral's own handler to the default in the child.

    Limitation: the child alone is stopped, not its process group (it shares this process's, so
    a terminal's Ctrl-C reaches it too). A grandchild the child started is stopped by the
    child's own teardown (a game's engine reaps its children on SIGTERM: ``exit_on_signal``),
    and is left running only when the child had to be killed after the grace, or when
    ``run_command`` kills it at its timeout. In the test suite the child-process guard
    (tests/child_process_guard.py) fails a test that leaves one.

    Args:
        command: The program and its arguments.
        environment: The child's whole environment.
        working_directory: The child's working directory (None: this process's).
        streams: Where its standard input, output and error go (``child_streams``).
        wait: Waits for the held child and returns what the launcher returns.

    Returns:
        What ``wait`` returned.

    """
    received: list[int] = []
    deferred = _defer_signals(received=received)
    try:
        child = subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] — sys.executable with a game's command line plus fixed flags, as an argument list (no shell)
            list(command),
            env=dict(environment),
            stdin=streams.standard_input,
            stdout=streams.standard_output,
            stderr=streams.standard_error,
            text=True,
            cwd=working_directory,
        )
    except BaseException:
        # Not started: nothing to stop; a signal received meanwhile is still handled
        _handle_deferred_signals(deferred=deferred, received=received)
        raise
    # Closes the child's pipes on every path (the child is reaped by then)
    with child:
        try:
            _handle_deferred_signals(deferred=deferred, received=received)
            return wait(child)
        except BaseException:
            stop_and_reap(process=child)
            raise


def _defer_signals(*, received: list[int]) -> dict[int, SignalHandler]:
    """Make SIGINT and the terminating signals record themselves instead of being handled.

    Only on the main thread (elsewhere handlers can't be set: nothing is deferred), and only
    the signals that are handled (an ignored one stays ignored, and one with a handler set
    outside Python, which ``getsignal`` reports as None, is left alone).

    Args:
        received: Where each deferred signal is recorded as it arrives.

    Returns:
        The handlers replaced, by signal, for ``_handle_deferred_signals`` to put back.

    """
    if threading.current_thread() is not threading.main_thread():
        return {}

    def record(signal_number: int, _frame: FrameType | None) -> None:
        received.append(signal_number)

    deferred: dict[int, SignalHandler] = {}
    for name in DEFERRED_SIGNAL_NAMES:
        signal_number = getattr(signal, name, None)
        if signal_number is None:
            continue
        handler = signal.getsignal(signal_number)
        if handler is None or handler == signal.SIG_IGN:
            continue
        signal.signal(signal_number, record)
        deferred[signal_number] = handler
    return deferred


def _handle_deferred_signals(*, deferred: dict[int, SignalHandler], received: list[int]) -> None:
    """Put back the handlers ``_defer_signals`` replaced, then raise each signal it recorded.

    Each signal is raised again once (``signal.raise_signal``), in the order it first arrived,
    so its own handler handles it now as it would have then: KeyboardInterrupt for Ctrl-C,
    the engine's SystemExit for SIGTERM, the default action where that was the handling.

    Args:
        deferred: The handlers replaced, by signal.
        received: The signals that arrived while deferred.

    """
    for signal_number, handler in deferred.items():
        signal.signal(signal_number, handler)
    for signal_number in dict.fromkeys(received):
        signal.raise_signal(signal_number)


def stop_and_reap(*, process: subprocess.Popen[str]) -> None:
    """Ask a child to stop, kill it if it is still running after STOP_GRACE_SECONDS, reap it.

    The child alone (``stop_command`` stops a child started in a session of its own with its
    whole group, and a Windows child with this). SIGTERM lets a game end through its engine's
    teardown, which stops and reaps the children it is waiting for. Interrupted during the
    grace (a second Ctrl-C), the child is killed and reaped before the interruption goes on.
    A child that has already ended is only reaped.

    Args:
        process: The child.

    """
    process.terminate()
    try:
        process.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    except BaseException:
        process.kill()
        process.wait()
        raise


def end_with_the_parent(
    *,
    parent: ParentProcess | None = None,
    end_this_process: Callable[[int], object] = os._exit,
) -> threading.Thread:
    """End this process as soon as its parent has ended, however the parent ended.

    For a child ``multiprocessing`` started, which calls it before anything else. A parent that
    is killed, or crashes outside Python, runs no cleanup, and ``daemon=True`` does not help: it
    is the parent that stops its daemon children, as it exits. Such a child ran on for good
    (bugs/2026-12-15-a-killed-bitmappy-leaves-its-ai-worker-running.md).

    A daemon thread waits for the parent, as the main thread may be waiting for something else
    (an answer that takes minutes). It ends the process at once (``os._exit``): an ordinary exit
    waits until everything put on a queue is read, and the reader is gone. Nothing is cleaned up,
    so it is only for a child whose work is worth nothing without its parent. The thread logs
    nothing: a log nobody reads can block, and the process would then stay.

    Two limits:

    - The child's own children are not ended: one still running goes on without a parent.
    - With the ``fork`` start method, a sibling forked after this child holds a copy of the pipe
      that shows the parent's end, so this child stays until that sibling has ended too. ``spawn``
      and ``forkserver`` give a sibling no copy.

    A parent that is only suspended has not ended. A normal quit is unchanged: the child ends
    before its parent does.

    Never in a game, an editor or a browser page: each is a process of its own, with no
    ``multiprocessing`` parent, and is refused.

    Args:
        parent: The parent. None is ``multiprocessing.parent_process()``.
        end_this_process: Ends this process with a status, and does not return.

    Returns:
        The waiting thread.

    Raises:
        NotAChildProcessError: If this process has no ``multiprocessing`` parent (no thread is
            started).

    """
    watched = multiprocessing.parent_process() if parent is None else parent
    if watched is None:
        message = (
            'end_with_the_parent is for a child that multiprocessing started, and this process '
            'is not one: it would have no parent to wait for'
        )
        raise NotAChildProcessError(message)

    def wait_then_end() -> None:
        watched.join()
        end_this_process(PARENT_ENDED_EXIT_STATUS)

    thread = threading.Thread(target=wait_then_end, name='end-with-the-parent', daemon=True)
    thread.start()
    return thread


def start_command(
    *,
    command: Sequence[str],
    environment: Mapping[str, str],
    output: FileWithDescriptor | None,
    errors: ErrorOutput = ErrorOutput.WITH_OUTPUT,
    options: StartOptions = DEFAULT_START_OPTIONS,
) -> subprocess.Popen[str]:
    """Start a command (an argument list, never a shell) as a child process; do not wait.

    The child of a process that is killed runs on, unless ``options.ends_with_this_process``.

    On POSIX the child leads a session of its own, so ``stop_command`` can end it with every
    process it started (a pytest run's xdist workers), and a terminal's Ctrl-C reaches only this
    process, which then stops the child.

    Args:
        command: The program and its arguments.
        environment: The child's whole environment, in place before its interpreter starts.
        output: Where the child's standard output goes: an open file (``FileWithDescriptor``),
            or None for a pipe this process reads (the returned process's ``stdout``).
        errors: Where the child's standard error goes (``ErrorOutput``): merged into its
            standard output wherever that goes, to a pipe of its own (the returned process's
            ``stderr``), or to ``options.error_file``. With ``output=None`` and
            ``ErrorOutput.PIPED`` the child has two output pipes: drain both (``communicate()``,
            or a reader for each), or a child that fills the unread one blocks.
        options: A pipe to the child's standard input, its error file, its working directory
            and whether it ends with this process (``StartOptions``; by default none, this
            process's directory, and no).

    Returns:
        The running process (``wait()`` for its ``returncode``).

    Raises:
        StartOffTheMainThreadError: If called from a thread other than the main one (nothing is
            started).

    The child starts with the stop signals (``STOP_SIGNALS``: SIGINT, SIGTERM) at their default,
    whatever this process had, so ``stop_command``'s first signal is acted on. A run launched
    with ``cmd &`` by a shell without job control starts with SIGINT ignored (POSIX), and the
    child would inherit that: a SIGINT-first stop then did nothing, and only the SIGTERM a grace
    later ended a pytest run, its workers without their cleanup
    (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md). In its own session the
    child never gets a terminal's Ctrl-C, so an ignored SIGINT protected it from nothing. This
    process keeps ignoring them (``_stop_signals_at_their_default``).

    Main thread only: called from any other thread it starts nothing and raises
    ``StartOffTheMainThreadError``, whatever this process ignores. Only the main thread can set
    the handlers the reset needs, and a refusal only while a stop signal is ignored would show
    only in runs launched with ``cmd &``, which the test harness refuses.

    ``errors=ErrorOutput.TO_FILE`` without ``options.error_file``, or an error file with another
    ``errors``, raises ValueError before anything starts (``_error_stream``), as does an
    ``output`` without a real descriptor (``require_a_descriptor``).

    """
    if threading.current_thread() is not threading.main_thread():
        message = (
            f'start_command runs on the main thread only, and was called from thread '
            f'{threading.current_thread().name!r}: it starts its child with the stop signals at '
            'their default through handlers, which only the main thread can set'
        )
        raise StartOffTheMainThreadError(message)
    error_stream = _error_stream(errors=errors, error_file=options.error_file)
    output_stream = subprocess.PIPE if output is None else require_a_descriptor(output).fileno()
    with _stop_signals_at_their_default():
        if options.ends_with_this_process:
            return _start_watched_child(
                command=command,
                environment=environment,
                streams=ChildStreams(
                    standard_input=subprocess.PIPE if options.input_piped else subprocess.DEVNULL,
                    standard_output=output_stream,
                    standard_error=error_stream,
                ),
                working_directory=options.working_directory,
            )
        return subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] — sys.executable with the suite's own command line plus fixed flags, as an argument list (no shell)
            list(command),
            env=dict(environment),
            stdin=subprocess.PIPE if options.input_piped else None,
            stdout=output_stream,
            stderr=error_stream,
            text=True,
            cwd=options.working_directory,
            # POSIX only (Windows ignores it): stop_command terminates a Windows child alone
            start_new_session=True,
        )


def _start_watched_child(
    *,
    command: Sequence[str],
    environment: Mapping[str, str],
    streams: ChildStreams,
    working_directory: Path | None,
) -> WatchedChild:
    """Start a child that ends with this process (``WatchedChild``), its watcher or job first.

    Anything raised once the watcher or the job exists (a command that is not there, Ctrl-C)
    ends it, with the child if it was started.

    Args:
        command: The program and its arguments.
        environment: The child's whole environment.
        streams: Where its standard input, output and error go.
        working_directory: The child's working directory (None: this process's).

    Returns:
        The child.

    """

    def start(*, process_group: int | None) -> WatchedChild:
        return WatchedChild(
            list(command),
            env=dict(environment),
            stdin=streams.standard_input,
            stdout=streams.standard_output,
            stderr=streams.standard_error,
            text=True,
            cwd=working_directory,
            process_group=process_group,
        )

    if sys.platform == 'win32':
        job = KillOnCloseJob()
        try:
            child = start(process_group=None)
        except BaseException:
            job.close()
            raise
        child.job = job
        try:
            _put_in_the_job(child=child, job=job)
        except BaseException:
            child.kill()
            stop_command(process=child)
            raise
        return child
    watcher = _start_the_watcher()
    try:
        child = start(process_group=watcher.pid)
        child.watcher = watcher
        # Only so that the watcher sees when the child has ended: it signals the group alone
        watcher_input = required(watcher.stdin, what="the watcher's standard input")
        watcher_input.write(f'{child.pid}\n')
        watcher_input.flush()
    except BaseException:
        _kill_the_watched_group(watcher=watcher)
        raise
    return child


def _put_in_the_job(*, child: WatchedChild, job: KillOnCloseJob) -> None:
    """Put a child just started in its job (Windows), unless it has ended already.

    Windows refuses a process that has ended, or is ending. Its exit status is then its caller's
    to read, as any other child's is.

    Args:
        child: The child.
        job: The job.

    Raises:
        WindowsJobError: If Windows refuses a child that runs on.

    """
    try:
        job.add(process_id=child.pid)
    except WindowsJobError:
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=ENDING_SECONDS)
        if child.poll() is None:
            raise


def _start_the_watcher() -> subprocess.Popen[str]:
    """Start the process that outlives this one to stop its child, and wait until it is ready.

    Ready, it ignores the stop signals the group is sent.

    Returns:
        The watcher: the leader of a group of its own, in this process's session.

    """
    watcher = subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] - this Python with fixed arguments, as an argument list (no shell)
        [sys.executable, '-P', '-m', WATCHER_MODULE, str(STOP_GRACE_SECONDS)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        process_group=0,
    )
    try:
        _wait_until_the_watcher_is_ready(watcher=watcher)
    except BaseException:
        _kill_the_watched_group(watcher=watcher)
        raise
    return watcher


def _wait_until_the_watcher_is_ready(*, watcher: subprocess.Popen[str]) -> None:
    """Wait for the watcher to say that no stop signal can end it.

    Args:
        watcher: The watcher, just started.

    Raises:
        ChildWatcherError: If it ended before it was ready (its errors are in the message).

    """
    answers = required(watcher.stdout, what="the watcher's standard output")
    if answers.readline().strip() != WATCHER_READY:
        errors = required(watcher.stderr, what="the watcher's standard error").read()
        message = f'the watcher did not start, so nor did the child: {errors}'
        raise ChildWatcherError(message)


def _kill_the_watched_group(*, watcher: subprocess.Popen[str]) -> None:
    """Kill a watcher with everything left in the group it leads, and reap it (POSIX).

    The group's id is the watcher's pid, which is its own until it is reaped here, so this is
    safe with a watcher that died long ago too.

    Args:
        watcher: The watcher, not reaped yet.

    """
    # A group of zombies only: macOS refuses the signal (_empty_the_group)
    with contextlib.suppress(PermissionError, ProcessLookupError):
        os.killpg(watcher.pid, signal.SIGKILL)
    # It ends: it leads the group just killed, as this user, and cannot leave it
    watcher.wait()
    _close_the_pipes(process=watcher)


def _error_stream(*, errors: ErrorOutput, error_file: FileWithDescriptor | None) -> int:
    """Return ``subprocess``'s stderr setting for ``errors``, the file's descriptor for ``TO_FILE``.

    Returns:
        ``subprocess.STDOUT``, ``subprocess.PIPE``, or the error file's descriptor.

    Raises:
        ValueError: If ``TO_FILE`` has no error file, or an error file comes with another
            ``errors``: the one combination of the two the types cannot rule out.

    """
    if errors is ErrorOutput.TO_FILE:
        if error_file is None:
            message = 'start_command: errors=ErrorOutput.TO_FILE needs options.error_file'
            raise ValueError(message)
        return error_file.fileno()
    if error_file is not None:
        message = (
            f'start_command: options.error_file is used only with errors=ErrorOutput.TO_FILE, '
            f'not {errors.name}'
        )
        raise ValueError(message)
    return ERROR_STREAMS[errors]


def _ignore_while_starting(_signal_number: int, _frame: FrameType | None) -> None:
    """Catch a stop signal while a child is created, doing nothing, as ignoring it would."""


@contextlib.contextmanager
def _stop_signals_at_their_default() -> Generator[None]:
    """Catch each stop signal this process ignores for the block, then ignore it again.

    exec keeps an ignored signal ignored in the new program but resets a caught one to its
    default (POSIX), so a child created in the block starts with every ``STOP_SIGNALS`` entry at
    its default, and a Python child installs its own handling (KeyboardInterrupt for SIGINT).
    The handler does nothing, so a stop signal arriving here meanwhile is still ignored in
    effect. Not ``preexec_fn``, which runs Python in the forked child and is unsafe while other
    threads run (an xdist worker's, the engine's); and ``subprocess``'s ``restore_signals``
    resets only SIGPIPE, SIGXFZ and SIGXFSZ. Main thread only (``start_command`` checks).

    The window, one ``Popen`` long, is process-wide, and two things differ in it:
    - Another thread sees the do-nothing handler, not SIG_IGN: ``signal.getsignal`` reports it,
      and a child that thread starts meanwhile (``run_command``, a raw ``Popen``) gets the
      signal at its default too, not ignored, breaking ``run_command``'s ``nohup`` promise for
      that one start. No code starts children on two threads at once today.
    - The restore: ``signal.signal`` runs pending handlers before it changes a disposition, so a
      signal that arrived in the window is handled (by the do-nothing handler) first. One landing
      in the few instructions between that check and the change makes CPython report an
      unraisable "Signal N ignored due to race condition" (under the suite's warnings-as-errors,
      a PytestUnraisableExceptionWarning). It needs a SIGINT or SIGTERM sent to a process that
      ignores it within those instructions: left as is.

    Windows: a child gets no C-runtime signal disposition from its parent (the C runtime starts
    each process at the defaults), and ``stop_command`` sends it no signal (it terminates it), so
    the block does the same there and changes nothing that matters in the child. Windows' own
    console Ctrl-C flag (``SetConsoleCtrlHandler(NULL, TRUE)``, which ``CREATE_NEW_PROCESS_GROUP``
    sets) is inherited, but nothing here sends a console control event, so it does not apply.

    Yields:
        Nothing.

    """
    ignored = [number for number in STOP_SIGNALS if signal.getsignal(number) == signal.SIG_IGN]
    if not ignored:
        yield
        return
    for number in ignored:
        signal.signal(number, _ignore_while_starting)
    try:
        yield
    finally:
        for number in ignored:
            signal.signal(number, signal.SIG_IGN)


def stop_command(*, process: subprocess.Popen[str], first_signal: int = signal.SIGTERM) -> None:
    """End a child ``start_command`` started, with every process in its group, and reap it.

    Once this returns, the child has ended, wherever it moved itself and whatever became of its
    watcher. A child that cannot be ended is an error, never a wait without end.

    On POSIX the group gets ``first_signal``, then, each after STOP_GRACE_SECONDS while the child
    still runs, SIGTERM (when the first signal was another) and SIGKILL. On Windows the child is
    terminated, then killed after the grace (no group signal there; ``first_signal`` is unused).
    A child that has already ended (on Windows) is left alone; on POSIX what it left in its group
    gets ``first_signal`` and is then emptied as below (the orphaned-process reproducer's
    sigterm-leader mode leaves a pytest run's workers so). A child ending between the check and
    a signal is reaped (``_signal_the_group``).

    A child that ends with this process (``WatchedChild``) is stopped the same way, and its
    watcher or job with it. It can leave its group, as it does not lead it, and is then signalled
    itself. What it left in its group is killed without the grace: the group always holds the
    watcher, so its other members cannot be seen to have gone.

    On POSIX, once the child it signalled is reaped, nothing is left in its group when this
    returns (``_empty_the_group``): macOS can let a member forked during a group signal run on,
    so a member still there is given the grace (after a gentle stop) and then killed until the
    group is gone, or ``ProcessGroupSurvivedError`` is raised.

    The group signal reaches the child and every process it started that stayed in its group
    (a pytest run's xdist workers); a grandchild that started a session of its own is not in it.
    A pytest run should be stopped with ``first_signal=signal.SIGINT``: pytest turns it into an
    orderly KeyboardInterrupt in every worker, so each test's ``finally`` and fixture teardown
    stop what the test started. That holds however this process was launched: ``start_command``
    starts the child with SIGINT and SIGTERM at their default (``STOP_SIGNALS``). SIGTERM, which
    pytest does not handle, kills a worker at once, and a test's child in a session of its own
    is then left running (BUGS.md #275). A game keeps the default: its engine turns SIGTERM into
    its own teardown.

    Once the child is reaped, its pipes (``stdin``, ``stdout``, ``stderr``, whichever it has)
    are closed, however this returns or raises: so no caller leaks one (Chrome's standard error
    did, 2026-11-22), and output the child left unread cannot be read after the stop. Read what
    is needed before stopping it. A child still running when this raises keeps its pipes.

    Args:
        process: The child.
        first_signal: The first signal for the group (POSIX).

    """
    try:
        _stop_the_child(process=process, first_signal=first_signal)
    except BaseException:
        # Reaped before the error (a group that outlived the kill): its pipes go too
        if process.returncode is not None:
            _close_the_pipes(process=process)
        raise
    # Every return from the stop has reaped the child
    _close_the_pipes(process=process)


def _close_the_pipes(*, process: subprocess.Popen[str]) -> None:
    """Close a reaped child's pipes, as leaving ``with Popen(...)`` does.

    Its standard input is closed last and may flush to a child that is gone: that broken pipe
    is nothing to report.
    """
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    if process.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()


def _stop_the_child(*, process: subprocess.Popen[str], first_signal: int) -> None:
    """Stop and reap the child, and empty its group on POSIX (``stop_command``'s whole stop).

    Args:
        process: The child.
        first_signal: The first signal for the group (POSIX).

    """
    if sys.platform == 'win32':
        if process.poll() is None:
            stop_and_reap(process=process)
        if isinstance(process, WatchedChild) and process.job is not None:
            process.job.close()
        return
    if isinstance(process, WatchedChild) and process.watcher is not None:
        _stop_the_watched_child(process=process, watcher=process.watcher, first_signal=first_signal)
        return
    if process.poll() is not None:
        # Ended already (its group signal missed nothing yet: none was sent): what it left in
        # its group gets first_signal, as a running child's group would
        try:
            os.killpg(process.pid, first_signal)
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        _empty_the_group(process=process, killed=first_signal == signal.SIGKILL)
        return
    last_signal = _stop_the_leader(process=process, first_signal=first_signal)
    _empty_the_group(process=process, killed=last_signal == signal.SIGKILL)


def _stop_the_watched_child(
    *, process: WatchedChild, watcher: subprocess.Popen[str], first_signal: int
) -> None:
    """Stop and reap a child that ends with this process, then its watcher and its group (POSIX).

    Args:
        process: The child.
        watcher: Its watcher, which may have died, and may have been reaped.
        first_signal: The first signal.

    Raises:
        ProcessGroupSurvivedError: If the child still runs a grace after SIGKILL: one running as
            another user refuses it. Its watcher is left to it.

    """
    # Each once: a pytest run takes a second signal as a wish to skip its cleanup
    for signal_number in dict.fromkeys((first_signal, signal.SIGTERM, signal.SIGKILL)):
        if process.poll() is not None:
            break
        _signal_the_watched_child(process=process, watcher=watcher, signal_number=signal_number)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=STOP_GRACE_SECONDS)
    if process.poll() is None:
        message = f'Process {process.pid} still runs a grace after SIGKILL'
        raise ProcessGroupSurvivedError(message)
    if watcher.returncode is None:
        _kill_the_watched_group(watcher=watcher)
        # Looks first: the group's id is free once its last member is gone
        _empty_the_group(process=process, killed=False)


def _signal_the_watched_child(
    *, process: WatchedChild, watcher: subprocess.Popen[str], signal_number: int
) -> None:
    """Signal a watched child once, with its group, or itself when it is not in it (POSIX).

    Neither id can be another's: the child's is its own until this process reaps it, and the
    group's is taken while the child is in it or the watcher is not reaped. SIGKILL goes to both,
    as the child can leave the group after the look. Another signal must not come twice: a pytest
    run takes a second SIGINT as a wish to skip its cleanup.

    Args:
        process: The child, not reaped yet.
        watcher: Its watcher.
        signal_number: The signal.

    """
    group = watcher.pid
    try:
        is_in_the_group = os.getpgid(process.pid) == group
    except ProcessLookupError:
        # It is ending: macOS no longer knows its group
        is_in_the_group = False
    if is_in_the_group or watcher.returncode is None:
        # Refused or not found: everything in it is ending
        with contextlib.suppress(PermissionError, ProcessLookupError):
            os.killpg(group, signal_number)
    if not is_in_the_group or signal_number == signal.SIGKILL:
        # macOS refuses a signal to a child that is ending
        with contextlib.suppress(PermissionError):
            process.send_signal(signal_number)


def _stop_the_leader(*, process: subprocess.Popen[str], first_signal: int) -> int:
    """Signal a running child's group, escalating a grace apart, until the child ends (POSIX).

    Args:
        process: The child (its process group leader).
        first_signal: The first signal for the group.

    Returns:
        The last signal sent to the group (the one that ended the child, or that it was
        ending as it came).

    """
    escalation = [first_signal]
    if first_signal != signal.SIGTERM:
        escalation.append(signal.SIGTERM)
    for signal_number in escalation:
        if not _signal_the_group(process=process, signal_number=signal_number):
            return signal_number
        try:
            process.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            continue
        return signal_number
    if _signal_the_group(process=process, signal_number=signal.SIGKILL):
        # It ends: it leads a session, so it cannot have left the group just killed
        process.wait()
    return signal.SIGKILL


def _group_of(*, process: subprocess.Popen[str]) -> int:
    """Return the process group a child is in: the one it leads, or its watcher's (POSIX).

    Returns:
        The group's id.

    """
    if isinstance(process, WatchedChild) and process.watcher is not None:
        return process.watcher.pid
    return process.pid


def _empty_the_group(
    *, process: subprocess.Popen[str], killed: bool, sleep: Callable[[float], None] | None = None
) -> None:
    """Make sure nothing is left in a stopped child's process group (POSIX).

    A group signal can miss a member the group forks while it is delivered: macOS lets the new
    process run on (bugs/2026-11-20-killpg-misses-a-process-forked-during-it-on-macos.md), so
    the leader ends and the member keeps running, holding whatever the child held (its pipes).
    So after the leader is reaped the group is looked at, every GROUP_LOOK_SECONDS: a member
    still in it after a gentle stop gets the grace to end on its own (it may still be handling
    the signal), then the group is killed, again at each look until it is gone
    (``ProcessLookupError``). After a kill the group is killed at once. The bounds count looks,
    not seconds read from a clock, so the wait ends whatever a clock does. The group id stays
    the leader's pid while any member is left (no new process can take a pid a live group
    uses), so nothing outside the group is signalled then. Once the last member is gone the id
    is free until the next look (GROUP_LOOK_SECONDS): a new process given that pid that started
    a group of its own in that time would get the look's signal (a pid wrap within the look,
    left as is). A group left with only zombies (their parents outside it have not reaped
    them) counts as empty: they run nothing (``is_zombie_state``, the guard's rule too).

    macOS refuses a signal (``PermissionError``) to a group whose members are all ending
    (zombies until their new parent reaps them): the group is looked at again until it is gone.

    Args:
        process: The child, already reaped, as its group's leader is (itself, or its watcher).
        killed: Whether the leader was stopped with SIGKILL.
        sleep: Sleeps between looks (None: ``glitchygames.clock.raw_sleep``).

    Raises:
        ProcessGroupSurvivedError: If the group is not gone a grace after it was first killed.

    """
    # Resolved at call time: this module imports nothing from the engine when imported (the
    # pytest plugin imports it at configuration time), and a test's patch on the clock applies
    from glitchygames import clock

    sleep = sleep or clock.raw_sleep
    group = _group_of(process=process)
    looks_in_a_grace = max(1, round(STOP_GRACE_SECONDS / GROUP_LOOK_SECONDS))
    gentle_looks = 0 if killed else looks_in_a_grace
    for look in range(gentle_looks + looks_in_a_grace):
        if look == gentle_looks and gentle_looks:
            # A member still tearing down after the gentle stop loses its cleanup from here on:
            # named, so a test's child left running by it points here
            LOG.warning(
                'Process group %d still has processes a grace after the gentle stop; killing: %s',
                group,
                _describe(members=_list_group(group=group)),
            )
        try:
            os.killpg(group, signal.SIGKILL if look >= gentle_looks else 0)
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        sleep(GROUP_LOOK_SECONDS)
    members = _list_group(group=group)
    living = [member for member in members if not is_zombie_state(member.state)]
    if members and not living:
        # Only zombies whose parents have not reaped them (a parent outside the group): they
        # run nothing, so nothing of the group survived
        return
    message = (
        f'Process group {group} still has processes a grace after SIGKILL: '
        f'{_describe(members=living)}'
    )
    raise ProcessGroupSurvivedError(message)


def _list_group(*, group: int) -> list[GroupMember]:
    """List the processes in a process group (``ps``: pid, state, command line).

    Returns:
        The members, in ``ps``'s order; none when ``ps`` lists none (or fails).

    """
    listing = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - /bin/ps with fixed arguments, as an argument list (no shell)
        [PROCESS_LISTER, '-A', '-ww', '-o', 'pid=,pgid=,stat=,command='],
        capture_output=True,
        text=True,
        check=False,
    )
    members: list[GroupMember] = []
    for line in listing.stdout.splitlines():
        fields = line.split(None, GROUP_LISTING_FIELDS - 1)
        if len(fields) == GROUP_LISTING_FIELDS and fields[1] == str(group):
            members.append(GroupMember(pid=int(fields[0]), state=fields[2], command=fields[3]))
    return members


def _describe(*, members: list[GroupMember]) -> str:
    """Name processes for a message: each one's pid and command line.

    Returns:
        "pid command" for each, joined by "; ", or "none listed".

    """
    return '; '.join(f'{member.pid} {member.command}' for member in members) or 'none listed'


def _signal_the_group(*, process: subprocess.Popen[str], signal_number: int) -> bool:
    """Signal a running child's process group (POSIX), unless the child ended meanwhile.

    A child that is ending after ``stop_command`` asked whether it runs (exiting, or a zombie
    until reaped): macOS then answers a signal to its group with EPERM (``PermissionError``),
    even before ``poll()`` can see the exit, and any POSIX system answers ESRCH
    (``ProcessLookupError``) for a group already gone. Either is no failure to stop it, when
    the child ends within ``STOP_GRACE_SECONDS``: it is waited for and reaped here.

    Args:
        process: The child (its process group leader).
        signal_number: The signal.

    Returns:
        True when the group was signalled; False when the child was ending (it is reaped).

    Raises:
        PermissionError: If the signal is refused and the child does not end in time.
        ProcessLookupError: If the group is gone and the child does not end in time.

    """
    try:
        os.killpg(process.pid, signal_number)
    except (PermissionError, ProcessLookupError) as refusal:
        try:
            process.wait(timeout=STOP_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            raise refusal from None
        return False
    return True
