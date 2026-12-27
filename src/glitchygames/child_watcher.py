"""The process that stops a child once the process that started both has ended (POSIX).

``glitchygames.process.start_command`` runs it for a child that must end with this process
(``StartOptions.ends_with_this_process``; ``process.WatchedChild`` says why it is safe). Nobody
else runs it. It leads a process group, which the child is then started in:

1. It ignores the stop signals, which its whole group is sent, and prints ``ready``.
2. It reads the child's process id, then waits for the end of its standard input: a pipe only its
   starter writes, so it ends when the starter does, whatever ended it.
3. It stops its own group: SIGTERM, up to the grace for the child to end, then SIGKILL, which ends
   this process too.

It signals nothing but its own group, by the id it holds by being in it. The child's process id is
only looked up, never signalled.

Two limits, beside those ``process.WatchedChild`` names: a process that left the group
(``setsid``) is not stopped, and on macOS one forked
during the SIGKILL can be missed, as nothing is left to send another
(bugs/2026-11-20-killpg-misses-a-process-forked-during-it-on-macos.md).
"""

from __future__ import annotations

import os
import signal
import sys

from glitchygames import clock

# The signals a stop or a closing terminal sends that a process can ignore
IGNORED_SIGNAL_NAMES = ('SIGINT', 'SIGTERM', 'SIGHUP', 'SIGQUIT')
# How often the group is looked at for the child's end
LOOK_SECONDS = 0.01


def child_is_in_the_group(*, child: str) -> bool:
    """Tell whether the child is still there, in this process's group.

    Args:
        child: Its process id, or nothing when the starter ended before it could say.

    Returns:
        True when it is, or when nobody said which process it is: then the whole grace is waited.

    """
    if not child:
        return True
    try:
        return os.getpgid(int(child)) == os.getpgrp()
    except ProcessLookupError:
        return False


def main(arguments: list[str]) -> None:
    """Wait for the starter's end, then stop this process's group, itself included.

    Args:
        arguments: How long the child may take to end after SIGTERM, in seconds.

    """
    (grace_seconds,) = arguments
    for name in IGNORED_SIGNAL_NAMES:
        signal.signal(getattr(signal, name), signal.SIG_IGN)
    sys.stdout.write('ready\n')
    sys.stdout.flush()
    child = sys.stdin.readline().strip()
    sys.stdin.read()
    os.killpg(os.getpgrp(), signal.SIGTERM)
    # Counts looks, not seconds read from a clock, so it ends whatever a clock does
    for _look in range(round(float(grace_seconds) / LOOK_SECONDS)):
        if not child_is_in_the_group(child=child):
            break
        clock.raw_sleep(LOOK_SECONDS)
    os.killpg(os.getpgrp(), signal.SIGKILL)


if __name__ == '__main__':
    main(sys.argv[1:])
