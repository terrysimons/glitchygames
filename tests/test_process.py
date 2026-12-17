"""glitchygames/process.py: ``run_command`` runs a child; ``start_command`` and ``stop_command``.

The children are real Python processes. A child that starts a grandchild shows that stopping
ends the whole group (a pytest run's xdist workers with it).
"""

from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import signal
import subprocess  # ruff: ignore[suspicious-subprocess-import] - a stand-in child raises its TimeoutExpired; Popen names the type
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import IO, Any, TextIO, cast

import pydantic
import pytest

from glitchygames import process
from glitchygames.process import ErrorOutput, OutputCapture, start_command, stop_command
from glitchygames.windows_job import WindowsJobError
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.connected_child import PLAIN_PYTHON, connected_child, group_exists, running_program
from tests.stoppable_children import SIGNALS_INTERRUPT_NO_SLEEP, WAIT_TO_BE_STOPPED
from tests.wait_for_work import WAIT_SECONDS, wait_for_exit, wait_until

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

# SIGKILL's number on POSIX (Windows' signal module has no SIGKILL)
SIGKILL_NUMBER = 9

# A child that starts a grandchild, prints the grandchild's pid, then waits to be stopped
CHILD_WITH_GRANDCHILD = (
    'import subprocess, sys, time\n'
    "grandchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    'print(grandchild.pid, flush=True)\n'
    'time.sleep(60)\n'
)
# A child that writes 'out' to its standard output and 'err' to its standard error
CHILD_WRITING_BOTH_STREAMS = "import sys; print('out', flush=True); print('err', file=sys.stderr)"
# The kinds of file a caller may hand start_command (opened_file opens each)
FILE_KINDS = ('open', 'named-temporary-file', 'temporary-file', 'spooled-temporary-file')


def opened_file(*, kind: str, path: Path, stack: contextlib.ExitStack) -> IO[str]:
    """Open a file of one of FILE_KINDS for writing and reading, closed when ``stack`` closes.

    Returns:
        The open file (``path`` names it for ``open``; the temporary ones go in its folder).

    """
    if kind == 'open':
        return stack.enter_context(path.open('w+', encoding='utf-8'))
    if kind == 'named-temporary-file':
        return stack.enter_context(
            tempfile.NamedTemporaryFile('w+', encoding='utf-8', dir=path.parent)
        )
    if kind == 'temporary-file':
        return stack.enter_context(tempfile.TemporaryFile('w+', encoding='utf-8', dir=path.parent))
    return stack.enter_context(
        # Its dir is typed str (typeshed), where the other temporary files take a path
        tempfile.SpooledTemporaryFile(mode='w+', encoding='utf-8', dir=str(path.parent))
    )


def read_back(*, file: IO[str]) -> str:
    """Read what a child wrote to a file through its descriptor, from the start.

    Returns:
        The file's text.

    """
    file.seek(0)
    return file.read()


# A child that ignores SIGTERM (so only the kill ends it), then says it is ready
CHILD_IGNORING_TERMINATE = (
    'import signal, time\n'
    'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
    "print('ready', flush=True)\n"
    'time.sleep(60)\n'
)


def child_reporting_its_signal(*, ignored: tuple[str, ...]) -> str:
    """A child that ignores the named signals, prints which other one ended it, and exits 0.

    It prints ``ready`` once its handlers are in place, then ``interrupted`` (SIGINT) or
    ``terminated`` (SIGTERM) as it ends; SIGKILL ends it with no words.

    Returns:
        The child's source.

    """
    return (
        'import signal, sys\n'
        'def ended_by(words):\n'
        '    def handler(signal_number, frame):\n'
        '        print(words, flush=True)\n'
        '        sys.exit(0)\n'
        '    return handler\n'
        "signal.signal(signal.SIGINT, ended_by('interrupted'))\n"
        "signal.signal(signal.SIGTERM, ended_by('terminated'))\n"
        f'for name in {list(ignored)!r}:\n'
        '    signal.signal(getattr(signal, name), signal.SIG_IGN)\n'
        "print('ready', flush=True)\n"
    ) + WAIT_TO_BE_STOPPED


def first_line(*, path: Path) -> str:
    """Wait for a child's output file to hold a whole first line; return it.

    Returns:
        The line, without its newline.

    """
    wait_until(
        lambda: '\n' in path.read_text(encoding='utf-8'),
        what=f'the child writing a whole line to {path}',
    )
    return path.read_text(encoding='utf-8').split('\n', 1)[0]


def is_running(*, pid: int) -> bool:
    """Tell whether a process (not a zombie this process could reap) still exists.

    Returns:
        True while signal 0 reaches it.

    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class TestRunCommand:
    """``run_command`` runs a child, by default in this process's working directory."""

    def test_the_child_runs_in_the_given_working_directory(self, tmp_path):
        completed = process.run_command(
            command=[sys.executable, '-c', 'import os; print(os.getcwd())'],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            capture_output=OutputCapture.TOGETHER,
            working_directory=tmp_path,
        )

        assert completed.returncode == 0
        assert completed.stdout.strip() == str(tmp_path.resolve())

    def test_without_a_working_directory_the_child_inherits_this_one(self):
        completed = process.run_command(
            command=[sys.executable, '-c', 'import os; print(os.getcwd())'],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            capture_output=OutputCapture.TOGETHER,
        )

        assert completed.stdout.strip() == str(Path.cwd().resolve())

    @pytest.mark.parametrize(
        ('capture', 'captured_output', 'captured_error'),
        [
            (OutputCapture.NONE, None, None),
            (OutputCapture.TOGETHER, 'out\nerr\n', None),
            (OutputCapture.APART, 'out\n', 'err\n'),
        ],
    )
    def test_each_capture_keeps_what_it_says(self, capture, captured_output, captured_error):
        """None: neither stream; together: both in stdout; apart: each in its own."""
        completed = process.run_command(
            command=[
                sys.executable,
                '-c',
                'import sys; print("out", flush=True); print("err", file=sys.stderr, flush=True)',
            ],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            capture_output=capture,
        )

        assert completed.stdout == captured_output
        assert completed.stderr == captured_error
        assert list(OutputCapture) == [
            OutputCapture.NONE,
            OutputCapture.TOGETHER,
            OutputCapture.APART,
        ]

    @pytest.mark.parametrize('text', ['a\x00b c \x00', ''], ids=['NUL-separated', 'empty'])
    def test_input_text_is_the_childs_whole_standard_input(self, text):
        """Written, then closed: the child reads exactly it, to its end (git's --stdin)."""
        completed = process.run_command(
            command=[sys.executable, '-c', 'import sys; print(repr(sys.stdin.read()))'],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            capture_output=OutputCapture.TOGETHER,
            input_text=text,
        )

        assert completed.returncode == 0
        assert completed.stdout.strip() == repr(text)


class TestStartCommand:
    """start_command returns at once; the child writes to the given file."""

    def test_the_child_runs_and_writes_its_output(self, tmp_path):
        """Standard output and error both go to the file; wait() gives the exit code."""
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[
                    sys.executable,
                    '-c',
                    "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)",
                ],
                environment=os.environ,
                output=output,
            )
            assert wait_for_exit(child=child) == 3

        assert sorted(output_path.read_text(encoding='utf-8').split()) == ['err', 'out']

    def test_piped_errors_are_read_apart_from_the_output(self, tmp_path):
        """With ``errors=PIPED`` the file gets standard output only; ``stderr`` is read on its own.

        A child whose standard error is a channel (Chrome prints its DevTools address there) is
        started like any other, so it is stopped and reaped like any other.
        """
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[
                    sys.executable,
                    '-c',
                    "import sys; print('out'); print('err', file=sys.stderr)",
                ],
                environment=os.environ,
                output=output,
                errors=ErrorOutput.PIPED,
            )
            try:
                assert child.stderr is not None
                errors = child.stderr.read()
            finally:
                stop_command(process=child)

        assert errors == 'err\n'
        assert output_path.read_text(encoding='utf-8') == 'out\n'

    @pytest.mark.parametrize(
        'source', ['import time; time.sleep(60)', 'pass'], ids=['running', 'ended-first']
    )
    def test_stop_command_closes_the_childs_pipes_once_it_is_reaped(self, tmp_path, source):
        """No pipe outlives the stop: the caller cannot leak it, and cannot read past the stop.

        ``stop_command`` reaped a child but left its pipes for the garbage collector (Chrome's
        standard error in measure_browser_frames, 2026-11-22). An ended child is stopped by an
        early return, so it is checked too.
        """
        with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', source],
                environment=os.environ,
                output=output,
                errors=ErrorOutput.PIPED,
            )
            if source == 'pass':
                wait_for_exit(child=child)

            stop_command(process=child)

        assert child.returncode is not None
        assert child.stderr is not None
        assert child.stderr.closed

    def test_by_default_nothing_is_piped(self, tmp_path):
        """No ``options``, an ``output`` file: no pipe at all; both streams land in the file."""
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', CHILD_WRITING_BOTH_STREAMS],
                environment=os.environ,
                output=output,
            )
            try:
                pipes = (child.stdin, child.stdout, child.stderr)
                wait_for_exit(child=child)
            finally:
                stop_command(process=child)

        assert pipes == (None, None, None)
        assert sorted(output_path.read_text(encoding='utf-8').split()) == ['err', 'out']

    def test_piped_input_alone_is_written_and_the_output_still_goes_to_the_file(self, tmp_path):
        """``StartOptions(input_piped=True)``: a line written comes back in the output file."""
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', 'import sys; print(sys.stdin.readline().strip())'],
                environment=os.environ,
                output=output,
                options=process.StartOptions(input_piped=True),
            )
            try:
                assert child.stdin is not None
                assert child.stdout is None
                child.stdin.write('the question\n')
                child.stdin.flush()
                wait_for_exit(child=child)
            finally:
                stop_command(process=child)

        assert output_path.read_text(encoding='utf-8') == 'the question\n'

    def test_piped_output_alone_is_read_from_the_process(self):
        """``output=None``: standard output is a pipe; standard input stays this process's."""
        child = start_command(
            command=[sys.executable, '-c', "print('out')"], environment=os.environ, output=None
        )
        try:
            assert child.stdin is None
            assert child.stdout is not None
            written = child.stdout.read()
            wait_for_exit(child=child)
        finally:
            stop_command(process=child)

        assert written == 'out\n'

    def test_errors_with_output_merge_into_a_piped_output(self):
        """``WITH_OUTPUT`` follows standard output wherever it goes: here into the pipe."""
        child = start_command(
            command=[sys.executable, '-c', CHILD_WRITING_BOTH_STREAMS],
            environment=os.environ,
            output=None,
        )
        try:
            assert child.stdout is not None
            assert child.stderr is None
            written = child.stdout.read()
            wait_for_exit(child=child)
        finally:
            stop_command(process=child)

        assert sorted(written.split()) == ['err', 'out']

    def test_errors_to_a_file_of_their_own_with_pipes_and_a_directory(self, tmp_path):
        """paired.py's worker: questions and answers over pipes, its prints to a log.

        Standard error goes to ``options.error_file`` alone, and the child runs in the directory
        given (each worker in its own version's tree).
        """
        source = (
            'import os, sys\n'
            "print('from the child', file=sys.stderr, flush=True)\n"
            'print(os.getcwd(), sys.stdin.readline().strip(), flush=True)\n'
        )
        working_directory = tmp_path / 'tree'
        working_directory.mkdir()
        error_path = tmp_path / 'errors.txt'
        with error_path.open('w', encoding='utf-8') as error_file:
            child = start_command(
                command=[sys.executable, '-c', source],
                environment=os.environ,
                output=None,
                errors=ErrorOutput.TO_FILE,
                options=process.StartOptions(
                    input_piped=True, error_file=error_file, working_directory=working_directory
                ),
            )
            try:
                assert child.stdin is not None
                assert child.stdout is not None
                child.stdin.write('the question\n')
                child.stdin.flush()
                answer = child.stdout.readline()
                wait_for_exit(child=child)
            finally:
                stop_command(process=child)

        assert answer.split() == [str(working_directory.resolve()), 'the', 'question']
        assert error_path.read_text(encoding='utf-8') == 'from the child\n'

    @pytest.mark.parametrize('kind', FILE_KINDS)
    def test_any_file_with_a_descriptor_takes_the_output_and_the_errors(self, tmp_path, kind):
        """``output`` and ``error_file`` agree on what a file is: any with a real descriptor.

        ``open()``, ``NamedTemporaryFile``, ``TemporaryFile``, and a ``SpooledTemporaryFile``
        (moved to disk by the check, ``require_a_descriptor``): the child's standard output
        lands in one and its standard error in the other.
        """
        with contextlib.ExitStack() as files:
            output = opened_file(kind=kind, path=tmp_path / 'output.txt', stack=files)
            error_file = opened_file(kind=kind, path=tmp_path / 'errors.txt', stack=files)
            child = start_command(
                command=[sys.executable, '-c', CHILD_WRITING_BOTH_STREAMS],
                environment=os.environ,
                output=output,
                errors=ErrorOutput.TO_FILE,
                options=process.StartOptions(error_file=error_file),
            )
            try:
                wait_for_exit(child=child)
            finally:
                stop_command(process=child)
            written = [read_back(file=file) for file in (output, error_file)]

        assert written == ['out\n', 'err\n']

    def test_an_error_file_without_a_descriptor_is_refused_when_the_options_are_made(self):
        """No ``fileno`` at all, or one with no descriptor behind it: refused at once."""
        for refused in (object(), io.StringIO()):
            with pytest.raises(pydantic.ValidationError, match='needs a real descriptor'):
                process.StartOptions.model_validate({'error_file': refused})

    def test_an_output_without_a_descriptor_is_refused_before_anything_starts(
        self, tmp_path, mocker
    ):
        """An in-memory file, or a closed one: refused before ``Popen``, as ``error_file`` is."""
        popen = mocker.spy(subprocess, 'Popen')
        closed = (tmp_path / 'closed.txt').open('w', encoding='utf-8')
        closed.close()

        for refused in (io.StringIO(), closed):
            with pytest.raises(ValueError, match='needs a real descriptor'):
                start_command(
                    command=[sys.executable, '-c', 'pass'], environment=os.environ, output=refused
                )

        popen.assert_not_called()

    @pytest.mark.parametrize(
        ('errors', 'with_error_file', 'refusal'),
        [
            (ErrorOutput.TO_FILE, False, 'needs options.error_file'),
            (
                ErrorOutput.WITH_OUTPUT,
                True,
                'only with errors=ErrorOutput.TO_FILE, not WITH_OUTPUT',
            ),
            (ErrorOutput.PIPED, True, 'only with errors=ErrorOutput.TO_FILE, not PIPED'),
        ],
        ids=['to-file-without-a-file', 'a-file-with-output', 'a-file-piped'],
    )
    def test_an_error_file_and_to_file_go_together_or_nothing_starts(
        self, tmp_path, mocker, errors, with_error_file, refusal
    ):
        """The one pairing the types cannot rule out is refused before ``Popen``."""
        popen = mocker.spy(subprocess, 'Popen')

        with (
            (tmp_path / 'errors.txt').open('w', encoding='utf-8') as error_file,
            pytest.raises(ValueError, match=re.escape(refusal)),
        ):
            start_command(
                command=[sys.executable, '-c', 'pass'],
                environment=os.environ,
                output=None,
                errors=errors,
                options=process.StartOptions(error_file=error_file if with_error_file else None),
            )

        popen.assert_not_called()

    def test_the_child_gets_the_given_environment(self, tmp_path):
        """The environment is the child's whole environment."""
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', "import os; print(os.environ['PROCESS_TEST'])"],
                environment={**os.environ, 'PROCESS_TEST': 'given'},
                output=output,
            )
            wait_for_exit(child=child)

        assert output_path.read_text(encoding='utf-8').strip() == 'given'


