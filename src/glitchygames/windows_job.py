"""A Windows job object that ends its processes when this process ends (``KillOnCloseJob``).

Windows closes a process's handles when it ends, whatever ended it, and a job made with
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE ends every process in it once its last handle is closed. Only
this process holds the job's handle (a child inherits none), so the job's processes end with it.
A process the child starts is in the job too.

Microsoft's reference:
https://learn.microsoft.com/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information

Used by ``glitchygames.process`` on Windows alone; it imports only the standard library, and
imports everywhere.
"""

from __future__ import annotations

import ctypes
import sys
from typing import TYPE_CHECKING, ClassVar, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable

# winnt.h
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
# What AssignProcessToJobObject needs of the process
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100


class BasicLimitInformation(ctypes.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

    _fields_: ClassVar = (
        ('PerProcessUserTimeLimit', ctypes.c_int64),
        ('PerJobUserTimeLimit', ctypes.c_int64),
        ('LimitFlags', ctypes.c_uint32),
        ('MinimumWorkingSetSize', ctypes.c_size_t),
        ('MaximumWorkingSetSize', ctypes.c_size_t),
        ('ActiveProcessLimit', ctypes.c_uint32),
        ('Affinity', ctypes.c_size_t),
        ('PriorityClass', ctypes.c_uint32),
        ('SchedulingClass', ctypes.c_uint32),
    )


class ExtendedLimitInformation(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""

    _fields_: ClassVar = (
        ('BasicLimitInformation', BasicLimitInformation),
        # IO_COUNTERS
        ('IoInfo', ctypes.c_uint64 * 6),
        ('ProcessMemoryLimit', ctypes.c_size_t),
        ('JobMemoryLimit', ctypes.c_size_t),
        ('PeakProcessMemoryUsed', ctypes.c_size_t),
        ('PeakJobMemoryUsed', ctypes.c_size_t),
    )


class WindowsJobError(OSError):
    """Windows refused a call that makes the job or puts a process in it."""


class Kernel32(NamedTuple):
    """kernel32, and the error number of its last call that failed."""

    library: ctypes.CDLL
    last_error: Callable[[], int]


def load_kernel32() -> Kernel32:
    """Load kernel32, its handles declared whole (a C int would cut one short).

    Returns:
        The library, this module's own: the declarations change no one else's.

    Raises:
        WindowsJobError: If this is not Windows.

    """
    if sys.platform != 'win32':
        message = f'job objects are Windows alone, and this is {sys.platform}'
        raise WindowsJobError(message)
    # ctypes then keeps the error number itself, before another call can replace it
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.OpenProcess.restype = ctypes.c_void_p
    return Kernel32(library=kernel32, last_error=ctypes.get_last_error)


class KillOnCloseJob:
    """A job whose processes end when it is closed, or when this process ends."""

    def __init__(self) -> None:
        """Make the job, with no process in it (``WindowsJobError`` if Windows refuses)."""
        self._kernel32, self._last_error = load_kernel32()
        self._handle: int | None = self._kernel32.CreateJobObjectW(None, None)
        if not self._handle:
            raise self._refusal(call='CreateJobObject')
        limits = ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self._kernel32.SetInformationJobObject(
            ctypes.c_void_p(self._handle),
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            refusal = self._refusal(call='SetInformationJobObject')
            self.close()
            raise refusal

    def _refusal(self, *, call: str) -> WindowsJobError:
        """Describe a call Windows just refused.

        Returns:
            The error to raise.

        """
        return WindowsJobError(f'{call} failed: Windows error {self._last_error()}')

    def add(self, *, process_id: int) -> None:
        """Put a child of this process in the job; what it starts from then on is in it too.

        What it started before that is not, and never will be.

        ``WindowsJobError`` if Windows refuses (a child that has already ended, for one).

        Args:
            process_id: The child. Its ``Popen`` must still be held: that keeps the id its own.

        """
        process = self._kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, ctypes.c_uint32(process_id)
        )
        if not process:
            raise self._refusal(call='OpenProcess')
        try:
            if not self._kernel32.AssignProcessToJobObject(
                ctypes.c_void_p(self._handle), ctypes.c_void_p(process)
            ):
                raise self._refusal(call='AssignProcessToJobObject')
        finally:
            self._kernel32.CloseHandle(ctypes.c_void_p(process))

    def close(self) -> None:
        """End every process in the job, and give the job back. Idempotent."""
        handle, self._handle = self._handle, None
        if handle:
            self._kernel32.CloseHandle(ctypes.c_void_p(handle))
