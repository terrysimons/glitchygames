"""Tests for the process-stop triage's reproducer and its probe.

The probe (scripts/process_stop_probe/sitecustomize.py) is checked in real processes, as the
reproducer runs it: a parent that terminates its child must log the send before the child logs
its receipt, with each process's start and exit.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from typing import TYPE_CHECKING

import pytest
from scripts import reproduce_process_stop_under_load as reproducer

from glitchygames.process import OutputCapture, run_command, start_command, stop_command
from tests.atomic_publish import PUBLISH_FILE_SOURCE
from tests.child_games_raise import CHILD_GAME_WATCH_FILE
from tests.signal_handlers import sigint_as_launched
from tests.stoppable_children import SIGNALS_INTERRUPT_NO_SLEEP, WAIT_TO_BE_STOPPED
from tests.wait_for_work import wait_until

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

needs_posix = pytest.mark.skipif(sys.platform == 'win32', reason='the probe logs POSIX signals')

# How long a ready child is given to reach its sleep
ASLEEP_SECONDS = 0.3
# A child that ends when terminated, once it has written the file it is given
CHILD_THAT_ENDS_WHEN_TERMINATED = (
    PUBLISH_FILE_SOURCE + 'import signal, sys\n'
    'signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(0))\n'
    'publish_file(sys.argv[1], "ready")\n'
) + WAIT_TO_BE_STOPPED
# A parent that starts the child it is given, terminates it once its handler is in place, and
# waits for it
PARENT_TERMINATING_ITS_CHILD = """
import subprocess
import sys
from pathlib import Path

ready = Path(sys.argv[1])
child = subprocess.Popen([sys.executable, '-c', sys.argv[2], str(ready)])
while not ready.exists():
    pass
child.terminate()
child.wait()
"""
# Prints whether the handler of the signal named is the same object once it has been read and put
# back, as the harness does around every test. A second argument installs a handler of its own first
PUTS_A_HANDLER_BACK = """
import signal
import sys

number = getattr(signal, sys.argv[1])
if sys.argv[2:] == ['own']:
    signal.signal(number, lambda received, frame: None)
before = signal.getsignal(number)
signal.signal(number, before)
print(signal.getsignal(number) is before)
"""
SAVE_AND_RESTORE_ROUNDS = 20
# Puts SIGTERM's handler and Python's own SIGINT handler back many times, then gets each signal
# once; prints how many times its own handler ran
SIGNALLED_AFTER_MANY_ROUNDS = f"""
import signal

handled = []
signal.signal(signal.SIGTERM, lambda received, frame: handled.append(received))
for number in (signal.SIGTERM, signal.SIGINT):
    for _ in range({SAVE_AND_RESTORE_ROUNDS}):
        signal.signal(number, signal.signal(number, signal.SIG_DFL))
signal.raise_signal(signal.SIGTERM)
try:
    signal.raise_signal(signal.SIGINT)
except KeyboardInterrupt:
    print(len(handled))
"""
SHOWS_WHETHER_SIGINT_IS_IGNORED = (
    'import signal; print(signal.getsignal(signal.SIGINT) == signal.SIG_IGN)'
)
# Prints whether the probe's file was loaded, then whether each thing it replaces is Python's own
SHOWS_WHAT_THE_PROBE_REPLACED = """
import os
import posix
import signal
import sys