# A child that writes, for each signal named after its report file, whether it started with it
# ignored, then waits to be stopped (published atomically: the test polls for the report)
CHILD_REPORTING_IGNORED_SIGNALS = (
    PUBLISH_FILE_SOURCE + 'import signal, sys, time\n'
    'ignored = [\n'
    '    signal.getsignal(getattr(signal, name)) == signal.SIG_IGN for name in sys.argv[2:]\n'
    ']\n'
    "publish_file(sys.argv[1], ' '.join(map(str, ignored)) + '\\n')\n"
    'time.sleep(60)\n'
)
# The signals stop_command sends first that a process can ignore (SIGKILL cannot be)
IGNORABLE_STOP_SIGNAL_NAMES = ('SIGINT', 'SIGTERM')


@pytest.mark.skipif(sys.platform == 'win32', reason='signals to a process group are POSIX')
class TestStartCommandStartsItsChildWithTheStopSignalsAtTheirDefault:
    """A stop signal this process ignores is at its default in the child ``start_command`` starts.

    A run launched with ``cmd &`` from a shell without job control starts with SIGINT ignored
    (POSIX), and every process under it inherited that: ``stop_command(first_signal=SIGINT)``
    then did nothing, and only the SIGTERM a grace later ended the child, with no test's cleanup
    run (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md).
    """

    @pytest.mark.parametrize('signal_name', IGNORABLE_STOP_SIGNAL_NAMES)
    def test_a_stop_signal_ignored_here_ends_the_child_at_once(
        self, tmp_path, handlers_put_back, signal_name
    ):
        """The child starts with it at its default, and the first signal ends it, no fallback.

        A Python child's default handling of either ends it by that very signal (``-N``); the
        fallback would end it with SIGTERM or SIGKILL a grace later. This process still ignores
        the signal afterwards.
        """
        del handlers_put_back
        signal_number = getattr(signal, signal_name)
        signal.signal(signal_number, signal.SIG_IGN)
        report = tmp_path / 'ignored.txt'
        with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
            child = start_command(
                command=[
                    sys.executable,
                    '-c',
                    CHILD_REPORTING_IGNORED_SIGNALS,
                    str(report),
                    signal_name,
                ],
                environment=os.environ,
                output=output,
            )
            try:
                ignored_in_the_child = line_once_written(path=report)
                ignored_here_after_the_start = signal.getsignal(signal_number) == signal.SIG_IGN
                stop_command(process=child, first_signal=signal_number)
            finally:
                if child.returncode is None:
                    stop_command(process=child, first_signal=signal.SIGKILL)

        assert ignored_in_the_child == 'False'
        assert ignored_here_after_the_start
        assert child.returncode == -signal_number


def test_a_stop_signal_ignored_here_is_caught_while_the_child_is_created(mocker, handlers_put_back):
    """Inside ``Popen`` each ignored stop signal has a handler (exec resets it to the default).

    On every platform (a Python handler needs no POSIX), so Windows covers the path; the class
    above shows the effect in a real child. The handler does nothing, so the signal is still
    ignored here in effect, and it is ignored again once ``Popen`` returns or raises.
    """
    del handlers_put_back
    for name in IGNORABLE_STOP_SIGNAL_NAMES:
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    handlers_during_popen: list[list[object]] = []

    def popen_reading_the_handlers(*arguments: Any, **keywords: Any) -> subprocess.Popen[str]:
        """``Popen`` that notes the stop signals' handlers while the child is created.

        Raises:
            FileNotFoundError: Always, after noting them (a command that is not there).

        """
        del arguments, keywords
        handlers_during_popen.append([
            signal.getsignal(getattr(signal, name)) for name in IGNORABLE_STOP_SIGNAL_NAMES
        ])
        message = 'no such command'
        raise FileNotFoundError(message)

    mocker.patch.object(subprocess, 'Popen', popen_reading_the_handlers)
    with (
        Path(os.devnull).open('w', encoding='utf-8') as output,
        pytest.raises(FileNotFoundError),
    ):
        start_command(command=['no-such-command'], environment=os.environ, output=output)
    handlers_afterwards = [
        signal.getsignal(getattr(signal, name)) for name in IGNORABLE_STOP_SIGNAL_NAMES
    ]

    assert len(handlers_during_popen) == 1
    for handler in handlers_during_popen[0]:
        assert callable(handler)
        assert handler is not signal.default_int_handler
    assert handlers_afterwards == [signal.SIG_IGN, signal.SIG_IGN]


def test_a_start_that_succeeds_ignores_the_stop_signals_here_again(
    mocker, handlers_put_back, tmp_path
):
    """A real child starts, and this process ignores its ignored stop signals again afterwards.

    On every platform: what is checked happens in this process, not in the child, so it needs no
    inheritance (which Windows lacks). The test above checks the same restore when ``Popen``
    raises; this one is the start that succeeds, the only one that runs on Windows (CI #356's
    Windows coverage of the restore loop's normal exit).
    """
    del handlers_put_back
    for name in IGNORABLE_STOP_SIGNAL_NAMES:
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    real_popen = subprocess.Popen
    handlers_during_popen: list[list[object]] = []

    def popen_noting_the_handlers(*arguments: Any, **keywords: Any) -> subprocess.Popen[str]:
        """The real ``Popen``, after noting the stop signals' handlers as it is called.

        Returns:
            The started child.

        """
        handlers_during_popen.append([
            signal.getsignal(getattr(signal, name)) for name in IGNORABLE_STOP_SIGNAL_NAMES
        ])
        return real_popen(*arguments, **keywords)

    mocker.patch.object(subprocess, 'Popen', popen_noting_the_handlers)
    with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
        child = start_command(
            command=[sys.executable, '-c', 'pass'], environment=os.environ, output=output
        )
        try:
            returncode = wait_for_exit(child=child, what='the launched child ending')
        finally:
            stop_command(process=child)
    handlers_afterwards = [
        signal.getsignal(getattr(signal, name)) for name in IGNORABLE_STOP_SIGNAL_NAMES
    ]

    assert returncode == 0
    assert handlers_during_popen == [[process._ignore_while_starting] * 2]
    assert handlers_afterwards == [signal.SIG_IGN, signal.SIG_IGN]


# The name of the thread start_from_another_thread starts from, which the refusal names
STARTING_THREAD_NAME = 'start-command-starter'


def start_from_another_thread(
    *, command: list[str], output: TextIO
) -> process.StartOffTheMainThreadError | subprocess.Popen[str]:
    """Call ``start_command`` from a thread other than the main one, its output to ``output``.

    A child it did start is waited for, so the test leaves nothing running.

    Returns:
        The started child (reaped), or the refusal the call raised.

    Raises:
        AssertionError: If the thread has not finished within the hang backstop.

    """
    outcomes: list[process.StartOffTheMainThreadError | subprocess.Popen[str]] = []

    def start_here() -> None:
        try:
            outcomes.append(start_command(command=command, environment=os.environ, output=output))
        except process.StartOffTheMainThreadError as raised:
            outcomes.append(raised)

    # A daemon: a start that hangs fails the test below, and the hung thread cannot hold the
    # interpreter open at exit
    starter = threading.Thread(target=start_here, name=STARTING_THREAD_NAME, daemon=True)
    starter.start()
    starter.join(timeout=WAIT_SECONDS)
    if starter.is_alive():
        message = f'hung: start_command did not return within {WAIT_SECONDS} s on another thread'
        raise AssertionError(message)
    (outcome,) = outcomes
    # process.RunningProcess: the class itself, which a test's spy on subprocess.Popen replaces
    if isinstance(outcome, process.RunningProcess):
        wait_for_exit(child=outcome)
    return outcome


