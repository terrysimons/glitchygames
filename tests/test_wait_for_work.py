"""The shared wait for another thread's work: it ends on the result, and a deadline says hung."""

import contextlib
import os
import sys
import threading
from pathlib import Path

import pytest

from glitchygames.process import start_command, stop_command
from tests.wait_for_work import WAIT_SECONDS, wait_at_barrier, wait_for_exit, wait_until


def test_a_wait_keeps_polling_until_the_work_makes_the_condition_true():
    """A condition false on its first polls and true on a later one ends the wait, however late."""
    polls = []

    def true_on_the_third_poll() -> bool:
        polls.append('polled')
        return len(polls) >= 3

    wait_until(true_on_the_third_poll, what='the worker finishing')

    assert len(polls) == 3


def test_a_wait_ends_on_a_worker_the_second_poll_releases():
    """A worker gated on an Event the condition releases ends the wait only after a failed poll."""
    release = threading.Event()
    done = threading.Event()
    # A timeout, and released below whatever happens, so a broken helper cannot hang shutdown
    worker = threading.Thread(target=lambda: (release.wait(timeout=WAIT_SECONDS), done.set()))
    worker.start()
    polls = []

    def release_on_the_second_poll_then_check() -> bool:
        polls.append('polled')
        if len(polls) == 2:
            release.set()
        return done.is_set()

    try:
        wait_until(release_on_the_second_poll_then_check, what='the worker finishing')
    finally:
        release.set()
        worker.join()
    assert len(polls) >= 2


def test_a_barrier_the_other_party_reaches_lets_both_through():
    """Two parties meeting at a barrier both leave it."""
    barrier = threading.Barrier(2)
    arrived = threading.Event()

    def other_party() -> None:
        wait_at_barrier(barrier=barrier, what='the main thread')
        arrived.set()

    worker = threading.Thread(target=other_party)
    worker.start()
    wait_at_barrier(barrier=barrier, what='the worker')
    worker.join()

    assert arrived.is_set()


def test_a_barrier_nobody_else_reaches_says_hung_and_what_it_waited_for():
    """The backstop is a hung failure naming the party, not a broken barrier."""
    with pytest.raises(pytest.fail.Exception, match=r'hung: the other fetch did not happen'):
        wait_at_barrier(barrier=threading.Barrier(2), what='the other fetch', seconds=0.05)


def test_a_barrier_failure_in_a_worker_is_recorded_for_the_main_thread():
    """In a worker, ``pytest.fail`` ends only that thread: the message is in ``failures``."""
    failures: list[str] = []

    def lone_party() -> None:
        with contextlib.suppress(pytest.fail.Exception):
            wait_at_barrier(
                barrier=threading.Barrier(2),
                what='the other fetch',
                seconds=0.05,
                failures=failures,
            )

    worker = threading.Thread(target=lone_party)
    worker.start()
    worker.join()

    assert failures == ['hung: the other fetch did not happen within 0.05 s']


def test_a_condition_already_true_returns_at_once():
    """No poll sleeps are needed for work that has finished."""
    wait_until(lambda: True)


def test_a_wait_that_runs_out_says_hung_and_what_it_waited_for():
    """The deadline is only a backstop: running out fails as hung, naming the work."""
    with pytest.raises(pytest.fail.Exception, match=r'hung: the worker finishing did not happen'):
        wait_until(lambda: False, what='the worker finishing', seconds=0.05)


def test_a_description_given_as_a_function_is_read_only_when_the_wait_ran_out():
    """The failure's detail (a transcript, say) is built after the wait, not before it."""
    reads = []

    def describe() -> str:
        reads.append('read')
        return 'the late detail'

    wait_until(lambda: True, what=describe)
    assert reads == []

    with pytest.raises(pytest.fail.Exception, match='the late detail'):
        wait_until(lambda: False, what=describe, seconds=0.05)
    assert reads == ['read']


def test_the_backstop_is_long_enough_for_a_loaded_machine():
    """A short backstop failed as a wrong result under load (bugs/2026-12-11-ai-link-stop...)."""
    assert WAIT_SECONDS >= 60.0


def test_waiting_for_a_child_to_exit_returns_its_status():
    """The child's own exit status comes back once it ended."""
    with Path(os.devnull).open('w', encoding='utf-8') as output:
        child = start_command(
            command=[sys.executable, '-c', 'import sys; sys.exit(3)'],
            environment=os.environ,
            output=output,
        )
        try:
            assert wait_for_exit(child=child) == 3
        finally:
            stop_command(process=child)


def test_a_child_that_never_ends_says_hung_and_what_it_waited_for(tmp_path):
    """A child still running at the backstop fails as hung (stopped by its group afterwards)."""
    with (tmp_path / 'output.txt').open('w', encoding='utf-8') as output:
        child = start_command(
            command=[sys.executable, '-c', 'import time; time.sleep(120)'],
            environment=os.environ,
            output=output,
        )
        try:
            with pytest.raises(pytest.fail.Exception, match=r'hung: the sleeper ending'):
                wait_for_exit(child=child, what='the sleeper ending', seconds=0.05)
        finally:
            stop_command(process=child)