print(sys.modules['sitecustomize'].__file__ == sys.argv[1])
print(signal.signal.__module__ == 'signal')
print(os.kill is posix.kill, os.killpg is posix.killpg)
# Ignored when the whole run was started so (a shell's cmd &)
print(signal.getsignal(signal.SIGINT) in {signal.default_int_handler, signal.SIG_IGN})
"""
# Two quick tests of the harness's own, run whole through its conftest and leaked-state guard
HARNESS_TEST_FILE = 'tests/test_signal_handler_isolation.py'


def run_under_the_probe(
    *, command: list[str], log: Path | None, python_path: str = str(reproducer.PROBE_DIRECTORY)
) -> tuple[str, list[dict[str, object]]]:
    """Run a command that must succeed with the probe on its path, logging to ``log`` if given.

    Returns:
        What it printed, and the events logged, in order.

    """
    environment = {**os.environ, 'PYTHONPATH': python_path}
    # Read by a nested pytest run: options meant for this one
    environment.pop('PYTEST_ADDOPTS', None)
    environment.pop(reproducer.PROBE_LOG_VARIABLE, None)
    if log is not None:
        environment[reproducer.PROBE_LOG_VARIABLE] = str(log)
    result = run_command(
        command=command,
        environment=environment,
        timeout_seconds=60,
        capture_output=OutputCapture.APART,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    if log is None or not log.exists():
        return result.stdout, []
    lines = log.read_text(encoding='utf-8').splitlines()
    return result.stdout, [json.loads(line) for line in lines]


def probed_run(*, tmp_path: Path, log: Path | None) -> list[dict[str, object]]:
    """Run the terminating parent with the probe on PYTHONPATH, logging to ``log`` if given.

    Returns:
        The events logged, in order.

    """
    _, events = run_under_the_probe(
        command=[
            sys.executable,
            '-c',
            PARENT_TERMINATING_ITS_CHILD,
            str(tmp_path / 'ready'),
            CHILD_THAT_ENDS_WHEN_TERMINATED,
        ],
        log=log,
    )
    return events


@needs_posix
def test_the_probe_logs_the_send_before_the_receipt_it_caused(tmp_path: Path):
    """Each process logs its start and exit; the parent's send precedes the child's receipt."""
    events = probed_run(tmp_path=tmp_path, log=tmp_path / 'events.jsonl')

    starts = [event for event in events if event['kind'] == 'start']
    parent, child = (event['pid'] for event in starts)
    kinds = [(event['kind'], event['pid']) for event in events if event['kind'] != 'handler']
    send = next(event for event in events if event['kind'] == 'send')
    assert send['pid'] == parent
    assert send['target'] == child
    assert send['signal'] == 15
    assert kinds.index(('send', parent)) < kinds.index(('receive', child))
    assert ('exit', child) in kinds
    assert ('exit', parent) in kinds
    # The whole command line, not the '-c' alone that sys.argv holds while site runs
    parent_command, child_command = (start['command'] for start in starts)
    assert parent_command == [
        sys.executable,
        '-c',
        PARENT_TERMINATING_ITS_CHILD,
        str(tmp_path / 'ready'),
        CHILD_THAT_ENDS_WHEN_TERMINATED,
    ]
    assert isinstance(child_command, list)
    assert child_command[0] == sys.executable


@needs_posix
def test_the_probe_does_nothing_without_its_log_variable(tmp_path: Path):
    """With no PROCESS_STOP_PROBE_LOG nothing is written, and nothing of Python's is replaced."""
    assert probed_run(tmp_path=tmp_path, log=None) == []
    assert list(tmp_path.iterdir()) in ([], [tmp_path / 'ready'])

    probe_file = str(reproducer.PROBE_DIRECTORY / 'sitecustomize.py')
    printed, _ = run_under_the_probe(
        command=[sys.executable, '-c', SHOWS_WHAT_THE_PROBE_REPLACED, probe_file], log=None
    )
    assert printed.split() == ['True'] * 5


@needs_posix
@pytest.mark.parametrize(
    ('arguments', 'handler_name'),
    [
        pytest.param(['SIGINT'], 'default_int_handler', id='pythons-own-handler'),
        pytest.param(['SIGTERM', 'own'], '<lambda>', id='a-handler-installed-under-the-probe'),
    ],
)
def test_a_handler_put_back_under_the_probe_is_the_same_object(
    tmp_path: Path, arguments: list[str], handler_name: str
):
    """The leaked-state guard compares handlers so: another object there fails the test."""
    printed, events = run_under_the_probe(
        command=[sys.executable, '-c', PUTS_A_HANDLER_BACK, *arguments],
        log=tmp_path / 'events.jsonl',
    )

    assert printed == 'True\n'
    # The probe was there, and logged the handler put back by its own name, not the wrapper's
    assert events[-2]['kind'] == 'handler'
    assert handler_name in str(events[-2]['handler'])


@needs_posix
def test_one_signal_logs_one_receipt_after_many_save_and_restore_rounds(tmp_path: Path):
    """The probe's wrappers never nest, and its handlers still do what they did: each ran once."""
    printed, events = run_under_the_probe(
        command=[sys.executable, '-c', SIGNALLED_AFTER_MANY_ROUNDS], log=tmp_path / 'events.jsonl'
    )

    receipts = [event for event in events if event['kind'] == 'receive']
    assert [receipt['signal'] for receipt in receipts] == [signal.SIGTERM, signal.SIGINT]
    # A receipt names the handler itself, not the probe's wrapper
    assert 'default_int_handler' in str(receipts[1]['handler'])
    assert printed == '1\n'


@needs_posix
def test_a_process_started_with_ctrl_c_ignored_still_ignores_it_under_the_probe(tmp_path: Path):
    """As under a shell's ``cmd &``: the probe wraps the handler it finds only if there is one."""
    with sigint_as_launched(ignored=True):
        printed, events = run_under_the_probe(
            command=[sys.executable, '-c', SHOWS_WHETHER_SIGINT_IS_IGNORED],
            log=tmp_path / 'events.jsonl',
        )

    assert printed == 'True\n'
    assert [event['kind'] for event in events] == ['start', 'exit']