@pytest.mark.parametrize(
    'ignored_names', [(), ('SIGINT',), ('SIGTERM',)], ids=['none', 'sigint', 'sigterm']
)
def test_a_start_off_the_main_thread_is_refused_whatever_this_process_ignores(
    tmp_path, mocker, handlers_put_back, ignored_names
):
    """``start_command`` runs on the main thread only: elsewhere it refuses, and starts nothing.

    Whatever the stop signals' dispositions, so the suite sees a new caller off the main thread
    on its first run: a refusal only while one is ignored would show only in a run launched with
    ``cmd &``, which the harness refuses (tests/inherited_signals_guard.py).
    """
    del handlers_put_back
    for name in ignored_names:
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    popen = mocker.spy(subprocess, 'Popen')

    with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
        outcome = start_from_another_thread(command=[sys.executable, '-c', 'pass'], output=output)

    assert isinstance(outcome, process.StartOffTheMainThreadError)
    assert 'main thread' in str(outcome)
    assert STARTING_THREAD_NAME in str(outcome)
    popen.assert_not_called()


class StandInParent:
    """A parent that ends when the test says so."""

    def __init__(self) -> None:
        """Start running."""
        self.has_ended = threading.Event()

    def join(self) -> None:
        """Wait until it has ended."""
        self.has_ended.wait()


class TestEndWithTheParent:
    """A child ends once its parent has, and not before.

    The end itself, with real processes, is tested with the one child that uses it: Bitmappy's AI
    worker (TestRealWorker in test_bitmappy_ai_manager.py).
    """

    def test_the_process_ends_once_its_parent_has(self):
        parent = StandInParent()
        ended_with = []

        waiting = process.end_with_the_parent(parent=parent, end_this_process=ended_with.append)
        ended_while_the_parent_ran = list(ended_with)
        parent.has_ended.set()
        waiting.join(timeout=WAIT_SECONDS)

        assert ended_while_the_parent_ran == []
        assert ended_with == [process.PARENT_ENDED_EXIT_STATUS]

    def test_waiting_does_not_keep_the_process_from_exiting(self):
        """A normal quit: the child exits while its parent still runs."""
        parent = StandInParent()

        waiting = process.end_with_the_parent(parent=parent, end_this_process=lambda _status: None)
        is_daemon = waiting.daemon
        parent.has_ended.set()
        waiting.join(timeout=WAIT_SECONDS)

        assert is_daemon

    def test_the_parent_is_the_one_multiprocessing_knows(self, mocker):
        parent = StandInParent()
        parent.has_ended.set()
        mocker.patch.object(process.multiprocessing, 'parent_process', return_value=parent)
        ended_with = []

        process.end_with_the_parent(end_this_process=ended_with.append).join(timeout=WAIT_SECONDS)

        assert ended_with == [process.PARENT_ENDED_EXIT_STATUS]

    def test_a_process_of_its_own_is_refused(self):
        """A game, the editor or a page: nothing multiprocessing started, as this process."""
        threads_before = threading.active_count()

        with pytest.raises(process.NotAChildProcessError, match='is not one'):
            process.end_with_the_parent()

        assert threading.active_count() == threads_before


# Starts a child that ends with it, says so, then ends as ENDING says or waits to be ended
# A tool a test starts its child from. It ends by SIGHUP as a tool whose terminal closes does,
# whatever this run inherited: start_command passes on an ignored SIGHUP (nohup), and a run on a
# CI machine may start with it ignored, as the bug record of 2026-12-16 on hand-run tools tells
STARTER = """\
import os, signal, sys
from glitchygames import process
if hasattr(signal, 'SIGHUP'):
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
process.STOP_GRACE_SECONDS = {grace}
with open(os.devnull, 'w', encoding='utf-8') as output:
    child = process.start_command(
        command=[{python!r}, '-c', {program!r}],
        environment=os.environ,
        output=output,
        options=process.StartOptions(ends_with_this_process=True),
    )
print('started', flush=True)
{ending}
"""
ENDS_AT_ONCE = 'print(child.watcher.pid, flush=True); os._exit(0)'
WAITS_TO_BE_ENDED = 'child.wait()'
# How long a process that stops its child may take, far above its graces of 0.2 s
STOP_LIMIT_SECONDS = 20.0
# Its own child is in its group, and in its job
WITH_A_GRANDCHILD = """\
import subprocess, sys
subprocess.Popen([sys.executable, '-c', {program!r}])
"""
# Once told to, stops its child, whatever became of the watcher, and says how the child ended
STOPS_IT = """\
sys.stdin.readline()
{watcher}
process.stop_command(process=child)
print(child.returncode, flush=True)
"""


def starter_command(*, program: str, ending: str, grace: float = 10.0) -> list[str]:
    """Return the command of a process that starts ``program`` to end with it.

    Returns:
        The command.

    """
    source = STARTER.format(python=PLAIN_PYTHON, program=program, ending=ending, grace=grace)
    return [sys.executable, '-c', source]


def ended_by(*, starter: subprocess.Popen[str], how: str) -> bool:
    """Tell whether a process ended by the signal sent it, within ``STOP_LIMIT_SECONDS``.

    On Windows, where ``Popen.kill`` is ``TerminateProcess`` with exit code 1, that code.

    Args:
        starter: The process, just sent the signal.
        how: The signal's name (SIGKILL: ``Popen.kill``).

    Returns:
        True when it ended so.

    """
    expected = 1 if sys.platform == 'win32' else -getattr(signal, how)
    with contextlib.suppress(subprocess.TimeoutExpired):
        return starter.wait(timeout=STOP_LIMIT_SECONDS) == expected
    return False


def start_watched(*, program: str, output: IO[str], **options: Any) -> process.WatchedChild:
    """Start a Python child that ends with this process.

    Returns:
        The child.

    """
    child = start_command(
        command=[PLAIN_PYTHON, '-c', program],
        environment=os.environ,
        output=output,
        options=process.StartOptions(ends_with_this_process=True, **options),
    )
    assert isinstance(child, process.WatchedChild)
    return child


class TestAChildThatEndsWithThisProcess:
    """``StartOptions.ends_with_this_process``, with real processes.

    bugs/2026-12-16-hand-run-tools-leave-their-children-running.md: a killed tool runs no
    ``finally``, so its child ran on with nobody left to stop it.
    """

    @pytest.mark.parametrize(
        'how',
        [
            pytest.param('SIGKILL', id='killed'),
            pytest.param(
                'SIGTERM',
                marks=pytest.mark.skipif(sys.platform == 'win32', reason='kills, as above'),
            ),
            pytest.param(
                'SIGHUP', marks=pytest.mark.skipif(sys.platform == 'win32', reason='POSIX')
            ),
        ],
    )
    def test_it_ends_when_its_starter_is_stopped(self, how):
        """No signal of these lets the starter clean up. A grandchild ends too."""
        with connected_child() as child, connected_child() as grandchild:
            # Started once its parent is in the job, on Windows
            program = child.program(after=WITH_A_GRANDCHILD.format(program=grandchild.program()))
            command = starter_command(program=program, ending=WAITS_TO_BE_ENDED)
            with running_program(command=command) as starter:
                child.wait_for_its_start()
                assert starter.stdout is not None
                assert starter.stdout.readline() == 'started\n'
                ran_until_then = child.answers()
                grandchild.wait_for_its_start()
                ran_until_then = ran_until_then and grandchild.answers()
                if how == 'SIGKILL':
                    starter.kill()
                else:
                    starter.send_signal(getattr(signal, how))
                # First the starter's own end: one that ignored the signal would leave its child
                # running, and the wait below would time out without saying why
                assert ended_by(starter=starter, how=how), f'the starter did not end by {how}'

                child.wait_for_its_end()
                grandchild.wait_for_its_end()

        assert ran_until_then

    @pytest.mark.skipif(sys.platform == 'win32', reason='process groups are POSIX')
    def test_it_ends_when_its_starter_ended_as_it_started(self):
        """The starter is gone before the child's interpreter has loaded: nothing is missed."""
        command = starter_command(program='import time; time.sleep(60)', ending=ENDS_AT_ONCE)
        with running_program(command=command) as starter:
            assert starter.stdout is not None
            assert starter.stdout.readline() == 'started\n'
            group = int(starter.stdout.readline())

            wait_for_exit(child=starter)

            wait_until(lambda: not group_exists(group=group), what='the child being gone')

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no SIGTERM to ignore')
    def test_one_that_ignores_sigterm_is_killed_after_the_grace(self):
        with connected_child() as child:
            command = starter_command(
                program=child.program(before='signal.signal(signal.SIGTERM, signal.SIG_IGN)'),
                ending=WAITS_TO_BE_ENDED,
                grace=0.2,
            )
            with running_program(command=command) as starter:
                child.wait_for_its_start()
                starter.kill()

                child.wait_for_its_end()

    def test_stopping_it_leaves_nothing(self, tmp_path):
        """A tool that ends normally: the child runs until it is stopped. A second stop is none."""
        with connected_child() as child, (tmp_path / 'output').open('w', encoding='utf-8') as out:
            running = start_watched(program=child.program(), output=out)
            child.wait_for_its_start()
            ran_until_then = child.answers()

            stop_command(process=running)
            stop_command(process=running)

            child.wait_for_its_end()

        assert ran_until_then
        assert running.returncode not in {None, 0}

    def test_one_that_ended_keeps_its_status_and_what_it_left_is_stopped(self, tmp_path):
        with (
            connected_child() as grandchild,
            (tmp_path / 'output').open('w', encoding='utf-8') as output,
        ):
            source = (
                'import sys; sys.stdin.read()\n'
                + WITH_A_GRANDCHILD.format(program=grandchild.program())
                + 'sys.exit(3)'
            )
            running = start_watched(program=source, output=output, input_piped=True)
            # It is in the job by now, on Windows
            assert running.stdin is not None
            running.stdin.close()
            grandchild.wait_for_its_start()
            wait_for_exit(child=running)
            left_running = grandchild.answers()

            stop_command(process=running)

            grandchild.wait_for_its_end()

        assert left_running
        assert running.returncode == 3

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no watcher to lose')
    def test_a_watcher_that_dies_stops_nothing(self, tmp_path):
        """The child runs on, and is stopped with its group as ever."""
        with connected_child() as child, (tmp_path / 'output').open('w', encoding='utf-8') as out:
            running = start_watched(program=child.program(), output=out)
            child.wait_for_its_start()
            assert running.watcher is not None
            running.watcher.kill()
            # Not reaped: its process id must stay its own until the stop
            os.waitid(os.P_PID, running.watcher.pid, os.WEXITED | os.WNOWAIT)
            ran_on = child.answers()

            stop_command(process=running)

            child.wait_for_its_end()

        assert ran_on
        assert running.returncode == -signal.SIGTERM

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no process groups to leave')
    @pytest.mark.parametrize(
        'watcher',
        [
            pytest.param('', id='a-watcher'),
            pytest.param(
                'child.watcher.kill()\nos.waitid(os.P_PID, child.watcher.pid, '
                'os.WEXITED | os.WNOWAIT)',
                id='a-dead-watcher',
            ),
            pytest.param('child.watcher.kill()\nchild.watcher.wait()', id='a-reaped-watcher'),
        ],
    )
    @pytest.mark.parametrize('deaf', [False, True], ids=['ends-at-sigterm', 'ignores-sigterm'])
    @pytest.mark.parametrize(
        'leaves', ['', 'os.setsid()', 'os.setpgid(0, 0)'], ids=['stays', 'setsid', 'setpgid']
    )
    def test_the_child_has_ended_once_it_is_stopped(self, watcher, deaf, leaves):
        """Wherever its group and whatever its watcher: the stop neither hangs nor misses it.

        In a process of its own, so that a stop that hangs fails this test and not the run.
        """
        deafness = 'signal.signal(signal.SIGTERM, signal.SIG_IGN)' if deaf else ''
        with connected_child() as child:
            command = starter_command(
                program=child.program(before=f'{leaves}\n{deafness}'),
                ending=STOPS_IT.format(watcher=watcher),
                grace=0.2,
            )
            with running_program(command=command, input_piped=True) as starter:
                child.wait_for_its_start()
                output, _errors = starter.communicate(input='stop it\n', timeout=STOP_LIMIT_SECONDS)

                assert output == f'started\n{-SIGKILL_NUMBER if deaf else -signal.SIGTERM}\n'
                child.wait_for_its_end()

    def test_its_standard_input_is_this_processs_neither_by_default_nor_piped(self):
        """A read from the terminal would suspend it: its group is never the foreground one.

        Its starter has something to read, so a child that shared it would take it.
        """
        source = STARTER.format(
            python=PLAIN_PYTHON,
            program="import sys; sys.exit(0 if sys.stdin.read() == '' else 3)",
            grace=10.0,
            ending='status = child.wait()\nprocess.stop_command(process=child)\nsys.exit(status)',
        )

        completed = process.run_command(
            command=[sys.executable, '-c', source],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            input_text='not for the child',
            capture_output=OutputCapture.TOGETHER,
        )

        assert completed.returncode == 0, completed.stdout

    def test_its_standard_input_can_be_piped(self, tmp_path):
        """What this process writes is what it reads."""
        output_path = tmp_path / 'output'
        read_it_all = 'import sys; print(repr(sys.stdin.read()))'
        with output_path.open('w', encoding='utf-8') as output:
            piped = start_watched(program=read_it_all, output=output, input_piped=True)
            assert piped.stdin is not None
            piped.stdin.write('asked')
            piped.stdin.close()
            wait_for_exit(child=piped)
            stop_command(process=piped)

        assert output_path.read_text(encoding='utf-8').splitlines() == ["'asked'"]

    def test_a_command_that_is_not_there_leaves_nothing(self, tmp_path):
        """The harness fails a test that leaves the watcher (tests/child_process_guard.py)."""
        with (
            (tmp_path / 'output').open('w', encoding='utf-8') as output,
            pytest.raises(FileNotFoundError),
        ):
            start_command(
                command=[str(tmp_path / 'not-there')],
                environment=os.environ,
                output=output,
                options=process.StartOptions(ends_with_this_process=True),
            )

    @pytest.mark.skipif(sys.platform == 'win32', reason='Windows has no watcher')
    def test_no_child_starts_without_its_watcher(self, tmp_path, mocker):
        mocker.patch.object(process, 'WATCHER_MODULE', 'glitchygames.not_there')
        started = mocker.spy(process, 'WatchedChild')

        with (
            (tmp_path / 'output').open('w', encoding='utf-8') as output,
            pytest.raises(
                process.ChildWatcherError, match=r'No module named glitchygames\.not_there'
            ),
        ):
            start_watched(program='pass', output=output)

        started.assert_not_called()


