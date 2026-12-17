"""Log who signals whom, in every Python process of a run: the process-stop triage's probe.

Put this folder first on ``PYTHONPATH`` and name a log file in ``PROCESS_STOP_PROBE_LOG``; Python
imports ``sitecustomize`` at start-up, so every Python process the run starts (the outer pytest,
its xdist workers, a test's nested pytest run, ``glitchygames record-trace`` and its game) then
appends one JSON line per event to that file:

- ``start``: the process's pid, parent, process group, session and command line;
- ``send``: an ``os.kill`` or ``os.killpg`` call (``subprocess``'s ``send_signal``, ``kill`` and
  ``terminate`` go through ``os.kill``), logged before the call, with the sender, its target,
  the signal and where in the code it was called; ``send-failed`` when the call raised;
- ``handler``: a ``signal.signal`` call, with the handler installed;
- ``receive``: a Python-level handler called for a signal (a signal whose action is the default
  kills or stops the process with no Python code running, so it shows only as the process's
  ``exit`` missing);
- ``exit``: a normal interpreter exit (``atexit``; a process killed by a signal has none).

A Python signal handler isn't told who sent the signal, so the senders are read from the ``send``
events instead: every process that can send one is a Python process of the run. Each line is one
``os.write`` to a descriptor opened with ``O_APPEND``, so lines from many processes never mix.
Without ``PROCESS_STOP_PROBE_LOG`` it does nothing. Used by
``scripts/reproduce_process_stop_under_load.py``
(bugs/2026-11-20-process-stop-tests-failed-under-load.md).

Each Python-level handler is installed inside a ``LoggedHandler``, SIGINT's own from the start, and
one read back (``signal.getsignal``) and put back is the same object: the test harness puts every
handler back after each test and fails a test that leaves another one. But what is read back is the
wrapper, so code that compares it with a handler named in the code is told they differ, whichever
handler that is. ``asyncio.run`` asks so about ``signal.default_int_handler``, so in a probed
process it does not put its own Ctrl-C handling in place (KeyboardInterrupt is raised where the code
is, instead of the main task being cancelled). The tests that fail under the probe for this are
named in bugs/2026-12-15-the-process-stop-probe-fails-every-test-of-its-rounds.md.
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import sys
import time
import traceback
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import FrameType

    # What signal.signal takes and returns (typeshed's _HANDLER; signal.Handlers is an int)
    type SignalHandler = Callable[[int, FrameType | None], Any] | int | None

PROBE_LOG_VARIABLE = 'PROCESS_STOP_PROBE_LOG'
# How many frames of the caller's stack a send event keeps (innermost last)
SENDER_STACK_DEPTH = 6
# How many command-line words a start event keeps
COMMAND_WORDS = 12


class LoggedHandler:
    """A signal handler that logs each signal it receives, then does what the one inside does."""

    def __init__(
        self, *, handler: Callable[[int, FrameType | None], Any], record: Callable[..., None]
    ) -> None:
        """Keep the handler and the probe's way to log an event."""
        self.handler = handler
        self.record = record

    def __call__(self, received: int, frame: FrameType | None, /) -> object:
        """Log the receipt and call the handler.

        Returns:
            What the handler returns (Python ignores it).

        """
        self.record('receive', signal=received, handler=repr(self.handler))
        return self.handler(received, frame)


def _log_handlers(*, record: Callable[..., None]) -> None:
    """Wrap ``signal.signal``, so each handler it installs logs its receipts, and SIGINT's own.

    Args:
        record: Logs an event: its kind, then its fields by keyword.

    """
    original_signal = signal.signal

    def install_handler(signal_number: int, handler: SignalHandler, /) -> SignalHandler:
        # One put back is installed as it is: the same object, never a wrapper in a wrapper
        put_back = isinstance(handler, LoggedHandler)
        shown = handler.handler if put_back else handler
        record('handler', signal=int(signal_number), handler=repr(shown))
        if callable(handler) and not put_back:
            handler = LoggedHandler(handler=handler, record=record)
        return original_signal(signal_number, handler)

    # Through the module's namespace, as _install replaces os.kill
    signal.__dict__['signal'] = install_handler
    # Python's own handler, installed before this ran: the first one put back is then a wrapper too.
    # An ignored SIGINT (a shell's ``cmd &``) has no handler, and stays ignored
    sigint_handler = signal.getsignal(signal.SIGINT)
    if callable(sigint_handler):
        original_signal(signal.SIGINT, LoggedHandler(handler=sigint_handler, record=record))


def _install(*, log_path: str) -> None:
    """Wrap the signal functions and log this process's start and exit.

    Args:
        log_path: The file every process of the run appends its events to.

    """
    descriptor = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)

    def record(kind: str, **fields: Any) -> None:
        event = {'time': time.time(), 'kind': kind, 'pid': os.getpid(), **fields}
        os.write(descriptor, (json.dumps(event, default=repr) + '\n').encode())

    def caller() -> list[str]:
        frames = traceback.extract_stack()[:-2][-SENDER_STACK_DEPTH:]
        return [f'{frame.filename}:{frame.lineno} {frame.name}' for frame in frames]

    original_kill = os.kill
    original_killpg = os.killpg

    def kill(pid: int, signal_number: int, /) -> None:
        # Logged before the call, so the send is never after the receipt it caused
        record('send', call='kill', target=pid, signal=signal_number, stack=caller())
        try:
            original_kill(pid, signal_number)
        except OSError as error:
            record('send-failed', call='kill', target=pid, error=type(error).__name__)
            raise

    def killpg(group: int, signal_number: int, /) -> None:
        record('send', call='killpg', target=group, signal=signal_number, stack=caller())
        try:
            original_killpg(group, signal_number)
        except OSError as error:
            record('send-failed', call='killpg', target=group, error=type(error).__name__)
            raise

    # Through the modules' namespaces: a type checker reads a plain assignment as replacing a
    # function with another of a different declared type, which this deliberately does
    os.__dict__['kill'] = kill
    os.__dict__['killpg'] = killpg
    record(
        'start',
        parent=os.getppid(),
        group=os.getpgrp(),
        session=os.getsid(0),
        # orig_argv: sys.argv holds only '-c' or '-m' while site runs
        command=sys.orig_argv[:COMMAND_WORDS],
    )
    atexit.register(lambda: record('exit'))
    _log_handlers(record=record)


if sys.platform != 'win32' and os.environ.get(PROBE_LOG_VARIABLE):
    _install(log_path=os.environ[PROBE_LOG_VARIABLE])
