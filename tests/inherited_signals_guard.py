"""Stop a test run that started with a stop signal ignored: its signal stops would do nothing.

A command run with ``cmd &`` by a shell without job control (a script, an agent's tool call)
starts with SIGINT ignored (POSIX), and every process under it inherits that disposition: a
Python process keeps an inherited SIG_IGN for SIGINT instead of installing its KeyboardInterrupt
handler. A test that stops a child it started with SIGINT, as Ctrl-C stops a pytest run, then
waits out a grace for nothing, and the SIGTERM after it kills the child's workers with no
cleanup. Three such tests failed together in every run launched that way, read for weeks as
"under load" (bugs/2026-11-29-process-stop-tests-failed-once-under-heavy-load.md).

``glitchygames.process.start_command`` starts its child with the stop signals at their default
whatever this process had, so the product and the tests that start children through it are
immune. This check is for the rest (a test's own ``subprocess.Popen``, a stand-in's child, what
the next test relies on), and it names the launch mistake instead of hiding it, as resetting the
signals here would.

tests/harness.py calls ``stop_if_stop_signals_are_ignored`` at the session's start, so a run
launched that way stops once, before any test, with the cause and the fix. Once: the harness's
``pytest_sessionstart`` runs before xdist's (``trylast``), which spawns the workers, so under
``-n`` the controller stops the run before any worker exists (and a worker inherits the
controller's dispositions). Tests: tests/test_inherited_signals_guard.py (under ``-n 2`` too).

On Windows the check runs and finds nothing, because nothing there can make it true: a signal
disposition is the C runtime's, which starts every process at the defaults, so a run never
starts with SIGINT or SIGTERM ignored however it was launched. Windows' inherited console
Ctrl-C flag (``SetConsoleCtrlHandler(NULL, TRUE)``) is a different thing, which ``signal``
cannot see; it does not matter here, because ``stop_command`` terminates a Windows child and
sends it no signal.

SIGHUP is noted, never a stop: ``nohup`` is a fair way to start a run, and ``start_command``
passes an ignored SIGHUP on to the child on purpose. A test that ends a child with SIGHUP sets it
to the default in that child, whatever the run inherited; the note
(``note_how_sighup_was_inherited``, at the session's start, once under ``-n``) puts what the run
inherited in its log, as a CI machine's run may start with it ignored
(bugs/2026-12-16-hand-run-tools-leave-their-children-running.md).
"""

from __future__ import annotations

import signal

import pytest

from glitchygames.process import STOP_SIGNALS

# What the run is told when it stops, after the signals' names
IGNORED_STOP_SIGNALS_ADVICE = (
    'Every process this run starts inherits that, so a test that stops a child with that '
    'signal (SIGINT, as Ctrl-C stops a pytest run) waits a grace for nothing, and its child '
    "is then killed without its cleanup. The usual cause is launching the run with 'cmd &' "
    'from a shell without job control (a script, or an agent tool call): POSIX starts such a '
    "command with SIGINT ignored. Run it in the foreground, or with the tool's own background "
    "mode (Claude Code's run_in_background), never with '&' or '& disown'."
)


def ignored_stop_signals() -> list[str]:
    """Return the stop signals (``process.STOP_SIGNALS``) this process ignores, by name.

    Returns:
        Their names (SIGINT, SIGTERM), in ``STOP_SIGNALS``' order; none when nothing is ignored.

    """
    return [number.name for number in STOP_SIGNALS if signal.getsignal(number) == signal.SIG_IGN]


def ignored_stop_signals_message(*, names: list[str]) -> str:
    """Say which stop signals the run started with ignored, what that breaks and how to launch it.

    Args:
        names: The ignored signals (``ignored_stop_signals``), at least one.

    Returns:
        The message.

    """
    return (
        f'This test run started with {" and ".join(names)} ignored. {IGNORED_STOP_SIGNALS_ADVICE}'
    )


# What the run's log is told of how it inherited SIGHUP (POSIX)
HANGUP_IGNORED_NOTE = (
    'This test run started with SIGHUP ignored (as under nohup): each child it starts keeps it '
    'ignored, so a test that ends a child with SIGHUP must set it to the default in that child.'
)
HANGUP_AT_ITS_DEFAULT_NOTE = 'This test run started with SIGHUP at its default.'
HANGUP_HANDLED_NOTE = 'This test run started with a handler for SIGHUP.'


def hangup_note(*, hangup_signal: int | None) -> str | None:
    """Say how this process has SIGHUP: ignored, at its default, or handled.

    Args:
        hangup_signal: ``signal.SIGHUP``, or None where the platform has none (Windows).

    Returns:
        The note, or None where there is no SIGHUP.

    """
    if hangup_signal is None:
        return None
    handler = signal.getsignal(hangup_signal)
    if handler == signal.SIG_IGN:
        return HANGUP_IGNORED_NOTE
    if handler == signal.SIG_DFL:
        return HANGUP_AT_ITS_DEFAULT_NOTE
    return HANGUP_HANDLED_NOTE


def note_how_sighup_was_inherited(*, config: pytest.Config) -> None:
    """Write how the run inherited SIGHUP to its terminal, once: not on an xdist worker.

    Args:
        config: pytest's configuration.

    """
    note = hangup_note(hangup_signal=getattr(signal, 'SIGHUP', None))
    terminal = config.pluginmanager.get_plugin('terminalreporter')
    if note is None or terminal is None or hasattr(config, 'workerinput'):
        return
    terminal.write_line(note)


def stop_if_stop_signals_are_ignored() -> None:
    """End the run before any test when this process started with a stop signal ignored."""
    names = ignored_stop_signals()
    if names:
        pytest.exit(
            ignored_stop_signals_message(names=names), returncode=pytest.ExitCode.USAGE_ERROR
        )