class StandInWatchedChild(process.WatchedChild):
    """A child that was never started: it runs until it is signalled, terminated or killed."""

    # Its exit status when it has ended by the first look, None when it runs
    ends_at_once_with: int | None = None

    def __init__(self, command, **settings):
        """Start nothing, unless the command is the one that is not there.

        Raises:
            FileNotFoundError: For that command.

        """
        self.returncode = None
        self.stdin = self.stdout = self.stderr = None
        if command == ['not-there']:
            raise FileNotFoundError
        self.pid = 4343
        self.refuses_the_kill = False
        self.signals = []
        self.process_group = settings['process_group']

    def poll(self):
        """Return its exit status, None while it runs."""
        if self.returncode is None:
            self.returncode = self.ends_at_once_with
        return self.returncode

    def wait(self, timeout=None):
        """End, as it was signalled before each wait, unless it can't be.

        Returns:
            Its exit status.

        Raises:
            TimeoutExpired: If it runs on.

        """
        if timeout is not None and (
            self.refuses_the_kill
            or (self.ends_at_once_with is None and timeout == process.ENDING_SECONDS)
        ):
            raise process.TimeoutExpired(cmd='game', timeout=timeout)
        if self.poll() is None:
            self.returncode = -15
        return self.returncode

    def send_signal(self, sig):
        """Take a signal sent to it alone."""
        self.signals.append(sig)

    def terminate(self):
        """End at the next wait."""

    def kill(self):
        """End at the next wait."""


class TestAChildThatEndsWithThisProcessOnEveryPlatform:
    """Each platform's own steps, with stand-ins, so each CI host runs the other's too."""

    @pytest.fixture(autouse=True)
    def stand_in_child(self, mocker):
        mocker.patch.object(process, 'WatchedChild', StandInWatchedChild)

    def start(self, *, command: str = 'game') -> StandInWatchedChild:
        """Start the stand-in, its output to the null device.

        Returns:
            The child.

        """
        with Path(os.devnull).open('w', encoding='utf-8') as output:
            child = start_command(
                command=[command],
                environment={},
                output=output,
                options=process.StartOptions(ends_with_this_process=True),
            )
        assert isinstance(child, StandInWatchedChild)
        return child

    @pytest.fixture
    def job(self, mocker):
        """Windows, with a stand-in for its job.

        Returns:
            The job.

        """
        mocker.patch.object(process.sys, 'platform', 'win32')
        return mocker.patch.object(process, 'KillOnCloseJob').return_value

    def test_on_windows_it_is_in_a_job_until_it_is_stopped(self, job):
        child = self.start()
        closed_while_it_ran = job.close.called
        stop_command(process=child)

        job.add.assert_called_once_with(process_id=4343)
        assert child.process_group is None
        assert not closed_while_it_ran
        job.close.assert_called_once_with()
        assert child.returncode is not None

    def test_on_windows_a_job_that_refuses_it_is_closed_and_it_is_ended(self, job):
        job.add.side_effect = WindowsJobError('refused')

        with pytest.raises(WindowsJobError):
            self.start()

        job.close.assert_called_once_with()

    def test_on_windows_one_that_ended_before_the_job_keeps_its_status(self, job, mocker):
        """Windows takes no ended process into a job; there is nothing left to end."""
        job.add.side_effect = WindowsJobError('refused')
        mocker.patch.object(StandInWatchedChild, 'ends_at_once_with', 3)

        child = self.start()
        stop_command(process=child)

        assert child.returncode == 3
        job.close.assert_called_once_with()

    def test_on_windows_a_command_that_is_not_there_closes_the_job(self, job):
        with pytest.raises(FileNotFoundError):
            self.start(command='not-there')

        job.close.assert_called_once_with()

    @pytest.fixture
    def group(self, mocker):
        """POSIX, with a stand-in watcher whose group is gone once it is reaped.

        Returns:
            Each signal its group was sent.

        """
        mocker.patch.object(process.sys, 'platform', 'linux')
        mocker.patch.object(
            process,
            'signal',
            SimpleNamespace(
                SIGTERM=signal.SIGTERM,
                SIGKILL=SIGKILL_NUMBER,
                SIG_IGN=signal.SIG_IGN,
                getsignal=lambda _number: signal.SIG_DFL,
            ),
        )
        watcher = mocker.Mock(
            pid=4242,
            returncode=None,
            stdin=io.StringIO(),
            stdout=io.StringIO('ready\n'),
            stderr=io.StringIO(),
        )

        def reap() -> int:
            watcher.returncode = -SIGKILL_NUMBER
            return watcher.returncode

        watcher.wait.side_effect = reap
        mocker.patch.object(process.subprocess, 'Popen', return_value=watcher)
        sent = []

        def send(group, number):
            assert group == watcher.pid
            sent.append(number)
            if watcher.returncode is not None:
                raise ProcessLookupError

        mocker.patch.object(process.os, 'killpg', create=True, side_effect=send)
        self.group_of_the_child = mocker.patch.object(
            process.os, 'getpgid', create=True, return_value=4242
        )
        self.watcher = watcher
        return sent

    def test_on_posix_it_is_stopped_with_its_watchers_group(self, group):
        """Asked, killed with the watcher, and looked at once the watcher is reaped."""
        child = self.start()
        told = self.watcher.stdin.getvalue()
        sent_while_it_ran = list(group)
        stop_command(process=child)
        sent = list(group)
        stop_command(process=child)

        assert child.process_group == 4242
        assert told == '4343\n'
        assert sent_while_it_ran == []
        # The last is a look, which reaches nobody: the id is free once the watcher is reaped
        assert sent == [signal.SIGTERM, SIGKILL_NUMBER, 0]
        assert child.signals == []
        # Its group's id may be another's by now
        assert group == sent

    def test_on_posix_one_that_ended_is_not_asked(self, group):
        child = self.start()
        child.returncode = 0

        stop_command(process=child)

        assert group == [SIGKILL_NUMBER, 0]

    @pytest.mark.parametrize('answer', [{'return_value': 77}, {'side_effect': ProcessLookupError}])
    def test_on_posix_one_outside_the_group_is_asked_itself(self, group, answer):
        """As one that left it, or that is ending, when macOS no longer knows its group."""
        child = self.start()
        self.group_of_the_child.configure_mock(**answer)

        stop_command(process=child)

        assert child.signals == [signal.SIGTERM]
        assert group == [signal.SIGTERM, SIGKILL_NUMBER, 0]

    def test_on_posix_a_reaped_watchers_group_is_signalled_only_while_the_child_is_in_it(
        self, group
    ):
        """The child holds the group's id then. Without it the id may be another's."""
        child = self.start()
        self.watcher.returncode = -SIGKILL_NUMBER
        self.group_of_the_child.return_value = 77

        stop_command(process=child)

        assert child.signals == [signal.SIGTERM]
        assert child.returncode is not None
        assert group == []

    def test_on_posix_each_signal_is_sent_once_and_each_waited_for_once(self, group, mocker):
        """A first signal that is SIGTERM is not sent again a grace later: one grace, then the kill.

        A pytest run takes a second signal as a wish to skip its cleanup.
        """
        child = self.start()

        def wait(timeout: float):
            if SIGKILL_NUMBER not in group:
                raise process.TimeoutExpired(cmd='game', timeout=timeout)
            child.returncode = -SIGKILL_NUMBER
            return child.returncode

        waits = mocker.patch.object(child, 'wait', side_effect=wait)

        stop_command(process=child, first_signal=signal.SIGTERM)

        assert group == [signal.SIGTERM, SIGKILL_NUMBER, SIGKILL_NUMBER, 0]
        assert child.signals == [SIGKILL_NUMBER]
        assert waits.call_count == 2

    def test_on_posix_one_that_cannot_be_killed_is_an_error_not_a_hang(self, group):
        """A program running as another user, for one, whose signals are refused."""
        child = self.start()
        child.refuses_the_kill = True

        with pytest.raises(process.ProcessGroupSurvivedError, match='4343'):
            stop_command(process=child, first_signal=SIGKILL_NUMBER)

        assert SIGKILL_NUMBER in child.signals
        assert group[0] == SIGKILL_NUMBER

    def test_on_posix_a_command_that_is_not_there_ends_the_watcher(self, group):
        with pytest.raises(FileNotFoundError):
            self.start(command='not-there')

        assert group == [SIGKILL_NUMBER]
        assert self.watcher.returncode is not None

    def test_on_posix_a_watcher_that_is_not_ready_is_an_error(self, group):
        self.watcher.stdout = io.StringIO()
        self.watcher.stderr = io.StringIO('why')

        with pytest.raises(process.ChildWatcherError, match='why'):
            self.start()

        assert group == [SIGKILL_NUMBER]


