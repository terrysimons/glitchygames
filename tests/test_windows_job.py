"""glitchygames/windows_job.py: a job that ends its processes with this one.

kernel32 is a stand-in that answers as Microsoft's reference says each call does, so every platform
runs this. tests/test_process.py uses the real one, on Windows.
"""

from __future__ import annotations

import ctypes
from types import SimpleNamespace

import pytest

from glitchygames import windows_job
from glitchygames.windows_job import KillOnCloseJob, WindowsJobError

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

JOB = 0x1_0000_0010
PROCESS = 0x1_0000_0020
ACCESS_DENIED = 5


class StandInKernel32:
    """kernel32's job calls. Each succeeds but the one named ``refused``."""

    def __init__(self, *, refused: str = '') -> None:
        """Hold no open handle yet."""
        self.refused = refused
        self.open_handles: list[int] = []
        self.limit_flags = 0
        self.assigned: list[tuple[int, int]] = []
        self.opened: list[tuple[int, int]] = []
        # Functions with a restype to set, as ctypes' have
        self.CreateJobObjectW = SimpleNamespace()
        self.OpenProcess = SimpleNamespace()

    def install(self, *, mocker, monkeypatch) -> None:
        """Be the kernel32 this module loads, on a Windows."""
        mocker.patch.object(windows_job, 'sys', mocker.Mock(platform='win32'))
        self.CreateJobObjectW = mocker.Mock(side_effect=self._create)
        self.OpenProcess = mocker.Mock(side_effect=self._open)
        monkeypatch.setattr(ctypes, 'WinDLL', self._load, raising=False)
        monkeypatch.setattr(ctypes, 'get_last_error', lambda: ACCESS_DENIED, raising=False)

    def _load(self, name: str, *, use_last_error: bool) -> StandInKernel32:
        assert name == 'kernel32'
        # Without it ctypes keeps no error number for get_last_error
        assert use_last_error
        return self

    def _handle(self, *, name: str, handle: int) -> int | None:
        if name == self.refused:
            return None
        self.open_handles.append(handle)
        return handle

    def _create(self, _security: None, _name: None) -> int | None:
        return self._handle(name='CreateJobObject', handle=JOB)

    def _open(self, access: int, _inherits: int, process_id: ctypes.c_uint32) -> int | None:
        self.opened.append((access, process_id.value))
        return self._handle(name='OpenProcess', handle=PROCESS)

    def SetInformationJobObject(self, _job, information_class, information, size) -> int:  # ruff: ignore[invalid-function-name] - kernel32's name
        assert information_class == 9
        assert size == ctypes.sizeof(windows_job.ExtendedLimitInformation)
        self.limit_flags = information._obj.BasicLimitInformation.LimitFlags
        return int(self.refused != 'SetInformationJobObject')

    def AssignProcessToJobObject(self, job, process) -> int:  # ruff: ignore[invalid-function-name] - kernel32's name
        self.assigned.append((job.value, process.value))
        return int(self.refused != 'AssignProcessToJobObject')

    def CloseHandle(self, handle) -> int:  # ruff: ignore[invalid-function-name] - kernel32's name
        self.open_handles.remove(handle.value)
        return 1


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason='the sizes of 64-bit Windows')
def test_the_limits_are_laid_out_as_windows_has_them():
    """winnt.h's sizes on 64-bit Windows: another would be refused, or read as other limits."""
    assert ctypes.sizeof(windows_job.BasicLimitInformation) == 64
    assert ctypes.sizeof(windows_job.ExtendedLimitInformation) == 144


def test_the_jobs_processes_end_when_it_closes(mocker, monkeypatch):
    """The job keeps one handle, its own: the last to close ends the processes."""
    kernel32 = StandInKernel32()
    kernel32.install(mocker=mocker, monkeypatch=monkeypatch)

    job = KillOnCloseJob()
    job.add(process_id=4242)
    open_while_it_runs = list(kernel32.open_handles)
    job.close()
    job.close()

    assert kernel32.limit_flags == 0x2000
    assert kernel32.opened == [(0x0101, 4242)]
    assert kernel32.assigned == [(JOB, PROCESS)]
    assert open_while_it_runs == [JOB]
    assert kernel32.open_handles == []


@pytest.mark.parametrize('refused', ['CreateJobObject', 'SetInformationJobObject'])
def test_a_job_windows_refuses_is_an_error_and_leaves_no_handle(mocker, monkeypatch, refused):
    """The refusal names the call and Windows' error number."""
    kernel32 = StandInKernel32(refused=refused)
    kernel32.install(mocker=mocker, monkeypatch=monkeypatch)

    with pytest.raises(WindowsJobError, match=f'{refused} failed: Windows error 5'):
        KillOnCloseJob()

    assert kernel32.open_handles == []


@pytest.mark.parametrize('refused', ['OpenProcess', 'AssignProcessToJobObject'])
def test_a_process_windows_refuses_is_an_error_and_the_job_stays(mocker, monkeypatch, refused):
    """The caller then ends the process, and closes the job."""
    kernel32 = StandInKernel32(refused=refused)
    kernel32.install(mocker=mocker, monkeypatch=monkeypatch)
    job = KillOnCloseJob()

    with pytest.raises(WindowsJobError, match=f'{refused} failed: Windows error 5'):
        job.add(process_id=4242)

    assert kernel32.open_handles == [JOB]
    job.close()


def test_another_platform_has_no_jobs(mocker):
    """The module imports everywhere, and only a job needs Windows."""
    mocker.patch.object(windows_job, 'sys', mocker.Mock(platform='linux'))

    with pytest.raises(WindowsJobError, match='this is linux'):
        KillOnCloseJob()
