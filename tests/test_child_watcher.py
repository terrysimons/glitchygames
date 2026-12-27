"""The process that stops a child whose starter has ended, in both of its copies.

glitchygames/child_watcher.py is the engine's. The AI service's smoke test holds its own, as it runs
on a host without the engine (ansible/roles/ai_service/files/smoke_test.py). Every test here runs on
each, so that the two do the same.

Run here in this process, with every signal faked. tests/test_process.py and
tests/test_ansible_ai_service.py run them for real.
"""

from __future__ import annotations

import io
import signal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from glitchygames import child_watcher, clock
from tests.ansible_rendering import smoke_test_module

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

OWN_GROUP = 100
CHILD = 4242
# How many looks at the group the child's grace is here
LOOKS_IN_THE_GRACE = 5
# Not the platform's: Windows has neither
SIGNALS = SimpleNamespace(
    SIGINT=2, SIGTERM=15, SIGHUP=1, SIGQUIT=3, SIGKILL=9, SIG_IGN=signal.SIG_IGN
)


class WatcherCopy:
    """One copy of the watcher: its module, and how to run it with a grace of five looks."""

    def __init__(self, *, module: Any, run: Callable[[], object]) -> None:
        """Keep both."""
        self.module = module
        self.run = run


@pytest.fixture(params=['engine', 'smoke-test'])
def watcher(request, mocker) -> WatcherCopy:
    """Each copy in turn, its sleeps to be faked through ``glitchygames.clock.raw_sleep``.

    Returns:
        The copy.

    """
    if request.param == 'engine':
        grace = LOOKS_IN_THE_GRACE * child_watcher.LOOK_SECONDS
        return WatcherCopy(module=child_watcher, run=lambda: child_watcher.main([str(grace)]))
    smoke_test = smoke_test_module(mocker=mocker)
    smoke_test.SERVER_STOP_TIMEOUT_SECONDS = LOOKS_IN_THE_GRACE * smoke_test.SERVER_LOOK_SECONDS

    def sleep(seconds: float) -> None:
        # Looked up at each call: the test fakes it later
        clock.raw_sleep(seconds)

    smoke_test.time = SimpleNamespace(sleep=sleep)
    return WatcherCopy(module=smoke_test, run=smoke_test.stop_the_server_when_the_smoke_test_ends)


class StandInSystem:
    """The calls the watcher makes, in order, and the groups the child is in, one per look."""

    def __init__(self, *, mocker, watcher, child_groups=(), told=f'{CHILD}\n'):
        """Fake the system: the child is in each of ``child_groups`` in turn, then gone."""
        self.calls: list[tuple[object, ...]] = []
        self._child_groups = iter(child_groups)
        mocker.patch.object(
            watcher.module,
            'signal',
            SimpleNamespace(
                **vars(SIGNALS),
                signal=lambda number, handler: self.calls.append(('handle', number, handler)),
            ),
        )
        mocker.patch.object(
            watcher.module.os,
            'killpg',
            create=True,
            side_effect=lambda group, number: self.calls.append(('signal', group, number)),
        )
        mocker.patch.object(watcher.module.os, 'getpgrp', create=True, return_value=OWN_GROUP)
        mocker.patch.object(watcher.module.os, 'getpgid', create=True, side_effect=self._group_of)
        mocker.patch.object(clock, 'raw_sleep', side_effect=self._sleep)
        mocker.patch.object(watcher.module.sys, 'stdin', io.StringIO(told))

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


def test_it_is_ready_only_once_it_ignores_the_stop_signals(mocker, watcher):
    """Its group is sent them while it must stay."""
    system = StandInSystem(mocker=mocker, watcher=watcher)
    ready_after = []
    mocker.patch.object(
        watcher.module.sys,
        'stdout',
        mocker.Mock(write=lambda text: ready_after.append((text, len(system.calls)))),
    )

    watcher.run()

    ignored = [('handle', number, signal.SIG_IGN) for number in (2, 15, 1, 3)]
    assert system.calls[:4] == ignored
    assert ready_after == [('ready\n', 4)]


@pytest.mark.parametrize(
    ('child_groups', 'looks'),
    [
        pytest.param((), 0, id='ended-already'),
        pytest.param((OWN_GROUP, OWN_GROUP), 2, id='ends-in-the-grace'),
        pytest.param((OWN_GROUP,) * 99, LOOKS_IN_THE_GRACE, id='outlives-the-grace'),
        # Its process id is another's by now
        pytest.param((77,) * 99, 0, id='in-another-group'),
    ],
)
def test_the_group_is_killed_once_the_child_has_ended_or_had_its_grace(
    mocker, watcher, child_groups, looks
):
    """Only its own group is ever signalled, never the child's process id."""
    system = StandInSystem(mocker=mocker, watcher=watcher, child_groups=child_groups)

    watcher.run()

    assert system.calls[4:] == [STOPPED, *[('sleep',)] * looks, KILLED]


def test_a_child_it_was_never_told_of_gets_the_whole_grace(mocker, watcher):
    """Its starter was killed right after it started the child."""
    system = StandInSystem(mocker=mocker, watcher=watcher, told='')

    watcher.run()

    assert system.calls[4:] == [STOPPED, *[('sleep',)] * LOOKS_IN_THE_GRACE, KILLED]