class StandInGroup:
    """``os.killpg`` for a stand-in child's process group, answering as a real group does.

    Every signal is recorded in ``calls``. Once the child (the group's leader) has been reaped,
    the group has no members (a stand-in child starts nothing), so every signal then raises
    ``ProcessLookupError``, as killpg does for a group that is gone. Before that each call
    answers with the next of ``answers`` (None: delivered; an exception class: raised), and
    with delivery once they run out. Build it after the child's ``wait`` is configured: it
    wraps that wait to learn when the child is reaped.
    """

    def __init__(self, *, child, answers=()):
        """Wrap the child's wait, and keep the answers for the calls before it is reaped."""
        self.calls: list[tuple[int, int]] = []
        self._answers = list(answers)
        self._reaped = False
        configured = child.wait.side_effect
        returned = child.wait.return_value
        # Mock keeps a list side_effect as an iterator
        outcomes = configured if hasattr(configured, '__next__') else None

        def reaping_wait(*args, **kwargs):
            if outcomes is not None:
                outcome = next(outcomes)
            elif configured is not None:
                outcome = configured
            else:
                outcome = returned
            if isinstance(outcome, BaseException) or (
                isinstance(outcome, type) and issubclass(outcome, BaseException)
            ):
                raise outcome
            self._reaped = True
            return outcome

        child.wait.side_effect = reaping_wait

    def __call__(self, group: int, signal_number: int) -> None:
        self.calls.append((group, signal_number))
        if self._reaped:
            raise ProcessLookupError
        if self._answers:
            answer = self._answers.pop(0)
            if answer is not None:
                raise answer


class TestStopCommandOnEveryPlatform:
    """stop_command's steps with a stand-in child, for both platforms' branches on every host.

    The platform and the signals are faked (Windows has no SIGKILL or killpg), so each CI host
    runs the other's branch too and nothing real is signalled.
    """

    @pytest.fixture(params=['linux', 'win32'])
    def platform(self, request, mocker):
        mocker.patch.object(process.sys, 'platform', request.param)
        mocker.patch.object(
            process, 'signal', SimpleNamespace(SIGTERM=signal.SIGTERM, SIGKILL=SIGKILL_NUMBER)
        )
        return request.param

    def test_an_ended_child_is_not_signalled_and_its_empty_group_once(self, mocker, platform):
        """Ended already: never waited for again; on POSIX its group is asked once, and is gone.

        What an ended child left in its group would get the stop's first signal (the
        real-process test covers that); a group already gone answers ESRCH, and that is all.
        """
        child = mocker.Mock(pid=4242)
        child.poll.return_value = 0
        group_signal = mocker.patch.object(
            process.os, 'killpg', create=True, side_effect=ProcessLookupError
        )

        stop_command(process=child)

        child.wait.assert_not_called()
        child.terminate.assert_not_called()
        if platform == 'win32':
            group_signal.assert_not_called()
        else:
            assert [call.args for call in group_signal.call_args_list] == [(4242, signal.SIGTERM)]

    @pytest.mark.parametrize(
        'first_answer',
        [None, PermissionError],
        ids=['a-member-still-runs', 'only-zombies-left'],
    )
    def test_an_ended_childs_group_that_is_still_there_is_emptied(
        self, mocker, platform, first_answer
    ):
        """Ended already, but its group still answers: what it left gets the signal, then looked at.

        Delivered: a member the child forked still runs. PermissionError: macOS answers EPERM for
        a group left with only an unreaped zombie. Either way the group is then looked at (signal
        0) until it is gone. Only the real-process test reached this before, and only when the
        child's end and the stop fell in the right order, so CI's coverage missed it (#263).
        """
        child = mocker.Mock(pid=4242)
        child.poll.return_value = 0
        group = StandInGroup(child=child, answers=[first_answer, ProcessLookupError])
        group_signal = mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child)

        child.wait.assert_not_called()
        child.terminate.assert_not_called()
        if platform == 'win32':
            group_signal.assert_not_called()
        else:
            assert group.calls == [(4242, signal.SIGTERM), (4242, 0)]

    def test_a_child_that_ends_at_the_first_request_is_only_reaped(self, mocker, platform):
        """Asked once and ended within the grace: waited for once, never asked again or killed.

        On POSIX only the real-process tests (skipped on Windows) took this path, so the Windows
        job left its ``return`` uncovered (#192's build-and-test-windows).
        """
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        group = StandInGroup(child=child)
        group_signal = mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child)

        child.wait.assert_called_once_with(timeout=process.STOP_GRACE_SECONDS)
        if platform == 'win32':
            child.terminate.assert_called_once_with()
            child.kill.assert_not_called()
            group_signal.assert_not_called()
        else:
            # Asked once, then the group is looked at (signal 0) and found gone
            assert group.calls == [(4242, signal.SIGTERM), (4242, 0)]

    def test_a_child_that_outlives_the_grace_period_is_killed_and_reaped(self, mocker, platform):
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.side_effect = [process.TimeoutExpired(cmd='game', timeout=1.0), 0]
        group = StandInGroup(child=child)
        group_signal = mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child)

        # Asked to end, waited for, then killed and reaped: by its group on POSIX, itself on
        # Windows
        assert child.wait.call_count == 2
        if platform == 'win32':
            child.terminate.assert_called_once_with()
            child.kill.assert_called_once_with()
            group_signal.assert_not_called()
        else:
            # After the kill, whatever is left in the group is killed at once: nothing is
            assert group.calls == [
                (4242, signal.SIGTERM),
                (4242, SIGKILL_NUMBER),
                (4242, SIGKILL_NUMBER),
            ]

    def test_a_first_signal_that_does_not_end_it_is_followed_by_sigterm_then_the_kill(
        self, mocker, platform
    ):
        """SIGINT first (a pytest run's Ctrl-C), then SIGTERM, then SIGKILL, a grace apart.

        Windows has no group SIGINT here: it terminates, then kills, as before.
        """
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        # Every wait but the last outlives the grace: Windows waits after terminating and after
        # killing, POSIX after each of SIGINT, SIGTERM and SIGKILL
        graces_outlived = 1 if platform == 'win32' else 2
        child.wait.side_effect = [
            *[process.TimeoutExpired(cmd='pytest', timeout=1.0)] * graces_outlived,
            0,
        ]
        group = StandInGroup(child=child)
        group_signal = mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child, first_signal=signal.SIGINT)

        if platform == 'win32':
            child.terminate.assert_called_once_with()
            child.kill.assert_called_once_with()
            group_signal.assert_not_called()
        else:
            assert group.calls == [
                (4242, signal.SIGINT),
                (4242, signal.SIGTERM),
                (4242, SIGKILL_NUMBER),
                (4242, SIGKILL_NUMBER),
            ]
            assert child.wait.call_count == 3


class TestStopCommandRacingTheChildsEnd:
    """A child that ends between stop_command's poll() and its signal is only reaped (POSIX).

    macOS answers a signal to a group whose leader is exiting (or an unreaped zombie) with
    EPERM, even before poll() sees the exit, and a group already gone answers ESRCH: neither is
    a failure to stop the child, which is then waited for.
    """

    @pytest.fixture(autouse=True)
    def posix(self, mocker):
        mocker.patch.object(process.sys, 'platform', 'linux')
        mocker.patch.object(
            process, 'signal', SimpleNamespace(SIGTERM=signal.SIGTERM, SIGKILL=SIGKILL_NUMBER)
        )

    @pytest.mark.parametrize('error', [PermissionError, ProcessLookupError])
    def test_a_child_ending_as_the_sigterm_is_sent_is_only_reaped(self, mocker, error):
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        group = StandInGroup(child=child, answers=[error])
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child)

        # Signalled once (no SIGKILL), waited for, then the group is looked at and found gone
        assert group.calls == [(4242, signal.SIGTERM), (4242, 0)]
        child.wait.assert_called_once_with(timeout=process.STOP_GRACE_SECONDS)

    @pytest.mark.parametrize('error', [PermissionError, ProcessLookupError])
    def test_a_child_ending_as_the_sigkill_is_sent_is_only_reaped(self, mocker, error):
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.side_effect = [process.TimeoutExpired(cmd='game', timeout=1.0), 0]
        group = StandInGroup(child=child, answers=[None, error])
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=group)

        stop_command(process=child)

        assert child.wait.call_count == 2
        # The kill raced the child's end: whatever is left is killed at once, and nothing is
        assert group.calls[-1] == (4242, SIGKILL_NUMBER)

    def test_a_signal_refused_while_the_child_keeps_running_is_raised(self, mocker):
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.side_effect = process.TimeoutExpired(cmd='game', timeout=1.0)
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=PermissionError)

        with pytest.raises(PermissionError):
            stop_command(process=child)

    def test_a_child_still_running_when_the_stop_raises_keeps_its_pipes(self, mocker):
        """Only a reaped child's pipes are closed: one still running may yet be read or stopped."""
        child = mocker.Mock(pid=4242, returncode=None)
        child.poll.return_value = None
        child.wait.side_effect = process.TimeoutExpired(cmd='game', timeout=1.0)
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=PermissionError)

        with pytest.raises(PermissionError):
            stop_command(process=child)

        child.stdout.close.assert_not_called()
        child.stderr.close.assert_not_called()
        child.stdin.close.assert_not_called()


