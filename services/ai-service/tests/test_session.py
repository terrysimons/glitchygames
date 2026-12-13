"""The WebSocket a game connects to, and what happens when the last one leaves."""

import asyncio
import itertools
import json
import logging
import time

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from glitchygames_ai_service.app import (
    CLOSE_BAD_HELLO,
    CLOSE_PROTOCOL_MISMATCH,
    PROTOCOL_VERSION,
    RequestSlots,
    ServiceError,
    create_app,
)
from glitchygames_ai_service.sessions import SessionTracker
from glitchygames_ai_service.settings import UNCLAIMED_MODELS_SECONDS
from tests.conftest import AUTHORIZED

HELLO = {'type': 'hello', 'protocol_version': PROTOCOL_VERSION}


def wait_for_file(*, path, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return path.exists()


def test_a_session_is_welcomed_with_the_models(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        welcome = session.receive_json()

    assert welcome['type'] == 'welcome'
    assert welcome['protocol_version'] == PROTOCOL_VERSION
    assert {model['id'] for model in welcome['models']} >= {'bonsai-2-27b'}


def test_a_session_answers_a_ping(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()
        session.send_json({'type': 'ping', 'sequence': 7})

        assert session.receive_json() == {'type': 'pong', 'sequence': 7}


@pytest.mark.parametrize(
    ('text', 'code'),
    [
        ('not json', 'invalid_json'),
        ('[1]', 'unknown_message'),
        ('{"type": "x"}', 'unknown_message'),
    ],
)
def test_a_bad_message_is_answered_and_the_session_goes_on(client, worker, text, code):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()
        session.send_text(text)

        assert session.receive_json() == {'type': 'error', 'code': code}
        session.send_json({'type': 'ping', 'sequence': 1})
        assert session.receive_json()['type'] == 'pong'


def test_an_oversized_message_is_refused(settings, worker):
    small = settings.model_copy(update={'maximum_message_bytes': 64})
    with (
        TestClient(create_app(settings=small)) as client,
        client.websocket_connect('/v1/session', headers=AUTHORIZED) as session,
    ):
        session.send_json(HELLO)
        session.receive_json()
        session.send_text('x' * 65)

        assert session.receive_json() == {'type': 'error', 'code': 'message_too_large'}


def test_a_missing_token_is_refused(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect('/v1/session') as session:
        session.receive_json()


def test_a_wrong_token_is_refused(client):
    headers = {'Authorization': 'Bearer wrong'}
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect('/v1/session', headers=headers) as session,
    ):
        session.receive_json()


def test_a_website_is_refused_even_with_the_token(client):
    headers = {**AUTHORIZED, 'Origin': 'https://example.com'}
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect('/v1/session', headers=headers) as session,
    ):
        session.receive_json()


def test_an_allowed_origin_is_let_in(client, worker):
    headers = {**AUTHORIZED, 'Origin': 'http://127.0.0.1:23231'}
    with client.websocket_connect('/v1/session', headers=headers) as session:
        session.send_json(HELLO)

        assert session.receive_json()['type'] == 'welcome'


def test_another_protocol_version_is_refused_clearly(client):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json({'type': 'hello', 'protocol_version': PROTOCOL_VERSION + 1})

        assert session.receive_json() == {
            'type': 'refused',
            'reason': 'protocol_version',
            'protocol_version': PROTOCOL_VERSION,
        }
        with pytest.raises(WebSocketDisconnect) as closed:
            session.receive_json()
    assert closed.value.code == CLOSE_PROTOCOL_MISMATCH
    assert client.app.state.sessions.count == 0


@pytest.mark.parametrize('first', ['not json', '[1]', json.dumps({'type': 'ping'})])
def test_anything_but_a_hello_first_is_refused(client, first):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_text(first)
        with pytest.raises(WebSocketDisconnect) as closed:
            session.receive_json()

    assert closed.value.code == CLOSE_BAD_HELLO
    assert client.app.state.sessions.count == 0


def test_leaving_before_a_hello_counts_nothing(client):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED):
        pass

    assert client.app.state.sessions.count == 0


def test_sessions_are_counted(client, worker):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()

        assert client.get('/v1/status', headers=AUTHORIZED).json()['sessions'] == 1


def test_the_last_session_closing_stops_the_models(client, worker, control_log):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as session:
        session.send_json(HELLO)
        session.receive_json()

    assert wait_for_file(path=control_log)
    assert control_log.read_text(encoding='utf-8').strip() == 'stop'


def test_one_game_leaving_keeps_the_models_for_another(client, worker, control_log):
    with client.websocket_connect('/v1/session', headers=AUTHORIZED) as staying:
        staying.send_json(HELLO)
        staying.receive_json()
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as leaving:
            leaving.send_json(HELLO)
            leaving.receive_json()
        time.sleep(0.2)

        assert not control_log.exists()
        assert client.get('/v1/status', headers=AUTHORIZED).json()['sessions'] == 1


def test_a_game_returning_in_the_grace_period_keeps_the_models(settings, worker, control_log):
    patient = settings.model_copy(update={'shutdown_grace_seconds': 0.5})
    with TestClient(create_app(settings=patient)) as client:
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as first:
            first.send_json(HELLO)
            first.receive_json()
        with client.websocket_connect('/v1/session', headers=AUTHORIZED) as second:
            second.send_json(HELLO)
            second.receive_json()
            time.sleep(0.8)

            assert not control_log.exists()


def test_the_tracker_runs_the_shutdown_once_after_the_grace_period():
    calls = []

    async def shut_down():
        calls.append('stop')

    async def scenario():
        tracker = SessionTracker(grace_seconds=0.01, on_last_session_gone=shut_down)
        tracker.opened()
        tracker.opened()
        tracker.closed()
        await asyncio.sleep(0.03)
        assert calls == []
        tracker.closed()
        await asyncio.sleep(0.03)

    asyncio.run(scenario())

    assert calls == ['stop']


class ManualTimers:
    """A sleep that waits until the test says its time has come: no real time passes.

    Each call to ``sleep`` registers a wait of that many seconds; ``pass_time`` ends every wait
    registered for exactly that many seconds and lets the loop run until it is idle.
    """

    def __init__(self):
        self.waits: list[tuple[float, asyncio.Event]] = []

    async def sleep(self, seconds):
        event = asyncio.Event()
        self.waits.append((seconds, event))
        try:
            await event.wait()
        finally:
            # Over, whether time passed or the wait was cancelled: it is no longer pending
            event.set()

    def pending_seconds(self):
        return sorted(seconds for seconds, event in self.waits if not event.is_set())

    async def settle(self):
        """Let every task run until it waits again."""
        for _ in range(10):
            await asyncio.sleep(0)

    async def pass_time(self, *, seconds):
        await self.settle()
        for waited, event in self.waits:
            if waited == seconds:
                event.set()
        await self.settle()


def make_tracker(*, timers, calls):
    async def shut_down():
        calls.append('stop')

    return SessionTracker(
        grace_seconds=30.0,
        unclaimed_seconds=UNCLAIMED_MODELS_SECONDS,
        on_last_session_gone=shut_down,
        sleep=timers.sleep,
    )


def test_the_unclaimed_window_is_two_minutes():
    assert UNCLAIMED_MODELS_SECONDS == 120.0


def test_models_no_session_claims_within_the_window_are_stopped(caplog):
    """A game that quit during its launch never opens a session: bugs/2026-12-12-...-unclaimed."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    with caplog.at_level(logging.INFO, logger='glitchygames_ai_service.sessions'):
        asyncio.run(scenario())

    assert calls == ['stop']
    assert any('Nothing has used the models' in message for message in caplog.messages)


def test_a_session_opened_in_time_cancels_the_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.opened()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == []


def test_a_session_that_opens_and_closes_still_takes_the_grace_path():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.opened()
        tracker.closed()
        await asyncio.sleep(0)
        assert UNCLAIMED_MODELS_SECONDS not in timers.pending_seconds()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == []
        await timers.pass_time(seconds=30.0)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_models_that_become_ready_while_a_game_is_connected_arm_no_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.models_ready()
        await asyncio.sleep(0)
        assert timers.pending_seconds() == []

    asyncio.run(scenario())

    assert calls == []


def test_models_that_stop_by_themselves_disarm_the_window():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await asyncio.sleep(0)
        tracker.models_gone()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == []


def test_a_start_after_an_unload_arms_the_window_again():
    timers = ManualTimers()
    calls = []
    # Ready and unclaimed, unloaded by the window, gone, then ready again after a new start
    answers = [True, False, True]

    async def models_are_ready():
        return answers.pop(0)

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_are_ready=models_are_ready, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == ['stop']
        await timers.pass_time(seconds=5.0)  # the second poll finds the models gone
        await timers.pass_time(seconds=5.0)  # the third finds them ready again
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())

    assert calls == ['stop', 'stop']


def test_models_a_stop_left_running_are_stopped_again_at_the_next_window():
    """A stop script that failed leaves them ready: the watcher still sees them, and arms again."""
    timers = ManualTimers()
    calls = []

    async def models_are_ready():
        return True

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_are_ready=models_are_ready, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        await timers.pass_time(seconds=5.0)
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        watcher.cancel()
        tracker.close()

    asyncio.run(scenario())

    assert calls == ['stop', 'stop']


def test_a_request_in_flight_at_the_end_of_the_window_blocks_the_stop():
    """REST-only clients (glitchygames-server) never open a session: their requests claim it."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.models_ready()
        await timers.settle()
        tracker.request_started()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        assert calls == []
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()

        # The window starts again when the last request ends
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_the_window_restarts_only_when_the_last_request_ends():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.request_started()
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == [UNCLAIMED_MODELS_SECONDS]
        tracker.close()

    asyncio.run(scenario())

    assert calls == []


def test_a_request_overlapping_a_games_exit_holds_the_models_through_the_grace():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.request_started()
        tracker.closed()
        await timers.settle()
        # The game left, but a request still uses the models: no grace has started
        assert timers.pending_seconds() == []
        tracker.request_ended()
        await timers.settle()
        # The game's grace runs after the last claim of either kind ends, not the longer window
        assert timers.pending_seconds() == [30.0]
        assert calls == []
        await timers.pass_time(seconds=30.0)

    asyncio.run(scenario())

    assert calls == ['stop']


def test_a_session_opening_while_a_request_runs_keeps_the_models_after_it_ends():
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.request_started()
        tracker.opened()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []

    asyncio.run(scenario())

    assert calls == []


def test_models_ready_while_the_grace_is_pending_arm_no_window_and_the_grace_fires_once():
    """A game that quit while the models loaded: its grace is the one wait, never two."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        tracker.opened()
        tracker.closed()
        await timers.settle()
        tracker.models_ready()
        await timers.settle()
        assert timers.pending_seconds() == [30.0]
        await timers.pass_time(seconds=30.0)
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)

    asyncio.run(scenario())

    assert calls == ['stop']


EVENTS = ('opened', 'closed', 'models_ready', 'models_gone', 'request_started', 'request_ended')


@pytest.mark.parametrize('sequence', list(itertools.product(EVENTS, repeat=3)))
def test_at_most_one_shutdown_is_ever_pending(sequence):
    """By construction: whatever the events, one wait is pending, never two (and none negative)."""
    timers = ManualTimers()
    calls = []

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        for name in sequence:
            if name == 'closed' and tracker.count == 0:
                continue
            if name == 'request_ended' and tracker.requests == 0:
                continue
            getattr(tracker, name)()
            await timers.settle()
            assert len(timers.pending_seconds()) <= 1, sequence
        tracker.close()

    asyncio.run(scenario())


def test_a_session_or_loss_during_a_running_shutdown_leaves_it_to_finish_once():
    """The stop script, once started, runs to the end: nothing cancels or doubles it."""
    timers = ManualTimers()
    calls = []
    release = asyncio.Event
    holder = {}

    async def shut_down():
        await holder['release'].wait()
        calls.append('stop')

    async def scenario():
        holder['release'] = release()
        tracker = SessionTracker(
            grace_seconds=30.0,
            unclaimed_seconds=UNCLAIMED_MODELS_SECONDS,
            on_last_session_gone=shut_down,
            sleep=timers.sleep,
        )
        tracker.models_ready()
        await timers.settle()
        await timers.pass_time(seconds=UNCLAIMED_MODELS_SECONDS)
        # The stop is running now, held by the test
        tracker.opened()
        tracker.models_gone()
        tracker.closed()
        tracker.request_started()
        tracker.request_ended()
        await timers.settle()
        assert timers.pending_seconds() == []
        holder['release'].set()
        await timers.settle()

    asyncio.run(scenario())

    assert calls == ['stop']


def test_the_watcher_goes_on_after_a_failed_check(caplog):
    timers = ManualTimers()
    calls = []
    answers = [RuntimeError('a check that failed'), True]

    async def models_are_ready():
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def scenario():
        tracker = make_tracker(timers=timers, calls=calls)
        watcher = asyncio.create_task(
            tracker.watch_readiness(models_are_ready=models_are_ready, poll_seconds=5.0)
        )
        await timers.settle()
        await timers.pass_time(seconds=5.0)
        await timers.settle()
        armed = UNCLAIMED_MODELS_SECONDS in timers.pending_seconds()
        watcher.cancel()
        tracker.close()
        return armed

    with caplog.at_level(logging.ERROR, logger='glitchygames_ai_service.sessions'):
        assert asyncio.run(scenario())

    assert any('readiness check failed' in message for message in caplog.messages)


def test_request_slots_tell_the_tracker_what_is_in_flight():
    async def scenario():
        tracker = SessionTracker(grace_seconds=30.0, on_last_session_gone=asyncio.sleep)
        slots = RequestSlots(limit=1, tracker=tracker)

        slots.take()
        assert tracker.requests == 1
        with pytest.raises(ServiceError):
            slots.take()
        assert tracker.requests == 1
        slots.release()
        assert tracker.requests == 0
        tracker.close()

    asyncio.run(scenario())


def test_the_service_arms_the_window_when_its_models_answer(settings, worker, control_log):
    """End to end: a started service whose models are ready and that no game claims unloads them."""
    quick = settings.model_copy(
        update={'unclaimed_models_seconds': 0.2, 'readiness_poll_seconds': 0.05}
    )
    with TestClient(create_app(settings=quick)):
        assert wait_for_file(path=control_log)

    assert control_log.read_text(encoding='utf-8').strip() == 'stop'


def test_a_game_connecting_claims_the_models_of_a_started_service(settings, worker, control_log):
    """Its session cancels the window, whenever the window was armed: nothing pending, no stop."""
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    with (
        TestClient(create_app(settings=patient)) as client,
        client.websocket_connect('/v1/session', headers=AUTHORIZED) as session,
    ):
        session.send_json(HELLO)
        session.receive_json()

        assert client.app.state.sessions.shutdown_task is None
        assert not control_log.exists()


def test_a_service_that_ends_leaves_no_wait_and_no_watcher_behind(settings, worker):
    patient = settings.model_copy(
        update={'unclaimed_models_seconds': 600.0, 'readiness_poll_seconds': 0.05}
    )
    with TestClient(create_app(settings=patient)) as client:
        deadline = time.monotonic() + 5.0
        while client.app.state.sessions.shutdown_task is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert client.app.state.sessions.shutdown_task is not None
        sessions = client.app.state.sessions
        watcher = client.app.state.watcher

    assert sessions.shutdown_task is None
    assert watcher.done()


def test_a_stop_script_that_fails_is_logged(settings, worker, control_log, caplog):
    settings.control_script.write_text('#!/bin/sh\nexit 7\n', encoding='utf-8')
    quick = settings.model_copy(
        update={'unclaimed_models_seconds': 0.1, 'readiness_poll_seconds': 0.05}
    )
    with (
        caplog.at_level(logging.WARNING, logger='glitchygames_ai_service.app'),
        TestClient(create_app(settings=quick)),
    ):
        deadline = time.monotonic() + 5.0
        while not caplog.messages and time.monotonic() < deadline:
            time.sleep(0.01)

    assert any('exited with 7' in message for message in caplog.messages)
