"""Recording through SDL's disk audio driver, reading the file SDL says it wrote.

Every test that records a probe (tests/audio/channel_fade_probe.py, live_pan_probe.py,
live_restart_probe.py) goes through ``record_with_disk_driver``: one code path on every platform.

Why the file is read from SDL's own log line, and the child runs in the recording's folder.
SDL 2.32.10's ``SDL_getenv`` on Windows returns a pointer into ONE shared static buffer
(src/stdlib/SDL_getenv.c, the ``__WIN32__`` branch). The disk driver's ``DISKAUDIO_OpenDevice``
(src/audio/disk/SDL_diskaudio.c, about lines 111-138) reads ``SDL_DISKAUDIOFILE`` into a local
pointer, then calls ``SDL_getenv("SDL_DISKAUDIODELAY")``, which overwrites that buffer: the
recording is written to a file named by the delay's value ("30"), relative to the working
directory (CircleCI job 9180, 2026-12-28: a file named ``30`` in the repository root). macOS and
Linux (libc ``getenv``) keep each value apart. The bug is inferred from SDL's source and not yet
validated on a Windows run (bugs/2026-12-28-windows-ci-relay-pipe-writes-and-posix-path-keys.md).
So the child runs in the recording's own folder (a stray file lands in a temporary folder, never
in the repository), and the recording is the file the "Writing to file [...]" line names,
relative to that folder.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from glitchygames.process import OutputCapture, run_command

# SDL 2.32.10's DISKAUDIO_OpenDevice logs it (SDL_diskaudio.c: " Writing to file [%s].")
NAMED_FILE_PATTERN = re.compile(r'Writing to file \[(?P<name>[^\]]*)\]')
# The repository root, where the probe modules (``tests.audio...``) import from: the child runs
# elsewhere, so it is named on the child's PYTHONPATH
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def named_recording(*, output: str, folder: Path) -> Path:
    """The file SDL's disk driver says it is writing, relative to ``folder``.

    Args:
        output: The child's output, holding SDL's "Writing to file [...]" line.
        folder: The child's working directory.

    Returns:
        The named file's path (an absolute name stays as it is).

    Raises:
        AssertionError: The output has no such line, or the named file is not there; the
            message holds the folder, the name, the output and the folder's listing.
    """
    matches = NAMED_FILE_PATTERN.findall(output)
    listing = sorted(entry.name for entry in folder.iterdir())
    if not matches:
        message = (
            'SDL logged no "Writing to file [...]" line, so the disk driver was not the one '
            f'recording.\nthe folder is {folder} and holds: {listing}\nthe output:\n{output}'
        )
        raise AssertionError(message)
    path = folder / matches[-1]
    if not path.is_file():
        message = (
            f'SDL said it wrote {matches[-1]!r}, which is not a file in {folder}.\n'
            f'the folder holds: {listing}\nthe output:\n{output}'
        )
        raise AssertionError(message)
    return path


class DiskRecording(BaseModel):
    """What one run of a probe's child process left: its exit status, output and recording."""

    model_config = ConfigDict(frozen=True, extra='forbid')

    returncode: int
    output: str
    sdl_environment: dict[str, str]
    # The file SDL named, when the child exited 0 (a failed child's output says why instead)
    recording: Path | None

    @property
    def failure(self) -> str | None:
        """The child's output when it failed (or its exit status, when it printed nothing).

        Returns:
            The failure's text, or None when the child exited 0.
        """
        if self.returncode != 0:
            return self.output or f'exit {self.returncode}'
        return None


def record_with_disk_driver(
    *,
    module: str,
    arguments: list[str],
    requested: Path,
    timeout_seconds: float,
    extra_environment: dict[str, str] | None = None,
) -> DiskRecording:
    """Run a probe module as a child on SDL's disk driver and find the file SDL wrote.

    The child runs in ``requested``'s folder. The output is kept whether or not the child failed.

    Args:
        module: The probe's dotted module name (run with ``-m``).
        arguments: The probe's arguments.
        requested: The recording's path, as ``SDL_DISKAUDIOFILE`` is told.
        timeout_seconds: Kill the child after this long.
        extra_environment: More variables for the child (``SDL_DISKAUDIODELAY``).

    Returns:
        The child's exit status, output, SDL_* variables and, when it exited 0, the recording.
    """
    folder = requested.parent
    python_path = os.pathsep.join(
        part for part in (str(REPOSITORY_ROOT), os.environ.get('PYTHONPATH', '')) if part
    )
    environment = {
        **os.environ,
        'PYTHONPATH': python_path,
        'SDL_AUDIODRIVER': 'disk',
        'SDL_DISKAUDIOFILE': str(requested),
        'SDL_VIDEODRIVER': 'dummy',
        **(extra_environment or {}),
    }
    result = run_command(
        command=[sys.executable, '-m', module, *arguments],
        environment=environment,
        timeout_seconds=timeout_seconds,
        capture_output=OutputCapture.TOGETHER,
        working_directory=folder,
    )
    output = result.stdout or ''
    return DiskRecording(
        returncode=result.returncode,
        output=output,
        sdl_environment={
            name: value for name, value in environment.items() if name.startswith('SDL_')
        },
        recording=named_recording(output=output, folder=folder) if result.returncode == 0 else None,
    )