class TestStopCommandEmptiesTheGroup:
    """When stop_command returns, nothing is left in the child's process group (POSIX).

    The group answers through a stand-in killpg built from its contract: a signal reaches every
    member present, ESRCH (ProcessLookupError) once no member is left, and on macOS EPERM
    (PermissionError) while every member left is ending. The grace is five looks long, and the
    looks do not sleep.

    ``ps``, which names what is left, is a stand-in too, printing a canned listing in its
    ``-o pid=,pgid=,stat=,command=`` format: Windows has no ``/bin/ps`` (these tests failed there
    with WinError 2, #263), and a real listing could hold a real group 4242.
    """

    LOOKS_IN_A_GRACE = 5
    # Processes of other groups only, as ps right-aligns its numbers: none is in group 4242
    OTHER_GROUPS = (
        '    1     1 Ss   /sbin/launchd\n  812   812 S+   /usr/bin/python3 -m http.server 8000\n'
    )

    @pytest.fixture(autouse=True)
    def posix(self, mocker):
        mocker.patch.object(process.sys, 'platform', 'linux')
        mocker.patch.object(
            process, 'signal', SimpleNamespace(SIGTERM=signal.SIGTERM, SIGKILL=SIGKILL_NUMBER)
        )
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.05)
        mocker.patch.object(process, 'GROUP_LOOK_SECONDS', 0.01)
        mocker.patch('glitchygames.clock.raw_sleep')
        self._ps_lists(mocker, listing=self.OTHER_GROUPS)

    @staticmethod
    def _ps_lists(mocker, *, listing):
        """Make ``ps`` print ``listing``, as ``_list_group`` runs it."""

        def stand_in_ps(command, **options):
            assert command == [
                process.PROCESS_LISTER,
                '-A',
                '-ww',
                '-o',
                'pid=,pgid=,stat=,command=',
            ]
            assert options == {'capture_output': True, 'text': True, 'check': False}
            return subprocess.CompletedProcess(args=command, returncode=0, stdout=listing)

        mocker.patch.object(process.subprocess, 'run', side_effect=stand_in_ps)

    @staticmethod
    def _group_answering(answers):
        """Return a stand-in killpg answering each call with the next answer, and its calls.

        Returns:
            The stand-in and the list it records each (group, signal) call in.
        """
        calls = []
        remaining = list(answers)

        def killpg(group: int, signal_number: int) -> None:
            calls.append((group, signal_number))
            answer = remaining.pop(0)
            if answer is not None:
                raise answer

        return killpg, calls

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_a_member_left_after_a_gentle_stop_gets_the_grace_then_is_killed(self, mocker):
        """It may still be handling the signal: looked at for the grace, then killed."""
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        looks = [None] * self.LOOKS_IN_A_GRACE
        killpg, calls = self._group_answering([None, *looks, None, ProcessLookupError])
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)

        stop_command(process=child)

        assert calls == [
            (4242, signal.SIGTERM),
            *[(4242, 0)] * self.LOOKS_IN_A_GRACE,
            (4242, SIGKILL_NUMBER),
            (4242, SIGKILL_NUMBER),
        ]

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_killing_after_a_gentle_stop_is_logged(self, mocker, caplog):
        """A member still tearing down loses its cleanup to the kill: said, so it can be found."""
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        looks = [None] * self.LOOKS_IN_A_GRACE
        killpg, _ = self._group_answering([None, *looks, ProcessLookupError])
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)

        with caplog.at_level(logging.WARNING, logger=process.__name__):
            stop_command(process=child)

        assert [record.getMessage() for record in caplog.records] == [
            (
                'Process group 4242 still has processes a grace after the gentle stop; '
                'killing: none listed'
            )
        ]

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_a_group_that_outlives_the_kill_raises_naming_it(self, mocker):
        """Never a silent return: the error names the group and how to list what is left."""
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        killpg, calls = self._group_answering([None] * (1 + 2 * self.LOOKS_IN_A_GRACE))
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)

        # No real process is in a stand-in group, so ps lists none of it
        with pytest.raises(
            process.ProcessGroupSurvivedError,
            match=r'Process group 4242 still has processes a grace after SIGKILL: none listed',
        ):
            stop_command(process=child)

        assert calls[-self.LOOKS_IN_A_GRACE :] == [(4242, SIGKILL_NUMBER)] * self.LOOKS_IN_A_GRACE

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_the_error_names_each_survivor_by_pid_and_command_line(self, mocker):
        """What ps lists in the group is named, so the survivor can be found and stopped."""
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        killpg, _ = self._group_answering([None] * (1 + 2 * self.LOOKS_IN_A_GRACE))
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)
        self._ps_lists(
            mocker,
            listing=(
                self.OTHER_GROUPS
                + ' 4250  4242 S    /bin/sleep 60\n'
                + ' 4251  4242 R+   /usr/bin/python3 worker.py --role audio\n'
            ),
        )

        with pytest.raises(process.ProcessGroupSurvivedError) as survived:
            stop_command(process=child)

        assert str(survived.value) == (
            'Process group 4242 still has processes a grace after SIGKILL: '
            '4250 /bin/sleep 60; 4251 /usr/bin/python3 worker.py --role audio'
        )

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_a_group_ps_lists_only_zombies_of_is_not_a_survivor(self, mocker):
        """Zombies run nothing: a group still answering with only zombies in it ends quietly.

        The stand-in counterpart of the real-process zombie test, which cannot run on Windows.
        """
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        killpg, calls = self._group_answering([None] * (1 + 2 * self.LOOKS_IN_A_GRACE))
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)
        self._ps_lists(mocker, listing=self.OTHER_GROUPS + ' 4250  4242 Z+   (true)\n')

        stop_command(process=child)

        assert calls[-1] == (4242, SIGKILL_NUMBER)

    def test_a_group_of_ending_members_is_looked_at_until_it_is_gone(self, mocker):
        """A group whose members are all ending refuses signals on macOS: no error, look again."""
        child = mocker.Mock(pid=4242)
        child.poll.return_value = None
        child.wait.return_value = 0
        killpg, calls = self._group_answering([
            None,
            PermissionError,
            PermissionError,
            ProcessLookupError,
        ])
        mocker.patch.object(process.os, 'killpg', create=True, side_effect=killpg)

        stop_command(process=child)

        assert calls == [(4242, signal.SIGTERM), (4242, 0), (4242, 0), (4242, 0)]


@pytest.mark.skipif(sys.platform == 'win32', reason='process groups are POSIX')
class TestStopCommand:
    """stop_command ends the child's whole group and reaps the child."""

    def test_the_child_and_its_grandchild_are_stopped(self, tmp_path):
        """SIGTERM to the group ends both."""
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', CHILD_WITH_GRANDCHILD],
                environment=os.environ,
                output=output,
            )
            grandchild_pid = int(first_line(path=output_path))

            stop_command(process=child)

        assert child.returncode is not None
        wait_until(lambda: not is_running(pid=grandchild_pid), what='the grandchild being gone')

    def test_a_child_ignoring_sigterm_is_killed(self, tmp_path, mocker):
        """After the grace period the group is killed."""
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.2)
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', CHILD_IGNORING_TERMINATE],
                environment=os.environ,
                output=output,
            )
            assert first_line(path=output_path) == 'ready'

            stop_command(process=child)

        assert child.returncode == -9

    @pytest.mark.parametrize(
        ('ignored', 'last_words', 'returncode'),
        [
            ((), 'interrupted', 0),
            (('SIGINT',), 'terminated', 0),
            (('SIGINT', 'SIGTERM'), '', -SIGKILL_NUMBER),
        ],
        ids=['sigint-ends-it', 'sigterm-after-the-grace', 'killed-after-both'],
    )
    def test_a_stop_that_starts_with_sigint_escalates_only_as_far_as_needed(
        self, tmp_path, mocker, ignored, last_words, returncode
    ):
        """``first_signal=SIGINT``: the group gets SIGINT, then SIGTERM, then SIGKILL.

        A pytest run turns SIGINT into an orderly KeyboardInterrupt in every worker, so every
        test's cleanup runs; SIGTERM (no handler in pytest) killed workers without any.
        """
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.5)
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', child_reporting_its_signal(ignored=ignored)],
                environment=os.environ,
                output=output,
            )
            assert first_line(path=output_path) == 'ready'

            stop_command(process=child, first_signal=signal.SIGINT)

        assert child.returncode == returncode
        assert output_path.read_text(encoding='utf-8').splitlines()[1:] == (
            [last_words] if last_words else []
        )

    # By name, read in the test: the parameters are built at collection, also on Windows, whose
    # signal module has no SIGKILL (the class is skipped there, its parameters are not)
    @pytest.mark.parametrize(
        'first_signal_name',
        [
            # The gentle stop gives the member a grace, then kills it, and says so
            pytest.param(
                'SIGTERM',
                marks=pytest.mark.expected_log(
                    'WARNING', 'glitchygames.process', 'still has processes a grace after'
                ),
            ),
            'SIGKILL',
        ],
    )
    def test_a_member_the_group_signal_missed_is_stopped_too(
        self, tmp_path, mocker, first_signal_name
    ):
        """When stop_command returns, nothing is left in the child's group.

        On macOS a group signal can miss a member the group forks while the signal is
        delivered (bugs/2026-11-20-killpg-misses-a-process-forked-during-it-on-macos.md): the
        leader dies and the new member runs on, holding the child's pipes. The stand-in signal
        follows killpg's contract for that case: the first one reaches the leader only, as if
        the member were forked during its delivery; every later one is the real killpg.
        """
        first_signal = getattr(signal, first_signal_name)
        real_killpg = os.killpg
        missed = []

        def killpg_missing_a_forked_member(group: int, signal_number: int) -> None:
            if not missed and signal_number != 0:
                missed.append(signal_number)
                os.kill(group, signal_number)
                return
            real_killpg(group, signal_number)

        mocker.patch.object(process.os, 'killpg', side_effect=killpg_missing_a_forked_member)
        # A gently stopped group's member gets the grace before the kill: keep it short
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.5)
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=['/bin/sh', '-c', 'sleep 60 & echo "$!"; wait'],
                environment=os.environ,
                output=output,
            )
            member_pid = int(first_line(path=output_path))

            stop_command(process=child, first_signal=first_signal)

        assert missed == [first_signal]
        assert child.returncode is not None
        with pytest.raises(ProcessLookupError):
            real_killpg(child.pid, 0)
        assert not is_running(pid=member_pid)

    def test_a_child_that_ended_first_has_its_group_emptied(self, tmp_path, mocker):
        """The leader alone was stopped (SIGTERM to it, not its group); its member is not left.

        As the orphaned-process reproducer's sigterm-leader mode leaves a pytest run: the
        controller gone, its workers still in its group. stop_command, called after, finds the
        child ended and empties its group (it no longer returns at the reap alone).
        """
        # The member left gets the grace before the kill: keep it short
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.2)
        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=['/bin/sh', '-c', 'sleep 60 & echo "$!"; wait'],
                environment=os.environ,
                output=output,
            )
            member_pid = int(first_line(path=output_path))
            os.kill(child.pid, signal.SIGTERM)
            wait_for_exit(child=child, what='the child ending after its SIGTERM')

            stop_command(process=child)

        with pytest.raises(ProcessLookupError):
            os.killpg(child.pid, 0)
        assert not is_running(pid=member_pid)

    def test_a_group_that_outlives_the_kill_is_named_with_its_members(self, tmp_path, mocker):
        """The error lists each process left in the group: its pid and command line.

        A process in uninterruptible sleep (state D) dies only when it wakes, whatever it is
        sent: the stand-in killpg answers as for a delivered signal and delivers nothing, so
        the group's sleep outlives the grace after the kill as such a process would.
        """
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.05)
        real_killpg = os.killpg

        def killpg_reaching_the_leader_only(group: int, signal_number: int) -> None:
            if signal_number != 0:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(group, signal_number)

        output_path = tmp_path / 'output.txt'
        with output_path.open('w', encoding='utf-8') as output:
            child = start_command(
                command=['/bin/sh', '-c', 'sleep 60 & echo "$!"; wait'],
                environment=os.environ,
                output=output,
            )
            member_pid = int(first_line(path=output_path))
            mocker.patch.object(process.os, 'killpg', side_effect=killpg_reaching_the_leader_only)
            try:
                with pytest.raises(process.ProcessGroupSurvivedError) as raised:
                    stop_command(process=child, first_signal=signal.SIGKILL)
            finally:
                with contextlib.suppress(ProcessLookupError):
                    real_killpg(child.pid, signal.SIGKILL)

        assert f'Process group {child.pid} still has processes' in str(raised.value)
        assert f'{member_pid} sleep 60' in str(raised.value)

    @pytest.mark.expected_log('WARNING', 'glitchygames.process', 'Process group')
    def test_a_group_left_with_only_an_unreaped_zombie_counts_as_empty(self, mocker):
        """A zombie runs nothing: a group holding only zombies is not a group that survived.

        The member's parent is this process, outside the group, and has not reaped it yet, so
        the zombie stays in the group after its leader is stopped (macOS answers the group's
        signals with EPERM, Linux delivers them to nobody). The same zombie rule as the
        child-process guard's (glitchygames.process.is_zombie_state).
        """
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', 0.05)
        leader = subprocess.Popen(['/bin/sleep', '60'], process_group=0, text=True)
        member = subprocess.Popen(['/usr/bin/true'], process_group=leader.pid)
        try:
            os.waitid(os.P_PID, member.pid, os.WEXITED | os.WNOWAIT)

            stop_command(process=leader)

            assert leader.returncode == -signal.SIGTERM
        finally:
            with contextlib.suppress(ProcessLookupError):
                leader.kill()
            wait_for_exit(child=leader, what='the leader ending')
            wait_for_exit(child=member, what='the member ending')

    def test_a_finished_child_is_only_reaped(self, tmp_path):
        """Nothing is signalled once the child has ended."""
        with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
            child = start_command(
                command=[sys.executable, '-c', 'pass'], environment=os.environ, output=output
            )
            wait_for_exit(child=child)

            stop_command(process=child)

        assert child.returncode == 0