@needs_posix
def test_the_harness_accepts_its_tests_run_under_the_probe(tmp_path: Path):
    """The leaked-state guard fails no test for the probe, as a round of the reproducer runs them.

    The probe is behind the child games' watch on the path, as in a child of the round's tests, so
    the events also show that the watch still runs it (tests/child_game_watch/sitecustomize.py).
    """
    printed, events = run_under_the_probe(
        command=[
            sys.executable,
            '-m',
            'pytest',
            '--dummy-only',
            '--no-cov',
            '-n',
            '0',
            '--basetemp',
            str(tmp_path / 'basetemp'),
            '--junitxml',
            str(tmp_path / 'junit.xml'),
            '-o',
            f'cache_dir={tmp_path / "cache"}',
            HARNESS_TEST_FILE,
        ],
        log=tmp_path / 'events.jsonl',
        python_path=os.pathsep.join((
            str(CHILD_GAME_WATCH_FILE.parent),
            str(reproducer.PROBE_DIRECTORY),
        )),
    )

    assert '2 passed' in printed
    assert 'handler' in {event['kind'] for event in events}


@needs_posix
def test_the_probed_child_acts_on_a_signal_that_interrupts_no_sleep(tmp_path: Path):
    """A SIGTERM landing just before the child's sleep ends it at its next step, not after 60 s."""
    ready = tmp_path / 'ready'
    with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
        child = start_command(
            command=[
                sys.executable,
                '-c',
                SIGNALS_INTERRUPT_NO_SLEEP + CHILD_THAT_ENDS_WHEN_TERMINATED,
                str(ready),
            ],
            environment=os.environ,
            output=output,
        )
        try:
            wait_until(ready.exists, what='the child to be ready')
            # Sent at once, the signal can land before the child reaches its wait, which proves
            # nothing: the child is given time to be asleep. Nothing outside the child can see
            # it inside its sleep, so this is a pause that makes the proving case likely, never
            # a wait the result depends on (the test passes either way)
            time.sleep(ASLEEP_SECONDS)
            child.terminate()
            wait_until(lambda: child.poll() is not None, what='the terminated child to end')
            returncode = child.returncode
        finally:
            stop_command(process=child, first_signal=signal.SIGKILL)

    assert returncode == 0


def test_a_round_runs_the_three_files_whole_under_xdist_keeping_its_temporary_files(
    tmp_path: Path,
):
    """The round's command runs every test file named, with the workers and the round's basetemp."""
    command = reproducer.round_command(
        round_directory=tmp_path, basetemp=tmp_path / 'outside' / 'basetemp', workers='4'
    )

    assert command[-len(reproducer.TEST_FILES) :] == list(reproducer.TEST_FILES)
    assert command[command.index('-n') + 1] == '4'
    assert command[command.index('--basetemp') + 1] == str(tmp_path / 'outside' / 'basetemp')
    assert command[command.index('-p') + 1] == 'no:randomly'


def test_a_rounds_processes_load_the_probe_and_log_into_the_round(tmp_path: Path):
    """The probe's folder leads PYTHONPATH, ahead of any the caller had, and logs to the round."""
    environment = reproducer.round_environment(round_directory=tmp_path)

    assert environment['PYTHONPATH'].split(os.pathsep)[0] == str(reproducer.PROBE_DIRECTORY)
    assert environment[reproducer.PROBE_LOG_VARIABLE] == str(tmp_path / 'events.jsonl')


def test_a_round_counts_as_probed_only_once_a_nested_run_logged_its_start(tmp_path: Path):
    """An empty or outer-only log is not evidence; a nested run under the basetemp is."""
    events = tmp_path / 'events.jsonl'

    basetemp = tmp_path / 'outside' / 'basetemp'
    nothing_logged = reproducer.probe_reached_a_nested_run(
        round_directory=tmp_path, basetemp=basetemp
    )
    # The round's own command names the basetemp, as a nested run's names a file inside it
    outer = reproducer.round_command(round_directory=tmp_path, basetemp=basetemp, workers='4')
    events.write_text(
        json.dumps({'kind': 'start', 'pid': 1, 'command': outer}) + '\n', encoding='utf-8'
    )
    outer_only = reproducer.probe_reached_a_nested_run(round_directory=tmp_path, basetemp=basetemp)
    nested = ['python', '-m', 'pytest', '-c', str(basetemp / 'test0' / 'pytest.ini')]
    with events.open('a', encoding='utf-8') as log:
        log.write(json.dumps({'kind': 'start', 'pid': 2, 'command': nested}) + '\n')

    assert nothing_logged is False
    assert outer_only is False
    assert reproducer.probe_reached_a_nested_run(round_directory=tmp_path, basetemp=basetemp)
