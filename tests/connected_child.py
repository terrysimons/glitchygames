"""A child a test follows over a loopback connection, whoever started it.

A child whose starter is killed is nobody's: no ``Popen`` is left to ask, and its process id could
be another's by the time it is looked up. This one connects to the test as it starts, and the
system closes that connection when it ends, whatever ended it. It ends by itself when the test
closes its side, so a test that fails leaves nothing running.
"""

from __future__ import annotations

import contextlib
import os
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from glitchygames.process import StartOptions, start_command, stop_command
from tests.wait_for_work import WAIT_SECONDS, wait_until

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence
    from subprocess import Popen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The Python to run a child with: not a Windows virtual environment's, whose python.exe only starts
# the real one, perhaps before it is in the job that is to end it (glitchygames/windows_job.py)
PLAIN_PYTHON = (
    str(Path(sys.base_prefix) / 'python.exe') if sys.platform == 'win32' else sys.executable
)
# What the test asks a child that should still run, and its answer
QUESTION = b'?'
ANSWER = b'!'
# The child: it says which process group it is in (0 on Windows), then answers until the test
# closes the connection. What runs after its first answer runs once its start is complete, if the
# test asks no sooner
PROGRAM = """\
import os, signal, socket
{before}
connection = socket.create_connection(('127.0.0.1', {port}))
connection.sendall(b'%d\\n' % (os.getpgrp() if hasattr(os, 'getpgrp') else 0))
if connection.recv(1):
    connection.sendall(b'!')
{after}
while connection.recv(1):
    connection.sendall(b'!')
"""


class ConnectedChild:
    """Waits for the child to connect, then tells whether it runs."""

    def __init__(self, *, listener: socket.socket) -> None:
        """Listen for the child, which has not started yet."""
        self._listener = listener
        self._connection: socket.socket | None = None
        self.group = 0

    def program(self, *, before: str = '', after: str = '') -> str:
        """Return the child's source, for ``python -c``.

        Args:
            before: Statements it runs before it connects (``os`` and ``signal`` are imported).
            after: Statements it runs once it has answered for the first time.

        Returns:
            The source.

        """
        return PROGRAM.format(before=before, after=after, port=self._listener.getsockname()[1])

    def wait_for_its_start(self) -> None:
        """Wait until the child runs (``TimeoutError`` if it never does)."""
        self._connection, _address = self._listener.accept()
        self._connection.settimeout(WAIT_SECONDS)
        with self._connection.makefile('rb') as lines:
            self.group = int(lines.readline())

    def answers(self) -> bool:
        """Ask the child whether it runs.

        Returns:
            True when it answers, False when it has ended.

        """
        assert self._connection is not None
        try:
            self._connection.sendall(QUESTION)
            return self._connection.recv(1) == ANSWER
        except ConnectionError:
            return False

    def wait_for_its_end(self) -> None:
        """Wait until the child and its group have ended (``TimeoutError`` if it runs on)."""
        assert self._connection is not None
        with contextlib.suppress(ConnectionResetError):
            assert self._connection.recv(1) == b''
        if self.group:
            wait_until(lambda: not group_exists(group=self.group), what='its group being gone')

    def close(self) -> None:
        """Close the connection, which ends a child that still runs."""
        if self._connection is not None:
            self._connection.close()


def group_exists(*, group: int) -> bool:
    """Tell whether a process group has any member (POSIX; signal 0 reaches nobody).

    Returns:
        True when it has, one not reaped yet included.

    """
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS: only members not reaped yet
        return True
    return True


@contextlib.contextmanager
def connected_child() -> Generator[ConnectedChild]:
    """Listen for one child, and end it afterwards if it still runs.

    Yields:
        The child, not started yet.

    """
    with socket.create_server(('127.0.0.1', 0)) as listener:
        listener.settimeout(WAIT_SECONDS)
        child = ConnectedChild(listener=listener)
        try:
            yield child
        finally:
            child.close()


@contextlib.contextmanager
def running_program(*, command: Sequence[str], input_piped: bool = False) -> Generator[Popen[str]]:
    """Run a program from the repository's root (where ``scripts`` imports), to be killed.

    It is stopped afterwards if the test did not end it.

    Args:
        command: The program and its arguments.
        input_piped: Whether the test writes its standard input.

    Yields:
        The program, its output and errors piped.

    """
    program = start_command(
        command=command,
        environment={
            **os.environ,
            'PYTHONPATH': os.pathsep.join([
                str(PROJECT_ROOT),
                *filter(None, [os.environ.get('PYTHONPATH')]),
            ]),
        },
        output=None,
        options=StartOptions(input_piped=input_piped),
    )
    try:
        yield program
    finally:
        stop_command(process=program)