# A child that writes its process id to the file it is given, then never ends on its own
CHILD_THAT_NEVER_ENDS = (
    PUBLISH_FILE_SOURCE + 'import os, sys, time\n'
    "publish_file(sys.argv[1], f'{os.getpid()}\\n')\n"
    'time.sleep(60)\n'
)
# The same, ignoring SIGTERM (so only the kill ends it)
CHILD_THAT_NEVER_ENDS_IGNORING_TERMINATE = (
    'import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n' + CHILD_THAT_NEVER_ENDS
)
# How long the children above get before their timeout
SHORT_TIMEOUT_SECONDS = 1.0


# A killed child's status on POSIX (-SIGKILL), written out: Windows' signal module has no SIGKILL
KILLED_STATUS = -9


class ChildThatOutlivesTheGracePeriod:
    """Stands in for a child that ignores the request to stop: only the kill ends it.

    A real one cannot exist on Windows (``terminate`` is ``TerminateProcess`` there), so the
    kill path is checked with this on every platform.
    """

    def __init__(self) -> None:
        """Record nothing yet."""
        self.calls: list[tuple[str, float | None]] = []

    def terminate(self) -> None:
        """Record the request to stop (and ignore it)."""
        self.calls.append(('terminate', None))

    def kill(self) -> None:
        """Record the kill."""
        self.calls.append(('kill', None))

    def wait(self, timeout: float | None = None) -> int:
        """Time out while given a timeout (still running); else end, killed.

        Returns:
            The killed child's status.

        Raises:
            subprocess.TimeoutExpired: While given a timeout.

        """
        self.calls.append(('wait', timeout))
        if timeout is not None:
            raise subprocess.TimeoutExpired(cmd='game', timeout=timeout)
        return KILLED_STATUS


def test_a_child_still_running_after_the_grace_period_is_killed_then_reaped():
    """Asked to stop, still running STOP_GRACE_SECONDS later: killed, then waited for."""
    child = ChildThatOutlivesTheGracePeriod()

    process.stop_and_reap(process=cast('subprocess.Popen[str]', child))

    assert child.calls == [
        ('terminate', None),
        ('wait', process.STOP_GRACE_SECONDS),
        ('kill', None),
        ('wait', None),
    ]


def test_a_child_still_running_at_its_timeout_raises_once_stopped(tmp_path):
    """On every platform (Windows too): the timeout raises TimeoutExpired after the stop.

    Whether the child is gone is checked on POSIX only (``TestRunCommandStoppedAtTimeout``):
    signal 0 to a process id is POSIX.
    """
    with pytest.raises(process.TimeoutExpired):
        process.run_command_stopped_at_timeout(
            command=[sys.executable, '-c', CHILD_THAT_NEVER_ENDS, str(tmp_path / 'child.pid')],
            environment=os.environ,
            timeout_seconds=SHORT_TIMEOUT_SECONDS,
        )


@pytest.mark.skipif(sys.platform == 'win32', reason='signal 0 to a process id is POSIX')
class TestRunCommandStoppedAtTimeout:
    """``run_command_stopped_at_timeout`` stops a child that outlives its timeout, then reaps it.

    Asked to stop first (SIGTERM: a game's engine then ends its own children), killed only if
    it is still running after STOP_GRACE_SECONDS; either way reaped (no zombie is left), and the
    timeout raised.
    """

    def test_a_child_that_ends_in_time_gives_its_status(self, tmp_path):
        """Within its timeout: the child's exit status, in its working directory."""
        finished = process.run_command_stopped_at_timeout(
            command=[sys.executable, '-c', 'import sys; sys.exit(3)'],
            environment=os.environ,
            timeout_seconds=WAIT_SECONDS,
            working_directory=tmp_path,
        )

        assert finished.returncode == 3

    @pytest.mark.parametrize(
        'source',
        [CHILD_THAT_NEVER_ENDS, CHILD_THAT_NEVER_ENDS_IGNORING_TERMINATE],
        ids=['stopped by sigterm', 'killed after the grace period'],
    )
    def test_a_child_still_running_at_its_timeout_is_stopped_and_reaped(
        self, tmp_path, mocker, source
    ):
        """Its timeout raises TimeoutExpired, after the child is gone (not even a zombie)."""
        mocker.patch.object(process, 'STOP_GRACE_SECONDS', SHORT_TIMEOUT_SECONDS)
        pid_file = tmp_path / 'child.pid'

        with pytest.raises(process.TimeoutExpired):
            process.run_command_stopped_at_timeout(
                command=[sys.executable, '-c', source, str(pid_file)],
                environment=os.environ,
                timeout_seconds=SHORT_TIMEOUT_SECONDS * 3,
            )

        child_pid = int(first_line(path=pid_file))
        assert not is_running(pid=child_pid)


# A child that writes its process id to the file it is given, then, asked to stop (SIGTERM),
# writes 'terminated' there and ends: the gentle stop a game's engine turns into its teardown
CHILD_THAT_SAYS_IT_WAS_TERMINATED = (
    PUBLISH_FILE_SOURCE + 'import os, pathlib, signal, sys\n'
    'path = pathlib.Path(sys.argv[1])\n'
    'def terminated(signal_number, frame):\n'
    "    with path.open('a', encoding='utf-8') as file:\n"
    "        file.write('terminated\\n')\n"
    '    sys.exit(0)\n'
    'signal.signal(signal.SIGTERM, terminated)\n'
    "publish_file(path, f'{os.getpid()}\\n')\n"
) + WAIT_TO_BE_STOPPED


@pytest.mark.skipif(sys.platform == 'win32', reason='signal masks are POSIX')
@pytest.mark.parametrize(
    ('source', 'signal_name', 'words'),
    [
        (child_reporting_its_signal(ignored=()), 'SIGINT', 'interrupted'),
        (child_reporting_its_signal(ignored=()), 'SIGTERM', 'terminated'),
        (CHILD_THAT_SAYS_IT_WAS_TERMINATED, 'SIGTERM', 'terminated'),
    ],
    ids=['reports-sigint', 'reports-sigterm', 'says-terminated'],
)
def test_a_child_acts_on_a_signal_that_interrupts_no_sleep(tmp_path, source, signal_name, words):
    """A signal landing just before the child's sleep is acted on at its next step."""
    file_path = tmp_path / 'child.txt'
    with file_path.open('a', encoding='utf-8') as output:
        child = start_command(
            command=[sys.executable, '-c', SIGNALS_INTERRUPT_NO_SLEEP + source, str(file_path)],
            environment=os.environ,
            output=output,
        )
        try:
            line_once_written(path=file_path)
            child.send_signal(getattr(signal, signal_name))
            returncode = wait_for_exit(child=child)
        finally:
            stop_command(process=child, first_signal=signal.SIGKILL)

    assert returncode == 0
    assert file_path.read_text(encoding='utf-8').splitlines()[1:] == [words]


# A child that writes whether it was started with the signal named after its file ignored, then
# ends (published atomically: the test polls for the file)
CHILD_REPORTING_AN_IGNORED_SIGNAL = (
    PUBLISH_FILE_SOURCE + 'import signal, sys\n'
    'ignored = signal.getsignal(getattr(signal, sys.argv[2])) == signal.SIG_IGN\n'
    "publish_file(sys.argv[1], f'{ignored}\\n')\n"
)
# Long enough that only the interrupt ends a launch
LAUNCH_TIMEOUT_SECONDS = 60.0
# The signals the launchers defer while a child is created, as this platform has them
LAUNCH_DEFERRED_SIGNALS = [
    getattr(signal, name) for name in ('SIGINT', 'SIGTERM', 'SIGHUP') if hasattr(signal, name)
]


def raise_system_exit(signal_number: int, _frame: object) -> None:
    """Stand in for the engine's ``exit_on_signal``: a terminating signal raises SystemExit.

    Raises:
        SystemExit: Always, with 128 + the signal.

    """
    signal.signal(signal_number, signal.SIG_IGN)
    raise SystemExit(128 + signal_number)


def launch_with_run_command(*, command: list[str]) -> None:
    """Launch with ``run_command``, its output not captured (record-trace's launch)."""
    process.run_command(
        command=command,
        environment=os.environ,
        timeout_seconds=None,
        capture_output=OutputCapture.NONE,
    )


def launch_with_run_command_capturing(*, command: list[str]) -> None:
    """Launch with ``run_command``, its output captured (through pipes) and a timeout."""
    process.run_command(
        command=command,
        environment=os.environ,
        timeout_seconds=LAUNCH_TIMEOUT_SECONDS,
        capture_output=OutputCapture.APART,
    )


def launch_stopped_at_timeout(*, command: list[str]) -> None:
    """Launch with ``run_command_stopped_at_timeout`` (verify's and measure's launch)."""
    process.run_command_stopped_at_timeout(
        command=command, environment=os.environ, timeout_seconds=LAUNCH_TIMEOUT_SECONDS
    )


LAUNCHERS = pytest.mark.parametrize(
    'launch',
    [launch_with_run_command, launch_with_run_command_capturing, launch_stopped_at_timeout],
    ids=['run_command', 'run_command capturing', 'run_command_stopped_at_timeout'],
)


def line_once_written(*, path: Path) -> str:
    """Wait for a file a child creates to hold a whole first line; return it.

    Returns:
        The line, without its newline.

    """
    wait_until(
        lambda: path.is_file() and '\n' in path.read_text(encoding='utf-8'),
        what=f'the child writing a whole line to {path}',
    )
    return path.read_text(encoding='utf-8').split('\n', 1)[0]


def was_reaped(*, pid: int) -> bool:
    """Tell whether this process's child ``pid`` has been reaped (nothing left to wait for).

    A child killed but not waited for is a zombie this process can still reap: ``waitpid``
    then succeeds (and reaps it) instead of raising ``ChildProcessError``.

    Returns:
        True when the child was already reaped.

    """
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return False


