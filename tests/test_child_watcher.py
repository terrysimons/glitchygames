"""glitchygames/child_watcher.py: the process that stops a child whose starter has ended.

Run here in this process, with every signal faked. tests/test_process.py runs it for real.
"""

from __future__ import annotations

import io
import signal
from types import SimpleNamespace

import pytest

from glitchygames import child_watcher, clock

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

OWN_GROUP = 100
CHILD = 4242
# Not the platform's: Windows has neither
SIGNALS = SimpleNamespace(
    SIGINT=2, SIGTERM=15, SIGHUP=1, SIGQUIT=3, SIGKILL=9, SIG_IGN=signal.SIG_IGN
)


class StandInSystem:
    """The calls the watcher makes, in order, and the groups the child is in, one per look."""

    def __init__(self, *, mocker, child_groups=(), told=f'{CHILD}\n'):
        """Fake the system: the child is in each of ``child_groups`` in turn, then gone."""
        self.calls: list[tuple[object, ...]] = []
        self._child_groups = iter(child_groups)
        mocker.patch.object(
            child_watcher,
            'signal',
            SimpleNamespace(
                **vars(SIGNALS),
                signal=lambda number, handler: self.calls.append(('handle', number, handler)),
            ),
        )
        mocker.patch.object(
            child_watcher.os,
            'killpg',
            create=True,
            side_effect=lambda group, number: self.calls.append(('signal', group, number)),
        )
        mocker.patch.object(child_watcher.os, 'getpgrp', create=True, return_value=OWN_GROUP)
        mocker.patch.object(child_watcher.os, 'getpgid', create=True, side_effect=self._group_of)
        mocker.patch.object(clock, 'raw_sleep', side_effect=self._sleep)
        mocker.patch.object(child_watcher.sys, 'stdin', io.StringIO(told))

    def _group_of(self, process_id: int) -> int:
        assert process_id == CHILD
        group = next(self._child_groups, None)
        if group is None:
            raise ProcessLookupError
        return group

    def _sleep(self, _seconds: float) -> None:
        self.calls.append(('sleep',))


STOPPED = ('signal', OWN_GROUP, SIGNALS.SIGTERM)
KILLED = ('signal', OWN_GROUP, SIGNALS.SIGKILL)


def test_it_is_ready_only_once_it_ignores_the_stop_signals(mocker, capsys):
    """Its group is sent them while it must stay."""
    system = StandInSystem(mocker=mocker)
    ready_after = []
    mocker.patch.object(
        child_watcher.sys,
        'stdout',
        mocker.Mock(write=lambda text: ready_after.append((text, len(system.calls)))),
    )

    child_watcher.main(['10'])

    ignored = [('handle', number, signal.SIG_IGN) for number in (2, 15, 1, 3)]
    assert system.calls[:4] == ignored
    assert ready_after == [('ready\n', 4)]


@pytest.mark.parametrize(
    ('child_groups', 'looks'),
    [
        pytest.param((), 0, id='ended-already'),
        pytest.param((OWN_GROUP, OWN_GROUP), 2, id='ends-in-the-grace'),
        pytest.param((OWN_GROUP,) * 99, 5, id='outlives-the-grace'),
        # Its process id is another's by now
        pytest.param((77,) * 99, 0, id='in-another-group'),
    ],
)
def test_the_group_is_killed_once_the_child_has_ended_or_had_its_grace(mocker, child_groups, looks):
    """Only its own group is ever signalled, never the child's process id."""
    system = StandInSystem(mocker=mocker, child_groups=child_groups)

    child_watcher.main([str(5 * child_watcher.LOOK_SECONDS)])

    assert system.calls[4:] == [STOPPED, *[('sleep',)] * looks, KILLED]


def test_a_child_it_was_never_told_of_gets_the_whole_grace(mocker):
    """Its starter was killed right after it started the child."""
    system = StandInSystem(mocker=mocker, told='')

    child_watcher.main([str(5 * child_watcher.LOOK_SECONDS)])

    assert system.calls[4:] == [STOPPED, *[('sleep',)] * 5, KILLED]