def kill_if_running(*, pid: int) -> None:
    """Kill a child a failing launcher left running, so the test leaves nothing behind."""
    if pid and is_running(pid=pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, SIGKILL_NUMBER)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, 0)


@pytest.fixture
def handlers_put_back():
    """Put back this process's handlers of the deferred signals after the test, as they were.

    Yields:
        The handlers as they were before the test, by signal.

    """
    before = {
        signal_number: signal.getsignal(signal_number) for signal_number in LAUNCH_DEFERRED_SIGNALS
    }
    yield before
    for signal_number, handler in before.items():
        signal.signal(signal_number, handler)


@pytest.mark.skipif(sys.platform == 'win32', reason='signals to a thread and waitpid are POSIX')
class TestAnInterruptedLaunchStopsAndReapsItsChild:
    """However a launch ends, its child is stopped and reaped before the launcher returns.

    bugs/2026-11-20-process-stop-tests-failed-under-load.md: ``subprocess.run`` answers Ctrl-C
    with SIGKILL and no wait (CPython's bpo-25942), so ``glitchygames record-trace`` exited with
    its game a zombie. The stop is the gentle one (SIGTERM, then the kill after the grace), so a
    game's engine can close its recording; and a signal that arrives while the child is being
    created is handled once the launcher holds the child, never before.
    """

    @LAUNCHERS
    @pytest.mark.parametrize(
        'interrupt',
        [
            (signal.SIGINT, signal.default_int_handler, KeyboardInterrupt),
            (signal.SIGTERM, raise_system_exit, SystemExit),
        ],
        ids=['ctrl-c', 'sigterm'],
    )
    def test_an_interrupt_while_waiting_stops_the_child_gently_and_reaps_it(
        self, tmp_path, handlers_put_back, launch, interrupt
    ):
        """The interrupt is raised after the child said it was terminated and was reaped."""
        del handlers_put_back
        signal_number, handler, raised = interrupt
        signal.signal(signal_number, handler)
        pid_file = tmp_path / 'child.pid'
        main_thread = threading.main_thread().ident
        child_pid = 0

        def interrupt_once_the_child_runs() -> None:
            line_once_written(path=pid_file)
            signal.pthread_kill(cast('int', main_thread), signal_number)

        interrupter = threading.Thread(target=interrupt_once_the_child_runs, daemon=True)
        interrupter.start()
        try:
            with pytest.raises(raised):
                launch(
                    command=[sys.executable, '-c', CHILD_THAT_SAYS_IT_WAS_TERMINATED, str(pid_file)]
                )
            interrupter.join(timeout=WAIT_SECONDS)
            assert not interrupter.is_alive(), (
                f'hung: the interrupter did not end in {WAIT_SECONDS} s'
            )
            child_pid = int(line_once_written(path=pid_file))
            reaped = was_reaped(pid=child_pid)
        finally:
            kill_if_running(pid=child_pid)

        assert reaped
        assert pid_file.read_text(encoding='utf-8').splitlines()[1:] == ['terminated']

    @LAUNCHERS
    def test_a_signal_while_the_child_is_created_is_handled_once_it_is_held(
        self, tmp_path, mocker, handlers_put_back, launch
    ):
        """Ctrl-C that lands inside ``Popen`` (after the fork): the child is stopped and reaped.

        Raised there, before the launcher held the child, it left the child running: the
        failure seen as the crash-boundary test's SIGTERM case (a candidate there, not proven).
        """
        del handlers_put_back
        signal.signal(signal.SIGINT, signal.default_int_handler)
        pid_file = tmp_path / 'child.pid'
        started: list[int] = []
        real_popen = subprocess.Popen

        def popen_interrupted_as_it_returns(
            *arguments: Any, **keywords: Any
        ) -> subprocess.Popen[str]:
            """``Popen`` with Ctrl-C landing after the child started, before it returns.

            Returns:
                The started child.

            """
            child = real_popen(*arguments, **keywords)
            started.append(child.pid)
            line_once_written(path=pid_file)
            signal.raise_signal(signal.SIGINT)
            return child

        mocker.patch.object(subprocess, 'Popen', popen_interrupted_as_it_returns)
        try:
            with pytest.raises(KeyboardInterrupt):
                launch(
                    command=[sys.executable, '-c', CHILD_THAT_SAYS_IT_WAS_TERMINATED, str(pid_file)]
                )
            reaped = was_reaped(pid=started[0])
        finally:
            for pid in started:
                kill_if_running(pid=pid)

        assert reaped
        assert pid_file.read_text(encoding='utf-8').splitlines()[1:] == ['terminated']

    def test_run_commands_timeout_kills_the_child_at_once_and_reaps_it(self, tmp_path):
        """At its timeout ``run_command`` kills (no gentle stop: that is the other launcher's)."""
        pid_file = tmp_path / 'child.pid'
        child_pid = 0
        try:
            with pytest.raises(process.TimeoutExpired):
                process.run_command(
                    command=[
                        sys.executable,
                        '-c',
                        CHILD_THAT_SAYS_IT_WAS_TERMINATED,
                        str(pid_file),
                    ],
                    environment=os.environ,
                    # Time for the child to write its pid first, as the stop test above gives it
                    timeout_seconds=SHORT_TIMEOUT_SECONDS * 3,
                    capture_output=OutputCapture.TOGETHER,
                )
            child_pid = int(line_once_written(path=pid_file))
            reaped = was_reaped(pid=child_pid)
        finally:
            kill_if_running(pid=child_pid)

        assert reaped
        assert pid_file.read_text(encoding='utf-8').splitlines()[1:] == []

    @LAUNCHERS
    def test_the_handlers_are_put_back_after_a_launch_that_ends_and_one_interrupted(
        self, tmp_path, mocker, handlers_put_back, launch
    ):
        """The deferral's handlers are gone once the launcher returns, however it returns."""
        before = handlers_put_back

        launch(command=[sys.executable, '-c', 'pass'])
        after_an_ended_launch = {number: signal.getsignal(number) for number in before}
        mocker.patch.object(subprocess, 'Popen', side_effect=FileNotFoundError('no such game'))
        with pytest.raises(FileNotFoundError):
            launch(command=[sys.executable, '-c', 'pass'])
        after_a_failed_launch = {number: signal.getsignal(number) for number in before}

        assert after_an_ended_launch == before
        assert after_a_failed_launch == before

    @LAUNCHERS
    @pytest.mark.parametrize('signal_name', ['SIGHUP', 'SIGINT'])
    def test_a_signal_this_process_ignores_stays_ignored_in_the_child(
        self, tmp_path, handlers_put_back, launch, signal_name
    ):
        """An ignored signal is not deferred: ``nohup``'s ignored SIGHUP reaches the child.

        SIGINT too: ``run_command``'s child shares this process's group and terminal, so a
        Ctrl-C this process ignores (a shell's ``cmd &``) is not the child's to act on either.
        ``start_command``'s child, in a session of its own, starts with it at its default.
        """
        del handlers_put_back
        signal.signal(getattr(signal, signal_name), signal.SIG_IGN)
        report = tmp_path / 'ignored.txt'

        launch(
            command=[
                sys.executable,
                '-c',
                CHILD_REPORTING_AN_IGNORED_SIGNAL,
                str(report),
                signal_name,
            ]
        )

        assert line_once_written(path=report) == 'True'

    def test_a_launch_from_another_thread_defers_nothing_and_runs(self, tmp_path):
        """Handlers can be set from the main thread only: elsewhere the launch runs as it is."""
        statuses: list[int] = []

        def launch_here() -> None:
            statuses.append(
                process.run_command(
                    command=[sys.executable, '-c', 'import sys; sys.exit(3)'],
                    environment=os.environ,
                    timeout_seconds=WAIT_SECONDS,
                ).returncode
            )

        launcher = threading.Thread(target=launch_here)
        launcher.start()
        launcher.join(timeout=WAIT_SECONDS)

        assert not launcher.is_alive(), f'hung: the launch did not end within {WAIT_SECONDS} s'
        assert statuses == [3]


@LAUNCHERS
def test_a_signal_raised_while_the_child_is_created_is_handled_once_after_popen_returns(
    mocker, handlers_put_back, launch
):
    """The deferral records a signal that lands inside ``Popen`` and raises it once afterwards.

    Runs on every platform (``signal.raise_signal`` and a Python handler need no POSIX): the
    class above, which sends signals to a thread and reaps with waitpid, is POSIX only, and
    Windows' combined coverage missed the recording, and the raising again
    (coverage-combine-windows, #287).
    """
    del handlers_put_back
    events: list[str] = []

    def handle_interrupt(_signal_number: int, _frame: object) -> None:
        events.append('handled')

    signal.signal(signal.SIGINT, handle_interrupt)
    real_popen = subprocess.Popen

    def popen_interrupted_twice_as_it_returns(
        *arguments: Any, **keywords: Any
    ) -> subprocess.Popen[str]:
        """``Popen`` with two Ctrl-Cs landing after the child started, before it returns.

        Returns:
            The started child.

        """
        child = real_popen(*arguments, **keywords)
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGINT)
        events.append('popen returned')
        return child

    mocker.patch.object(subprocess, 'Popen', popen_interrupted_twice_as_it_returns)

    launch(command=[sys.executable, '-c', 'pass'])

    assert events == ['popen returned', 'handled']


@LAUNCHERS
def test_a_signal_this_process_ignores_stays_ignored_while_the_child_is_created(
    mocker, handlers_put_back, launch
):
    """An ignored SIGTERM is not deferred: it is still ignored inside ``Popen``, on every platform.

    The POSIX class's ``nohup`` test shows the effect in the child (SIGHUP, which Windows lacks);
    this one reads the handler where the child is created, so Windows covers the rule too.
    """
    del handlers_put_back
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    handlers_during_popen: list[object] = []
    real_popen = subprocess.Popen

    def popen_reading_the_terminate_handler(
        *arguments: Any, **keywords: Any
    ) -> subprocess.Popen[str]:
        """``Popen`` that notes SIGTERM's handler while the child is created.

        Returns:
            The started child.

        """
        handlers_during_popen.append(signal.getsignal(signal.SIGTERM))
        return real_popen(*arguments, **keywords)

    mocker.patch.object(subprocess, 'Popen', popen_reading_the_terminate_handler)

    launch(command=[sys.executable, '-c', 'pass'])

    assert handlers_during_popen == [signal.SIG_IGN]


class ChildInterruptedDuringItsGracePeriod(ChildThatOutlivesTheGracePeriod):
    """Stands in for a child whose grace wait a second Ctrl-C interrupts."""

    def wait(self, timeout: float | None = None) -> int:
        """Raise KeyboardInterrupt while given a timeout (the grace); else end, killed.

        Returns:
            The killed child's status.

        Raises:
            KeyboardInterrupt: While given a timeout.

        """
        self.calls.append(('wait', timeout))
        if timeout is not None:
            raise KeyboardInterrupt
        return KILLED_STATUS


def test_a_second_interrupt_during_the_grace_kills_and_reaps_before_it_is_raised():
    """Ctrl-C again while the child is given its grace: killed and reaped, then raised."""
    child = ChildInterruptedDuringItsGracePeriod()

    with pytest.raises(KeyboardInterrupt):
        process.stop_and_reap(process=cast('subprocess.Popen[str]', child))

    assert child.calls == [
        ('terminate', None),
        ('wait', process.STOP_GRACE_SECONDS),
        ('kill', None),
        ('wait', None),
    ]
